"""EXPLORE surface. The font export: a game font out as a glyph table and
its picture.

Written 2026-11-15. ``tools.fontexport`` writes an AngelCode `.fnt`, its PNG
and the `.srcfont.json` description, and on request two TrueType files. The
SDK owns every format fact; this module decides only which file to hand it and
where the second file a font needs is, and says which one it used. It imports
no codec (``explorer/test_zz_guard``, rule 3): the two facts it read from
codecs until 2026-12-11 are ``tools.fontexport.arena_holds_font`` and
``criterion_file_atlas``.

**The second file.** Some fonts are two files:

* Burnout 2's tables on PlayStation 2 are in the executable and their pixels
  in the front end's dictionary, `FRONTEND/GLOBAL.DIC`; Burnout 3's
  Japanese build keeps one font's pixels in `DATA/FRONTEND.TXD`, and Legends
  PSP's `BOOT.BIN` keeps six of its seven in
  `PSP_GAME/USRDIR/data/Frontend.txd`. On Xbox and GameCube the Burnout 2
  atlas is compiled into the executable, so no second file is needed.
* Legends DS's `font8x16.raw` finds its characters through a lookup in the
  ARM9 binary, which this project files at `.srcsdk/rom-regions/arm9.bin` in
  the build's folder; `smallfont.chr` shares it.

**Which dictionary, since 2026-12-11.** Whether a file needs one is asked of
the SDK before the export (``dictionary_need``), and which file it is
follows from the disc's own layout (``DICTIONARY``): the disc root is the
folder holding `SYSTEM.CNF` (PlayStation 2) or `PSP_GAME` (PSP), up to
:data:`REACH` folders above the file. Without a disc layout only the
locations the font needs are looked for (``NEED_NAMES``), and the walk up
stops at the opened source's root (``source_root``, or a folder holding this
project's `.srcsdk`). When the file is not there, :class:`NeedsCompanion`
names it for the page to ask.

**Nothing it reads is written over (2026-12-11).** An export whose output
folder is the folder of a file it reads (the font, its dictionary, its ARM9
binary) is refused with ``IN_PLACE`` before anything is written; folders are
compared as the file system compares them (``os.path.samefile``), so a
junction, a substituted drive or a short name is the folder it stands for.

**Refusals, since 2026-12-11.** Every refusal is a :class:`FontRefusal`: the
adapter's ``AdapterError`` shape (title, cause, ``severity="info"``, a
``vocab`` user word, the SDK's class in ``backend_title``) plus a stable
``code`` from :data:`REFUSAL_CODES`, so a headless caller can sort outcomes
without reading sentences. It is still a ``ValueError``, as before.

**Loose files only.** The SDK's font tools read and write files on disk, so
a font inside a disc image or a container is refused here with the way
round it (save it as it is, open the copy); that is this product's gap, not
the font's.

No Qt. Plain values out (``tasks_preview.ExportResult``).
"""
from __future__ import annotations

import os
from dataclasses import dataclass

from . import bootstrap, vocab
from .errors import SEE_LOG, AdapterError
from .tasks_preview import ExportResult, ExportState

bootstrap.import_sdk()

from srcsdk.model import b2font  # noqa: E402
from srcsdk.model import fontexchange_more  # noqa: E402
from srcsdk.tools import fontexport  # noqa: E402

#: Codecs whose file is a whole font, table and atlas. `fpspfont` (the
#: Legends PSP demo's Sony font) since 2026-12-11; an `arena` is a font only
#: when the file says so (:func:`_arena_is_font`).
FONT_CODECS = ("critfont", "domfont", "fntm", "b1font", "fpspfont")
#: Where a disc keeps the dictionary an executable's fonts draw from, by the
#: disc's platform and what the executable lacks: Burnout 2 tables
#: (`tables`) or Criterion fonts compiled in without their atlas
#: (`embedded`). Burnout 2 NTSC-J has both; its `japFont` is in
#: `GLOBAL.DIC` too, so `tables` decides it.
DICTIONARY = {
    ("ps2", "tables"): ("FRONTEND/GLOBAL.DIC", "BURNOUT2/FRONTEND/GLOBAL.DIC"),
    ("ps2", "embedded"): ("DATA/FRONTEND.TXD",),
    ("psp", "embedded"): ("PSP_GAME/USRDIR/data/Frontend.txd",),
}
#: Every dictionary location.
ATLAS_BESIDE = ("FRONTEND/GLOBAL.DIC", "BURNOUT2/FRONTEND/GLOBAL.DIC",
                "DATA/FRONTEND.TXD", "PSP_GAME/USRDIR/data/Frontend.txd")
#: The locations a font's need allows when no disc layout is found
#: (2026-12-11): a Burnout 2 table looks for `GLOBAL.DIC` only.
NEED_NAMES = {"tables": ATLAS_BESIDE[:2], "embedded": ATLAS_BESIDE[2:],
              "glyph-table": ATLAS_BESIDE}
#: Where this project files a DS build's ARM9 binary.
ARM9_BESIDE = (".srcsdk/rom-regions/arm9.bin",)
#: How many folders above the selected file the second file is looked for.
REACH = 4
#: A folder holding this one is a build's root in this project's corpus
#: (`core.corpus.META_DIR`): the walk up for a second file stops there.
SOURCE_MARKER = ".srcsdk"

SENTENCES = {
    "not_loose": "This font is inside a disc image or a container, and the "
                 "font tools read files on disk. Save it as it is, open the "
                 "copy, and export it there.",
    "no_font": "No font was found in this file.",
    "atlas": "This font's pixels are a texture of the front end's "
             "dictionary, %s, which is not on this disc. Choose that file.",
    "atlas_no_disc": "This font's pixels are a texture of the front end's "
                     "dictionary, %s. No disc layout (SYSTEM.CNF or a "
                     "PSP_GAME folder) was found above this file, and the "
                     "dictionary is not in the folders above it. Choose that "
                     "file.",
    "arm9": "This font's characters are a lookup in the build's ARM9 binary "
            "(.srcsdk/rom-regions/arm9.bin), which was not found beside it. "
            "Choose it, or cancel to go on without characters.",
    "in_place_export": "The pair cannot go into the folder the font is in, "
                       "where a file of the same name would replace it: "
                       "choose another folder, so the original stays as it "
                       "is.",
    "in_place_of": "That folder holds %s, which this export reads, and a file "
                   "written there could replace it: choose another folder, so "
                   "the original stays as it is.",
}

#: The machine-readable refusal codes (2026-12-11), with the user word each
#: carries. A headless caller sorts on these; the sentence is for people.
REFUSAL_CODES = {
    "NOT_LOOSE": vocab.UNSUPPORTED,        # inside an image or a container
    "NO_FONT": vocab.UNSUPPORTED,          # the file holds no font
    "NOT_A_FONT": vocab.UNSUPPORTED,       # fontexport.NotAFont
    "IN_PLACE": vocab.INVALID,             # the output would be over an input
    "NEEDS_DICTIONARY": vocab.INCOMPLETE,  # NeedsCompanion, kind "atlas"
    "NEEDS_ARM9": vocab.INCOMPLETE,        # NeedsCompanion, kind "arm9"
    "REFUSED": vocab.INVALID,              # any other refusal the SDK raised
}
EXPORT_TITLE = "Font not exported"


def _sentence(text: str) -> str:
    """The SDK's refusal as a sentence: its first letter capitalized and a
    full stop at the end, nothing else changed."""
    text = (text or "").strip()
    if not text:
        return text
    text = text[0].upper() + text[1:]
    return text if text.endswith((".", "!", "?")) else text + "."


class FontRefusal(AdapterError, ValueError):
    """A font verb refused: nothing was written. ``code`` is one of
    :data:`REFUSAL_CODES`; ``as_dict()`` carries it beside the shape every
    ``AdapterError`` has. ``existing`` names the files an ``EXISTS``
    refusal found."""

    def __init__(self, code: str, sentence: str, title: str = EXPORT_TITLE,
                 backend: str = "", raw: str = "", existing=()) -> None:
        if code not in REFUSAL_CODES:
            raise KeyError(code)
        details = "%s: %s\n\n%s" % (backend or code, raw or sentence, SEE_LOG)
        super().__init__(title, _sentence(sentence), "OK", "Details",
                         details, severity="info",
                         backend_title=backend or code,
                         user_word=REFUSAL_CODES[code])
        self.code = code
        self.existing = tuple(existing)

    def as_dict(self):
        out = super().as_dict()
        out["code"] = self.code
        if self.existing:
            out["existing"] = list(self.existing)
        return out


class NeedsCompanion(FontRefusal):
    """The font needs a second file that was not found beside it.

    ``kind`` is ``"atlas"`` or ``"arm9"``; ``optional`` says whether the
    write can go on without it (an export without characters can);
    ``needed`` names the file or files, the first being the one to show
    first. The GUI asks for the file; a headless caller calls again with
    ``companion=`` or ``without=True``. Unanswered, it is the refusal it
    says it is (``NEEDS_DICTIONARY`` or ``NEEDS_ARM9``)."""

    def __init__(self, kind: str, sentence: str, optional: bool = False,
                 title: str = EXPORT_TITLE, needed=()):
        super().__init__("NEEDS_DICTIONARY" if kind == "atlas"
                         else "NEEDS_ARM9", sentence, title,
                         backend="NeedsCompanion")
        self.kind = kind
        self.sentence = self.cause
        self.optional = optional
        self.needed = tuple(needed) or (ARM9_BESIDE if kind == "arm9"
                                        else ATLAS_BESIDE)
        #: The file dialog's title, and the banner's when it is not answered.
        self.title = ("Choose the dictionary" if kind == "atlas"
                      else "Choose the ARM9 binary")
        self.pattern = ("Dictionaries (*.dic *.txd *.DIC *.TXD);;All files (*)"
                        if kind == "atlas" else
                        "ARM9 binary (*.bin);;All files (*)")


def _refusal(exc: BaseException, title: str) -> FontRefusal:
    """The SDK's refusal, coded."""
    said = str(exc) or type(exc).__name__
    if isinstance(exc, fontexport.NoFontInside):
        code = "NO_FONT"
    elif isinstance(exc, fontexport.NotAFont):
        code = "NOT_A_FONT"
    else:
        code = "REFUSED"
    return FontRefusal(code, said, title, backend=type(exc).__name__,
                       raw=said)


# ----------------------------------------------------- where files are ---
def same_folder(a: str, b: str) -> bool:
    """Whether two folders are one, as the file system says
    (``os.path.samefile``: a junction, a substituted drive or a short name
    is the folder it stands for); a folder that does not exist is compared
    by its resolved path."""
    try:
        return os.path.samefile(a, b)
    except OSError:
        return (os.path.normcase(os.path.realpath(a))
                == os.path.normcase(os.path.realpath(b)))


def _guard(outdir: str, inputs, title: str,
           own: str = "") -> None:
    """Refuse ``IN_PLACE`` when ``outdir`` is the folder of one of
    ``inputs`` (the font first, then its second files). ``own`` is the
    sentence for the font's own folder, when the export's is not it."""
    for n, path in enumerate(p for p in inputs if p):
        if same_folder(outdir, os.path.dirname(os.path.abspath(path))):
            if n == 0:
                raise FontRefusal(
                    "IN_PLACE", own or SENTENCES["in_place_export"], title)
            raise FontRefusal("IN_PLACE", SENTENCES["in_place_of"]
                              % os.path.basename(path), title)


def _stops_here(folder: str, source_root: str | None) -> bool:
    if source_root and same_folder(folder, source_root):
        return True
    return os.path.isdir(os.path.join(folder, SOURCE_MARKER))


def find_beside(path: str, relatives=ATLAS_BESIDE, reach: int = REACH,
                source_root: str | None = None) -> str:
    """The first of ``relatives`` found in the folder of ``path`` or one of
    the ``reach`` folders above it, matched without regard to capitals by
    reading each listing; ``""`` when none is there. The walk stops after
    the opened source's root (``source_root``, or a folder holding
    `.srcsdk`)."""
    folder = os.path.dirname(os.path.abspath(path))
    for _step in range(reach + 1):
        for rel in relatives:
            here = folder
            for part in rel.split("/"):
                try:
                    names = os.listdir(here)
                except OSError:
                    here = ""
                    break
                match = next((n for n in names if n.lower() == part.lower()),
                             None)
                if match is None:
                    here = ""
                    break
                here = os.path.join(here, match)
            if here and os.path.isfile(here):
                return here
        if _stops_here(folder, source_root):
            break
        parent = os.path.dirname(folder)
        if parent == folder:
            break
        folder = parent
    return ""


def disc_root(path: str, reach: int = REACH) -> tuple[str, str]:
    """``(folder, platform)``: the disc root above ``path`` by its own
    layout, the folder holding `SYSTEM.CNF` (``"ps2"``) or a `PSP_GAME`
    folder (``"psp"``); ``("", "")`` when neither is within ``reach``."""
    folder = os.path.dirname(os.path.abspath(path))
    for _step in range(reach + 1):
        try:
            names = {n.lower(): n for n in os.listdir(folder)}
        except OSError:
            names = {}
        if "system.cnf" in names and os.path.isfile(
                os.path.join(folder, names["system.cnf"])):
            return folder, "ps2"
        if "psp_game" in names and os.path.isdir(
                os.path.join(folder, names["psp_game"])):
            return folder, "psp"
        parent = os.path.dirname(folder)
        if parent == folder:
            break
        folder = parent
    return "", ""


def dictionary_need(blob: bytes) -> str:
    """What a file's fonts lack that a dictionary holds: ``"tables"``
    (Burnout 2 tables whose atlas is not compiled in), ``"embedded"``
    (Criterion fonts compiled in without their atlas), ``"glyph-table"``
    (a Criterion font file whose atlas offset is 0, such as Burnout 2
    NTSC-J's `JAPFONT.BIN`), or ``""``. The SDK's own predicates decide it
    (``fontexport.criterion_file_atlas``, ``fontexchange_more``)."""
    own = fontexport.criterion_file_atlas(blob)
    if own:
        return "glyph-table" if own == "table-only" else ""
    tables = b2font.find(blob)
    if tables and fontexchange_more.atlas_in_executable(blob, tables) is None:
        return "tables"
    for offset, font in fontexchange_more.embedded_crit(blob):
        if fontexchange_more.embedded_atlas(blob, offset, font) is None:
            return "embedded"
    return ""


def dictionary_names(path: str, need: str) -> tuple[str, ...]:
    """The dictionary locations ``path``'s disc layout gives for ``need``;
    without a disc layout, those ``need`` allows (:data:`NEED_NAMES`)."""
    _root, platform = disc_root(path)
    return DICTIONARY.get((platform, need), NEED_NAMES.get(need,
                                                           ATLAS_BESIDE))


def resolve_dictionary(path: str, need: str,
                       source_root: str | None = None) -> str:
    """The dictionary file on ``path``'s disc for ``need``, or ``""``: read
    from the disc root when one is found, else looked for above the file,
    no higher than the opened source's root."""
    root, _platform = disc_root(path)
    names = dictionary_names(path, need)
    if root:
        return find_beside(os.path.join(root, "-"), names, reach=0)
    return find_beside(path, names, source_root=source_root)


def atlas_sentence(path: str, need: str) -> str:
    """The question for a dictionary that is not there, saying what is
    true: not on this disc, or no disc layout above the file."""
    root, _platform = disc_root(path)
    names = " or ".join(dictionary_names(path, need))
    return SENTENCES["atlas" if root else "atlas_no_disc"] % names


def _ds_kind(path: str) -> str:
    low = path.replace("\\", "/").lower()
    if low.endswith("/game_data/font8x16.raw"):
        return "sheet"
    row = fontexchange_more.ds_chr_kind(path)
    if row is not None:
        return "chr-mapped" if row[3] else "chr"
    return ""


_ARENA_FONTS: dict = {}


def _arena_is_font(path: str) -> bool:
    """Whether a Neko arena is a font the SDK exports
    (``fontexport.arena_holds_font``). Cached by size and modification time,
    because a page asks on every redraw."""
    try:
        st = os.stat(path)
    except OSError:
        return False
    key = (os.path.normcase(os.path.abspath(path)), st.st_size, st.st_mtime_ns)
    if key not in _ARENA_FONTS:
        try:
            with open(path, "rb") as handle:
                _ARENA_FONTS[key] = fontexport.arena_holds_font(handle.read())
        except OSError:
            _ARENA_FONTS[key] = False
    return _ARENA_FONTS[key]


# -------------------------------------------------------- availability ---
def font_state(locator: str, codec: str | None, route: str) -> ExportState:
    """Whether the font export applies to this page, from what it already
    knows.

    An executable is answered by :func:`executable_state` on the worker; here
    it is *applies, not yet known*."""
    if route == "executable":
        return ExportState(False, "", applies=True)
    if not is_font(locator, codec):
        return ExportState(False, SENTENCES["no_font"], applies=False)
    if not os.path.isfile(locator or ""):
        return ExportState(False, SENTENCES["not_loose"])
    return ExportState(True)


def is_font(locator: str, codec: str | None) -> bool:
    """Whether a page is about a font: its codec, a Legends DS font's path,
    or a loose arena that says it holds one."""
    return (codec in FONT_CODECS or bool(_ds_kind(locator or ""))
            or (codec == "arena" and os.path.isfile(locator or "")
                and _arena_is_font(locator)))


def executable_state(locator: str) -> ExportState:
    """Whether an executable holds fonts the SDK converts (Burnout 2's tables,
    or Criterion fonts compiled in); runs on the worker."""
    if not os.path.isfile(locator or ""):
        return ExportState(False, SENTENCES["not_loose"], applies=False)
    if fonts_in(locator):
        return ExportState(True)
    return ExportState(False, SENTENCES["no_font"], applies=False)


def fonts_in(locator: str) -> str:
    """What an executable's fonts are: ``"tables"`` (Burnout 2's),
    ``"embedded"`` (Criterion fonts compiled in), or ``""``."""
    with open(locator, "rb") as handle:
        blob = handle.read()
    if b2font.find(blob):
        return "tables"
    return "embedded" if fontexchange_more.embedded_crit(blob) else ""


# -------------------------------------------------------------- writes ---
def _rel(path: str, companion: str) -> str:
    try:
        rel = os.path.relpath(companion, os.path.dirname(os.path.abspath(path)))
    except ValueError:
        # Another drive has no relative path, and the export stopped there
        # until 2026-12-25, with the right dictionary chosen.
        rel = os.path.basename(companion)
    return rel.replace("\\", "/")


def _used(path: str, companion: str, sentence: str) -> str:
    """``sentence`` (one ``%s``) about the second file, named relative to
    the font: a whole sentence, so the page prints it as it is."""
    return sentence % _rel(path, companion)


@dataclass(frozen=True)
class ExportPlan:
    """What an export will read, settled before anything is asked
    (:func:`export_preflight`): the dictionary or the ARM9 binary (``""``
    when none), whether characters are left out, and the notes naming them.
    ``companion`` is the one second file, as :func:`export_font` takes it."""

    atlas: str = ""
    arm9: str = ""
    without: bool = False
    said: tuple = ()

    @property
    def companion(self) -> str:
        return self.arm9 or self.atlas


def export_preflight(locator: str, outdir: str,
                     companion: str | None = None, without: bool = False,
                     source_root: str | None = None) -> ExportPlan:
    """Every check of an export that needs no answer, in order, before
    anything is asked or written (2026-12-11): a font inside an image or a
    container (``NOT_LOOSE``), an output folder that is the font's
    (``IN_PLACE``), the second file the disc layout gives (a missing one is
    the ``NeedsCompanion`` question), and an output folder that is that
    file's (``IN_PLACE``). :func:`export_font` runs it first; the page runs
    it on the worker before its TrueType question, which until then came
    first, so a refusal arrived after a question it made pointless."""
    path = locator
    if not os.path.isfile(path or ""):
        raise FontRefusal("NOT_LOOSE", SENTENCES["not_loose"])
    _guard(outdir, (path,), EXPORT_TITLE)
    kind = _ds_kind(path)
    arm9 = atlas = ""
    said = []
    if kind in ("sheet", "chr-mapped"):
        arm9 = companion or find_beside(path, ARM9_BESIDE,
                                        source_root=source_root)
        if arm9:
            said.append(_used(path, arm9, "Characters from %s."))
        elif not without:
            raise NeedsCompanion("arm9", SENTENCES["arm9"], optional=True,
                                 needed=ARM9_BESIDE)
    elif not kind:
        with open(path, "rb") as handle:
            need = dictionary_need(handle.read())
        if need:
            atlas = companion or resolve_dictionary(path, need, source_root)
            if not atlas:
                raise NeedsCompanion("atlas", atlas_sentence(path, need),
                                     needed=dictionary_names(path, need))
            said.append(_used(path, atlas, "Pixels from %s."))
    _guard(outdir, (path, atlas, arm9), EXPORT_TITLE)
    return ExportPlan(atlas or "", arm9 or "", bool(without and not arm9),
                      tuple(said))


def export_font(locator: str, outdir: str, ttf: bool = False,
                companion: str | None = None, without: bool = False,
                source_root: str | None = None) -> ExportResult:
    """*Export font (.fnt and PNG)…*: every font in the file, as pairs
    in ``outdir`` (and the TrueType files with ``ttf``). ``source_root``
    bounds the search for a second file (the GUI passes its game's folder).
    :func:`export_preflight` runs first, so a headless caller meets a
    refusal in the same order as the page does.
    """
    plan = export_preflight(locator, outdir, companion, without, source_root)
    path = locator
    try:
        written, notes = fontexport.build(path, outdir,
                                          atlas=plan.atlas or None,
                                          arm9=plan.arm9 or None, ttf=ttf,
                                          force=True)
    except ValueError as exc:
        raise _refusal(exc, EXPORT_TITLE) from exc
    files = tuple(os.path.join(outdir, name) for name, _size in written)
    return ExportResult("font", files, outdir,
                        " ".join(list(plan.said) + [n for n in notes
                                                    if "glyph" in n][:4]))
