"""
srcsdk.core.role — is this the game, or is it something that explains the game?

The Explorer should primarily expose **Burnout content**, not every file the SDK
can read. Both belong in the SDK; they do not belong in the same list.

    CONTENT     shipped as part of the game — models, textures, audio, video,
                worlds, tracks, cars, the executable, the disc it came on
    EVIDENCE    helps understand the game and was never in it — DWARF, MAP and
                PDB files, symbol databases, Value Database CSVs, community
                patches, research notes, documentation, runtime traces
    SYSTEM      shipped, and the platform's rather than Criterion's — boot
                configuration, IOP modules, Sony/Microsoft libraries. A save
                icon used to be listed here and is not one: the container is
                Sony's and the model, animation and texture inside it are the
                game's, which is why a codec claim outranks that subsystem in
                `of_path`.
    FOREIGN     neither: an archive, a screenshot, a spreadsheet someone left in
                the folder

**Evidence enriches content; it never competes with it.** A person browsing
textures must not be shown DWARF files. A person opening a model must get every
benefit DWARF can give them. That is one rule with two consequences, and it only
works if the two categories are distinguishable *before* anything is opened --
which is what this module is for.

Why a separate module rather than a field on `core.formats`
------------------------------------------------------------
Because most evidence is not in the format catalog and never will be. A `.MAP`
link map, a `.pnach` patch, an `.sqlite` correlation database and a `.md`
research note are all evidence, and none of them is a Burnout asset format. A
catalog of the game's formats is the wrong place to enumerate the things that
are not the game.

Stdlib-only.
"""
import os

CONTENT = "content"
EVIDENCE = "evidence"
SYSTEM = "system"
FOREIGN = "foreign"
UNKNOWN = "unknown"

#: Ordered as they should appear in any listing that groups by role: what the
#: game is, then what explains it, then the platform's, then everything else.
ROLES = (CONTENT, EVIDENCE, SYSTEM, FOREIGN, UNKNOWN)

#: Subsystems in `core.formats` that are the platform's rather than the game's.
_SYSTEM_SUBSYSTEMS = ("system",)

#: Extensions that are evidence about a build, whatever else they look like.
#: Keyed by extension because that is all that is available before opening.
_EVIDENCE_EXT = {
    ".map": "a linker map: symbol names and addresses, produced by the build",
    ".sym": "a symbol file",
    ".pdb": "a Microsoft program database",
    ".dbg": "a detached debug image",
    ".sqlite": "a correlation or symbol database this project built",
    ".db": "a database this project built",
    ".pnach": "a PCSX2 patch: someone's statement about what an address does",
    ".csv": "tabulated parameters, usually the Value Database",
    ".md": "research notes",
    ".txt": "notes",
    ".log": "a captured run",
    ".trace": "a runtime trace",
    ".c": "decompiled or reconstructed source",
    ".h": "reconstructed headers",
    ".cpp": "reconstructed source",
    ".idb": "an IDA database",
    ".gzf": "a Ghidra export",
    ".rep": "a recorded session",
}

#: Files that are evidence by *name*, whatever their extension. A build's link
#: map is often named for its executable.
_EVIDENCE_STEMS = ("readme", "notes", "changelog", "symbols", "linkmap")

#: Neither the game nor evidence about it.
_FOREIGN_EXT = {
    ".zip": "an archive", ".rar": "an archive", ".7z": "an archive",
    ".gz": "an archive", ".tar": "an archive", ".cab": "an archive",
    # Kept foreign on 2026-10-23 by the rule (a JPEG a game ships is
    # content; a stray file is not): the corpus's only two are `BURNOUT3.JPG`,
    # the coverdisc launcher's title panel on the Burnout 3 Xbox demo discs
    # (`formatregistry` `.jpg`, `DEMO_INTELLIGENCE_REPORT.md` §7.1), and no
    # game ships one. `codecs.jpeg` still reads them by signature.
    ".jpg": "a photograph or scan", ".jpeg": "a photograph or scan",
    ".gif": "an image that is not a game asset",
    ".bmp": "an image that is not a game asset",
    ".pdf": "a document", ".doc": "a document", ".docx": "a document",
    ".xls": "a spreadsheet", ".xlsx": "a spreadsheet",
    ".json": "structured data this project wrote",
    ".ini": "configuration this project wrote",
    ".lnk": "a shortcut", ".url": "a shortcut",
    ".exe": "a tool", ".dll": "a library", ".py": "a script",
}


class Role(object):
    """One classification and the sentence explaining it."""

    __slots__ = ("role", "why", "witness")

    def __init__(self, role, why, witness):
        self.role = role
        self.why = why
        #: What decided it: `catalogue`, `extension`, `filename`, `default`.
        #: A caller ranking two answers needs to know which is stronger, for
        #: the same reason `formats.describe` reports `how`.
        self.witness = witness

    @property
    def is_content(self):
        return self.role == CONTENT

    def __eq__(self, other):
        return isinstance(other, Role) and other.role == self.role

    def __ne__(self, other):
        return not self.__eq__(other)

    def __repr__(self):
        return "Role(%s, %s)" % (self.role, self.witness)


def of_path(path):
    """The role of one file, from its name alone. Never raises.

    Name alone on purpose: this decides whether a file belongs in a listing,
    and a listing cannot afford to open every file to find out. Where the
    answer would be wrong, `of_content` refines it once something *is* open.
    """
    name = os.path.basename(path or "")
    stem, ext = os.path.splitext(name)
    ext = ext.lower()
    low = stem.lower()

    if ext in _EVIDENCE_EXT:
        return Role(EVIDENCE, _EVIDENCE_EXT[ext], "extension")
    if low in _EVIDENCE_STEMS:
        return Role(EVIDENCE, "named as project notes rather than as an asset",
                    "filename")
    if ext in _FOREIGN_EXT:
        return Role(FOREIGN, _FOREIGN_EXT[ext], "extension")

    # **An executable is the game, and that outranks the catalog's
    # subsystem grouping.** `core.formats` files `.elf` under `system`
    # alongside `.irx` and `.cnf` — a sensible grouping for a *format*
    # catalog and the wrong answer here, because `SLUS_204.97` is
    # Criterion's code and `GTFSDVD.IRX` is Sony's. The reader layer saying
    # "this is a program image I load" is the stronger statement, so it is
    # asked first. Which extensions those are comes from the readers, so a
    # reader for a fourth container makes its files content without this
    # module being edited.
    if ext and ext.lstrip(".") in _container_extensions():
        return Role(CONTENT, "an executable: the game itself", "extension")

    from . import formats
    fmt = formats.by_ext(ext) if ext else None
    if fmt is not None:
        if fmt.subsystem in _SYSTEM_SUBSYSTEMS:
            # **A codec reading the format outranks the catalog's subsystem,
            # for the same reason the reader layer does two branches above.**
            # `system` groups by whose *format* it is; this module answers
            # whose *bytes* they are, and the two part company exactly where
            # Criterion authored an asset in a format Sony defined. A PS2 save
            # icon is the case: the container is Sony's and the model, the
            # animation and the 128x128 texture inside it are the game's. The
            # `.icn` row is also the one this rule was written for — it
            # reached CONTENT through the codec branch below until the
            # catalog gained a row for it, and a catalog entry describing
            # a file better must not demote it.
            #
            # Measured over the whole registry: **2 of 30 codec-claimed
            # extensions are filed under a system subsystem** — `.icn` and
            # `.ico`, both read by `codecs.icn`. `.cnf`, `.irx` and the rest
            # of that subsystem are claimed by no codec and are unaffected.
            owner = _codec_for(ext)
            if owner is not None:
                return Role(CONTENT, "%s -- the platform's format, and the %s "
                                     "codec reads what Criterion authored in "
                                     "it" % (fmt.label, owner), "codec")
            return Role(SYSTEM, "%s -- the platform's format, shipped with the "
                                "game rather than authored for it" % fmt.label,
                        "catalogue")
        return Role(CONTENT, fmt.label, "catalogue")

    described = formats.describe(path) if path else None
    if described is not None:
        return Role(CONTENT, "%s -- identified by filename convention"
                             % described[0], "filename")

    # **A codec claiming an extension is content, even where the catalog is
    # silent.** The self-audit reports `.icn`, `.old` and `.ps2` rebuilding
    # byte-exact through `png`, `rwstream` and `texdict` — three extensions no
    # catalog row names. Asking the registry as well as the catalog is what
    # stops the SDK calling a file it can round-trip "unknown".
    owner = _codec_for(ext)
    if owner is not None:
        return Role(CONTENT, "read by the %s codec, though the catalog has "
                             "no entry for this extension" % owner, "codec")

    # A PlayStation executable carries its serial as its whole filename.
    if _looks_like_a_serial(name):
        return Role(CONTENT, "a PlayStation executable, named by its serial",
                    "filename")
    return Role(UNKNOWN, "nothing names this file", "default")


def _codec_for(ext):
    """The codec that declares `ext`, or None. Registry, never a copy."""
    if not ext:
        return None
    try:
        from ..codecs import base as codec_base
        for codec in codec_base.registry():
            if ext in codec.ext:
                return codec.name
    except Exception:                                       # noqa: BLE001
        pass
    return None


def _container_extensions():
    try:
        from ..bin import container
        return frozenset(r.name.lower() for r in container.READERS)
    except Exception:                                       # noqa: BLE001
        return frozenset()


def of_content(path, executable=None, asset=None):
    """The role, refined by what was actually opened.

    An executable is content whatever it is called, which matters because a
    PS2 executable has no extension and an Xbox one is always `default.xbe`.
    """
    if executable is not None and getattr(executable, "ok", False):
        return Role(CONTENT, "an executable: the game itself", "content")
    return of_path(path)


def _looks_like_a_serial(name):
    """`SLUS_204.97`, `SLES_510.44` — a Sony executable filename."""
    head = name.split("_")[0].split(".")[0].upper()
    return "_" in name and head in _serial_prefixes()


def _serial_prefixes():
    """The Sony serial prefixes, from the corpus rather than from a list here.

    `openable.executable_patterns()` already derives the file dialog's serial
    patterns this way, for the same reason: a prefix typed into two modules is
    a prefix that will be added to one of them.
    """
    try:
        from . import openable
        out = set()
        for pat in openable.executable_patterns():
            head = pat.strip("*").split("_")[0].split(".")[0].upper()
            if head.isalpha() and len(head) == 4:
                out.add(head)
        if out:
            return frozenset(out)
    except Exception:                                       # noqa: BLE001
        pass
    return frozenset(("SLUS", "SLES", "SLPS", "SLPM", "SLKA", "SCUS", "SCES",
                      "SCPS", "SLED", "SCED", "PBPX", "PAPX"))


def group(paths):
    """`{role: [path]}` for a listing, in `ROLES` order. Deterministic."""
    import collections
    out = collections.OrderedDict((r, []) for r in ROLES)
    for p in paths:
        out[of_path(p).role].append(p)
    return collections.OrderedDict((r, v) for r, v in out.items() if v)


def content_only(paths):
    """Just the game. What a browsing view should show by default."""
    return [p for p in paths if of_path(p).role == CONTENT]
