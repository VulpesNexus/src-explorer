r"""
srcsdk.model.b4vehiclelist — the two 8,192-byte vehicle lists `b3roster` does not read.

    read(blob) -> VehicleList     Dominator `CBoVehicleList` or Revenge Xbox 360 `CB4VehicleList`
    layout_of(blob) -> str | None  which of the two, from the bytes alone

`model.b3roster` reads the 4,096-byte `PVEH/VLIST.BIN` of Burnout 3 and of
Burnout Revenge on PS2 and Xbox, and refuses every other length. Two more
layouts ship at 8,192 bytes, and they are **not** one layout:

Burnout Dominator: `CBoVehicleList`, an array of structures
-----------------------------------------------------------
Named by the 2007-01-31 PS2 prototype's debug types
(`Software/mdebug/gen3_mdebug.sqlite`, build `Dominator2007-01-31`):

    +0x0000  mnVersionNumber     2 on every held file
    +0x0004  mnVehicleCount
    +0x0008  maVehicles          CBoVehicleListEntry[160], 32 bytes each
    +0x1408  mbIsVolatile        runtime fields: the file's words are not
    +0x140C  mpNextList          interpreted here (decoded, see below)
    +0x1410  mau8Pad             to 8,192

    CBoVehicleListEntry (32)
    +0x00  mVehicleID              GtID
    +0x08  mxVehicleFlags          0x80 on exactly the drivable vehicles
    +0x0C  mrCrashBreakerPower     f32
    +0x10  mrCrashBreakerRadius    f32
    +0x14  mnVehicleMaxCrashScore  u32
    +0x18  mn8VehicleDefaultColour u8
    +0x19  meSeries                u8 (`ERaceVehicleSeries`, 0..8 in the prototype's enum)
    +0x1A  6 bytes the struct does not name

Measured over the 13 primary lists (PS2 prototype and retail, PSP retail):
version 2, 84 vehicles, `CLASCAR1` first, all 84 names distinct, flag 0x80 on
36. **The authoring tool did not initialise every field**: on many entries the
two Crash Breaker floats and the crash score hold `0xCCCCCCCC` (the fill an
MSVC debug heap writes into fresh memory; inferred from the pattern, nothing in
the file says so), and `meSeries` reads 9 on every drivable car, one past the
prototype enum's `eRaceVehicleSeriesNULL` = 8. Values are returned as stored
and `UNINITIALISED` names the fill, so a reader can tell a stored zero from
memory nobody wrote. The PSP retail discs also ship `vlist1.bin` and
`vlist2.bin`: the same layout with **count 0** (12 files) — an empty list,
which this module reads rather than refuses.

Burnout Revenge Xbox 360: `CB4VehicleList`, a structure of arrays, 150 slots
-------------------------------------------------------------------------
The PS2 struct (2005-07-14 prototype debug types; 128 slots, 4,096 bytes; the
layout `b3roster` reads) is

    mnVersionNumber, mnVehicleCount, mabVehicleIsDriveable[], maeRaceCarRanks[],
    maVehicleIDs[], manVehicleMaxCrashScore[], manVehicleGrudgePoints[],
    manVehiclePrice[], man8VehicleDefaultColour[], mau8Pad

and the Xbox 360 file is the same sequence of arrays, big-endian, with a
**150-slot stride**:

    +0x0000 version (9)   +0x0004 count (134)
    +0x0008 u32[150] drivable      +0x0260 u32[150] rank (EB4RaceCarRank)
    +0x04B8 u64[150] GtID          +0x0968 u32[150] max crash score
    +0x0BC0 u32[150] grudge points +0x0E18 u32[150] price
    +0x1070 u8[150]  default colour, then junk to 8,192

**The stride is measured, not assumed.** A brief described this file as a
256-slot structure of arrays; read at 256 slots only 28 of its 134 IDs are
names the PS2 retail roster holds, at 128 slots 95, at 160 slots 115 — and at
150 slots 123, with the drivable flag, rank, crash score, grudge points and
price **equal to PS2 retail's for all 123 shared vehicles** (decoded, NTSC-U
Xbox 360 retail against NTSC-U PS2 retail). The other 11 are Xbox 360-only
cars (`LOWRUSCAR2S1` ... `HIGHASCAR2S3`). Two more corroborations: the
drivable array's 134 clean words end, and 16 junk words begin, exactly where
slot 150 starts; and the price and grudge arrays hold zero on slots 90..133,
the traffic vehicles, at the offsets a 150 stride predicts. The field names
are the PS2 prototype's, carried by that agreement (correlated); no Xbox 360
debug type was available.

Tests: `srcsdk/tests/test_b4vehiclelist.py`; its docstring records the
drills that turned each guard red.

Stdlib-only.
"""
import collections
import struct

from ..core import gtid


class VehicleListRefused(ValueError):
    """A file this module will not read, carrying the reason."""


SIZE = 8192

#: Dominator, `CBoVehicleList`.
CBO_LIST = "CBoVehicleList"
DOM_VERSION = 2
DOM_CAPACITY = 160
DOM_ENTRY = 32
DOM_ENTRIES = 0x0008
DOM_VOLATILE = 0x1408
DOM_NEXT = 0x140C
DOM_PAD = 0x1410

#: Revenge Xbox 360, `CB4VehicleList` at a 150-slot stride.
CB4_LIST_150 = "CB4VehicleList-150"
X360_VERSION = 9
X360_SLOTS = 150

#: `ERaceVehicleSeries`, Dominator 2007-01-31 PS2 prototype debug info.
SERIES = ("Classic", "Factory", "Tuned", "HotRod", "Super", "RaceSpecial",
          "Dominator", "Number", "NULL")

#: `EB4RaceCarRank`, Revenge 2005-07-14 PS2 prototype debug info.
RANKS = tuple("Rank%d" % i for i in range(10)) + ("Special", "None", "Count")

#: `mxVehicleFlags` bit set on exactly the drivable vehicles (36 of 84).
FLAG_DRIVABLE = 0x80

#: The word an MSVC debug heap leaves in memory nobody wrote. Inferred from
#: the pattern; reported, never reinterpreted.
UNINITIALISED = 0xCCCCCCCC

LAYOUTS = (CBO_LIST, CB4_LIST_150)


def _x360_offsets(slots=None):
    """Where each array starts for a given stride. One owner for both the
    reader and a test that tries a wrong stride on purpose."""
    s = X360_SLOTS if slots is None else slots
    out = collections.OrderedDict()
    o = 8
    for name, width in (("drivable", 4), ("rank", 4), ("id", 8),
                        ("max_crash_score", 4), ("grudge_points", 4),
                        ("price", 4), ("default_colour", 1)):
        out[name] = (o, width)
        o += width * s
    out["end"] = (o, 0)
    return out


class Vehicle(object):
    """One slot. Fields a layout does not carry stay None."""

    __slots__ = ("index", "id", "name", "drivable", "flags", "rank",
                 "max_crash_score", "grudge_points", "price",
                 "default_colour", "series", "crash_breaker_power",
                 "crash_breaker_radius", "unnamed", "offset")

    def __init__(self, index):
        self.index = index
        for k in self.__slots__[1:]:
            setattr(self, k, None)

    @property
    def class_name(self):
        """The first four characters of the name — how Burnout 3's engine
        classes a car (`b3roster`); a convention of the name, not a field."""
        return (self.name or "")[:4]

    @property
    def series_name(self):
        if self.series is None:
            return ""
        if 0 <= self.series < len(SERIES):
            return SERIES[self.series]
        return "%d (outside ERaceVehicleSeries 0..%d)" % (self.series,
                                                          len(SERIES) - 1)

    @property
    def rank_name(self):
        if self.rank is None:
            return ""
        if 0 <= self.rank < len(RANKS):
            return RANKS[self.rank]
        return "%d (outside EB4RaceCarRank)" % self.rank

    def as_dict(self):
        return collections.OrderedDict(
            (k, getattr(self, k)) for k in self.__slots__
            if getattr(self, k) is not None)

    def __repr__(self):
        return "<Vehicle %d %s%s>" % (self.index, self.name,
                                      "" if self.drivable else " (traffic)")


class VehicleList(object):
    """A decoded 8,192-byte vehicle list of either layout."""

    __slots__ = ("layout", "version", "count", "capacity", "endian",
                 "vehicles", "volatile_word", "next_word", "blob")

    def __init__(self, layout, blob):
        self.layout = layout
        self.blob = bytes(blob)
        self.version = 0
        self.count = 0
        self.capacity = 0
        self.endian = "<"
        self.vehicles = []
        self.volatile_word = None
        self.next_word = None

    @property
    def drivable(self):
        return [v for v in self.vehicles if v.drivable]

    def by_name(self, name):
        for v in self.vehicles:
            if v.name == (name or "").upper():
                return v
        return None

    def __repr__(self):
        return "<VehicleList %s v%d %d of %d>" % (self.layout, self.version,
                                                  self.count, self.capacity)


def layout_of(blob):
    """`CBO_LIST`, `CB4_LIST_150`, or None — from the bytes alone.

    The two are told apart by the version word and its byte order, which
    differ on every held file; the length is checked first because both are
    exactly 8,192 bytes and nothing else in the corpus at that length opens
    with either word.
    """
    if blob is None or len(blob) != SIZE:
        return None
    le = struct.unpack_from("<I", blob, 0)[0]
    be = struct.unpack_from(">I", blob, 0)[0]
    if le == DOM_VERSION:
        return CBO_LIST
    if be == X360_VERSION:
        return CB4_LIST_150
    return None


def _name(value, where):
    try:
        return gtid.decode(value)
    except gtid.GtIDError:
        raise VehicleListRefused("%s: 0x%016X is not a GtID" % (where, value))


def read_dominator(blob):
    """Decode `CBoVehicleList`. Refuses anything else, saying why."""
    if len(blob) != SIZE:
        raise VehicleListRefused(
            "a CBoVehicleList is %d bytes and this is %d" % (SIZE, len(blob)))
    e = "<"
    version, count = struct.unpack_from(e + "II", blob, 0)
    if version != DOM_VERSION:
        raise VehicleListRefused(
            "the version word is %d and every held CBoVehicleList declares %d"
            % (version, DOM_VERSION))
    if not 0 <= count <= DOM_CAPACITY:
        raise VehicleListRefused(
            "the count is %d and maVehicles holds %d entries"
            % (count, DOM_CAPACITY))
    out = VehicleList(CBO_LIST, blob)
    out.version, out.count, out.capacity, out.endian = (
        version, count, DOM_CAPACITY, e)
    out.volatile_word, out.next_word = struct.unpack_from(e + "II", blob,
                                                          DOM_VOLATILE)
    seen = set()
    for i in range(count):
        o = DOM_ENTRIES + DOM_ENTRY * i
        v = Vehicle(i)
        v.offset = o
        v.id, v.flags, v.crash_breaker_power, v.crash_breaker_radius, \
            v.max_crash_score = struct.unpack_from(e + "QIffI", blob, o)
        v.default_colour = blob[o + 0x18]
        v.series = blob[o + 0x19]
        v.unnamed = bytes(blob[o + 0x1A:o + DOM_ENTRY])
        v.name = _name(v.id, "entry %d" % i)
        v.drivable = bool(v.flags & FLAG_DRIVABLE)
        if v.id in seen:
            raise VehicleListRefused("entry %d: %s is listed twice"
                                     % (i, v.name))
        seen.add(v.id)
        out.vehicles.append(v)
    return out


def raw_words(blob, offset):
    """The four bytes a float field holds, as the u32 they are stored as —
    what a caller compares with `UNINITIALISED`."""
    return struct.unpack_from("<I", blob, offset)[0]


def read_revenge_x360(blob, slots=None):
    """Decode Revenge Xbox 360's `CB4VehicleList`. `slots` exists for the test
    that proves the stride; a caller leaves it alone."""
    if len(blob) != SIZE:
        raise VehicleListRefused(
            "the Xbox 360 CB4VehicleList is %d bytes and this is %d"
            % (SIZE, len(blob)))
    e = ">"
    s = X360_SLOTS if slots is None else slots
    version, count = struct.unpack_from(e + "II", blob, 0)
    if version != X360_VERSION:
        raise VehicleListRefused(
            "the big-endian version word is %d and every held Xbox 360 "
            "vehicle list declares %d" % (version, X360_VERSION))
    if not 0 < count <= s:
        raise VehicleListRefused(
            "the count is %d and the arrays hold %d slots" % (count, s))
    offs = _x360_offsets(s)
    if offs["end"][0] > SIZE:
        raise VehicleListRefused("%d slots do not fit in %d bytes" % (s, SIZE))
    cols = {}
    for name, (o, width) in offs.items():
        if name == "end":
            continue
        if width == 1:
            cols[name] = tuple(blob[o:o + s])
        else:
            cols[name] = struct.unpack_from(
                e + "%d%s" % (s, "Q" if width == 8 else "I"), blob, o)
    out = VehicleList(CB4_LIST_150, blob)
    out.version, out.count, out.capacity, out.endian = version, count, s, e
    seen = set()
    for i in range(count):
        v = Vehicle(i)
        v.id = cols["id"][i]
        v.name = _name(v.id, "slot %d" % i)
        word = cols["drivable"][i]
        if word not in (0, 1):
            raise VehicleListRefused(
                "slot %d: the drivable word is 0x%08X, not a flag" % (i, word))
        v.drivable = bool(word)
        v.rank = cols["rank"][i]
        v.max_crash_score = cols["max_crash_score"][i]
        v.grudge_points = cols["grudge_points"][i]
        v.price = cols["price"][i]
        v.default_colour = cols["default_colour"][i]
        if v.id in seen:
            raise VehicleListRefused("slot %d: %s is listed twice"
                                     % (i, v.name))
        seen.add(v.id)
        out.vehicles.append(v)
    return out


def read(blob):
    """Either layout, chosen by `layout_of`. Refuses anything else."""
    which = layout_of(blob)
    if which == CBO_LIST:
        return read_dominator(blob)
    if which == CB4_LIST_150:
        return read_revenge_x360(blob)
    if blob is None or len(blob) != SIZE:
        raise VehicleListRefused(
            "both 8,192-byte vehicle-list layouts are exactly %d bytes and "
            "this is %d" % (SIZE, 0 if blob is None else len(blob)))
    raise VehicleListRefused(
        "the version word reads %d little-endian and %d big-endian; "
        "Dominator's CBoVehicleList declares %d (little-endian) and Revenge "
        "Xbox 360's CB4VehicleList %d (big-endian)"
        % (struct.unpack_from("<I", blob, 0)[0],
           struct.unpack_from(">I", blob, 0)[0], DOM_VERSION, X360_VERSION))
