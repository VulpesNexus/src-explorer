"""srcsdk.codecs.plaintext — plain text files: a text view and the structure the
text itself states.

**685 corpus files the Explorer showed as hex** although they are text
[observed, census of 2026-10-23]: the 676 `core.identify` already calls *plain
text* (`.esm` 266, `.cfg` 158, `.txt` 98, `.cnf` 70, `.csv` 27, `.ini` 21,
`.ed` 9, `.xma` 7, `.mfn` 6, `.map` 4, `.h` 3, `.ref` 2, `.cue` `.dat` `.db`
`.dir` `.pls` 1 each), Burnout Legends' `TEAMS.INI`, the Burnout 3 demo's
`B3MSDEMO.CCZ` and seven `texlist.txt`/`CREDITS.TXT` nothing named. Measured
over those 685: 676 are pure ASCII, 2 carry Latin-1 bytes that are not valid
UTF-8 (`TEAMS.INI`, `CREDITS.TXT`: names such as *Hasseröder*, *Nadège*), 6
are **0 bytes** (`texlist.txt`), and one — the `.ccz` — is a binary
*CD/DVD-ROM Generator* project with text inside it (45% control bytes).
Line ends: CRLF on 662, LF on 15, mixed on 2. No byte-order marks.

**What this codec reads.** The encoding (a byte-order mark if there is one;
else ASCII; else UTF-8 if the bytes are valid UTF-8; else Latin-1, which is
named as an inference), the lines and their byte offsets, the line-end style,
and — only where the text states it — one of a few dialects:

* `esm` — Burnout 1's *Src Engine Model Definition* (`AUDIO/SFX/*.ESM`):
  banner comments (`;****`) name each section (*Partial - Fundamental*,
  *Partial - Characteristics 1*, …), and inside a section each `;` comment
  labels the value lines that follow it (*Sample Name*, *RPM -> frequency
  function*, …). A value line of numbers under a label of the form
  `X -> Y function` is listed as (x, y) pairs [inferred from the label; the
  engine's reader for this text is unmeasured].
  *Superseded 2026-11-12, and kept:* the engine's reader is now read
  (`ESM_ENGINE_MODEL_SEMANTICS.md`, T535), and `esm_engine_model` below
  reproduces it: nine partials, each a sample name and four curves, each
  curve a scale line (`rScale`) and a line of up to 16 point pairs; a line
  whose first byte is `;` is not seen at all. The labeled-section reading
  above stays as the display structure, because labels are comments to the
  engine and are what a person reads.
* `csv` — most lines split on commas into one modal column count (a trailing
  comma does not count, so a generated C table is not a CSV).
* `ini` — `[section]` lines with `key = value` lines (`.ini`, the PSP
  debug-editor `.ed`/`.ref`).
* `keyvalue` — mostly `key = value` lines with no sections (`SYSTEM.CNF`,
  the Burnout 1 car `.cfg`).
* `lines` — anything else: the lines, numbered.

Content decides the dialect, tried in that order; the only extension rule is
that `.csv` is always read as CSV (`vag2bank.csv` mixes `[2pn]` and `#`
lines into its rows). Over the 685 [decoded]: esm 266, keyvalue 209, lines
154, ini 27, csv 28 (27 `.csv` and `NET.DB`), strings 1.

**Why not `model.soundesm`.** That module models `CB4SoundESMStruct`, the
binary engine-sound machine of Generations 2 and 3 (72-byte structs with
self-relative pointers inside a vehicle bundle). Burnout 1's `.esm` is a text
file with no binary layout to share; its partials and `RPM -> frequency` curves
look like the authoring ancestor of that struct's partials and graphs, but that
is a **hypothesis** nobody has tested, so nothing here converts between them.

**Binary with text inside** (`B3MSDEMO.CCZ`) is not refused and not shown as
text: it is read in `strings` mode — every run of four or more printable bytes
with its offset, which is what the standard `strings` tool shows. A file with
no such run at all is refused.

**The preview kind.** `core.preview` declares no text kind yet, so this module
emits its `TextTrack` under the key `"text"` (`TEXT` below); a viewer that does
not know the kind ignores it, which is the documented contract. The outline
carries the same lines, so the structure view shows the text today.

Read-only: no `build()`.

Stdlib-only.
"""
import os
import re

from .base import Codec, DECLARED, Match, register
from ..core import outline as outline_mod
from ..core import preview, provenance, spans as spans_mod
from ..core.outline import OutlineNode
from ..validate.framework import Checker
from ..core.counts import counted

#: The preview kind this codec emits. `core.preview` does not define one yet.
TEXT = getattr(preview, "TEXT", "text")
#: Above this fraction of control bytes the file is read in `strings` mode.
CONTROL_MAX = 0.01
#: The shortest printable run `strings` mode lists.
MIN_RUN = 4
#: Outline rows per file, beyond which the remainder is summarized in one row.
MAX_ROWS = 4000
#: How much of a file `sniff` reads.
SNIFF_WINDOW = 1 << 14

_PRINTABLE = frozenset(range(32, 127)) | {9, 10, 12, 13}
_RUN = re.compile(rb"[\x20-\x7e\t]{%d,}" % MIN_RUN)
_SECTION = re.compile(r"^\s*\[([^\]]+)\]\s*(?:[;#].*)?$")
_KEYVALUE = re.compile(r"^\s*([A-Za-z_][\w.\[\]$-]*)\s*=\s*(.*?)\s*$")
_NUMBER = re.compile(r"^[-+]?(?:\d+\.?\d*|\.\d+)(?:[eE][-+]?\d+)?$")
_COMMENT = (";", "#", "//")

CLAIMS = (
    provenance.Claim(
        "plaintext.text",
        "These files are plain text: printable bytes, tabs and line ends, "
        "decoded as ASCII, UTF-8, or Latin-1 when they are neither.",
        provenance.OBS, ("Burnout 1", "Burnout 2", "Burnout 3",
                         "Burnout Revenge", "Burnout Legends",
                         "Burnout Dominator"),
        "Census of the 685 hex-only text files: 676 pure ASCII, 2 Latin-1 "
        "(not valid UTF-8), 6 empty, 1 binary with embedded text (.ccz).",
        "python -m unittest srcsdk.tests.test_plaintext",
        witnesses=(provenance.BURNOUT,)),
    provenance.Claim(
        "plaintext.esm",
        "A Burnout 1 .esm opens with the banner ';Src Engine Model "
        "Definition' and is organized as banner-titled sections of "
        "comment-labeled value lines.",
        provenance.OBS, ("Burnout 1 PS2", "Burnout 1 GameCube"),
        "Read off the files; the corpus test checks every .esm's banner.",
        "python -m unittest srcsdk.tests.test_plaintext",
        witnesses=(provenance.BURNOUT,)),
    provenance.Claim(
        "plaintext.esm-pairs",
        "Under an 'X -> Y function' label, a line of numbers is a list of "
        "(x, y) points.",
        provenance.INF, ("Burnout 1 PS2",),
        "The labels name a mapping and every such line holds an even count "
        "of numbers in the files read; the game's reader is unmeasured.",
        "",
        witnesses=(provenance.BURNOUT, provenance.INFERENCE)),
    # Added 2026-11-12. It supersedes "the game's reader is unmeasured" in
    # the claim above, whose text is kept as written.
    provenance.Claim(
        "plaintext.esm-engine",
        "The Burnout 1 engine reads a .esm as nine partials, each a sample "
        "name and four curves (a scale line, then a line of up to 16 point "
        "pairs), skipping every line whose first byte is ';'.",
        provenance.SUP, ("Burnout 1 PS2",),
        "Decoded from CSfxSrcEngineModel::LoadDefinition, LoadPartialParams, "
        "and LoadFunctionParams in the 2001-09-12 PS2 prototype (names and "
        "structures from its DWARF, rules from its instructions); a reader "
        "written to those rules loads exactly 9 partials and 36 curves from "
        "every held .esm. Later builds' code was not read.",
        "python -m unittest srcsdk.tests.test_esmengine",
        witnesses=(provenance.BURNOUT, provenance.REVERSED)),
)


class TextTrack(object):
    """One text preview: what a text viewer shows.

    Declared here because `core.preview` has no text kind yet; the shape
    follows `ImageTrack` — a label, the payload, a note, the model.
    """

    __slots__ = ("label", "text", "encoding", "lines", "note", "obj")

    def __init__(self, label, text="", encoding="", lines=0, note="",
                 obj=None):
        self.label = label
        self.text = text
        self.encoding = encoding
        self.lines = lines
        self.note = note
        self.obj = obj

    @property
    def viewable(self):
        return self.text is not None

    def __repr__(self):
        return "TextTrack(%s, %d lines, %s)" % (self.label, self.lines,
                                                 self.encoding)


class Line(object):
    __slots__ = ("number", "offset", "size", "text")

    def __init__(self, number, offset, size, text):
        self.number = number            # 1-based
        self.offset = offset            # byte offset of the line's first byte
        self.size = size                # bytes, line end included
        self.text = text                # decoded, line end excluded


class TextFile(object):
    def __init__(self, blob, mode, encoding, encoding_note, bom, lines,
                 eol, control, strings=()):
        self.blob = blob
        self.mode = mode                # "text" | "strings"
        self.encoding = encoding
        self.encoding_note = encoding_note
        self.bom = bom
        self.lines = lines
        self.eol = eol                  # {"crlf": n, "lf": n, "cr": n}
        self.control = control          # control bytes, NUL included
        self.strings = list(strings)    # [(offset, text)] in strings mode
        self.dialect = "strings" if mode == "strings" else "lines"
        self.structure = []             # dialect-specific, see _structure

    @property
    def size(self):
        return len(self.blob)

    @property
    def eol_style(self):
        used = [k for k in ("crlf", "lf", "cr") if self.eol.get(k)]
        if not used:
            return "none"
        return used[0].upper() if len(used) == 1 else "mixed (%s)" % ", ".join(
            "%s %d" % (k.upper(), self.eol[k]) for k in used)

    def text(self):
        if self.mode == "strings":
            return "\n".join("0x%08X  %s" % (off, s) for off, s in self.strings)
        return "\n".join(line.text for line in self.lines)


# ---------------------------------------------------------------------------
def _decode(blob):
    """`(text, encoding, note, bom_length)`."""
    if blob.startswith(b"\xef\xbb\xbf"):
        return blob[3:].decode("utf-8", "replace"), "UTF-8", "byte-order mark", 3
    if blob.startswith(b"\xff\xfe"):
        return (blob[2:].decode("utf-16-le", "replace"), "UTF-16LE",
                "byte-order mark", 2)
    if blob.startswith(b"\xfe\xff"):
        return (blob[2:].decode("utf-16-be", "replace"), "UTF-16BE",
                "byte-order mark", 2)
    if all(b < 0x80 for b in blob):
        return blob.decode("ascii"), "ASCII", "every byte is below 0x80", 0
    try:
        return blob.decode("utf-8"), "UTF-8", "valid UTF-8, no mark", 0
    except UnicodeDecodeError:
        return (blob.decode("latin-1"), "Latin-1",
                "inferred: bytes above 0x7F that are not valid UTF-8, read "
                "as Latin-1", 0)


def _utf16_control(body, little):
    """Control characters in UTF-16 text, or None when it does not decode.

    U+FFFD counts: a strict decode cannot produce it, so it means the bytes
    spelled it, and a binary file with an accidental mark mostly does not.
    """
    try:
        text = body.decode("utf-16-le" if little else "utf-16-be")
    except UnicodeDecodeError:
        return None
    return sum(1 for ch in text
               if (ord(ch) < 32 and ch not in "\t\n\r\f") or ch == "\x7f"
               or ch == "�")


def _lines(text, encoding, bom):
    """Lines with byte offsets, and the line-end census."""
    unit = 2 if encoding.startswith("UTF-16") else 1
    eol = {"crlf": 0, "lf": 0, "cr": 0}
    out = []
    pos = 0
    byte = bom
    n = len(text)
    number = 1
    while pos < n:
        nl = pos
        while nl < n and text[nl] not in "\r\n":
            nl += 1
        end = nl
        if nl < n:
            if text[nl] == "\r" and nl + 1 < n and text[nl + 1] == "\n":
                eol["crlf"] += 1
                end = nl + 2
            elif text[nl] == "\r":
                eol["cr"] += 1
                end = nl + 1
            else:
                eol["lf"] += 1
                end = nl + 1
        body = text[pos:nl]
        size = (len(text[pos:end].encode("utf-8")) if encoding == "UTF-8"
                else (end - pos) * unit)
        out.append(Line(number, byte, size, body))
        byte += size
        number += 1
        pos = end
    return out, eol


def _is_comment(s):
    t = s.lstrip()
    return t.startswith(_COMMENT)


def _numbers(s):
    parts = s.split()
    if parts and all(_NUMBER.match(p) for p in parts):
        return [float(p) for p in parts]
    return None


def _esm(lines):
    """Sections of labeled values (module header). Returns the structure."""
    sections = []
    current = {"title": "(file banner)", "line": lines[0] if lines else None,
               "entries": []}
    label, label_line = None, None
    i = 0
    banner = re.compile(r"^\s*;\s*\*{3,}\s*$")
    while i < len(lines):
        t = lines[i].text
        if (banner.match(t) and i + 2 < len(lines)
                and banner.match(lines[i + 2].text)
                and lines[i + 1].text.lstrip().startswith(";")):
            title = lines[i + 1].text.lstrip()[1:].strip()
            if current["entries"] or current["title"] != "(file banner)":
                sections.append(current)
            current = {"title": title, "line": lines[i + 1], "entries": []}
            label = None
            i += 3
            continue
        stripped = t.strip()
        if stripped.startswith(";"):
            text = stripped[1:].strip()
            if text and not text.startswith("*"):
                label, label_line = text, lines[i]
        elif stripped:
            if label is None:
                label, label_line = "(unlabeled)", lines[i]
                current["entries"].append({"label": label,
                                           "line": label_line, "values": []})
            elif (not current["entries"]
                  or current["entries"][-1]["line"] is not label_line):
                current["entries"].append({"label": label,
                                           "line": label_line, "values": []})
            current["entries"][-1]["values"].append(lines[i])
        i += 1
    sections.append(current)
    return sections


def esm_entries(tf):
    """Every labeled entry of an `esm`-dialect file, in file order."""
    return [e for s in tf.structure for e in s["entries"]]


# ---- the engine's own reading of a Burnout 1 .esm --------------------------
# Decoded 2026-11-12 from the 2001-09-12 PS2 prototype (`SLES_504.45`): the
# names, parameters, and locals of `CSfxSrcEngineModel::LoadDefinition`
# (0x1D8630), `LoadPartialParams` (0x1D8380), and `LoadFunctionParams`
# (0x1D8190) are the DWARF's (`dwarf1/b1_dwarf.sqlite`), the structure sizes
# are the DWARF's (`RwAaFunctionGraphParametersTag` 136 bytes: `rScale` +0,
# `nPoints` +4, `GraphPoints` +8; `RwAaGraphPointTag` 8: `rDomain`,
# `rCoDomain`; `RwAaPartialCreationParametersTag.SoundID` +0, 16 bytes to
# `nTransforms`), and the rules below are read off the three functions'
# instructions. Assumption: later Burnout 1 builds use the same reader; that
# is measured only as "every held file fits these rules".
#: `LoadDefinition` loops `nPartial` while it is below this.
ESM_PARTIALS = 9
#: `LoadFunctionParams` stops at this many points (`sltiu s0, 0x10`).
ESM_MAX_POINTS = 16
#: Every line is read with the file interface's `fgets(buffer, 0x200)`.
ESM_LINE_BUFFER = 0x200
#: `SoundID` is 16 bytes, so a name longer than 15 would overflow it.
ESM_SOUND_ID = 16
#: The four curves of a partial, in file order, with the mapping
#: `LoadPartialParams` writes for each: `(what the file's comment calls it,
#: srcPID, destPID, OutputType)`. Parameter 7 is engine speed, 8 gear, 9
#: throttle, 1 volume, 2 frequency; OutputType 1 sets and 3 multiplies
#: (decoded in `ESM_ENGINE_MODEL_SEMANTICS.md`; the meaning of 2 as frequency
#: is inferred there from the label order).
ESM_CURVES = (
    ("RPM -> frequency", 7, 2, 1),
    ("RPM -> volume", 7, 1, 3),
    ("Gear -> volume", 8, 1, 3),
    ("Accelerator -> volume", 9, 1, 3),
)

_C_SPACE = b" \t\n\v\f\r"
_C_FLOAT = re.compile(
    br"[+-]?(?:[0-9]+\.?[0-9]*|\.[0-9]+)(?:[eE][+-]?[0-9]+)?")


def _scan_float(buf, pos=0):
    """`sscanf(buf + pos, "%f")`: `(value, end)` or `(None, pos)`.

    Leading C whitespace is skipped, as every `%f` does. Infinity, NaN, and
    hexadecimal floats are not modeled; no held file holds one.
    """
    while pos < len(buf) and buf[pos:pos + 1] in (b" ", b"\t", b"\n",
                                                  b"\v", b"\f", b"\r"):
        pos += 1
    m = _C_FLOAT.match(buf, pos)
    if not m:
        return None, pos
    return float(m.group(0)), m.end()


class EsmFunction(object):
    """One loaded curve: `RwAaFunctionGraphParametersTag` plus its mapping."""

    __slots__ = ("kind", "src_pid", "dest_pid", "output_type", "scale",
                 "points", "scale_line", "point_line", "unconsumed")

    def __init__(self, kind, src_pid, dest_pid, output_type, scale, points,
                 scale_line, point_line, unconsumed):
        self.kind = kind                # ESM_CURVES name
        self.src_pid = src_pid
        self.dest_pid = dest_pid
        self.output_type = output_type
        self.scale = scale              # rScale
        self.points = points            # [(rDomain, rCoDomain)], nPoints long
        self.scale_line = scale_line    # 1-based engine line numbers
        self.point_line = point_line
        self.unconsumed = unconsumed    # text the point loop never reached

    def __repr__(self):
        return "<EsmFunction %s x%g, %d point(s)>" % (
            self.kind, self.scale, len(self.points))


class EsmPartial(object):
    """One partial: `SoundID` and the curves that loaded (`nTransforms`)."""

    __slots__ = ("index", "sound_id", "name_line", "functions")

    def __init__(self, index, sound_id, name_line, functions):
        self.index = index
        self.sound_id = sound_id        # text, or None when no line was left
        self.name_line = name_line
        self.functions = functions

    def function(self, kind):
        for f in self.functions:
            if f.kind == kind:
                return f
        return None

    def __repr__(self):
        return "<EsmPartial %d %s, %d curve(s)>" % (
            self.index, self.sound_id, len(self.functions))


class EsmEngineModel(object):
    """What the engine holds after `LoadDefinition`, and what it never read.

    `problems` are sentences about places where the file leaves the rules
    the reader was written to (none on any held file); `trailing` is every
    non-comment, non-blank line after the ninth partial, which the engine
    never reads.
    """

    def __init__(self, partials, comment_lines, trailing, problems):
        self.partials = partials
        self.comment_lines = comment_lines
        self.trailing = trailing
        self.problems = problems

    @property
    def functions(self):
        return [f for p in self.partials for f in p.functions]

    @property
    def complete(self):
        """Nine named partials with four curves each, and no problem."""
        return (len(self.partials) == ESM_PARTIALS and not self.problems
                and all(p.sound_id and len(p.functions) == len(ESM_CURVES)
                        for p in self.partials))

    def __repr__(self):
        return "<EsmEngineModel %d partial(s), %d curve(s)%s>" % (
            len(self.partials), len(self.functions),
            "" if self.complete else ", incomplete")


def esm_engine_model(blob):
    """Read a Burnout 1 `.esm` the way the game does. Reads only.

    Never raises on content: a file the engine would mis-load is returned
    with `problems` saying where. The rules, each decoded from the
    2001-09-12 PS2 prototype's reader:

    * a line is at most 0x1FF bytes (`fgets` with a 0x200 buffer); a longer
      line is seen as two;
    * a line whose **first byte** is `;` is skipped, everywhere a line is
      wanted. A blank line is not skipped: it is a data line that fails to
      parse;
    * a partial is one name line (`sscanf(" %s")`, unchecked) and four
      curves; a curve is a scale line (`sscanf(" %f")`, which must convert)
      and a point line;
    * on the point line the reader, before each number, steps over
      characters that are not a space (0x20) and then over spaces, so
      numbers are separated by spaces only, the line must begin with one,
      and a point whose second number does not convert is dropped;
    * a curve with no point is not counted (`nTransforms` and the mapping
      are written only when `nPoints` is non-zero).

    One path is undefined in the game and is reported, not imitated: when a
    scale line fails to convert, `LoadFunctionParams` stores and tests a
    register it has not yet set, so the engine's point count is garbage
    (decoded; no held file reaches it).
    """
    blob = bytes(blob)
    lines = []
    pos = 0
    limit = ESM_LINE_BUFFER - 1
    while pos < len(blob):
        end = blob.find(b"\n", pos, pos + limit)
        end = min(pos + limit, len(blob)) if end < 0 else end + 1
        lines.append(blob[pos:end])
        pos = end
    state = {"at": 0, "comments": 0}
    problems = []

    def data_line():
        """The next line whose first byte is not `;`: `(number, bytes)`."""
        while state["at"] < len(lines):
            line = lines[state["at"]]
            state["at"] += 1
            if line[:1] == b";":
                state["comments"] += 1
                continue
            return state["at"], line
        return None, None

    def load_function(kind_row, partial_index):
        kind, src, dest, out = kind_row
        where = "partial %d, %s" % (partial_index, kind)
        number, line = data_line()
        if line is None:
            return None
        scale, _end = _scan_float(line)
        if scale is None:
            problems.append(
                "%s: the scale line (line %d, %r) does not convert; the "
                "game's point count is undefined here"
                % (where, number, line.strip()[:40]))
            return None
        point_number, line = data_line()
        if line is None:
            problems.append("%s: the file ends before the point line"
                            % where)
            return None
        points = []
        cp = 0

        def advance(cp):
            while cp < len(line) and line[cp:cp + 1] not in (b" ", b"\x00"):
                cp += 1
            while cp < len(line) and line[cp:cp + 1] == b" ":
                cp += 1
            return cp

        stopped = False
        while len(points) < ESM_MAX_POINTS:
            cp = advance(cp)
            x, _e = _scan_float(line, cp)
            if x is None:
                stopped = True
                break
            cp = advance(cp)
            y, _e = _scan_float(line, cp)
            if y is None:
                stopped = True
                problems.append("%s: a point's second number is missing on "
                                "line %d; the game drops the point"
                                % (where, point_number))
                break
            points.append((x, y))
        # What the loop never converted. Where a conversion failed, `cp` is
        # where it failed; where the 16-point limit ended the loop, `cp`
        # rests on the last number read and everything after it is unread.
        rest = line[cp:] if stopped else line[advance(cp):]
        unconsumed = rest.strip(_C_SPACE)
        if unconsumed:
            problems.append("%s: line %d holds text the game does not "
                            "consume: %r" % (where, point_number,
                                             unconsumed[:40]))
        if not points:
            problems.append("%s: no point converts on line %d, so the game "
                            "does not count this curve"
                            % (where, point_number))
            return None
        return EsmFunction(kind, src, dest, out, scale, points, number,
                           point_number, unconsumed.decode("latin-1"))

    partials = []
    for index in range(ESM_PARTIALS):
        number, line = data_line()
        if line is None:
            problems.append("the file ends before partial %d's name" % index)
            break
        token = line.split()
        sound_id = token[0].decode("latin-1") if token else None
        if sound_id is None:
            problems.append("partial %d: the name line (line %d) is blank"
                            % (index, number))
        elif len(sound_id) >= ESM_SOUND_ID:
            problems.append("partial %d: the name %r is %d characters and "
                            "SoundID holds %d"
                            % (index, sound_id, len(sound_id),
                               ESM_SOUND_ID - 1))
        functions = []
        for row in ESM_CURVES:
            fn = load_function(row, index)
            if fn is not None:
                functions.append(fn)
        partials.append(EsmPartial(index, sound_id, number, functions))
    trailing = []
    while True:
        number, line = data_line()
        if line is None:
            break
        if line.strip(_C_SPACE):
            trailing.append((number, line.strip(_C_SPACE).decode("latin-1")))
    return EsmEngineModel(partials, state["comments"], trailing, problems)


def _is_csv(body, ext):
    """Most lines split on commas into one modal, nonzero column count.

    A trailing comma is not a column separator: a generated C table
    (`valDbOut.h`, one `0xbeb33333,` per line) is a list, not a CSV.
    """
    if ext == ".csv":
        return True
    commas = [l.text.rstrip().rstrip(",").count(",") for l in body]
    nonzero = [c for c in commas if c]
    if len(nonzero) < 0.8 * len(body):
        return False
    modal = max(nonzero.count(c) for c in set(nonzero))
    return modal >= 0.6 * len(body)


def _dialect(tf, ext):
    body = [l for l in tf.lines if l.text.strip()]
    if not body:
        return "lines"
    first = "\n".join(l.text for l in tf.lines[:4])
    if body[0].text.lstrip().startswith(";*") and \
            "Src Engine Model Definition" in first:
        return "esm"
    content = [l for l in body if not _is_comment(l.text)]
    if _is_csv(body, ext):
        return "csv"
    sections = sum(1 for l in content if _SECTION.match(l.text))
    pairs = sum(1 for l in content if _KEYVALUE.match(l.text))
    if sections and pairs:
        return "ini"
    if content and pairs >= 0.5 * len(content):
        return "keyvalue"
    return "lines"


@register
class PlainTextCodec(Codec):
    name = "plaintext"
    #: Extensions whose corpus members are text (census 2026-10-23).
    ext = (".esm", ".cfg",
           ".pls", ".ed", ".ref", ".dir", ".cue")
    #: Extensions shared with binary formats: claimed only when the bytes are
    #: text (`.map` is also a DS character map, `.mfn` a font, `.dat` and
    #: `.db` track data, `.xma` audio elsewhere). `.txt` and `.cnf` are here
    #: too, and `.csv`, `.ini` and `.h` (integration, 2026-10-23): declaring them would make
    #: them game content in `core.role`, where `SYSTEM.CNF` is the
    #: platform's, a `.txt` or a `VAG2BANK.CSV` is evidence, `.ini` is foreign, and a `.h` header is evidence.
    weak_ext = (".map", ".mfn", ".dat", ".db", ".xma", ".txt", ".cnf", ".csv",
                ".ini", ".h", ".ccz")
    platform = "any"
    title = "Plain text"
    claims = CLAIMS
    needs_whole_file = True

    def match(self, path=None, blob=None):
        # These suffixes also have binary claimants or a non-content catalog
        # role. A full text sniff is the evidence needed to route them here.
        ext = os.path.splitext(path or "")[1].lower()
        if (ext == ".ccz" and os.path.basename(path or "").lower()
                == "b3msdemo.ccz" and blob is not None
                and b"CD/DVD-ROM Generator" in bytes(blob[:SNIFF_WINDOW])):
            return Match(self, DECLARED, "measured B3 mastering script")
        if ext in (".mfn", ".txt") and blob is not None:
            window = bytes(blob[:SNIFF_WINDOW])
            latin1_text = (ext == ".txt" and len(window) >= 8 and
                           all(b in _PRINTABLE or b >= 0xA0 for b in window))
            if self.sniff(blob) or latin1_text:
                return Match(self, DECLARED, "text bytes under %s" % ext)
        return super().match(path, blob)

    def sniff(self, blob):
        """Text by content: no NUL, and every sampled byte printable or a
        line end — or, past 0x7F, the window decodes as UTF-8."""
        if blob is None or len(blob) < 8:
            return False
        w = bytes(blob[:SNIFF_WINDOW])
        if w.startswith((b"\xff\xfe", b"\xfe\xff")):
            # Two bytes are not evidence: 15 Burnout 3 Xbox `.bum` normal
            # maps open with FE FF (regression sweep, 2026-10-23). The
            # decoded window must read as text too.
            body = w[2:len(w) - (len(w) & 1)]
            bad = _utf16_control(body, w[:2] == b"\xff\xfe")
            return bad is not None and bad <= CONTROL_MAX * max(1, len(body) // 2)
        if b"\x00" in w:
            return False
        if w.startswith(b"\xef\xbb\xbf"):
            w = w[3:]
        bad = sum(1 for b in w if b not in _PRINTABLE and b < 0x80)
        if bad:
            return False
        if all(b < 0x80 for b in w):
            return True
        try:
            w.decode("utf-8")
            return True
        except UnicodeDecodeError as exc:
            return exc.start >= len(w) - 3      # a character cut by the window

    def parse(self, blob, ctx=None):
        blob = bytes(blob)
        if blob.startswith((b"\xff\xfe", b"\xfe\xff")):
            body = blob[2:]
            control = (_utf16_control(body, blob[:2] == b"\xff\xfe")
                       if not len(body) & 1 else None)
            units = max(1, len(body) // 2)
        else:
            control = sum(1 for b in blob if b not in _PRINTABLE and b < 0x80)
            units = len(blob)
        if blob and (control is None or control > CONTROL_MAX * units):
            control = sum(1 for b in blob if b not in _PRINTABLE and b < 0x80)
            strings = [(m.start(), m.group().decode("ascii"))
                       for m in _RUN.finditer(blob)]
            if not strings:
                raise ValueError(
                    "this is not text: %d of %d bytes are control bytes and "
                    "no run of %d printable bytes exists in it"
                    % (control, len(blob), MIN_RUN))
            tf = TextFile(blob, "strings", "ASCII runs",
                          "%d of %d bytes are control bytes, so the file is "
                          "binary; its printable runs are listed"
                          % (control, len(blob)), 0, [], {}, control,
                          strings)
            return tf
        text, enc, note, bom = _decode(blob)
        lines, eol = _lines(text, enc, bom)
        tf = TextFile(blob, "text", enc, note, bom, lines, eol, control)
        src = str(getattr(ctx, "source", "") or "") if ctx else ""
        ext = os.path.splitext(src.replace("\\", "/"))[1].lower()
        tf.dialect = _dialect(tf, ext)
        if tf.dialect == "esm":
            tf.structure = _esm(lines)
        return tf

    def validate(self, obj, ctx=None):
        c = Checker(self.name)
        c.warn(obj.size > 0, "EMPTY", "the file is 0 bytes",
               claim="plaintext.text")
        c.warn(obj.mode == "text", "BINARY",
               "not plain text: %s" % obj.encoding_note,
               claim="plaintext.text")
        if obj.mode == "text":
            c.warn(obj.control == 0, "CONTROL_BYTES",
                   "%s in otherwise plain text"
                   % counted(obj.control, "control byte"),
                   claim="plaintext.text")
            if obj.encoding == "Latin-1":
                c.note("ENCODING_INFERRED", obj.encoding_note,
                       claim="plaintext.text")
            if obj.dialect == "esm":
                odd = [e["label"] for e in esm_entries(obj)
                       if "->" in e["label"] and any(
                           len(n) > 1 and len(n) % 2
                           for n in (_numbers(v.text) or []
                                     for v in e["values"]))]
                c.warn(not odd, "ESM_ODD_PAIRS",
                       "an 'X -> Y' value line holds an odd count of numbers "
                       "under: %s" % ", ".join(sorted(set(odd))[:5]),
                       claim="plaintext.esm-pairs")
        rep = c.done()
        rep.stats.update(bytes_total=obj.size, lines=len(obj.lines),
                         strings=len(obj.strings))
        return rep

    def spans(self, obj, blob, ctx=None):
        led = spans_mod.SpanLedger(len(blob), self.name)
        if obj.mode == "text":
            if obj.bom:
                led.own(0, obj.bom, "text/bom", grade=provenance.OBS,
                        claim="plaintext.text")
            if len(blob) > obj.bom:
                led.own(obj.bom, len(blob) - obj.bom, "text/body",
                        grade=provenance.OBS, claim="plaintext.text",
                        detail="%d lines" % len(obj.lines))
            return led.seal()
        for off, s in obj.strings:
            led.own(off, len(s), "text/string", grade=provenance.OBS,
                    claim="plaintext.text")
        return led.seal(reason=spans_mod.UNKNOWN, owner="text/(binary)")

    # -- presentation --------------------------------------------------------
    def _fields(self, obj):
        if obj.mode == "strings":
            return [("mode", "strings: binary with embedded text"),
                    ("why", obj.encoding_note),
                    ("printable runs", "%d of %d+ bytes" % (len(obj.strings),
                                                            MIN_RUN)),
                    ("bytes", obj.size)]
        longest = max((len(l.text) for l in obj.lines), default=0)
        return [("encoding", "%s (%s)" % (obj.encoding, obj.encoding_note)),
                ("dialect", obj.dialect),
                ("lines", len(obj.lines)),
                ("line ends", obj.eol_style),
                ("blank lines", sum(1 for l in obj.lines
                                    if not l.text.strip())),
                ("comment lines", sum(1 for l in obj.lines
                                      if _is_comment(l.text))),
                ("longest line", "%d characters" % longest),
                ("bytes", obj.size)]

    def _line_node(self, line, label=None):
        return OutlineNode(label or "%d" % line.number, kind=outline_mod.LEAF,
                           offset=line.offset, size=line.size,
                           grade=provenance.OBS, claim="plaintext.text",
                           detail=line.text[:200],
                           fields=[("line", line.number)])

    def _capped(self, parent, nodes):
        nodes = list(nodes)
        for n in nodes[:MAX_ROWS]:
            parent.add(n)
        if len(nodes) > MAX_ROWS:
            parent.add(OutlineNode(
                "(%d more)" % (len(nodes) - MAX_ROWS), kind=outline_mod.LEAF,
                grade=provenance.OBS,
                detail="rows past %d are in the text preview" % MAX_ROWS))

    def outline(self, obj, ctx=None):
        detail = ("%d printable runs" % len(obj.strings)
                  if obj.mode == "strings"
                  else "%s, %d lines, %s" % (obj.encoding, len(obj.lines),
                                             obj.dialect))
        root = OutlineNode("Plain text" if obj.mode == "text"
                           else "Binary with embedded text",
                           kind=outline_mod.CONTAINER, offset=0,
                           size=obj.size, grade=provenance.OBS,
                           claim="plaintext.text", detail=detail,
                           fields=self._fields(obj), obj=obj)
        if obj.mode == "strings":
            self._capped(root, (OutlineNode(
                "0x%X" % off, kind=outline_mod.LEAF, offset=off,
                size=len(s), grade=provenance.OBS, claim="plaintext.text",
                detail=s[:200]) for off, s in obj.strings))
            return root
        getattr(self, "_outline_" + obj.dialect)(obj, root)
        return root

    def _outline_lines(self, obj, root):
        self._capped(root, (self._line_node(l) for l in obj.lines))

    def _outline_keyvalue(self, obj, root):
        rows = []
        for l in obj.lines:
            m = _KEYVALUE.match(l.text) if not _is_comment(l.text) else None
            if m:
                node = self._line_node(l, m.group(1))
                node.detail = m.group(2)[:200]
                node.fields["value"] = m.group(2)
                rows.append(node)
        self._capped(root, rows)

    def _outline_ini(self, obj, root):
        section = OutlineNode("(before any section)", kind=outline_mod.CONTAINER,
                              grade=provenance.OBS, claim="plaintext.text")
        sections = [section]
        for l in obj.lines:
            if _is_comment(l.text):
                continue
            m = _SECTION.match(l.text)
            if m:
                section = OutlineNode("[%s]" % m.group(1).strip(),
                                      kind=outline_mod.CONTAINER,
                                      offset=l.offset, size=l.size,
                                      grade=provenance.OBS,
                                      claim="plaintext.text",
                                      fields=[("line", l.number)])
                sections.append(section)
                continue
            kv = _KEYVALUE.match(l.text)
            if kv:
                node = self._line_node(l, kv.group(1))
                node.detail = kv.group(2)[:200]
                node.fields["value"] = kv.group(2)
                section.add(node)
        self._capped(root, (s for s in sections if s.children
                            or s.label != "(before any section)"))

    def _outline_csv(self, obj, root):
        rows = []
        for l in obj.lines:
            if not l.text.strip():
                continue
            cells = l.text.split(",")
            node = self._line_node(l)
            node.fields["columns"] = len(cells)
            for i, cell in enumerate(cells):
                node.fields["%d" % (i + 1)] = cell
            rows.append(node)
        self._capped(root, rows)

    def _outline_esm(self, obj, root):
        for sec in obj.structure:
            line = sec["line"]
            snode = OutlineNode(sec["title"], kind=outline_mod.CONTAINER,
                                offset=line.offset if line else None,
                                size=line.size if line else None,
                                grade=provenance.OBS, claim="plaintext.esm",
                                detail="%d entries" % len(sec["entries"]))
            for entry in sec["entries"]:
                vals = entry["values"]
                first, last = vals[0], vals[-1]
                enode = OutlineNode(
                    entry["label"], kind=outline_mod.LEAF,
                    offset=first.offset,
                    size=last.offset + last.size - first.offset,
                    grade=provenance.OBS, claim="plaintext.esm",
                    detail=" | ".join(v.text.strip() for v in vals)[:200],
                    fields=[("line", first.number)] +
                           [("value %d" % (i + 1), v.text.strip())
                            for i, v in enumerate(vals)])
                if "->" in entry["label"]:
                    for i, v in enumerate(vals):
                        nums = _numbers(v.text)
                        if nums and len(nums) >= 2 and len(nums) % 2 == 0:
                            enode.fields["points %d [inferred]" % (i + 1)] = \
                                ", ".join("(%g, %g)" % (nums[k], nums[k + 1])
                                          for k in range(0, len(nums), 2))
                snode.add(enode)
            root.add(snode)
        # The engine's own reading of the same bytes (added 2026-11-12):
        # what the game holds once the comments above are gone.
        model = esm_engine_model(obj.blob)
        enode = OutlineNode(
            "Engine reading", kind=outline_mod.CONTAINER,
            grade=provenance.SUP, claim="plaintext.esm-engine",
            detail="%s, %s%s" % (
                counted(len(model.partials), "partial"),
                counted(len(model.functions), "curve"),
                "" if model.complete else "; does not load cleanly"),
            fields=[("lines the engine skips (first byte ';')",
                     model.comment_lines),
                    ("lines after the last partial, never read",
                     len(model.trailing))] +
                   [("problem %d" % (i + 1), p)
                    for i, p in enumerate(model.problems[:8])])
        for p in model.partials:
            pnode = OutlineNode(
                "partial %d : %s" % (p.index, p.sound_id or "(no name)"),
                kind=outline_mod.CONTAINER, grade=provenance.SUP,
                claim="plaintext.esm-engine",
                detail=counted(len(p.functions), "curve"),
                fields=[("SoundID", p.sound_id or ""),
                        ("nTransforms", len(p.functions))])
            for f in p.functions:
                pnode.add(OutlineNode(
                    f.kind, kind=outline_mod.LEAF, grade=provenance.SUP,
                    claim="plaintext.esm-engine",
                    detail="x%g; %s" % (f.scale, ", ".join(
                        "(%g, %g)" % xy for xy in f.points))[:200],
                    fields=[("rScale", "%g" % f.scale),
                            ("nPoints", len(f.points)),
                            ("mapping", "srcPID %d -> destPID %d, "
                                        "OutputType %d"
                                        % (f.src_pid, f.dest_pid,
                                           f.output_type)),
                            ("GraphPoints", ", ".join(
                                "(%g, %g)" % xy for xy in f.points))]))
            enode.add(pnode)
        root.add(enode)

    def previews(self, obj, ctx=None):
        source = ((ctx.source if ctx else "") or "")
        stem = str(source).replace("\\", "/").rsplit("/", 1)[-1] or "text"
        note = ("%s; %s" % (obj.encoding, obj.encoding_note)
                if obj.mode == "text" else obj.encoding_note)
        return {TEXT: [TextTrack(stem, obj.text(), obj.encoding,
                                 len(obj.lines) if obj.mode == "text"
                                 else len(obj.strings), note, obj)]}
