r"""
srcsdk.model.gen3partial — three table layouts whose arrays are located and only partly named.

    read_b3_track_list(blob)       Burnout 3 / Burnout Legends `TLIST.BIN`
    read_revenge_demo_track_list(blob)  the 2005 Revenge demos' `TLIST.BIN`
    read_legends_vehicle_list(blob)     Burnout Legends `VLIST.BIN` (5,376 bytes)

**Partial is the claim, and every field says how much of it is known.** No
debug type covers these three layouts (Burnout 3 and Legends ship none; the
Revenge demos predate the 2005-07-14 prototype whose types `model.tracklist`
uses). What *is* measured is where each array starts, from two independent
signals that agree on every held file: the stride at which the junk past
`count` begins in each array (the authoring tool left high-entropy bytes in
unused slots, as `tracklist` and `b3roster` record for their layouts), and
the ID array, whose GtIDs decode to the names the rest of the corpus uses.
Field names come from a **correlation** stated beside each one; a field with
none is returned raw under its offset.

Burnout 3 / Legends track list (4,096 bytes, version 4, 128 slots)
------------------------------------------------------------------
    +0x000 version (4)  +0x004 count
    +0x008 u32[128]  1 on exactly the eight `.._P?_..` tracks of Burnout 3
                     (`US_P1_V1` .. `EU_P2_V2`), 0 on every Legends track:
                     **point-to-point**, by the ID letter and by Revenge's
                     `CB4TrackList`, whose first array it is (correlated)
    +0x208 u32[128]  1 on every US and EU track and 0 on every AS track, in
                     both titles (Legends' `B1_`/`B2_` tracks are 1 too):
                     **right-hand drive**, the rule `CB4TrackList`'s second
                     array follows on Revenge (correlated)
    +0x408 u64[128]  GtID, `US_C1_V1` ...  (decoded, every file)
    +0x808 u32[128]  0 on every used slot of every held file (unnamed)

Measured: 21 Burnout 3 files (counts 1, 2, 8, 36) and 12 Legends files
(3 and 34). `tracklist` notes the ID offset (0x408) and refuses the file.

Revenge demo track list (4,096 bytes, version 4, 128 slots)
-----------------------------------------------------------
    +0x008 / +0x208 / +0x408  u32[128] x 3, then +0x608 u64[128] GtID

The order and count of `CB4TrackList`'s three flag arrays
(`mabTrackIsPointToPoint`, `mabTrackIsRightHandDrive`,
`mabTrackArePlayerHeadlightsOn`), at a 128-slot stride instead of retail's 52
(inferred: one track, `US_L1_V1`, on all 12 held demos — 0, 1, 0, which is
what retail stores for that track; too few rows to rule out another order).

Burnout Legends vehicle list (5,376 bytes, version 7, 160 slots)
----------------------------------------------------------------
    +0x0008 u32[160]  flags; **0x80 = drivable**, equal to `b3roster`'s
                      drivable flag on all 107 vehicles Legends shares with
                      Burnout 3 retail NTSC-U (correlated); bits 0x01..0x08
                      also occur and are unnamed
    +0x0288 u32[160]  equal to Burnout 3's `+520` (`EB3BoostBarSize`,
                      `b3roster`) on 107 of 107 (correlated)
    +0x0508 u32[160]  0..6 on drivable cars (14 each of 0..4) (unnamed)
    +0x0788 u32[160]  f32 2.0 on 73 vehicles, 0xCCCCCCCC on 5 (unnamed)
    +0x0A08 u32[160]  f32 15.0 on 73 vehicles, 0xCCCCCCCC on 5 (unnamed)
    +0x0C88 u64[160]  GtID, `COMPCAR1` ...  (decoded; 129 distinct)
    +0x1188 u32[160]  equal to Burnout 3's `+2568` crash score on 107 of 107
                      (correlated)
    +0x1408           248 bytes of junk to the end (no colour array found)

Two floats per vehicle, a flag word with 0x80 for drivable, and a crash score
are the shape of Dominator's `CBoVehicleListEntry`
(`mrCrashBreakerPower`, `mrCrashBreakerRadius`, `mxVehicleFlags`,
`mnVehicleMaxCrashScore`), here as a structure of arrays; that the two float
arrays are the Crash Breaker pair is a **hypothesis** and is not used to name
them.

Tests: `srcsdk/tests/test_gen3partial.py`; its docstring records the drills
that turned each guard red.

Stdlib-only.
"""
import collections
import struct

from ..core import gtid


class PartialRefused(ValueError):
    """A file none of these partial layouts reads, carrying the reason."""


SIZE_TLIST = 4096
SIZE_VLIST_5376 = 5376

B3_TLIST = "b3-legends-tlist"
B3_TLIST_VERSION = 4
B3_TLIST_SLOTS = 128
B3_TLIST_FLAGS = (("point_to_point", 0x008), ("right_hand_drive", 0x208))
B3_TLIST_IDS = 0x408
B3_TLIST_TAIL = ("u32 @+0x808", 0x808)

REV_DEMO_TLIST = "revenge-demo-tlist"
REV_DEMO_FLAGS = (("point_to_point", 0x008), ("right_hand_drive", 0x208),
                  ("player_headlights_on", 0x408))
REV_DEMO_IDS = 0x608

SOA160_VLIST = "soa160-vlist"
LEG_VERSION = 7
LEG_SLOTS = 160
#: (name, offset relative to a 160-slot stride, correlation). One owner for
#: the reader, the codec's labels and the test that tries a wrong stride.
LEG_U32 = (
    ("flags", 0, "0x80 = drivable: equal to b3roster's drivable on 107 of 107"),
    ("boost_bar_size", 1, "equal to Burnout 3 +520 (EB3BoostBarSize) on 107 of 107"),
    ("u32 @+0x0508", 2, "unnamed"),
    ("u32 @+0x0788", 3, "unnamed; f32 2.0 on most vehicles"),
    ("u32 @+0x0A08", 4, "unnamed; f32 15.0 on most vehicles"),
)
LEG_CRASH_SCORE = "crash_score"
FLAG_DRIVABLE = 0x80


def _leg_offsets(slots=None):
    s = LEG_SLOTS if slots is None else slots
    u32 = [(name, 8 + 4 * s * i) for name, i, _why in LEG_U32]
    ids = 8 + 4 * s * len(LEG_U32)
    crash = ids + 8 * s
    return u32, ids, crash, crash + 4 * s


class Row(object):
    """One slot of a partial layout: an ID, its name, and named or raw words."""

    __slots__ = ("index", "id", "name", "fields")

    def __init__(self, index, value, name):
        self.index, self.id, self.name = index, value, name
        self.fields = collections.OrderedDict()

    @property
    def drivable(self):
        flags = self.fields.get("flags")
        return None if flags is None else bool(flags & FLAG_DRIVABLE)

    @property
    def class_name(self):
        return (self.name or "")[:4]

    def __repr__(self):
        return "<Row %d %s>" % (self.index, self.name)


class PartialTable(object):
    """A decoded partial layout. `rows` stop at `count`."""

    __slots__ = ("layout", "version", "count", "capacity", "rows", "id_offset",
                 "arrays")

    def __init__(self, layout, version, count, capacity, id_offset):
        self.layout, self.version, self.count = layout, version, count
        self.capacity, self.id_offset = capacity, id_offset
        self.rows = []
        #: `[(name, offset, width)]` in file order, for a byte ledger.
        self.arrays = []

    def __repr__(self):
        return "<PartialTable %s v%d %d of %d>" % (self.layout, self.version,
                                                   self.count, self.capacity)


def _decode(value, where):
    try:
        return gtid.decode(value)
    except gtid.GtIDError:
        raise PartialRefused("%s: 0x%016X is not a GtID" % (where, value))


def _track_shaped(name):
    """`US_C1_V1`: the shape every held track ID has, in every title."""
    return len(name) == 8 and name[2] == "_" and name[5] == "_"


def _track_list(blob, layout, flags, ids_at, tail=None):
    if len(blob) != SIZE_TLIST:
        raise PartialRefused("a track list is %d bytes and this is %d"
                             % (SIZE_TLIST, len(blob)))
    version, count = struct.unpack_from("<Ii", blob, 0)
    if version != B3_TLIST_VERSION:
        raise PartialRefused("the version word is %d; this layout is "
                             "version %d on every held file"
                             % (version, B3_TLIST_VERSION))
    if not 0 < count <= B3_TLIST_SLOTS:
        raise PartialRefused("count %d outside 1..%d" % (count, B3_TLIST_SLOTS))
    out = PartialTable(layout, version, count, B3_TLIST_SLOTS, ids_at)
    for name, o in flags:
        out.arrays.append((name, o, 4))
    out.arrays.append(("id", ids_at, 8))
    if tail:
        out.arrays.append((tail[0], tail[1], 4))
    seen = set()
    for i in range(count):
        value, = struct.unpack_from("<Q", blob, ids_at + 8 * i)
        name = _decode(value, "slot %d" % i)
        if not _track_shaped(name):
            raise PartialRefused("slot %d: %r is not shaped like a track ID "
                                 "(`US_C1_V1`)" % (i, name))
        if value in seen:
            raise PartialRefused("slot %d: %s is listed twice" % (i, name))
        seen.add(value)
        row = Row(i, value, name)
        for key, o in flags:
            word, = struct.unpack_from("<I", blob, o + 4 * i)
            if word not in (0, 1):
                raise PartialRefused("slot %d: %s word 0x%08X is not a flag"
                                     % (i, key, word))
            row.fields[key] = bool(word)
        if tail:
            row.fields[tail[0]] = struct.unpack_from("<I", blob,
                                                     tail[1] + 4 * i)[0]
        out.rows.append(row)
    return out


def read_b3_track_list(blob):
    return _track_list(blob, B3_TLIST, B3_TLIST_FLAGS, B3_TLIST_IDS,
                       B3_TLIST_TAIL)


def read_revenge_demo_track_list(blob):
    return _track_list(blob, REV_DEMO_TLIST, REV_DEMO_FLAGS, REV_DEMO_IDS)


def read_legends_vehicle_list(blob, slots=None):
    """`slots` exists for the test that proves the stride."""
    if len(blob) != SIZE_VLIST_5376:
        raise PartialRefused("the Legends vehicle list is %d bytes and this "
                             "is %d" % (SIZE_VLIST_5376, len(blob)))
    s = LEG_SLOTS if slots is None else slots
    version, count = struct.unpack_from("<Ii", blob, 0)
    if version != LEG_VERSION:
        raise PartialRefused("the version word is %d and every held Legends "
                             "vehicle list declares %d" % (version, LEG_VERSION))
    if not 0 < count <= s:
        raise PartialRefused("count %d outside 1..%d" % (count, s))
    u32, ids_at, crash_at, end = _leg_offsets(s)
    if end > len(blob):
        raise PartialRefused("%d slots do not fit in %d bytes" % (s, len(blob)))
    out = PartialTable(SOA160_VLIST, version, count, s, ids_at)
    out.arrays = ([(n, o, 4) for n, o in u32] + [("id", ids_at, 8),
                                                 (LEG_CRASH_SCORE, crash_at, 4)])
    seen = set()
    for i in range(count):
        value, = struct.unpack_from("<Q", blob, ids_at + 8 * i)
        name = _decode(value, "slot %d" % i)
        if value in seen:
            raise PartialRefused("slot %d: %s is listed twice" % (i, name))
        seen.add(value)
        row = Row(i, value, name)
        for n, o in u32:
            row.fields[n] = struct.unpack_from("<I", blob, o + 4 * i)[0]
        row.fields[LEG_CRASH_SCORE] = struct.unpack_from(
            "<I", blob, crash_at + 4 * i)[0]
        out.rows.append(row)
    return out


def track_list_layout(blob):
    """Which partial track layout these bytes are, by where the IDs decode,
    or None. Asked only after `model.tracklist` has refused the file."""
    if blob is None or len(blob) != SIZE_TLIST:
        return None
    for reader, layout in ((read_b3_track_list, B3_TLIST),
                           (read_revenge_demo_track_list, REV_DEMO_TLIST)):
        try:
            reader(blob)
        except PartialRefused:
            continue
        return layout
    return None
