r"""
srcsdk.codecs.gen3tables — the shared table files of Burnout 3, Revenge, Dominator and Legends.

The original six table codecs plus three measured W4 families claim files by
name stem and content check:

    gen3vdb       VDB.BIN / VDB.XML        model.b3valuedb
    gen3vlist     PVEH/VLIST.BIN (+1, +2)  model.b3roster, model.b4vehiclelist,
                                           model.gen3partial (Legends)
    gen3tlist     TRACKS/TLIST.BIN         model.tracklist, model.gen3partial
    gen3stagehed  DATA/STAGEHED.BIN        model.stagehed
    gen3prgdata   DATA/PRGDATA.BIN, DIPRGDAT.BIN   model.prgdata
    gen3strings   GLOBAL??, HEAD??, MAIN??, CRED?? .BIN   model.b3strings,
                                           model.gen3stringsbe (Xbox 360)
    gen3namebank  TRACK[E/S], VEHICLE[E/S].BIN  nested UTF-16 tables
    domeventseries  DIMPSLST.BIN            21 fixed series slots
    legendsskuflag SKU.BIN                   one observed flag byte

Why a name and not only the bytes
---------------------------------
`.bin` is at least seven formats here and none of these files carries a
signature, so the stem is the declaration and the bytes are the
corroboration: `match` returns `DECLARED` only when the stem names the family
**and** the content is plausibly that family (a size, a version word, a header
whose arithmetic closes). A file wearing the name with other bytes is refused
at `match`, so `codecs.identify` can hand it to whatever else claims it. A
file in an unknown family layout raises a located `VariantRefused`; the
Explorer keeps it open as a documented Hex decline. The held Burnout 3 and
Legends stage headers and Legends and Dominator progression files now decode.

`sniff` is the strict test (the bytes are a layout this module reads) and is
what `core.identify` asks without a name. It never reads past the header for
the large families, so it works on the 64 KiB identification window.

Byte order is read off the bytes (a small version word, or the string table's
closing magic), never off `ctx`: Revenge on Xbox 360 ships some of these files
big-endian and some little-endian **in the same build** (its `GLOBAL??.BIN`
stay little-endian, its `MAIN??.BIN` are swapped).

Names from the build around the file
------------------------------------
A value database is keyed by `CGtHash(field + section + "/" + path)`, and
the path names the vehicle, so its rows can only be named if the vehicle
names are known. When `ctx.source` is a real file, `parse` looks for the
build's own `PVEH/VLIST.BIN` (or `Vehicles/`, up to three folders up) and
reads the names from it; keyed string tables use the same roster to name the
strings a vehicle's `CGtID` hashes to. Nothing is guessed: a row is named only
when a hash of a candidate equals its key. The source-file table is named the
same way from `CFG_PATHS`, the 107 distinct `.cfg` paths found as strings in
the held executables of these four titles (observed 2026-10-23: a
`../...ValueDB.../...` string search over every PS2 ELF, `EBOOT.BIN`,
`BOOT.BIN`, `.elf`, `.prx`, `.xbe` and `.xex` under 64 MiB in each build;
builds whose search found nothing — all 7 Xbox 360, five Xbox demos, two
PS2 prototypes (Burnout 3 2004-06-08, Revenge 2005-07-14) and two PSP discs
(Dominator ULUS-10236, Legends ULJM-05228); why is unmeasured, a packed or
differently named executable being the likely cause — contributed none,
which bounds the list rather than completing it).

Measured coverage, 2026-10-24, every build under the corpus root: 989
family files, all parsed, with 0 refused, failed, invalid or unclaimed. The
older 2026-10-23 baseline was 941 files, 887 parsed and 54 refused; 48 new
family files are now included. `tests/test_gen3tables.py` records the
current per-kind census and guards its denominator.

Tests and drills
----------------
`srcsdk/tests/test_gen3tables.py`, plus one test module per new model
(`test_b4vehiclelist`, `test_gen3stringsbe`, `test_gen3partial`). Each test
module's docstring lists the drills that turned its guards red.

Stdlib-only.
"""
import collections
import csv
import io
import os
import re
import struct

from ..core import gtid
from ..core import outline as outline_mod
from ..core import provenance
from ..core import spans as spans_mod
from ..model import b3roster, b3strings, b3valuedb, prgdata, stagehed, tracklist
from ..model import b4vehiclelist, gen3partial, gen3stringsbe
from .base import (DECLARED, STRUCTURAL, Checker, Codec, Match, OutlineNode,
                   get_codec, register)
from ..core.counts import counted

OBS, SUP, INF, UNK = provenance.OBS, provenance.SUP, provenance.INF, provenance.UNK
CONTAINER, LEAF = outline_mod.CONTAINER, outline_mod.LEAF


class VariantRefused(ValueError):
    """A measured family variant with a located decline for the Hex view."""

    def __init__(self, message, offset=0, path="gen3tables/variant"):
        self.message = message
        self.offset = offset
        self.path = path
        super().__init__(message)


# ---------------------------------------------------------------------------
# Names and byte order
# ---------------------------------------------------------------------------
_PLATFORM_SUFFIXES = ("gcn", "ngc", "xbox", "ps2", "psp")


def file_stem(path):
    """`(stem, ext, basename)`, the stem folded the way `core.formats.stem_role`
    folds it: lower case, a platform suffix and every digit removed, so
    `vlist2.bin`, `GLOBALE1.BIN` and `VLIST.BIN` reach their family."""
    base = (path or "").replace("\\", "/").rsplit("/", 1)[-1]
    stem, ext = os.path.splitext(base)
    stem = stem.lower()
    for suf in _PLATFORM_SUFFIXES:
        if stem.endswith(suf) and len(stem) > len(suf):
            stem = stem[:-len(suf)]
    stem = "".join(ch for ch in stem if not ch.isdigit())
    return stem, ext.lower(), base


def _u32(blob, off, e):
    return struct.unpack_from(e + "I", blob, off)[0]


def _version_endian(blob, limit=0x100):
    """`'<'` or `'>'` from a small version word at +0, or None."""
    if blob is None or len(blob) < 4:
        return None
    le, be = _u32(blob, 0, "<"), _u32(blob, 0, ">")
    if le < limit <= be:
        return "<"
    if be < limit <= le:
        return ">"
    return None


def _gtid_text(value):
    try:
        return gtid.decode(value)
    except gtid.GtIDError:
        return "0x%016X" % value


def _hex32(v):
    return "0x%08X" % (v & 0xFFFFFFFF)


def _f32_of(word, e="<"):
    return struct.unpack(e + "f", struct.pack(e + "I", word))[0]


def _rounded(x, places=6):
    try:
        return float("%.*g" % (places, x))
    except (TypeError, ValueError):
        return x


# ---------------------------------------------------------------------------
# The build around a file: rosters and track lists found beside it
# ---------------------------------------------------------------------------
#: `core.identify.WINDOW`: how much of a file a nameless identification
#: reads. Spelled here, not imported, because `core.identify` imports the
#: codec registry; `test_gen3tables` checks the two agree.
IDENTIFY_WINDOW = 1 << 16

#: How far up from the file a sibling table is looked for. Three reaches the
#: build root from `DATA/VDB.BIN`, `LANGUAGE/STRINGS/MAINUS.BIN` and
#: `PSP_GAME/USRDIR/data/vdb.xml`.
SIBLING_LEVELS = 3
_MAX_TABLE_BYTES = 1 << 16


def find_sibling(source, folders, files, levels=SIBLING_LEVELS):
    """The path of `<folder>/<file>` beside `source` or above it, or None.

    Case-insensitive on both names, because the corpus spells `PVEH/VLIST.BIN`
    and `pveh/vlist.bin` and `Vehicles/vlist.bin` for the same file. Reads
    directory listings only; never raises.
    """
    if not source or not isinstance(source, str):
        return None
    try:
        if not os.path.isfile(source):
            return None
        d = os.path.dirname(os.path.abspath(source))
    except (OSError, ValueError):
        return None
    for _ in range(levels + 1):
        try:
            here = dict((n.lower(), n) for n in os.listdir(d))
        except OSError:
            return None
        for folder in folders:
            sub = here.get(folder)
            if sub is None:
                continue
            path = os.path.join(d, sub)
            try:
                inner = dict((n.lower(), n) for n in os.listdir(path))
            except OSError:
                continue
            for name in files:
                if name in inner:
                    return os.path.join(path, inner[name])
        parent = os.path.dirname(d)
        if parent == d:
            break
        d = parent
    return None


def shown_path(target, source):
    """`target` relative to `source`'s folder, with forward slashes, or None.

    An outline is exported and shared, so it must never carry the machine's
    absolute path: `../PVEH/VLIST.BIN` says where the names came from and
    names nobody's disk.
    """
    if not target:
        return None
    try:
        rel = os.path.relpath(target, os.path.dirname(os.path.abspath(source)))
    except (TypeError, ValueError):
        rel = os.path.basename(target)
    return rel.replace("\\", "/")


def _read_small(path):
    try:
        if os.path.getsize(path) > _MAX_TABLE_BYTES:
            return None
        with open(path, "rb") as fh:
            return fh.read()
    except OSError:
        return None


def roster_near(source):
    """`(names, path)` from the vehicle list beside `source`, or `((), None)`."""
    path = find_sibling(source, ("pveh", "vehicles"), ("vlist.bin",))
    blob = _read_small(path) if path else None
    if blob is None:
        return (), None
    try:
        view = read_vehicle_list(blob)
    except (ValueError, struct.error):
        return (), path
    return tuple(r.name for r in view.rows), path


def tracks_near(source):
    """`(names, path)` from the track list beside `source`, or `((), None)`."""
    path = find_sibling(source, ("tracks", "data"), ("tlist.bin",))
    blob = _read_small(path) if path else None
    if blob is None:
        return (), None
    try:
        view = read_track_list(blob)
    except (ValueError, struct.error):
        return (), path
    return tuple(r.name for r in view.rows), path


# ---------------------------------------------------------------------------
# Shared codec behavior
# ---------------------------------------------------------------------------
class _TableCodec(Codec):
    """Name stem plus content; `parse` refuses an unread variant by name."""

    ext = ()
    weak_ext = (".bin",)
    platform = "any"
    round_trip_proven = False
    #: Folded stems (see `file_stem`) this codec's files carry.
    stems = ()
    #: Or a pattern over the folded stem, where a family is a prefix.
    stem_pattern = None

    def names_file(self, path):
        # Legends prototype .bin.des files are copies of these families
        # (stagehed differs only in two carried relocation words).
        named = path[:-4] if (path or "").lower().endswith(".bin.des") else path
        stem, ext, _base = file_stem(named)
        if ext not in self.weak_ext:
            return False
        if self.stem_pattern is not None:
            return bool(self.stem_pattern.match(stem))
        return stem in self.stems

    def claim(self, blob):
        """`(ok, reason)`: are these bytes plausibly this family, read or not?
        Looser than `sniff` on purpose — an unread variant must be claimed so
        that `parse` can name it."""
        raise NotImplementedError

    def reads(self, blob):
        """Strict: True when this module reads the layout. Header-only."""
        raise NotImplementedError

    def sniff(self, blob):
        if blob is None:
            return False
        try:
            return bool(self.reads(blob))
        except (ValueError, struct.error, IndexError):
            return False

    def match(self, path=None, blob=None):
        if path and self.names_file(path):
            base = file_stem(path)[2]
            if blob is None:
                return Match(self, DECLARED, "file name %s names a %s"
                             % (base, self.title.lower()))
            try:
                ok, why = self.claim(blob)
            except (ValueError, struct.error, IndexError):
                ok, why = False, ""
            if ok:
                return Match(self, DECLARED, "file name %s, and %s"
                             % (base, why))
            return None
        if self.sniff(blob):
            return Match(self, STRUCTURAL, "structural sniff: %s"
                         % self.title.lower())
        return None

    def tables(self, view, ctx=None):
        """`[(title, header, rows)]` — the file as tables, for CSV export."""
        return []


def to_csv(table):
    """One `(title, header, rows)` from `tables()` as CSV text."""
    _title, header, rows = table
    out = io.StringIO()
    w = csv.writer(out, lineterminator="\n")
    w.writerow(header)
    for row in rows:
        w.writerow(row)
    return out.getvalue()


def _ledger(name, size, spans):
    """A sealed `SpanLedger` from `[(offset, length, owner, grade)]`."""
    led = spans_mod.SpanLedger(size, name)
    for off, length, owner, grade in spans:
        if length > 0 and off + length <= size:
            led.own(off, length, owner, grade=grade)
    return led.seal(reason=spans_mod.NOT_MODELLED,
                    owner="%s/(not interpreted)" % name)


# ===========================================================================
# Value database
# ===========================================================================
#: The `.cfg` paths the executables carry, `(prefix, (rest, ...))`. Observed
#: (see the module docstring); a path with `%s` takes a vehicle or track name,
#: a path ending in `/` is a folder prefix and names no file row by itself.
CFG_PATHS = (
    ('../Data/Export/ValueDB/', (
        'AI/defaults.cfg', 'Audio/Boost.cfg', 'Audio/Crash.cfg',
        'Audio/Crowd.cfg', 'Audio/FlipFlop.cfg', 'Audio/Misc.cfg',
        'Audio/Mixer.cfg', 'Audio/Mixer/PS2Mixer_CrashMode.cfg',
        'Audio/Mixer/PS2Mixer_Race.cfg', 'Audio/Mixer/XboxMixer_CrashMode.cfg',
        'Audio/Mixer/XboxMixer_CrashMode_Dolby.cfg',
        'Audio/Mixer/XboxMixer_Race.cfg', 'Audio/Mixer/XboxMixer_Race_Dolby.cfg',
        'Audio/Scrapes.cfg', 'Audio/Skids.cfg', 'Audio/Surround.cfg',
        'Audio/Traffic.cfg', 'Audio/VehicleFakePhysics/%s.cfg', 'Camera/',
        'Camera/Behaviour/', 'Camera/Camera.cfg', 'Camera/CameraCrashMode.cfg',
        'CrashMode/BurnPickup.cfg', 'Input/rumble.cfg', 'Physics.cfg',
        'Physics/cad.cfg', 'Score.cfg', 'Sound/Boost.cfg', 'Sound/Esm.cfg',
        'Sound/FE.cfg', 'Sound/HUD.cfg', 'Sound/LTrain.cfg', 'Sound/Misc.cfg',
        'Sound/Mixer.cfg', 'Sound/Payload.cfg', 'Sound/Radio.cfg',
        'Sound/Surface.cfg', 'Sound/Tracks/%s.cfg', 'Sound/Traffic.cfg',
        'Sound/Voice.cfg', 'TrackBloom/', 'TrackScores/%s.cfg',
        'VehicleAudio/%s.cfg', 'VehicleAudioAI/%s.cfg', 'VehicleMaterial/',
        'VehicleMaterial/default.cfg', 'VehiclePhysics/%s.cfg',
    )),
    ('../Data/Export/ValueDB_PS2/', (
        'AI/defaults.cfg', 'Audio/Boost.cfg', 'Audio/Crash.cfg',
        'Audio/Crowd.cfg', 'Audio/Misc.cfg', 'Audio/Mixer/PS2Mixer_Race.cfg',
        'Audio/Scrapes.cfg', 'Audio/Skids.cfg', 'Audio/Traffic.cfg',
        'Audio/VehicleFakePhysics/%s.cfg', 'Camera/', 'Camera/Behaviour/',
        'Camera/Camera.cfg', 'CrashMode/BurnPickup.cfg', 'Input/rumble.cfg',
        'Physics.cfg', 'Physics/cad.cfg', 'Score.cfg', 'Sound/Boost.cfg',
        'Sound/Esm.cfg', 'Sound/FE.cfg', 'Sound/HUD.cfg', 'Sound/LTrain.cfg',
        'Sound/Radio.cfg', 'Sound/Surface.cfg', 'Sound/Voice.cfg',
        'TrackBloom/', 'TrackScores/%s.cfg', 'VehicleAudio/%s.cfg',
        'VehicleAudioAI/%s.cfg', 'VehicleMaterial/',
        'VehicleMaterial/default.cfg', 'VehiclePhysics/%s.cfg',
    )),
    ('../Export/ValueDB/', (
        'AI/defaults.cfg', 'Camera/', 'Input/rumble.cfg', 'Network/defaults.cfg',
        'Physics/cad.cfg', 'Score.cfg', 'VehicleAudio/%s.cfg',
        'VehicleAudioAI/%s.cfg', 'VehiclePhysics/%s.cfg',
    )),
    ('../export/ValueDB/', (
        'Sound/Boost.cfg', 'Sound/Crash.cfg', 'Sound/Esm.cfg', 'Sound/HUD.cfg',
        'Sound/LTrain.cfg', 'Sound/Misc.cfg', 'Sound/Movie.cfg',
        'Sound/Payload.cfg', 'Sound/Radio.cfg', 'Sound/Skids.cfg',
        'Sound/Surface.cfg', 'Sound/Tracks/%s.cfg', 'Sound/Traffic.cfg',
        'Sound/Turbo.cfg', 'Sound/Voice.cfg', 'TrackBloom/', 'VehicleMaterial/',
        'VehicleMaterial/default.cfg',
    )),
)

#: Templates taking a vehicle's `CGtID` name. The first three are the folders
#: `b3valuedb.VOCABULARY` names fields in.
VEHICLE_FOLDERS = ("VehiclePhysics", "VehicleAudio", "VehicleAudioAI",
                   "Audio/VehicleFakePhysics")
TRACK_FOLDERS = ("TrackScores", "Sound/Tracks")

#: Fields a Generation 3 vehicle states beyond `VOCABULARY`, from
#: `b3valuedb.CROSS_FAMILY_FIELDS` and `UNMAPPED_SOURCE_FIELDS` — the same
#: two names, asked of every vehicle, and kept only where the key exists.
EXTRA_FIELDS = (("VehiclePhysics", "Physics/Vehicle", "Driving Mass (Kg)"),
                ("VehiclePhysics", "Physics/Vehicle", "Crashing Mass (Kg)"))


def vehicle_parameters():
    """`[(kind, section, field)]` asked of every vehicle, in a stable order."""
    out = []
    for kind in ("VehiclePhysics", "VehicleAudio", "VehicleAudioAI"):
        for section, names in b3valuedb.VOCABULARY.get(kind, ()):
            for field in names:
                out.append((kind, section, field))
    out.extend(EXTRA_FIELDS)
    return out


def parameter_label(triple):
    kind, section, field = triple
    return "%s: %s/%s" % (kind, section, field)


class ValueDatabaseView(object):
    """A decoded value database and everything named in it."""

    __slots__ = ("db", "endian", "size", "names_from", "names_tried",
                 "vehicles", "prefix", "file_names", "row_owner",
                 "array_keys", "array_refusal", "tracks_from")

    def __init__(self, db, endian, size):
        self.db, self.endian, self.size = db, endian, size
        self.names_from = None
        self.tracks_from = None
        self.names_tried = 0
        #: `{vehicle: OrderedDict(triple -> value)}`, vehicles in roster order.
        self.vehicles = collections.OrderedDict()
        #: `{vehicle: prefix}` — which `ValueDB` root the vehicle's files use.
        self.prefix = {}
        #: `{file key: path}` for every source-file row a candidate named.
        self.file_names = {}
        #: `{value key: (vehicle, triple)}` for every row a vehicle explains.
        self.row_owner = {}
        self.array_keys = frozenset()
        self.array_refusal = ""

    @property
    def explained(self):
        return len(self.row_owner)

    def __repr__(self):
        return "<ValueDatabaseView %d rows, %d vehicles named, %d of %d files>" % (
            len(self.db.values), len(self.vehicles), len(self.file_names),
            len(self.db.files))


def _vdb_endian(blob):
    if blob is None or len(blob) < b3valuedb.SIZEOF_HEADER:
        return None
    for e in ("<", ">"):
        if _u32(blob, 0, e) == b3valuedb.TYPE:
            return e
    return None


def _vdb_header(blob, e):
    return struct.unpack_from(e + "5I", blob, 0)


def view_value_database(blob, names=(), tracks=(), endian=None):
    """Decode a database and name what the candidates name. Pure."""
    e = endian or _vdb_endian(blob)
    if e is None:
        raise VariantRefused(
            "the type word reads %d little-endian and %d big-endian, and every "
            "value database measured (75 of 75) declares %d"
            % (_u32(blob, 0, "<"), _u32(blob, 0, ">"), b3valuedb.TYPE))
    db = b3valuedb.read(blob, 0, e)
    out = ValueDatabaseView(db, e, len(blob))
    files = dict(db.files)
    values = dict(db.values)
    # Fixed source files: every observed path, hashed alone.
    for prefix, rests in CFG_PATHS:
        for rest in rests:
            if "%s" in rest or rest.endswith("/"):
                continue
            k = b3valuedb.file_key(prefix + rest)
            if k in files:
                out.file_names[k] = prefix + rest
    vehicle_templates = [(p, r) for p, rests in CFG_PATHS for r in rests
                         if "%s" in r and r.rsplit("/", 1)[0] in VEHICLE_FOLDERS]
    track_templates = [(p, r) for p, rests in CFG_PATHS for r in rests
                       if "%s" in r and r.rsplit("/", 1)[0] in TRACK_FOLDERS]
    out.names_tried = len(names)
    for name in names:
        hit_prefix = None
        for prefix, rest in vehicle_templates:
            path = prefix + rest % name
            k = b3valuedb.file_key(path)
            if k in files:
                out.file_names[k] = path
                if rest.startswith("VehiclePhysics") or hit_prefix is None:
                    hit_prefix = prefix
        if hit_prefix is None:
            continue
        out.prefix[name] = hit_prefix
        params = collections.OrderedDict()
        for triple in vehicle_parameters():
            kind, section, field = triple
            path = "%s%s/%s.cfg" % (hit_prefix, kind, name)
            k = b3valuedb.key(field, section, path)
            if k in values:
                params[triple] = values[k]
                out.row_owner[k] = (name, triple)
        out.vehicles[name] = params
    for name in tracks:
        for prefix, rest in track_templates:
            path = prefix + rest % name
            k = b3valuedb.file_key(path)
            if k in files:
                out.file_names[k] = path
    try:
        out.array_keys = b3valuedb.array_pointers(db, e)
    except b3valuedb.ValueDatabaseRefused as exc:
        out.array_refusal = str(exc)
    return out


def _vdb_value_text(view, k, v):
    """A row's value as a reader should see it: a decimal, a whole number, or
    the array it points at. **A pointer row is a file offset, not a number.**"""
    if k in view.array_keys:
        return "array at +0x%X" % b3valuedb.word_of(v, view.endian)
    value = b3valuedb.number(v, view.endian)
    return value if isinstance(value, int) else _rounded(value)


class Gen3ValueDatabaseCodec(_TableCodec):
    name = "gen3vdb"
    title = "Value database"
    concept = "value-database"
    weak_ext = (".bin", ".xml")
    stems = ("vdb",)
    claims = (
        provenance.Claim(
            "gen3vdb.layout",
            "`VDB.BIN` / `VDB.XML` is a `CGtCommsDatabaseBuffer`: a 20-byte "
            "header, a signed-key-sorted `{f32 value, i32 key}` table, an "
            "array region, and a sorted `{i32 active, i32 key}` table of "
            "source `.cfg` files ending exactly at the end of the file; the "
            "key is `CGtHash` over field + section + '/' + path.",
            SUP, evidence="model.b3valuedb; the file table ends at EOF and both "
                          "tables are sorted on 75 of 75 held databases "
                          "(PS2, Xbox, PSP little-endian; Xbox 360 big-endian)",
            tier=provenance.STRUCTURAL,
            witnesses=(provenance.BURNOUT, provenance.REVERSED),
            about="format:gen3vdb"),
        provenance.Claim(
            "gen3vdb.names",
            "A row is named only when a candidate's hash equals its key: "
            "vehicle names from the build's own vehicle list, `.cfg` paths "
            "from the executables' strings.",
            SUP, evidence="a 32-bit hash match per named row",
            tier=provenance.STRUCTURAL,
            witnesses=(provenance.BURNOUT, provenance.REVERSED),
            about="format:gen3vdb"),
    )

    def claim(self, blob):
        e = _vdb_endian(blob)
        if e is None:
            return False, ""
        _t, nvalues, _a, nfiles, at = _vdb_header(blob, e)
        if at < b3valuedb.SIZEOF_HEADER + 8 * nvalues:
            return False, ""
        return True, ("a %s value-database header (%d value rows, %d file rows)"
                      % ("big-endian" if e == ">" else "little-endian",
                         nvalues, nfiles))

    def reads(self, blob):
        e = _vdb_endian(blob)
        if e is None:
            return False
        _t, nvalues, _a, nfiles, at = _vdb_header(blob, e)
        if at < b3valuedb.SIZEOF_HEADER + 8 * nvalues:
            return False
        end = at + 8 * nfiles
        # The file table ends exactly at EOF -- unless these bytes are the
        # identification window of a larger file (38 of the 75 held
        # databases are over 64 KiB), where EOF is not in view.
        if end != len(blob) and not (len(blob) == IDENTIFY_WINDOW
                                     and end > len(blob)):
            return False
        # The first rows are in signed-key order, as the engine searches them.
        n = min(nvalues, 64, (len(blob) - 24) // 8)
        keys = [struct.unpack_from(e + "i", blob, 24 + 8 * i)[0]
                for i in range(n)]
        return keys == sorted(keys) and len(set(keys)) == len(keys)

    def parse(self, blob, ctx=None):
        source = getattr(ctx, "source", "") if ctx is not None else ""
        names, npath = roster_near(source)
        tnames, tpath = tracks_near(source)
        view = view_value_database(blob, names, tnames)
        view.names_from = shown_path(npath, source)
        view.tracks_from = shown_path(tpath, source)
        return view

    def validate(self, view, ctx=None):
        c = Checker(self.name)
        db = view.db
        c.error(db.size == view.size, "FILE_TABLE_END",
                "the file table ends at %d and the file is %d bytes"
                % (db.size, view.size), claim="gen3vdb.layout")
        keys = [k for k, _v in db.values]
        c.error(keys == sorted(keys), "VALUES_NOT_SORTED",
                "the value table is not in signed-key order, so the engine's "
                "binary search cannot read it", claim="gen3vdb.layout")
        c.error(len(set(keys)) == len(keys), "DUPLICATE_KEY",
                "the value table holds a duplicate key", claim="gen3vdb.layout")
        fkeys = [k for k, _a in db.files]
        c.error(fkeys == sorted(fkeys), "FILES_NOT_SORTED",
                "the source-file table is not in signed-key order",
                claim="gen3vdb.layout")
        c.warn(not view.array_refusal, "ARRAY_POINTERS_UNVERIFIED",
               "the rows pointing into the array region could not be "
               "verified: %s" % view.array_refusal, claim="gen3vdb.layout")
        if view.names_from is None:
            c.note("VEHICLE_NAMES_UNRESOLVED",
                   "no vehicle list was found beside this file, so its "
                   "vehicles cannot be named; rows are listed by key",
                   claim="gen3vdb.names")
        else:
            c.note("VEHICLES",
                   "%d of %d vehicles in %s have parameters here; %d of %d "
                   "value rows are named" % (
                       len(view.vehicles), view.names_tried,
                       os.path.basename(view.names_from), view.explained,
                       len(db.values)), claim="gen3vdb.names")
        c.note("SOURCE_FILES", "%d of %d source-file rows are named"
               % (len(view.file_names), len(db.files)), claim="gen3vdb.names")
        c.count("value_rows", len(db.values))
        c.count("named_rows", view.explained)
        return c.report

    def outline(self, view, ctx=None):
        db = view.db
        root = OutlineNode(
            "Value database", kind=CONTAINER, offset=0, size=view.size,
            grade=OBS, claim="gen3vdb.layout",
            detail="%d rows, %d vehicles named" % (len(db.values),
                                                   len(view.vehicles)),
            fields=[("type", db.type), ("value rows", len(db.values)),
                    ("arrays", db.arrays), ("source-file rows", len(db.files)),
                    ("byte order", "big" if view.endian == ">" else "little"),
                    ("array-pointer rows", len(view.array_keys)),
                    ("vehicle names from", view.names_from or "none found"),
                    ("vehicles named", len(view.vehicles)),
                    ("rows named", "%d of %d" % (view.explained,
                                                 len(db.values))),
                    ("source files named", "%d of %d" % (len(view.file_names),
                                                         len(db.files)))])
        root.add(OutlineNode("Header", kind=LEAF, offset=0,
                             size=b3valuedb.SIZEOF_HEADER, grade=OBS,
                             claim="gen3vdb.layout",
                             fields=[("type", db.type),
                                     ("value rows", len(db.values)),
                                     ("arrays", db.arrays),
                                     ("file rows", len(db.files)),
                                     ("file table at", db.file_offset)]))
        vehicles = root.add(OutlineNode(
            "Vehicles (%d)" % len(view.vehicles), kind=CONTAINER, grade=OBS,
            claim="gen3vdb.names",
            detail="parameters by name, from %s" % (
                os.path.basename(view.names_from) if view.names_from
                else "no vehicle list found")))
        keyof = dict((v, k) for k, v in view.row_owner.items())
        for name, params in view.vehicles.items():
            fields = [("prefix", view.prefix.get(name, ""))]
            for triple, value in params.items():
                k = keyof.get((name, triple))
                fields.append((parameter_label(triple),
                               _vdb_value_text(view, k, value)))
            vehicles.add(OutlineNode(
                name, kind=LEAF, grade=OBS, claim="gen3vdb.names",
                detail="%d parameters" % len(params), fields=fields))
        files = root.add(OutlineNode(
            "Source files (%d)" % len(db.files), kind=CONTAINER,
            offset=db.file_offset, size=8 * len(db.files), grade=OBS,
            claim="gen3vdb.layout",
            detail="%d named" % len(view.file_names)))
        for i, (k, active) in enumerate(db.files):
            path = view.file_names.get(k)
            files.add(OutlineNode(
                path or "key %s" % _hex32(k), kind=LEAF,
                offset=db.file_offset + 8 * i, size=8,
                grade=OBS if path else UNK, claim="gen3vdb.names",
                fields=[("key", _hex32(k)), ("active", active),
                        ("path", path or "")]))
        rows = root.add(OutlineNode(
            "Value rows (%d)" % len(db.values), kind=CONTAINER,
            offset=b3valuedb.SIZEOF_HEADER, size=8 * len(db.values),
            grade=OBS, claim="gen3vdb.layout",
            detail="every row, named where a vehicle names it"))
        for i, (k, v) in enumerate(db.values):
            owner = view.row_owner.get(k)
            rows.add(OutlineNode(
                ("%s %s" % (owner[0], parameter_label(owner[1])) if owner
                 else "key %s" % _hex32(k)), kind=LEAF,
                offset=b3valuedb.SIZEOF_HEADER + 8 * i, size=8,
                grade=OBS if owner else UNK, claim="gen3vdb.names",
                detail=str(_vdb_value_text(view, k, v)),
                fields=[("key", _hex32(k)),
                        ("value", _vdb_value_text(view, k, v)),
                        ("word", _hex32(b3valuedb.word_of(v, view.endian)))]))
        region = len(db.array_region)
        if region:
            root.add(OutlineNode(
                "Array region", kind=LEAF, offset=db.array_base, size=region,
                grade=SUP, claim="gen3vdb.layout",
                detail="%d bytes, addressed by %d value rows"
                       % (region, len(view.array_keys))))
        return root

    def spans(self, view, blob, ctx=None):
        db = view.db
        n = len(db.values)
        return _ledger(self.name, len(blob), [
            (0, b3valuedb.SIZEOF_HEADER, "vdb/header", OBS),
            (b3valuedb.SIZEOF_HEADER, 8 * n, "vdb/value rows", OBS),
            (db.file_offset, 8 * len(db.files), "vdb/source-file rows", OBS)])

    def tables(self, view, ctx=None):
        params = vehicle_parameters()
        used = [t for t in params
                if any(t in p for p in view.vehicles.values())]
        keyof = dict((v, k) for k, v in view.row_owner.items())
        grid = []
        for name, p in view.vehicles.items():
            grid.append([name] + [
                _vdb_value_text(view, keyof.get((name, t)), p[t])
                if t in p else "" for t in used])
        rows = []
        for k, v in view.db.values:
            owner = view.row_owner.get(k)
            rows.append([_hex32(k), k, _vdb_value_text(view, k, v),
                         _hex32(b3valuedb.word_of(v, view.endian)),
                         owner[0] if owner else "",
                         parameter_label(owner[1]) if owner else ""])
        files = [[_hex32(k), a, view.file_names.get(k, "")]
                 for k, a in view.db.files]
        return [("vehicles", ["vehicle"] + [parameter_label(t) for t in used],
                 grid),
                ("value rows", ["key", "signed key", "value", "word",
                                "vehicle", "parameter"], rows),
                ("source files", ["key", "active", "path"], files)]


# ===========================================================================
# Vehicle list
# ===========================================================================
class VehicleRow(object):
    __slots__ = ("index", "name", "id", "drivable", "offset", "fields")

    def __init__(self, index, name, value, drivable, offset):
        self.index, self.name, self.id = index, name, value
        self.drivable, self.offset = drivable, offset
        self.fields = collections.OrderedDict()

    @property
    def class_name(self):
        return (self.name or "")[:4]


class VehicleListView(object):
    """One vehicle list of any layout, as rows a reader can compare."""

    __slots__ = ("layout", "label", "version", "count", "capacity", "endian",
                 "rows", "spans", "partial", "grade", "notes", "model",
                 "header", "size")

    def __init__(self, layout, label, model):
        self.layout, self.label, self.model = layout, label, model
        self.size = 0
        self.version = self.count = self.capacity = 0
        self.endian = "<"
        self.rows = []
        self.spans = []
        self.partial = False
        self.grade = OBS
        self.notes = []
        self.header = collections.OrderedDict()

    @property
    def drivable(self):
        return [r for r in self.rows if r.drivable]

    def __repr__(self):
        return "<VehicleListView %s v%d %d of %d>" % (
            self.layout, self.version, self.count, self.capacity)


#: Byte sizes of the vehicle-list layouts, measured over every held file.
VLIST_SIZES = (b3roster.SIZEOF, gen3partial.SIZE_VLIST_5376,
               b4vehiclelist.SIZE)

#: The version words of every held 4,096-byte roster: 6 (Burnout 3), 7 (the
#: 2005 Revenge demos), 9 (Revenge). Gates only the nameless sniff.
VLIST_ROSTER_VERSIONS = (6, 7, 9)

#: `b3roster`'s five arrays named as each title's evidence names them.
_B3_NAMES = (("drivable", "drivable (+8)"),
             ("kind", "EB3BoostBarSize (+520, inert in retail)"),
             ("traffic_key", "+2056 (unresolved)"),
             ("scalar", "crash score (+2568)"),
             ("per_vehicle", "+3080 (unresolved)"))
_CB4_NAMES = (("drivable", "mabVehicleIsDriveable"),
                  ("kind", "maeRaceCarRanks"),
                  ("traffic_key", "manVehicleMaxCrashScore"),
                  ("scalar", "manVehicleGrudgePoints"),
                  ("per_vehicle", "manVehiclePrice"))
#: `man8VehicleDefaultColour` in the Revenge 4,096-byte struct.
_REVENGE_COLOUR = 0xE08


def _rank_text(v):
    if 0 <= v < len(b4vehiclelist.RANKS):
        return "%d (%s)" % (v, b4vehiclelist.RANKS[v])
    return v


def _view_b3roster(blob):
    r = b3roster.read(blob)
    cb4 = r.word0 in (7, 9)
    if r.word0 == 6:
        label = ("4,096-byte structure of arrays, version 6: Burnout 3's "
                 "layout (21 of 21 held Burnout 3 files)")
    elif r.word0 == 9:
        label = ("4,096-byte CB4VehicleList, version 9: Burnout Revenge PS2 "
                 "and Xbox (named by the 2005-07-14 prototype, whose own file "
                 "is version 9)")
    elif r.word0 == 7:
        label = ("4,096-byte structure of arrays, version 7: the 2005 "
                 "Revenge demos (12 of 12), read with the version 9 names")
    else:
        label = ("4,096-byte structure of arrays, version %d: a version no "
                 "held file carries, read with b3roster's offsets" % r.word0)
    view = VehicleListView("b3roster", label, r)
    view.version, view.count, view.capacity = r.word0, r.count, b3roster.SLOTS
    view.grade = OBS if r.word0 in (6, 9) else INF
    names = _CB4_NAMES if cb4 else _B3_NAMES
    for v in r.vehicles:
        row = VehicleRow(v.index, v.name, v.id, v.drivable == 1,
                         b3roster.OFF_ID + 8 * v.index)
        for attr, label_ in names:
            value = getattr(v, attr)
            row.fields[label_] = _rank_text(value) if (
                cb4 and attr == "kind") else value
        if cb4:
            row.fields["man8VehicleDefaultColour"] = blob[_REVENGE_COLOUR
                                                          + v.index]
        view.rows.append(row)
    view.spans = [(0, 8, "vlist/header", OBS)]
    for attr, off in b3roster.U32_ARRAYS:
        view.spans.append((off, 4 * r.count, "vlist/%s" % attr, view.grade))
    view.spans.append((b3roster.OFF_ID, 8 * r.count, "vlist/id", OBS))
    if cb4:
        view.spans.append((_REVENGE_COLOUR, r.count, "vlist/colour",
                           view.grade))
    bad = [v.name for v in r.vehicles if v.drivable not in (0, 1)]
    if bad:
        view.notes.append(("ERROR", "DRIVABLE_NOT_A_FLAG",
                           "%s neither 0 nor 1, first %s"
                           % (counted(len(bad), "drivable word is",
                                      "drivable words are"), bad[0])))
    return view


def _leftover(word):
    return "uninitialised (%s)" % _hex32(word)


def _crash_breaker(word, drivable):
    """A Crash Breaker power or radius, or a sentence when nobody wrote it.

    On Dominator no vehicle has one: the fill or zero on the 36 player cars,
    and on the 48 traffic vehicles a different random word each, where Legends
    writes 2.0 and 15.0 on 73 of its 89 cars and leaves the same random words
    on its traffic (measured 2026-12-23 on every distinct list). Those words
    were shown as decimals until then, from -8.5e+36 to 2.6e+26. A written
    value is a small positive number; a traffic vehicle's must also be a round
    one, because a few random words fall in that range.
    """
    value = _f32_of(word)
    if not word or 1e-3 <= value <= 1e4 and (drivable or not word & 0xFF):
        return _rounded(value)
    return _leftover(word)


def _view_dominator(blob):
    m = b4vehiclelist.read_dominator(blob)
    view = VehicleListView(
        "CBoVehicleList",
        "8,192-byte CBoVehicleList, version 2: Burnout Dominator "
        "(named by the 2007-01-31 prototype's debug types)", m)
    view.version, view.count, view.capacity = m.version, m.count, m.capacity
    fill = 0
    for v in m.vehicles:
        row = VehicleRow(v.index, v.name, v.id, v.drivable, v.offset)
        raw = struct.unpack_from("<3I", blob, v.offset + 0x0C)
        row.fields["mxVehicleFlags"] = _hex32(v.flags)
        row.fields["mrCrashBreakerPower"] = _crash_breaker(raw[0], v.drivable)
        row.fields["mrCrashBreakerRadius"] = _crash_breaker(raw[1], v.drivable)
        # A player car has no crash score: the fill, zero, or on six of them
        # 0x00401399, an address in the authoring tool [inferred].
        row.fields["mnVehicleMaxCrashScore"] = (
            _leftover(raw[2]) if raw[2] and v.drivable else v.max_crash_score)
        fill += sum(1 for k in ("mrCrashBreakerPower", "mrCrashBreakerRadius",
                                "mnVehicleMaxCrashScore")
                    if isinstance(row.fields[k], str))
        row.fields["mn8VehicleDefaultColour"] = v.default_colour
        row.fields["meSeries"] = v.series_name
        view.rows.append(row)
    view.header["mbIsVolatile (file word)"] = _hex32(m.volatile_word)
    view.header["mpNextList (file word)"] = _hex32(m.next_word)
    view.spans = [(0, 8, "vlist/header", OBS),
                  (b4vehiclelist.DOM_ENTRIES, b4vehiclelist.DOM_ENTRY * m.count,
                   "vlist/maVehicles", OBS)]
    if fill:
        view.notes.append(("INFO", "UNINITIALISED_FIELDS",
                           "%d Crash Breaker or crash-score words hold "
                           "memory the authoring tool did not write: the "
                           "fill 0xCCCCCCCC, or a random word (inferred from "
                           "both patterns); shown as such, never as a value"
                           % fill))
    odd = sum(1 for v in m.vehicles
              if v.series is not None and v.series >= len(b4vehiclelist.SERIES))
    if odd:
        view.notes.append(("INFO", "SERIES_OUTSIDE_ENUM",
                           "%d meSeries bytes lie outside the prototype's "
                           "ERaceVehicleSeries 0..8" % odd))
    return view


def _view_x360(blob):
    m = b4vehiclelist.read_revenge_x360(blob)
    view = VehicleListView(
        "CB4VehicleList-150",
        "8,192-byte CB4VehicleList, version 9, big-endian, 150 slots: "
        "Burnout Revenge Xbox 360 (stride measured; names carried from the "
        "PS2 struct by agreement with PS2 retail)", m)
    view.version, view.count, view.capacity = m.version, m.count, m.capacity
    view.endian = ">"
    view.grade = SUP
    offs = b4vehiclelist._x360_offsets()
    for v in m.vehicles:
        row = VehicleRow(v.index, v.name, v.id, v.drivable,
                         offs["id"][0] + 8 * v.index)
        row.fields["mabVehicleIsDriveable"] = int(v.drivable)
        row.fields["maeRaceCarRanks"] = _rank_text(v.rank)
        row.fields["manVehicleMaxCrashScore"] = v.max_crash_score
        row.fields["manVehicleGrudgePoints"] = v.grudge_points
        row.fields["manVehiclePrice"] = v.price
        row.fields["man8VehicleDefaultColour"] = v.default_colour
        view.rows.append(row)
    view.spans = [(0, 8, "vlist/header", OBS)]
    for name, (o, width) in offs.items():
        if name != "end":
            view.spans.append((o, width * m.count, "vlist/%s" % name, SUP))
    return view


def _view_legends(blob):
    m = gen3partial.read_legends_vehicle_list(blob)
    view = VehicleListView(
        "SoA-160-partial",
        "5,376-byte structure of arrays, version 7, 160 slots: Burnout "
        "Legends (partial: arrays located, three named by agreement with "
        "Burnout 3)", m)
    view.version, view.count, view.capacity = m.version, m.count, m.capacity
    view.partial = True
    view.grade = INF
    for r in m.rows:
        row = VehicleRow(r.index, r.name, r.id, r.drivable,
                         m.id_offset + 8 * r.index)
        for k, v in r.fields.items():
            if k == "flags":
                row.fields["flags"] = _hex32(v)
            elif k.startswith("u32 @+0x07") or k.startswith("u32 @+0x0A"):
                # 2.0 and 15.0 on every car that has one, Dominator's
                # `mrCrashBreakerPower` and `Radius` by place and by what the
                # traffic holds (correlated, so not named).
                value = _crash_breaker(v, r.drivable)
                row.fields[k] = (value if isinstance(value, str) else
                                 "%s (f32 %s)" % (_hex32(v), value))
            elif k.startswith("u32 @+0x05") and v > 0xFFFF:
                row.fields[k] = _leftover(v)    # 0..6 on every car
            else:
                row.fields[k] = v
        view.rows.append(row)
    view.spans = [(0, 8, "vlist/header", OBS)] + [
        (o, w * m.count, "vlist/%s" % n, INF) for n, o, w in m.arrays]
    view.notes.append(("INFO", "PARTIAL_LAYOUT",
                       "the Legends layout is located, not named: three of "
                       "five u32 arrays carry no name (model.gen3partial)"))
    return view


def read_vehicle_list(blob):
    """A `VehicleListView` for any held layout, or `VariantRefused`."""
    view = _vehicle_list_view(blob)
    view.size = len(blob)
    return view


def _vehicle_list_view(blob):
    n = len(blob)
    if n == b3roster.SIZEOF:
        if _version_endian(blob) == ">":
            raise VariantRefused(
                "a big-endian 4,096-byte vehicle list (version %d): no held "
                "file has this layout and b3roster reads only little-endian"
                % _u32(blob, 0, ">"))
        return _view_b3roster(blob)
    if n == b4vehiclelist.SIZE:
        which = b4vehiclelist.layout_of(blob)
        if which == b4vehiclelist.CBO_LIST:
            return _view_dominator(blob)
        if which == b4vehiclelist.CB4_LIST_150:
            return _view_x360(blob)
        try:
            b4vehiclelist.read(blob)
        except b4vehiclelist.VehicleListRefused as exc:
            raise VariantRefused("an 8,192-byte vehicle list that is neither "
                                 "held layout: %s" % exc)
    if n == gen3partial.SIZE_VLIST_5376:
        return _view_legends(blob)
    raise VariantRefused(
        "a %d-byte vehicle list: the held layouts are 4,096 bytes (Burnout 3, "
        "Revenge PS2 and Xbox), 5,376 (Legends) and 8,192 (Dominator, Revenge "
        "Xbox 360), and none of them is this length" % n)


class Gen3VehicleListCodec(_TableCodec):
    name = "gen3vlist"
    title = "Vehicle list"
    stems = ("vlist",)
    claims = (
        provenance.Claim(
            "gen3vlist.layouts",
            "`VLIST.BIN` is one of four layouts told apart by length, version "
            "word and byte order: 4,096 bytes (`b3roster`; Burnout 3 v6, "
            "Revenge v7 demos and v9), 8,192 bytes little-endian v2 "
            "(Dominator `CBoVehicleList`), 8,192 bytes big-endian v9 (Revenge "
            "Xbox 360, 150 slots), 5,376 bytes v7 (Legends, partial).",
            SUP, evidence="every held VLIST of the four titles; "
                          "model.b4vehiclelist, model.gen3partial",
            tier=provenance.STRUCTURAL,
            witnesses=(provenance.BURNOUT, provenance.REVERSED),
            about="format:gen3vlist"),
    )

    def claim(self, blob):
        if len(blob) not in VLIST_SIZES:
            return False, ""
        e = _version_endian(blob, 64)
        if e is None:
            return False, ""
        count = _u32(blob, 4, e)
        if count > 256:
            return False, ""
        return True, ("a %d-byte vehicle list, version %d, %d vehicles"
                      % (len(blob), _u32(blob, 0, e), count))

    def reads(self, blob):
        """Strict. **A 4,096-byte track list reads as a roster** — `b3roster`
        finds 0/1 words at +8 (its point-to-point flags) and GtIDs at +0x408
        (its track IDs, at the very offset a roster keeps vehicle IDs) — so
        a nameless 4,096-byte file is accepted only at a roster version and
        with every `+520` word inside the widest enum measured there
        (`EB4RaceCarRank`, 0..12). Measured over every corpus file's 64 KiB
        window: without the two checks this sniff claimed all 45 held
        version-4 track lists (Burnout 3, Legends, the Revenge demos)."""
        if len(blob) not in VLIST_SIZES:
            return False
        view = read_vehicle_list(blob)
        if view.layout == "b3roster":
            return (view.version in VLIST_ROSTER_VERSIONS and all(
                v.drivable in (0, 1) and v.kind <= 12
                for v in view.model.vehicles))
        return True

    def parse(self, blob, ctx=None):
        return read_vehicle_list(blob)

    def validate(self, view, ctx=None):
        c = Checker(self.name)
        names = [r.name for r in view.rows]
        dup = [n for n, k in collections.Counter(names).items() if k > 1]
        c.error(not dup, "DUPLICATE_VEHICLE",
                "%s listed twice, first %s"
                % (counted(len(dup), "name"), dup[0] if dup else ""), claim="gen3vlist.layouts")
        c.error(view.count <= view.capacity, "COUNT_OVER_CAPACITY",
                "the count is %d and the arrays hold %d"
                % (view.count, view.capacity), claim="gen3vlist.layouts")
        for severity, code, msg in view.notes:
            if severity == "ERROR":
                c.error(False, code, msg, claim="gen3vlist.layouts")
            else:
                c.note(code, msg, claim="gen3vlist.layouts")
        c.note("VEHICLES", "%s; %d vehicles, %d drivable, %d traffic"
               % (view.label, view.count, len(view.drivable),
                  view.count - len(view.drivable)), claim="gen3vlist.layouts")
        c.count("vehicles", view.count)
        return c.report

    def outline(self, view, ctx=None):
        root = OutlineNode(
            "Vehicle list", kind=CONTAINER, offset=0, size=view.size,
            grade=view.grade, claim="gen3vlist.layouts",
            detail="%d vehicles, %d drivable" % (view.count,
                                                 len(view.drivable)),
            fields=[("layout", view.label), ("version", view.version),
                    ("vehicles", view.count), ("slots", view.capacity),
                    ("drivable", len(view.drivable)),
                    ("traffic", view.count - len(view.drivable)),
                    ("byte order", "big" if view.endian == ">" else "little"),
                    ("partial", view.partial)] + list(view.header.items()))
        for r in view.rows:
            root.add(OutlineNode(
                r.name, kind=LEAF, offset=r.offset, size=8, grade=view.grade,
                claim="gen3vlist.layouts",
                detail="slot %d, %s, class %s" % (
                    r.index, "drivable" if r.drivable else "traffic",
                    r.class_name),
                fields=[("slot", r.index), ("name", r.name),
                        ("CGtID", "0x%016X" % r.id),
                        ("class (name prefix)", r.class_name),
                        ("drivable", r.drivable)] + list(r.fields.items())))
        return root

    def spans(self, view, blob, ctx=None):
        return _ledger(self.name, len(blob), view.spans)

    def tables(self, view, ctx=None):
        keys = []
        for r in view.rows:
            for k in r.fields:
                if k not in keys:
                    keys.append(k)
        rows = [[r.index, r.name, "0x%016X" % r.id, r.class_name,
                 int(bool(r.drivable))] + [r.fields.get(k, "") for k in keys]
                for r in view.rows]
        return [("vehicles", ["slot", "name", "CGtID", "class", "drivable"]
                 + keys, rows)]


# ===========================================================================
# Track list
# ===========================================================================
class TrackRow(object):
    __slots__ = ("index", "name", "id", "offset", "fields")

    def __init__(self, index, name, value, offset):
        self.index, self.name, self.id, self.offset = index, name, value, offset
        self.fields = collections.OrderedDict()


class TrackListView(object):
    __slots__ = ("layout", "label", "version", "count", "capacity", "endian",
                 "rows", "spans", "partial", "grade", "model")

    def __init__(self, layout, label, model):
        self.layout, self.label, self.model = layout, label, model
        self.version = self.count = self.capacity = 0
        self.endian = "<"
        self.rows = []
        self.spans = []
        self.partial = False
        self.grade = OBS


CB4_TRACKLIST = "CB4TrackList"
CBO_TRACKLIST = "CBoTrackList"


def read_track_list(blob):
    """A `TrackListView` for any held layout, or `VariantRefused`."""
    if len(blob) != tracklist.SIZE:
        raise VariantRefused(
            "a %d-byte track list: every held track list is %d bytes"
            % (len(blob), tracklist.SIZE))
    e = _version_endian(blob, 64) or "<"
    got = []
    errors = []
    # `tracklist` keys its layouts by title; this module names them by the
    # struct, so nothing below decides on a title.
    for key, struct_name in (("revenge", CB4_TRACKLIST),
                             ("dominator", CBO_TRACKLIST)):
        try:
            got.append((struct_name, key, tracklist.read(blob, key, e)))
        except tracklist.TrackListError as exc:
            errors.append("%s: %s" % (struct_name, exc))
    if len(got) > 1:
        raise VariantRefused(
            "both CB4TrackList (Revenge) and CBoTrackList (Dominator) read "
            "this file, and nothing in it says which it is")
    if got:
        layout, key, m = got[0]
        L = tracklist.LAYOUTS[key]
        if layout == CB4_TRACKLIST:
            label = ("4,096-byte CB4TrackList, %d slots: Burnout Revenge "
                     "(2005-07-14 prototype debug types)" % L["capacity"])
        else:
            label = ("4,096-byte CBoTrackList, %d slots: Burnout Dominator "
                     "(2007-01-31 prototype debug types)" % L["capacity"])
        view = TrackListView(layout, label, m)
        view.version, view.count, view.capacity = m.version, m.count, m.capacity
        view.endian = e
        for t in m.tracks:
            row = TrackRow(t.slot, t.name, t.id, L["ids"] + 8 * t.slot)
            for key, value in t.flags.items():
                row.fields[key] = value
            if layout == CB4_TRACKLIST:
                row.fields["folder"] = t.folder
                loc = t.locale
                row.fields["locale"] = (tracklist.LOCALES[loc]
                                        if loc < len(tracklist.LOCALES)
                                        else "none")
            view.rows.append(row)
        view.spans = [(0, 8, "tlist/header", OBS),
                      (L["ids"], 8 * m.count, "tlist/maTrackIDs", OBS)] + [
            (o, 4 * m.count, "tlist/%s" % k, OBS) for k, o in L["flags"]]
        return view
    which = gen3partial.track_list_layout(blob) if e == "<" else None
    if which is not None:
        reader = (gen3partial.read_b3_track_list
                  if which == gen3partial.B3_TLIST
                  else gen3partial.read_revenge_demo_track_list)
        m = reader(blob)
        if which == gen3partial.B3_TLIST:
            label = ("4,096-byte track list, version 4, IDs at +0x408: "
                     "Burnout 3 and Burnout Legends (partial: flags named by "
                     "correlation)")
        else:
            label = ("4,096-byte track list, version 4, IDs at +0x608: the "
                     "2005 Revenge demos (partial: CB4TrackList's arrays at a "
                     "128-slot stride, inferred)")
        view = TrackListView(which, label, m)
        view.version, view.count, view.capacity = m.version, m.count, m.capacity
        view.partial, view.grade = True, INF
        for r in m.rows:
            row = TrackRow(r.index, r.name, r.id, m.id_offset + 8 * r.index)
            row.fields.update(r.fields)
            view.rows.append(row)
        view.spans = [(0, 8, "tlist/header", OBS)] + [
            (o, w * m.count, "tlist/%s" % n, INF if n != "id" else OBS)
            for n, o, w in m.arrays]
        return view
    raise VariantRefused(
        "a 4,096-byte track list, version %d, count %d, %s-endian: neither "
        "CB4TrackList (Revenge) nor CBoTrackList (Dominator) reads it (%s), "
        "and its IDs are at neither +0x408 (Burnout 3, Legends) nor +0x608 "
        "(Revenge demos)" % (_u32(blob, 0, e), struct.unpack_from(
            e + "i", blob, 4)[0], "big" if e == ">" else "little",
            "; ".join(errors)))


class Gen3TrackListCodec(_TableCodec):
    name = "gen3tlist"
    title = "Track list"
    stems = ("tlist",)
    claims = (
        provenance.Claim(
            "gen3tlist.layouts",
            "`TLIST.BIN` is 4,096 bytes in four layouts: Revenge "
            "`CB4TrackList` (52 slots), Dominator `CBoTrackList` (50), and "
            "two partial 128-slot layouts (Burnout 3 and Legends, IDs at "
            "+0x408; the Revenge demos, IDs at +0x608).",
            SUP, evidence="model.tracklist, model.gen3partial; every held "
                          "TLIST of the four titles",
            tier=provenance.STRUCTURAL,
            witnesses=(provenance.BURNOUT, provenance.REVERSED),
            about="format:gen3tlist"),
    )

    def claim(self, blob):
        if len(blob) != tracklist.SIZE:
            return False, ""
        e = _version_endian(blob, 64)
        if e is None:
            return False, ""
        count = struct.unpack_from(e + "i", blob, 4)[0]
        if not 0 < count <= 128:
            return False, ""
        return True, "a 4,096-byte track list, version %d, %d tracks" % (
            _u32(blob, 0, e), count)

    def reads(self, blob):
        """Strict: a held layout reads it and every ID is shaped like a
        track ID (`US_C1_V1`), as every held one is."""
        if len(blob) != tracklist.SIZE:
            return False
        view = read_track_list(blob)
        return all(len(r.name) == 8 and r.name[2] == r.name[5] == "_"
                   for r in view.rows)

    def parse(self, blob, ctx=None):
        return read_track_list(blob)

    def validate(self, view, ctx=None):
        c = Checker(self.name)
        names = [r.name for r in view.rows]
        c.error(len(set(names)) == len(names), "DUPLICATE_TRACK",
                "a track ID is listed twice", claim="gen3tlist.layouts")
        if view.partial:
            c.note("PARTIAL_LAYOUT", "%s; flag names are correlations, not "
                   "debug names" % view.label, claim="gen3tlist.layouts")
        c.note("TRACKS", "%d tracks of %d slots" % (view.count, view.capacity),
               claim="gen3tlist.layouts")
        c.count("tracks", view.count)
        return c.report

    def outline(self, view, ctx=None):
        root = OutlineNode(
            "Track list", kind=CONTAINER, offset=0, size=tracklist.SIZE,
            grade=view.grade, claim="gen3tlist.layouts",
            detail="%d tracks" % view.count,
            fields=[("layout", view.label), ("version", view.version),
                    ("tracks", view.count), ("slots", view.capacity),
                    ("byte order", "big" if view.endian == ">" else "little"),
                    ("partial", view.partial)])
        for r in view.rows:
            flags = [k for k, v in r.fields.items() if v is True]
            root.add(OutlineNode(
                r.name, kind=LEAF, offset=r.offset, size=8, grade=view.grade,
                claim="gen3tlist.layouts",
                detail="slot %d%s" % (r.index, (", " + ", ".join(flags))
                                      if flags else ""),
                fields=[("slot", r.index), ("track ID", r.name),
                        ("CGtID", "0x%016X" % r.id)] + list(r.fields.items())))
        return root

    def spans(self, view, blob, ctx=None):
        return _ledger(self.name, len(blob), view.spans)

    def tables(self, view, ctx=None):
        keys = []
        for r in view.rows:
            for k in r.fields:
                if k not in keys:
                    keys.append(k)
        return [("tracks", ["slot", "track ID", "CGtID"] + keys,
                 [[r.index, r.name, "0x%016X" % r.id]
                  + [r.fields.get(k, "") for k in keys] for r in view.rows])]


# ===========================================================================
# Stage headers
# ===========================================================================
class StageHeaderView(object):
    __slots__ = ("model", "endian", "size")

    def __init__(self, model, endian, size):
        self.model, self.endian, self.size = model, endian, size


#: Burnout 3 and Legends keep the Revenge stage fields at +0x390,
#: but start records at +0x278 and store the count at +0x260. Version 7
#: uses 984-byte records; 8 and 9 use 992-byte records. Measured across
#: 27 reachable files (four Legends census paths are absent now).
_LEGACY_STAGE_HEADER = 0x278
_LEGACY_STAGE_COUNT = 0x260
_LEGACY_STAGE_SIZES = {7: 984, 8: 992, 9: 992}


class LegacyStageHeaders(object):
    def __init__(self, blob, endian, version):
        self.version = version
        self.record_size = _LEGACY_STAGE_SIZES[version]
        self.count = struct.unpack_from(endian + "i", blob,
                                        _LEGACY_STAGE_COUNT)[0]
        end = _LEGACY_STAGE_HEADER + self.count * self.record_size
        if self.count < 1 or end > len(blob):
            raise VariantRefused(
                "version %d declares %d stages of %d bytes from +0x%X, "
                "past the %d-byte file" % (version, self.count,
                self.record_size, _LEGACY_STAGE_HEADER, len(blob)),
                _LEGACY_STAGE_COUNT, "stagehed/count")
        self.spare = (len(blob) - end) // self.record_size
        self.legacy = True
        self.header_size, self.count_at, self.shift = (
            _LEGACY_STAGE_HEADER, _LEGACY_STAGE_COUNT, 0)
        self.records = [stagehed.StageHeader(
            blob, i, _LEGACY_STAGE_HEADER + i * self.record_size, 0, endian,
            version) for i in range(self.count)]


#: Dominator PS2 (debug witness) and PSP stage headers. The PSP fields
#: agree with CB4 offsets but the front header and record are shorter. The PS2
#: record keeps them too; until 2026-12-23 it was read eight bytes on, so its
#: track was the stage's ID and its thresholds were the words after them.
_DOM_STAGE_LAYOUTS = {19: (0x988, 0x968, 1008, 0),
                      11: (0x338, 0x314, 1000, 0)}


class DominatorStageHeaders(object):
    def __init__(self, blob, endian, version):
        self.version = version
        self.header_size, self.count_at, self.record_size, self.shift = (
            _DOM_STAGE_LAYOUTS[version])
        self.count = struct.unpack_from(endian + "i", blob, self.count_at)[0]
        end = self.header_size + self.count * self.record_size
        if self.count < 1 or end > len(blob):
            raise VariantRefused(
                "Dominator version %d declares %d stages of %d bytes from "
                "+0x%X, past the %d-byte file" % (version, self.count,
                self.record_size, self.header_size, len(blob)),
                self.count_at, "stagehed/count")
        self.spare = (len(blob) - end) // self.record_size
        self.legacy = True
        self.records = [stagehed.StageHeader(
            blob, i, self.header_size + i * self.record_size,
            self.shift, endian, version) for i in range(self.count)]


def read_stage_headers(blob):
    e = _version_endian(blob, 64)
    if e is None:
        raise VariantRefused(
            "the version word reads %d little-endian and %d big-endian; a "
            "stage header file opens with a small one"
            % (_u32(blob, 0, "<"), _u32(blob, 0, ">")))
    version = _u32(blob, 0, e)
    if version in _LEGACY_STAGE_SIZES:
        return StageHeaderView(LegacyStageHeaders(blob, e, version),
                               e, len(blob))
    if version in _DOM_STAGE_LAYOUTS:
        return StageHeaderView(DominatorStageHeaders(blob, e, version),
                               e, len(blob))
    if version not in stagehed.GEOMETRY:
        raise VariantRefused(
            "stage headers version %d (%s bytes) has no measured record "
            "geometry" % (version, "{:,}".format(len(blob))),
            0, "stagehed/version")
    return StageHeaderView(stagehed.read(blob, e), e, len(blob))


class Gen3StageHeaderCodec(_TableCodec):
    name = "gen3stagehed"
    title = "Stage headers"
    stems = ("stagehed", "distahed")
    claims = (
        provenance.Claim(
            "gen3stagehed.layout",
            "`STAGEHED.BIN` has a count and fixed-size stage records. Burnout 3 "
            "and Legends versions 7, 8, 9 use a 0x278-byte header and "
            "984/992-byte records; Revenge 16/18 uses a 0x988-byte header "
            "and 1000/1008-byte records. Dominator versions 11/19 use "
            "0x338/0x988-byte headers and 1000/1008-byte records.",
            OBS, evidence="model.stagehed; 2005-07-14 prototype debug types",
            tier=provenance.DECLARED,
            witnesses=(provenance.BURNOUT, provenance.REVERSED),
            about="format:gen3stagehed"),
    )

    def claim(self, blob):
        if len(blob) < stagehed.HEADER:
            return False, ""
        e = _version_endian(blob, 64)
        if e is None:
            return False, ""
        return True, "a %d-byte stage-header file, version %d" % (
            len(blob), _u32(blob, 0, e))

    def reads(self, blob):
        if len(blob) < stagehed.HEADER:
            return False
        e = _version_endian(blob, 64)
        if e is None:
            return False
        version = _u32(blob, 0, e)
        if version in _LEGACY_STAGE_SIZES:
            size, shift = _LEGACY_STAGE_SIZES[version], 0
            header, count_at = _LEGACY_STAGE_HEADER, _LEGACY_STAGE_COUNT
        elif version in _DOM_STAGE_LAYOUTS:
            header, count_at, size, shift = _DOM_STAGE_LAYOUTS[version]
        elif version in stagehed.GEOMETRY:
            size, shift = stagehed.GEOMETRY[version]
            header, count_at = stagehed.HEADER, stagehed.COUNT
        else:
            return False
        count = struct.unpack_from(e + "i", blob, count_at)[0]
        need = header + count * size
        if count < 1 or (need > len(blob) and len(blob) != IDENTIFY_WINDOW):
            return False
        track_at = header + 0x390 + shift
        if track_at + 8 > len(blob):
            return False
        track = struct.unpack_from(e + "Q", blob, track_at)[0]
        if version in stagehed.GEOMETRY and any(
                blob[8:min(stagehed.COUNT, 0x408)]):
            return False
        return gtid.plausible(track)

    def parse(self, blob, ctx=None):
        return read_stage_headers(blob)

    def validate(self, view, ctx=None):
        m = view.model
        c = Checker(self.name)
        bad = [r.index for r in m.records
               if not gtid.plausible(r.track_id) or r.laps < 0 or r.drivers < 0]
        c.warn(not bad, "IMPLAUSIBLE_RECORD",
               "%s a track ID that is not a GtID or a "
               "negative count, first record %s"
               % (counted(len(bad), "record carries", "records carry"),
                  bad[0] if bad else ""),
               claim="gen3stagehed.layout")
        c.note("STAGES", "version %d, %d records of %d bytes, room for %d more"
               % (m.version, m.count, m.record_size, m.spare),
               claim="gen3stagehed.layout")
        c.count("stages", m.count)
        return c.report

    def outline(self, view, ctx=None):
        m = view.model
        root = OutlineNode(
            "Stage headers", kind=CONTAINER, offset=0, size=view.size,
            grade=OBS, claim="gen3stagehed.layout",
            detail="%d stages" % m.count,
            fields=[("version", m.version), ("stages", m.count),
                    ("record size", m.record_size), ("spare records", m.spare),
                    ("byte order", "big" if view.endian == ">" else "little")])
        legacy = getattr(m, "legacy", False)
        root.add(OutlineNode(
            "Stage header" if legacy else "CB4GameDataStruct header",
            kind=LEAF, offset=0,
            size=m.header_size if legacy else stagehed.HEADER,
            grade=OBS, claim="gen3stagehed.layout",
            detail="version and stage count read; other header fields carried"))
        groups = collections.OrderedDict()
        for r in m.records:
            groups.setdefault(r.track_id, []).append(r)
        for track, recs in groups.items():
            node = root.add(OutlineNode(
                _gtid_text(track), kind=CONTAINER, grade=OBS,
                claim="gen3stagehed.layout", detail="%d stages" % len(recs)))
            for r in recs:
                node.add(OutlineNode(
                    _gtid_text(r.stage_id), kind=LEAF, offset=r.offset,
                    size=m.record_size, grade=OBS, claim="gen3stagehed.layout",
                    detail="record %d, %d laps, %d drivers"
                           % (r.index, r.laps, r.drivers),
                    fields=[("record", r.index),
                            ("mTrackID", _gtid_text(r.track_id)),
                            ("mStageID", _gtid_text(r.stage_id)),
                            ("mrGoldThreshold", _rounded(r.gold)),
                            ("mrSilverThreshold", _rounded(r.silver)),
                            ("mrBronzeThreshold", _rounded(r.bronze))]
                    + [(name, value) for name, value in (
                        ("mrTimeLimit", _rounded(r.time_limit)),
                        ("mnNumDrivers", r.drivers),
                        ("mnRaceTime", r.race_time),
                        ("mnNumLaps", r.laps)) if value is not None]
                    + [("+0x%X (not understood)" % at, value)
                       for at, value in r.unread]))
        return root

    def spans(self, view, blob, ctx=None):
        m = view.model
        if getattr(m, "legacy", False):
            out = [(0, 4, "stagehed/version", OBS),
                   (m.count_at, 4, "stagehed/count", OBS)]
            words = stagehed.EVENT_WORDS[m.version]
            for r in m.records:
                base = r.offset + 0x390 + m.shift
                out.extend(((base, 16, "stagehed/IDs", OBS),
                            (base + 16, 12, "stagehed/thresholds", OBS)))
                out.extend((r.offset + stagehed.EVENT_AT + m.shift + 4 * k, 4,
                            "stagehed/%s" % name, OBS)
                           for k, name in enumerate(words) if name)
        else:
            out = [(0, 4, "stagehed/version", OBS),
                   (stagehed.COUNT, 4, "stagehed/count", OBS)]
            out += [(r.offset, m.record_size, "stagehed/record", OBS)
                    for r in m.records]
        return _ledger(self.name, len(blob), out)

    def tables(self, view, ctx=None):
        m = view.model
        words = stagehed.EVENT_WORDS[m.version]
        named = [w for w in words if w]
        unread = ["+0x%X (not understood)" % (stagehed.EVENT_AT + m.shift
                                              + 4 * k)
                  for k, w in enumerate(words) if not w]
        return [("stages", ["record", "track", "stage", "gold", "silver",
                            "bronze"]
                 + [w.replace("_", " ") for w in named] + unread,
                 [[r.index, _gtid_text(r.track_id), _gtid_text(r.stage_id),
                   _rounded(r.gold), _rounded(r.silver), _rounded(r.bronze)]
                  + [_rounded(getattr(r, w)) if w == "time_limit"
                     else getattr(r, w) for w in named]
                  + [value for _at, value in r.unread]
                  for r in m.records])]


# ===========================================================================
# Progression data
# ===========================================================================
class ProgressionView(object):
    __slots__ = ("layout", "model", "endian", "size")

    def __init__(self, layout, model, endian, size):
        self.layout, self.model, self.endian, self.size = (layout, model,
                                                           endian, size)


CB4_PROGRESSION = "CB4ProgressionDataStruct"
CB3_PROGRESSION = "CB3ProgressionDataStruct"


CBO_PROGRESSION = "CBoProgressionPackDataStruct"


class DominatorProgression(object):
    """Dominator's debug-declared series, challenge and stage arrays.

    Pointers are absolute file offsets: the seven 48-byte series start at +32;
    the first reward array starts at +0x170, directly after them. Struct
    sizes and member names come from the 2007-01-31 PS2 debug witness.
    """

    def __init__(self, blob, endian):
        if len(blob) < 32:
            raise VariantRefused("Dominator progression root needs 32 bytes",
                                 0, "progression/root")
        self.version = _u32(blob, 0, endian)
        self.endian = endian
        self.size = len(blob)
        self.sections = [(0, 32, "root")]
        self.series = []
        u = lambda off: _u32(blob, off, endian)
        s = lambda off: struct.unpack_from(endian + "i", blob, off)[0]

        def array(off, count, stride, label):
            if count < 0 or count > 4096 or (count and
                    (off < 32 or off + count * stride > len(blob))):
                raise VariantRefused(
                    "%s: %d records of %d bytes at +0x%X exceed the %d-byte "
                    "file" % (label, count, stride, off, len(blob)),
                    off, "progression/" + label)
            if count:
                self.sections.append((off, count * stride, label))
            return off

        series_at, series_count = u(4), s(8)
        global_at, global_count = u(12), s(16)
        self.data_end = u(20)
        self.challenge_strings_size = u(24)
        self.achievement_strings_size = u(28)
        array(series_at, series_count, 48, "series")
        for i in range(series_count):
            off = series_at + 48 * i
            challenges_at, challenges_count = u(off + 16), s(off + 20)
            rewards_at, rewards_count = u(off + 24), s(off + 28)
            achievements_at, achievements_count = u(off + 32), s(off + 36)
            series = {"offset": off, "tournament": bool(blob[off + 40]),
                      "vehicle": struct.unpack_from(endian + "Q", blob, off)[0],
                      "challenges": [], "rewards": [], "achievements": []}
            array(rewards_at, rewards_count, 32, "series %d rewards" % i)
            for j in range(rewards_count):
                r = rewards_at + 32 * j
                series["rewards"].append({"offset": r,
                    "id": struct.unpack_from(endian + "Q", blob, r)[0],
                    "criterion": s(r + 8), "value": s(r + 12),
                    "string_id": struct.unpack_from(endian + "Q", blob, r + 24)[0]})
            array(achievements_at, achievements_count, 40,
                  "series %d achievements" % i)
            for j in range(achievements_count):
                a = achievements_at + 40 * j
                series["achievements"].append({"offset": a,
                    "string_id": struct.unpack_from(endian + "Q", blob, a + 32)[0]})
            array(challenges_at, challenges_count, 80,
                  "series %d challenges" % i)
            for j in range(challenges_count):
                c = challenges_at + 80 * j
                stages_at, stages_count = u(c + 56), s(c + 60)
                challenge = {"offset": c, "type": s(c + 52),
                             "global_index": s(c + 44),
                             "strings_index": s(c + 48),
                             "string_id": struct.unpack_from(
                                 endian + "Q", blob, c + 72)[0],
                             "stages": []}
                array(stages_at, stages_count, 32,
                      "series %d challenge %d stages" % (i, j))
                for k in range(stages_count):
                    t = stages_at + 32 * k
                    track, stage = struct.unpack_from(endian + "QQ", blob, t)
                    challenge["stages"].append({"offset": t,
                        "track_id": track, "stage_id": stage,
                        "strings_index": s(t + 16), "mode": s(t + 20),
                        "direction": blob[t + 24]})
                series["challenges"].append(challenge)
            self.series.append(series)
        array(global_at, global_count, 40, "global achievements")
        self.global_achievements = [
            {"offset": global_at + 40 * i,
             "string_id": struct.unpack_from(
                 endian + "Q", blob, global_at + 40 * i + 32)[0]}
            for i in range(global_count)]
        ordered = sorted(self.sections)
        for (a, length, label), (b, _n, other) in zip(ordered, ordered[1:]):
            if a + length > b:
                raise VariantRefused(
                    "%s overlaps %s at +0x%X" % (label, other, b),
                    b, "progression/arrays")
        end = max(o + n for o, n, _label in self.sections)
        if end != self.data_end:
            raise VariantRefused(
                "declared progression data size +0x%X differs from the last "
                "array end +0x%X" % (self.data_end, end),
                20, "progression/data-size")

    @property
    def challenge_count(self):
        return sum(len(s["challenges"]) for s in self.series)

    @property
    def stage_count(self):
        return sum(len(c["stages"]) for s in self.series
                   for c in s["challenges"])


LEGENDS_PROGRESSION = "LegendsProgressionData"


class LegendsProgression(object):
    """Burnout Legends' Burnout 3 fixup walk with 88-byte records.

    The root, 8-byte items and 24-byte entries match Burnout 3. Legends
    extends each record from 64 to 88 bytes and moves its file-offset pointer
    from +0x34 to +0x4C. The 2005 PSP prototype and held retail files all
    satisfy this walk; record semantics beyond the pointer remain unmeasured.
    """

    record_size = 0x58
    pointer_field = 0x4C

    def __init__(self, blob, endian):
        if len(blob) < 32:
            raise VariantRefused("Legends progression root needs 32 bytes",
                                 0, "progression/root")
        self.word0 = _u32(blob, 0, endian)
        self.item_offset = _u32(blob, 4, endian)
        self.item_count = _u32(blob, 8, endian)
        self.second_offset = _u32(blob, 12, endian)
        if not (self.word0 == 4 and self.item_offset == 32 and
                0 < self.item_count <= prgdata.MAX_ITEMS and
                self.item_offset + 8 * self.item_count <= len(blob) and
                self.second_offset < len(blob)):
            raise VariantRefused("not the Legends 32-byte progression root",
                                 4, "progression/root")
        u = lambda o: _u32(blob, o, endian)
        self.items = []
        spans = [(self.item_offset, 8 * self.item_count)]
        for i in range(self.item_count):
            eo = u(self.item_offset + 8 * i)
            ec = u(self.item_offset + 8 * i + 4)
            if ec > prgdata.MAX_ENTRIES or eo + 24 * ec > len(blob):
                raise VariantRefused("item %d entry array exceeds the file" % i,
                                     self.item_offset + 8 * i,
                                     "progression/items")
            if ec:
                spans.append((eo, 24 * ec))
            entries = []
            for j in range(ec):
                e = eo + 24 * j
                ro, rc = u(e + 16), u(e + 20)
                if rc > prgdata.MAX_RECORDS or ro + self.record_size * rc > len(blob):
                    raise VariantRefused(
                        "item %d entry %d: %d records of 88 bytes at +0x%X "
                        "exceed the file" % (i, j, rc, ro),
                        e + 16, "progression/entries")
                if rc:
                    spans.append((ro, self.record_size * rc))
                records = []
                for k in range(rc):
                    r = ro + self.record_size * k
                    target = u(r + self.pointer_field)
                    if target >= len(blob):
                        raise VariantRefused(
                            "record %d.%d.%d pointer +0x%X reaches +0x%X "
                            "outside the file" % (i, j, k,
                            self.pointer_field, target),
                            r + self.pointer_field, "progression/records")
                    records.append((r, target))
                entries.append((e, records))
            self.items.append((eo, entries))
        spans.sort()
        for (a, length), (b, _n) in zip(spans, spans[1:]):
            if a + length > b:
                raise VariantRefused("Legends arrays overlap at +0x%X" % b,
                                     b, "progression/arrays")

    @property
    def entry_count(self):
        return sum(len(entries) for _o, entries in self.items)

    @property
    def record_count(self):
        return sum(len(records) for _o, entries in self.items
                   for _e, records in entries)


def read_progression(blob):
    e = _version_endian(blob, 64)
    if e is None:
        raise VariantRefused(
            "the version word reads %d little-endian and %d big-endian; "
            "progression data opens with a small one"
            % (_u32(blob, 0, "<"), _u32(blob, 0, ">")))
    version = _u32(blob, 0, e)
    if version == 8:
        return ProgressionView(
            CBO_PROGRESSION, DominatorProgression(blob, e), e, len(blob))
    errors = []
    got = []
    try:
        got.append((CB4_PROGRESSION, prgdata.parse_revenge(blob, e)))
    except (prgdata.PrgDataError, struct.error) as exc:
        errors.append("the Revenge walk: %s" % exc)
    try:
        got.append((CB3_PROGRESSION, prgdata.parse(blob, e)))
    except (prgdata.PrgDataError, struct.error) as exc:
        errors.append("the Burnout 3 walk: %s" % exc)
    if not got and version == 4:
        try:
            got.append((LEGENDS_PROGRESSION, LegendsProgression(blob, e)))
        except VariantRefused as exc:
            errors.append("the Legends walk: %s" % exc)
    if len(got) == 1:
        return ProgressionView(got[0][0], got[0][1], e, len(blob))
    version = _u32(blob, 0, e)
    if got:
        raise VariantRefused(
            "progression data version %d: both the Burnout 3 and the Revenge "
            "walks read it, and nothing in it says which it is" % version)
    if version == 8:
        whom = ("Burnout Dominator's DIPRGDAT.BIN layout (13 of 13 held), "
                "which neither walk reads")
    elif version == 4 and _u32(blob, 4, e) == 32:
        whom = ("Burnout 3's root shape (item array at +32) and a body the "
                "Burnout 3 walk refuses: in this corpus that is Burnout "
                "Legends' layout (10 of 10 held Legends files, no Burnout 3 "
                "file)")
    else:
        whom = "a layout no held file shows"
    raise VariantRefused(
        "progression data version %d (%s bytes), %s. %s"
        % (version, "{:,}".format(len(blob)), whom, "; ".join(errors)))


class Gen3ProgressionCodec(_TableCodec):
    name = "gen3prgdata"
    title = "Progression data"
    concept = "game-rules"
    stems = ("prgdata", "diprgdat")
    #: `PRGDATAE.BIN` and `PRGDATAS.BIN` (8 Burnout 3 files, demos and
    #: prototypes) carry a one-letter language suffix. Found by this codec's
    #: own sniff over every corpus file, which claimed exactly those eight
    #: outside the stems above.
    stem_pattern = re.compile(r"^(prgdata[a-z]?|diprgdat)$")
    claims = (
        provenance.Claim(
            "gen3prgdata.layouts",
            "`PRGDATA.BIN` is walked as Burnout 3's `CB3ProgressionDataStruct` "
            "fixup walks it (file-relative pointers) or as Revenge's "
            "`CB4ProgressionDataStruct` fixups walk it (struct-relative); "
            "Legends uses 88-byte file-offset records; Dominator's "
            "`DIPRGDAT.BIN` follows debug-declared series, challenge and "
            "stage arrays.",
            SUP, evidence="model.prgdata; the executables' fixups",
            tier=provenance.STRUCTURAL,
            witnesses=(provenance.BURNOUT, provenance.REVERSED),
            about="format:gen3prgdata"),
    )

    def claim(self, blob):
        if len(blob) < 0x18:
            return False, ""
        e = _version_endian(blob, 64)
        if e is None:
            return False, ""
        if _u32(blob, 4, e) >= len(blob):
            return False, ""
        return True, "%d-byte progression data, version %d" % (
            len(blob), _u32(blob, 0, e))

    def reads(self, blob):
        """Strict. **Either walk alone accepts unrelated bytes**: measured
        over every corpus file's 64 KiB window, the bare walks claimed 374
        files outside this family (Burnout 1 `.hit` and `.crs` collision
        files among them, which the Revenge walk reads as a struct with no
        arrays); with the checks below, none. So a nameless file must also carry what every held one does:
        for the Revenge walk, at least one championship, arrays tiling the
        file with no gap, `muProgresionDataSize` equal to the meter's offset
        and zeros after the data; for the Burnout 3 walk, the item array at
        +32, at least one record, and every record pointer and the second
        root offset inside the file and past the data the walk covers."""
        if len(blob) < 0x18:
            return False
        view = read_progression(blob)
        m = view.model
        if view.layout == CBO_PROGRESSION:
            return bool(m.series) and m.challenge_count > 0 and m.stage_count > 0
        if view.layout == CB4_PROGRESSION:
            return (bool(m.championships) and m.gaps == 0
                    and m.size_field == m.meter_offset
                    and not any(blob[m.data_end:]))
        targets = [t for _eo, ents in m.items for _e, recs in ents
                   for _r, t in recs]
        return (m.item_offset == 32 and bool(targets)
                and max(targets) < len(blob) and m.second_offset < len(blob))

    def parse(self, blob, ctx=None):
        return read_progression(blob)

    def validate(self, view, ctx=None):
        c = Checker(self.name)
        m = view.model
        if view.layout == CBO_PROGRESSION:
            c.note("PROGRESSION",
                   "Dominator version %d: %d series, %d challenges, %d "
                   "stages, %d global achievements"
                   % (m.version, len(m.series), m.challenge_count,
                      m.stage_count, len(m.global_achievements)),
                   claim="gen3prgdata.layouts")
            c.count("challenges", m.challenge_count)
            return c.report
        if view.layout == CB4_PROGRESSION:
            keys = m.profile_keys()
            listed = sum(1 for x in m.challenges() if x.in_profile)
            c.warn(listed <= prgdata.PROFILE_KEY_CAPACITY, "PROFILE_OVERFLOW",
                   "%d challenges are listed for the profile and the "
                   "executable keeps %d; the rest are dropped silently"
                   % (listed, prgdata.PROFILE_KEY_CAPACITY),
                   claim="gen3prgdata.layouts")
            c.note("PROGRESSION",
                   "version %d: %d championships, %d challenges, %d stages, "
                   "%d revenge ranks; %d profile keys"
                   % (m.version, len(m.championships), m.challenge_count,
                      m.stage_count, len(m.ranks), len(keys)),
                   claim="gen3prgdata.layouts")
            c.count("challenges", m.challenge_count)
        else:
            c.note("PROGRESSION",
                   "File-offset walk: %d items, %d entries, %d records; what "
                   "the entries and records mean is not decoded"
                   % (m.item_count, m.entry_count, m.record_count),
                   claim="gen3prgdata.layouts")
            c.count("records", m.record_count)
        return c.report

    def outline(self, view, ctx=None):
        m = view.model
        if view.layout == CBO_PROGRESSION:
            return self._outline_dominator(view, m)
        if view.layout == CB4_PROGRESSION:
            return self._outline_revenge(view, m)
        root = OutlineNode(
            "Progression data (%d-byte records)" % getattr(m, "record_size", prgdata.RECORD), kind=CONTAINER, offset=0,
            size=view.size, grade=OBS, claim="gen3prgdata.layouts",
            detail="%d items, %d records" % (m.item_count, m.record_count),
            fields=[("version word", m.word0), ("items", m.item_count),
                    ("entries", m.entry_count), ("records", m.record_count),
                    ("second root offset", m.second_offset)])
        for i, (eo, entries) in enumerate(m.items):
            item = root.add(OutlineNode(
                "item %d" % i, kind=CONTAINER, offset=m.item_offset + 8 * i,
                size=8, grade=OBS, claim="gen3prgdata.layouts",
                detail="%d entries at +0x%X" % (len(entries), eo)))
            for j, (e, records) in enumerate(entries):
                ent = item.add(OutlineNode(
                    "entry %d" % j, kind=CONTAINER, offset=e,
                    size=prgdata.ENTRY, grade=OBS, claim="gen3prgdata.layouts",
                    detail="%d records" % len(records)))
                for k, (ro, target) in enumerate(records):
                    ent.add(OutlineNode(
                        "record %d" % k, kind=LEAF, offset=ro,
                        size=getattr(m, "record_size", prgdata.RECORD), grade=UNK,
                        claim="gen3prgdata.layouts",
                        detail="+0x%X -> +0x%X" % (getattr(m, "pointer_field", 0x34), target),
                        fields=[("pointer at +0x%X" % getattr(m, "pointer_field", 0x34), "+0x%X" % target)]))
        return root

    def _outline_dominator(self, view, m):
        root = OutlineNode(
            "Progression data (Dominator)", kind=CONTAINER, offset=0,
            size=view.size, grade=OBS, claim="gen3prgdata.layouts",
            detail="%d series, %d challenges, %d stages" % (
                len(m.series), m.challenge_count, m.stage_count),
            fields=[("layout", CBO_PROGRESSION), ("version", m.version),
                    ("series", len(m.series)),
                    ("challenges", m.challenge_count),
                    ("stages", m.stage_count),
                    ("global achievements", len(m.global_achievements)),
                    ("data size", m.data_end),
                    ("challenge string bytes", m.challenge_strings_size),
                    ("achievement string bytes", m.achievement_strings_size)])
        for i, series in enumerate(m.series):
            sn = root.add(OutlineNode(
                "series %d" % i, kind=CONTAINER, offset=series["offset"],
                size=48, grade=OBS, claim="gen3prgdata.layouts",
                detail="%d challenges, %d rewards, %d achievements" % (
                    len(series["challenges"]), len(series["rewards"]),
                    len(series["achievements"])),
                fields=[("vehicle restriction ID", _gtid_text(series["vehicle"])),
                        ("tournament", series["tournament"])]))
            for j, ch in enumerate(series["challenges"]):
                cn = sn.add(OutlineNode(
                    "challenge %d" % j, kind=CONTAINER,
                    offset=ch["offset"], size=80, grade=OBS,
                    claim="gen3prgdata.layouts",
                    detail="type %d, %d stages" % (
                        ch["type"], len(ch["stages"])),
                    fields=[("mStringID", _gtid_text(ch["string_id"])),
                            ("meType", ch["type"]),
                            ("mnGlobalChallengeIndex", ch["global_index"]),
                            ("mnStringsArrayIndex", ch["strings_index"])]))
                for st in ch["stages"]:
                    cn.add(OutlineNode(
                        _gtid_text(st["stage_id"]), kind=LEAF,
                        offset=st["offset"], size=32, grade=OBS,
                        claim="gen3prgdata.layouts",
                        detail=_gtid_text(st["track_id"]),
                        fields=[("mTrackID", _gtid_text(st["track_id"])),
                                ("mStageID", _gtid_text(st["stage_id"])),
                                ("mnStringsArrayIndex", st["strings_index"]),
                                ("meType", st["mode"]),
                                ("mx8DirectionFlag", st["direction"])]))
            for j, reward in enumerate(series["rewards"]):
                sn.add(OutlineNode(
                    "reward %d" % j, kind=LEAF, offset=reward["offset"],
                    size=32, grade=OBS, claim="gen3prgdata.layouts",
                    detail=_gtid_text(reward["id"]),
                    fields=[("mRewardString", _gtid_text(reward["id"])),
                            ("meCriterionType", reward["criterion"]),
                            ("mnCriterionValue", reward["value"]),
                            ("mStringID", _gtid_text(reward["string_id"]))]))
            for j, achievement in enumerate(series["achievements"]):
                sn.add(OutlineNode(
                    "achievement %d" % j, kind=LEAF,
                    offset=achievement["offset"], size=40, grade=OBS,
                    claim="gen3prgdata.layouts",
                    fields=[("mStringID", _gtid_text(
                        achievement["string_id"]))]))
        global_node = root.add(OutlineNode(
            "Global achievements", kind=CONTAINER, grade=OBS,
            claim="gen3prgdata.layouts",
            detail="%d entries" % len(m.global_achievements)))
        for i, achievement in enumerate(m.global_achievements):
            global_node.add(OutlineNode(
                "achievement %d" % i, kind=LEAF,
                offset=achievement["offset"], size=40, grade=OBS,
                claim="gen3prgdata.layouts",
                fields=[("mStringID", _gtid_text(
                    achievement["string_id"]))]))
        return root

    def _outline_revenge(self, view, m):
        root = OutlineNode(
            "Progression data (Revenge)", kind=CONTAINER, offset=0,
            size=view.size, grade=OBS, claim="gen3prgdata.layouts",
            detail="%d championships, %d challenges"
                   % (len(m.championships), m.challenge_count),
            fields=[("mu32VersionNumber", m.version),
                    ("championships", len(m.championships)),
                    ("challenges", m.challenge_count),
                    ("stages", m.stage_count),
                    ("revenge ranks", len(m.ranks)),
                    ("muProgresionDataSize", m.size_field),
                    ("byte order", "big" if view.endian == ">" else "little")])
        champs = root.add(OutlineNode(
            "Championships (%d)" % len(m.championships), kind=CONTAINER,
            grade=OBS, claim="gen3prgdata.layouts"))
        for i, ch in enumerate(m.championships):
            cnode = champs.add(OutlineNode(
                "championship %d" % i, kind=CONTAINER, offset=ch.offset,
                size=prgdata.REV_CHAMPIONSHIP, grade=OBS,
                claim="gen3prgdata.layouts",
                detail="%d challenges" % len(ch.challenges),
                fields=[("mVehicleUpgradeTable", ch.upgrade_table.hex())]))
            for x in ch.challenges:
                xnode = cnode.add(OutlineNode(
                    _gtid_text(x.unique_id), kind=CONTAINER, offset=x.offset,
                    size=prgdata.REV_CHALLENGE, grade=OBS,
                    claim="gen3prgdata.layouts",
                    detail="%s, %d stages%s" % (
                        prgdata.CHALLENGE_TYPES.get(x.type, x.type),
                        len(x.stages), "" if x.in_profile
                        else ", not in the profile"),
                    fields=[("mUniqueChallengeID", _gtid_text(x.unique_id)),
                            ("meType", prgdata.CHALLENGE_TYPES.get(x.type,
                                                                   x.type)),
                            ("mEntryRequirement.mVehicleID",
                             _gtid_text(x.vehicle_id)),
                            ("meVehicleUpgradeType", x.upgrade_type),
                            ("meVehicleClass", x.vehicle_class),
                            ("meVehicleLocale", x.vehicle_locale),
                            ("mnRevengePointsThresholdID", x.threshold_id),
                            ("mnRevengePointsRankID", x.rank_id),
                            ("mRewardVehicleID",
                             _gtid_text(x.reward_vehicle_id)),
                            ("mxFlags", _hex32(x.flags)),
                            ("in profile", x.in_profile)]))
                for t in x.stages:
                    xnode.add(OutlineNode(
                        "%s / %s" % (_gtid_text(t.track_id),
                                     _gtid_text(t.stage_id)),
                        kind=LEAF, offset=t.offset, size=prgdata.REV_STAGE,
                        grade=OBS, claim="gen3prgdata.layouts",
                        detail=prgdata.STAGE_MODES.get(t.mode, str(t.mode)),
                        fields=[("mTrackID", _gtid_text(t.track_id)),
                                ("mStageID", _gtid_text(t.stage_id)),
                                ("meType", prgdata.STAGE_MODES.get(
                                    t.mode, t.mode)),
                                ("mx8DirectionFlag", t.direction)]))
        ranks = root.add(OutlineNode(
            "Revenge ranks (%d)" % len(m.ranks), kind=CONTAINER,
            offset=m.meter_offset, grade=OBS, claim="gen3prgdata.layouts"))
        for r in m.ranks:
            rnode = ranks.add(OutlineNode(
                "rank %d" % r.id, kind=CONTAINER, offset=r.offset,
                size=prgdata.REV_RANK, grade=OBS, claim="gen3prgdata.layouts",
                detail="%d points, %d thresholds" % (r.points_needed,
                                                     len(r.thresholds)),
                fields=[("mnID", r.id),
                        ("mnRevengePointsNeeded", r.points_needed),
                        ("mNameID", "0x%016X" % r.name_id)]))
            for t in r.thresholds:
                rnode.add(OutlineNode(
                    "threshold %d" % t.id, kind=LEAF, offset=t.offset,
                    size=prgdata.REV_THRESHOLD, grade=OBS,
                    claim="gen3prgdata.layouts",
                    detail="%d points" % t.points_needed,
                    fields=[("mnID", t.id), ("mnRankID", t.rank_id),
                            ("mnRevengePointsNeeded", t.points_needed),
                            ("mNameID", "0x%016X" % t.name_id)]))
        return root

    def spans(self, view, blob, ctx=None):
        m = view.model
        out = []
        if view.layout == CBO_PROGRESSION:
            out = [(off, size, "prgdata/" + label, OBS)
                   for off, size, label in m.sections]
        elif view.layout == CB4_PROGRESSION:
            out.append((0, prgdata.REV_ROOT, "prgdata/root", OBS))
            for ch in m.championships:
                out.append((ch.offset, prgdata.REV_CHAMPIONSHIP,
                            "prgdata/championship", OBS))
                for x in ch.challenges:
                    out.append((x.offset, prgdata.REV_CHALLENGE,
                                "prgdata/challenge", OBS))
                    for t in x.stages:
                        out.append((t.offset, prgdata.REV_STAGE,
                                    "prgdata/stage", OBS))
            for r in m.ranks:
                out.append((r.offset, prgdata.REV_RANK, "prgdata/rank", OBS))
                for t in r.thresholds:
                    out.append((t.offset, prgdata.REV_THRESHOLD,
                                "prgdata/threshold", OBS))
        else:
            out.append((0, 16, "prgdata/root", OBS))
            out.append((m.item_offset, prgdata.ITEM * m.item_count,
                        "prgdata/items", OBS))
            for eo, entries in m.items:
                if entries:
                    out.append((eo, prgdata.ENTRY * len(entries),
                                "prgdata/entries", OBS))
                for _e, records in entries:
                    for ro, _t in records:
                        out.append((ro, getattr(m, "record_size", prgdata.RECORD), "prgdata/record", UNK))
        return _ledger(self.name, len(blob), out)

    def tables(self, view, ctx=None):
        m = view.model
        if view.layout == CBO_PROGRESSION:
            rows = [[i, j, _gtid_text(st["track_id"]),
                     _gtid_text(st["stage_id"]), st["mode"],
                     st["direction"]]
                    for i, se in enumerate(m.series)
                    for j, ch in enumerate(se["challenges"])
                    for st in ch["stages"]]
            return [("stages", ["series", "challenge", "track", "stage",
                                "mode", "direction"], rows)]
        if view.layout != CB4_PROGRESSION:
            rows = []
            for i, (_eo, entries) in enumerate(m.items):
                for j, (e, records) in enumerate(entries):
                    for k, (ro, target) in enumerate(records):
                        rows.append([i, j, k, "+0x%X" % ro, "+0x%X" % target])
            return [("records", ["item", "entry", "record", "offset",
                                 "pointer at +0x%X" % getattr(m, "pointer_field", 0x34)], rows)]
        rows = []
        for i, ch in enumerate(m.championships):
            for x in ch.challenges:
                for t in x.stages or [None]:
                    rows.append([
                        i, _gtid_text(x.unique_id),
                        prgdata.CHALLENGE_TYPES.get(x.type, x.type),
                        _gtid_text(x.vehicle_id),
                        _gtid_text(x.reward_vehicle_id), int(x.in_profile),
                        _gtid_text(t.track_id) if t else "",
                        _gtid_text(t.stage_id) if t else "",
                        prgdata.STAGE_MODES.get(t.mode, t.mode) if t else ""])
        return [("challenges", ["championship", "challenge", "type",
                                "required vehicle", "reward vehicle",
                                "in profile", "track", "stage", "mode"], rows)]


# ===========================================================================
# String tables
# ===========================================================================
class StringTableView(object):
    __slots__ = ("table", "endian", "offsets", "size", "names_from", "names",
                 "rebuilds")

    def __init__(self, table, endian, offsets, size):
        self.table, self.endian, self.offsets, self.size = (table, endian,
                                                            offsets, size)
        self.names_from = None
        #: `{index: vehicle name}` for keyed strings a vehicle's CGtID hashes to.
        self.names = {}
        self.rebuilds = False


def _strings_endian(blob):
    if blob is None or len(blob) < b3strings.HEADER:
        return None
    if blob[:2] == b3strings.MAGIC_PREFIX:
        return "<"
    if blob[6:8] == gen3stringsbe.MAGIC_SUFFIX:
        return ">"
    return None


def _strings_header_ok(blob, e):
    count, table = struct.unpack_from(e + "II", blob, 8)
    if table != b3strings.HEADER:
        return False
    need = table + 4 * count
    if need > len(blob):
        return False
    return count == 0 or _u32(blob, table, e) == need


def _strings_read(blob, e):
    if e == ">":
        return gen3stringsbe.read(blob), gen3stringsbe.write
    return b3strings.read(blob), b3strings.write


def name_keys(view, names):
    """Name the keyed strings a vehicle's `CGtID` hashes to. In place."""
    t = view.table
    if not t.keyed or not names:
        return view
    index = dict((k, i) for i, k in enumerate(t.keys))
    for n in names:
        i = index.get(b3valuedb.as_signed(b3valuedb.hash_of(n)))
        if i is not None:
            view.names[i] = n
    return view


def read_string_table(blob, names=()):
    e = _strings_endian(blob)
    if e is None:
        raise VariantRefused(
            "a string table opens 08 03 (little-endian) or closes its first "
            "eight bytes 03 08 (big-endian, Revenge Xbox 360); this one opens "
            "%s" % bytes(blob[:8]).hex(" "))
    table, writer = _strings_read(blob, e)
    count = len(table.strings)
    offsets = struct.unpack_from(e + "%dI" % count, blob, b3strings.HEADER)
    view = StringTableView(table, e, offsets, len(blob))
    view.rebuilds = writer(table) == bytes(blob)
    return name_keys(view, names)


class Gen3StringTableCodec(_TableCodec):
    name = "gen3strings"
    title = "String table"
    concept = "localisation"
    stem_pattern = re.compile(r"^(global|head|main|cred)[a-z]{0,2}$")
    claims = (
        provenance.Claim(
            "gen3strings.layout",
            "`GLOBAL??`, `HEAD??`, `MAIN??` and `CRED??.BIN` are one table: "
            "eight bytes, a count, the offset array at 0x10 ending exactly on "
            "the first string, then UTF-16 strings (keyed by `CGtHash` on "
            "`MAIN??` and `CRED??`); Revenge Xbox 360's `MAIN??` and `CRED??` "
            "are the same table byte-swapped. Every held table rebuilds "
            "byte for byte from what is read.",
            SUP, evidence="model.b3strings, model.gen3stringsbe; 576 held "
                          "tables, write(read(file)) == file on all",
            tier=provenance.STRUCTURAL,
            witnesses=(provenance.BURNOUT, provenance.REVERSED),
            about="format:gen3strings"),
    )

    def claim(self, blob):
        e = _strings_endian(blob)
        if e is None or not _strings_header_ok(blob, e):
            return False, ""
        return True, "a %s string-table header, %d strings" % (
            "big-endian" if e == ">" else "little-endian",
            _u32(blob, 8, e))

    def reads(self, blob):
        e = _strings_endian(blob)
        return e is not None and _strings_header_ok(blob, e)

    def parse(self, blob, ctx=None):
        view = read_string_table(blob)
        if view.table.keyed:
            source = getattr(ctx, "source", "") if ctx is not None else ""
            names, path = roster_near(source)
            name_keys(view, names)
            view.names_from = shown_path(path, source) if view.names else None
        return view

    def validate(self, view, ctx=None):
        c = Checker(self.name)
        c.error(view.rebuilds, "REBUILD_DIFFERS",
                "the strings read do not regenerate this file byte for byte, "
                "so something in it is not accounted for",
                claim="gen3strings.layout")
        t = view.table
        c.note("STRINGS", "%d strings, %s, aligned to %d, %s-endian%s"
               % (len(t.strings), "keyed by CGtHash" if t.keyed
                  else "reached by index", t.alignment,
                  "big" if view.endian == ">" else "little",
                  "; %d named from %s" % (len(view.names),
                                          os.path.basename(view.names_from))
                  if view.names_from else ""), claim="gen3strings.layout")
        c.count("strings", len(t.strings))
        return c.report

    def outline(self, view, ctx=None):
        t = view.table
        ends = list(view.offsets[1:]) + [view.size]
        root = OutlineNode(
            "String table", kind=CONTAINER, offset=0, size=view.size,
            grade=OBS, claim="gen3strings.layout",
            detail="%d strings%s" % (len(t.strings),
                                     ", keyed" if t.keyed else ""),
            fields=[("strings", len(t.strings)), ("keyed", t.keyed),
                    ("alignment", t.alignment),
                    ("byte order", "big" if view.endian == ">" else "little"),
                    ("first eight bytes", t.magic.hex(" ")),
                    ("every byte accounted for", view.rebuilds),
                    ("names from", view.names_from or "")])
        for i, text in enumerate(t.strings):
            fields = [("id", i)]
            if t.keyed:
                fields.append(("key", _hex32(t.keys[i])))
            if i in view.names:
                fields.append(("CGtID name", view.names[i]))
            fields.append(("text", text))
            label = ("%s" % view.names[i] if i in view.names else
                     "key %s" % _hex32(t.keys[i]) if t.keyed else "#%d" % i)
            root.add(OutlineNode(
                label, kind=LEAF, offset=view.offsets[i],
                size=ends[i] - view.offsets[i], grade=OBS,
                claim="gen3strings.layout",
                detail=text if len(text) <= 80 else text[:77] + "...",
                fields=fields))
        return root

    def spans(self, view, blob, ctx=None):
        n = len(view.offsets)
        ends = list(view.offsets[1:]) + [len(blob)]
        out = [(0, b3strings.HEADER, "strings/header", OBS),
               (b3strings.HEADER, 4 * n, "strings/offsets", OBS)]
        out += [(o, e - o, "strings/string", OBS)
                for o, e in zip(view.offsets, ends)]
        return _ledger(self.name, len(blob), out)

    def tables(self, view, ctx=None):
        t = view.table
        return [("strings", ["id", "key", "name", "text"],
                 [[i, _hex32(t.keys[i]) if t.keyed else "",
                   view.names.get(i, ""), s]
                  for i, s in enumerate(t.strings)])]


# Burnout 3's per-track and per-vehicle name banks. The first 16 bytes
# and unordered pointer array wrap independent ordinary UTF-16 string tables.
class Gen3NameBankCodec(_TableCodec):
    name = "gen3namebank"
    title = "Per-object name tables"
    concept = "localisation"
    stem_pattern = re.compile(r"^(track[es]|vehicle[es])$")

    def claim(self, blob):
        if len(blob) < 32 or blob[:8] != b"\xecN\x9e\xb0\xfa\x226\xb9":
            return False, ""
        count, table = struct.unpack_from("<II", blob, 8)
        return (0 < count <= 512 and table == 16 and
                16 + 4 * count <= len(blob)), "a %d-entry name bank" % count

    def reads(self, blob):
        ok, _why = self.claim(blob)
        return ok

    def parse(self, blob, ctx=None):
        ok, _why = self.claim(blob)
        if not ok:
            raise VariantRefused("name-bank header or pointer array invalid", 0,
                                 "namebank/header")
        count = _u32(blob, 8, "<")
        pointers = struct.unpack_from("<%dI" % count, blob, 16)
        ordered = sorted(set(pointers))
        if len(ordered) != count or ordered[0] - (16 + 4 * count) not in (8, 12) or any(blob[16 + 4 * count:ordered[0]]):
            raise VariantRefused("name-bank pointers are duplicate or leave a gap",
                                 16, "namebank/pointers")
        tables = []
        for i, off in enumerate(pointers):
            end = ordered[ordered.index(off) + 1] if off != ordered[-1] else len(blob)
            if off >= end or end > len(blob):
                raise VariantRefused("name-bank entry %d is outside the file" % i,
                                     16 + 4 * i, "namebank/pointers")
            try:
                table = b3strings.read(blob[off:end])
            except b3strings.TableRefused as exc:
                raise VariantRefused("name-bank entry %d: %s" % (i, exc),
                                     off, "namebank/entry")
            rebuilt = b3strings.write(table)
            if (blob[off:off + len(rebuilt)] != rebuilt or
                    any(blob[off + len(rebuilt):end])):
                raise VariantRefused("name-bank entry %d text or padding "
                                     "differs from the decoded table" % i,
                                     off, "namebank/entry")
            tables.append((off, end, table))
        return (pointers, tables, len(blob))

    def validate(self, view, ctx=None):
        c = Checker(self.name)
        c.note("NAMES", "%d objects, %d localized names" %
               (len(view[1]), sum(len(t.strings) for _o, _e, t in view[1])))
        c.count("objects", len(view[1]))
        return c.report

    def outline(self, view, ctx=None):
        pointers, tables, size = view
        root = OutlineNode("Name bank", kind=CONTAINER, offset=0, size=size,
                           grade=OBS, detail="%d objects" % len(tables))
        for i, (off, end, table) in enumerate(tables):
            node = root.add(OutlineNode("object %d" % i, kind=CONTAINER,
                           offset=off, size=end-off, grade=OBS,
                           detail="%d strings" % len(table.strings)))
            for j, value in enumerate(table.strings):
                node.add(OutlineNode("name %d" % j, kind=LEAF,
                         offset=off, size=end-off, grade=OBS,
                         detail=value, fields=[("text", value)]))
        return root

    def spans(self, view, blob, ctx=None):
        pointers, tables, _size = view
        out = [(0, 16, "namebank/header", OBS),
               (16, 4 * len(pointers), "namebank/pointers", OBS)]
        out.append((16 + 4 * len(pointers), min(pointers) - (16 + 4 * len(pointers)), "namebank/padding", OBS))
        out.extend((off, end-off, "namebank/entry", OBS)
                   for off, end, _table in tables)
        return _ledger(self.name, len(blob), out)

    def tables(self, view, ctx=None):
        rows = [[i, j, value] for i, (_o, _e, table) in enumerate(view[1])
                for j, value in enumerate(table.strings)]
        return [("names", ["object", "index", "text"], rows)]


class DominatorEventSeriesCodec(_TableCodec):
    """Dominator DIMPSLST: 21 named 0x90-byte series slots.

    Fields without a debug type are exposed as raw words or GTID values, not
    assigned game-play meanings. The 0x42c-byte zero tail is reserved space.
    """
    name = "domeventseries"
    title = "Dominator event-series list"
    concept = "game-rules"
    stems = ("dimpslst",)

    def claim(self, blob):
        if len(blob) < 16:
            return False, ""
        return (blob[:16] == struct.pack("<4I", 2, 21, 16, 0) and
                len(blob) >= 16 + 21 * 0x90), "version 2, 21 series slots"

    def reads(self, blob):
        ok, _why = self.claim(blob)
        return ok

    def parse(self, blob, ctx=None):
        ok, _why = self.claim(blob)
        if not ok:
            raise VariantRefused("event-series header or record extent invalid",
                                 0, "eventseries/header")
        rows = []
        for i in range(21):
            off = 16 + i * 0x90
            raw = blob[off:off + 32]
            name = raw.split(b"\0", 1)[0]
            if not name or not raw.startswith(name + b"\0") or any(raw[len(name):]):
                raise VariantRefused("series %d has no NUL-terminated name" % i,
                                     off, "eventseries/name")
            try:
                name = name.decode("ascii")
            except UnicodeDecodeError:
                raise VariantRefused("series %d name is not ASCII" % i,
                                     off, "eventseries/name")
            words = struct.unpack_from("<10I", blob, off + 0x20)
            ids = struct.unpack_from("<4Q", blob, off + 0x48)
            tail = struct.unpack_from("<10I", blob, off + 0x68)
            rows.append((off, name, words, ids, tail))
        if any(blob[16 + 21 * 0x90:]):
            raise VariantRefused("reserved tail is not zero",
                                 16 + 21 * 0x90, "eventseries/reserved")
        return (rows, len(blob))

    def validate(self, view, ctx=None):
        c = Checker(self.name)
        c.note("SERIES", "Dominator version 2: %d named event series; "
               "slot words and GTID values are shown without unverified meanings" % len(view[0]))
        c.count("series", len(view[0]))
        return c.report

    def outline(self, view, ctx=None):
        rows, size = view
        root = OutlineNode("Dominator event series", kind=CONTAINER,
                           offset=0, size=size, grade=OBS,
                           detail="%d named slots" % len(rows))
        for off, name, words, ids, tail in rows:
            root.add(OutlineNode(name, kind=LEAF, offset=off,
                     size=0x90, grade=OBS,
                     fields=[("name", name),
                             ("words +0x20", ", ".join(map(str, words))),
                             ("GTID values +0x48", ", ".join(_gtid_text(x) for x in ids)),
                             ("words +0x68", ", ".join(map(str, tail)))]))
        return root

    def spans(self, view, blob, ctx=None):
        out = [(0, 16, "eventseries/header", OBS)]
        out += [(r[0], 0x90, "eventseries/slot", OBS) for r in view[0]]
        out.append((16 + 21 * 0x90, len(blob) - (16 + 21 * 0x90),
                    "eventseries/reserved", OBS))
        return _ledger(self.name, len(blob), out)

    def tables(self, view, ctx=None):
        return [("series", ["index", "name", "GTID values"],
                 [[i, r[1], ", ".join(_gtid_text(x) for x in r[3])]
                  for i, r in enumerate(view[0])])]


class LegendsSkuFlagCodec(_TableCodec):
    """One-byte Legends SKU flag; both held files contain 01.

    What the flag selects is not established by the two files, so only the
    observed byte is exposed.
    """
    name = "legendsskuflag"
    title = "Legends SKU flag"
    concept = "game-rules"
    stems = ("sku",)

    def claim(self, blob):
        return len(blob) == 1, "a one-byte SKU flag"

    def reads(self, blob):
        return len(blob) == 1

    def sniff(self, blob):
        # A single byte has no distinguishing signature; name is required.
        return False

    def parse(self, blob, ctx=None):
        if len(blob) != 1:
            raise VariantRefused("SKU flag must be exactly one byte", 0,
                                 "sku/flag")
        return blob[0]

    def validate(self, view, ctx=None):
        c = Checker(self.name)
        c.note("SKU", "flag byte %d (0x%02X); meaning unverified" % (view, view))
        return c.report

    def outline(self, view, ctx=None):
        return OutlineNode("Legends SKU flag", kind=LEAF, offset=0, size=1,
                           grade=OBS, detail="0x%02X; meaning unverified" % view,
                           fields=[("raw value", view)])

    def spans(self, view, blob, ctx=None):
        return _ledger(self.name, len(blob), [(0, 1, "sku/flag", OBS)])


# ---------------------------------------------------------------------------
def _registered(cls):
    """`register` returns the class; the instance is what callers use."""
    register(cls)
    return get_codec(cls.name)


GEN3_VDB = _registered(Gen3ValueDatabaseCodec)
GEN3_VLIST = _registered(Gen3VehicleListCodec)
GEN3_TLIST = _registered(Gen3TrackListCodec)
GEN3_STAGEHED = _registered(Gen3StageHeaderCodec)
GEN3_PRGDATA = _registered(Gen3ProgressionCodec)
GEN3_STRINGS = _registered(Gen3StringTableCodec)
GEN3_NAMEBANK = _registered(Gen3NameBankCodec)
DOM_EVENT_SERIES = _registered(DominatorEventSeriesCodec)
LEGENDS_SKU = _registered(LegendsSkuFlagCodec)

CODECS = (GEN3_VDB, GEN3_VLIST, GEN3_TLIST, GEN3_STAGEHED, GEN3_PRGDATA,
          GEN3_STRINGS, GEN3_NAMEBANK, DOM_EVENT_SERIES, LEGENDS_SKU)


# ---------------------------------------------------------------------------
# Census: every file of these families, in every build under a corpus root
# ---------------------------------------------------------------------------
#: Outcomes, one per file a codec here names by its stem.
PARSED = "parsed"           # parse, validate (no ERROR), outline, spans, tables
INVALID = "invalid"         # parsed and validation reported an ERROR
REFUSED = "refused"         # parse declined the bytes, saying why
FAILED = "failed"           # an SDK defect on this file (DEFECT_ERRORS)
UNCLAIMED = "unclaimed"     # the stem names it and identify chose otherwise
OUTCOMES = (PARSED, INVALID, REFUSED, FAILED, UNCLAIMED)

#: Folders a census never enters: the corpus's reserved trees.
_SKIP_DIRS = ("reference only",)


def build_label(folder):
    """`(title, platform)` from a build folder name."""
    title = folder.split(" (", 1)[0]
    platform = folder.rsplit("(", 1)[-1].rstrip(")") if "(" in folder else ""
    return title, platform


def iter_family_files(root):
    """`(build folder, relative path, codec)` for every file a codec here
    names by its stem, in every build directly under `root`. Skips
    `Reference Only`, dot folders (`.srcsdk`, `.DLC`) and anything named
    `masterdisc`, as the format census does."""
    for build in sorted(os.listdir(root)):
        full = os.path.join(root, build)
        low = build.lower()
        if (not os.path.isdir(full) or build.startswith(".")
                or low in _SKIP_DIRS or "masterdisc" in low):
            continue
        for dp, dn, fn in os.walk(full):
            dn[:] = sorted(d for d in dn if not d.startswith(".")
                           and "masterdisc" not in d.lower())
            for f in sorted(fn):
                for codec in CODECS:
                    if codec.names_file(f):
                        yield build, os.path.relpath(os.path.join(dp, f),
                                                     full), codec
                        break


def examine(path, codec):
    """`(outcome, detail)` for one file, through the whole vertical."""
    from . import base as codec_base
    with open(path, "rb") as fh:
        blob = fh.read()
    chosen = codec_base.identify(path, blob)
    if chosen is not codec:
        return UNCLAIMED, "identify chose %s" % (
            chosen.name if chosen is not None else "nothing")
    ctx = codec_base.Context(platform="ps2", source=path)
    stage = "parse"
    try:
        model = codec.parse(blob, ctx)
        stage = "validate"
        report = codec.validate(model, ctx)
        stage = "outline"
        codec.outline(model, ctx).to_dict()
        stage = "spans"
        codec.spans(model, blob, ctx).verify()
        stage = "tables"
        for table in codec.tables(model, ctx):
            to_csv(table)
    except codec_base.DEFECT_ERRORS as exc:
        return FAILED, "%s at %s: %s" % (type(exc).__name__, stage, exc)
    except codec_base.CONTENT_ERRORS as exc:
        if stage != "parse":
            return FAILED, "%s at %s: %s" % (type(exc).__name__, stage, exc)
        return REFUSED, str(exc)
    if not report.ok:
        return INVALID, "; ".join(i.code for i in report.errors())
    return PARSED, ""


def census(root):
    """`[(build, rel, codec name, outcome, detail)]` over a corpus root."""
    out = []
    for build, rel, codec in iter_family_files(root):
        outcome, detail = examine(os.path.join(root, build, rel), codec)
        out.append((build, rel, codec.name, outcome, detail))
    return out


def tally(rows, by_title=False):
    """`{(kind[, title, platform]): Counter(outcome)}` from `census` rows."""
    out = collections.OrderedDict()
    for build, _rel, name, outcome, _detail in rows:
        key = (name,) + (build_label(build) if by_title else ())
        out.setdefault(key, collections.Counter())[outcome] += 1
    return out


def _main(argv):
    import json
    if len(argv) < 2 or argv[0] != "--census":
        print("usage: python -m srcsdk.codecs.gen3tables --census <corpus root> "
              "[--json out.json]")
        return 2
    rows = census(argv[1])
    if "--json" in argv:
        with open(argv[argv.index("--json") + 1], "w", encoding="utf-8") as fh:
            json.dump(rows, fh, indent=0)
    for title_level in (False, True):
        for key, counts in tally(rows, title_level).items():
            print("%-52s %s" % (" / ".join(key), "  ".join(
                "%s %d" % (o, counts[o]) for o in OUTCOMES if counts[o])))
        print()
    for row in rows:
        if row[3] not in (PARSED,):
            print("%-9s %-14s %s / %s: %s" % (row[3], row[2], row[0], row[1],
                                             row[4][:160]))
    return 0


if __name__ == "__main__":
    import sys
    sys.exit(_main(sys.argv[1:]))
