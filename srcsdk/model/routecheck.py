"""
srcsdk.model.routecheck -- does a Generation 2/3 AI-lane section obey the route laws?

The AI-lane section (GAMEDATA "S4", `CB4AILanesDataStruct`; read by
`model.gameplay.read_ai_lanes`) is a ladder of lanes. Each lane is a run of
`CB4AISegmentStruct` records (10 bytes: +0 s16 `mn16SliceIndex`, +2 u8
`mu8CornerIndex`, +3 u8 `mx8TypeFlags`, +4 u8 `mau8ChangeLaneIndices[2]`, +6
u16 `mau16ChangeLaneSegments[2]`; 2005-07-14 Revenge debug types), and each
segment names the lane and segment beside it on either side, or NONE
(0xFF / 0xFFFF). A track writer that gets one of those links wrong ships a
route the AI walks off; nothing in the engine refuses it at load.

The laws were stated by HeartWorthBreaking's format digest (register S56) and
measured by our reply (`references/community/REPLY_TO_HEARTWORTHBREAKING.md`
section 8). This module is the validator they asked for. **Every rule was
re-measured with this module on every listed retail build** (2026-10-24,
`python -m srcsdk.tools.gen23checks routes --census <build>`); a rule that
retail breaks is a WARN that names the retail cases, never a silent pass:

    rule                      B3 PS2/Xbox  Revenge PS2/Xbox  Dominator PS2  Legends PSP
    links symmetric,          503,000      504,636           391,456        628,952
      same-slice, in range
    NONE only on kind 5       90,308       83,716            60,956 of      118,464
                                                             60,984
    cyclic lane = slices      134          175               134            334
    no zero-width rung (mid)  294,450      289,972           222,834        371,204
    corners sorted by lane    4,428        2,505             2,717          5,258

Builds, each counted on its own (the counts per column are equal on every
build of that column): Burnout 3 PS2 SLUS-21050 and SLES-52584, Xbox EA-091
NTSC-U; Revenge PS2 SLUS-21242 and SLES-53506, Xbox EA-118 NTSC-U; Dominator
PS2 SLUS-21596, SLES-54627 and SLPM-66739, PSP ULUS-10236; Legends PSP
ULUS-10025, summed over its v1.00 and v2.00 folders (68 files). Revenge Xbox
360 223759FA counts 504,806 links, 170 more than PS2 (not traced), and breaks
no rule PS2 does not. The Burnout 3 and Revenge PS2 figures equal the reply's
section 8.2 figures exactly; the Dominator and Legends figures are new.

See `RETAIL` for the exceptions and the remaining rules. A link is checked
once per side, so "links" counts segment sides that are not NONE. The four
link laws -- in range, same slice, the target links straight back, not to
itself -- hold on every link of every listed build, as do "no segment has both
sides NONE" and "a sideways walk never revisits a segment".

What "kind" is: `mx8TypeFlags & 7`. Kind 5 is the outer lane on each side of
the road (width 50 on Burnout 3's US/C1_V1); the Generation 1 `.bgd` calls
its 5 `eAI_SEGMENT_HARD_NOGO` (`model.aisegment`), which fits, and is the only
reason the name is offered here [inferred].

**Lane-end continuation** (`route.lane-end-continuation`), the digest's rule
(Part D section 9, l.3411-3414 [code + emu + data]; also l.1656-1657, l.363
[CODE]): past the end of a non-cyclic lane the Burnout 3 tracker (lane advance
0x00146540 -> 0x00147180) continues on the end segment's LEFT link lane (RIGHT
if left is 0xFF; none if both) but **keeps the old segment index**, so if that
index is at least the continuation lane's segment count it reads garbage -- a
latent native bug, "0-4 ends per track" on retail. ~~Safe: the continuation
is longer than the index, or cyclic, or both links are 0xFF.~~ (The digest's
"or cyclic" is withdrawn by the decode below.)

**Decoded 2026-10-24** (the redesign program's RE pass, capstone over
SLUS_210.50; its scripts are kept outside the repository). The step is 0x00147180, called from the refine
loop 0x00146540 at 0x0014665C (forward, +1) and 0x00146690 (back, -1); the
step mask is 0x00148440.

* **The kept index is exactly n - 1** on a forward step: the continuation
  path never writes the segment index; 0x001471AC, the only store, is on the
  in-range path. [decoded]
* **No cyclic exemption**: the code uses index n - 1 on a cyclic
  continuation lane too. On retail data this changes nothing, because a
  cyclic lane has one segment per slice (`route.cyclic-length`) and so more
  segments than any lane's end index; re-measured on every listed build, the
  counts below are unchanged. [decoded]
* **Both links 0xFF return no continuation**: S57 (HeartWorthBreaking,
  Q1 [CODE]) reads this as "lane 0"; SRC's previous sentence was "none if
  both". The held SLUS_210.50 branch resolves it as a null pointer, not
  lane index 0. Left 0xFF jumps from 0x001471E8 to 0x0014727C, setting
  v0 = 0 in the delay slot, then falls through 0x00147208 to the right
  test. Right 0xFF takes 0x00147234, sets v0 = 0 at 0x00147238,
  branches through 0x00147250 and 0x00147258 to the return at
  0x00147284. A non-NONE lane 0 instead adds 0 * 8 to the lane table
  base and returns a nonzero pointer at 0x0014724C. [decoded]
* **No range check on the left link**: the code takes the left link whenever
  it is not 0xFF (0x001471F0-0x00147208, wrapper 0x0052268C + 8 x left), even
  out of range, and never falls back to the right link in that case. An
  out-of-range left link at a lane end is therefore an undefined read, an
  ERROR here (`route.lane-end-undefined`). [decoded]
* **The step condition** (0x00148440): the front test is skipped when the
  end rung's two node indices are equal (`beq t1,t2` at 0x00148470); otherwise
  bit 4 is set only if (P - L) . -((R - L) x c) > 0 (`c.ole.s` at
  0x001484E8), where L and R are the rung's nodes, P the car and c a runtime
  vector at 0x004C9CF0 -- zero in the file; the digest gives (0,1,0),
  unverified. So a rung whose nodes coincide, **or an edge parallel to c**,
  also gives 0 and never steps. `_steppable` tests the indices and the
  positions only: it counts a parallel edge as wide, erring toward reporting.
* **The lane start**: a back step (-1 from segment 0, rung 0's nodes
  differing) on a non-cyclic lane continues on segment 0's left (else right)
  lane keeping index 0 -- never garbage, but it may change slice; reported
  as INFO (`route.lane-start-continuation`) where it does.

S57's settle-run recipe for the Burnout 3 PS2 tracker [theirs, CODE +
RT (game)]: car pointer = [0x0057BAF0 + 0x204], then car +0x18B4 lane
wrapper, +0x18B8 segment, +0x18BC float t, +0x18C0 slice. Respawn
callers 0x0014A86C / 0x0014C2E0 index the 0x00522690 route-lane table
using raw link bytes [theirs, CODE]. Entry 63 is NULL in their table
reading; EU_P1 still ships 64 lanes, and runtime use of index 63 remains
unmeasured.

S57 Q12/Q8 [HeartWorthBreaking, B3 Xbox EA-091 only, CODE + RT (game)]:
the AI regards s + 8 >= lane count as the end window and hands over
there; their 29/29 observed cases support it. A short lane below about
eight segments is always in that window [their INF]. The planner selects
the nearest apex ahead (1,750/1,754 recorded changes; simple table order
1,724/1,754), extends a plan only below the per-driver corner radius
threshold with L = 5 + trunc(-3 * min(1, mph / 150)) (1,748/1,752),
and clamps the no-corner lateral fraction to [0.4, 0.6]. Avoidance runs
through sub_0016C450 (every third update), sub_00170260 (frame), and
sub_0016C4B0 (choice), 606/611 choices RT validated [theirs]. This is
Xbox-only INFO for an author; Route currently carries no platform and
therefore does not emit an Xbox-specific issue. PS2 and Revenge copies
remain unmeasured for this rule.

Uncertain, and said so: which call sites of 0x00146540 are the player's and
which the AI's; and Revenge's copy, which is inlined and unverified (the
2005-07-14 prototype's `UpdateCurrentAILaneSegment` is 0x002830C8).

Two readings had to be settled by measurement, because the digest's sentence
admits both (B3 PS2 SLUS-21050, 36 tracks, 968 open lane ends; re-run by
`tests/test_routecheck.py`):

    old index      all ends            ends the tracker can step past
    n - 1          47 on 21 tracks,    13 on 8 tracks, 1-3 per track
                   up to 6 per track
    n              90 on 21 tracks,    36 on 8 tracks, 4-5 per track
                   up to 9 per track

"Can step past" applies the digest's own front-move condition (section 3.9.2,
l.358 [CODE]): the tracker moves forward off segment k only if rung k + 1 has
non-zero width, so a lane whose far rung (rung n) is zero-width never reaches
the continuation step -- the writer rule R2 (l.448, DATA 917/917) says such
lanes hand over through their lateral links instead. **Only the n - 1,
steppable reading fits the digest's 0-4**, so it is the rule implemented.
~~[inferred: the measurement selects it; the code path was not re-read
here]~~ -- now **decoded** (above): the index is n - 1 and the equal-index
rung skips the front test.
The other 34 index-out-of-range ends end on a zero-width rung and are counted
in `route.lane-end-continuation.zero-rung`, not reported. The PS2 note the
digest quotes and rejects (l.440: "end index must exist on the continuation
lane", ~20 retail lanes) is neither count; its population is not stated.

Severity follows the root's declared version, not the title: the code is
Burnout 3's, so a **version 3** root gets a WARN naming each case; a
**version 7** root (Revenge, Dominator) gets an INFO, because the digest
documents Revenge's AI as stopping at an open lane end ("positions past the
end invalid", l.1647-1648 [code]) and the continuation step is not attested
there.

~~**The lane-end rule is SRC's reading, not the digest's text.** ... The
reading implemented (`route.lane-end`, INFO, never failing): at the last
(first) segment of an open lane, a side link whose next (previous) segment on
an open target lane does not exist -- the two lanes end together.~~
**Superseded 2026-10-24** by the digest's rule above, once the digest was held.
That reading fired on 3,124 of 7,280 Revenge end links and named no defect;
it is withdrawn rather than renamed.

Credit: the laws, the NONE encoding and the kind-5 rule are HeartWorthBreaking's
(S56); the tracker recipe and contested lane-0 reading are theirs (S57); the field names are Criterion's; the measurements are SRC's.
"""
import collections
import struct

from ..validate import framework
from . import gameplay

NONE_LANE = 0xFF
NONE_SEGMENT = 0xFFFF
#: `mx8TypeFlags & KIND_MASK` is the segment's kind.
KIND_MASK = 7
#: The kind whose segments may have a NONE side.
EDGE_KIND = 5
#: Root versions whose executable is documented to take the lane-end
#: continuation step (Burnout 3's tracker, digest l.3411; `mnLaneDataVersion`
#: 3 is what every Burnout 3 and Legends root declares).
CONTINUATION_VERSIONS = (3,)
#: The checkpoint lap-length band: the used `mrDistance` sum over the lap.
LAP_BAND = (0.95, 1.05)

Segment = collections.namedtuple(
    "Segment", "slice corner flags left right left_seg right_seg")
RouteLane = collections.namedtuple(
    "RouteLane", "index looped segments rungs widths segments_at record_at "
                 "end_rung")
Checkpoint = collections.namedtuple("Checkpoint", "distance slice")
Route = collections.namedtuple(
    "Route", "version lanes slice_count lap_length corners checkpoints "
             "checkpoint_count unused_checkpoints_zero pool offset")


class RouteError(ValueError):
    pass


def _kind(seg):
    return seg.flags & KIND_MASK


def read(blob, endian, section):
    """A `Route` from a `gameplay.SectionRead` of an AI-lane section."""
    if section is None or section.name != "AILanesData":
        raise RouteError("not an AI-lane section")
    f = section.fields
    base = section.offset
    lane_stride = gameplay.SIZEOF["CB4AILaneStruct"]
    seg_stride = gameplay.SIZEOF["CB4AISegmentStruct"]
    rung_stride = gameplay.SIZEOF["CB4AIRungStruct"]
    dim_stride = gameplay.SIZEOF["CB4AISegmentDimensionStruct"]
    lanes = []
    for i in range(f["mnLaneCount"]):
        rec = base + f["mpLanesArray"] + i * lane_stride
        r_at, d_at, s_at, n, looped = struct.unpack_from(
            endian + "3iHB", blob, rec)
        if rec + s_at + n * seg_stride > len(blob):
            raise RouteError("lane %d: %d segments run past the file" % (i, n))
        segs = [Segment(*struct.unpack_from(endian + "hBB2B2H", blob,
                                            rec + s_at + k * seg_stride))
                for k in range(n)]
        rungs = [struct.unpack_from(endian + "2H", blob,
                                    rec + r_at + k * rung_stride)
                 for k in range(n)]
        widths = [struct.unpack_from(endian + "f", blob,
                                     rec + d_at + k * dim_stride + 4)[0]
                  for k in range(n)]
        # Rung n, the far edge of the last segment, when the rung array has
        # room for it before the dimensions begin (T278 leaves the rung count
        # open; on every held open lane there is room).
        end_rung = None
        if r_at < d_at and r_at + (n + 1) * rung_stride <= d_at:
            end_rung = struct.unpack_from(endian + "2H", blob,
                                          rec + r_at + n * rung_stride)
        lanes.append(RouteLane(i, bool(looped), segs, rungs, widths,
                               rec + s_at, rec, end_rung))
    slices = f["mnSliceCount"]
    lap = 0.0
    if slices:
        lap = struct.unpack_from(endian + "f", blob, base + f["mpSlicesArray"]
                                 + (slices - 1) * 8)[0]
    corners = []
    for c in range(f["mnCornerCount"]):
        at = base + f["mpCornersArray"] + c * gameplay.SIZEOF["CB4AICornerStruct"]
        corners.append(struct.unpack_from(endian + "4HB", blob, at))
    cp_at = gameplay.AI_LAYOUTS[f["mnLaneDataVersion"]][2]
    cps = [struct.unpack_from(endian + "fxxxxxxxxH", blob, base + cp_at + 16 * j)
           for j in range(gameplay.AI_CHECKPOINT_SLOTS)]
    used = f["mnCheckpointCount"]
    unused = blob[base + cp_at + 16 * used:
                  base + cp_at + 16 * gameplay.AI_CHECKPOINT_SLOTS]
    return Route(f["mnLaneDataVersion"], lanes, slices, lap, corners,
                 [Checkpoint(d, s) for d, s in cps[:used]], used,
                 not any(bytearray(unused)),
                 gameplay.nodes(blob, endian, section), base)


def routes_of(g):
    """`[(label, Route)]` for every distinct AI-lane slice of a solved
    `gamedata.GameData`. Raises `RouteError` (or `struct.error`) when a
    lane's arrays do not fit the file."""
    out, seen = [], set()
    for st in (g.stages or [None]):
        sec = gameplay.read(g, st).section("AILanesData")
        if sec is None or (sec.offset, sec.size) in seen:
            continue
        seen.add((sec.offset, sec.size))
        label = "AI lanes at 0x%X" % sec.offset
        out.append((label, read(g.blob, g.endian, sec)))
    return out


def routes(blob):
    """`[(label, Route)]` for every distinct AI-lane slice of a GAMEDATA.BGD."""
    from . import gamedata
    return routes_of(gamedata.solve(blob))


# ---------------------------------------------------------------------------
# The rules
# ---------------------------------------------------------------------------
#: Rule id -> (severity, what it asserts). WARN rules are the ones retail
#: breaks; `RETAIL` names the cases.
RULES = collections.OrderedDict((
    ("route.link-target", (framework.ERROR,
     "a side link names a lane and segment that exist")),
    ("route.link-same-slice", (framework.ERROR,
     "a side link lands on a segment of the same slice")),
    ("route.link-symmetric", (framework.ERROR,
     "the linked segment links straight back on its other side")),
    ("route.self-link", (framework.ERROR,
     "no segment links to itself")),
    ("route.none-pair", (framework.ERROR,
     "a NONE side is NONE in both bytes (0xFF lane, 0xFFFF segment)")),
    ("route.none-kind", (framework.WARN,
     "only kind-5 segments have a NONE side")),
    ("route.both-none", (framework.ERROR,
     "no segment has both sides NONE")),
    ("route.walk-cycle", (framework.ERROR,
     "walking sideways in one direction never revisits a segment")),
    ("route.cyclic-length", (framework.ERROR,
     "a looped lane has one segment per slice")),
    ("route.zero-width", (framework.ERROR,
     "no mid-lane segment has zero width or a rung whose two nodes "
     "coincide")),
    ("route.slice-range", (framework.ERROR,
     "a segment's slice index is inside the slice table")),
    ("route.corner-order", (framework.ERROR,
     "the corner table is sorted by lane and names lanes that exist")),
    ("route.checkpoint-lap", (framework.WARN,
     "the used checkpoints' distances sum to the lap length within 5%")),
    ("route.checkpoint-order", (framework.ERROR,
     "checkpoint slices increase around the lap (one wrap allowed) and are "
     "inside the slice table")),
    ("route.checkpoint-wrap", (framework.WARN,
     "checkpoint slices strictly increase, with no wrap")),
    ("route.checkpoint-unused", (framework.INFO,
     "unused checkpoint slots are zero")),
    ("route.lane-end-continuation", (framework.WARN,
     "past a non-cyclic lane's end, the continuation lane (left link, else "
     "right) has a segment at the old index")),
    ("route.lane-end-undefined", (framework.ERROR,
     "the link the lane-end step takes (left unless 0xFF, else right) names "
     "a lane that exists")),
    ("route.lane-start-continuation", (framework.INFO,
     "a back step off a non-cyclic lane's first segment stays on its slice")),
))

#: What retail does with each rule that it breaks, measured 2026-10-24 with
#: this module (`tools.gen23checks routes --census`). Quoted in the WARN.
RETAIL = {
    "route.none-kind":
        "Retail breaks this on one lane: Dominator RK_02_V1 lane 53, a kind-0 "
        "lane with NONE on its right side on 28 segments, on every Dominator "
        "build measured (PS2 SLUS-21596, SLES-54627, SLPM-66739; PSP "
        "ULUS-10236). Burnout 3, Revenge and Legends never do.",
    "route.checkpoint-lap":
        "Retail breaks this on one track: Burnout 3 EU_M1_V1, whose "
        "checkpoints sum to 1.051 of the lap (PS2 SLUS-21050 and SLES-52584, "
        "Xbox EA-091). Every other retail root with two or more checkpoints "
        "lies inside 0.958-1.036 (Burnout 3, Revenge, Dominator) or inside "
        "the band (Legends PSP).",
    "route.checkpoint-wrap":
        "Dominator retail wraps on 23 of its 26 tracks (the first checkpoint "
        "is not the lowest slice; all four Dominator builds); Burnout 3, "
        "Revenge and Legends never wrap.",
    "route.checkpoint-unused":
        "Retail leaves non-zero unused slots on 4 of 36 Burnout 3 roots "
        "(EU_C1 and EU_P1, both directions), 10 of 36 Revenge roots (the K "
        "tracks, whose one checkpoint is at distance 0) and Legends EU_C1.",
    "route.lane-end-continuation":
        "This is the digest's latent native bug (S56 l.3411-3414: garbage "
        "is read past the continuation lane), which retail ships: Burnout 3 "
        "(PS2 SLUS-21050 and SLES-52584, Xbox EA-091, identical) has 13 such "
        "ends on 8 tracks -- EU_P1_V1 lanes 37, 41; EU_P1_V2 lanes 42, 44; "
        "EU_P2_V1 lane 39; EU_P2_V2 lane 36; US_P1_V1 lanes 16, 38, 43; "
        "US_P1_V2 lanes 20, 27; US_P2_V1 lane 21; US_P2_V2 lane 7 -- and "
        "none on the other 28; Legends PSP has none. On version 7 roots "
        "(Revenge 178 ends on 27 of 37 tracks, Dominator 48 on 22 of 27, "
        "NTSC-U PS2) it is information only: the step is Burnout 3's code. "
        "The counts are unchanged since the decode removed the cyclic "
        "exemption (2026-10-24).",
    "route.lane-start-continuation":
        "Retail has one such start: Dominator RK_15_V2 (NTSC-U PS2); none "
        "on Burnout 3, Revenge NTSC-U PS2 or Legends PSP v2.00. The step keeps "
        "index 0, so it never reads garbage.",
}


def check(route, subject=""):
    """A `validate.framework.Report` for one `Route`.

    `report.stats` carries `<rule>.checked` and `<rule>.failed` for every
    rule, so a caller can quote the population, not only the verdict.
    """
    rep = framework.Report(subject)
    checked = collections.Counter()
    failed = collections.Counter()
    first = {}
    #: Rules whose every case is named in the issue, not only the first.
    listed = collections.defaultdict(list)

    def fail(rule, where, message, name_all=False):
        failed[rule] += 1
        if rule not in first:
            first[rule] = (where, message)
        if name_all:
            listed[rule].append(where)

    lanes = route.lanes
    nl = len(lanes)
    for lane in lanes:
        n = len(lane.segments)
        if lane.looped:
            checked["route.cyclic-length"] += 1
            if n != route.slice_count:
                fail("route.cyclic-length", "lane %d" % lane.index,
                     "looped lane %d has %d segments for %d slices"
                     % (lane.index, n, route.slice_count))
        for k, seg in enumerate(lane.segments):
            where = "lane %d segment %d" % (lane.index, k)
            checked["route.slice-range"] += 1
            if not 0 <= seg.slice < route.slice_count:
                fail("route.slice-range", where, "slice %d of %d"
                     % (seg.slice, route.slice_count))
            sides = ((seg.left, seg.left_seg), (seg.right, seg.right_seg))
            nones = 0
            for side, (tl, ts) in enumerate(sides):
                label = ("left", "right")[side]
                if tl == NONE_LANE or ts == NONE_SEGMENT:
                    nones += 1
                    checked["route.none-pair"] += 1
                    if not (tl == NONE_LANE and ts == NONE_SEGMENT):
                        fail("route.none-pair", where,
                             "the %s side is lane 0x%X segment 0x%X"
                             % (label, tl, ts))
                    checked["route.none-kind"] += 1
                    if _kind(seg) != EDGE_KIND:
                        fail("route.none-kind", where,
                             "a kind-%d segment has NONE on its %s side"
                             % (_kind(seg), label))
                    continue
                checked["route.link-target"] += 1
                if tl >= nl or ts >= len(lanes[tl].segments):
                    fail("route.link-target", where,
                         "the %s side names lane %d segment %d, which does "
                         "not exist" % (label, tl, ts))
                    continue
                checked["route.self-link"] += 1
                if (tl, ts) == (lane.index, k):
                    fail("route.self-link", where,
                         "the %s side links to itself" % label)
                target = lanes[tl].segments[ts]
                checked["route.link-same-slice"] += 1
                if target.slice != seg.slice:
                    fail("route.link-same-slice", where,
                         "the %s side lands on lane %d segment %d, slice %d "
                         "where this segment is slice %d"
                         % (label, tl, ts, target.slice, seg.slice))
                back = ((target.right, target.right_seg) if side == 0
                        else (target.left, target.left_seg))
                checked["route.link-symmetric"] += 1
                if back != (lane.index, k):
                    fail("route.link-symmetric", where,
                         "the %s side names lane %d segment %d, whose %s "
                         "side names lane %d segment %d instead"
                         % (label, tl, ts, ("right", "left")[side],
                            back[0], back[1]))
            checked["route.both-none"] += 1
            if nones == 2:
                fail("route.both-none", where, "both sides are NONE")
            if 0 < k < n - 1:
                checked["route.zero-width"] += 1
                a, b = lane.rungs[k]
                pool = route.pool
                same = a == b or (a < len(pool) and b < len(pool)
                                  and pool[a] == pool[b])
                if lane.widths[k] <= 0 or same:
                    fail("route.zero-width", where,
                         "width %.3f, rung nodes %d and %d"
                         % (lane.widths[k], a, b))
        _walks(route, lane, checked, fail)
        _lane_end(route, lane, checked, fail, rep.stats)
    _corners(route, checked, fail)
    _checkpoints(route, checked, fail)

    for rule, (severity, claim) in RULES.items():
        rep.stats[rule + ".checked"] = checked[rule]
        rep.stats[rule + ".failed"] = failed[rule]
        if not failed[rule]:
            continue
        where, message = first[rule]
        text = "%s: %d of %d fail; first at %s: %s." % (
            claim[0].upper() + claim[1:], failed[rule], checked[rule], where,
            message)
        if rule in listed:
            text += " All: %s." % "; ".join(listed[rule])
        if rule in RETAIL:
            text += " " + RETAIL[rule]
        if (rule == "route.lane-end-continuation"
                and route.version not in CONTINUATION_VERSIONS):
            severity = framework.INFO
        rep.add(framework.issue(severity, rule, text, where,
                                "S56 route laws; model.routecheck"))
    return rep


def _walks(route, lane, checked, fail):
    lanes = route.lanes
    for k in range(len(lane.segments)):
        for side in (0, 1):
            cur = (lane.index, k)
            seen = {cur}
            checked["route.walk-cycle"] += 1
            while True:
                seg = lanes[cur[0]].segments[cur[1]]
                tl, ts = ((seg.left, seg.left_seg) if side == 0
                          else (seg.right, seg.right_seg))
                if (tl == NONE_LANE or tl >= len(lanes)
                        or ts >= len(lanes[tl].segments)):
                    break
                cur = (tl, ts)
                if cur in seen:
                    fail("route.walk-cycle",
                         "lane %d segment %d" % (lane.index, k),
                         "walking %s returns to lane %d segment %d after %d "
                         "steps" % (("left", "right")[side], tl, ts,
                                    len(seen)))
                    break
                seen.add(cur)


#: The lane-end step's choice could not be followed: the link it takes names
#: a lane that does not exist (0x001471F0-0x00147208 do not range-check it).
UNDEFINED = object()


def _continuation(route, seg):
    """The lane pointer returned by the retail step, or None / UNDEFINED.

    Left is taken whenever it is not 0xFF, in range or not. Only left
    0xFF tries right. Both 0xFF return a null pointer, not lane 0: at
    SLUS_210.50 0x00147234-0x00147258 v0 stays zero through the return.
    S57's superseded reading was "lane 0 when both are 0xFF" [CODE].
    """
    if seg.left == NONE_LANE and seg.right == NONE_LANE:
        return None
    tl = seg.left if seg.left != NONE_LANE else seg.right
    if tl >= len(route.lanes):
        return UNDEFINED
    return route.lanes[tl]


def _degenerate(route, rung):
    """True when a rung can never pass the step test (0x00148440).

    Equal node indices skip the test (0x00148470); coincident positions make
    the cross product zero. An edge parallel to the runtime vector c also
    gives zero, but c is not in the file, so such an edge counts as wide
    here -- the rule errs toward reporting."""
    a, b = rung
    pool = route.pool
    return a == b or (a < len(pool) and b < len(pool) and pool[a] == pool[b])


def _steppable(route, lane):
    """Can the tracker move forward off the last segment (0x00148440)?

    An unread far rung counts as steppable, so the rule errs toward
    reporting."""
    if lane.end_rung is None:
        return True
    return not _degenerate(route, lane.end_rung)


def _lane_end(route, lane, checked, fail, stats):
    if lane.looped or not lane.segments:
        return
    n = len(lane.segments)
    where = "lane %d" % lane.index
    # The back step off segment 0 (0x00146690): index 0 is kept, which every
    # lane has, so it never reads garbage; it may change slice.
    if lane.rungs and not _degenerate(route, lane.rungs[0]):
        start = _continuation(route, lane.segments[0])
        checked["route.lane-end-undefined"] += 1
        if start is UNDEFINED:
            fail("route.lane-end-undefined", where,
                 "segment 0's link names lane %d of %d"
                 % (lane.segments[0].left if lane.segments[0].left != NONE_LANE
                    else lane.segments[0].right, len(route.lanes)))
        elif start is not None and start.segments:
            checked["route.lane-start-continuation"] += 1
            if start.segments[0].slice != lane.segments[0].slice:
                fail("route.lane-start-continuation", where,
                     "a back step continues on lane %d at segment 0, slice "
                     "%d, where this lane starts at slice %d"
                     % (start.index, start.segments[0].slice,
                        lane.segments[0].slice), name_all=True)
    checked["route.lane-end-continuation"] += 1
    if not _steppable(route, lane):
        cont = _continuation(route, lane.segments[-1])
        if cont is not None and cont is not UNDEFINED \
                and n - 1 >= len(cont.segments):
            key = "route.lane-end-continuation.zero-rung"
            stats[key] = stats.get(key, 0) + 1
        return
    cont = _continuation(route, lane.segments[-1])
    checked["route.lane-end-undefined"] += 1
    if cont is UNDEFINED:
        last = lane.segments[-1]
        fail("route.lane-end-undefined", where,
             "the last segment's link names lane %d of %d"
             % (last.left if last.left != NONE_LANE else last.right,
                len(route.lanes)))
        return
    # No cyclic exemption (decoded): index n - 1 is used on a cyclic lane too.
    if cont is None or n - 1 < len(cont.segments):
        return
    fail("route.lane-end-continuation", where,
         "lane %d ends at segment %d and continues on lane %d, which has %d "
         "segments" % (lane.index, n - 1, cont.index, len(cont.segments)),
         name_all=True)


def _corners(route, checked, fail):
    prev = None
    for c, corner in enumerate(route.corners):
        lane = corner[4]
        checked["route.corner-order"] += 1
        if lane >= len(route.lanes) or (prev is not None and lane < prev):
            fail("route.corner-order", "corner %d" % c,
                 "lane %d after lane %s (of %d lanes)"
                 % (lane, prev, len(route.lanes)))
        prev = lane


def _checkpoints(route, checked, fail):
    cps = route.checkpoints
    checked["route.checkpoint-unused"] += 1
    if not route.unused_checkpoints_zero:
        fail("route.checkpoint-unused", "maCheckpoints",
             "slots past the %d used hold non-zero bytes"
             % route.checkpoint_count)
    if len(cps) < 2:
        # A root with no checkpoint, or one at distance 0 (Revenge's K
        # tracks), states no lap to compare against.
        return
    checked["route.checkpoint-lap"] += 1
    total = sum(c.distance for c in cps)
    ratio = total / route.lap_length if route.lap_length else 0.0
    if not LAP_BAND[0] <= ratio <= LAP_BAND[1]:
        fail("route.checkpoint-lap", "maCheckpoints",
             "%d checkpoints sum to %.1f of a %.1f lap (%.3f)"
             % (len(cps), total, route.lap_length, ratio))
    slices = [c.slice for c in cps]
    descents = sum(1 for a, b in zip(slices, slices[1:]) if b <= a)
    checked["route.checkpoint-order"] += 1
    out_of_range = [s for s in slices if s >= route.slice_count]
    cyclic = descents == 0 or (descents == 1 and slices[-1] < slices[0])
    if out_of_range or not cyclic:
        fail("route.checkpoint-order", "maCheckpoints",
             "slices %s around a %d-slice lap" % (slices, route.slice_count))
    checked["route.checkpoint-wrap"] += 1
    if descents:
        fail("route.checkpoint-wrap", "maCheckpoints",
             "slices %s wrap past the lap start" % (slices,))


def check_gamedata(g, subject=""):
    """One `Report` folding every distinct AI-lane slice of a solved GAMEDATA.

    This is what `codecs.bgd` folds into its `validate()` for a Generation
    2/3 file, so the Explorer's Validation tab shows it. An AI-lane section
    whose lanes do not fit the file is an ERROR here, named, never a crash.
    """
    rep = framework.Report(subject)
    try:
        found = routes_of(g)
    except (RouteError, struct.error) as exc:
        rep.add(framework.issue(
            framework.ERROR, "route.unreadable",
            "The AI-lane section's lanes do not fit the file: %s." % exc,
            "AILanesData", "model.routecheck"))
        return rep
    for label, route in found:
        rep.extend(check(route, "%s %s" % (subject, label)))
    return rep


def check_file(blob, subject=""):
    """`check_gamedata` from the bytes of a GAMEDATA.BGD."""
    from . import gamedata
    return check_gamedata(gamedata.solve(blob), subject)
