"""srcsdk.model.gamedata — the Generation 2/3 `.bgd` root, and its directory.

`codecs/bgd.py` reads the Generation 1 container: an ASCII banner, a
`GameDataHeader` that declares a `sizeof()` for every record type, and a block
walk. That file is **the same format one revision on**, and nothing about it is
recognizable from the older reader — the banner is gone, the size table is
gone, and what replaces them is a **directory**.

    CB4GameDataStruct                          sizeof = 2440 (Revenge, Dominator)
      +0000  muVersionNumber          uint32
      +0008  maStageDataIDs[N]        GtID, 8 bytes each
      +....  manStageDataOffsets[N]   uint32
      +....  mnNumStages              int32
      +....  mn<Section>DataOffset    int32 x K

Criterion named every one of those fields; the names, the order and the
`sizeof` are read out of `gen3_mdebug.sqlite` and are quoted in `FIELDS` below
rather than inferred from the bytes. **The bytes then confirm the
declaration** — `8 + 200*8 + 200*4 + 4 + 7*4` is exactly 2440 — which is what
makes the two independent.

Why this module solves rather than tabulates
--------------------------------------------
`N` and `K` are **not** constant, and the version word does not predict them:
Burnout Dominator ships version 11 on PSP with `N = 65` and version 19 on PS2
with `N = 200`, so 11 is the later work and the smaller number. The two
platform lines version independently, and a decoder keyed on the integer would
read a PSP file with a PS2 layout.

So `solve()` recovers `N` and `K` from the file's own arithmetic, using a law
the file cannot satisfy by accident: `mnNumStages` sits at `8 + N*12`, it is in
`1..N`, and the `K` words after it ascend, are 2,048-aligned, and fit inside
the file. The same discipline settles the stage record's own shape — and the
check on that is that the solver **reproduces both offsets the debug database
declares**, 952 for Revenge and 956 for Dominator, without being told either.

What is deliberately not here
-----------------------------
**A block walk below the section level.** That is `model/gameplay.py`, and it
belongs there rather than here because the arithmetic is the *executable's*,
not the file's. A stage declares each section slice by `(size, offset)`, and
the size is a *sector-padded allocation*, not a record count — measured, every
slice size is a multiple of 2,048, so `size % sizeof` passes only for records
whose size divides 2,048 (`CB4AILane`, 8 bytes: 19/19) and fails for every
other (`CB4TrafficLane` 0/19, `CB4TrackDataStruct` 0/19). **T250 asked where
the count is and the answer is: in the section's own root record**, beside the
offset it bounds. `CB4GameData::Prepare` reads it there.

~~**Generation 2's stage record.** The 50-slot header solves, and its stage
record is *not* `CB4GameStageDataStruct`: read at the Generation 3 field
offsets a Burnout 3 stage yields set offsets that match no declared section.
There is no `CB3` debug witness in the corpus (**T251**). `solve()` therefore
returns a header with `stages = None` for those files rather than a guess, and
the header is still read — a partial answer stated as partial.~~

> **SUPERSEDED 2026-10-12 (external-recompilation harvest, lane imd-bgd).**
> Generation 2's stage record *does* carry the directory; it has **four**
> `(size, offset)` pairs, not five, because a Generation 2 file has no camera
> section. The solver failed only because it demanded a fifth pair. Measured
> over every held Generation 2 file: pairs at **+956** on all 722 version 8/9
> files (Burnout 3 PS2/Xbox, Burnout Legends PSP) and **+948** on all 6
> version 7 files (Burnout 3 demos), every pair sector-aligned and inside the
> section it names, one solution per file. Second, independent witness, the
> executable: Burnout 3 retail NTSC-U `SLUS_210.50` seeks to `[record+0x3C0]`
> (0x14F3F8) and reads `[record+0x3BC]` bytes (0x14FBB4), then the pairs at
> 0x3C4/0x3C8, 0x3CC/0x3D0, 0x3D4/0x3D8; the 2004-04-28 PAL demo `SLED_525.97`
> walks the same pairs from 0x3B4. First stated by an independent Burnout 3 ->
> Revenge porting project's notes (`gamedata_bgd.md`, `traffic_format.md`);
> verified here on SRC's bytes. Lane receipts: `lanes/imd-bgd/receipts/`.

Stdlib-only.
"""
import collections
import struct

from ..core import gtid as gtid_mod
from ..core import provenance

#: Where the arrays begin. Two words precede them: the version and a word that
#: is 0 on every Generation 3 file measured and non-zero on Generation 2.
ARRAY_BASE = 8

#: A `GtID` is 8 bytes; `core/gtid.py` owns the base-40 decoding.
GTID_BYTES = 8

#: Stage-table sizes worth testing. Candidates, not a search: an unconstrained
#: sweep over `N` finds a spurious solution inside the stage-offset array
#: itself — measured, it read Burnout Legends as 33 slots and 21 sections
#: where the constrained solver reads 50 and 5 like every other Generation 2
#: build.
SLOT_CANDIDATES = (50, 65, 100, 200)

#: Every section offset is a multiple of this. It is the streamer's sector, not
#: padding: the sections are seekable views into one loaded buffer, which is
#: why `CB4GameData` points five members at them rather than copying.
SECTOR = 2048

#: A size that no section offset can exceed, for callers deciding a file's
#: identity from a window rather than reading it. See `codecs.bgd.sniff`.
UNBOUNDED = 1 << 40

#: Plausible section-offset counts. Measured: 4 and 5 in Generation 2, 6 on
#: Dominator PSP, 7 on Revenge and Dominator PS2/Xbox, 8 on Revenge Xbox 360.
MIN_SECTIONS, MAX_SECTIONS = 3, 10

#: The section offsets, in the order `CB4GameDataStruct` declares them.
#:
#: **A file with fewer sections is missing the head, not the tail**, and this
#: tuple is therefore not the answer by itself — `model.gameplay.section_names`
#: is. An earlier reading of this table said the tail went first; identifying
#: each section by *content* refutes it, because the AI-lane root sits at
#: ordinal 3 in every four-section file and ordinal 4 in every longer one while
#: the later sections keep their places, and the Burnout 3 demo's four sections
#: are byte-identical to sections 1–4 of the retail file of the same track.
SECTIONS = ("SingleRaceData", "TrackData", "TrafficData", "TrafficLanesData",
            "AILanesData", "CameraData", "DetourData", "ExtraData")

#: What each section offset addresses, and which runtime member of
#: `CB4GameData` points at it once the file is loaded. Read from the
#: `.mdebug`; `""` means the struct declares no member for it, which is a fact
#: about the engine rather than a gap in this table — camera and detour data
#: are reached by the camera and AI code directly.
SECTION_CONSUMER = {
    "SingleRaceData": "CB4GameData.mpSingleDataStruct",
    "TrackData": "CB4GameData.mpTrackDataStruct",
    "TrafficData": "",
    "TrafficLanesData": "CB4GameData.mpTrafficLanesData",
    "AILanesData": "CB4GameData.mpAILanesData",
    "CameraData": "",
    "DetourData": "",
    "ExtraData": "",
}

#: Which engine routine reads each section, in the order
#: `CB4GameData::Prepare` calls them. **These are symbols, not descriptions.**
#: `model.gameplay` owns what the records inside are; this table exists so a
#: section with no reader here is a named piece of work rather than a blank.
SECTION_LOADER = {
    "TrackData": "CB4TrackDataStruct::Fixup(RwUInt32)",
    "TrafficData": "CB4TrafficDataStruct::Fixup(RwUInt32)",
    "TrafficLanesData": "CB4TrafficLanesStruct::Fixup(RwUInt32)",
    "AILanesData": "CB4AILanesDataStruct::Fixup()",
    "CameraData": "CB4CameraMovieManager::Prepare(CGTFile*)",
    "SingleRaceData": "CB4GameData.mpSingleDataStruct",
    # **The root is the list, not the element.** This read
    # `CB4DetourDataStruct::Fixup` until the section was measured: the head
    # record is `CB4DetourListStruct` (`mpaDetours`, `mu8NumDetours`) and each
    # detour it addresses is a `CB4DetourDataStruct`. Both have a fix-up and
    # both are inlined, so only the bytes could say which sits at +0 — and
    # they do, on 83 of 83 sections that resolve.
    "DetourData": "CB4DetourListStruct::Fixup",
    "ExtraData": "",
}

#: `CB4GameStageDataStruct`'s five `(size, offset)` pairs, in declared order.
#: A stage's slice of each section.
STAGE_SETS = ("TrackData", "TrafficData", "TrafficLanes", "AILanes",
              "CameraData")


def stage_pairs(section_count):
    """How many of `STAGE_SETS` a stage record of this file carries.

    One pair per stage-set section the file has. **The camera pair exists only
    where a camera section does**: a Generation 2 file (4 or 5 sections:
    optional single-race block, track, traffic, traffic lanes, AI lanes) has
    four, and every file with six or more sections has five. Shape, not the
    version word. Measured: 728 of 728 Generation 2 files solve with four and
    none with five; 1,061 of 1,061 Generation 3 and Dominator PSP files solve
    with five.
    """
    return len(STAGE_SETS) if section_count >= 6 else len(STAGE_SETS) - 1

#: Where those pairs begin, per debug witness. **These are the answer, not the
#: method**: `solve_stage_base()` recovers the offset from the file and these
#: are what it is checked against. Dominator inserted `mnRaceTime` at +948,
#: which moves the pairs by four — assuming eight, from the `sizeof` delta,
#: scored 0 of 95 where asking the database scored 72.
DECLARED_STAGE_BASE = {"Revenge2005-07-14": 952, "Dominator2007-01-31": 956}

#: Where the pairs begin in a five-pair record that has no `mnRaceTime`. One
#: that begins them later has the word, which is how the file says so.
BASE_WITHOUT_RACE_TIME = 952

#: Everything before the pairs, as Criterion declares it. Offsets are Revenge's;
#: Dominator's are the same until `mnRaceTime`.
STAGE_FIELDS = (
    (0, "maDrivers", "array", 912),
    (912, "mTrackID", "GtID", 8),
    (920, "mStageID", "GtID", 8),
    (928, "mrGoldThreshold", "float", 4),
    (932, "mrSilverThreshold", "float", 4),
    (936, "mrBronzeThreshold", "float", 4),
    (940, "mrTimeLimit", "float", 4),
    (944, "mnNumDrivers", "int32", 4),
    (948, "mnNumLaps", "int32", 4),
)

#: Widest plausible window for the pairs, searched in 4-byte steps. Bounded by
#: the declared record size so a solution cannot come from the next record.
STAGE_BASE_MIN, STAGE_BASE_MAX = 900, 1008

#: Bounds on the two declared scalars beside the pairs. Generous on purpose --
#: they exist to reject a window sitting on a section offset (53,248), not to
#: encode what a Burnout event looks like.
MAX_DRIVERS = 64
MAX_LAPS = 1024

CLAIMS = (
    provenance.Claim(
        "gamedata.root",
        "The Generation 2/3 `.bgd` root is `CB4GameDataStruct`: a version "
        "word, `maStageDataIDs[N]` of 8-byte GtIDs, a parallel "
        "`manStageDataOffsets[N]`, `mnNumStages`, then K section offsets. "
        "sizeof is 2440 in both Generation 3 debug witnesses and "
        "8 + 200*8 + 200*4 + 4 + 7*4 is exactly 2440.",
        provenance.OBS,
        evidence="gen3_mdebug.sqlite CB4GameDataStruct, both witnesses; "
                 "confirmed against GAMEDATA.BGD bytes in 60 builds",
        reproduce="python -m unittest srcsdk.tests.test_gamedata",
        tier=provenance.DECLARED,
        witnesses=(provenance.BURNOUT, provenance.REVERSED),
        about="format:bgd/gen23-header"),
    provenance.Claim(
        "gamedata.directory",
        "`manStageDataOffsets[i]` points at a `CB4GameStageDataStruct`, whose "
        "tail is five (size, offset) pairs naming that stage's slice of each "
        "section. Measured over Revenge PS2, Revenge Xbox 360 and two "
        "Dominator PS2 builds: all 95 set offsets per build are 2048-aligned "
        "and inside the file, 71-72 landing exactly on a declared section "
        "start, zero exceptions, both byte orders.",
        provenance.SUP,
        evidence="4 builds x 19 stages x 5 sections",
        reproduce="python -m unittest srcsdk.tests.test_gamedata",
        tier=provenance.STRUCTURAL,
        witnesses=(provenance.BURNOUT, provenance.REVERSED),
        about="format:bgd/gen23-directory"),
    provenance.Claim(
        "gamedata.version-is-not-a-ladder",
        "The version word does not order the layouts. Burnout Dominator "
        "ships version 11 on PSP with a 65-slot table and version 19 on PS2 "
        "with a 200-slot table; the platform lines version independently, so "
        "a decoder keyed on the integer reads a PSP file with a PS2 layout.",
        provenance.SUP,
        evidence="GAMEDATA.BGD in 60 builds across 5 titles and 5 platforms",
        reproduce="python -m srcsdk.tools.generations --boundary",
        tier=provenance.STRUCTURAL, witnesses=(provenance.REVERSED,),
        about="format:bgd/gen23-header"),
    provenance.Claim(
        "gamedata.slice-size-is-an-allocation",
        "A stage's slice size is a sector-padded allocation, not a record "
        "count: every slice size is a multiple of 2048, so `size % sizeof` "
        "succeeds only where sizeof divides 2048 (CB4AILane, 8 bytes: 19/19) "
        "and fails everywhere else (CB4TrafficLane 0/19, CB4TrackDataStruct "
        "0/19).",
        provenance.SUP,
        evidence="19 stages x 5 sections on 3 builds",
        reproduce="python -m unittest srcsdk.tests.test_gamedata",
        tier=provenance.STRUCTURAL, witnesses=(provenance.REVERSED,),
        about="format:bgd/gen23-sections"),
)


class GameDataError(Exception):
    """This file is not a Generation 2/3 game-data root."""


Section = collections.namedtuple("Section", "name offset end consumer")

StageSet = collections.namedtuple("StageSet", "name size offset on_section")


class Stage(object):
    """One entry of the directory: an event, and where its data lives."""

    #: `timed`: does the record hold a time limit? One without reads 0.0 too.
    __slots__ = ("index", "id", "offset", "track_id", "stage_id", "gold",
                 "silver", "bronze", "time_limit", "timed", "drivers", "laps",
                 "sets")

    def __init__(self, index, ident, offset):
        self.index = index
        self.id = ident
        self.offset = offset
        self.track_id = ""
        self.stage_id = ""
        self.gold = self.silver = self.bronze = self.time_limit = 0.0
        self.timed = False
        self.drivers = self.laps = 0
        self.sets = []

    def _asdict(self):
        return {"index": self.index, "id": self.id, "offset": self.offset,
                "track": self.track_id, "stage": self.stage_id,
                "laps": self.laps, "drivers": self.drivers,
                "sets": [s._asdict() for s in self.sets]}


class GameData(object):
    """A parsed Generation 2/3 `.bgd`. Holds its bytes: editing re-encodes."""

    __slots__ = ("blob", "endian", "version", "reserved", "slots",
                 "num_stages", "header_size", "ids", "stage_offsets",
                 "sections", "stages", "stage_base", "stage_note")

    def __init__(self, blob):
        self.blob = blob
        self.endian = "<"
        self.version = 0
        self.reserved = 0
        self.slots = 0
        self.num_stages = 0
        self.header_size = 0
        self.ids = []
        self.stage_offsets = []
        self.sections = []
        #: `None` when the stage record's shape could not be solved. Not an
        #: error: the header is still read, and saying so is the answer.
        self.stages = None
        self.stage_base = None
        self.stage_note = ""

    @property
    def big_endian(self):
        return self.endian == ">"

    @property
    def named_ids(self):
        """The stage ids that decode to a `GtID` string, in slot order."""
        return [(i, s) for i, s in enumerate(self.ids) if s]

    def section(self, name):
        for s in self.sections:
            if s.name == name:
                return s
        return None

    def _asdict(self):
        return {"version": self.version, "slots": self.slots,
                "stages": self.num_stages, "header_size": self.header_size,
                "sections": [s.name for s in self.sections],
                "big_endian": self.big_endian}


# ---------------------------------------------------------------------------
# Solving
# ---------------------------------------------------------------------------

def _u32(blob, endian, off, n=1):
    return struct.unpack_from(endian + "%dI" % n, blob, off)


def solve_header(blob, size=None):
    """`(endian, version, slots, num_stages, sections, header_size)` or None.

    The file's own arithmetic, not a table. `size` defaults to `len(blob)` and
    exists so a caller holding a window can pass the true file length.
    """
    size = len(blob) if size is None else size
    if len(blob) < ARRAY_BASE + 8:
        return None
    for endian in ("<", ">"):
        version = _u32(blob, endian, 0)[0]
        if not 1 <= version <= 64:
            continue
        for slots in SLOT_CANDIDATES:
            count_at = ARRAY_BASE + slots * 12
            if count_at + 8 > len(blob):
                continue
            stages = _u32(blob, endian, count_at)[0]
            if not 1 <= stages <= slots:
                continue
            found, previous = [], 0
            while count_at + 4 + len(found) * 4 + 4 <= len(blob):
                word = _u32(blob, endian, count_at + 4 + len(found) * 4)[0]
                if word and word % SECTOR == 0 and previous <= word <= size:
                    previous = word
                    found.append(word)
                else:
                    break
            if not MIN_SECTIONS <= len(found) <= MAX_SECTIONS:
                continue
            header = count_at + 4 + len(found) * 4
            if found[0] < header:
                continue
            return endian, version, slots, stages, found, header
        # The version word read in this byte order; a further order will only
        # read the same bytes backward, so stop rather than accept a mirror.
        return None
    return None


def solve_stage_base(blob, endian, offsets, num_stages, section_set, size,
                     npairs=None):
    """Where `CB4GameStageDataStruct`'s (size, offset) pairs begin, or None.

    Solved, then checked: on the two builds whose debug information declares
    the offset this returns **952 for Revenge and 956 for Dominator**, and it
    was told neither. On the Xbox 360 build, which no witness covers, it
    returns 952, like its PS2 sibling (measured 2026-10-12 on all 259 Xbox 360
    files; this line said 960, which is Dominator PSP's base). Generation 2
    solves at 956 (versions 8/9) and 948 (version 7) with four pairs.

    Two laws, and **the alignment law alone is not enough** — that was
    measured. Sliding the window one whole pair later still leaves five
    aligned, in-file offsets, because a suffix of the pairs plus the first
    word of the next field is the same shape; on the Xbox 360 build that
    shifted reading scored *higher* (83 of 95 against 71) and put a section
    offset where `mnNumLaps` belongs. Scoring alone would have taken it.

    So a candidate must also satisfy the two scalars Criterion declares
    immediately before the pairs:

        mnNumDrivers  at +944, in 0..MAX_DRIVERS
        mnNumLaps     at base-4, in 0..MAX_LAPS

    `mnNumLaps` is read relative to `base` rather than pinned at 948 because
    it moves: Dominator inserted `mnRaceTime` at +948. Only then is the
    on-section count used, and only to break a tie.

    `npairs` is `stage_pairs(len(sections))`: four on Generation 2, whose
    record has no camera pair (pairs at +956 on versions 8/9, +948 on 7).
    """
    if npairs is None:
        npairs = len(STAGE_SETS)
    best = None
    for base in range(STAGE_BASE_MIN, STAGE_BASE_MAX + 1, 4):
        hits = total = 0
        ok = True
        for i in range(num_stages):
            start = offsets[i] + base
            if start + npairs * 8 > len(blob) or start < 4:
                ok = False
                break
            drivers, = struct.unpack_from(endian + "i", blob, offsets[i] + 944)
            laps, = struct.unpack_from(endian + "i", blob, start - 4)
            if not (0 <= drivers <= MAX_DRIVERS and 0 <= laps <= MAX_LAPS):
                ok = False
                break
            words = struct.unpack_from(endian + "%di" % (npairs * 2), blob,
                                       start)
            for j in range(0, npairs * 2, 2):
                length, offset = words[j], words[j + 1]
                total += 1
                if not (offset and offset % SECTOR == 0 and 0 < offset <= size
                        and length >= 0):
                    ok = False
                    break
                if offset in section_set:
                    hits += 1
            if not ok:
                break
        if ok and total and (best is None or hits > best[0]):
            best = (hits, total, base)
    return best


def solve(blob, size=None):
    """Parse a Generation 2/3 `.bgd` root. Raises `GameDataError` if it is not
    one; returns a `GameData` whose `stages` may be None if the header reads
    and the directory does not."""
    size = len(blob) if size is None else size
    solved = solve_header(blob, size)
    if solved is None:
        raise GameDataError(
            "not a Generation 2/3 game-data root: no stage table of %s slots "
            "satisfies the file's own arithmetic"
            % "/".join(str(s) for s in SLOT_CANDIDATES))
    endian, version, slots, stages, offsets, header = solved

    g = GameData(blob)
    g.endian = endian
    g.version = version
    g.reserved = _u32(blob, endian, 4)[0]
    g.slots = slots
    g.num_stages = stages
    g.header_size = header
    g.ids = [_decode_id(blob[ARRAY_BASE + i * GTID_BYTES:
                             ARRAY_BASE + (i + 1) * GTID_BYTES], endian)
             for i in range(slots)]
    g.stage_offsets = list(_u32(blob, endian, ARRAY_BASE + slots * 8, slots))

    ends = list(offsets[1:]) + [size]
    g.sections = [Section(_section_name(i), off, end,
                          SECTION_CONSUMER.get(_section_name(i), ""))
                  for i, (off, end) in enumerate(zip(offsets, ends))]

    section_set = set(offsets)
    npairs = stage_pairs(len(offsets))
    found = solve_stage_base(blob, endian, g.stage_offsets, stages,
                             section_set, size, npairs)
    if found is None:
        g.stage_note = (
            "the stage record's %d (size, offset) pairs were not located at "
            "any base in %d..%d"
            % (npairs, STAGE_BASE_MIN, STAGE_BASE_MAX))
        return g
    hits, total, base = found
    g.stage_base = base
    g.stage_note = ("%d of %d set offsets land on a declared section start"
                    % (hits, total))
    g.stages = [_read_stage(blob, endian, i, g.ids[i], off, base, section_set,
                            npairs)
                for i, off in enumerate(g.stage_offsets[:stages])]
    return g


def _section_name(index):
    return SECTIONS[index] if index < len(SECTIONS) else "Section%d" % index


def _decode_id(raw, endian):
    """A `GtID` as text, or "" when these bytes are not one.

    A GtID is self-validating — every 8-byte value below 40**12 decodes to a
    legal string — so this is only ever called at an offset the format says
    holds one, never swept for.
    """
    if len(raw) != GTID_BYTES or not any(raw):
        return ""
    try:
        return gtid_mod.decode_bytes(
            raw, endian="big" if endian == ">" else "little") or ""
    except Exception:                                        # noqa: BLE001
        return ""


def _read_stage(blob, endian, index, ident, offset, base, section_set,
                npairs=None):
    npairs = len(STAGE_SETS) if npairs is None else npairs
    s = Stage(index, ident, offset)
    if offset + base + npairs * 8 > len(blob):
        return s
    # Offsets identical in both declared variants, so they are constants.
    s.track_id = _decode_id(blob[offset + 912:offset + 920], endian)
    s.stage_id = _decode_id(blob[offset + 920:offset + 928], endian)
    gen2 = npairs < len(STAGE_SETS)
    # `mnNumDrivers` ends a run of words before the pairs: `mnNumLaps` last,
    # and Dominator's `mnRaceTime` between the two (base 956 on PS2, 960 on
    # PSP, whose record keeps Legends' two words at +940 and +944). Read at a
    # fixed +944 until 2026-12-23, which gave every PSP event of Dominator no
    # drivers.
    drivers_at = base - (12 if not gen2 and base > BASE_WITHOUT_RACE_TIME
                         else 8)
    # The three thresholds sit at +928 in every layout measured (Generation 2
    # versions 7 and 9 too). Generation 2 has **no** `mrTimeLimit`: +940 is a
    # float in Generation 3 only, so it is left 0.0 there rather than read.
    s.gold, s.silver, s.bronze = struct.unpack_from(endian + "3f", blob,
                                                    offset + 928)
    if not gen2 and drivers_at == 944:
        s.time_limit, = struct.unpack_from(endian + "f", blob, offset + 940)
        s.timed = True
    # `mnNumDrivers`: +944 in Revenge and Dominator (declared), and the word
    # two before the pairs in Generation 2 (+948 on versions 8/9, +940 on 7).
    # Generation 2 is **correlated, not declared**: Burnout 3 retail
    # SLUS_210.50 stores [rec+0x3B4] beside the record pointer (0x14F3C0..
    # 0x14F3DC) exactly where Revenge stores mnNumDrivers into
    # CB4World.mnAIDriverCount beside mpAIDriversArray; and the values follow
    # the event kind as Revenge's do (6 or 4 on races, 1 on single-car
    # events, 0 online) on every held record.
    # *Observed since 2026-12-11, no longer only correlated:* the two words
    # the loader stores (`0x0064D350` the record, `0x0064D360` this count)
    # are read by two functions only, and both walk the record as 152-byte
    # entries indexed by the driver's own index and bounded by this count,
    # reading the entry's byte +0x97 as a difficulty. 6 x 152 = 912 is
    # Revenge's `maDrivers`. On the 377 held records that byte is 0 on 1,148
    # of 1,148 entries at or past the count. The functions' names
    # (`CB3AIDriver::GenerateProfile`, `CalcDifficultyIndex`) are carried
    # from the June 2004 link maps.
    s.drivers, = struct.unpack_from(endian + "i", blob, offset + drivers_at)
    # `mnNumLaps` is the word immediately before the pairs, and it **moves**:
    # Dominator inserted `mnRaceTime` at +948, so laps sit at +952 there and
    # +948 in Revenge. Deriving it from the solved base rather than pinning
    # 948 is the difference between `laps = 3` and `laps = 180`.
    s.laps, = struct.unpack_from(endian + "i", blob, offset + base - 4)
    # ~~Generation 2 (four pairs): +912 is the track GtID as in Generation 3,
    # but the words before the pairs are not Generation 3's -- on version 8/9
    # base-16 and base-12 read 15 and 20 on every record, so `drivers` above
    # is not a driver count there. Only the pairs and `laps` are claimed.~~
    # SUPERSEDED 2026-10-12 (lane imd-bgd, second pass): "15 and 20 on every
    # record" was false -- on 7,829 version 9 records (+940, +944) reads
    # (15, 20) on 6,206 and (12, 20), (10, 20), (14, 20), (8, 20), (12, 14),
    # (12, 16) ... on the rest, varying with the event. Their meaning is not
    # established; they are not read.
    words = struct.unpack_from(endian + "%di" % (npairs * 2), blob,
                               offset + base)
    s.sets = [StageSet(STAGE_SETS[k], words[k * 2], words[k * 2 + 1],
                       words[k * 2 + 1] in section_set)
              for k in range(npairs)]
    return s


def build(g):
    """Re-emit the file. **Substituting, not generating**: the header is
    repacked from the model and every byte past it is carried, which is what
    makes a byte-exact round trip a property of the reader rather than a claim
    about an encoder nobody has."""
    endian = g.endian
    out = bytearray()
    out += struct.pack(endian + "2I", g.version, g.reserved)
    for i in range(g.slots):
        out += g.blob[ARRAY_BASE + i * GTID_BYTES:
                      ARRAY_BASE + (i + 1) * GTID_BYTES]
    for off in g.stage_offsets:
        out += struct.pack(endian + "I", off)
    out += struct.pack(endian + "I", g.num_stages)
    for s in g.sections:
        out += struct.pack(endian + "I", s.offset)
    if len(out) != g.header_size:
        raise GameDataError("rebuilt header is %d bytes, read %d"
                            % (len(out), g.header_size))
    return bytes(out) + g.blob[g.header_size:]


#: The record at the head of each section slice, and the module that reads it.
#: **`model.gameplay` owns every one of these** — it recovered the fix-up
#: arithmetic from `CB4GameData::Prepare` and the strides from the loader's own
#: loops, so a record layout stated here as well would be a second owner.
SECTION_READER = "srcsdk.model.gameplay"
