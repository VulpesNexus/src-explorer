"""
srcsdk.knowledge.entities — the cars and tracks a person sees in a game folder.

A person thinks in cars and tracks; a game folder holds files. The 2026-09-04
product model asked the shell to *"present the kind (a Car) with its files
underneath, not the file"*, and the layout relation producer already groups
each car's and each track's files under a folder node
(``relations_asset.LayoutRelations``). What was missing is an answer a page
can be built on: which entities this build has, which files each one gathers,
what each file is for, and an identity that cannot collide with the same
folder name in another direction, build, or title.

The identity is **scoped**. ``relations`` names a group ``asset:DSTL``; the
forward and reverse ``DSTL`` folders and every other build's ``DSTL`` share
that name. An entity id here carries the build key
(``core.buildid.BuildRef.key``: title, platform, region, identifier), the
kind, the code, and for a track the direction, so it is the same string only
for the same thing (SRC Explorer redesign program 2026-10-22, finding R-06).

**The folders choose the rule, not the build's name** (2026-12-23). A build
SRC cannot name (a modified disc, an unlisted prototype) keeps its cars where
its engine reads them, so :data:`RULES` is matched against the folders
themselves. Until then the rule was picked by title and platform, which left
every GameCube, PSP, Xbox 360, and DS build, Burnout 2 on Xbox, and any
modified executable without cars or tracks. A root with none of these folders
answers with an empty census and says so.

**A root is a game folder or a disc image** (2026-12-23). An image is listed
from the one walk ``core.discfs`` makes, so a car on a disc is the same car as
in the extracted folder; its files are addressed ``image!/path``
(``core.locator``).

What each file is for comes from the SDK's own description of it
(``core.formats.describe``), not from a table here, so a format the SDK learns
to describe better is described better on the entity page too.

Display names come from the disc's own text, through ``knowledge.gamenames``,
which knows how each engine gets from a car or a track to its string. An
entity the disc does not name keeps an empty ``name`` and a page shows the
code. Two project records disagree with the decoded text and are kept as
disagreements, not followed:
``registration.py`` calls ``CTYS`` *Palm Bay Marina* (the text says *Palm Bay
Heights*; *Palm Bay Marina* is ``CTYL``), and ``MIGRATION_DEMONSTRATION.md``
calls ``SPORT`` *Saloon* and ``HOTROD`` *Old Muscle* (the text says *Sport*
and *Hot Rod*).

Stdlib-only, and cheap: one directory listing per entity folder, and the only
files opened are the boot executable, which ``buildid`` hashes for the scope,
and the one or two that hold the names (0.01 to 0.3 s, measured 2026-12-23 over
every held build).
"""
from __future__ import annotations

import os
import posixpath
from dataclasses import dataclass, field, replace

from . import gamenames

#: Kinds an entity can be.
CAR = "car"
TRACK = "track"
#: A vehicle nobody drives: one of the traffic, or on DS the model a rival
#: has. ``Census.others`` holds them, apart from the cars.
TRAFFIC = "traffic"
RIVAL = "rival"

#: Track directions, as the folders spell them and as a person reads them.
DIRECTIONS = (("FORWARD", "forward"), ("REVERSE", "reverse"))

#: Where a build's game files start: the top of the disc, a PSP disc's
#: ``PSP_GAME/USRDIR``, or a DS cartridge's ``game_data``.
#:
#: A demo disc keeps the game one folder further down, under a name of its
#: own (:func:`_bases`): ``BURNOUT2`` holds Burnout 2 on SLED-51211 and
#: Burnout Revenge on the 2005-06-21 demo, and the Legends demo of 2005-07-08
#: is in ``PSP_GAME/USRDIR/BURNOUT`` beside nine other games.
BASES = ("", "PSP_GAME/USRDIR", "GAME_DATA")

#: ``(cars folder, tracks folders, rule)``, first match wins.
#:
#: * ``folders`` -- Burnout 2: one subfolder per car; under each tracks folder
#:   one subfolder per direction (``FORWARD``, ``REVERSE``), then one per
#:   track code. On Xbox a track is spread over four folders: the worlds are
#:   in ``TRACKS0`` or ``TRACKS1`` and the ``.PSS`` in ``TRACKPSS``, named by
#:   its code and not in a subfolder.
#: * ``playcars`` -- Burnout 1: one subfolder per car, which holds
#:   ``<name>.CFG`` (``GLOBAL`` holds shared textures and is not a car), the
#:   car's front-end model ``<CAR>.PCF`` (PS2) beside it; tracks are
#:   ``TRACKS/<code>/`` and ``TRACKS/REV/<code>/``, the second read as the
#:   reverse direction from the folder's name.
#: * ``classes`` -- Burnout 3, Revenge, Dominator, Legends on PSP:
#:   ``PVEH/<class>/`` (``VEHICLES/<class>/`` in the Burnout 3 demos and the
#:   2004-06 prototypes) holds the vehicles, one file stem per vehicle
#:   (``CAR1.BGV``, ``CAR1.HWD``, ``CAR1.LWD``); Revenge adds a region level
#:   (``PVEH/HIGH/US/CAR1A.BGV``). A car is a stem with a ``.BGV`` (*Vehicle
#:   container (B3+)*, the file ``vehiclenames`` calls the vehicle's
#:   carrier); a stem with only a ``.BTV`` (*Vehicle container, earlier
#:   generation*) is not in the car roster: it is of the traffic. Tracks
#:   are ``TRACKS/<region>/<code>_<variant>/``, the path
#:   ``CreateTrackPathFromID`` composes (``model.tracklist``); the variant
#:   (``V1``, ``V2``) is kept as the folder spells it, because what it means
#:   in the game was not measured here.
#: * ``flat`` -- Legends on DS: ``CARS/<car>.*`` in one folder and one folder
#:   per track.
RULES = (
    ("RACECARS", ("TRACKS", "TRACKS0", "TRACKS1", "TRACKPSS"), "folders"),
    ("PLAYCARS", ("TRACKS",), "playcars"),
    ("PVEH", ("TRACKS",), "classes"),
    ("VEHICLES", ("TRACKS",), "classes"),
    ("CARS", ("TRACKS",), "flat"),
)

#: What follows a car's own stem in the name of a file that is also that
#: car's: Dominator PSP's second body (``CAR1_HD.BGV``), Xbox 360 Revenge's
#: two engine sounds (``CAR1AA.GIN``, ``CAR1AD.GIN``), and the DS
#: high-detail model (``CAR_HIGH.EFF``).
SUFFIXES = {".BGV": ("_HD",), ".GIN": ("A", "D"), ".EFF": ("_HIGH",)}

#: ``{rule: ((folder beside the cars folder, kind), ...)}`` of the vehicles
#: nobody drives (2026-12-25, every held build). Under ``classes`` they need
#: no folder: a stem with a ``.BTV`` and no ``.BGV`` is one, in the class
#: folders themselves (Burnout 3 and Legends on PSP) or in ``TRAF`` (Revenge
#: and Dominator); the executable opens ``.btv`` as the traffic vehicle model
#: (*B3_VEHICLE_CONSUMER_MAP.md*, ``0x309450``).
OTHERS = {
    "playcars": (("TRAFCARS", TRAFFIC),),
    "folders": (("TRAFFIC", TRAFFIC),),
    "flat": (("ENEMY", RIVAL), ("TRAFFIC", TRAFFIC)),
}
#: What follows a stem in the names of its models for farther away, on DS.
FARTHER = ("_LOD", "_LOD2")
#: Burnout 1 and 2 keep all their traffic in one file, so it is one entity
#: and has this for a name; on Burnout 1 Xbox each vehicle has a folder.
LIBRARY = ".TRA"
LIBRARY_NAME = "Traffic"


#: Where the five retail Burnout 2 PS2 builds keep their car text and codes, for
#: renaming a car (``tools.b2carname``) and for its handling row, pinned by the
#: boot executable's SHA-256 because the addresses are this one build's. Names
#: to show come from ``gamenames``, which finds the same strings in any build.
#: Decoded 2026-10-22 from the retail NTSC-U executable, and checked by
#: reading the same pointers again: the
#: text initializer's English array, the 22-pointer car code table the path
#: builder reads (``sRaceCarNames``), car text ids 513 + slot, and track text
#: ids 439 + ETrackID forward and 454 + ETrackID reverse (the results screen
#: adds 0x1B7 to ``gTrack.meTrackID``; ``maTracks`` rows join the same ids).
#: A build not listed here cannot be written to.
#:
#: **All five retail PS2 builds** (2026-10-23): the same 22 car and 30 track
#: pointer runs, five language arrays each, are in the other four
#: executables, and every car name was read back through each build's own
#: pointers and matches. The strings
#: and their budgets are the same in all five; the addresses are each
#: build's. ``arrays`` are the five language arrays (836 pointers; 840 on
#: NTSC-J), used to find which car strings other text ids reuse.
NAME_TABLES = {
    "bed1d795f3a6330795b5f23b5ea9aad1ad757bd4c6e8715069632e9ff061662a": {
        "boot": "SLUS_204.97", "text": 0x002B3750, "codes": 0x002D21E0,
        "cars": 22, "car_text": 513, "forward_text": 439,
        "reverse_text": 454,
        "arrays": (0x002B3750, 0x002B4460, 0x002B5170, 0x002B5E80,
                   0x002B6B90),
        "entries": 836,
    },  # SLUS-20497, retail NTSC-U
    "bb95741eaf44aac202909041003833af984e3c3464299af8f53e109b92cfe831": {
        "boot": "SLES_510.44", "text": 0x002B3750, "codes": 0x002D21E0,
        "cars": 22, "car_text": 513, "forward_text": 439,
        "reverse_text": 454,
        "arrays": (0x002B3750, 0x002B4460, 0x002B5170, 0x002B5E80,
                   0x002B6B90),
        "entries": 836,
    },  # SLES-51044, retail PAL
    "7690bfb8b8791e2c5e712a2fda970f57d23d2e645b4128040dc98d899e1eeff3": {
        "boot": "SLES_529.68", "text": 0x002B3750, "codes": 0x002D21E0,
        "cars": 22, "car_text": 513, "forward_text": 439,
        "reverse_text": 454,
        "arrays": (0x002B3750, 0x002B4460, 0x002B5170, 0x002B5E80,
                   0x002B6B90),
        "entries": 836,
    },  # SLES-52968, retail PAL reissue
    "a87d8704819b0a26a9850e1f400d669e6d73dbbd7f70584be82f55e3d32592fa": {
        "boot": "SLPS_253.51", "text": 0x002B5954, "codes": 0x002D4420,
        "cars": 22, "car_text": 513, "forward_text": 439,
        "reverse_text": 454,
        "arrays": (0x002B5954, 0x002B6674, 0x002B7394, 0x002B80B4,
                   0x002B8DD4),
        "entries": 840,
    },  # SLPS-25351, retail NTSC-J
    "835fcf184016ea54354cc9c215b563effe2088323361e0b60be328db3ffd7a65": {
        "boot": "SLKA_250.39", "text": 0x002B3750, "codes": 0x002D21E0,
        "cars": 22, "car_text": 513, "forward_text": 439,
        "reverse_text": 454,
        "arrays": (0x002B3750, 0x002B4460, 0x002B5170, 0x002B5E80,
                   0x002B6B90),
        "entries": 836,
    },  # SLKA-25039, retail Korea
}


def _elf_reader(blob):
    """``(read_u32(va), read_cstr(va))`` over the ELF's loaded segments."""
    import struct
    phoff = struct.unpack_from("<I", blob, 0x1C)[0]
    phnum = struct.unpack_from("<H", blob, 0x2C)[0]
    segments = []
    for i in range(phnum):
        kind, off, va, _pa, size, _mem = struct.unpack_from(
            "<6I", blob, phoff + 32 * i)
        if kind == 1:
            segments.append((va, off, size))

    def offset(va):
        for start, off, size in segments:
            if start <= va < start + size:
                return off + (va - start)
        raise ValueError("address %#x is not in a loaded segment" % va)

    def u32(va):
        return struct.unpack_from("<I", blob, offset(va))[0]

    def cstr(va):
        start = offset(va)
        return blob[start:blob.index(b"\0", start)].decode("latin-1")
    return u32, cstr


def car_slot_in(blob, code):
    """The roster slot of car ``code`` read from a boot executable's bytes
    (any build listed in ``NAME_TABLES``, by digest), or ``None``. For a
    caller that holds the executable rather than a game folder (a disc
    image)."""
    import hashlib
    table = NAME_TABLES.get(hashlib.sha256(blob).hexdigest())
    if table is None:
        return None
    try:
        u32, cstr = _elf_reader(blob)
        for slot in range(table["cars"]):
            if cstr(u32(table["codes"] + 4 * slot)).upper() == \
                    (code or "").upper():
                return slot
    except (ValueError, IndexError, UnicodeDecodeError):
        return None
    return None


def car_slot(root, code):
    """The roster slot (``ECarID``) of car ``code`` in the game folder
    ``root``, read from the build's own ``sRaceCarNames`` table, or ``None``
    for a build whose tables were not measured. The handling table and the
    car text (513 + slot) are indexed by it."""
    _scope, ref = _scope_of(os.path.abspath(root)) if root else ("", None)
    table = NAME_TABLES.get((getattr(ref, "sha256", "") or "").lower()) \
        if ref is not None else None
    if table is None:
        return None
    from ..core import title
    boot = title.boot_file(os.path.abspath(root))
    if not boot:
        return None
    try:
        with open(boot, "rb") as fh:
            u32, cstr = _elf_reader(fh.read())
        for slot in range(table["cars"]):
            if cstr(u32(table["codes"] + 4 * slot)).upper() == \
                    (code or "").upper():
                return slot
    except (OSError, ValueError, IndexError, UnicodeDecodeError):
        return None
    return None


def name_of(root, kind, code, direction=""):
    """``(display, source)`` for one car or track of the game folder
    ``root``, or ``("", "")`` when the build's text was not measured. For a
    caller that holds one entity's code (a project made from it) and does
    not need the whole census."""
    _scope, ref = _scope_of(os.path.abspath(root)) if root else ("", None)
    if ref is None:
        return "", ""
    root = os.path.abspath(root)
    found = _find(root)
    if found is None:
        return "", ""
    key = (kind, (code or "").upper(), direction)
    return gamenames.names(root, found.base, found.rule, [key],
                           ref.region).get(key, ("", ""))


@dataclass(frozen=True)
class Member:
    """One file an entity gathers."""

    #: Path relative to the game folder, spelled as the folder spells it,
    #: with forward slashes.
    path: str
    #: What the file is for, in the SDK's own words (``formats.describe``).
    role: str
    #: True when the file's name starts with the entity's code: the loader
    #: composes such a path from the same prefix, a second witness besides
    #: sitting in the folder. False for shared content that only sits there
    #: (a track's audio streams), which ``LayoutRelations`` grades ``SUP``.
    named: bool
    size: int


@dataclass(frozen=True)
class Entity:
    kind: str
    code: str
    #: For a track: ``"forward"`` or ``"reverse"``; ``""`` for a car.
    direction: str
    #: ``" / ".join(BuildRef.key)``; empty when the build could not be named.
    scope: str
    #: The folder this entity's files are in, relative to the game folder.
    folder: str
    members: tuple = ()
    #: What the game calls it. Empty until a source with provenance exists.
    name: str = ""
    #: Where ``name`` came from, when it is not empty.
    name_source: str = ""

    @property
    def id(self) -> str:
        parts = [self.scope or "?", self.kind, self.code]
        if self.direction:
            parts.append(self.direction)
        return "|".join(parts)

    @property
    def size(self) -> int:
        return sum(m.size for m in self.members)


@dataclass(frozen=True)
class Census:
    """Every entity a rule found in one game folder, and what the rule covers."""

    root: str
    scope: str
    #: The layout rule applied, or ``""`` when no measured rule fits.
    rule: str
    entities: tuple = ()
    #: What was looked at and what was not, for a page's technical part.
    coverage: str = ""
    #: Files under the rule's folders that no entity claimed, relative paths.
    unclaimed: tuple = field(default=())
    #: The vehicles nobody drives (:data:`TRAFFIC`, :data:`RIVAL`). Apart from
    #: ``entities``, so nothing that asks for the cars gets one of them.
    others: tuple = ()

    def by_kind(self, kind: str) -> tuple:
        return tuple(e for e in self.entities if e.kind == kind)

    def get(self, entity_id: str):
        for e in self.entities:
            if e.id == entity_id:
                return e
        return None


def _scope_of(root):
    """The build key as one string, or ``("", None)`` when it cannot be read."""
    from ..core import buildid, discfs
    try:
        ref = discfs.build_ref(root) if os.path.isfile(root) \
            else buildid.ref_of_folder(root)
    except Exception:                                           # noqa: BLE001
        return "", None
    if ref is None:
        return "", None
    key = tuple(str(k) for k in (ref.key or ()) if k)
    return " / ".join(key), ref


def _role(path):
    """The format's description, plus the asset kind when it adds meaning.

    ``formats.describe`` calls a car's ``SPORTA.RWS`` a *RenderWare Stream*,
    which is true and says nothing about what it is for; the asset-kind
    registry claims ``.rws`` as a *Wave Bank*. Both are the SDK's words, so
    both are shown rather than either being replaced by one written here.
    """
    from ..core import assetkind, formats
    try:
        label = formats.describe(path)[0] or ""
    except Exception:                                           # noqa: BLE001
        label = ""
    try:
        kinds = assetkind.for_format(os.path.splitext(path)[1].lower())
    except Exception:                                           # noqa: BLE001
        kinds = None
    if kinds is not None and not isinstance(kinds, (list, tuple)):
        kinds = [kinds]
    kind_labels = [getattr(k, "label", "") for k in (kinds or ())]
    extra = [k for k in kind_labels if k and k.lower() not in label.lower()]
    if label and extra and label == "RenderWare Stream":
        return "%s · %s" % (label, extra[0])
    return label or (extra[0] if extra else "file SRC does not describe yet")


class _Listed(object):
    """One file or folder of a disc image, with the parts of ``os.DirEntry``
    the rules read. ``path`` is the object itself, so a folder found in one
    listing is what the next listing takes."""

    __slots__ = ("name", "inside", "st_size", "children")

    def __init__(self, name, inside, size=0, children=None):
        self.name, self.inside = name, inside
        self.st_size, self.children = size, children

    @property
    def path(self):
        return self

    def is_dir(self):
        return self.children is not None

    def is_file(self):
        return self.children is None

    def stat(self):
        return self


def _image_tree(image):
    """The files of a disc image as one tree of :class:`_Listed`."""
    from ..core import discfs
    top = _Listed("", "", children={})
    for entry in discfs.entries(image):
        parts = entry.internal_path.strip("/").split("/")
        here = top
        for depth, name in enumerate(parts[:-1], 1):
            here = here.children.setdefault(name.upper(), _Listed(
                name, "/".join(parts[:depth]), children={}))
            if here.children is None:
                break
        else:
            here.children[parts[-1].upper()] = _Listed(
                parts[-1], "/".join(parts), entry.size)
    return top


def _listing(folder):
    if isinstance(folder, _Listed):
        return sorted((folder.children or {}).values(),
                      key=lambda e: e.name.upper())
    try:
        return sorted(os.scandir(folder), key=lambda e: e.name.upper())
    except OSError:
        return []


def _child(root, path):
    """The folder ``path`` under ``root``, matched on folded names and spelled
    as the medium spells it (``CORPUS_SPELLING``); ``""`` when there is none.
    ``root`` itself for an empty path."""
    here = root
    for name in filter(None, path.split("/")):
        here = next((entry.path for entry in _listing(here)
                     if entry.name.upper() == name.upper()
                     and entry.is_dir()), "")
        if not here:
            return ""
    return here


def _members(root, folder, code):
    return tuple(_file(root, entry, entry.name.upper().startswith(code))
                 for entry in _listing(folder) if entry.is_file())


def _rel(root, path):
    if isinstance(path, _Listed):
        return path.inside
    return os.path.relpath(path, root).replace("\\", "/")


def _file(root, entry, named=True):
    rel = _rel(root, entry.path)
    return Member(rel, _role(rel), named, entry.stat().st_size)


def _stem(name):
    return os.path.splitext(name)[0].upper()


def _cars_by_stem(root, folder, prefix, scope, suffix, unclaimed):
    """One car per file stem of one folder: the stems that hold a ``suffix``
    file, each with the files :data:`SUFFIXES` ties to it. Every other file
    goes to ``unclaimed``."""
    stems = {}
    for entry in _listing(folder):
        if entry.is_file():
            stems.setdefault(_stem(entry.name), []).append(entry)

    def owner(entry):
        """The car whose second body or engine sound this file is."""
        name = _stem(entry.name)
        ends = SUFFIXES.get(os.path.splitext(entry.name)[1].upper(), ())
        return next((name[:-len(end)] for end in ends if name.endswith(end)
                     and name[:-len(end)] in stems), "")
    for stem in list(stems):
        kept = []
        for entry in stems[stem]:
            whose = owner(entry)
            (stems[whose] if whose else kept).append(entry)
        stems[stem] = kept
    cars = []
    for stem, group in sorted(stems.items()):
        if any(e.name.upper().endswith(suffix) for e in group):
            cars.append(Entity(CAR, prefix + stem, "", scope,
                               _rel(root, folder),
                               tuple(_file(root, e) for e in group)))
        else:
            unclaimed.extend(_rel(root, e.path) for e in group)
    return cars


def _others(root, scope, place, unclaimed):
    """The vehicles nobody drives. ``unclaimed`` loses the files that turn out
    to be theirs."""
    here, rule = place.here, place.rule
    if rule == "classes":
        return _traffic_by_class(root, scope, place.cars, unclaimed)
    out = []
    for name, kind in OTHERS.get(rule, ()):
        folder = _child(here, name)
        entries = [e for e in _listing(folder) if e.is_file()] if folder else []
        where = _rel(root, folder) if folder else ""
        if rule == "flat":
            stems = {}
            for entry in entries:
                stem = _stem(entry.name)
                near = next((stem[:-len(end)] for end in FARTHER
                             if stem.endswith(end)), stem)
                stems.setdefault(near, []).append(entry)
            out.extend(Entity(kind, stem, "", scope, where,
                              tuple(_file(root, e) for e in group))
                       for stem, group in sorted(stems.items())
                       if any(e.name.upper().endswith(".EFF") for e in group))
            continue
        libraries = [e for e in entries if e.name.upper().endswith(LIBRARY)]
        for entry in libraries:
            out.append(Entity(
                kind, _stem(entry.name), "", scope, where,
                (_file(root, entry),) + tuple(
                    _file(root, e, False) for e in entries
                    if e not in libraries),
                LIBRARY_NAME, "one file holds every vehicle of the traffic"))
        models = _child(folder, "MODELS") if folder and not libraries else ""
        for each in _listing(models) if models else ():
            files = [e for e in _listing(each.path) if e.is_file()] \
                if each.is_dir() else []
            if any(e.name.upper() == each.name.upper() + ".DFF" for e in files):
                out.append(Entity(kind, each.name.upper(), "", scope,
                                  _rel(root, each.path),
                                  tuple(_file(root, e) for e in files)))
    return out


def _traffic_by_class(root, scope, cars, unclaimed):
    """A ``.BTV`` without a ``.BGV`` of its name. The code is spelled as that
    of a car: the class, the region where there is one, and the stem."""
    held = {path.upper(): path for path in unclaimed}
    out = []
    for klass in _listing(cars) if cars else ():
        if not klass.is_dir():
            continue
        name = klass.name.upper()
        for folder, prefix in [(klass.path, name)] + [
                (region.path, "%s/%s/" % (name, region.name.upper()))
                for region in _listing(klass.path) if region.is_dir()]:
            for entry in _listing(folder):
                path = _rel(root, entry.path)
                if entry.is_file() and path.upper().endswith(".BTV") \
                        and held.pop(path.upper(), ""):
                    out.append(Entity(TRAFFIC, prefix + _stem(entry.name), "",
                                      scope, _rel(root, folder),
                                      (_file(root, entry),)))
    unclaimed[:] = [path for path in unclaimed if path.upper() in held]
    return out


def _by_class(root, scope, cars, tracks_folders):
    entities, unclaimed = [], []
    for klass in _listing(cars) if cars else ():
        if klass.is_file():
            unclaimed.append(_rel(root, klass.path))
            continue
        name = klass.name.upper()
        # Revenge: a region level under the class. The code keeps the path's
        # own words, because the game's id for such a car was not measured.
        for region in _listing(klass.path):
            if region.is_dir():
                entities.extend(_cars_by_stem(
                    root, region.path, "%s/%s/" % (name, region.name.upper()),
                    scope, ".BGV", unclaimed))
        entities.extend(_cars_by_stem(root, klass.path, name, scope, ".BGV",
                                      unclaimed))
    for region in _listing(tracks_folders[0]) if tracks_folders else ():
        if not region.is_dir():
            continue
        for entry in _listing(region.path):
            if entry.is_file():
                unclaimed.append(_rel(root, entry.path))
                continue
            base, _sep, variant = entry.name.upper().rpartition("_")
            if not base or not variant.startswith("V"):
                base, variant = entry.name.upper(), ""
            # Every file of the folder is the track's: the game composes the
            # folder from the track id (``CreateTrackPathFromID``,
            # ``model.tracklist``), not each file name from a prefix.
            entities.append(Entity(
                TRACK, "%s_%s" % (region.name.upper(), base), variant, scope,
                _rel(root, entry.path),
                tuple(_file(root, e) for e in _listing(entry.path)
                      if e.is_file())))
    return entities, unclaimed


def _by_playcar(root, scope, cars, tracks_folders):
    entities, unclaimed = [], []
    loose = {}
    for entry in _listing(cars) if cars else ():
        if entry.is_file():
            loose.setdefault(_stem(entry.name), []).append(entry)
    for entry in _listing(cars) if cars else ():
        if not entry.is_dir():
            continue
        code = entry.name.upper()
        own = [e for e in _listing(entry.path) if e.is_file()]
        if not any(e.name.upper() == code + ".CFG" for e in own):
            # ``GLOBAL``: shared textures and no car configuration. On Xbox
            # it holds ``global.dic``, so a file of the folder's own name is
            # not enough to call it a car (measured 2026-10-24).
            unclaimed.extend(_rel(root, e.path) for e in own)
            continue
        entities.append(Entity(
            CAR, code, "", scope, _rel(root, entry.path),
            _members(root, entry.path, code)
            + tuple(_file(root, e) for e in loose.pop(code, ()))))
    for group in loose.values():
        unclaimed.extend(_rel(root, e.path) for e in group)
    top = tracks_folders[0] if tracks_folders else ""
    reverse = _child(top, "REV") if top else ""
    for side, direction in ((top, "forward"), (reverse, "reverse")):
        for entry in _listing(side) if side else ():
            if entry.is_file():
                if side == reverse:
                    unclaimed.append(_rel(root, entry.path))
                continue
            if side == top and entry.path == reverse:
                continue
            code = entry.name.upper()
            entities.append(Entity(TRACK, code, direction, scope,
                                   _rel(root, entry.path),
                                   _members(root, entry.path, code)))
    return entities, unclaimed


def _by_folder(root, scope, cars, tracks_folders):
    entities, unclaimed = [], []
    for entry in _listing(cars) if cars else ():
        if entry.is_dir():
            code = entry.name.upper()
            entities.append(Entity(CAR, code, "", scope,
                                   _rel(root, entry.path),
                                   _members(root, entry.path, code)))
        else:
            unclaimed.append(_rel(root, entry.path))
    for folder_name, direction in DIRECTIONS:
        found = {}                       # code -> [folder, members]
        loose = []
        for tracks_folder in tracks_folders:
            side = _child(tracks_folder, folder_name)
            for entry in _listing(side) if side else ():
                if entry.is_dir():
                    code = entry.name.upper()
                    held = found.setdefault(code, [_rel(root, entry.path), ()])
                    held[1] += _members(root, entry.path, code)
                else:
                    loose.append(entry)
        for entry in loose:
            # Burnout 2 on Xbox: ``TRACKPSS/FORWARD/APTL.PSS``.
            held = found.get(_stem(entry.name))
            if held:
                held[1] += (_file(root, entry),)
            else:
                unclaimed.append(_rel(root, entry.path))
        entities.extend(Entity(TRACK, code, direction, scope, folder, members)
                        for code, (folder, members) in sorted(found.items()))
    return entities, unclaimed


def _by_name(root, scope, cars, tracks_folders):
    entities, unclaimed = [], []
    if cars:
        entities = _cars_by_stem(root, cars, "", scope, ".EFF", unclaimed)
    for entry in _listing(tracks_folders[0]) if tracks_folders else ():
        if entry.is_dir():
            code = entry.name.upper()
            entities.append(Entity(TRACK, code, "", scope,
                                   _rel(root, entry.path),
                                   tuple(_file(root, e)
                                         for e in _listing(entry.path)
                                         if e.is_file())))
        else:
            unclaimed.append(_rel(root, entry.path))
    return entities, unclaimed


def _holds_a_ds_track(folder):
    """*Cars* beside *tracks* is a name any folder may have; a cartridge's
    ``game_data``, opened on its own, is known by a track in it."""
    from ..core import dstracklayout
    return any(dstracklayout.world_in([(e.name, e.path)
                                       for e in _listing(track.path)])
               for track in (_listing(folder) if folder else ())
               if track.is_dir())


def _bases(top):
    """``(name, folder)`` of every place a game may start: :data:`BASES`,
    then each folder directly under one of them."""
    held = [(base, _child(top, base)) for base in BASES]
    held = [(base, here) for base, here in held if here]
    yield from held
    for base, here in held:
        for entry in _listing(here):
            if entry.is_dir():
                yield (base + "/" if base else "") + entry.name, entry.path


@dataclass(frozen=True)
class _Place:
    """Where a game keeps its cars and tracks."""

    base: str               # one of BASES, or a folder under one
    here: object            # that folder, as `_listing` takes it
    cars_name: str
    cars: object
    tracks: list            # the folders of tracks
    rule: str
    entities: tuple = ()
    unclaimed: tuple = ()


def _found(top):
    """A :class:`_Place` for every one whose folders fit one of :data:`RULES`,
    the shallowest first."""
    for base, here in _bases(top):
        for cars_name, tracks_names, rule in RULES:
            cars = _child(here, cars_name)
            if cars and (rule != "flat" or base.upper() == "GAME_DATA"
                         or _holds_a_ds_track(_child(here, tracks_names[0]))):
                yield _Place(base, here, cars_name, cars, [
                    f for f in (_child(here, n) for n in tracks_names) if f
                ], rule)
                break


def _group(root, scope, place):
    """``(entities, unclaimed)`` of one answer of :func:`_found`."""
    cars, tracks_folders, rule = place.cars, place.tracks, place.rule
    if rule == "classes":
        return _by_class(root, scope, cars, tracks_folders)
    if rule == "playcars":
        return _by_playcar(root, scope, cars, tracks_folders)
    if rule == "flat":
        return _by_name(root, scope, cars, tracks_folders)
    return _by_folder(root, scope, cars, tracks_folders)


def _find(root, scope=""):
    """The first :class:`_Place` in ``root`` that holds a car, else the first
    whose folders fit, with what it holds; ``None`` when none do, or when
    ``root`` is an image that cannot be walked."""
    answer = None
    try:
        for place in _found(_image_tree(root) if os.path.isfile(root)
                            else root):
            held, unclaimed = _group(root, scope, place)
            place = replace(place, entities=tuple(held),
                            unclaimed=tuple(unclaimed))
            answer = answer or place
            if any(e.kind == CAR for e in held):
                return place             # not another game's empty folder
    except Exception:                                           # noqa: BLE001
        pass
    return answer


def census(root, scope=None):
    """Every car and track in the game folder or disc image ``root``.

    ``scope`` overrides the build key, for a caller that already knows it
    (the Explorer's session names the build when it opens the game).
    """
    root = os.path.abspath(root)
    read_scope, ref = _scope_of(root)
    shown = scope if scope is not None else read_scope
    found = _find(root, shown)
    if found is None:
        return Census(root, shown, "", (),
                      "None of the folders the Burnout games keep their cars "
                      "in is here (%s), so the files are listed but not "
                      "grouped into cars and tracks."
                      % ", ".join(name for name, _t, _r in RULES))
    base, cars_name, rule = found.base, found.cars_name, found.rule
    entities, unclaimed = list(found.entities), list(found.unclaimed)
    others = _others(root, shown, found, unclaimed)
    names = gamenames.names(
        root, base, rule, [(e.kind, e.code, e.direction) for e in entities],
        getattr(ref, "region", "") or "")
    for i, e in enumerate(entities):
        text, source = names.get((e.kind, e.code, e.direction), ("", ""))
        entities[i] = replace(e, name=text, name_source=source)
    n_cars = sum(1 for e in entities if e.kind == CAR)
    codes = {e.code for e in entities if e.kind == TRACK}
    parts = ["%d cars and %d tracks, grouped from the %s and TRACKS folders%s."
             % (n_cars, len(codes), cars_name,
                " under %s" % base if base else "")]
    for kind, said in ((RIVAL, "The rivals"), (TRAFFIC, "The traffic")):
        folders = [e.folder for e in others if e.kind == kind]
        if folders:
            parts.append("%s: %d %s in %s, listed apart from the cars." % (
                said, len(folders), "entry" if len(folders) == 1 else
                "entries", posixpath.commonpath(folders)))
    parts.append("Files elsewhere in the game are not grouped.")
    return Census(root, shown, rule, tuple(entities), " ".join(parts),
                  tuple(unclaimed), tuple(others))


def tracks(census_):
    """Tracks as a person sees them: one per code, each with its directions.

    Returns ``[(code, {direction: Entity})]`` in code order. The product
    model's decision (GLM P2, adopted): one track with two directions, each
    direction keeping its own files and state.
    """
    out = {}
    for e in census_.by_kind(TRACK):
        out.setdefault(e.code, {})[e.direction] = e
    return sorted(out.items())
