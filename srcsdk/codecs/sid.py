"""srcsdk.codecs.sid — the symbol table for `.sgd` (`.sid`).

**The one thing Generation 0 has that Generation 1 lost.** `.sgd` is read by
`LoadGameData` straight into fixed-size buffers with hardcoded strides and
addresses every entity by index, which is the right decision on a 32 MB console
and destroys every name a designer typed. The exporter wrote the names into a
second file, index-parallel to the first, **which the game never opens** — a
32-byte name on every record would have cost roughly 220 KB of console RAM per
segment for data nothing reads. Nothing in Burnout 2 inherited the role: neither
`.bgd` nor any later format carries a single human name.

Full investigation, including the three independent refutations of every runtime
hypothesis: `Reversing/Documentation/SID_FORENSICS.md`. This codec implements
what that report measured; it adds no new claim about the format.

## Layout, measured on all 159

    +0x000   256 bytes    LightWave source path, NUL-padded
    +0x100   N x 32       name slots, NUL-terminated, NUL-padded
    +end     0 or more    a trailing block of IEEE floats (129 files have one,
                          30 do not); not slot-aligned

The slot table is one unbroken run in every file tested — the classifier finds
exactly two runs in `EU21.SID`, 6,956 name slots and then float data, never an
interleaving. So the run ends at the first thirty-two bytes that are not a
NUL-terminated printable name, and that boundary is a measurement rather than a
field: **no count is stored anywhere in the file.**

## Why `strcpy` residue is decoded rather than stripped

A slot may hold **two** NUL-separated tokens. In 55 of 55 cases in `EU21.SID`,
the second matches another name in the same file at exactly the same character
offset — a `strcpy` into a 32-byte buffer nobody cleared. So the tail of a
*previous, longer* name survives on the shipped disc, and renaming an object
left a fossil:

    'E2TXspl9'  + 'spl'   overwrote something shaped like 'E2TON10X8spl'
    'E2TFspl9'  + '2'     overwrote something shaped like 'Trigger 12'

`Slot.residue` carries it. This is authoring history that exists nowhere else,
and a reader that trimmed at the first NUL would silently discard it.

## `Slot.residue` is lossy for WRITING, and the register says so

`residue` joins a slot's remaining NUL-separated tokens with a space, which
throws away **where inside the slot each token began** — and that offset is the
whole forensic claim above: a residue is evidence of a `strcpy` fossil *because*
it matches another name at exactly the same character offset. So the model
cannot state the datum its own reasoning uses.

Nothing writes `.sid`, so no byte is at risk today, and the register owns the
measurement rather than this docstring repeating it:
`validate/fidelity.py`, verdict `FUTURE_RISK`. Independently confirmed here over
all 1,228,490 slots — **2,028 (0.17%) cannot be rebuilt from `(name,
residue)`** and 846 more have an ambiguous join. A writer built on this model
must carry the slot bytes.

## What the file does NOT say

**Which `.sgd` record a slot names.** `.sid`'s `Node` count equals `.sgd`'s
header count slot 1 on 159 of 159 files, and the total name count is *less* than
the sum of `.sgd`'s twelve counts on 159 of 159 and greater on 0 — so the two
are index-parallel and `.sid` names a **subset**. Joining a slot to a record is
a cross-file operation over two formats, which makes it the relationship layer's
job and not a codec's. `codecs/sgd.py` locates every block; this locates every
name; the join belongs above both.

Stdlib-only.
"""
import collections
import struct

from .base import Codec, register
from ..bin.binio import BinaryError
from ..core import outline as outline_mod
from ..core import provenance
from ..core import spans as spans_mod
from ..core.outline import OutlineNode
from ..validate.framework import Checker

#: `char sourcePath[256]` — the LightWave scene this track was exported from.
PATH_SIZE = 256

#: One name slot. The 32 is what makes the `strcpy` residue possible.
SLOT_SIZE = 32

#: A file has to hold the path and at least one slot to be one of these.
MIN_SIZE = PATH_SIZE + SLOT_SIZE

#: Slot text is ASCII a designer or an exporter typed. A byte outside this range
#: ends the run, which is how the float tail is found without a count.
_PRINTABLE = frozenset(range(32, 127))

CLAIMS = (
    provenance.Claim(
        "sid.layout",
        "A 256-byte LightWave source path, then 32-byte NUL-terminated name "
        "slots, then an optional block of floats. No count is stored.",
        provenance.OBS, ("Burnout 1 Xbox retail; two PS2 demos",),
        "159 of 159 files open with a NUL-padded path ending in .lwo and "
        "continue with one unbroken run of name slots; the run ends at the "
        "float block on the 129 files that have one and at EOF on the 30 that "
        "do not.",
        "python -m unittest srcsdk.tests.test_sid",
        witnesses=(provenance.BURNOUT, provenance.REVERSED)),
    provenance.Claim(
        "sid.parallel",
        "A .sid is index-parallel to its same-stem .sgd and names a subset of "
        "its records.",
        provenance.OBS, ("Burnout 1 Xbox retail; two PS2 demos",),
        "'Node' count equals .sgd header count slot 1 on 159 of 159; total "
        "names are fewer than the sum of .sgd's twelve counts on 159 of 159 "
        "and more on 0 of 159. Every file has a same-stem .sgd; none has any "
        "other same-stem sibling.",
        "python -m unittest srcsdk.tests.test_sid",
        witnesses=(provenance.BURNOUT, provenance.REVERSED)),
    provenance.Claim(
        "sid.residue",
        "A slot's bytes after its terminator are the tail of the name it "
        "replaced, not padding.",
        provenance.OBS, ("Burnout 1 Xbox retail",),
        "55 of 55 two-token slots in EU21.SID have a second token matching "
        "another name in the same file at exactly the same character offset -- "
        "a strcpy into an uncleared 32-byte buffer. Trimming at the first NUL "
        "would discard authoring history that exists in no other artifact.",
        "python -m unittest srcsdk.tests.test_sid",
        witnesses=(provenance.BURNOUT, provenance.REVERSED)),
)

#: One name slot: where it is, what it says, and what it overwrote.
Slot = collections.namedtuple("Slot", "index offset name residue")


class SymbolTable(object):
    """One `.sid`: a source path, a run of names, and a carried float tail."""

    __slots__ = ("blob", "source_path", "slots", "tail_offset")

    def __init__(self):
        self.blob = b""
        #: `Objects\\Tracks\\Europe\\City1\\eurocity1.lwo` — the LightWave
        #: scene. Ten distinct paths across the whole population; they are
        #: Criterion's track art tree, and nothing else in the corpus states it.
        self.source_path = ""
        self.slots = ()
        #: Where the name run stops. `len(blob)` when there is no float tail.
        self.tail_offset = 0

    @property
    def tail_size(self):
        return max(len(self.blob) - self.tail_offset, 0)

    def names(self):
        return [s.name for s in self.slots]

    def kinds(self):
        """`{kind: count}` by the exporter's own naming convention.

        The leading word of a default name — `Node`, `Trigger`, `Checkpoint`,
        `Hotspot`, `TrafficLight`, `ReplayCamera` — is the class
        `gamedata.cpp` declares. Anything else is grouped under `(custom)`,
        because a designer typing `warning end of bridge` over `Trigger 12` is
        the measurement worth keeping, and guessing which class they meant
        would destroy it.
        """
        out = collections.Counter()
        for s in self.slots:
            head = s.name.split()[0] if " " in s.name else s.name
            out[head if head.isalpha() and head[:1].isupper()
                else "(custom)"] += 1
        return dict(out)

    def edited(self):
        """Slots whose previous name is still readable underneath."""
        return [s for s in self.slots if s.residue]

    def __repr__(self):
        return "SymbolTable(%r, %d names)" % (self.source_path,
                                              len(self.slots))


def _slot(blob, offset):
    """`(name, residue)` if these 32 bytes are a name slot, else None.

    **The residue is not contiguous with the name and a first version of this
    assumed it was.** `USA29.SID` opens `Racing Line\\0\\0\\0gle1\\0...` — the
    replaced name was longer *and* the `strcpy` terminator sits three bytes in
    front of what survived, so the bytes between are NUL. Reading
    `raw[end + 1:]` and testing it for printability rejected the slot, which
    rejected the whole file: four `.sid` refused outright and every other file
    stopped its run at the first edited slot, losing 653,099 names.

    So the slot is split on NUL into tokens: the first is the name, the rest
    are what it overwrote.
    """
    raw = blob[offset:offset + SLOT_SIZE]
    if len(raw) < SLOT_SIZE:
        return None
    tokens = [t for t in raw.split(b"\0") if t]
    if not tokens or raw[0:1] == b"\0":
        return None                     # empty or unterminated: not a slot
    if not all(c in _PRINTABLE for t in tokens for c in t):
        # Not text. The run has ended and this is the float block, which is
        # how the tail is found without a stored count.
        return None
    if raw.find(b"\0") <= 0:
        return None                     # no terminator inside the slot
    return (tokens[0].decode("latin1"),
            " ".join(t.decode("latin1") for t in tokens[1:]))


@register
class SidCodec(Codec):
    name = "sid"
    ext = (".sid",)
    #: No magic. The file opens with a path, and a path is not a signature --
    #: `sniff` tests the *shape* instead, which is the honest strength of
    #: evidence here and is why this codec does not claim files it has not
    #: recognized.
    platform = "any"
    claims = CLAIMS

    def sniff(self, blob):
        if len(blob) < MIN_SIZE:
            return False
        path = blob[:PATH_SIZE]
        end = path.find(b"\0")
        if end <= 0 or not all(c in _PRINTABLE for c in path[:end]):
            return False
        if path[end:].strip(b"\0"):
            return False                # the path field must be NUL-padded
        return _slot(blob, PATH_SIZE) is not None

    def parse(self, blob, ctx=None):
        if len(blob) < MIN_SIZE:
            raise BinaryError(
                "a symbol table is at least a %d-byte path and one %d-byte "
                "slot; this one is %d bytes"
                % (PATH_SIZE, SLOT_SIZE, len(blob)), offset=0, path="sid/size")
        raw = blob[:PATH_SIZE]
        end = raw.find(b"\0")
        if end <= 0 or not all(c in _PRINTABLE for c in raw[:end]):
            raise BinaryError(
                "the first %d bytes are not a NUL-terminated source path"
                % PATH_SIZE, offset=0, path="sid/sourcePath")
        obj = SymbolTable()
        obj.blob = blob
        obj.source_path = raw[:end].decode("latin1")
        slots = []
        at = PATH_SIZE
        while at + SLOT_SIZE <= len(blob):
            got = _slot(blob, at)
            if got is None:
                break                   # the run has ended; the rest is floats
            slots.append(Slot(len(slots), at, got[0], got[1]))
            at += SLOT_SIZE
        if not slots:
            raise BinaryError(
                "no name slot follows the source path, so this is not a "
                "symbol table", offset=PATH_SIZE, path="sid/slots")
        obj.slots = tuple(slots)
        obj.tail_offset = at
        return obj

    def validate(self, obj, ctx=None):
        c = Checker(self.name)
        c.error(bool(obj.source_path), "SOURCE_PATH",
                "the file states no source path", claim="sid.layout")
        c.warn(obj.source_path.lower().endswith(".lwo"), "SOURCE_IS_LWO",
               "the source path is %r, which is not a LightWave object -- "
               "every file measured names a .lwo" % obj.source_path,
               claim="sid.layout")
        c.error(bool(obj.slots), "SLOTS",
                "no name slots were located", claim="sid.layout")
        # **The tail is floats, and a tail that is a whole number of slots
        # would mean the run stopped early.** 32 is the slot size; a tail
        # divisible by it is the one shape that would make this parse
        # ambiguous, so it is reported rather than assumed away.
        c.note("TAIL",
               "%d bytes follow the last name slot%s"
               % (obj.tail_size,
                  " and are a multiple of the slot size, so the run may have "
                  "stopped early" if obj.tail_size
                  and obj.tail_size % SLOT_SIZE == 0 else ""),
               claim="sid.layout")
        edits = obj.edited()
        c.note("EDITED_SLOTS",
               "%d of %d slots still hold the tail of the name they replaced"
               % (len(edits), len(obj.slots)), claim="sid.residue")
        c.unmodelled(obj.tail_size,
                     "the trailing float block; no record has been located "
                     "inside it")
        c.count("names", len(obj.slots))
        c.count("edited_slots", len(edits))
        c.count("bytes_total", len(obj.blob))
        return c.done()

    def spans(self, obj, blob, ctx=None):
        led = spans_mod.SpanLedger(len(blob), self.name)
        led.own(0, PATH_SIZE, "sid/sourcePath", grade=provenance.OBS,
                claim="sid.layout", editability=spans_mod.EDITABLE,
                detail="LightWave scene: %s" % obj.source_path)
        if obj.slots:
            led.own(PATH_SIZE, obj.tail_offset - PATH_SIZE, "sid/names",
                    grade=provenance.OBS, claim="sid.layout",
                    editability=spans_mod.EDITABLE,
                    detail="%d x 32-byte name slot" % len(obj.slots))
        return led.seal(owner="sid/(trailing floats)")

    def outline(self, obj, ctx=None):
        kinds = obj.kinds()
        root = OutlineNode(
            "symbol table (%d names)" % len(obj.slots),
            kind=outline_mod.CONTAINER, offset=0, size=len(obj.blob),
            grade=provenance.OBS, claim="sid.parallel",
            detail="the names LoadGameData discards; index-parallel to the "
                   "same-stem .sgd",
            fields=([("source", obj.source_path),
                     ("names", len(obj.slots)),
                     ("edited slots", len(obj.edited())),
                     ("trailing floats", "%d bytes" % obj.tail_size)]
                    + [("%s" % k, v) for k, v in
                       sorted(kinds.items(), key=lambda kv: -kv[1])[:8]]))
        root.children.append(OutlineNode(
            "sourcePath", kind=outline_mod.LEAF, offset=0, size=PATH_SIZE,
            grade=provenance.OBS, claim="sid.layout",
            detail=obj.source_path))
        names = OutlineNode(
            "names", kind=outline_mod.CONTAINER, offset=PATH_SIZE,
            size=obj.tail_offset - PATH_SIZE, grade=provenance.OBS,
            claim="sid.layout",
            detail="%d slots of %d bytes" % (len(obj.slots), SLOT_SIZE),
            fields=[(str(s.index), s.name) for s in obj.slots[:64]])
        root.children.append(names)
        edits = obj.edited()
        if edits:
            root.children.append(OutlineNode(
                "renamed objects (%d)" % len(edits), kind=outline_mod.LEAF,
                offset=PATH_SIZE, size=obj.tail_offset - PATH_SIZE,
                grade=provenance.OBS, claim="sid.residue",
                detail="the tail of the previous name survives in the slot",
                fields=[("%d %s" % (s.index, s.name), "over ...%s" % s.residue)
                        for s in edits[:32]]))
        if obj.tail_size:
            root.children.append(OutlineNode(
                "trailing floats (not modeled)", kind=outline_mod.RAW,
                offset=obj.tail_offset, size=obj.tail_size,
                grade=provenance.UNK,
                detail="%d bytes, %d IEEE floats; no record located"
                       % (obj.tail_size, obj.tail_size // 4)))
        return root


def floats(obj, endian="<"):
    """The trailing block as floats, for a caller that wants to look at it.

    Deliberately **not** part of the model: nothing has located a record inside
    this block, so the values are offered as numbers and never as fields.
    """
    n = obj.tail_size // 4
    if not n:
        return ()
    return struct.unpack_from(endian + "%df" % n, obj.blob, obj.tail_offset)
