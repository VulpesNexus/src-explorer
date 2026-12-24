"""srcsdk.codecs.bgd — Burnout 2 track game data (`.bgd`).

Despite the extension, a `.bgd` is not the track's *visual* geometry. It is the
track's **logical** data: the node graph, the racing/AI/traffic lane networks,
triggers, hotspots, traffic lights, replay cameras and the race setup. The
loader is `CGameData::Reset` (Aug 5, `0x0022AA10`, `CGameData.cpp`), and this
codec was reconstructed by following it rather than by staring at the bytes.

The pipeline the executable describes:

  1. The file is loaded whole and its first bytes are `strcmp`'d against
     `"B2 Start Info version 3"` (`0x002D7760`); a mismatch aborts the load.
     So the first block is a `StartData` (176 B): the banner, four grid
     positions, four grid directions, and `mnGameDataHeaderSize`.
  2. `GameDataHeader` follows at **+176** — the code reads it as `buffer+176`,
     and its own counts at `buffer+260 .. +284` are `mnNumNodes` onward.
  3. Data blocks follow at **+352**, and `Reset` walks them by accumulating
     `count * sizeof` in a fixed order. That arithmetic is where the block
     order below comes from.

**The file carries its own layout contract.** `GameDataHeader` stores
`sizeof()` for all seventeen record types, and those declared sizes match the
Aug 5 DWARF exactly on 162 of 163 PS2 files. This codec therefore lays blocks
out using the **file's** sizes, never hardcoded ones, and reports a divergence
as evidence rather than failing:

  * `APTS6_02.BGD` declares `"B2 Game Data version 7"` and a 4-byte
    `RacingSegmentData` where version 9 has 8. That is engine evolution shipped
    inside retail, and reading the declared size is what makes it decode
    without a special case.

**The oracle:** `mnChunkSize` equals the file size minus the two headers, and
the sum of `count * declared_sizeof` over every block equals it exactly. On
GameCube it equals that total rounded up to the next 32 bytes instead — an
exact relation too, and the delta is a function of the total rather than an
unaccounted block.

**Four generations ship, and three of them are not `GameDataHeader`.** They are
its ancestor `B2SGDV`, and the lineage is legible because every one declares
the same thirteen `sizeof()` values in the same order:

  | start block | size | header | header size | tail pairs |
  |---|---:|---|---:|---:|
  | *(none)* | 0 | `B2SGDV 2` | 120 | 0 |
  | `B2Starts1` | 108 | `B2SGDV 3` | 120 | 0 |
  | `B2Starts2` | 112 | `B2SGDV 4` | 144 or 152 | 3 or 4 |
  | `B2 Start Info version 3` | 176 | `B2 Game Data version 9` | 176 | 4 |

Three things changed across it, and each is read from the file rather than from
a build date: the grid slots went from three floats to an `RwV4d`; the traffic
tail acquired its `(count, sizeof)` pairs one at a time, so **the header's own
declared size is what says how many are there**; and the later record types
(triggers, hotspots, traffic lights, replay cameras) simply have counts of zero
in the oldest files, which is the same block walk finding nothing rather than a
different layout.

**None of the older three is loadable.** All eighteen Burnout 2 executables in
the corpus — Jul 27 2002 through retail on PS2, Xbox and GameCube — contain
`"B2 Start Info version 3"` and **not one** contains `B2Starts1`, `B2Starts2`
or `B2SGDV`. So the 33 such files on the retail PS2 disc, and the 41 on Jul 27,
are earlier authoring states left in the tree: the SDK reads them as history,
and the loader was always right to refuse them.

Geometry: the node array is `RwV4d` world positions, so `previews()` emits a
`Scene` of the track's node graph. That is a point cloud with lane polylines,
not a surface; the visual mesh lives elsewhere and is not this format.
"""
import collections
import struct

from .base import Codec, Conversion, register
from ..bin.binio import BinaryError, OutOfBounds
from ..core import outline as outline_mod
from ..core import preview, provenance
from ..core import spans as spans_mod
from ..core.outline import OutlineNode
from ..model import aisegment
from ..model import gamedata as gamedata_mod
from ..model import routecheck as routecheck_mod
from . import bgdstage
from ..model import mesh as mesh_mod
from ..validate.framework import Checker

START_BANNER = b"B2 Start Info"
GAMEDATA_BANNER = b"B2 Game Data"
SGD_BANNER = b"B2SGDV"
START_SIZE = 176                 # sizeof(StartData)
HEADER_SIZE = 176                # sizeof(GameDataHeader)
DATA_START = START_SIZE + HEADER_SIZE
NODE_SIZE = 16                   # sizeof(RwV4d)

#: One generation of the container: where the start block ends, where the
#: header's fields sit inside it, and how many traffic pairs the header's tail
#: carries.
#:
#: **Four of them ship, and three are not `GameDataHeader` at all.** They are
#: its ancestor `B2SGDV`, and they still declare the same thirteen `sizeof()`
#: values in the same order — which is what makes them readable by the same
#: block walk rather than by a second parser. `header_size=None` means the
#: start block states it, at `declares_header_size`.
Generation = collections.namedtuple(
    "Generation", "name start_banner start_size start_pos start_dir "
                  "start_components declares_header_size header_banner "
                  "header_size sizes counts chunk")

#: Ordered newest first: `B2 Start Info` must be tried before the bare
#: `B2SGDV`, and `B2Starts2` before `B2Starts1` would be ambiguous only if one
#: were a prefix of the other, which they are not.
GENERATIONS = (
    Generation("B2 Start Info version 3", START_BANNER, 176, 32, 96, 4, 160,
               GAMEDATA_BANNER, 176, 32, 84, 136),
    Generation("B2Starts2", b"B2Starts2", 112, 12, 60, 3, 108,
               SGD_BANNER, None, 12, 64, 116),
    Generation("B2Starts1", b"B2Starts1", 108, 12, 60, 3, None,
               SGD_BANNER, 120, 12, 64, 116),
    Generation("B2SGDV", SGD_BANNER, 0, None, None, 0, None,
               SGD_BANNER, 120, 12, 64, 116),
)

#: The traffic tail's four `(count, sizeof)` pairs, in header order. The
#: generations acquired them one at a time, so how many a header holds is
#: `(header_size - fixed part) / 8` rather than a constant.
TRAFFIC_TAIL = (("TrafficHulls", "TrafficHullData"),
                ("TrafficGenerators", "TrafficGeneratorData"),
                ("TrafficFillers", "TrafficFillerData"),
                ("Corners", "CornerData"))

# StartData
OFF_START_POS = 32               # RwV4d[4]
OFF_START_DIR = 96               # RwV4d[4]
OFF_START_HEADER_SIZE = 160

# GameDataHeader, relative to the header's own base
H_VERSION = 0                    # char[32]
H_SIZES = 32                     # 13 x sizeof()
H_COUNTS = 84                    # 13 x count
H_CHUNK = 136
H_TRAFFIC_TAIL = 140             # numHulls, hullSz, numGens, genSz, …

# The thirteen sized record types, in the order GameDataHeader lists them.
SIZED = ("SegmentNodeData", "SegmentDimensions", "RacingSegmentData",
         "AISegmentData", "TrafficSegmentData", "LaneData", "TriggerData",
         "TriggerGroupData", "HotspotData", "TrafficLightData",
         "TrafficLightGroupData", "ReplayCamera", "TrackData")

COUNTS = ("Nodes", "RacingSegments", "RacingLanes", "AISegments", "AILanes",
          "TrafficSegments", "TrafficLanes", "Triggers", "TriggerGroups",
          "Hotspots", "TrafficLights", "TrafficLightGroups", "ReplayCameras")

# sizeof() as the Aug 5 debug build declares them. Used only to *compare*
# against what a file says — never to lay a file out.
DWARF_SIZEOF = {
    "SegmentNodeData": 4, "SegmentDimensions": 8, "RacingSegmentData": 8,
    "AISegmentData": 32, "TrafficSegmentData": 48, "LaneData": 32,
    "TriggerData": 272, "TriggerGroupData": 68, "HotspotData": 336,
    "TrafficLightData": 176, "TrafficLightGroupData": 32, "ReplayCamera": 44,
    "TrackData": 992, "TrafficHullData": 32, "TrafficGeneratorData": 8,
    "TrafficFillerData": 8, "CornerData": 16,
}

#: **The strides retail's loader carries as shift immediates, and it never
#: reads the table above.**
#:
#: `CGameData::Reset` (retail NTSC-U `0x0023B550`-`0x0023C404`, Aug 5
#: `0x0022AB50`) derives every table base by accumulating `count * stride` from
#: `buffer + 0x160`. There are no stored offsets in a `.bgd` — the directory is
#: implicit — so **one wrong stride displaces every later table by
#: `count * delta` and nothing in the file detects it.** Each value here is an
#: immediate in the instruction stream, e.g. `sll $a2, $t7, 4` / `addu` / `sll`
#: for the 272-byte `TriggerData` and `sll $s4, $s4, 2` after `x17` for the
#: 68-byte `TriggerGroupData` at `sp+320`.
#:
#: This is **not** a second copy of `DWARF_SIZEOF`: they answer different
#: questions and they disagree in the corpus. A `B2 Game Data version 7` file
#: declares `RacingSegmentData = 4`, is read perfectly by this codec, and is
#: laid out by retail's loader at 8 — which is why a file can be SDK-valid and
#: unloadable. `bgd.sizeof`'s rule ("the file is laid out with the sizes it
#: declares") is true of the *reader* and false of the *console*.
ENGINE_SIZEOF = {
    "SegmentNodeData": 4, "SegmentDimensions": 8, "RacingSegmentData": 8,
    "AISegmentData": 32, "TrafficSegmentData": 48, "LaneData": 32,
    "TriggerData": 272, "TriggerGroupData": 68, "HotspotData": 336,
    "TrafficLightData": 176, "TrafficLightGroupData": 32, "ReplayCamera": 44,
    "TrackData": 992, "TrafficHullData": 32, "TrafficGeneratorData": 8,
    "TrafficFillerData": 8, "CornerData": 16,
}

#: One record type whose declared stride differs from what an engine walks.
#: `shift` is the signed number of bytes every *later* table moves by, which is
#: the quantity that matters: a divergence on an empty block moves nothing and
#: is harmless.
Divergence = collections.namedtuple(
    "Divergence", "type declared required count shift")

CLAIMS = (
    provenance.Claim(
        "bgd.pipeline",
        "A .bgd is StartData (176 B) followed by GameDataHeader (176 B) "
        "followed by the data blocks; the loader strcmp's the leading banner "
        "and aborts on mismatch.",
        provenance.OBS, ("PS2 Aug5 Prototype", "PS2 Retail"),
        "CGameData::Reset @0x0022AA10 loads the buffer, calls strcmp against "
        "'B2 Start Info version 3' @0x002D7760, then reads the header at "
        "buffer+176 and its counts at buffer+260..+284 (= header+84..+108).",
        "python -m srcsdk.tools.bgddump --claims",
        witnesses=(provenance.BURNOUT, provenance.REVERSED)),
    provenance.Claim(
        "bgd.sizeof",
        "GameDataHeader declares sizeof() for every record type, and the file "
        "is laid out with the sizes it declares.",
        provenance.OBS, ("PS2 Retail",),
        "The declared table matches the Aug 5 DWARF for all 17 types on 162 "
        "of 163 PS2 files; the 163rd (APTS6_02.BGD, 'B2 Game Data version 7') "
        "declares RacingSegmentData = 4 where version 9 has 8, and reconciles "
        "exactly when its own sizes are used.",
        "python -m srcsdk.tools.bgddump --corpus",
        witnesses=(provenance.BURNOUT, provenance.REVERSED)),
    provenance.Claim(
        "bgd.chunksize",
        "mnChunkSize is the file size minus the two headers, and the sum of "
        "count * declared sizeof over all blocks equals it -- exactly on PS2 "
        "and Xbox, and rounded up to the next 32 bytes on GameCube.",
        provenance.OBS, ("PS2 Retail", "Xbox Retail", "GC Retail",
                         "PS2 Jul27 Prototype", "PS2 Aug5 Prototype"),
        "Delta 0 on 869 PS2 and Xbox files across all four container "
        "generations. On all 174 GameCube files the delta is exactly "
        "32 - total % 32, including a full 32 for the ten files already "
        "aligned -- a function of the total, so it cannot be an unaccounted "
        "block. 46 of those 174 tails are non-zero, so the exporter reserves "
        "an aligned chunk rather than clearing one.",
        "python -m srcsdk.tools.bgddump --corpus",
        witnesses=(provenance.BURNOUT, provenance.REVERSED)),
    provenance.Claim(
        "bgd.generations",
        "The container has four generations. Three of them are not "
        "GameDataHeader but its ancestor B2SGDV, and all four declare the "
        "same thirteen sizeof() values in the same order, so one block walk "
        "reads every one.",
        provenance.OBS, ("PS2 Jul27 Prototype", "PS2 Aug5 Prototype",
                         "PS2 Aug6 Demo", "PS2 Retail"),
        "The lineage is B2SGDV 2 (no start block) -> B2Starts1 + B2SGDV 3 "
        "(108-byte start block, 3-float grid slots) -> B2Starts2 + B2SGDV 4 "
        "(112 bytes, and the first traffic tail) -> B2 Start Info version 3 + "
        "B2 Game Data version 9 (176 bytes, RwV4d slots, four tail pairs). "
        "Under this model every block walk closes exactly on mnChunkSize for "
        "all 104 files the codec previously refused. **No shipped executable "
        "loads the older three**: all 18 Burnout 2 images in the corpus, from "
        "Jul 27 2002 to retail on three platforms, contain "
        "'B2 Start Info version 3' and none of the other banners -- so these "
        "are readable history, not loadable content.",
        "python -m srcsdk.tools.bgddump --corpus",
        witnesses=(provenance.BURNOUT, provenance.REVERSED)),
    provenance.Claim(
        "bgd.blockorder",
        "Blocks follow at +352 in the order: nodes; then for each of the "
        "racing, AI and traffic networks {segment-node, lane-index, segment-"
        "dimensions, segment, lane}; then triggers, trigger groups, hotspots, "
        "traffic lights, light groups, replay cameras, track data; then "
        "traffic hulls, generators, fillers and corners.",
        provenance.SUP, ("PS2 Aug5 Prototype",),
        "Read from Reset's pointer arithmetic at 0x0022AA84-0x0022ABD4, which "
        "accumulates count*sizeof in this sequence. The total is [OBS] because "
        "it is order-independent; the ordering of the tail blocks past the "
        "traffic networks was not traced instruction by instruction.",
        "python -m srcsdk.tools.bgddump <file> --blocks",
        witnesses=(provenance.BURNOUT, provenance.REVERSED)),
    provenance.Claim(
        "bgd.nodes",
        "The first block is an array of RwV4d world positions -- the track's "
        "node graph.",
        provenance.SUP, ("PS2 Aug5 Prototype", "PS2 Retail"),
        "Reset types it as RwV4d* (local lpNodeBlk) and strides it by 16; the "
        "decoded positions occupy the same world-space range as the StartData "
        "grid positions in the same file.",
        "python -m srcsdk.tools.bgddump <file> --scene",
        witnesses=(provenance.BURNOUT, provenance.REVERSED)),
    provenance.Claim(
        "bgd.notgeometry",
        "A .bgd holds the track's logical data, not its visual mesh.",
        provenance.OBS, ("PS2 Aug5 Prototype",),
        "Reset's locals name every block: LaneData, TriggerData, HotspotData, "
        "TrafficLightData, ReplayCamera, TrackData, CornerData. No vertex or "
        "material block appears, and no DMA chain is referenced.",
        "python -m srcsdk.tools.bgddump --claims",
        witnesses=(provenance.BURNOUT, provenance.REVERSED)),
)

#: `record` is the type name the header declared this block's stride *from*,
#: recorded by `_lay_out` because that is where it is known. It answers a
#: different question from `record_type()`, which asks *"which schema may I
#: safely unpack at this stride?"* and returns None when the declared type is
#: wider than the stride — a guard that exists to stop `typed_records` reading
#: a 32-byte schema at a 4-byte pitch, and which would hide the very mismatch
#: `stride_divergences` is looking for.
Block = collections.namedtuple(
    "Block", "name kind offset size count stride grade record")
Block.__new__.__defaults__ = (None,)


class TrackData(object):
    """A parsed `.bgd`. Holds the source bytes: editing is re-encoding."""

    def __init__(self, blob):
        self.blob = blob
        self.endian = "<"
        self.start_version = ""
        self.gamedata_version = ""
        self.start_positions = []
        self.start_directions = []
        self.header_size = 0
        self.sizeof = {}
        self.counts = {}
        self.chunk_size = 0
        self.tail_counts = {}
        self.blocks = []
        self.nodes = []
        #: Which container generation wrote this file, and where its data
        #: starts. Both are read from the file; nothing here is per-platform.
        self.generation = GENERATIONS[0]
        self.data_start = DATA_START

    @property
    def cut_short(self):
        """`(bytes it should hold at least, bytes held)` of a cut file, or None."""
        stated = self.data_start + self.chunk_size
        return (stated, len(self.blob)) if stated > len(self.blob) else None

    @property
    def modelled_bytes(self):
        return self.data_start + sum(b.size for b in self.blocks)

    def block(self, name):
        for b in self.blocks:
            if b.name == name:
                return b
        return None

    def _asdict(self):
        return {"gamedata_version": self.gamedata_version,
                "counts": dict(self.counts), "blocks": len(self.blocks)}


@register
class BgdCodec(Codec):
    name = "bgd"
    #: This codec walks to the end of the file, so a window is not enough.
    needs_whole_file = True
    ext = (".bgd",)
    platform = "ps2"
    schema = "GameDataHeader"
    claims = CLAIMS
    # Byte-exact on every .bgd the codec parses: 163 PS2, 177 Xbox, 174
    # GameCube = 514 files, 0 differences (srcsdk/tests/test_bgd_build.py).
    # The 33 PS2 files this codec refuses are other generations (T30) and are
    # not counted — a codec may only claim what it actually reads.
    round_trip_proven = True

    def sniff(self, blob):
        """Either family. **A codec may not refuse what it parses** — this
        one now reads two containers, and a sniff that knew only the older
        would put every Generation 2/3 track into the disguise report."""
        if generation_of(blob) is not None:
            return True
        # **A sniff must not measure the window.** `solve_header` validates
        # every section offset against `len(blob)`, which is right when it is
        # reading a file and wrong when it is deciding one: content dispatch
        # hands it a 64 KB window, and a Generation 2/3 stage directory
        # addresses megabytes. Measured over 80 corpus `.bgd`: **53 sniffed
        # True on the whole file and False on a window**, while parsing
        # perfectly — including every `GAMEDATA.BGD` beside a track, which is
        # exactly the file the Track asset needs to find.
        #
        # `size=UNBOUNDED` keeps the structural test — a plausible version, a
        # section count inside `MIN_SECTIONS..MAX_SECTIONS`, ascending offsets
        # -- and drops the one condition that was measuring the buffer rather
        # than the format. Same correction `gen2static.sniff` records making,
        # for the same reason.
        try:
            return gamedata_mod.solve_header(
                blob, size=gamedata_mod.UNBOUNDED) is not None
        except Exception:                                    # noqa: BLE001
            return False

    # -- parse ---------------------------------------------------------------
    def parse(self, blob, ctx=None):
        gen = generation_of(blob)
        if gen is None:
            # The Generation 2/3 container: no banner, a uint32 version, and
            # a stage directory instead of a sizeof table. Same extension,
            # same role, same lineage — and structurally nothing the older
            # reader can touch, so it gets its own model rather than a fifth
            # `Generation` row. `model.gamedata` owns it; this codec stays the
            # single claimant for `.bgd`, which is what `codec-claim` requires.
            try:
                return gamedata_mod.solve(blob)
            except gamedata_mod.GameDataError:
                pass
            raise BinaryError(
                "not a Burnout 2 track: the file opens with %r, and no "
                "generation of this container does. The four that exist are "
                "%s" % (_cstr(blob, 0, 24),
                        ", ".join(g.name for g in GENERATIONS)),
                offset=0, path="bgd/StartData")
        # Enough for the start block and the smallest header any generation
        # has, checked *before* any field is read: the header size may itself
        # live in the start block, and reading it out of a truncated file is
        # how a located refusal turns into a bare struct.error.
        floor = gen.start_size + gen.chunk + 4
        if len(blob) < floor:
            raise OutOfBounds(
                "file is %d bytes; %s needs at least %d for its start block "
                "and header" % (len(blob), gen.name, floor),
                offset=len(blob), path="bgd/header")
        t = TrackData(blob)
        t.generation = gen
        t.endian = _endian_of(blob, gen)
        e = t.endian
        t.start_version = _cstr(blob, 0, 32)
        if gen.start_pos is not None:
            n = gen.start_components
            t.start_positions = [_v4(blob, e, gen.start_pos + i * 4 * n, n)
                                 for i in range(4)]
            t.start_directions = [_v4(blob, e, gen.start_dir + i * 4 * n, n)
                                  for i in range(4)]

        h = gen.start_size
        # `GameDataHeader` states its own size, and so does its ancestor: the
        # generations grew the traffic tail one pair at a time, so the size is
        # the only thing that says how many pairs are there. Where a start
        # block does not declare it — the two oldest — there is no tail.
        if gen.header_size is not None:
            t.header_size = gen.header_size
        else:
            t.header_size, = struct.unpack_from(e + "i", blob,
                                                gen.declares_header_size)
        if len(blob) < h + t.header_size:
            raise OutOfBounds(
                "file is %d bytes; %s needs at least %d for its start block "
                "and header" % (len(blob), gen.name, h + t.header_size),
                offset=0, path="bgd/header")
        t.data_start = h + t.header_size
        t.gamedata_version = _cstr(blob, h, 32)
        if gen.header_banner not in blob[h:h + 32]:
            raise BinaryError(
                "no %s at +%d (found %r)"
                % (gen.header_banner.decode(), h, t.gamedata_version),
                offset=h, path="bgd/GameDataHeader")
        # The file's own sizeof table. Never substitute the DWARF's here: a
        # file written by an older tool declares older sizes and is still
        # perfectly readable (bgd.sizeof).
        sizes = struct.unpack_from(e + "13i", blob, h + gen.sizes)
        t.sizeof = dict(zip(SIZED, sizes))
        counts = struct.unpack_from(e + "13i", blob, h + gen.counts)
        t.counts = dict(zip(COUNTS, counts))
        t.chunk_size, = struct.unpack_from(e + "i", blob, h + gen.chunk)
        pairs = _tail_pairs(gen, t.header_size)
        raw = struct.unpack_from(e + "%di" % (2 * pairs), blob,
                                 h + gen.chunk + 4) if pairs else ()
        t.tail_counts = {}
        for i, (count_key, size_key) in enumerate(TRAFFIC_TAIL[:pairs]):
            t.tail_counts[count_key] = raw[2 * i]
            t.tail_counts[size_key] = raw[2 * i + 1]
        self._lay_out(t)
        self._read_nodes(t)
        return t

    def _lay_out(self, t):
        """Walk the blocks exactly as Reset accumulates them (bgd.blockorder)."""
        sz = t.sizeof
        c = t.counts
        tail = t.tail_counts
        off = t.data_start
        # The node array's stride is the constant `sizeof(RwV4d)`, not a value
        # the header declares, so it carries no record type and can never
        # diverge from what the engine walks.
        plan = [("nodes", "Nodes", NODE_SIZE, provenance.SUP, None)]
        for net, seg_type in (("racing", "RacingSegmentData"),
                              ("ai", "AISegmentData"),
                              ("traffic", "TrafficSegmentData")):
            segs = {"racing": "RacingSegments", "ai": "AISegments",
                    "traffic": "TrafficSegments"}[net]
            lanes = {"racing": "RacingLanes", "ai": "AILanes",
                     "traffic": "TrafficLanes"}[net]
            # **A lane owns `nseg + 1` segment-node pairs, not `nseg`.** The
            # pairs are FENCE POSTS — one per segment *boundary* — so a lane
            # of N segments needs N+1 of them, and `LaneData.mpaSegmentNodeData`
            # equals the running total of `nseg + 1` over the preceding lanes.
            # Exact on **218,555 of 218,555 lanes across 2,599 files**, every
            # generation and platform.
            #
            # So there is no `<net>.lane_index` block. The 4-bytes-per-lane the
            # walk used to insert to make the arithmetic close **is** the
            # overflow of this array, and it occupies exactly the same bytes --
            # which is why the totals matched and the block boundary did not.
            # Its "pointer-shaped values" were later segment-node pairs read as
            # `u32`; as `2 x u16` they are ordinary node indices, and 76,016,880
            # of them are in range with zero exceptions.
            plan += [
                ("%s.segment_nodes" % net, (segs, lanes),
                 sz["SegmentNodeData"], provenance.OBS, "SegmentNodeData"),
                ("%s.segment_dimensions" % net, segs, sz["SegmentDimensions"],
                 provenance.SUP, "SegmentDimensions"),
                ("%s.segments" % net, segs, sz[seg_type], provenance.SUP,
                 seg_type),
                ("%s.lanes" % net, lanes, sz["LaneData"], provenance.SUP,
                 "LaneData"),
            ]
        plan += [
            ("triggers", "Triggers", sz["TriggerData"], provenance.SUP,
             "TriggerData"),
            ("trigger_groups", "TriggerGroups", sz["TriggerGroupData"],
             provenance.SUP, "TriggerGroupData"),
            ("hotspots", "Hotspots", sz["HotspotData"], provenance.INF,
             "HotspotData"),
            ("traffic_lights", "TrafficLights", sz["TrafficLightData"],
             provenance.INF, "TrafficLightData"),
            ("traffic_light_groups", "TrafficLightGroups",
             sz["TrafficLightGroupData"], provenance.INF,
             "TrafficLightGroupData"),
            ("replay_cameras", "ReplayCameras", sz["ReplayCamera"],
             provenance.INF, "ReplayCamera"),
        ]
        for name, count_key, stride, grade, record in plan:
            # A tuple of keys means the block's length is their sum — the
            # fence-post array is `segments + lanes` entries. `Block.kind`
            # keeps the *first* key so `record_type` and the Explorer still
            # resolve it as `SegmentNodeData`.
            if isinstance(count_key, tuple):
                n = sum(c.get(k, 0) for k in count_key)
                count_key = count_key[0]
            else:
                n = c.get(count_key, 0)
            t.blocks.append(Block(name, count_key, off, n * stride, n, stride,
                                  grade, record))
            off += n * stride
        # TrackData is a single record, then the traffic tail.
        t.blocks.append(Block("track", "TrackData", off, sz["TrackData"], 1,
                              sz["TrackData"], provenance.INF, "TrackData"))
        off += sz["TrackData"]
        # Only the pairs this generation's header actually holds. Walking all
        # four regardless would read a `Corners` count out of a header that
        # ends before it, and the two oldest generations have no tail at all.
        pairs = _tail_pairs(t.generation, t.header_size)
        for count_key, size_key in TRAFFIC_TAIL[:pairs]:
            name = {"TrafficHulls": "traffic_hulls",
                    "TrafficGenerators": "traffic_generators",
                    "TrafficFillers": "traffic_fillers",
                    "Corners": "corners"}[count_key]
            n = tail.get(count_key, 0)
            stride = tail.get(size_key, DWARF_SIZEOF[size_key])
            t.blocks.append(Block(name, count_key, off, n * stride, n, stride,
                                  provenance.INF, size_key))
            off += n * stride

    def _read_nodes(self, t):
        blk = t.block("nodes")
        if not blk or not blk.count:
            return
        end = blk.offset + blk.size
        if end > len(t.blob) or blk.count < 0:
            return
        flat = struct.unpack_from(t.endian + "%df" % (4 * blk.count),
                                  t.blob, blk.offset)
        t.nodes = [tuple(flat[i * 4:i * 4 + 3]) for i in range(blk.count)]

    # -- spans ---------------------------------------------------------------
    def spans(self, t, blob, ctx=None):
        """Every byte of a `.bgd`, owned exactly once.

        The header fields this codec actually reads are registered
        individually, so `build()` can re-emit them from the model while every
        byte in between — including header words nothing here interprets --
        is carried verbatim. Registering the two 176-byte headers wholesale
        would claim an understanding the parser does not have.

        Block *extents* are interpreted (offset, count and stride come from the
        file's own sizeof/count tables), but block *contents* are not: only
        `nodes` is decoded. So a block is registered as one carried span with
        its name, which is what lets the Explorer show `racing.lanes` as a
        real row while still admitting the records inside it are unread.
        """
        if isinstance(t, gamedata_mod.GameData):
            return bgdstage.spans(self.name, t, blob).seal(
                reason=spans_mod.NOT_MODELLED, owner="bgd/(unmodelled)")
        led = spans_mod.SpanLedger(len(blob), self.name)
        gen = t.generation
        h = gen.start_size
        pairs = _tail_pairs(gen, t.header_size)

        def own(off, size, name, grade=provenance.OBS, claim="",
                edit=spans_mod.EDITABLE, detail=""):
            if size > 0 and off >= 0 and off + size <= len(blob):
                led.own(off, size, name, grade=grade, claim=claim,
                        editability=edit, detail=detail)

        # -- StartData (the loader's banner block) --
        if h:
            slot = 4 * gen.start_components
            own(0, min(32, gen.start_pos or 32), "bgd/start.version",
                claim="bgd.pipeline", edit=spans_mod.IMMUTABLE,
                detail=t.start_version)
            own(gen.start_pos, 4 * slot, "bgd/start.positions",
                grade=provenance.SUP, claim="bgd.pipeline",
                detail="%d grid positions of %d floats"
                       % (4, gen.start_components))
            own(gen.start_dir, 4 * slot, "bgd/start.directions",
                grade=provenance.SUP, claim="bgd.pipeline",
                detail="%d grid directions of %d floats"
                       % (4, gen.start_components))
            if gen.declares_header_size is not None:
                own(gen.declares_header_size, 4, "bgd/start.header_size",
                    claim="bgd.pipeline", edit=spans_mod.DERIVED,
                    detail="mnGameDataHeaderSize = %d" % t.header_size)

        # -- GameDataHeader --
        own(h, gen.sizes, "bgd/header.version", claim="bgd.pipeline",
            edit=spans_mod.IMMUTABLE, detail=t.gamedata_version)
        own(h + gen.sizes, 13 * 4, "bgd/header.sizeof", claim="bgd.sizeof",
            edit=spans_mod.DERIVED, detail="13 x sizeof()")
        own(h + gen.counts, 13 * 4, "bgd/header.counts",
            claim="bgd.blockorder", edit=spans_mod.DERIVED,
            detail="13 x count")
        own(h + gen.chunk, 4, "bgd/header.chunk_size", claim="bgd.chunksize",
            edit=spans_mod.DERIVED, detail="mnChunkSize = %d" % t.chunk_size)
        own(h + gen.chunk + 4, pairs * 8, "bgd/header.traffic_tail",
            claim="bgd.blockorder", edit=spans_mod.DERIVED,
            detail="%d x (count, sizeof)" % pairs)

        # -- the two reserved tails inside the fixed headers --
        # StartData runs to +176 but its last modeled field ends at +164;
        # GameDataHeader runs to +176 but its traffic tail ends at +172.
        # Measured across 120 files of all three platforms, **both regions are
        # all zeros in every file**, which is why they are classified PADDING
        # rather than left as generic unknown. Naming them here is what lets
        # seal() below mean "the trailing region" and nothing else.
        start_end = ((gen.declares_header_size + 4)
                     if gen.declares_header_size is not None
                     else (gen.start_dir or 0) + 4 * 4 * gen.start_components)
        for off, size, label in (
                (start_end, h - start_end, "bgd/start.(reserved)"),
                (h + gen.chunk + 4 + pairs * 8,
                 t.header_size - (gen.chunk + 4 + pairs * 8),
                 "bgd/header.(reserved)")):
            if size > 0 and off + size <= len(blob):
                led.carry(off, size, label, reason=spans_mod.PADDING,
                          grade=provenance.OBS,
                          detail="zero in every corpus file")

        # -- the block plan --
        for b in t.blocks:
            if b.size <= 0:
                continue
            if b.name == "nodes":
                own(b.offset, b.size, "bgd/nodes", grade=b.grade,
                    claim="bgd.blockorder",
                    detail="%d x RwV4d, decoded" % b.count)
            else:
                led.carry(b.offset, min(b.size, len(blob) - b.offset),
                          "bgd/%s" % b.name,
                          reason=spans_mod.NOT_MODELLED, grade=b.grade,
                          claim="bgd.blockorder",
                          detail="%d x %d bytes, extent known, records unread"
                                 % (b.count, b.stride))

        # Anything past the block plan. On GameCube this is 4–32 bytes and is
        # the open T29 question; carrying it is what lets those files rebuild
        # exactly while the reason stays unresolved.
        return led.seal(reason=spans_mod.NOT_MODELLED, owner="bgd/(tail)")

    # -- build ---------------------------------------------------------------
    def build(self, t, ctx=None):
        """Model → bytes, byte-exact when nothing has been edited.

        Both families. The Generation 2/3 writer is **substituting**: the
        header is repacked from the model and every byte past it is carried,
        which is why `round_trip_proven` stays honest — 1,610 of 1,610
        Generation 2/3 files re-emit byte for byte, alongside the 514
        Generation 1 files that already did.

        Driven entirely by the span ledger: interpreted spans are re-encoded
        from the model, carried spans are copied from the source. That is the
        whole encoder — there is no second layout pass that could disagree
        with `_lay_out`, and no region can be silently dropped, because
        `reconstruct()` refuses a ledger with a gap or an overlap.

        Round-trip proven on 340 retail files (163 PS2, 177 Xbox) plus 174
        GameCube; see `srcsdk/tests/test_bgd_build.py`.
        """
        if isinstance(t, gamedata_mod.GameData):
            return gamedata_mod.build(t)
        blob = t.blob
        e = t.endian
        led = self.spans(t, blob, ctx)

        gen = t.generation
        pairs = _tail_pairs(gen, t.header_size)
        # Each field is re-encoded in the shape its own generation wrote: a
        # three-float grid slot must not come back as an RwV4d, and a header
        # with no traffic tail must not gain one. The ledger already knows the
        # sizes, and `reconstruct()` rejects a part that does not fit its span,
        # so a mistake here is a refusal rather than a silently different file.
        parts = {}
        if gen.start_size:
            n = gen.start_components
            parts["bgd/start.version"] = _fixed(t.start_version,
                                                min(32, gen.start_pos or 32))
            parts["bgd/start.positions"] = b"".join(
                struct.pack(e + "%df" % n, *v[:n]) for v in t.start_positions)
            parts["bgd/start.directions"] = b"".join(
                struct.pack(e + "%df" % n, *v[:n]) for v in t.start_directions)
            if gen.declares_header_size is not None:
                parts["bgd/start.header_size"] = struct.pack(e + "i",
                                                             t.header_size)

        parts["bgd/header.version"] = _fixed(t.gamedata_version, gen.sizes)
        parts["bgd/header.sizeof"] = struct.pack(
            e + "13i", *[t.sizeof[k] for k in SIZED])
        parts["bgd/header.counts"] = struct.pack(
            e + "13i", *[t.counts[k] for k in COUNTS])
        parts["bgd/header.chunk_size"] = struct.pack(e + "i", t.chunk_size)
        if pairs:
            tail = []
            for count_key, size_key in TRAFFIC_TAIL[:pairs]:
                tail += [t.tail_counts[count_key], t.tail_counts[size_key]]
            parts["bgd/header.traffic_tail"] = struct.pack(
                e + "%di" % len(tail), *tail)

        if t.nodes:
            blk = t.block("nodes")
            if blk is not None and blk.size:
                # `nodes` decodes only xyz; the fourth RwV4d lane is preserved
                # from the source rather than invented, because nothing has
                # shown what it holds.
                out = bytearray()
                for i, n in enumerate(t.nodes):
                    w = struct.unpack_from(e + "f", blob,
                                           blk.offset + i * NODE_SIZE + 12)[0]
                    out += struct.pack(e + "4f", n[0], n[1], n[2], w)
                parts["bgd/nodes"] = bytes(out)

        return led.reconstruct(blob, parts)

    # -- validate ------------------------------------------------------------
    def validate(self, t, ctx=None):
        if isinstance(t, gamedata_mod.GameData):
            # The Generation 2/3 container's own checks, then the AI-lane
            # route laws (S56 digest; `model.routecheck`), so the Explorer's
            # Validation tab shows both. Retail files carry route WARN and
            # INFO issues only, each naming the retail cases; no ERROR.
            rep = bgdstage.validate(self.name, t)
            rep.extend(routecheck_mod.check_gamedata(t, self.name))
            return rep
        c = Checker(self.name)
        # The header size is a property of the generation, not a constant:
        # `B2Starts2` legitimately declares 144 or 152 depending on how many
        # traffic pairs its tail carries. What must always hold is that the
        # size leaves room for the fields the codec then reads out of it.
        c.error(t.header_size >= t.generation.chunk + 4, "HEADER_SIZE",
                "%s declares a %d-byte header, too small to hold the fields "
                "up to mnChunkSize at +%d"
                % (t.generation.name, t.header_size, t.generation.chunk),
                claim="bgd.generations")
        c.error(t.chunk_size == len(t.blob) - t.data_start, "CHUNK_SIZE",
                "mnChunkSize is %d but file size minus headers is %d"
                % (t.chunk_size, len(t.blob) - t.data_start),
                claim="bgd.chunksize")
        total = sum(b.size for b in t.blocks)
        # Two exact relations, not one relation and a tolerance. PS2 and Xbox
        # write mnChunkSize as the block total itself — 869 files, delta 0.
        # GameCube writes it rounded up to the next 32-byte boundary, and
        # *always* advances: on all 174 GameCube files the delta is exactly
        # `32 - total % 32`, which is a function of the total and could not be
        # an unaccounted block. The bytes it buys are not always zero (46 of
        # 174 hold something), so this is the exporter reserving an aligned
        # chunk over a dirty buffer rather than padding it.
        c.error(t.chunk_size in (total, _align32(total)), "LAYOUT",
                "blocks total %d but mnChunkSize is %d (delta %d); neither "
                "the total itself nor the total aligned up to 32 (%d)"
                % (total, t.chunk_size, t.chunk_size - total,
                   _align32(total)),
                claim="bgd.chunksize")
        if t.chunk_size == _align32(total) != total:
            c.note("CHUNK_ALIGNED",
                   "mnChunkSize is the block total (%d) rounded up to the "
                   "next 32-byte boundary; the %d bytes past the last block "
                   "are %s"
                   % (total, t.chunk_size - total,
                      "zero" if not any(t.blob[t.data_start + total:])
                      else "not zero, and are carried verbatim"))
        c.error(t.modelled_bytes <= len(t.blob), "OVERRUN",
                "layout runs %d bytes past the end of the file"
                % (t.modelled_bytes - len(t.blob)), claim="bgd.blockorder")
        # **Readable is not loadable, and until 2026-08-11 nothing said so.**
        # Three of the four container generations are `B2SGDV` ancestors, and
        # **no shipped executable contains their banner**: all 18 Burnout 2
        # images in the corpus — Jul 27 2002 through retail on PS2, Xbox and
        # GameCube — carry `B2 Start Info version 3` and none of the others,
        # so `CGameData::Reset`'s `strcmp` rejects them before anything is
        # read. 33 such files ship on the PS2 retail disc, including every
        # `<track>1.BGD`, which the loader's `%s%s%1x_%02x.bgd` template cannot
        # name in the first place because it always writes a zone.
        #
        # The codec reads them deliberately (`bgd.generations`) and a user
        # opening one deserves to be told what they are looking at. This is the
        # surface for it: an issue on the file reaches the Explorer, the CLI
        # and every report, where a bundle never can — the exporter resolves a
        # layer through the loader's own template, so a dead file cannot enter
        # a bundle to be warned about there.
        c.warn(t.generation is GENERATIONS[0], "NOT_LOADABLE",
               "this file's container generation is %r, and no shipped "
               "executable contains that banner -- the loader's strcmp "
               "rejects it. It is an earlier authoring state left on the "
               "disc, readable as history and never loaded by the game."
               % t.generation.name,
               claim="bgd.generations")
        # Declared sizes versus the debug build's. A divergence is engine
        # evolution, not corruption — it is a warning with the evidence in it.
        drift = {k: (v, DWARF_SIZEOF[k]) for k, v in t.sizeof.items()
                 if k in DWARF_SIZEOF and v != DWARF_SIZEOF[k]}
        c.warn(not drift, "SIZEOF_DRIFT",
               "%s declares %s where the Aug 5 build has %s -- an older game "
               "data version, laid out with the file's own sizes"
               % (t.gamedata_version,
                  {k: v[0] for k, v in drift.items()},
                  {k: v[1] for k, v in drift.items()}),
               claim="bgd.sizeof")
        for b in t.blocks:
            c.error(b.offset + b.size <= len(t.blob), "BLOCK_RANGE",
                    "block %s [%d,%d) lies outside the file"
                    % (b.name, b.offset, b.offset + b.size),
                    claim="bgd.blockorder")
        c.unmodelled(max(0, len(t.blob) - t.modelled_bytes),
                     "bytes past the modeled block layout")
        rep = c.done()
        rep.stats["bytes_total"] = len(t.blob)
        rep.stats["bytes_structural"] = t.data_start
        rep.stats["bytes_semantic"] = sum(b.size for b in t.blocks)
        rep.stats["nodes"] = len(t.nodes)
        rep.stats["blocks"] = len(t.blocks)
        return rep

    # -- outline -------------------------------------------------------------
    def outline(self, t, ctx=None):
        if isinstance(t, gamedata_mod.GameData):
            return bgdstage.outline(t)
        root = OutlineNode(
            "Burnout 2 track data", kind=outline_mod.CONTAINER,
            offset=0, size=len(t.blob), grade=provenance.OBS,
            claim="bgd.pipeline",
            fields=[("start banner", t.start_version),
                    ("game data banner", t.gamedata_version),
                    ("chunk size", t.chunk_size),
                    ("nodes", t.counts.get("Nodes", 0)),
                    ("racing lanes", t.counts.get("RacingLanes", 0)),
                    ("ai lanes", t.counts.get("AILanes", 0)),
                    ("traffic lanes", t.counts.get("TrafficLanes", 0)),
                    ("triggers", t.counts.get("Triggers", 0)),
                    ("hotspots", t.counts.get("Hotspots", 0)),
                    ("traffic lights", t.counts.get("TrafficLights", 0)),
                    ("replay cameras", t.counts.get("ReplayCameras", 0))])
        start = OutlineNode(
            "StartData", kind=outline_mod.LEAF, offset=0, size=START_SIZE,
            grade=provenance.OBS, claim="bgd.pipeline",
            detail="the grid: four positions and four directions")
        for i, (p, d) in enumerate(zip(t.start_positions, t.start_directions)):
            start.fields["grid %d" % i] = "(%.1f, %.1f, %.1f) facing (%.3f, %.3f, %.3f)" % (
                p[0], p[1], p[2], d[0], d[1], d[2])
        root.children.append(start)
        hdr = OutlineNode(
            "GameDataHeader", kind=outline_mod.LEAF, offset=START_SIZE,
            size=HEADER_SIZE, grade=provenance.OBS, claim="bgd.sizeof",
            detail="the layout contract: sizeof() for every record type")
        for k in SIZED:
            hdr.fields["sizeof %s" % k] = t.sizeof.get(k)
        root.children.append(hdr)
        for b in t.blocks:
            typed = record_type(b)
            node = OutlineNode(
                b.name, kind=outline_mod.LEAF if b.count else outline_mod.RAW,
                offset=b.offset, size=b.size, grade=b.grade,
                claim="bgd.blockorder",
                detail=("%d x %d B  (%s)" % (b.count, b.stride, typed)
                        if typed else "%d x %d B" % (b.count, b.stride)),
                fields=[("count", b.count), ("stride", b.stride),
                        ("record type", typed or "not typed")])
            # **The mix, not just the count.** "3,070 AI segments" says how
            # much data there is; "same-way 18%, soft no-go 39%" says what the
            # track's AI network *is*, and it costs one pass over a byte.
            if typed == "AISegmentData" and b.count:
                counts = aisegment.census(t.blob, b.offset, b.count, t.endian)
                node.fields["segment mix"] = aisegment.describe(counts)
                node.fields["drivable"] = "%d of %d" % (
                    sum(n for v, n in counts.items() if aisegment.is_drivable(v)),
                    b.count)
                odd = aisegment.unknown_values(counts)
                if odd:
                    node.fields["undeclared types"] = ", ".join(str(v) for v in odd)
            # **Show the records, not just the block.** The type came from the
            # file's own `sizeof` joined to the DWARF, so a reader can check
            # the values against the game rather than taking the join on
            # trust — which is the whole point of typing them.
            for row in typed_records(t, b, limit=OUTLINE_RECORDS):
                node.children.append(OutlineNode(
                    "%s[%d]" % (typed, row["index"]), kind=outline_mod.LEAF,
                    offset=row["offset"], size=b.stride,
                    grade=provenance.SUP, claim="bgd.sizeof",
                    fields=[(k, _fmt_typed_field(typed, k, v))
                            for k, v in sorted(row.items())
                            if k not in ("index", "offset", "record_type")]))
            if typed and b.count > OUTLINE_RECORDS:
                node.children.append(OutlineNode(
                    "... %d more" % (b.count - OUTLINE_RECORDS),
                    kind=outline_mod.RAW,
                    offset=b.offset + OUTLINE_RECORDS * b.stride,
                    size=b.size - OUTLINE_RECORDS * b.stride,
                    grade=b.grade, claim="bgd.blockorder"))
            root.children.append(node)
        return root

    # -- previews ------------------------------------------------------------
    def previews(self, t, ctx=None):
        if isinstance(t, gamedata_mod.GameData):
            world = bgdstage.scene(t)
            return {preview.SCENE: world} if world.meshes else {}
        scene = self.scene(t)
        return {preview.SCENE: scene} if scene.meshes else {}

    def conversion_pairs(self):
        """`(target, source)` generation names, derived from `bgdconvert`.

        Both halves come from that module — the destination from its own
        `TARGET` and the sources from the generations it registers a relayout
        for — so a conversion that is added or withdrawn there appears or
        disappears here without this list being edited. Writing the pair out
        would give one fact two owners, and the copy is always the one that
        goes stale.
        """
        from . import bgdconvert
        target = bgdconvert.TARGET.name
        return tuple((target, g.name) for g in GENERATIONS
                     if g.name != target)

    def conversions(self, t, ctx=None):
        """The generation conversions this track can be offered, refusals kept.

        One entry today: `B2Starts2` → `B2 Start Info version 3`, which is the
        conversion the P2P4 registration work needs — every shipped Burnout 2
        executable contains only the version-3 banner, and P2P4's own eight
        `.bgd` are `B2Starts2`, so the engine will not load them as they stand.

        **Every model of a convertible generation gets a row, convertible or
        not.** 48 of the corpus's 95 `B2Starts2` files declare a 144-byte header
        with three traffic-tail pairs and therefore carry no `CornerData`; those
        are refused *by name*, with the missing dependency stated, because
        `count = 0` occurs in 0 of 2,363 shipped files that have the pair and
        emitting one would hand the engine a track outside everything it has
        been observed to load.

        The import is deferred because `bgdconvert` reads this module for the
        target generation's offsets — the dependency runs that way round on
        purpose, so the writer cannot drift from the reader that validated it.
        """
        from . import bgdconvert
        if getattr(t, "generation", None) is None:
            return ()
        why = bgdconvert.convertible(t)
        # "already version 3" is not a refusal to show anybody: there is no
        # conversion to offer a file that is already in the target generation,
        # and listing one would invite a no-op that rewrites a shipped file.
        if why is not None and why.startswith("already "):
            return ()
        source = "%s (%d-byte header, %d traffic-tail pair%s)" % (
            t.generation.name, t.header_size,
            _tail_pairs(t.generation, t.header_size),
            "" if _tail_pairs(t.generation, t.header_size) == 1 else "s")
        src_path = (ctx.source if ctx is not None else "") or ""

        def _emit(profile=None):
            return bgdconvert.convert(t, profile, src_path)

        def _resolve(path="", reference=None):
            """The destination build's banners. Raises `Unconvertible`.

            `reference` is a directory of that build's `.bgd`, for the case
            where the file is not inside a corpus build and no inference is
            possible — which is a refusal, never a default.
            """
            if reference:
                return {"profile": bgdconvert.profile_from_build(
                    bgdconvert.reference_files(reference))}
            return {"profile": bgdconvert.profile_for_destination(
                path or src_path)}

        return (Conversion(
            "bgd-convert-b2starts2-to-v3",
            "Convert to %s" % bgdconvert.TARGET.name,
            source, bgdconvert.TARGET.name, ".bgd", _emit,
            refusal=why,
            missing_dependency=(
                "Criterion's corner analysis -- the authoring stage that "
                "produced CornerData from the AI lane network. It is absent "
                "from this file and is not derivable from what remains"
                if why and "Corners" in why else None),
            inputs=("the destination build's banner strings, read from a "
                    "version-3 .bgd that build ships",),
            resolve=_resolve,
            note="The block payload is carried byte for byte; only the two "
                 "header structures are rewritten and the file grows by the "
                 "88 bytes the newer layout adds."),)

    def scene(self, t):
        """The track's node graph as a `Scene`.

        Points and no triangles, deliberately: this format holds no surface,
        and inventing one would misrepresent it. The viewport's point mode
        renders it, which is why no viewer change is needed.
        """
        scene = mesh_mod.Scene(name="track")
        if isinstance(t, gamedata_mod.GameData):
            # **This used to return an empty scene**, on the reasoning that a
            # directory of offsets holds no positions. That was true of the
            # header and false of the file: the sections hold start grids,
            # start and finish lines, split-time checkpoints, crash pickups
            # and ramps, signature takedowns, stationary vehicles and
            # traffic-light coronas, all with places. `bgdstage.scene` owns
            # the walk.
            return bgdstage.scene(t)
        if t.nodes:
            scene.add_mesh(mesh_mod.Mesh(name="nodes", vertices=list(t.nodes),
                                         triangles=[], materials=["nodes"]))
        grid = [p[:3] for p in t.start_positions]
        if grid:
            scene.add_mesh(mesh_mod.Mesh(name="grid", vertices=grid,
                                         triangles=[], materials=["grid"]))
        return bgdstage._logical_scene(scene)


#: The GameCube exporter's chunk alignment. `(n + 32) & ~31` rather than the
#: usual `(n + 31) & ~31`: it advances even when `n` is already aligned, which
#: is what the ten files with `total % 32 == 0` and a 32-byte delta show.
CHUNK_ALIGN = 32


def _align32(n):
    return (n + CHUNK_ALIGN) & ~(CHUNK_ALIGN - 1)


def generation_of(blob):
    """Which container generation wrote this file, or None.

    Read from the file's leading banner, which every generation has and no two
    share. `None` is a real answer — it is what the SDK says about a `.bgd`
    from another title, and it must stay distinguishable from "this is a
    Burnout 2 track we cannot lay out".
    """
    for gen in GENERATIONS:
        if blob[:len(gen.start_banner)] == gen.start_banner:
            return gen
    return None


#: The one generation a shipped executable will load. Every Burnout 2 image in
#: the corpus — eighteen of them, Jul 27 2002 through retail on three
#: platforms — contains `"B2 Start Info version 3"` and none of the older
#: banners, so `CGameData::Reset`'s `strcmp` rejects everything else.
LOADABLE_GENERATION = GENERATIONS[0]


def stride_divergences(t, required=None):
    """Every record type this file declares at a stride the engine does not walk.

    Reported per type with the **shift** it causes — `count * (required -
    declared)` — because that is the quantity with consequences. A divergence
    on an empty block moves no later table and is inert; a divergence on a
    populated one displaces every table after it by that many bytes, silently,
    since a `.bgd` stores no offsets to contradict it.

    Blocks whose stride is not taken from the declared table (the node array,
    at a constant 16) have no declared stride to diverge and are skipped.
    """
    want = ENGINE_SIZEOF if required is None else required
    per = collections.OrderedDict()
    for block in t.blocks:
        name = block.record
        if name is None or name not in want:
            continue
        declared = block.stride
        if declared == want[name]:
            continue
        got = per.get(name)
        count = block.count + (got.count if got else 0)
        per[name] = Divergence(name, declared, want[name], count,
                               count * (want[name] - declared))
    return tuple(per.values())


def stride_shift(t, required=None):
    """Total bytes the engine's walk ends past where this file's blocks end."""
    return sum(d.shift for d in stride_divergences(t, required))


def loads_in_engine(blob, required=None):
    """Would a shipped Burnout 2 executable accept this file?

    **A different question from "does this codec parse it", and they used to
    have the same answer.** While the codec read one generation, callers could
    filter with `parse()` and get engine loadability for free; three of the
    four generations are now readable and the engine still refuses them, so
    that shortcut has become a way to hand the console a file it will hang on.

    This is not hypothetical. `FORWARD/CSTL/CSTL5_01.BGD` is the only one of
    the 35 layer-5 crash segments whose banner is `B2Starts2`, a re-pointing
    was aimed at it, and the EE spun in `_rwDMAForceBufferSwap` forever
    because the track data never became valid. Anything choosing files *for
    the engine* must ask this, not `parse()`.

    **The banner was necessary and is not sufficient, which one runtime flight
    then proved from the other side** (T437, 2026-08-14). A converted
    `DSTS6_03.BGD` carrying the right banner was read by retail's loader all
    the way to the pointer fix-up at `0x0023BE14`, 729,148 bytes into a
    745,420-byte file, and walked off the end of EE RAM — because it declared
    `RacingSegmentData = 4` where `CGameData::Reset` skips 8. So this asks two
    things: the generation, and that the file's declared strides cost the
    engine's walk **zero** displacement.

    `required` names the destination engine's vector and defaults to retail's.
    It is a parameter because a stride belongs to a build: every one of the Jul
    27 prototype's 144 version-3 files diverges from retail and loads perfectly
    in the prototype, whose own loader hard-codes 4.

    A file this codec cannot lay out returns False. That is the safe direction
    for a filter whose whole job is deciding what to hand a console, and it is
    a statement about our reading rather than about the file — callers wanting
    the distinction should `parse()` and catch.
    """
    if generation_of(blob) is not LOADABLE_GENERATION:
        return False
    try:
        t = BgdCodec().parse(blob)
    except BinaryError:
        return False
    return not any(d.shift for d in stride_divergences(t, required))


class CardinalityRefused(ValueError):
    """A relayout would take a collection past a measured bound.

    Carries the bound and where it came from, because *"too many triggers"* is
    not something a modder can act on and *"256, the size of `gTriggerBuffer`
    divided by `sizeof(CTrigger)`"* is.
    """


def relayout(track, counts=None, payloads=None):
    """Re-emit a `.bgd` at new record counts. Returns bytes.

    THE RELAYOUT IS THE FORWARD WALK RUN WITH DIFFERENT NUMBERS
    -----------------------------------------------------------
    There is no offset table anywhere in this format: `GameDataHeader` declares
    every block's count and its `sizeof`, and `_lay_out` accumulates them in a
    fixed order exactly as `CGameData::Reset` does. So changing a count *is*
    the whole layout change, and this function computes the new plan by calling
    `_lay_out` on a copy of the model — it does not restate the block order,
    because a second copy of that order is a second thing to keep in step.

    `counts` is `{count key: new count}` over `COUNTS` and the traffic tail's
    keys. `payloads` is `{block name: bytes}` for blocks whose *content* the
    caller is supplying; a block not named there is carried verbatim, truncated
    or zero-extended to its new length.

    **An empty edit reproduces the file byte for byte**, and a test pins it.
    That is the identity property this project requires of every writer: a
    relayout that rewrites bytes nobody asked it to is a quantization pass with
    a diff attached.

    **Nothing here renumbers an index.** A relayout moves bytes and rewrites
    counts; deciding that a stored trigger index must become one lower is a
    question about what the records *mean*, and `model.trackcardinality` owns
    it. Same division `codecs.pssrelayout` already draws, in its own words:
    *"It does not renumber anything."*
    """
    counts = dict(counts or {})
    payloads = dict(payloads or {})
    e = track.endian
    gen = track.generation
    old_blocks = {b.name: b for b in track.blocks}

    new_counts = dict(track.counts)
    new_tail = dict(track.tail_counts)
    for key, value in counts.items():
        if int(value) < 0:
            raise CardinalityRefused("%s cannot be negative (asked for %d)"
                                     % (key, value))
        if key in new_counts:
            new_counts[key] = int(value)
        elif key in new_tail:
            new_tail[key] = int(value)
        else:
            raise CardinalityRefused(
                "%r is not a block this header declares a count for. It "
                "declares %s" % (key, ", ".join(sorted(
                    list(new_counts) + [k for k in new_tail
                                        if not k.endswith("Data")]))))
        _check_bound(key, int(value))

    plan = _replan(track, new_counts, new_tail)

    # -- the payload ------------------------------------------------------
    body = bytearray()
    for block in plan:
        if block.name in payloads:
            data = bytes(payloads[block.name])
            if len(data) != block.size:
                raise CardinalityRefused(
                    "the payload supplied for %s is %d bytes and its new "
                    "extent is %d (%d records of %d)"
                    % (block.name, len(data), block.size, block.count,
                       block.stride))
        else:
            old = old_blocks.get(block.name)
            have = (track.blob[old.offset:old.offset + old.size]
                    if old is not None else b"")
            data = have[:block.size] + b"\x00" * max(0, block.size - len(have))
        body += data

    tail_bytes = _trailing(track, len(body))

    out = bytearray(track.blob[:track.data_start])
    _patch_header(out, track, new_counts, new_tail,
                  len(body) + len(tail_bytes))
    out += body
    out += tail_bytes
    return bytes(out)


def _replan(track, new_counts, new_tail):
    """The block plan at new counts, from `_lay_out` and nothing else."""
    shadow = TrackData(track.blob)
    shadow.endian = track.endian
    shadow.generation = track.generation
    shadow.data_start = track.data_start
    shadow.header_size = track.header_size
    shadow.sizeof = dict(track.sizeof)
    shadow.counts = dict(new_counts)
    shadow.tail_counts = dict(new_tail)
    BgdCodec()._lay_out(shadow)
    return shadow.blocks


def _trailing(track, new_total):
    """The bytes after the last block, at the new total.

    **GameCube rounds `mnChunkSize` up to a 32-byte boundary and PS2 and Xbox
    do not** — and 46 of the 174 GameCube files hold something in the bytes it
    buys. So the padding convention is read off the source file rather than
    branched on a platform name, and a convention this has not measured is
    refused instead of guessed at.
    """
    old_total = sum(b.size for b in track.blocks)
    pad = track.chunk_size - old_total
    if pad == 0:
        return b""
    aligned = 32 - (old_total % 32)
    if pad != aligned:
        raise CardinalityRefused(
            "this file pads mnChunkSize by %d bytes past its block total, "
            "which is neither zero nor the 32-byte alignment the corpus's "
            "GameCube files use (%d). Refused rather than guessed at."
            % (pad, aligned))
    want = 32 - (new_total % 32)
    have = track.blob[track.data_start + old_total:
                      track.data_start + old_total + pad]
    if want != pad and have.strip(b"\x00"):
        raise CardinalityRefused(
            "the %d alignment bytes after the last block are not all zero, "
            "and the new layout needs %d of them. What they hold has never "
            "been identified, so this refuses rather than truncate or invent "
            "them." % (pad, want))
    return have[:want] + b"\x00" * max(0, want - len(have))


def _patch_header(out, track, new_counts, new_tail, chunk_size):
    """Rewrite the count table, the traffic tail and `mnChunkSize`, in place.

    Only those. The `sizeof` table, the banners, the start block and every pad
    are left exactly as the source wrote them — which is what makes an empty
    edit byte-identical, and what keeps a relayout from becoming a rewrite.
    """
    e = track.endian
    gen = track.generation
    h = gen.start_size
    struct.pack_into(e + "13i", out, h + gen.counts,
                     *[new_counts[k] for k in COUNTS])
    struct.pack_into(e + "i", out, h + gen.chunk, chunk_size)
    pairs = _tail_pairs(gen, track.header_size)
    if pairs:
        flat = []
        for count_key, size_key in TRAFFIC_TAIL[:pairs]:
            flat += [new_tail[count_key], new_tail[size_key]]
        struct.pack_into(e + "%di" % len(flat), out, h + gen.chunk + 4, *flat)


def _check_bound(key, value):
    """Refuse a count past a measured bound. Never invents one.

    Deferred import, and a missing module is not a refusal: `model` sits above
    `codecs`, the dependency runs that way round on purpose, and a codec that
    could not encode without the bounds table would make a measurement a
    prerequisite for writing. Where no bound has been measured there is no
    bound to enforce — `TRACK_CARDINALITY_AUDIT.md` SS6 keeps the list of
    those explicit.
    """
    try:
        from ..model import trackcardinality
    except Exception:                                        # noqa: BLE001
        return
    bound = trackcardinality.bound_for_count_key(key)
    if bound is None or value <= bound.limit:
        return
    raise CardinalityRefused(
        "%s would be %d, past the measured bound of %d -- %s"
        % (key, value, bound.limit, bound.evidence))


def _tail_pairs(gen, header_size):
    """How many `(count, sizeof)` traffic pairs this header's tail holds.

    The tail grew a pair at a time — the oldest generation has none, the
    `B2SGDV 4` headers have three (hulls, generators, fillers) or four, and
    `GameDataHeader` has four. The header's own declared size is what says
    which, so this is arithmetic on a field rather than a table of build dates.
    """
    fixed = gen.chunk + 4                       # everything before the tail
    return max(0, min(len(TRAFFIC_TAIL), (header_size - fixed) // 8))


def _v4(blob, endian, offset, components):
    """A grid slot, whether the generation stored 3 floats or 4.

    The oldest two write `x, y, z` where version 3 writes an `RwV4d`. Padding
    the short form here rather than at every use keeps `start_positions` one
    shape for the whole codebase — `cross_check_track` compares them against
    `.psw` hulls and must not learn which generation it was handed.
    """
    v = struct.unpack_from(endian + "%df" % components, blob, offset)
    return tuple(v) + (0.0,) * (4 - components)


def _endian_of(blob, gen=None):
    """The file's own byte order, from a field whose value we already know.

    `StartData.mnGameDataHeaderSize` is 176 in every readable version-3 track,
    so the byte order is whichever reading produces 176 — the same rule `.rcx`
    uses, and for the same reason: trusting the caller's platform guess is how
    a GameCube dump silently parses as garbage. GameCube ships the identical
    structure big-endian.

    The older generations have no field with a known constant — `B2Starts2`
    declares a header size that is legitimately 144 *or* 152. What they do have
    is the thirteen `sizeof()` values, and a record size is a small positive
    number in any generation: read the wrong way round, 4 becomes 67,108,864.
    That is a property of the data rather than a constant, so it does not have
    to be revised when a generation declares a new size.
    """
    gen = gen or GENERATIONS[0]
    if gen.declares_header_size is not None and gen.header_size is not None:
        for e in ("<", ">"):
            if struct.unpack_from(e + "i", blob,
                                  gen.declares_header_size)[0] == gen.header_size:
                return e
    for e in ("<", ">"):
        try:
            sizes = struct.unpack_from(e + "13i", blob,
                                       gen.start_size + gen.sizes)
        except struct.error:
            continue
        if all(0 < s < 65536 for s in sizes):
            return e
    return "<"


def _cstr(blob, off, limit):
    raw = blob[off:off + limit]
    return raw.split(b"\0")[0].decode("latin1")


def _fixed(text, n):
    """A C `char[n]` field: the string, NUL-terminated, zero-padded.

    `_cstr` reads only up to the first NUL, so any bytes the writer left after
    it are not in the model. Re-emitting zeros there would be a silent edit --
    so this is only used where the round-trip test proves the tail is zero.
    """
    raw = text.encode("ascii", "replace")[:n - 1]
    return raw + b"\x00" * (n - len(raw))


# ---------------------------------------------------------------------------
# Typed records: the file names its own types, and the DWARF has all of them.
# ---------------------------------------------------------------------------
# **No reverse engineering was required for any of this**, and finding that out
# cost one query. `GameDataHeader` declares a `sizeof` for every block it
# contains — `TriggerData 272`, `HotspotData 336`, `LaneData 32` and ten more
# -- and the Aug 5 2002 prototype's DWARF holds a type of that exact name at
# that exact size for **13 of 13**. The format states its own contract and the
# debug build defines the contract's vocabulary; the join is a lookup.
#
# That is why this arrived as implementation rather than research, and it is
# the answer to *why were these records not typed already*: nobody had asked
# the DWARF for them.
#
# **The placement lives in the GROUP, not the record.** `TriggerData` is 272
# bytes of timing and targets and carries no position at all; `TriggerGroupData`
# is 68 bytes and opens with `mPosition`, `meType`, `mPlaneNormal`, `mrRadius`.
# So the thing an editor shows as an Empty in the viewport is the *group*, and
# an importer that looked for a position on `TriggerData` would find none and
# conclude triggers are unplaceable. The same split holds for traffic lights.
#
# Fields are `(offset, struct format, name)`. Arrays the DWARF types as `void[]`
# are given their measured extent and left as bytes: their element type is not
# in the DWARF, and inventing one would be exactly the fabrication this project
# has paid for before.
#: How many typed records the structure tree shows per block. A track has
#: 5,384 traffic segments and a tree that lists them all is not an inspection
#: tool, it is a hex dump with indentation.
OUTLINE_RECORDS = 24


#: Fields whose integer is an enumerator, and the enumeration that names it.
#: `(record type, field) -> namer`, where a namer maps the value to the
#: engine's own spelling or `None`.
#:
#: **Every entry here is declared by the DWARF, not inferred from values.**
#: `model.layout` resolves each member's `AT_user_def_type` and reports which
#: fields *are* an enumeration; for the structures this codec models it names
#: exactly two, and both are below. `tests/test_layout.py` re-reads the image
#: and fails if this table gains an entry the engine does not declare or
#: misses one it does, so the gap cannot silently reopen.
#:
#: `AISegmentData.segment_type` is corroborated by the corpus as well: byte +0
#: takes exactly `EAISegmentTypes`' six real values and never its sentinel
#: across 3,195,971 records on three platforms.
#:
#: `LaneData.lane_type` is deliberately *out*, and the DWARF is now the reason
#: rather than the caution. Its values are {0, 1, 2} and they track which
#: network owns the lane (racing 0, AI 1, traffic 2), which no declared
#: enumeration explains — `ELaneDirection` would also admit 4 and 8. The
#: judgment was made before the evidence existed; `model.layout` supplies it
#: and agrees, typing `muLaneType8` as a fundamental `unsigned char`. A field
#: the DWARF calls fundamental is positively not an enumeration. The same
#: holds for `AISegmentData.reset_here_type`, whose {0, 1, 2, 3} over 6.4
#: million records looks exactly like an enumerator and is not one.
ENUM_FIELDS = {
    ("AISegmentData", "segment_type"): aisegment.name_of,
    ("TriggerGroupData", "type"): lambda v: TRIGGER_ENUMERATORS.get(v),
}


def _fmt_field(v):
    if isinstance(v, tuple):
        return "(" + ", ".join("%.3f" % x if isinstance(x, float) else str(x)
                               for x in v) + ")"
    if isinstance(v, float):
        return "%.4f" % v
    return v


def _fmt_typed_field(type_name, field, value):
    """`_fmt_field`, plus the enumerator name where one is licensed.

    Renders `4 (eAI_SEGMENT_SOFT_NOGO)` rather than `4`. The raw value stays
    first because it is what the bytes say; the name is the engine's reading of
    it, and a user who wants to check the join needs both.
    """
    namer = ENUM_FIELDS.get((type_name, field))
    if namer is not None and isinstance(value, int):
        name = namer(value)
        if name:
            return "%d (%s)" % (value, name)
        return "%d (undeclared)" % value
    return _fmt_field(value)


#: `ETriggerType`, as the compiler declared it — the value stored in
#: `TriggerGroupData.meType` at +12.
#:
#: **A checkpoint is a trigger group of type 0.** That sentence was the whole
#: blocker on checkpoint support, and it was answered by reading an attribute
#: the DWARF reader had never decoded rather than by any new investigation.
#: The corpus agrees exactly: across 1,107 `.bgd` files the field takes the
#: values 0, 1 and 2 and nothing else — 2,943 checkpoints, 3,272 planar and
#: 2,004 circular — and never the terminator `eTRIG_NUMTYPES = 3`, which is
#: what a count sentinel doing its job looks like.
TRIGGER_TYPES = {
    0: "checkpoint",
    1: "planar",
    2: "circular",
}

#: The enumerator names, kept beside the labels because the enumerator is the
#: evidence and the label is a rendering of it.
TRIGGER_ENUMERATORS = {
    0: "eTRIG_CHECKPOINT",
    1: "eTRIG_PLANAR",
    2: "eTRIG_CIRCULAR",
}


def trigger_type_name(value):
    """Label for an `ETriggerType` value, or None if the engine names none.

    An unrecognised value returns None rather than a made-up name: a build
    that added a trigger kind must show as unknown, not as the nearest thing
    this table happens to hold.
    """
    return TRIGGER_TYPES.get(value)


# ---------------------------------------------------------------------------
# `mapTriggers` is a LAP TABLE, and `mnNumTriggers` is the fixup bound
# ---------------------------------------------------------------------------
# Recovered 2026-08-14 by disassembling the Aug 5 2002 prototype. Four earlier
# hypotheses were measured against corpus distributions and all four were
# rejected; none of what follows comes from a distribution.
#
# **`CTriggerGroup::Trigger()` @0x002563B0 fires exactly one trigger, and the
# lap chooses it:**
#
#     lw $v1, 20($s1)     ; $v1 = this->mnLap
#     lw $a0,  4($s1)     ; $a0 = this->mpData          (TriggerGroupData *)
#     sll $v1, $v1, 2
#     addu $v1, $v1, $a0
#     lw $a1, 36($v1)     ; $a1 = mpData->mapTriggers[mnLap]
#     beq $a1, $zero, … ; a null slot is "nothing happens on this lap"
#
# and `mnLap` is not the group's own idea — `CTriggerGroup::Test()`
# @0x002564D4 reads it off the car (`mpRaceCar + 1604`, clamped at zero) and
# `CTriggerGroup::OnTrigger(int, CRaceCar *, int lap, void *)` @0x00256460
# stores the caller's lap into it before tail-calling `Trigger()`.
#
# **So a group is a PLACE and a slot is a LAP.** Slot `k` holds the trigger to
# run the `k`-th time a car passes that place. That is the whole model, and it
# answers every open question at once: the slot/`muLap8` diagonal, why slots 5
# to 7 are never populated (no Burnout 2 event exceeds five laps), and 47-vs-21
# -- `APTS1_01.BGD` has 21 groups x 5 lap slots = 105, of which 47 are live and
# 58 hold the null sentinel, and each of the 47 triggers is referenced once.
#
# **`mnNumTriggers` is the bound of the loader's fixup loop, nothing else.**
# `CGameData::Reset` @0x0022B154:
#
#     loop:  lw   $t1, 36($a2)          ; mapTriggers[k], an INDEX on disc
#            beq  $t1, $t0, null        ; $t0 = -1
#            …  $a2 = gTriggerBuffer + 24 * $t1
#            sw   $a2, 0($t2)           ; write the POINTER back in place
#     null:  sw   $zero, 0($t2)
#            addiu $t4, $t4, 1
#            lw   $a2, 32($a0)          ; ← mnNumTriggers
#            slt  $a2, $t4, $a2
#            bne  $a2, $zero, loop
#
# Slots at `k >= mnNumTriggers` are **never converted**. They keep their raw
# on-disc word and the engine can never reach them, because `mnLap` cannot
# exceed the event's lap count. They are authoring residue, not data.
#
# Measured over the 196 retail NTSC-U PS2 `.bgd`, and every one of these is a
# prediction of the disassembly rather than a search for a pattern:
#
#   * `mnNumTriggers` is in `[1, 5]` on all 1,461 groups — never above the
#     8-slot capacity, and **constant across every group of a file on 184 of
#     184 files**, which is what makes it a property of the *event* (its lap
#     count) rather than of the group.
#   * 3,406 slots fall inside the bound; 3,033 are live and 373 are the null
#     sentinel, i.e. "this place does nothing on that lap".
#   * 1,080 words sit at `k >= mnNumTriggers` holding something other than the
#     sentinel. Those are the dead tail.
#   * Inside the bound, `TriggerData.muLap8` equals the slot index on **3,003
#     of 3,033**. The 352 mismatches an earlier sweep reported were an artifact
#     of reading the dead tail.
#
# **The 30 real exceptions are not exceptions to the model.** All 30 carry
# `muLap8 == 0` in a non-zero slot, in five files across two tracks. Reached
# through a group the lap gate is bypassed — `CTriggerGroup::Trigger` calls
# `CTrigger::Trigger()` directly through vtable slot 3, never `OnTrigger()` --
# so `muLap8` has exactly one effect there: `CTrigger::Init` @0x00256350 copies
# it into `mnLap`, and `CTrigger::Trigger` @0x002562A8 passes that value on to
# each of its own targets. Those 30 deliberately forward lap 0.
#
#: How many lap slots `TriggerGroupData` reserves. `sizeof` is 68 and
#: `mapTriggers` begins at +36, so the array is 32 bytes — eight words. The
#: capacity is the file's; the reachable extent is `mnNumTriggers`.
TRIGGER_SLOTS = 8

#: The value a slot holds when a group does nothing on that lap. Written back
#: as a null pointer by the fixup, so the engine reads it as "no trigger".
TRIGGER_SLOT_EMPTY = 0xFFFFFFFF

#: `TriggerData.mapTriggerTarget[32]` holds **tagged words**, not indices.
#: `CGameData::Reset` @0x0022B250 masks the top nibble with `0xF0000000` and
#: dispatches on it, resolving the low 28 bits against a different pool per
#: tag. Every one of these five is a comparison in that switch; nothing here is
#: inferred. Measured: 4,928 of 4,928 target words in the retail corpus carry a
#: tag this table names, and every payload resolves inside its own file's
#: array.
TARGET_TAGS = {
    0x0: "trigger_group",
    0x1: "trigger_group_slot",
    0x2: "hotspot",
    0x4: "traffic_light_group",
    0x8: "singleton",
}

#: Which block a resolved target indexes, where it indexes one at all. The
#: `singleton` tag resolves to a fixed global (0x00329C04) and so names no
#: array; `trigger_group_slot` is a two-level lookup and is decomposed by
#: `trigger_targets` rather than named here.
TARGET_BLOCK = {
    0x0: "trigger_groups",
    0x2: "hotspots",
    0x4: "traffic_light_groups",
}


def trigger_lap_slots(track, block, index):
    """The lap table of one trigger group, as `[dict]`, one row per slot.

    Each row states its `lap`, the `trigger` index or None, and `reachable` --
    whether the loader's fixup covers it. A row is never dropped: a slot the
    engine cannot reach still holds a word, and silently omitting it would make
    the dead tail indistinguishable from a shorter array.
    """
    if not block or not block.stride:
        return []
    base = block.offset + index * block.stride
    if base + block.stride > len(track.blob):
        return []
    blob, e = track.blob, track.endian
    bound = struct.unpack_from(e + "i", blob, base + 32)[0]
    out = []
    for k in range(TRIGGER_SLOTS):
        off = base + 36 + 4 * k
        if off + 4 > len(blob):
            break
        word = struct.unpack_from(e + "I", blob, off)[0]
        empty = word == TRIGGER_SLOT_EMPTY
        out.append({
            "lap": k,
            "trigger": None if empty else word,
            "reachable": k < bound,
            "offset": off,
        })
    return out


def trigger_targets(track, block, index):
    """`TriggerData.mapTriggerTarget` decoded into tag and payload.

    Returns `[dict]` of length `muNumTargets16` — the loader's own bound at
    0x0022B330 (`lhu $t4, 14($t2)`) — each naming its `tag`, the `kind` the
    engine dispatches to, the `payload`, and `enabled`, which is the
    corresponding bit of `mxTriggerTargetEnable`. `CTrigger::Trigger`
    @0x002562A0 computes that bit as `mxTriggerTargetEnable & (1 << i)` and
    passes it as the first argument of the target's `OnTrigger`.

    An unrecognised tag yields `kind: None` rather than a guess, on the same
    rule as `trigger_type_name`.
    """
    if not block or not block.stride:
        return []
    base = block.offset + index * block.stride
    blob, e = track.blob, track.endian
    if base + block.stride > len(blob):
        return []
    enable = struct.unpack_from(e + "I", blob, base + 8)[0]
    count = struct.unpack_from(e + "H", blob, base + 14)[0]
    out = []
    for i in range(min(count, 32)):
        word = struct.unpack_from(e + "I", blob, base + 16 + 4 * i)[0]
        tag = word >> 28
        row = {"slot": i, "tag": tag, "kind": TARGET_TAGS.get(tag),
               "payload": word & 0x0FFFFFFF,
               "enabled": bool(enable & (1 << i))}
        if tag in TARGET_BLOCK:
            row["block"] = TARGET_BLOCK[tag]
        elif tag == 0x1:
            # Two levels: the high bits pick a trigger group and the low byte
            # picks a lap slot inside it, so the target is "whatever that place
            # does on that lap". The loader resolves it through
            # `mpData->mapTriggers[low byte]`.
            row["block"] = "trigger_groups"
            row["group"] = (word & 0x0FFFFFFF) >> 8
            row["lap"] = word & 0xFF
        out.append(row)
    return out


#: A hull owns a contiguous RUN of generators and a contiguous run of fillers.
#: `TrafficHullData` stores each run as a count and a pointer, and the pointer
#: is an **element index on disc**, fixed up at load — the same idiom as
#: `SplineData.mpNodes` and `TriggerGroupData.mapTriggers`. Measured over 5,545
#: hulls in the retail corpus: of 11,090 run pointers, **11,050 equal the
#: running element index exactly and 40 are the null sentinel, every one of
#: those on a run whose count is zero. Nothing else occurs.** That equality is
#: the identity join — a hull names its generators and its fillers by
#: position, and no proximity test or threshold is involved.
HULL_RUNS = (("num_traffic_generators", 4, "traffic_generators"),
             ("num_traffic_fillers", 12, "traffic_fillers"))


def hull_runs(track, block, index):
    """`{array name: (first, count)}` for one traffic hull, or `{}`.

    A run whose pointer is the null sentinel is reported with `first: None`,
    never as `(0, 0)`: "this hull owns nothing" and "this hull owns the first
    zero elements" are the same in effect and different as evidence, and only
    the first is what the file says.
    """
    if not block or not block.stride:
        return {}
    base = block.offset + index * block.stride
    blob, e = track.blob, track.endian
    if base + block.stride > len(blob):
        return {}
    out = {}
    for field, ptr_off, array in HULL_RUNS:
        count = struct.unpack_from(e + "i", blob, base + (ptr_off - 4))[0]
        ptr = struct.unpack_from(e + "I", blob, base + ptr_off)[0]
        first = None if ptr == TRIGGER_SLOT_EMPTY else ptr
        out[array] = (first, count)
    return out


RECORD_SCHEMA = {
    #: **44 bytes, 21 members, and the DWARF names every one of them** — so
    #: this schema is transcribed rather than fitted, and the offsets tile the
    #: record with nothing left over (`mStartDist` ends at 44).
    #:
    #: `ReplayCameras` is **zero on all 196 retail PS2 `.bgd` files.** The
    #: engine declares the type, `GameDataHeader` reserves a count for it, and
    #: Criterion shipped no records — so this array is a genuine zero-
    #: population control: anything read back out of it was authored, because
    #: nothing was ever there to inherit. This is the *trackside* replay
    #: camera and is a different object from the `.bcd` reel, which is
    #: `CRaceIntroFrame` under `CReplayCameraData`. Three camera systems ship
    #: and conflating them is the standing trap.
    "ReplayCamera": (
        (0, "3f", "position"),
        (12, "3f", "direction"),
        (24, "H", "start_node"),
        (26, "B", "lap"),
        (27, "B", "type"),
        (28, "B", "motion_blur"),
        (29, "B", "dont_cut_to_crash_cam"),
        (30, "B", "oncoming"),
        (31, "B", "depth_of_field"),
        (32, "B", "fov"),
        (33, "B", "fov_dynamic_size"),
        (34, "B", "fov_dynamic_min"),
        (35, "B", "fov_dynamic_max"),
        (36, "B", "handicam"),
        (37, "B", "proximity_range"),
        (38, "B", "proximity_shake"),
        (39, "B", "rotate"),
        #: `mOffset`. **Not** spelled `offset`: `typed_records` puts the
        #: record's own file offset in `row["offset"]` and writes schema
        #: fields after the metadata, so a field of that name overwrites it
        #: silently — the same collision this module already documents for
        #: `type`, which is why that metadata key is `record_type`.
        (40, "b", "camera_offset"),
        (41, "b", "distance"),
        (42, "b", "height"),
        (43, "b", "start_distance"),
    ),
    "TriggerGroupData": (
        (0, "3f", "position"),
        (12, "I", "type"),
        (16, "3f", "plane_normal"),
        (28, "f", "radius"),
        (32, "i", "num_triggers"),
    ),
    "TriggerData": (
        (0, "i", "add_time"),
        (4, "i", "delay"),
        (8, "I", "target_enable"),
        (12, "B", "lap"),
        (13, "B", "sector"),
        (14, "H", "num_targets"),
    ),
    "HotspotData": (
        (0, "i", "num_lanes"),
    ),
    "TrafficLightData": (
        (0, "B", "initial_delay_till_green"),
        (1, "B", "time_on_green"),
        (2, "B", "time_on_orange"),
        (3, "B", "time_on_red"),
        (4, "B", "num_positions"),
        (5, "B", "group_index"),
        (6, "H", "num_lanes"),
        (48, "3f", "corona_position"),
        (96, "3f", "corona_direction"),
    ),
    "TrafficLightGroupData": (
        (0, "i", "num_traffic_lights"),
        (4, "B", "num_max_laps"),
        (5, "B", "period"),
    ),
    "LaneData": (
        (0, "i", "num_segments"),
        (4, "B", "lane_type"),
        (5, "B", "looped"),
        (6, "B", "num_sectors"),
    ),
    "AISegmentData": (
        (0, "I", "segment_type"),
        (4, "B", "reset_here_type"),
        (5, "B", "sector"),
    ),
    "RacingSegmentData": (
        (0, "B", "indicate"),
        (1, "B", "sector"),
    ),
    "SegmentDimensions": (
        (0, "f", "length"),
        (4, "f", "width"),
    ),
    # The four traffic-tail records. Every field below is a `member` DIE in
    # `dwarf1/b2_dwarf.sqlite` with its own declared offset and type; none is
    # inferred from a distribution. `mnNumTrafficGenerators`/`mpTrafficGenerators`
    # and `mnNumTrafficFillers`/`mpTrafficFillerData` are the count/pointer pairs
    # that make a hull the owner of a contiguous run in each of the two arrays.
    "TrafficHullData": (
        (0, "i", "num_traffic_generators"),
        (8, "i", "num_traffic_fillers"),
        (16, "i", "start_racing_lane_segment"),
        (20, "i", "end_racing_lane_segment"),
        (24, "f", "outer_boundary_distance"),
        (28, "f", "inner_boundary_distance"),
    ),
    "TrafficGeneratorData": (
        (0, "H", "lane_index"),
        (2, "H", "pad"),
        (4, "H", "generate_index"),
        (6, "H", "destroy_index"),
    ),
    "TrafficFillerData": (
        (0, "H", "lane_index"),
        (2, "B", "filler_type"),
        (3, "B", "pad"),
        (4, "H", "start_filler_index"),
        (6, "H", "end_filler_index"),
    ),
    "CornerData": (
        (0, "H", "lane_index"),
        (2, "H", "start_index"),
        (4, "H", "apex_index"),
        (6, "H", "end_index"),
        (8, "H", "radius"),
        (10, "H", "pref_lane_change"),
        (12, "B", "drift_value"),
        (13, "B", "corner_direction"),
        (14, "B", "square_corner"),
        (15, "B", "pad"),
    ),
}

#: Which block holds which declared type. Read from the block table's own
#: `kind` rather than from the block's name, so a generation that renames a
#: block still resolves.
BLOCK_TYPE = {
    "Triggers": "TriggerData",
    "TriggerGroups": "TriggerGroupData",
    "Hotspots": "HotspotData",
    "TrafficLights": "TrafficLightData",
    "TrafficLightGroups": "TrafficLightGroupData",
    "AILanes": "LaneData",
    "RacingLanes": "LaneData",
    "TrafficLanes": "LaneData",
    #: Empty on every shipped file, which is why it went untyped for so long:
    #: nothing ever printed a row from it, so nothing ever looked wrong.
    "ReplayCameras": "ReplayCamera",
    # The traffic tail. These four have had declared types in `DWARF_SIZEOF`
    # and `TRAFFIC_TAIL` since the block walk closed, and no schema, so
    # `typed_records` returned `[]` for them and every surface above reported
    # four decoded arrays as unreadable.
    "TrafficHulls": "TrafficHullData",
    "TrafficGenerators": "TrafficGeneratorData",
    "TrafficFillers": "TrafficFillerData",
    "Corners": "CornerData",
    "AISegments": None,          # three parallel blocks; resolved by stride
    "RacingSegments": None,
    "TrafficSegments": None,
}

#: Segment blocks are three parallel arrays of different types at the same
#: count, so the *stride* names the type where the block kind cannot.
SEGMENT_TYPE_BY_STRIDE = {
    4: "SegmentNodeData",
    8: "SegmentDimensions",
    32: "AISegmentData",
    48: "TrafficSegmentData",
}


def record_type(block):
    """The declared type name for a block, or None.

    `RacingSegments` at stride 8 is `SegmentDimensions` *or*
    `RacingSegmentData` — both are 8 bytes — so the block name breaks the tie
    where the stride cannot. Ambiguity is resolved by the file's own naming and
    never by a guess.

    **A type must fit the block's stride**, and the rule outlived the defect
    that produced it. Each network used to contribute *two* blocks with the
    same `kind` — a fictitious `<net>.lane_index` at stride 4 and
    `<net>.lanes` at stride 32. Keying on `kind` alone typed both as the
    32-byte `LaneData`, so `typed_records` read a 32-byte schema at a 4-byte
    pitch and every `lane_index` row in the Explorer was fields borrowed from
    the seven records after it. The values were plausible — small integers --
    which is exactly why it survived: nothing looked wrong.

    **That block no longer exists** (2026-08-11): it was the fence-post
    overflow of `<net>.segment_nodes`. The rule stays, because `RacingSegments`
    at stride 8 is still ambiguous between two 8-byte types and a declared type
    larger than its stride is still not that block's type.
    """
    kind = getattr(block, "kind", "")
    # `_lay_out` already knows the declared type; prefer it over re-deriving
    # one from the block's name. The stride guard below still applies, because
    # this function answers "may I unpack this schema here?" and a type wider
    # than the stride may not be unpacked whatever the header declared.
    named = getattr(block, "record", None) or BLOCK_TYPE.get(kind)
    if named:
        stride = getattr(block, "stride", 0) or 0
        if stride and DWARF_SIZEOF.get(named, 0) > stride:
            return None
        return named
    if kind.endswith("Segments"):
        if block.name.endswith("segment_dimensions"):
            return "SegmentDimensions"
        if block.name.endswith("segment_nodes"):
            return "SegmentNodeData"
        if kind == "RacingSegments":
            return "RacingSegmentData"
        return SEGMENT_TYPE_BY_STRIDE.get(block.stride)
    return None


def typed_records(track, block, limit=0):
    """`[dict]` for a block whose record type is known, else `[]`.

    Returns nothing rather than raising for an untyped block: a caller asking
    "can I edit this?" wants an answer, and an exception is not one.
    """
    name = record_type(block)
    schema = RECORD_SCHEMA.get(name)
    if schema is None or not block.count or not block.stride:
        return []
    blob, e = track.blob, track.endian
    out = []
    n = block.count if not limit else min(block.count, limit)
    for i in range(n):
        base = block.offset + i * block.stride
        if base + block.stride > len(blob):
            break
        # **The record type goes in `record_type`, not `type`.** A schema
        # field may legitimately be called `type` — `TriggerGroupData` has
        # one at +12 — and when it is, it lands in this dict *after* the
        # metadata and silently overwrites it. That is not hypothetical: for
        # every trigger group the row's declared type read `0`, `1` or `2`
        # instead of `"TriggerGroupData"`, the outline's exclusion list then
        # dropped the field as though it were metadata, and the single most
        # important value in the record — whether the group is a checkpoint
        # -- was invisible in the structure tree. Two callers were reading
        # `row["type"]` for the trigger type and getting the right answer by
        # way of the collision.
        row = {"index": i, "record_type": name, "offset": base}
        for off, fmt, field in schema:
            if base + off + struct.calcsize(fmt) > len(blob):
                continue
            vals = struct.unpack_from(e + fmt, blob, base + off)
            row[field] = vals[0] if len(vals) == 1 else vals
        out.append(row)
    return out


def typed_blocks(track):
    """`{block name: type name}` for every block this codec can type."""
    out = {}
    for block in track.blocks:
        name = record_type(block)
        if name and name in RECORD_SCHEMA:
            out[block.name] = name
    return out


# ---------------------------------------------------------------------------
# The write direction
# ---------------------------------------------------------------------------
# `RECORD_SCHEMA` is `(offset, format, field)` and has only ever been read in
# one direction. It is a **contract, not a reader**: the same three values that
# say where a field is when unpacking say where it goes when packing, and the
# project already proved this by hand — moving a trigger group rebuilt the
# file with two bytes different, both inside the edited record. That
# measurement lived in a session log and nothing shipped it, so the SDK could
# reproduce a `.bgd` byte-exactly and still not change one.
#
# **A field nobody read is a field nobody can write.** `write_record` refuses a
# name outside the schema rather than seeking to a caller-supplied offset,
# because an offset arriving from outside the codec is a second source of truth
# for the layout and would drift from `typed_records`.
#
# **Everything else in the record is untouched.** A `TriggerGroupData` is 68
# bytes of which the schema names 36; the rest is carried, and the span ledger
# already carries the whole block. So an edit is a keyhole write into bytes
# `build()` copies verbatim — there is no record encoder here and there does
# not need to be one.


class FieldNotModelled(BinaryError):
    """A field was addressed that this codec does not read.

    Its own class because the caller's response differs from a corrupt-file
    error: this is the SDK's limit, not the data's, and an editor should say
    "the SDK does not model that" rather than "the file is bad".
    """


def record_fields(type_name):
    """The writable field names of a record type, in layout order."""
    return tuple(f for _off, _fmt, f in RECORD_SCHEMA.get(type_name, ()))


def _field_entry(type_name, field):
    for off, fmt, name in RECORD_SCHEMA.get(type_name, ()):
        if name == field:
            return off, fmt
    known = record_fields(type_name)
    raise FieldNotModelled(
        "%s has no modeled field %r; this codec reads %s"
        % (type_name or "(untyped block)", field,
           ", ".join(known) if known else "no fields of it"),
        offset=0, path="bgd/%s" % (type_name or "?"))


def write_record(track, block, index, field, value):
    """Set one typed field of one record. Returns the value it displaced.

    The `before` return is not a convenience: `model.transaction.Operation`
    refuses to be reversible without it, and an edit whose displaced value was
    never read cannot be undone. So the write reads first, always.

    Mutates `track.blob` in place — which is exactly what `TrackData`'s
    docstring promises ("editing is re-encoding") — so `build()` picks the
    change up through the carried span with no further plumbing.
    """
    type_name = record_type(block)
    if type_name not in RECORD_SCHEMA:
        raise FieldNotModelled(
            "block %r holds %s records, which this codec does not type"
            % (block.name, type_name or "untyped"),
            offset=block.offset, path="bgd/%s" % block.name)
    if not 0 <= index < block.count:
        raise OutOfBounds(
            "record %d is outside %s, which holds %d"
            % (index, block.name, block.count),
            offset=block.offset, path="bgd/%s" % block.name)
    off, fmt = _field_entry(type_name, field)
    base = block.offset + index * block.stride + off
    width = struct.calcsize(fmt)
    if base + width > len(track.blob):
        raise OutOfBounds(
            "%s[%d].%s ends at %d, past the end of a %d-byte file"
            % (block.name, index, field, base + width, len(track.blob)),
            offset=base, path="bgd/%s" % block.name)
    # The field must stay inside its own record. A short final record — a
    # count the header overstates — would otherwise let a write land in the
    # next block, which the file-length check above cannot catch.
    if off + width > block.stride:
        raise OutOfBounds(
            "%s.%s ends at +%d inside a %d-byte record"
            % (type_name, field, off + width, block.stride),
            offset=base, path="bgd/%s" % block.name)

    e = track.endian
    old = struct.unpack_from(e + fmt, track.blob, base)
    old = old[0] if len(old) == 1 else old
    values = value if isinstance(value, (tuple, list)) else (value,)
    try:
        packed = struct.pack(e + fmt, *values)
    except struct.error as exc:
        # A range or arity failure is the caller's, and naming the field is
        # what makes it actionable: `struct.error: required argument is not an
        # integer` says nothing about which trigger group was being moved.
        raise BinaryError(
            "cannot write %r to %s[%d].%s (%s): %s"
            % (value, block.name, index, field, fmt, exc),
            offset=base, path="bgd/%s" % block.name)
    if not isinstance(track.blob, bytearray):
        track.blob = bytearray(track.blob)
    track.blob[base:base + width] = packed
    return old
