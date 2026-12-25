"""srcsdk.codecs.b1tables — Burnout 1's small track-side and rules tables.

Six formats, each with its own codec, all decoded on the 2001-09-12 PAL
prototype's DWARF types where one exists and on the bytes where none does:

  ===========  ======================================  ===============  ====
  extension    what it is                              type             held
  ===========  ======================================  ===============  ====
  ``.sth``     per-unit hull, four vertical planes     `ExporterHull`   64
  ``.crs``     per-unit coronas (light glows)          `SRCCorona`      20
  ``.eds``     racing line / spline, one per file      (no type)        68
  ``.tag``     car attachment points and coronas       `PositionTag`,   166
                                                       `CoronaTag`
  ``.rle``     game rules (`GRULES`) or default high   `t_GAMERULES`,   28
               scores (`HISCORES`)                     `CProfile*`
  ``.pgs``     two words, both 1                       (no type)        58
  ===========  ======================================  ===============  ====

Census names corrected by the bytes: `.crs` is not "course/corners" — its
20-byte records are `SRCCorona` {int type; RwV3d centre; RwRGBA colour} to the
byte, grouped per stream unit; `.sth` is not a float table of unknown role —
its 96-byte records are `ExporterHull` {SRCExporterPlaneTag[4] {RwV3d normal;
RwV3d position}}, one per unit, in the order of the `.xbw` unit table.

`.sth` lives in a **mirrored** space: each plane is the `.xbw` unit's hull
plane with x negated (normal and point), on 1,142 of 1,142 units [observed;
the test joins the two files]. The scene preview converts to world space and
says so.

`.eds` has no debug type (the prototype's `RacingLineNode` is 80 bytes; these
records are 44). Measured: a node is ``RwV3d position; u8[4] packed; float
distance; u32[4]; float sign; float lateral`` and ``distance`` is the
cumulative arc length — node i's minus node i-1's equals their separation to
0.05 on every node of every file [observed]. The packed bytes' first value
runs 46-58 like `RacingLineNode.mSpeed`; that correspondence, and the four
words, the ``sign`` (+1 or -1) and the integer-valued ``lateral`` field, are
**unmeasured**. A file whose last node meets its first is a closed lap.

`GRULES.RLE` grants **`eREWARD_DEVELOPERGHOST` as the time-attack reward**
on all 14 builds [decoded]. The `Value` of the unlock-only rewards
(developer ghost, clear track, race replays) is uninitialized: 0 on PS2 and
Xbox, the fill 0x22222222 on GameCube, the bits of 15000.0f on the 2001-09-12
prototype [observed], so the codec prints its word and calls it unused.
`HISCORES.RLE` stores `mNoScores` as an sshort with two padding bytes; the
prototype's tables are partly filled (2 of 5 rows in places), retail's full.

`.pgs` is eight bytes holding the words 1 and 1 on 58 of 58 (18 big-endian,
GameCube; 40 little-endian) [observed]. Its role is **unmeasured**; the codec
reads the two words and says nothing more.

Read-only. Stdlib-only.
"""
import collections
import math
import os
import struct

from .base import Codec, register
from . import b1traffic, trackpath
from ..core import outline as outline_mod
from ..core import preview, provenance
from ..core.outline import OutlineNode
from ..validate.framework import Checker

MAX_UNITS = 512

ETAG = ("eTAG_NOTAG", "eTAG_HEADLIGHT", "eTAG_BRAKELIGHT",
        "eTAG_LEFTINDICATOR", "eTAG_RIGHTINDICATOR", "eTAG_SMASHGLASS",
        "eTAG_STEAM", "eTAG_FIRE", "eTAG_EXHAUST", "eTAG_RUNNINGLIGHT",
        "eTAG_REVERSELIGHT", "eTAG_STROBELIGHT")
EREWARD = ("eREWARD_CAR", "eREWARD_TRACK", "eREWARD_GRANDPRIX",
           "eREWARD_MARATHON", "eREWARD_DUEL", "eREWARD_SURVIVAL",
           "eREWARD_END", "eREWARD_CLEARTRACK", "eREWARD_DEVELOPERGHOST",
           "eREWARD_RACEREPLAYS")
GAMERULES_VERSION = 0xDBD9D7CD


def _claim(cid, statement, grade, evidence, test, witnesses):
    return provenance.Claim(cid, statement, grade, ("Burnout 1",), evidence,
                            "python -m unittest srcsdk.tests.%s" % test,
                            witnesses=witnesses)


_DW = (provenance.BURNOUT, provenance.REVERSED)
CLAIMS = (
    _claim("b1tables.sth", ".sth is a unit count, 96, then one ExporterHull "
           "per unit; x is mirrored against the .xbw.", provenance.SUP,
           "2001-09-12 DWARF ExporterHull (96 bytes); count*96+8 == size on "
           "64 of 64; planes equal the .xbw hulls with x negated on 1,142 "
           "units.", "test_b1tables", _DW),
    _claim("b1tables.crs", ".crs is a unit count then, per unit, a count "
           "and that many SRCCorona records.", provenance.SUP,
           "2001-09-12 DWARF SRCCorona (20 bytes); the per-unit runs tile "
           "20 of 20 files.", "test_b1tables", _DW),
    _claim("b1tables.eds", ".eds is a node count then 44-byte nodes whose "
           "first three floats are a position and fifth float the "
           "cumulative distance.", provenance.SUP,
           "Distance differences equal node separations on every node of "
           "68 files; no debug type.", "test_b1tables",
           (provenance.REVERSED,)),
    _claim("b1tables.tag", ".tag is three counts, PositionTag records, "
           "CoronaTag records, then 52-byte records.", provenance.SUP,
           "2001-09-12 DWARF PositionTag (16) and CoronaTag (32); "
           "12 + 16a + 32b + 52c == size on 166 of 166; the 52-byte "
           "record is unmeasured.", "test_b1tables", _DW),
    _claim("b1tables.rle", "GRULES.RLE is t_GAMERULES plus its t_REWARD "
           "lists; HISCORES.RLE is CProfile's default score tables.",
           provenance.SUP, "2001-09-12 DWARF; reward lists tile the file "
           "after the 748-byte struct; score tables tile 3,756 (retail) and "
           "2,368 (prototype) bytes.", "test_b1tables", _DW),
    _claim("b1tables.pgs", ".pgs holds two words, both 1; role unmeasured.",
           provenance.SUP, "58 of 58 files.", "test_b1tables",
           (provenance.REVERSED,)),
)


def _endian_by(blob, value, offset=0):
    for e in ("<", ">"):
        if struct.unpack_from(e + "I", blob, offset)[0] == value:
            return e
    return None


# ---------------------------------------------------------------- .sth ----
class HullTable(object):
    def __init__(self, hulls, size):
        self.hulls = hulls          # [[(normal, position) x 4]] mirrored
        self.size = size

    def world_hull(self, i):
        """Unit i's planes in `.xbw` world space (x negated)."""
        return [((-n[0], n[1], n[2]), (-p[0], p[1], p[2]))
                for n, p in self.hulls[i]]

    def world_quad(self, i):
        """Intersections of consecutive planes, in XZ, world space."""
        planes = self.world_hull(i)
        out = []
        for k in range(4):
            (n1, p1), (n2, p2) = planes[k], planes[(k + 1) % 4]
            a1, b1 = n1[0], n1[2]
            a2, b2 = n2[0], n2[2]
            c1 = a1 * p1[0] + b1 * p1[2]
            c2 = a2 * p2[0] + b2 * p2[2]
            det = a1 * b2 - a2 * b1
            if abs(det) < 1e-9:
                return None
            x = (c1 * b2 - c2 * b1) / det
            z = (a1 * c2 - a2 * c1) / det
            out.append((x, p1[1], z))
        return out


def parse_sth(blob):
    blob = bytes(blob)
    if len(blob) < 8:
        raise ValueError("%d bytes is shorter than the .sth header" % len(blob))
    n, stride = struct.unpack_from("<2I", blob)
    if stride != 96:
        raise ValueError("word 1 is %d; every .sth states 96, the size of an "
                         "ExporterHull" % stride)
    if not 0 < n <= MAX_UNITS or 8 + 96 * n != len(blob):
        raise ValueError("%d hulls of 96 bytes need %d bytes and the file has "
                         "%d" % (n, 8 + 96 * n, len(blob)))
    hulls = []
    for i in range(n):
        planes = []
        for k in range(4):
            v = struct.unpack_from("<6f", blob, 8 + 96 * i + 24 * k)
            planes.append((v[:3], v[3:]))
        hulls.append(planes)
    return HullTable(hulls, len(blob))


# ---------------------------------------------------------------- .crs ----
Corona = collections.namedtuple("Corona", "unit type centre colour offset")

#: `ECoronaType`, from the Burnout 1 PS2 2001-09-12 DWARF-1 (decoded; the
#: fifth enumerator, `eCS_NUMTYPES = 4`, is a count and not a type).
#:
#: **That the file's word is this enumeration is inferred, and only for its
#: low 16 bits** (added 2026-11-12). The argument: same title, same
#: subsystem, and the only corona enumeration in that image; against it,
#: `SRCCorona.type` is declared a plain `int`, not `enum ECoronaType` (the
#: runtime `CoronaType.mType` is the enum-typed one). The refuting test was
#: "any value outside 0..3", and the whole word **fails** it: over the 20
#: held `.crs` files (four Xbox builds, 10,436 coronas; observed 2026-11-12)
#: the word is 0 on 8,292, 2 on 364, and on 1,780 it is 2 in the low half
#: with a non-zero high half (66 distinct values, up to 2,314). So the low
#: 16 bits take exactly {0, 2} -- `eCS_STREETLIGHT` and `eCS_REFLECTION`,
#: the two a per-unit track table would be expected to hold -- and the high
#: 16 bits are a second value, present only on reflections, whose meaning is
#: unmeasured. `Corona.type` stays the whole word.
CORONA_TYPE_NAMES = {0: "eCS_STREETLIGHT", 1: "eCS_CARLIGHT",
                     2: "eCS_REFLECTION", 3: "eCS_SUNBLOOM"}


def corona_kind(type_word):
    """`(low 16 bits, high 16 bits)` of a `.crs` type word. See above."""
    return type_word & 0xFFFF, (type_word >> 16) & 0xFFFF


def corona_type_name(type_word):
    """The `ECoronaType` name of the word's low half, or None (inferred)."""
    return CORONA_TYPE_NAMES.get(corona_kind(type_word)[0])


def parse_crs(blob):
    blob = bytes(blob)
    if len(blob) < 4:
        raise ValueError("%d bytes is too short for a .crs" % len(blob))
    n = struct.unpack_from("<I", blob)[0]
    if not 0 < n <= MAX_UNITS:
        raise ValueError("unit count %d is implausible" % n)
    o, units = 4, []
    for u in range(n):
        if o + 4 > len(blob):
            raise ValueError("unit %d's count would start past the end" % u)
        k = struct.unpack_from("<I", blob, o)[0]
        o += 4
        if o + 20 * k > len(blob):
            raise ValueError("unit %d declares %d coronas and %d bytes "
                             "remain" % (u, k, len(blob) - o))
        run = []
        for j in range(k):
            t, x, y, z = struct.unpack_from("<i3f", blob, o)
            run.append(Corona(u, t, (x, y, z),
                              tuple(blob[o + 16:o + 20]), o))
            o += 20
        units.append(run)
    if o != len(blob):
        raise ValueError("%d units end at %d of %d bytes: the runs do not "
                         "tile the file" % (n, o, len(blob)))
    return CoronaTable(units, len(blob))


class CoronaTable(object):
    def __init__(self, units, size):
        self.units = units
        self.size = size

    def all(self):
        return [c for run in self.units for c in run]


# ---------------------------------------------------------------- .eds ----
EdsNode = collections.namedtuple(
    "EdsNode", "pos packed distance words sign lateral")


class RacingLine(object):
    def __init__(self, nodes, size):
        self.nodes = nodes
        self.size = size

    def points(self):
        return [n.pos for n in self.nodes]

    @property
    def closed(self):
        return len(self.nodes) > 2 and math.dist(
            self.nodes[0].pos, self.nodes[-1].pos) < 1e-3

    def distance_errors(self):
        p = self.nodes
        return [abs((p[i].distance - p[i - 1].distance)
                    - math.dist(p[i].pos, p[i - 1].pos))
                for i in range(1, len(p))]


def parse_eds(blob):
    blob = bytes(blob)
    if len(blob) < 4:
        raise ValueError("%d bytes is too short for a .eds" % len(blob))
    n = struct.unpack_from("<i", blob)[0]
    if n <= 0 or 4 + 44 * n != len(blob):
        raise ValueError("node count %d needs %d bytes of 44-byte nodes and "
                         "the file has %d" % (n, 4 + 44 * n, len(blob)))
    nodes = []
    for i in range(n):
        o = 4 + 44 * i
        x, y, z = struct.unpack_from("<3f", blob, o)
        packed = tuple(blob[o + 12:o + 16])
        dist, = struct.unpack_from("<f", blob, o + 16)
        words = struct.unpack_from("<4I", blob, o + 20)
        sign, lateral = struct.unpack_from("<2f", blob, o + 36)
        if not all(math.isfinite(c) and abs(c) < 1e6 for c in (x, y, z)):
            raise ValueError("node %d's position is not a world coordinate"
                             % i)
        nodes.append(EdsNode((x, y, z), packed, dist, words, sign, lateral))
    return RacingLine(nodes, len(blob))


# ---------------------------------------------------------------- .tag ----
PositionTag = collections.namedtuple("PositionTag", "pos tag")
CoronaTag = collections.namedtuple("CoronaTag", "pos tag colour")


class TagFile(object):
    def __init__(self, tags, coronas, boxes, size):
        self.tags = tags
        self.coronas = coronas
        self.boxes = boxes
        self.size = size


def parse_tag(blob):
    blob = bytes(blob)
    if len(blob) < 12:
        raise ValueError("%d bytes is too short for a .tag" % len(blob))
    a, b, c = struct.unpack_from("<3I", blob)
    if max(a, b, c) > 4096 or 12 + 16 * a + 32 * b + 52 * c != len(blob):
        raise ValueError("counts (%d, %d, %d) need %d bytes and the file has "
                         "%d" % (a, b, c, 12 + 16 * a + 32 * b + 52 * c,
                                 len(blob)))
    o = 12
    tags, coronas, boxes = [], [], []
    for _ in range(a):
        x, y, z, t = struct.unpack_from("<3fi", blob, o)
        tags.append(PositionTag((x, y, z), t))
        o += 16
    for _ in range(b):
        v = struct.unpack_from("<3fi4f", blob, o)
        coronas.append(CoronaTag(v[:3], v[3], v[4:]))
        o += 32
    for _ in range(c):
        boxes.append((struct.unpack_from("<12f", blob, o),
                      struct.unpack_from("<i", blob, o + 48)[0]))
        o += 52
    return TagFile(tags, coronas, boxes, len(blob))


# ---------------------------------------------------------------- .rle ----
SCOREMOD = (["DriftModifier", "IntoTrafficModifier", "NearMissModifier",
             "TimeLeftModifier", "TopSpeedModifier", "FatalCrashModifier"],
            [("PlayerCarMaxValues", 10), ("PlayerCarMinValues", 10),
             ("TrafficCarMaxValues", 34), ("TrafficCarMinValues", 34)],
            ["CollisionMinModifier", "CollisionMaxModifier"])
BOOSTINFO = (
    "ADRENALINE_DRAIN_FACTOR", "NEAR_MISS_ADRENALINE",
    "NEAR_MISS_AND_DRIFT_ADRENALINE", "NEAR_MISS_AND_INTO_ADRENALINE",
    "NEAR_MISS_AND_DRIFT_AND_INTO_ADRENALINE", "NEAR_MISS_SPEED_THRESHOLD",
    "INTO_TRAFFIC_TRAFFIC_SPEED_THRESHOLD",
    "INTO_TRAFFIC_DISTANCE_THRESHOLD",
    "INTO_TRAFFIC_REWARD_PER_METER_ABOVE_500_METERS",
    "INTO_TRAFFIC_REWARD_PER_METER_400_TO_500_METERS",
    "INTO_TRAFFIC_REWARD_PER_METER_300_TO_400_METERS",
    "INTO_TRAFFIC_REWARD_PER_METER_200_TO_300_METERS",
    "INTO_TRAFFIC_REWARD_PER_METER_100_TO_200_METERS",
    "INTO_TRAFFIC_REWARD_PER_METER_0_TO_100_METERS",
    "DRIFT_SPEED_THRESHOLD", "DRIFT_DISTANCE_THRESHOLD",
    "DRIFTING_REWARD_PER_METER_0_100METERS",
    "DRIFTING_REWARD_PER_METER_100_200METERS",
    "DRIFTING_REWARD_PER_METER_ABOVE_200METERS",
    "DRIFTING_REWARD_ONCOMING_TRAFFIC_MULTIPLIER",
    "BOOSTING_DISTANCE_MULTIPLIER", "MAX_BURNOUT_BONUS",
    "LET_GO_DELAY_SECONDS", "MINIMUM_USED")


class GameRules(object):
    kind = "rules"

    def __init__(self):
        self.lists = collections.OrderedDict()   # name -> [(type, value)]
        self.list_offsets = {}
        self.fields = collections.OrderedDict()
        self.grand_prix = []
        self.duels = []


#: The rewards that only unlock something: their `Value` is unused.
UNLOCKS = ("eREWARD_CLEARTRACK", "eREWARD_DEVELOPERGHOST",
           "eREWARD_RACEREPLAYS")


def _reward_text(kind, value):
    name = EREWARD[kind] if 0 <= kind < len(EREWARD) else str(kind)
    if name not in UNLOCKS:
        return "%s %d" % (name, value)
    return name + (" (unused word 0x%08X)" % (value & 0xFFFFFFFF)
                   if value else "")


def _car_values(name, values):
    """`[(which car, value)]` of one list of limits.

    Traffic type 0 is no vehicle: the program's table of 34 names has an empty
    one there, and no library holds a model for it (`b1traffic.VEHICLES`). Its
    two entries are zero in every little-endian file. In the GameCube one they
    are the converter's leftover, 0xDDDDD722 and 0x2DDDDDD4 beside the 0xDD
    bytes of that file's padding, which read as -1,998,160,348,221,276,160 and
    0.0000000000252; the other 86 values of the four lists are PlayStation 2's
    to the last one.
    """
    if not name.startswith("TrafficCar"):
        return [("car %d" % k, "%g" % v) for k, v in enumerate(values)]
    word, = struct.unpack(">I", struct.pack(">f", values[0]))
    return [("00, no vehicle", "unused (0x%08X)" % word if word else "0")] + [
        (b1traffic.model_name(k), "%g" % v)
        for k, v in enumerate(values) if k]


def _score_text(table, row):
    """One row of a high-score table in words. The times are seconds and the
    speeds miles an hour: time by speed is one distance for all the rows of a
    course (`test_b1tables`)."""
    if table in ("FastestLaps", "FastestComplete", "TimeAttackTimes"):
        score = "%d:%05.2f" % divmod(row.score, 60)
    else:
        score = format(row.score, ",.0f")
    out = ["%s, %s, car %d" % (row.name.strip(), score, row.car)]
    if "average_speed" in row.extra:
        out.append("%.1f mph on average" % row.extra["average_speed"])
    if "course" in row.extra:
        out.append("course %d, game mode %d" % (row.extra["course"],
                                                row.extra["game_mode"]))
    return ", ".join(out)


def parse_grules(blob):
    blob = bytes(blob)
    if len(blob) < 748:
        raise ValueError("%d bytes is shorter than t_GAMERULES (748)"
                         % len(blob))
    e = _endian_by(blob, GAMERULES_VERSION)
    if e is None:
        raise ValueError("Version is not 0xDBD9D7CD in either byte order: "
                         "not a GRULES file")
    r = GameRules()
    r.endian, r.size = e, len(blob)
    u16 = lambda o: struct.unpack_from(e + "h", blob, o)[0]
    u32 = lambda o: struct.unpack_from(e + "I", blob, o)[0]
    f32 = lambda o: struct.unpack_from(e + "f", blob, o)[0]
    pending = [("start", u16(6), u32(8)), ("time attack", u16(12), u32(16)),
               ("survival", u16(20), u32(24))]
    o = 28
    for name in SCOREMOD[0]:
        r.fields[name] = f32(o)
        o += 4
    for name, count in SCOREMOD[1]:
        r.fields[name] = [f32(o + 4 * k) for k in range(count)]
        o += 4 * count
    for name in SCOREMOD[2]:
        r.fields[name] = f32(o)
        o += 4
    if o != 412:
        raise AssertionError("t_SCOREMOD walk ended at %d" % o)
    for k, name in enumerate(BOOSTINFO):
        r.fields["kHEARTBEAT_" + name] = f32(412 + 4 * k)
    for g in range(6):
        b = 508 + 32 * g
        gp = {"Tracks": [u16(b + 2 * k) for k in range(4)],
              "TargetPosition": [u16(b + 8 + 2 * k) for k in range(4)],
              "Opponent": [u16(b + 16 + 2 * k) for k in range(3)],
              "NumTracks": u16(b + 24)}
        r.grand_prix.append(gp)
        pending.append(("grand prix %d" % g, u16(b + 26), u32(b + 28)))
    for d in range(4):
        b = 700 + 12 * d
        r.duels.append({"Track": struct.unpack_from(e + "i", blob, b)[0],
                        "Opponent": u16(b + 4)})
        pending.append(("duel %d" % d, u16(b + 6), u32(b + 8)))
    spans = []
    for name, count, off in pending:
        if count < 0 or count > 64:
            raise ValueError("%s reward list count %d is implausible"
                             % (name, count))
        if count and not 748 <= off <= len(blob) - 8 * count:
            raise ValueError("%s reward list (%d at offset %d) lies outside "
                             "the file" % (name, count, off))
        r.lists[name] = [struct.unpack_from(e + "ii", blob, off + 8 * k)
                         for k in range(count)]
        r.list_offsets[name] = off
        if count:
            spans.append((off, off + 8 * count))
    r.spans = sorted(spans)
    return r


ScoreRow = collections.namedtuple("ScoreRow", "name car score extra")

#: (table, count of sub-tables, entries per sub-table, entry size)
HISCORE_LAYOUTS = {
    3756: (("BestDrivers", 1, 8, 12), ("WorstDrivers", 1, 8, 12),
           ("FastestLaps", 16, 5, 12), ("FastestComplete", 16, 5, 16),
           ("TimeAttackTimes", 16, 5, 12), ("BiggestCrashes", 1, 8, 20)),
    2368: (("FastestComplete", 16, 5, 16), ("FastestLaps", 16, 5, 12)),
}


class HiScores(object):
    kind = "hiscores"

    def __init__(self, tables, endian, size):
        self.tables = tables        # name -> [[ScoreRow], ...] per course
        self.endian = endian
        self.size = size


def parse_hiscores(blob):
    blob = bytes(blob)
    layout = HISCORE_LAYOUTS.get(len(blob))
    if layout is None:
        raise ValueError("%d bytes matches neither high-score image the "
                         "readers check for (3,756 retail, 2,368 in the "
                         "2001-09-12 prototype)" % len(blob))
    # Byte order: the first table's first car id is a small integer.
    e = "<"
    if struct.unpack_from("<I", blob, 4)[0] > 255:
        e = ">"
    tables = collections.OrderedDict()
    o = 0
    for name, groups, entries, size in layout:
        rows = []
        for _g in range(groups):
            group = []
            for _k in range(entries):
                nm = blob[o:o + 4].split(b"\0", 1)[0].decode("latin-1")
                if size == 20:      # CProfileBiggestCrashes
                    score, car, course, mode = struct.unpack_from(
                        e + "fiii", blob, o + 4)
                    extra = {"course": course, "game_mode": mode}
                else:
                    car, score = struct.unpack_from(e + "if", blob, o + 4)
                    extra = ({"average_speed": struct.unpack_from(
                        e + "f", blob, o + 12)[0]} if size == 16 else {})
                group.append(ScoreRow(nm, car, score, extra))
                o += size
            # mNoScores is an sshort (then two bytes of padding): the
            # number of valid rows, at most the table's capacity.
            count = struct.unpack_from(e + "h", blob, o)[0]
            o += 4
            if not 0 <= count <= entries:
                raise ValueError("%s: mNoScores says %d and the table holds "
                                 "%d rows" % (name, count, entries))
            rows.append(group[:count] if count < entries else group)
        tables[name] = rows
    if o != len(blob):
        raise ValueError("the high-score tables end at %d of %d bytes"
                         % (o, len(blob)))
    return HiScores(tables, e, len(blob))


def parse_rle(blob):
    if _endian_by(bytes(blob[:4]), GAMERULES_VERSION) is not None:
        return parse_grules(blob)
    return parse_hiscores(blob)


# ---------------------------------------------------------------- .pgs ----
def parse_pgs(blob):
    blob = bytes(blob)
    if len(blob) != 8:
        raise ValueError("a .pgs is 8 bytes on all 58 corpus files; this one "
                         "is %d" % len(blob))
    for e in ("<", ">"):
        a, b = struct.unpack_from(e + "2I", blob)
        if a < 1 << 16 and b < 1 << 16:
            return {"words": (a, b), "byte_order": "little" if e == "<"
                    else "big", "size": 8}
    raise ValueError("neither byte order reads two small words")


# ------------------------------------------------------------- codecs -----
def _root(label, obj_size, claim, detail, fields, obj):
    return OutlineNode(label, kind=outline_mod.CONTAINER, offset=0,
                       size=obj_size, grade=provenance.SUP, claim=claim,
                       detail=detail, fields=fields, obj=obj)


@register
class HullTableCodec(Codec):
    name = "b1sth"
    ext = (".sth",)
    platform = "xbox"
    title = "Per-unit hulls (ExporterHull)"
    claims = CLAIMS
    schema = "ExporterHull"

    def parse(self, blob, ctx=None):
        return parse_sth(blob)

    def validate(self, obj, ctx=None):
        c = Checker(self.name)
        worst = 0.0
        for hull in obj.hulls:
            for n, _p in hull:
                worst = max(worst, abs(math.sqrt(sum(x * x for x in n)) - 1))
        c.warn(worst < 1e-3, "NORMAL", "a plane normal is %.4f from unit "
               "length" % worst, claim="b1tables.sth")
        c.note("MIRRORED", "positions are mirrored in x against the .xbw; "
               "the preview negates x", claim="b1tables.sth")
        return c.done()

    def outline(self, obj, ctx=None):
        root = _root("Unit hulls", obj.size, "b1tables.sth",
                     "%d units" % len(obj.hulls),
                     [("units", "%d [decoded]" % len(obj.hulls)),
                      ("space", "x mirrored against the .xbw [observed]")],
                     obj)
        for i, hull in enumerate(obj.hulls):
            root.add(OutlineNode(
                "unit %02d" % i, offset=8 + 96 * i, size=96,
                grade=provenance.SUP, claim="b1tables.sth",
                fields=[("plane %d" % k, "normal (%.3f, %.3f, %.3f) through "
                         "(%.1f, %.1f, %.1f)" % (n + p))
                        for k, (n, p) in enumerate(hull)]))
        return root

    def paths(self, obj):
        out = []
        for i in range(len(obj.hulls)):
            quad = obj.world_quad(i)
            if quad:
                out.append(("hull_unit%02d" % i, quad, True))
        return out

    def previews(self, obj, ctx=None):
        scene = trackpath.scene_of("hulls", self.paths(obj))
        return {preview.SCENE: scene} if scene.meshes else {}

    def export_obj(self, obj, source_name="hulls"):
        return trackpath.path_obj_bytes(self.paths(obj), source_name)


@register
class CoronaTableCodec(Codec):
    name = "b1crs"
    ext = (".crs",)
    platform = "xbox"
    title = "Per-unit coronas (SRCCorona)"
    claims = CLAIMS
    schema = "SRCCorona"

    def parse(self, blob, ctx=None):
        return parse_crs(blob)

    def validate(self, obj, ctx=None):
        c = Checker(self.name)
        # Until 2026-11-12 this note read "corona types {...} (meaning
        # unmeasured)" over the whole words. The names are ECoronaType's and
        # the binding is inferred, for the low half only; see
        # CORONA_TYPE_NAMES.
        kinds = collections.Counter(corona_kind(x.type)[0] for x in obj.all())
        named = ", ".join(
            "%d %s: %d" % (k, CORONA_TYPE_NAMES.get(k, "(no ECoronaType "
                                                    "name)"), n)
            for k, n in sorted(kinds.items()))
        high = sum(1 for x in obj.all() if corona_kind(x.type)[1])
        c.note("TYPES", "corona types, low 16 bits of the word (names "
               "inferred from ECoronaType): %s; %d carry a non-zero high "
               "half (meaning unmeasured)" % (named or "none", high),
               claim="b1tables.crs")
        rep = c.done()
        rep.stats.update(coronas=len(obj.all()), units=len(obj.units))
        return rep

    def outline(self, obj, ctx=None):
        allc = obj.all()
        root = _root("Coronas", obj.size, "b1tables.crs",
                     "%d coronas over %d units" % (len(allc), len(obj.units)),
                     [("units", "%d" % len(obj.units)),
                      ("coronas", "%d [decoded]" % len(allc))], obj)
        for u, run in enumerate(obj.units):
            if not run:
                continue
            node = root.add(OutlineNode(
                "unit %02d (%d)" % (u, len(run)), kind=outline_mod.CONTAINER,
                offset=run[0].offset - 4, size=4 + 20 * len(run),
                grade=provenance.SUP, claim="b1tables.crs"))
            for k, cr in enumerate(run):
                node.add(OutlineNode(
                    "corona %d" % k, offset=cr.offset, size=20,
                    grade=provenance.SUP, claim="b1tables.crs",
                    detail="type %d at (%.1f, %.1f, %.1f) #%02x%02x%02x%02x"
                           % ((cr.type,) + cr.centre + cr.colour)))
        return root

    def previews(self, obj, ctx=None):
        marks = [preview.Marker("unit %d corona" % c.unit, c.centre,
                                kind="type %d" % c.type, role="corona",
                                grade=provenance.SUP,
                                note="RGBA %s" % (c.colour,))
                 for c in obj.all()]
        if not marks:
            return {}
        return {preview.MARKERS: [preview.MarkersTrack(
            "coronas", marks, role="corona", grade=provenance.SUP,
            note="SRCCorona centers (2001-09-12 DWARF); the type word's "
                 "low half is read as ECoronaType (inferred), its high "
                 "half is unmeasured", obj=obj)]}


@register
class RacingLineCodec(Codec):
    name = "b1eds"
    ext = (".eds",)
    platform = "xbox"
    title = "Racing line / spline"
    claims = CLAIMS

    def parse(self, blob, ctx=None):
        return parse_eds(blob)

    def validate(self, obj, ctx=None):
        c = Checker(self.name)
        err = max(obj.distance_errors() or [0.0])
        c.error(err < 0.05, "DISTANCE",
                "a node's distance step differs from its separation by "
                "%.3f" % err, claim="b1tables.eds")
        rep = c.done()
        rep.stats.update(nodes=len(obj.nodes), closed=obj.closed,
                         length=obj.nodes[-1].distance if obj.nodes else 0)
        return rep

    def outline(self, obj, ctx=None):
        n = len(obj.nodes)
        root = _root("Racing line", obj.size, "b1tables.eds",
                     "%d nodes, %.0f m%s" % (n, obj.nodes[-1].distance,
                                             ", closed" if obj.closed else ""),
                     [("nodes", "%d [decoded]" % n),
                      ("length", "%.1f (cumulative distance) [decoded]"
                       % obj.nodes[-1].distance),
                      ("closed", "yes" if obj.closed else "no"),
                      ("first distance", "%.2f" % obj.nodes[0].distance)],
                     obj)
        step = max(1, n // 300)
        for i in range(0, n, step):
            nd = obj.nodes[i]
            root.add(OutlineNode(
                "node %d" % i, offset=4 + 44 * i, size=44,
                grade=provenance.SUP, claim="b1tables.eds",
                detail="(%.1f, %.1f, %.1f) at %.1f m" % (nd.pos + (
                    nd.distance,)),
                fields=[("packed bytes", "%s [unmeasured]" % (nd.packed,)),
                        ("words", "%s [unmeasured]" % (nd.words,)),
                        ("sign", "%g [unmeasured]" % nd.sign),
                        ("lateral", "%g [unmeasured]" % nd.lateral)]))
        return root

    def paths(self, obj):
        return [("racing_line", obj.points(), False)]

    def previews(self, obj, ctx=None):
        scene = trackpath.scene_of("racing line", self.paths(obj))
        return {preview.SCENE: scene} if scene.meshes else {}

    def export_obj(self, obj, source_name="racing line"):
        return trackpath.path_obj_bytes(self.paths(obj), source_name)

    def export_json(self, obj):
        return trackpath.path_json_bytes({
            "format": "Burnout 1 racing line (.eds)",
            "nodes": [{"pos": list(n.pos), "distance": n.distance,
                       "packed": list(n.packed), "words": list(n.words),
                       "sign": n.sign, "lateral": n.lateral}
                      for n in obj.nodes]})


@register
class TagCodec(Codec):
    name = "b1tag"
    ext = (".tag",)
    platform = "any"
    title = "Car attachment points (PositionTag, CoronaTag)"
    claims = CLAIMS
    schema = "PositionTag"

    def parse(self, blob, ctx=None):
        return parse_tag(blob)

    def validate(self, obj, ctx=None):
        c = Checker(self.name)
        bad = [t.tag for t in list(obj.tags) + list(obj.coronas)
               if not 0 <= t.tag < len(ETAG)]
        c.error(not bad, "ETAG", "tags outside ETag: %s" % bad[:8],
                claim="b1tables.tag")
        c.note("BOXES", "%d 52-byte records carried (twelve floats and an "
               "integer; meaning unmeasured)" % len(obj.boxes),
               claim="b1tables.tag")
        return c.done()

    def outline(self, obj, ctx=None):
        root = _root("Attachment points", obj.size, "b1tables.tag",
                     "%d tags, %d coronas" % (len(obj.tags),
                                              len(obj.coronas)),
                     [("PositionTag", "%d [decoded]" % len(obj.tags)),
                      ("CoronaTag", "%d [decoded]" % len(obj.coronas)),
                      ("52-byte records", "%d [unmeasured]"
                       % len(obj.boxes))], obj)
        o = 12
        for t in obj.tags:
            root.add(OutlineNode(ETAG[t.tag] if 0 <= t.tag < len(ETAG)
                                 else "tag %d" % t.tag, offset=o, size=16,
                                 grade=provenance.SUP, claim="b1tables.tag",
                                 detail="(%.3f, %.3f, %.3f)" % t.pos))
            o += 16
        for t in obj.coronas:
            root.add(OutlineNode(
                "corona " + (ETAG[t.tag] if 0 <= t.tag < len(ETAG)
                             else str(t.tag)), offset=o, size=32,
                grade=provenance.SUP, claim="b1tables.tag",
                detail="(%.3f, %.3f, %.3f) color (%g, %g, %g, %g)"
                       % (tuple(t.pos) + tuple(t.colour))))
            o += 32
        for vals, idx in obj.boxes:
            root.add(OutlineNode("52-byte record", offset=o, size=52,
                                 grade=provenance.UNK,
                                 detail="int %d; floats %s"
                                        % (idx, ", ".join("%.3g" % v
                                                          for v in vals))))
            o += 52
        return root

    def previews(self, obj, ctx=None):
        marks = [preview.Marker(ETAG[t.tag] if 0 <= t.tag < len(ETAG)
                                else "tag %d" % t.tag, t.pos, kind="tag",
                                role="attachment", grade=provenance.SUP)
                 for t in obj.tags]
        marks += [preview.Marker("corona", t.pos, kind="corona",
                                 role="light", grade=provenance.SUP)
                  for t in obj.coronas]
        if not marks:
            return {}
        return {preview.MARKERS: [preview.MarkersTrack(
            "attachment points", marks, role="attachment",
            grade=provenance.SUP, note="car-local positions (2001-09-12 "
            "DWARF PositionTag / CoronaTag)", obj=obj)]}


@register
class RulesCodec(Codec):
    name = "b1rle"
    ext = (".rle",)
    platform = "any"
    title = "Game rules / default high scores"
    claims = CLAIMS
    schema = "t_GAMERULES"

    def parse(self, blob, ctx=None):
        return parse_rle(blob)

    def validate(self, obj, ctx=None):
        c = Checker(self.name)
        if obj.kind == "rules":
            spans = obj.spans
            gaps = [(a, b) for (a, _x), (b, _y) in zip(spans, spans[1:])
                    if _x > b]
            c.error(not gaps, "OVERLAP", "reward lists overlap: %s" % gaps,
                    claim="b1tables.rle")
            end = spans[-1][1] if spans else 748
            c.warn(spans and spans[0][0] == 748 and end == obj.size and all(
                a[1] == b[0] for a, b in zip(spans, spans[1:])), "TILING",
                "the reward lists do not tile the file after t_GAMERULES",
                claim="b1tables.rle")
            for name, rows in obj.lists.items():
                for t, _v in rows:
                    if not 0 <= t < len(EREWARD):
                        c.error(False, "REWARD", "%s holds reward type %d"
                                % (name, t), claim="b1tables.rle")
        return c.done()

    def outline(self, obj, ctx=None):
        if obj.kind == "rules":
            root = _root("Game rules (t_GAMERULES)", obj.size,
                         "b1tables.rle", "%d reward lists" % len(obj.lists),
                         [("byte order", "big" if obj.endian == ">"
                           else "little")], obj)
            sm = root.add(OutlineNode("ScoreModifier / BoostInfo",
                                      offset=28, size=480,
                                      grade=provenance.SUP,
                                      claim="b1tables.rle",
                                      fields=[(k, str(v)) for k, v in
                                              obj.fields.items()
                                              if not isinstance(v, list)]))
            at = 28 + 4 * len(SCOREMOD[0])
            for name, count in SCOREMOD[1]:
                sm.add(OutlineNode(name, offset=at, size=4 * count,
                                   grade=provenance.SUP, claim="b1tables.rle",
                                   fields=_car_values(name, obj.fields[name])))
                at += 4 * count
            for i, gp in enumerate(obj.grand_prix):
                root.add(OutlineNode("GrandPrix[%d]" % i, offset=508 + 32 * i,
                                     size=32, grade=provenance.SUP,
                                     fields=[(k, str(v))
                                             for k, v in gp.items()]))
            for i, d in enumerate(obj.duels):
                root.add(OutlineNode("Duel[%d]" % i, offset=700 + 12 * i,
                                     size=12, grade=provenance.SUP,
                                     fields=[(k, str(v))
                                             for k, v in d.items()]))
            for name, rows in obj.lists.items():
                root.add(OutlineNode(
                    "rewards: %s" % name, offset=obj.list_offsets[name],
                    size=8 * len(rows), grade=provenance.SUP,
                    claim="b1tables.rle",
                    fields=[(str(k + 1), _reward_text(*row))
                            for k, row in enumerate(rows)]))
            return root
        root = _root("Default high scores", obj.size, "b1tables.rle",
                     ", ".join(obj.tables), [("byte order", "big"
                                              if obj.endian == ">"
                                              else "little")], obj)
        for name, groups in obj.tables.items():
            node = root.add(OutlineNode(name, kind=outline_mod.CONTAINER,
                                        grade=provenance.SUP,
                                        claim="b1tables.rle"))
            for g, rows in enumerate(groups):
                node.add(OutlineNode(
                    "%s %d" % ("course" if len(groups) > 1 else "table", g),
                    grade=provenance.SUP,
                    fields=[(str(k + 1), _score_text(name, row))
                            for k, row in enumerate(rows)]))
        return root


@register
class PgsCodec(Codec):
    name = "b1pgs"
    ext = (".pgs",)
    platform = "any"
    title = "Per-track two-word file"
    claims = CLAIMS

    def parse(self, blob, ctx=None):
        return parse_pgs(blob)

    def validate(self, obj, ctx=None):
        c = Checker(self.name)
        c.warn(obj["words"] == (1, 1), "WORDS", "the words are %s; every "
               "corpus file holds (1, 1)" % (obj["words"],),
               claim="b1tables.pgs")
        c.note("ROLE", "role unmeasured", claim="b1tables.pgs")
        return c.done()

    def outline(self, obj, ctx=None):
        return _root(".pgs", 8, "b1tables.pgs", "words %s" % (obj["words"],),
                     [("words", "%d, %d [observed]" % obj["words"]),
                      ("byte order", obj["byte_order"]),
                      ("role", "unmeasured")], obj)
