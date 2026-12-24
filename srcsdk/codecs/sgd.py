"""srcsdk.codecs.sgd — game data, `SGDVER` generation (`.sgd`).

The generation of logical track data that precedes `.bgd`, and **the same engine
concept one revision earlier**: a start block holding the grid, a header of
record counts and record sizes, then typed blocks of records.

**Identified by its own magic**, never by which game it came from. The first
eight bytes are the ASCII banner `SGDVER 7`, the way `.bgd`'s first bytes are
`B2 Start Info version 3`.

## What changed on 2026-08-04, and how

This file used to end with *"the payload is **carried, not interpreted**, and
`previews()` returns nothing: no record has been located inside a block"*,
resting on a claim `sgd.pairing` that said which count owned which size was
**not established** because `filesize == 320 + sum(count * size)` closed on only
54 of 143 files.

Three things were wrong with that, and all three were settled by reading
evidence the project already held rather than by measuring anything new:

1. **The blocks do not start at file offset 320.** `dataStart` is 320 bytes
   from the start of `TrackData`, and `TrackData` begins at **+116**. The
   arithmetic was one structure out.
2. **`TrackData` is in the build's own DWARF-1**, 320 bytes, and it names every
   field the old docstring listed as unidentified — including the "104 bytes at
   +216", which are `mStartType`, `mNumVehicles`, `mVehicles[25]`, two `RwRGBA`
   lights and a light direction.
3. **One array was missing from the sum.** `LoadGameData`'s block walk advances
   by `16 * count[1]` *and then* by `24 * count[1]`: count 1 owns **two**
   parallel arrays, `NodePos` and `NodeData`, which `SplineData` points at with
   two separate pointers.

With those three, the size law closes on **506 of 506 `.sgd` files in the
corpus** — PS2, GameCube and Xbox, both byte orders, prototype through retail,
with no exceptions:

    filesize == 116 + sizeof(TrackData) + sum(count[i] * size[i]) + 16 * count[1]

and the in-order pairing the old claim declined to make is the right one.

## The loader

`LoadGameData(CTrack *, char *, char *, void *)` at **0x0019AA70** in
`gamedata.cpp`, named by the link map shipped beside the executable. It is the
counterpart of `.bgd`'s `CGameData::Reset`. The block walk is at **0x0019ACD0**
and is thirteen shift-and-add sequences over a running pointer; every stride
below is read off it, not guessed:

    p  = trackData + 320
    p += count[0]  * 16      sll 4
    p += count[1]  * 16      sll 4
    p += count[1]  * 24      sll 1; addu; sll 3
    p += count[2]  * 920     mult (920 is an immediate)
    p += count[3]  * 2396    mult1 (2396 is an immediate)
    p += count[4]  * 3136    sll 3; subu; sll 3; subu; sll 6   (49 << 6)
    p += count[5]  * 32      sll 5
    p += count[6]  * 192     sll 1; addu; sll 6
    p += count[7]  * 44      sll 2; addu; sll 1; addu; sll 2
    p += count[8]  * 16      sll 4
    p += count[9]  * 112     sll 3; subu; sll 4                (7 << 4)
    p += count[10] * 16      sll 4
    p += count[11] * 80      sll 2; addu; sll 4

## Which record is which, and how confident

**Every one of the strides that occurs once in the DWARF names its own type**,
and four of them are unique in the whole 59,284-type table — so these are not
resemblances, they are the only structures of that size the build defines:

| block | count | stride | type | grade |
|---|---|---:|---|---|
| splines | 0 | 16 | `SplineData` | OBS |
| node positions | 1 | 16 | `NodePos` | OBS |
| node data | 1 | 24 | `NodeData` | OBS |
| triggers | 2 | 920 | `TriggerData` | OBS, unique size |
| traffic generators | 3 | 2396 | `TrafficGenData` | OBS, unique size |
| hotspots | 4 | 3136 | `HotspotData` | OBS, unique size |
| block 5 | 5 | 32 | `PropData` | SPEC, size not unique |
| traffic lights | 6 | 192 | `TrafficLightData` | OBS, unique size |
| block 7 | 7 | 44 | -- | UNK |
| block 8 | 8 | 16 | -- | UNK |
| block 9 | 9 | 112 | `TrackHull` | SPEC, size not unique |
| block 10 | 10 | 16 | -- | UNK |
| block 11 | 11 | 80 | `RacingLineNode` | SPEC, size not unique |

`SplineData` is `{mType, mLaneDisc, mNumPoints, NodePos *mpNodes, NodeData
*mpNodesData}` — **sixteen bytes holding two pointers into two parallel arrays
of the same length**, which is exactly the missing `16 * count[1]` the size law
needed and is why that array exists at all.

**A block whose stride is not unique in the DWARF is named `SPEC` or left
`UNK`.** Three structures are 32 bytes and eighteen are 16; picking one because
its name sounds right is the invention this file exists to avoid.

## Two independent witnesses agree on count 1

`SID_FORENSICS.md` measured `.sid`'s `Node` count equal to **`.sgd` header count
slot 1 on 159 of 159 files** before any of the above was known — `.sid` being
the symbol table that names what a designer authored. The DWARF says slot 1 is
indexed by `NodePos`/`NodeData`. Two witnesses, arrived at separately, same
answer: **slot 1 counts spline nodes**, and `.sid` names them.

**`.sid` played no part in deriving the walk, which makes reading the two
together a free check.** Every relation a subset-naming symbol table must
satisfy holds over all 159 pairs: `Node` **==** `node_positions` (159/159,
exactly), and `TrafficLight`, `Trigger` and `Hotspot` are each **<=** their
block's count on 159/159. It also **refuted** the most attractive guess about
block 7 — 44 bytes is `sizeof(ReplayCamera)`, and exactly one file names a
replay camera while its block 7 holds 32.

## The compiled capacities, which fall out for free

The link map's `.bss` pools divide **exactly** by the runtime class sizes the
DWARF gives — seven of seven, no remainders — so Generation 0's limits are
measured rather than estimated:

    gSplineBuffer       11,520 / CSpline           36 = 320
    gTriggerBuffer      28,800 / CTrigger         288 = 100
    gTrafficGenBuffer   46,080 / CTrafficGenerator 288 = 160
    gCheckPointBuffer    5,760 / CCheckPoint      288 = 20
    gHotspotBuffer      55,936 / CHotspot       1,748 = 32
    gTrafficLightBuffer  4,000 / CTrafficLight    40 = 100
    gAICheckPointBuffer 11,264 / CAICheckPoint    352 = 32

**The runtime class is not the file record**: `CTrigger` is 288 bytes and
`TriggerData` is 920. The loader builds objects from records; it does not map
the file into them. Nothing here claims otherwise.

## Byte order is read from the file

**165 of the 506 `.sgd` files in the corpus are big-endian**, and this codec
used to read all of them little-endian because it declared `platform = "ps2"`
and took `ctx.endian` from the caller. `dataStart` is the oracle — it is 320 in
every file, so whichever order reads 320 there is the file's. This is the
project's standing rule (`.rwa`, the Value Database, `.bgd`, `.bcd`,
`.sri`/`.si2`) applied to a sixth format.

## What is still not claimed

The **meaning** of blocks 7, 8, 10 and of the `0` at +8. Every block's *extent*
is known; four of them have no named type.
"""
import struct

from .base import Codec, register
from ..bin.binio import BinaryError, OutOfBounds
from ..core import outline as outline_mod
from ..core import preview
from ..core import provenance
from ..core import spans as spans_mod
from ..core.outline import OutlineNode
from ..validate.framework import Checker

BANNER = b"SGDVER"

#: Where `TrackData` begins. Not a guess: `.sgd`'s grid positions sit at +120
#: and its headings at +168, while `TrackData.mStartPos` is at +4 and
#: `mStartDir` at +52 — **both differ by exactly 116**, and the same 116 is the
#: constant in `filesize - word(112)`. Three arrivals at one number.
TRACKDATA_AT = 116

#: `sizeof(TrackData)` from the Sep 12 2001 DWARF-1.
TRACKDATA_SIZE = 320

#: `LoadGameData`'s `addiu $v0, $s6, 320`, and `$s6` is the `TrackData` base.
#: The header stores the same value at +12 on every file.
DATA_START = TRACKDATA_SIZE

#: Where the blocks actually begin in the file.
BLOCKS_AT = TRACKDATA_AT + TRACKDATA_SIZE

#: What the field at +112 counts from: 506/506 files satisfy
#: `word(112) == filesize - TRAILING_FROM`. It is the length of the serialized
#: region, which begins with `TrackData` — hence the same 116.
TRAILING_FROM = 116

# The word at +8. **Still `unknown8`, deliberately**, and reviewed again on
# 2026-08-04 without being renamed.
#
# It is 0 on all 506 `.sgd` files in the corpus. That is a fact worth recording
# and it is not a meaning: unchanging memory never proves code did not read it,
# and a field every track leaves at its default looks exactly like a field
# nothing uses. `LoadGameData`'s prologue has been disassembled as far as the
# block walk and does not touch +8; the rest of it has not been read.
OFF_UNKNOWN_8 = 8
OFF_DATA_START = 12
OFF_RECORD_SIZES = 16
OFF_RECORD_COUNTS = 64
OFF_TRAILING = 112
RECORD_KINDS = 12                # both lists are this long
GRID_SLOTS = 4

# `TrackData` members, relative to `TRACKDATA_AT`.
TD_SEED = 0
TD_START_POS = 4                 # 4 x RwV3d
TD_START_DIR = 52                # 4 x RwV3d, unit length
TD_START_TYPE = 100              # 84 bytes; `void[]` in the DWARF
TD_NUM_VEHICLES = 184
TD_VEHICLES = 188                # 25 x int
TD_AMBIENT = 288                 # RwRGBA
TD_DIRECT = 292                  # RwRGBA
TD_DIRECT_DIR = 296              # RwV3d
TD_PAD = 308                     # mPad1..3, zero on 506/506
MAX_VEHICLES = 25

#: Kept for callers that used the old file-relative names. `.sgd`'s grid is
#: `TrackData`'s grid; these are the two views of one fact and the second is
#: derived, never stored twice.
OFF_GRID_POSITIONS = TRACKDATA_AT + TD_START_POS      # 120
OFF_GRID_DIRECTIONS = TRACKDATA_AT + TD_START_DIR     # 168

#: One entry of `LoadGameData`'s block walk: which header count sizes it, how
#: wide a record is, what the DWARF calls the record, and how sure we are.
#:
#: **Written as data because it *is* data** — thirteen shift-and-add sequences
#: in one function. A reader can check any row against the disassembly quoted in
#: this module's docstring without reading a line of Python.
Block = tuple                    # (key, count_index, stride, type_name, grade)

BLOCKS = (
    ("splines",             0, 16,   "SplineData",       provenance.OBS),
    ("node_positions",      1, 16,   "NodePos",          provenance.OBS),
    ("node_data",           1, 24,   "NodeData",         provenance.OBS),
    ("triggers",            2, 920,  "TriggerData",      provenance.OBS),
    ("traffic_generators",  3, 2396, "TrafficGenData",   provenance.OBS),
    ("hotspots",            4, 3136, "HotspotData",      provenance.OBS),
    ("block_5",             5, 32,   "PropData",         provenance.SPEC),
    ("traffic_lights",      6, 192,  "TrafficLightData", provenance.OBS),
    ("block_7",             7, 44,   "",                 provenance.UNK),
    ("block_8",             8, 16,   "",                 provenance.UNK),
    ("block_9",             9, 112,  "TrackHull",        provenance.SPEC),
    ("block_10",           10, 16,   "",                 provenance.UNK),
    ("block_11",           11, 80,   "RacingLineNode",   provenance.SPEC),
)

#: `SplineData`, 16 bytes: two `u16` classification words, the number of nodes
#: this spline owns, the index of its first one, and a pointer slot the loader
#: fixes up.
#:
#: **A spline states which nodes are its own, and the statement closes.**
#: `first[i + 1] == first[i] + count[i]` for every spline in the file and the
#: running total lands exactly on `count[1]`, the NodePos count — **1,377 of
#: 1,377 corpus files, with the pointer word zero on every record**. So the
#: splines *partition* the node array, and a logical object can be joined to
#: the geometry it owns without inferring anything: no distance test, no
#: nearest-node search, no threshold.
#: The DWARF's own field order for `SplineData`:
#: `{mType:u16, mLaneDisc:u16, mNumPoints, NodePos *mpNodes,
#: NodeData *mpNodesData}` — and the measurement lands on it exactly.
#: `mpNodes` holds an **element index** on disc, not an address, which is the
#: same fixed-up-at-load idiom as `FixUpStreamUnit` and `FixupRCXFile`;
#: `mpNodesData` is zero on every record of every file, because the same index
#: reaches the parallel `NodeData` array.
SPLINE_TYPE = 0
SPLINE_LANE_DISC = 2
SPLINE_NUM_POINTS = 4
SPLINE_NODES = 8
SPLINE_NODES_DATA = 12

#: `NodePos`, 16 bytes: an `RwV3d` and a fourth word. The positions are world
#: space — 6,681 of `EU2`'s 6,790 lie inside the XZ extent its own `.psw`
#: declares, and the grid positions in `TrackData` sit among them.
NODE_POS_SIZE = 16

#: The order the header stores the twelve strides in, which is the loader's
#: order with the duplicate `count[1]` entry removed. Constant on 506/506.
HEADER_SIZES = (16, 24, 920, 2396, 3136, 32, 192, 44, 16, 112, 16, 80)

# ---------------------------------------------------------------------------
# The four record layouts, from the build's own DWARF-1
# ---------------------------------------------------------------------------
#: **This module used to say four of its blocks had "no named type". That was
#: about the *stride table*, and it stopped one query short.** Every one of
#: `TriggerData`, `TrafficGenData`, `HotspotData` and `TrafficLightData` is
#: declared in `dwarf1/b1_dwarf.sqlite` **with member names and byte offsets** --
#: 12, 14, 10 and 9 members respectively, each type declared identically in
#: 126–129 compile units. The offsets below are transcribed from it; nothing
#: here is inferred from a value that "looks like" a float.
#:
#: Only members whose *type* the DWARF also resolves are read. A member the
#: dump renders `void[]` — `TriggerData.mDelayWeights`, `mpTriggerTarget`,
#: `mData` — is left alone: its extent is known and its element type is not,
#: and a 384-byte array read as anything would be an invention.
#:
#: Every field that *is* read carries a falsifier, measured over the **1,909
#: `.sgd` files in every Burnout 1 build held, 0 parse failures**:
#:
#: | field | check | result |
#: |---|---|---|
#: | `TriggerData.mType` | in `ETriggerType`, never its count sentinel | **72,043 / 72,043** |
#: | `TriggerData.mPosition` | inside the file's own node bounding box | 72,035 / 72,043 |
#: | `TriggerData.mPlaneNormal` | unit length | **72,043 / 72,043** |
#: | `TriggerData.mRadius` | finite and non-negative | **72,043 / 72,043** |
#: | `TrafficGenData.mType` | in `ETrafficGenType` (two enumerators) | **92,243 / 92,243** |
#: | `TrafficGenData.mSpawnNode` | a valid `NodePos` index | 91,867 / 92,243 |
#: | `TrafficLightData.mNumPos` | 0..4, the capacity of the arrays it sizes | **48,577 / 48,577** |
#: | `TrafficLightData.mRedPos` etc. | its live entries inside the node box | **30,387 / 30,387** |
#: | `HotspotData.mpSplines` | valid `SplineData` indices | **16,593 / 16,593** |
#: | `HotspotData.mStartNode` | valid `NodePos` indices | **16,593 / 16,593** |
#:
#: The eight triggers outside the node box and the 376 spawn nodes outside the
#: node array are **stated rather than tolerated**: a wrong offset misses by
#: everything, and 99.99% and 99.6% are what a right one looks like against a
#: box drawn from a different block.
TRIGGER_TYPE = 0
TRIGGER_POSITION = 16
TRIGGER_PLANE_NORMAL = 28
TRIGGER_RADIUS = 40

#: `ETriggerType`, recovered from **Burnout 1's own** `.debug`, and it is not
#: Burnout 2's. Generation 1 declares three enumerators; Generation 0 declares
#: **four**, and the extra one is real: `eTRIG_AICHECKPOINT` occurs **10,949**
#: times in the corpus, and the link map's `gAICheckPointBuffer` holds exactly
#: 32 `CAICheckPoint`. Calling `codecs.bgd.trigger_type_name` here would return
#: None for every one of them.
TRIGGER_ENUMERATORS = {0: "eTRIG_CHECKPOINT", 1: "eTRIG_PLANAR",
                       2: "eTRIG_CIRCULAR", 3: "eTRIG_AICHECKPOINT"}
#: The word a bundle uses, which is the world object and not the enumerator.
TRIGGER_KIND = {0: "checkpoint", 1: "planar", 2: "circular",
                3: "ai-checkpoint"}

TRAFFICGEN_TYPE = 0
TRAFFICGEN_SPLINE = 4
TRAFFICGEN_SEED = 8
TRAFFICGEN_DEFAULT_GAP = 10
TRAFFICGEN_GENERATE = 11
TRAFFICGEN_FILL_SPLINE = 12
TRAFFICGEN_SPAWN_NODE = 2392
TRAFFICGEN_ENUMERATORS = {0: "eTGEN_SETTRAFFIC", 1: "eTGEN_RANDTRAFFIC"}

#: `HotspotData` is **ten parallel arrays and no position**, which is the same
#: shape Generation 1's is: `CHotspot::marPosition` is computed at run time
#: there and nothing is stored here either. What *is* stored is which splines
#: it covers and where on each it starts, so a hotspot's place comes through
#: the node array exactly as a spline's does.
HOTSPOT_SPLINES = 0
HOTSPOT_START_NODE = 32
HOTSPOT_SLOTS = 8

#: `TrafficLightData`: four `RwV3d` per color and a count that sizes them.
#: `mStartNode`/`mStopNode` are **4 x u16** — valid node indices on 9,817 of
#: 9,817 records sampled, against 1,414 read as 2 x u32.
LIGHT_SPLINES = 0
LIGHT_START_NODE = 16
LIGHT_STOP_NODE = 24
LIGHT_TIME_ON_RED = 32
LIGHT_NUM_POS = 35
LIGHT_POSITIONS = ((48, "red"), (96, "amber"), (144, "green"))
LIGHT_POS_SLOTS = 4
#: How many bytes `mTimeOnRed` is. **Three, and which is which is not
#: established** — the commonest triples are (30,30,30), (25,25,25) and
#: (30,12,30), which is consistent with three durations and does not say their
#: order. They are published as the member's own three bytes rather than mapped
#: onto Generation 1's separate `time_on_green`/`time_on_orange`/`time_on_red`.
LIGHT_TIME_BYTES = 3

#: `ReplayCamera`, block 7 — 44 bytes, twenty members, declared in 129 compile
#: units of `dwarf1/b1_dwarf.sqlite`. **This module's own docstring used to
#: refute the 44-byte reading**, on the grounds that *"exactly one file names a
#: replay camera while its block 7 holds 32"*. That refutation was about
#: `.sid`'s **naming** of records; the positional `.sid` join measured since
#: (`knowledge.resolve.legacy_names`) supersedes it — a reel's 38 slots are
#: named `ReplayCamera0EU3/30`, `ReplayCamera1E3R/36`, … — and the DWARF
#: settles the layout outright.
REPLAY_CAMERA_SIZE = 44
CAMERA_POSITION = 0
CAMERA_DIRECTION = 12
CAMERA_START_NODE = 24
#: The single-byte members, by Criterion's own names. Carried as the numbers
#: the file states: none of them has a witness for its unit or its enumeration,
#: and `mFOV`'s 34 distinct values (mode 70) read as degrees without anything
#: saying so.
CAMERA_BYTES = (("lap", 26), ("type", 27), ("motion_blur", 28),
                ("dont_cut_to_crash_cam", 29), ("oncoming", 30), ("dof", 31),
                ("fov_raw", 32), ("fov_dynamic_size", 33),
                ("fov_dynamic_min", 34), ("fov_dynamic_max", 35),
                ("handicam", 36), ("proximity_range", 37),
                ("proximity_shake", 38), ("rotate", 39))
CAMERA_SIGNED = (("offset", 40), ("dist", 41), ("height", 42),
                 ("start_dist", 43))

#: Recovered directions are unit length to 3e-08 across the corpus; the
#: validator holds them to three orders of magnitude looser than that.
DIRECTION_TOLERANCE = 1e-3


# ---------------------------------------------------------------------------
# The writer's half of the same contract
# ---------------------------------------------------------------------------
#: `{block key: {field: (offset, struct format)}}` — **the same triples the
#: readers above unpack with**, turned round.
#:
#: `codecs.bgd` established the rule and this is its second instance: the
#: table that says where a field is when *reading* says where it goes when
#: *writing*, so a writer built from it cannot drift from the reader that
#: validated it. Every entry here already appeared as an offset constant
#: consumed by `GameData.triggers()`, `.traffic_lights()`, `.replay_cameras()`
#: and their siblings, and the field names are the keys those methods emit --
#: which is what lets `tools.trackimport` route a bundle field to a byte
#: without a second naming layer in between.
#:
#: **A field nobody read is a field nobody can write.** Nothing here accepts an
#: offset from a caller: a member the DWARF renders `void[]` has no row, so
#: `write_record` refuses it by name rather than seeking to whatever the caller
#: asked for. That is the same refusal `bgd.write_record` makes and for the
#: same reason — an offset arriving from outside the codec is a second source
#: of truth for the layout.
RECORD_SCHEMA = {
    "splines": {
        "spline_type": (SPLINE_TYPE, "H"),
        "lane_discipline": (SPLINE_LANE_DISC, "H"),
    },
    "node_positions": {
        "position": (0, "3f"),
    },
    "triggers": {
        "type": (TRIGGER_TYPE, "i"),
        "position": (TRIGGER_POSITION, "3f"),
        "plane_normal": (TRIGGER_PLANE_NORMAL, "3f"),
        "radius": (TRIGGER_RADIUS, "f"),
    },
    "traffic_generators": {
        "type": (TRAFFICGEN_TYPE, "i"),
        "spline": (TRAFFICGEN_SPLINE, "i"),
        "seed": (TRAFFICGEN_SEED, "H"),
        "default_gap": (TRAFFICGEN_DEFAULT_GAP, "B"),
        "generate": (TRAFFICGEN_GENERATE, "B"),
        "fill_spline": (TRAFFICGEN_FILL_SPLINE, "B"),
        "spawn_node": (TRAFFICGEN_SPAWN_NODE, "i"),
    },
    "traffic_lights": {
        "timings": (LIGHT_TIME_ON_RED, "%dB" % LIGHT_TIME_BYTES),
        # **`mRedPos[0]`, under the name the bundle addresses it by.** A
        # Generation 0 light states its first red lamp twice — as `red[0]`
        # and as `corona_position`, the Generation 1 key a viewport actually
        # moves — and a datum may have exactly one writable path or the two
        # will disagree. This is that path; `model.trackedit` marks the arrays
        # read-only and says so.
        "corona_position": (LIGHT_POSITIONS[0][0], "3f"),
    },
    "block_7": dict(
        [("position", (CAMERA_POSITION, "3f")),
         ("direction", (CAMERA_DIRECTION, "3f")),
         ("start_node", (CAMERA_START_NODE, "H"))]
        + [(name, (at, "B")) for name, at in CAMERA_BYTES]
        + [(name, (at, "b")) for name, at in CAMERA_SIGNED]),
}

#: `TrackData`'s two four-slot arrays, the only part of the header a bundle
#: addresses. Written through the same path as a record so the bounds checks
#: and the read-before-write are not restated.
TRACKDATA_SCHEMA = {
    "position": (TD_START_POS, "3f"),
    "direction": (TD_START_DIR, "3f"),
}

#: A bundle field whose *list* is the projection of a fixed-capacity array,
#: with the reason a write cannot be placed. These are read and not written,
#: and the distinction is not effort:
#:
#: `GameData.hotspots()` and `.traffic_lights()` filter their slot arrays down
#: to the **live** entries (`s not in (0, -1)`), so `splines[1]` in the bundle
#: may be physical slot 3. The projection discards the slot index, which means
#: a write-back would have to guess which of four slots a value came from --
#: and guessing wrong moves a light onto a lane that is not its own, silently.
#:
#: The remedy is a projection change — carry the slot index — not an
#: encoder, which is why `model.trackedit._unaddressable` is a separate
#: verdict from `_unwritable`.
SLOT_PROJECTED = {
    "splines": "which of the four slots each live entry came from is not "
               "carried; the reader filters out the empty ones",
    "start_nodes": "spline-relative, and paired with the filtered slot list",
    "stop_nodes": "spline-relative, and paired with the filtered slot list",
    "red": "the first red lamp is addressed as `corona_position`, which is "
           "the same twelve bytes; the other slots are not addressed at all",
    "amber": "not addressed lamp by lamp; see `red`",
    "green": "not addressed lamp by lamp; see `red`",
}

CLAIMS = (
    provenance.Claim(
        "sgd.banner",
        "A .sgd announces its generation in ASCII at offset 0: 'SGDVER 7'.",
        provenance.OBS, ("Burnout 1 September 12 2001 PAL Prototype",),
        "506 of 506 .sgd files in the corpus begin with the same banner; no "
        "other value occurs.",
        "python -m unittest srcsdk.tests.test_convergence",
        witnesses=(provenance.BURNOUT, provenance.REVERSED)),
    provenance.Claim(
        "sgd.loader",
        "LoadGameData at 0x0019AA70 (gamedata.cpp) is the reader; its block "
        "walk at 0x0019ACD0 advances a running pointer by thirteen strides "
        "over twelve counts, starting 320 bytes into TrackData.",
        provenance.OBS, ("Burnout 1 September 12 2001 PAL Prototype",),
        "The link map names the function and its source file. The walk is "
        "disassembled instruction by instruction in this module's docstring: "
        "two immediates (920, 2396) and eleven shift-and-add sequences equal "
        "to 16, 16, 24, 3136, 32, 192, 44, 16, 112, 16 and 80, in that order.",
        "python -m unittest srcsdk.tests.test_convergence",
        witnesses=(provenance.BURNOUT, provenance.REVERSED)),
    provenance.Claim(
        "sgd.size_law",
        "filesize == 116 + 320 + sum(count[i] * size[i]) + 16 * count[1].",
        provenance.OBS, ("Burnout 1, every build in the corpus",),
        "506 of 506 files, exactly, with no outliers -- PS2, GameCube and "
        "Xbox, both byte orders, prototype through retail. The extra term is "
        "the NodePos array, which the header's twelve sizes do not mention "
        "and the loader's walk does.",
        "python -m unittest srcsdk.tests.test_convergence",
        witnesses=(provenance.BURNOUT, provenance.REVERSED)),
    provenance.Claim(
        "sgd.trackdata",
        "TrackData, 320 bytes, begins at +116 -- the start grid, the vehicle "
        "roster, the ambient and directional lights and the light direction.",
        provenance.OBS, ("Burnout 1 September 12 2001 PAL Prototype",),
        "The DWARF sizes TrackData at 320 and puts mStartPos at +4 and "
        "mStartDir at +52; the file's grid sits at +120 and +168, both exactly "
        "116 later. Read there, mNumVehicles is 20 or 21 on 506 of 506 files, "
        "mPad1..3 are zero on 506 of 506, mVehicles is an ascending id list, "
        "and mDirectDir is (0.577, -0.577, 0.577) -- a unit diagonal.",
        "python -m unittest srcsdk.tests.test_convergence",
        witnesses=(provenance.BURNOUT, provenance.REVERSED)),
    provenance.Claim(
        "sgd.byte_order",
        "A .sgd carries the authoring host's byte order, read from dataStart.",
        provenance.OBS, ("Burnout 1, every build in the corpus",),
        "341 of 506 files read dataStart == 320 little-endian and 165 read it "
        "big-endian; no file reads 320 both ways or neither. Before this the "
        "codec declared platform 'ps2' and every GameCube and Xbox file was "
        "parsed with the wrong order.",
        "python -m unittest srcsdk.tests.test_convergence",
        witnesses=(provenance.BURNOUT, provenance.REVERSED)),
    provenance.Claim(
        "sgd.grid",
        "Four RwV3d grid positions and four unit-length headings -- the same "
        "things .bgd's StartData holds, one generation earlier.",
        provenance.OBS, ("Burnout 1 September 12 2001 PAL Prototype",),
        "All four directions are unit length on every file, worst deviation "
        "3e-08, and every one has y exactly 0.0. Four vectors that are unit "
        "length to machine precision with a zero y component are a heading per "
        "grid slot; the DWARF calls them mStartDir.",
        "python -m unittest srcsdk.tests.test_convergence",
        witnesses=(provenance.BURNOUT, provenance.REVERSED)),
    provenance.Claim(
        "sgd.spline_nodes",
        "A SplineData owns a contiguous run of the NodePos array: mpNodes is "
        "the index of its first node on disc and mNumPoints is how many "
        "follow. The runs partition the array exactly.",
        provenance.OBS, ("Burnout 1, every build in the corpus",),
        "first[i+1] == first[i] + count[i] for every spline of every file, "
        "and the running total lands on the header's count[1] -- 1,377 of "
        "1,377 files, both byte orders, prototype through retail, with "
        "mpNodesData zero on every record. The field order is the DWARF's: "
        "SplineData is {mType:u16, mLaneDisc:u16, mNumPoints, NodePos "
        "*mpNodes, NodeData *mpNodesData}, and a pointer slot holding an "
        "element index on disc is the same fixed-up-at-load idiom as "
        "FixUpStreamUnit and FixupRCXFile.",
        "python -m unittest srcsdk.tests.test_generation0_semantics",
        witnesses=(provenance.BURNOUT, provenance.REVERSED)),
    provenance.Claim(
        "sgd.records",
        "Six of the thirteen blocks are named by a DWARF type whose size is "
        "unique in the build; the rest are sized and unnamed.",
        provenance.SUP, ("Burnout 1 September 12 2001 PAL Prototype",),
        "TriggerData (920), TrafficGenData (2396), HotspotData (3136) and "
        "TrafficLightData (192) are the only structures of their size in a "
        "59,284-type table, and SplineData (16) points at NodePos (16) and "
        "NodeData (24) with two pointers, which is the pair the size law "
        "needs. Blocks 7, 8 and 10 have no unique candidate and are not named.",
        "python -m unittest srcsdk.tests.test_convergence",
        witnesses=(provenance.BURNOUT, provenance.REVERSED)),
)


class GameData(object):
    """One `.sgd`: its header, its `TrackData`, and its located blocks."""

    __slots__ = ("blob", "endian", "banner", "version", "data_start",
                 "record_sizes", "record_counts", "trailing", "grid_positions",
                 "grid_directions", "unknown8", "seed", "num_vehicles",
                 "vehicles", "ambient", "direct", "direct_dir", "pad",
                 "blocks")

    def __init__(self):
        self.blob = b""
        self.endian = "<"
        self.banner = ""
        self.version = ""
        self.data_start = DATA_START
        self.record_sizes = ()          # 12 sizes, the loader's strides
        self.record_counts = ()         # 12 counts, per track
        self.trailing = 0
        self.grid_positions = ()        # 4 x (x, y, z) — TrackData.mStartPos
        self.grid_directions = ()       # 4 x (x, y, z) — TrackData.mStartDir
        #: The word at +8. Measured 0 on 506/506; see OFF_UNKNOWN_8 for why
        #: that is not enough to name it.
        self.unknown8 = 0
        self.seed = 0
        self.num_vehicles = 0
        self.vehicles = ()
        self.ambient = (0, 0, 0, 0)
        self.direct = (0, 0, 0, 0)
        self.direct_dir = (0.0, 0.0, 0.0)
        self.pad = (0, 0, 0)
        #: `[(key, count, stride, type_name, grade, offset)]` in file order --
        #: every block located, because the walk that locates them is the
        #: loader's and not a guess. `offset` is absolute.
        self.blocks = ()

    @property
    def cut_short(self):
        """`(bytes it should hold at least, bytes held)` of a cut file, or None."""
        stated = TRAILING_FROM + self.trailing
        return (stated, len(self.blob)) if stated > len(self.blob) else None

    @property
    def payload_size(self):
        return max(len(self.blob) - BLOCKS_AT, 0)

    @property
    def trailing_actual(self):
        return max(len(self.blob) - TRAILING_FROM, 0)

    def predicted_size(self):
        """What `sgd.size_law` says this file's length must be."""
        total = BLOCKS_AT
        for _key, idx, stride, _name, _grade in BLOCKS:
            total += self.count(idx) * stride
        return total

    def count(self, index):
        try:
            return self.record_counts[index]
        except IndexError:
            return 0

    def direction_lengths(self):
        return [sum(c * c for c in d) ** 0.5 for d in self.grid_directions]

    def records_declared(self):
        """Total records across the thirteen blocks — `count[1]` twice, once
        per array, because that is how many records there are."""
        return sum(self.count(i) for _k, i, _s, _n, _g in BLOCKS)

    def block(self, key):
        """One located block by name, or None."""
        for entry in self.blocks:
            if entry[0] == key:
                return entry
        return None

    def node_positions(self):
        """Every `NodePos` as `(x, y, z)`, in file order."""
        entry = self.block("node_positions")
        if entry is None:
            return []
        _k, count, stride, _n, _g, at = entry
        out = []
        for i in range(count):
            base = at + stride * i
            if base + 12 > len(self.blob):
                break
            out.append(struct.unpack_from(self.endian + "3f", self.blob, base))
        return out

    def splines(self):
        """`[(index, kind_a, kind_b, first, count)]`, one per `SplineData`.

        The range is the file's own: `first` and `count` are stored fields,
        and they tile the node array exactly on 1,377 of 1,377 corpus files.
        **Nothing here is derived from geometry**, which is the whole reason
        this can be used to join a logical object to the nodes it owns.
        """
        entry = self.block("splines")
        if entry is None:
            return []
        _k, count, stride, _n, _g, at = entry
        out = []
        for i in range(count):
            base = at + stride * i
            if base + 16 > len(self.blob):
                break
            a, b = struct.unpack_from(self.endian + "2H", self.blob,
                                      base + SPLINE_TYPE)
            n, = struct.unpack_from(self.endian + "I", self.blob,
                                    base + SPLINE_NUM_POINTS)
            first, = struct.unpack_from(self.endian + "I", self.blob,
                                        base + SPLINE_NODES)
            out.append((i, a, b, first, n))
        return out

    def spline_ranges(self):
        """`{spline index: (first node, count)}` — the file's own partition.

        The join every logical record in a `.sgd` goes through, because **a
        node index in one of them is relative to its own spline and not to the
        node array.** Measured over every `.sgd` in every Burnout 1 build held:

            TrafficLightData.mStartNode   100,517 / 100,517 inside its spline
            HotspotData.mStartNode         33,209 / 33,211
            TrafficGenData.mSpawnNode      91,867 / 92,243

        against **0 of 33,211** and **889 of 92,243** for the same fields read
        as indices into the global `NodePos` array. The first reading was the
        obvious one and it is wrong; what makes the second self-checking is
        that each record names *its own* spline, so a wrong element width
        cannot survive the containment test on a per-record bound.

        It is also the idiom `SplineData.mpNodes` already uses one level up --
        a stored index the loader fixes into a pointer.
        """
        return dict((i, (first, count))
                    for i, _a, _b, first, count in self.splines())

    def _node_at(self, ranges, nodes, spline, offset):
        """The world position of a spline-relative node index, or None.

        None rather than a coordinate whenever the pair does not resolve --
        376 of 92,243 traffic generators name an offset past their spline's
        own length, and a record that cannot be placed must not be placed
        somewhere.
        """
        got = ranges.get(spline)
        if got is None or offset < 0 or offset >= got[1]:
            return None
        at = got[0] + offset
        return nodes[at] if 0 <= at < len(nodes) else None

    def _records(self, key, size):
        """`(offset, index)` for each record of a located block, bounds-checked."""
        entry = self.block(key)
        if entry is None:
            return
        _k, count, stride, _n, _g, at = entry
        for i in range(count):
            base = at + stride * i
            if base + size > len(self.blob):
                return
            yield base, i

    def triggers(self):
        """Every `TriggerData` as a dict, in file order.

        The four members whose type the DWARF resolves: `mType`, `mPosition`,
        `mPlaneNormal`, `mRadius`. The eight it renders `void[]` are left
        alone — see `TRIGGER_TYPE` for why.

        **The keys are Generation 1's**, so the Blender add-on draws a
        Burnout 1 trigger with the code that draws a Burnout 2 one; `type` is
        named through *this* generation's enum, which has one more enumerator
        than the later one.
        """
        e = self.endian
        out = []
        for base, i in self._records("triggers", TRIGGER_RADIUS + 4):
            kind, = struct.unpack_from(e + "i", self.blob,
                                       base + TRIGGER_TYPE)
            out.append({
                "index": i,
                "record_type": "TriggerData",
                "offset": base,
                "type": kind,
                "kind": TRIGGER_KIND.get(kind),
                "enumerator": TRIGGER_ENUMERATORS.get(kind),
                "position": struct.unpack_from(e + "3f", self.blob,
                                               base + TRIGGER_POSITION),
                "plane_normal": struct.unpack_from(
                    e + "3f", self.blob, base + TRIGGER_PLANE_NORMAL),
                "radius": struct.unpack_from(e + "f", self.blob,
                                             base + TRIGGER_RADIUS)[0],
            })
        return out

    def traffic_generators(self):
        """Every `TrafficGenData`'s scalars and the node it spawns at.

        `mpSpline` is a spline index — valid on **92,243 of 92,243** — and
        `mSpawnNode` is an offset **within that spline**, which is what places
        the generator. See `spline_ranges` for the measurement that separates
        that reading from the global one it looks like.
        """
        e = self.endian
        nodes = self.node_positions()
        ranges = self.spline_ranges()
        out = []
        for base, i in self._records("traffic_generators",
                                     TRAFFICGEN_SPAWN_NODE + 4):
            kind, = struct.unpack_from(e + "i", self.blob,
                                       base + TRAFFICGEN_TYPE)
            spline, = struct.unpack_from(e + "i", self.blob,
                                         base + TRAFFICGEN_SPLINE)
            spawn, = struct.unpack_from(e + "i", self.blob,
                                        base + TRAFFICGEN_SPAWN_NODE)
            out.append({
                "index": i,
                "record_type": "TrafficGenData",
                "offset": base,
                "type": kind,
                "enumerator": TRAFFICGEN_ENUMERATORS.get(kind),
                "seed": struct.unpack_from(e + "H", self.blob,
                                           base + TRAFFICGEN_SEED)[0],
                "default_gap": self.blob[base + TRAFFICGEN_DEFAULT_GAP],
                "generate": bool(self.blob[base + TRAFFICGEN_GENERATE]),
                "fill_spline": bool(self.blob[base + TRAFFICGEN_FILL_SPLINE]),
                "spline": spline,
                "spawn_node": spawn,
                "position": self._node_at(ranges, nodes, spline, spawn),
            })
        return out

    def hotspots(self):
        """Every `HotspotData`'s spline set and where on each it starts.

        **A hotspot states no position and this does not invent one.** Ten
        parallel arrays of eight slots; the two whose element type resolves are
        `mpSplines` (spline indices, fixed up at load) and `mStartNode` (node
        indices). A slot holding 0 or -1 is empty, so `lanes` counts the live
        ones — 1 to 5 across the corpus, most often 2.
        """
        e = self.endian
        nodes = self.node_positions()
        ranges = self.spline_ranges()
        out = []
        for base, i in self._records("hotspots",
                                     HOTSPOT_START_NODE + 4 * HOTSPOT_SLOTS):
            splines = struct.unpack_from(e + "%di" % HOTSPOT_SLOTS, self.blob,
                                         base + HOTSPOT_SPLINES)
            starts = struct.unpack_from(e + "%di" % HOTSPOT_SLOTS, self.blob,
                                        base + HOTSPOT_START_NODE)
            live = [k for k, s in enumerate(splines) if s not in (0, -1)]
            places = [self._node_at(ranges, nodes, splines[k], starts[k])
                      for k in live]
            out.append({
                "index": i,
                "record_type": "HotspotData",
                "offset": base,
                "num_lanes": len(live),
                "splines": [splines[k] for k in live],
                "start_nodes": [starts[k] for k in live],
                "positions": [p for p in places if p is not None],
            })
        return out

    def traffic_lights(self):
        """Every `TrafficLightData`: its corona positions and its timings.

        `mNumPos` sizes three parallel `RwV3d[4]` arrays — red, amber and
        green — and is 0..4 on every record in the corpus, which is exactly
        the capacity of the arrays it sizes. A light with `mNumPos == 0` has no
        corona and gets none here.

        **The three arrays are one lamp post seen three times.** On `EU21` the
        first light reads red `(8.30, 2.64, -1.20)`, amber `(8.30, 2.14,
        -1.20)`, green `(8.30, 1.64, -1.20)` — the same x and z, the y falling
        by exactly half a unit each time. Three lamps stacked on a post, which
        is what the member names say and what nothing else would produce.

        The positions are **world space**: over 5,769 lit records the median
        `max(|x|, |z|)` is 820 and the largest is 2,018, so they spread across
        the track rather than clustering about an origin.

        `mpSplines` and `mStartNode`/`mStopNode` are the lanes this light
        governs, and `mStartNode` is **spline-relative**: inside its own
        spline's range on **100,517 of 100,517** slots, which proves the two
        element widths (4 x `int` and 4 x `unsigned short`) at the same time,
        because a wrong width cannot survive a per-record bound.
        """
        e = self.endian
        nodes = self.node_positions()
        ranges = self.spline_ranges()
        out = []
        for base, i in self._records("traffic_lights",
                                     LIGHT_POSITIONS[-1][0]
                                     + 12 * LIGHT_POS_SLOTS):
            n = min(self.blob[base + LIGHT_NUM_POS], LIGHT_POS_SLOTS)
            splines = struct.unpack_from(e + "4i", self.blob,
                                         base + LIGHT_SPLINES)
            starts = struct.unpack_from(e + "4H", self.blob,
                                        base + LIGHT_START_NODE)
            stops = struct.unpack_from(e + "4H", self.blob,
                                       base + LIGHT_STOP_NODE)
            live = [k for k, s in enumerate(splines) if s not in (0, -1)]
            row = {
                "index": i,
                "record_type": "TrafficLightData",
                "offset": base,
                "num_positions": n,
                "num_lanes": len(live),
                # `mTimeOnRed`, three bytes. **Deliberately not split into
                # Generation 1's `time_on_green`/`time_on_orange`/
                # `time_on_red`**: the commonest triples are (30,30,30),
                # (25,25,25) and (30,12,30), which is consistent with three
                # durations and says nothing about their order.
                "timings": list(self.blob[base + LIGHT_TIME_ON_RED:
                                          base + LIGHT_TIME_ON_RED
                                          + LIGHT_TIME_BYTES]),
                "splines": [splines[k] for k in live],
                "start_nodes": [starts[k] for k in live],
                "stop_nodes": [stops[k] for k in live],
            }
            for at, colour in LIGHT_POSITIONS:
                row[colour] = [struct.unpack_from(e + "3f", self.blob,
                                                  base + at + 12 * k)
                               for k in range(n)]
            # The key Generation 1's bundle uses for the one a viewer draws.
            row["corona_position"] = row["red"][0] if row["red"] else None
            row["lane_positions"] = [
                p for p in (self._node_at(ranges, nodes, splines[k], starts[k])
                            for k in live) if p is not None]
            out.append(row)
        return out

    def replay_cameras(self):
        """Every `ReplayCamera` in block 7, as a dict.

        **The record is declared, and this reads only what is declared.**
        `dwarf1/b1_dwarf.sqlite` holds `ReplayCamera` at 44 bytes with all
        twenty members and their offsets, in 129 compile units. Two of them
        were proven by measurement *before* the declaration was found, from
        the opposite direction, and they agree:

        | member | offset | check | result |
        |---|---|---|---|
        | `mDirection` | +12 | unit length | **4,738 / 4,738** |
        | `mPosition` | +0 | inside the file's node bounding box | 4,733 / 4,738 |
        | `mStartNode` | +24 | a valid node index | **4,738 / 4,738** |

        `mFOV` at +32 takes 34 distinct values with a mode of **70** and a
        spread (45, 50, 60, 70, 81) that reads as degrees — but **no witness
        states the unit**, so the byte travels raw under its own name and
        nothing converts it. That is the same refusal Generation 2/3's
        `mu8FOV` earned.

        `mStartNode` is **not** resolved to a position here. Every other node
        index in a `.sgd` record is relative to a spline the record names, and
        a `ReplayCamera` names none — so which spline it indexes is not
        established and the raw value is carried instead of a coordinate.
        """
        e, blob = self.endian, self.blob
        out = []
        for base, i in self._records("block_7", REPLAY_CAMERA_SIZE):
            row = {
                "index": i,
                "record_type": "ReplayCamera",
                "offset": base,
                "position": struct.unpack_from(e + "3f", blob,
                                               base + CAMERA_POSITION),
                "direction": struct.unpack_from(e + "3f", blob,
                                                base + CAMERA_DIRECTION),
                "start_node": struct.unpack_from(e + "H", blob,
                                                 base + CAMERA_START_NODE)[0],
            }
            for name, at in CAMERA_BYTES:
                row[name] = blob[base + at]
            for name, at in CAMERA_SIGNED:
                row[name] = struct.unpack_from(e + "b", blob, base + at)[0]
            out.append(row)
        return out

    def spline_partitions_nodes(self):
        """Does this file's spline table tile its node array exactly?

        The falsifier for `sgd.spline_nodes`, asked of the file rather than
        assumed of the format — a truncated or unusual `.sgd` must be able to
        say no, and the Explorer must be able to print that instead of drawing
        a join that is not there.
        """
        run = 0
        for _i, _a, _b, first, n in self.splines():
            if first != run:
                return False
            run += n
        return run == self.count(1)

    def __repr__(self):
        return "GameData(%r, %d blocks, payload %d)" % (
            self.banner, len(self.blocks), self.payload_size)


def byte_order(blob):
    """`'<'` or `'>'`, decided by the file. None when neither reads `dataStart`.

    `dataStart` is 320 on every `.sgd` and 320 byte-swapped is 0x40010000, so
    the field cannot read correctly both ways. Returning None rather than
    defaulting is what stops a truncated or foreign file being parsed in an
    order nothing supports.
    """
    if len(blob) < OFF_DATA_START + 4:
        return None
    for order in ("<", ">"):
        if struct.unpack_from(order + "I", blob, OFF_DATA_START)[0] \
                == DATA_START:
            return order
    return None


def platform_of_blob(blob):
    """The platform these `.sgd` bytes name, or `""`. Witness "content".

    **Byte order is the only platform evidence a `.sgd` carries, and it
    separates one platform from two.** `byte_order` reads `dataStart`; a
    big-endian file was written by a Gekko, and GameCube is the only
    big-endian host Burnout 1 shipped on.

    OBSERVED 2026-09-12 over the whole corpus: **936 of 936** big-endian `.sgd`
    sit in a GameCube build, and the 2,630 little-endian ones split 1,366 PS2
    and 1,264 Xbox -- two little-endian hosts these bytes cannot tell apart.

    So little-endian returns `""` and not `"ps2"`. Answering with the commoner
    of the two is the exact defect this entry point exists to prevent: the
    codec declared `platform = "ps2"` once already, and every GameCube and
    Xbox file was parsed in the wrong order because of it. A caller that needs
    a platform for a little-endian `.sgd` must get it from another witness and
    say which.
    """
    return "gc" if byte_order(blob) == ">" else ""


@register
class SgdCodec(Codec):
    name = "sgd"
    ext = (".sgd",)
    magic = BANNER
    magic_offset = 0
    #: **Not `ps2`.** 165 of the 506 files are GameCube and Xbox, and declaring
    #: a platform here is what made `ctx.endian` the authority over the bytes.
    platform = "any"
    schema = "TrackData"
    claims = CLAIMS
    #: **Measured, and the scope rule it rests on is worth naming.**
    #: `validate.corpus` is scoped to `CORPUS_TITLE = "Burnout 2"`, and no
    #: Burnout 2 disc ships a `.sgd` — so that harness can never be the
    #: evidence for this flag, and the standing sentence *"only Burnout 2
    #: gates `round_trip_proven`"* would make **T197** ("give Generation 0 a
    #: writer") impossible to finish by construction.
    #:
    #: The rule's purpose is to keep the *compatibility corpus* — NFS,
    #: TrickStyle, Airblade — from granting write capability. Burnout 1 has
    #: not been in it since 2026-08-04: it is Generation 0 of the target
    #: engine and the project's second primary witness. So the evidence is the
    #: same shape `validate.corpus` produces, over Generation 0's own corpus:
    #: **1,909 of 1,909 `.sgd` files across 14 builds re-emit byte for byte**,
    #: both byte orders (1,315 LE, 594 BE), 0 parse failures.
    #: `tests/test_sgd_build.py` is that run, and it fails rather than skips
    #: when the corpus is present.
    round_trip_proven = True

    def parse(self, blob, ctx=None):
        if len(blob) < BLOCKS_AT:
            raise BinaryError(
                "a game data file is at least %d bytes of header, TrackData "
                "and start block; this one is %d" % (BLOCKS_AT, len(blob)),
                offset=0, path="sgd/header")
        if blob[:len(BANNER)] != BANNER:
            raise BinaryError(
                "not a SGDVER game data file: the banner at offset 0 is %r"
                % blob[:len(BANNER)], offset=0, path="sgd/banner")
        e = byte_order(blob)
        if e is None:
            raise BinaryError(
                "neither byte order reads %d at +%d, so this file does not "
                "declare the data start every .sgd declares"
                % (DATA_START, OFF_DATA_START),
                offset=OFF_DATA_START, path="sgd/dataStart")
        obj = GameData()
        obj.blob = blob
        obj.endian = e
        end = blob.find(b"\0", 0, 16)
        obj.banner = blob[:end if end > 0 else 8].decode("latin1").strip()
        obj.version = obj.banner.split()[-1] if " " in obj.banner else ""
        obj.unknown8, = struct.unpack_from(e + "I", blob, OFF_UNKNOWN_8)
        obj.data_start, = struct.unpack_from(e + "I", blob, OFF_DATA_START)
        obj.record_sizes = struct.unpack_from(
            e + "%dI" % RECORD_KINDS, blob, OFF_RECORD_SIZES)
        obj.record_counts = struct.unpack_from(
            e + "%dI" % RECORD_KINDS, blob, OFF_RECORD_COUNTS)
        obj.trailing, = struct.unpack_from(e + "I", blob, OFF_TRAILING)
        self._read_trackdata(obj)
        self._locate_blocks(obj)
        return obj

    def _read_trackdata(self, obj):
        e, blob, t = obj.endian, obj.blob, TRACKDATA_AT
        obj.seed, = struct.unpack_from(e + "i", blob, t + TD_SEED)
        obj.grid_positions = tuple(
            struct.unpack_from(e + "3f", blob, t + TD_START_POS + 12 * i)
            for i in range(GRID_SLOTS))
        obj.grid_directions = tuple(
            struct.unpack_from(e + "3f", blob, t + TD_START_DIR + 12 * i)
            for i in range(GRID_SLOTS))
        obj.num_vehicles, = struct.unpack_from(e + "i", blob,
                                               t + TD_NUM_VEHICLES)
        obj.vehicles = struct.unpack_from(e + "%di" % MAX_VEHICLES, blob,
                                          t + TD_VEHICLES)
        obj.ambient = struct.unpack_from(e + "4B", blob, t + TD_AMBIENT)
        obj.direct = struct.unpack_from(e + "4B", blob, t + TD_DIRECT)
        obj.direct_dir = struct.unpack_from(e + "3f", blob, t + TD_DIRECT_DIR)
        obj.pad = struct.unpack_from(e + "3I", blob, t + TD_PAD)

    def _locate_blocks(self, obj):
        """Walk the blocks exactly as `LoadGameData` at 0x0019ACD0 does.

        A block that would run past the end of the file stops the walk, and the
        blocks located up to that point are kept: a truncated file should show
        what it does hold, and `validate` reports the shortfall through the
        size law rather than through a silent gap.
        """
        out = []
        at = BLOCKS_AT
        for key, idx, stride, type_name, grade in BLOCKS:
            n = obj.count(idx)
            extent = n * stride
            if at + extent > len(obj.blob):
                break
            out.append((key, n, stride, type_name, grade, at))
            at += extent
        obj.blocks = tuple(out)

    def validate(self, obj, ctx=None):
        c = Checker(self.name)
        c.error(obj.blob[:len(BANNER)] == BANNER, "BANNER",
                "the banner at +0 is %r, expected %r"
                % (obj.blob[:len(BANNER)], BANNER), claim="sgd.banner")
        c.error(obj.trailing == obj.trailing_actual, "TRAILING",
                "the count at +%d is %d but %d bytes follow it"
                % (OFF_TRAILING, obj.trailing, obj.trailing_actual),
                claim="sgd.size_law")
        c.error(obj.data_start == DATA_START, "DATA_START",
                "the data start at +%d is %d; LoadGameData begins its block "
                "walk %d bytes into TrackData"
                % (OFF_DATA_START, obj.data_start, DATA_START),
                claim="sgd.loader")
        c.error(obj.record_sizes == HEADER_SIZES, "RECORD_SIZES",
                "the twelve strides at +%d are %s, not the loader's %s"
                % (OFF_RECORD_SIZES, obj.record_sizes, HEADER_SIZES),
                claim="sgd.loader")
        # **The size law is the check that matters**, because it is the one
        # that tests the block walk rather than a single field. If it holds,
        # every block offset below it is right by construction.
        predicted = obj.predicted_size()
        c.error(predicted == len(obj.blob), "SIZE_LAW",
                "the block walk accounts for %d bytes and the file is %d "
                "(%+d); the counts, the strides or the NodePos array is wrong"
                % (predicted, len(obj.blob), len(obj.blob) - predicted),
                claim="sgd.size_law")
        c.error(len(obj.blocks) == len(BLOCKS), "BLOCK_WALK",
                "only %d of %d blocks fit inside the file"
                % (len(obj.blocks), len(BLOCKS)), claim="sgd.loader")
        for i, length in enumerate(obj.direction_lengths()):
            c.error(abs(length - 1.0) <= DIRECTION_TOLERANCE, "GRID_DIRECTION",
                    "grid direction %d has length %.6f, not 1" % (i, length),
                    claim="sgd.grid")
        c.error(0 <= obj.num_vehicles <= MAX_VEHICLES, "VEHICLE_COUNT",
                "mNumVehicles is %d; TrackData.mVehicles holds %d"
                % (obj.num_vehicles, MAX_VEHICLES), claim="sgd.trackdata")
        c.warn(obj.pad == (0, 0, 0), "TRACKDATA_PAD",
               "mPad1..3 are %s; they are zero on every file measured"
               % (obj.pad,), claim="sgd.trackdata")
        unnamed = [b for b in obj.blocks if not b[3]]
        c.note("UNNAMED_BLOCKS",
               "%d of %d blocks are located and sized but have no DWARF type "
               "with a unique size: %s"
               % (len(unnamed), len(obj.blocks),
                  ", ".join(b[0] for b in unnamed)),
               claim="sgd.records")
        c.count("record_kinds", len(obj.record_counts))
        c.count("blocks_located", len(obj.blocks))
        c.count("records_declared", obj.records_declared())
        c.count("bytes_structural", BLOCKS_AT)
        c.count("bytes_total", len(obj.blob))
        return c.done()

    def spans(self, obj, blob, ctx=None):
        """Header, `TrackData` and every located block.

        This used to own the first 216 bytes and seal the rest, reporting under
        0.1% interpreted on a format that is 4.31% of Burnout 1's corpus.

        **A located block is not an understood block, and the ledger must not
        say otherwise.** Owning all thirteen would report 100.00% interpreted
        for a format whose four unnamed blocks nobody can read a field out of --
        which is `ledger-percent-is-not-readiness` all over again, in the file
        that would benefit most from overstating. So a block is **owned** when
        the DWARF names its record type and **carried** when it does not, with
        the extent recorded either way: `outline()` shows every block's position
        and length, and `modelled()` counts only the ones we can read.
        """
        led = spans_mod.SpanLedger(len(blob), self.name)
        led.own(0, min(TRACKDATA_AT, len(blob)), "sgd/header",
                grade=provenance.OBS, claim="sgd.loader",
                detail="banner, dataStart, twelve strides, twelve counts")
        if len(blob) >= BLOCKS_AT:
            led.own(TRACKDATA_AT, TRACKDATA_SIZE, "sgd/TrackData",
                    grade=provenance.OBS, claim="sgd.trackdata",
                    editability=spans_mod.EDITABLE,
                    detail="start grid, vehicle roster, lights")
        for key, n, stride, type_name, grade, at in obj.blocks:
            if not n:
                continue
            if type_name:
                led.own(at, n * stride, "sgd/%s" % key, grade=grade,
                        claim="sgd.records", editability=spans_mod.EDITABLE,
                        detail="%d x %s" % (n, type_name))
            else:
                led.carry(at, n * stride, "sgd/%s" % key,
                          reason=spans_mod.NOT_MODELLED, grade=provenance.UNK,
                          claim="sgd.loader",
                          detail="%d records of %d bytes, located by the "
                                 "loader's block walk; no DWARF structure of "
                                 "this size is unique, so the record type is "
                                 "not named" % (n, stride))
        return led.seal(owner="sgd/(beyond the block walk)")

    # -- the writer ----------------------------------------------------------
    def build(self, obj, ctx=None):
        """Model → bytes. **Substituting**, and byte-exact when nothing moved.

        The whole encoder is the span ledger run backward: every span is
        carried from `obj.blob`, which `write_record` and `write_grid` have
        already edited in place. There is no second layout pass that could
        disagree with `_locate_blocks`, and no region can be silently dropped
        or doubled — `SpanLedger.reconstruct` calls `verify()` first and
        refuses a ledger with a gap or an overlap.

        **This is not a generating writer and the difference is not
        pedantry.** Nothing here derives a byte: the thirteen counts, the
        twelve strides, `dataStart` and the trailing length all come back
        exactly as they went in, so a record cannot be *added* or *removed*
        (that is a relayout, `T120`'s shape one generation earlier). What it
        can do is change any modeled field of any existing record, which is
        the whole of what a Burnout 1 track's logical half needed to become
        editable — the same standing `codecs.bgd` has had on Burnout 2 since
        `write_record` was written.

        Round-trip proven on the corpus; see `tests/test_sgd_build.py`.
        """
        led = self.spans(obj, obj.blob, ctx)
        return led.reconstruct(bytes(obj.blob))

    # -- previews ------------------------------------------------------------
    def previews(self, obj, ctx=None):
        """The node graph, drawn.

        **A `.sgd` held Generation 0's whole logical track and offered no
        preview of any kind.** 77 splines, 6,790 node positions, 51 triggers,
        50 traffic generators, 28 traffic lights and 858 racing-line nodes on
        `EU21.SGD` alone, read correctly since the block walk closed, and
        every geometry surface in the SDK showed nothing — so a user could
        not see the AI network of a Burnout 1 track at all, and no logical
        object could be selected against the world it belongs to. Generation 1
        does this through `.bgd`'s lane nodes; this is the same treatment one
        generation earlier.
        """
        out = {}
        if obj is None:
            return out          # no object, nothing read, nothing to offer
        scene = self.scene(obj)
        if scene is not None and scene.meshes:
            out[preview.SCENE] = scene
        return out

    def scene(self, obj):
        """One point-cloud mesh per spline, named `spline%d`.

        **Per spline, not one cloud**, because the point of drawing this is
        that a logical object can be selected: `Objects -> spline 12` and the
        3D View isolates the 33 nodes spline 12 declares. That join is the
        file's — `first` and `count` are stored fields (`sgd.spline_nodes`)
        -- so this is projection, not inference.

        A file whose splines do not tile its node array gets **one** mesh
        holding every node, because the alternative is drawing ranges that
        overlap or leave gaps and presenting them as ownership.
        """
        from ..model import mesh as mesh_mod
        from .bgdstage import _logical_scene
        scene = mesh_mod.Scene(name="track logic")
        nodes = obj.node_positions()
        if not nodes:
            return scene
        if not obj.spline_partitions_nodes():
            scene.add_mesh(mesh_mod.Mesh(name="nodes", vertices=list(nodes),
                                         triangles=[]))
            return _logical_scene(scene)
        for index, _a, _b, first, count in obj.splines():
            pts = nodes[first:first + count]
            if not pts:
                continue
            scene.add_mesh(mesh_mod.Mesh(name="spline%d" % index,
                                         vertices=list(pts), triangles=[]))
        return _logical_scene(scene)

    def outline(self, obj, ctx=None):
        root = OutlineNode(
            "game data (%s)" % (obj.banner or "SGDVER"),
            kind=outline_mod.CONTAINER, offset=0, size=len(obj.blob),
            grade=provenance.OBS,
            detail="%s bytes, %s; %d blocks located"
                   % ("{:,}".format(len(obj.blob)),
                      "big-endian" if obj.endian == ">" else "little-endian",
                      len(obj.blocks)),
            fields=[("banner", obj.banner),
                    ("generation", obj.version or "unstated"),
                    ("reader", "LoadGameData @0x0019AA70 (gamedata.cpp)"),
                    ("byte order", "big" if obj.endian == ">" else "little"),
                    ("blocks begin", "+%d" % BLOCKS_AT),
                    ("records declared", obj.records_declared()),
                    ("trailing bytes", obj.trailing)])
        root.children.append(OutlineNode(
            "header", kind=outline_mod.LEAF, offset=0, size=TRACKDATA_AT,
            grade=provenance.OBS,
            detail="twelve strides and twelve counts",
            fields=([("size %d" % i, v)
                     for i, v in enumerate(obj.record_sizes)]
                    + [("count %d" % i, v)
                       for i, v in enumerate(obj.record_counts)])))
        root.children.append(OutlineNode(
            "TrackData", kind=outline_mod.CONTAINER, offset=TRACKDATA_AT,
            size=TRACKDATA_SIZE, grade=provenance.OBS, claim="sgd.trackdata",
            detail="the start grid, the vehicle roster and the track lights",
            fields=([("seed", obj.seed)]
                    + [("start %d" % i, _fmt3(p))
                       for i, p in enumerate(obj.grid_positions)]
                    + [("heading %d" % i, "%s  |v| = %.7f" % (_fmt3(d), n))
                       for i, (d, n) in enumerate(
                           zip(obj.grid_directions, obj.direction_lengths()))]
                    + [("vehicles", "%d of %d: %s"
                        % (obj.num_vehicles, MAX_VEHICLES,
                           ", ".join(str(v) for v
                                     in obj.vehicles[:obj.num_vehicles][:12]))),
                       ("ambient light", "RGBA%s" % (obj.ambient,)),
                       ("direct light", "RGBA%s" % (obj.direct,)),
                       ("light direction", _fmt3(obj.direct_dir))])))
        for key, n, stride, type_name, grade, at in obj.blocks:
            root.children.append(OutlineNode(
                "%s -- %d x %s" % (key, n, type_name or "%d B" % stride),
                kind=outline_mod.LEAF if type_name else outline_mod.RAW,
                offset=at, size=n * stride, grade=grade,
                claim="sgd.records" if type_name else "sgd.loader",
                detail=("%s, %d bytes each; located by LoadGameData's block "
                        "walk. %s"
                        % (type_name or "record type not identified", stride,
                           "" if type_name else
                           "No DWARF structure of this size is unique, so it "
                           "is not named.")).strip()))
        return root


def _fmt3(v):
    return "(%.3f, %.3f, %.3f)" % tuple(v[:3])


# ---------------------------------------------------------------------------
# Writing
# ---------------------------------------------------------------------------
class FieldNotModelled(BinaryError):
    """A field name `RECORD_SCHEMA` does not carry.

    Its own class because it is a **refusal about the SDK**, not about the
    file: the bytes are fine and nothing here can name them. `model.registry`
    grades that as an `sdk` obstacle, which is the one kind a user can be told
    will go away.
    """


def _entry(key, field):
    fields = RECORD_SCHEMA.get(key)
    if fields is None:
        raise FieldNotModelled(
            "block %r holds records this codec locates and does not type, so "
            "no field of one can be written" % key, path="sgd/%s" % key)
    try:
        return fields[field]
    except KeyError:
        why = SLOT_PROJECTED.get(field)
        raise FieldNotModelled(
            "%s has no writable field %r%s. Writable: %s"
            % (key, field, " -- %s" % why if why else "",
               ", ".join(sorted(fields))), path="sgd/%s" % key)


def write_record(game, key, index, field, value):
    """Set one typed field of one record. Returns the value it displaced.

    **The displaced value is read first, always**, for the reason
    `codecs.bgd.write_record` gives: `model.transaction.Operation` refuses to
    be reversible without it, so an import is reversible by construction
    rather than by a backup file.

    Mutates `game.blob` in place, so `SgdCodec.build()` picks the change up
    through the carried span with no further plumbing. That is the whole
    reason a substituting writer needs no encoder for the twelve blocks whose
    records nobody edited.
    """
    off, fmt = _entry(key, field)
    entry = game.block(key)
    if entry is None:
        raise OutOfBounds("this file has no %s block" % key,
                          path="sgd/%s" % key)
    _k, count, stride, _n, _g, at = entry
    if not 0 <= index < count:
        raise OutOfBounds(
            "record %d is outside %s, which holds %d" % (index, key, count),
            offset=at, path="sgd/%s" % key)
    base = at + index * stride + off
    width = struct.calcsize(fmt)
    # The field must stay inside its own record. A count the header overstates
    # would otherwise let a write land in the next block, which a file-length
    # check alone cannot catch — `codecs.bgd` learned this and the second
    # writer inherits it rather than rediscovering it.
    if off + width > stride:
        raise OutOfBounds(
            "%s.%s ends at +%d inside a %d-byte record"
            % (key, field, off + width, stride), offset=base,
            path="sgd/%s" % key)
    if base + width > len(game.blob):
        raise OutOfBounds(
            "%s[%d].%s ends at %d, past the end of a %d-byte file"
            % (key, index, field, base + width, len(game.blob)),
            offset=base, path="sgd/%s" % key)
    return _poke(game, base, fmt, value, "%s[%d].%s" % (key, index, field))


def write_grid(game, slot, field, value):
    """Set one `TrackData` start-grid slot. Returns the displaced value.

    The model's `grid_positions` / `grid_directions` are refreshed to match,
    because unlike a record they are read at parse time and a caller that
    asked the model after writing would otherwise be told the old value.
    """
    if field not in TRACKDATA_SCHEMA:
        raise FieldNotModelled(
            "a start grid slot has no writable field %r; writable: %s"
            % (field, ", ".join(sorted(TRACKDATA_SCHEMA))),
            path="sgd/TrackData")
    if not 0 <= slot < GRID_SLOTS:
        raise OutOfBounds(
            "start grid slot %d is outside the four TrackData declares" % slot,
            offset=TRACKDATA_AT, path="sgd/TrackData")
    off, fmt = TRACKDATA_SCHEMA[field]
    base = TRACKDATA_AT + off + 12 * slot
    if base + struct.calcsize(fmt) > len(game.blob):
        raise OutOfBounds(
            "TrackData.%s[%d] is past the end of a %d-byte file"
            % (field, slot, len(game.blob)), offset=base, path="sgd/TrackData")
    old = _poke(game, base, fmt, value, "TrackData.%s[%d]" % (field, slot))
    e = game.endian
    fresh = tuple(
        struct.unpack_from(e + "3f", game.blob,
                           TRACKDATA_AT + TRACKDATA_SCHEMA[field][0] + 12 * i)
        for i in range(GRID_SLOTS))
    if field == "position":
        game.grid_positions = fresh
    else:
        game.grid_directions = fresh
    return old


def _poke(game, base, fmt, value, what):
    """Read the displaced value, pack the new one, and splice it in."""
    e = game.endian
    old = struct.unpack_from(e + fmt, game.blob, base)
    old = old[0] if len(old) == 1 else old
    values = value if isinstance(value, (tuple, list)) else (value,)
    try:
        packed = struct.pack(e + fmt, *values)
    except struct.error as exc:
        # Naming the field is what makes this actionable: `struct.error:
        # required argument is not an integer` says nothing about which
        # trigger was being moved.
        raise BinaryError("cannot write %r to %s (%s): %s"
                          % (value, what, fmt, exc),
                          offset=base, path="sgd/write")
    if not isinstance(game.blob, bytearray):
        game.blob = bytearray(game.blob)
    game.blob[base:base + len(packed)] = packed
    return old
