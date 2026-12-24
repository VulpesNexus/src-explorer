"""
srcsdk.model.prgdata -- `PrgData.bin`, the progression data of Burnout 3 and Burnout Revenge.

Burnout 3
---------
Criterion's class is `CB3ProgressionDataStruct` and its loader-side method is
`CB3ProgressionDataStruct::Fixup(unsigned int)`, the only function of
`B3ProgressionDataStruct.cpp` in the four June 2004 PS2 link maps. On the
NTSC-U Xbox retail image (sha256 9f497acd...) the same fixup is `0x00159710`
with its LTCG helper `0x001596B0`; its only caller loads `Data/PrgData.bin`
(string at 0x003AA368) into a buffer and passes that buffer as both `this`
and the relocation base. Decoded from that disassembly by lane b3 of the
2026-10-11 external-recomp harvest; the external `sp00nznet/burnout3`
prgdata.md (MIT, 79b578dc) described the three strides and was the pointer.

    root     +0x04  item array (file offset)   +0x08  item count
             +0x0C  a second file offset, relocated, not walked
    item     8 bytes  {+0 entry array (file offset), +4 entry count}
    entry    0x18 bytes, +0x10 record array (file offset), +0x14 record count
    record   0x40 bytes, +0x34 a file offset

Every offset is relative to the file start; the loader adds the load address.
What the entries and records mean is not decoded: the walk is the claim.

Measured: valid on all 21 held Burnout 3 instances (four distinct files, PS2
and Xbox; the retail file is byte-identical on every retail disc of both
platforms). `parse` refuses every held Revenge file, whose layout is different:
that file is `parse_revenge`'s.

Burnout Revenge
---------------
`CB4ProgressionDataStruct` and everything under it, **named** by the 2005-07-14
PS2 prototype's debug types and **walked** as the retail `SLUS_212.42`
(sha256 f9cce86b...) walks it. Its fixups, same-build addresses, names
correlated through `rev_ps2_retail_map_v1`:

    0x00257A88  CB4ProgressionDataStruct::FixUp   +0x04 += this; 0x28 x [+0x08]; RevengeMeter at +0x0C
    0x00257928  CB4ChampionshipDataStruct::FixUp  +0x00 += this; 0x48 x [+0x04]
    0x002578B0  CB4ChallengeDataStruct::FixUp     +0x38 += this; 0x18 x [+0x3C]
    0x00257A18  CB4RevengeMeterDataStruct::FixUp  +0x00 += this; 0x18 x [+0x04] (signed)
    0x002579A8  CB4RevengeRankDataStruct::FixUp   +0x00 += this; 0x18 x [+0x04] (signed)

**Every pointer is relative to the start of the struct that holds it** -- not
to the file, as in Burnout 3. That is the whole reason the Burnout 3 walk
refuses these files.

    CB4ProgressionDataStruct (0x18)   +0 mu32VersionNumber, +4 mpChampionships,
        +8 muNumChampionships, +0xC mRevengeMeter {mpRevengeRanks, mnNumRevengeRanks},
        +0x14 muProgresionDataSize (equals the meter's absolute offset on every file)
    CB4ChampionshipDataStruct (0x28)  +0 mpChallenges, +4 muNumChallenges,
        +8 mVehicleUpgradeTable (15 + 15 bytes), 2 pad
    CB4ChallengeDataStruct (0x48)     +0 mEntryRequirement (0x18: mVehicleID GtID,
        meVehicleUpgradeType, meVehicleClass, meVehicleLocale, four u8 counts),
        +0x18 mUniqueChallengeID, +0x20 meType, +0x24 mnRevengePointsThresholdID,
        +0x28 mnRevengePointsRankID, +0x30 mRewardVehicleID, +0x38 mpStages,
        +0x3C muNumStages, +0x40 mxFlags, +0x44 mn8AllowCrashbreaker
    CB4StageDataStruct (0x18)         +0 mTrackID, +8 mStageID, +0x10 meType
        (ENormalOfflineGameModes), +0x14 mx8DirectionFlag, 3 pad
    CB4RevengeRankDataStruct (0x18)   +0 thresholds, +4 count, +8 mnID,
        +0xC mnRevengePointsNeeded, +0x10 mNameID
    CB4RevengeThresholdDataStruct (0x18)  +0 mnID, +4 mnRankID,
        +8 mnRevengePointsNeeded, +0x10 mNameID

Measured over every held Revenge `PrgData.bin` (10 distinct files: version 4
demos, the version 7 prototypes and retail; PS2, Xbox, and big-endian Xbox 360):
every array lies inside the file, none overlaps another, and the arrays tile
the file from 0 with no gap; what follows is zero padding. Retail: 11
championships, 185 challenges, 207 stages, 11 revenge ranks, 76 thresholds.

Three things a reader must know, each measured:

* **`meType` of a stage is read as one byte.** The Xbox 360 files keep the four
  bytes at stage +0x10 in PS2 order (not swapped), so a 32-bit big-endian read
  returns 0x07000000 for a crash stage. Byte +0x10 is the value on every
  platform and the three after it are zero on every file.
* **`mEntryRequirement` +0x14..+0x17 and `mn8AllowCrashbreaker` carry leftover
  text** on most PS2 and Xbox records (fragments such as `<Ch`, `Code`, `leng`
  of the authoring tool's XML), while the Xbox 360 file holds zeros there. They
  are returned raw and never interpreted here.
* **`mxFlags & 8` is a challenge the profile does not list.**
  `CB4ProfileStoredData::UpdateChallengeList` (retail 0x001373B0) skips it
  (`andi v0, v0, 8` at 0x0013741C) and appends each other key once, bounded by
  `sltiu 0x113` (275) at 0x00137480; `profile_keys` reproduces that list. On
  retail the 16 flagged records are the E3 and demo challenges (`SHIPE3 D`,
  `SHIPDEMO`, ...), rank ID 0, in the last championship; 169 keys remain.

Credit: the self-relative layout, the event-record and stage-record fields and
the 275-key bound were first described by HeartWorthBreaking's independent
Burnout 3 -> Revenge PS2 port notes (2026-10-12); this module re-derives each
from SRC's
held images and debug types.
"""
import struct

ITEM = 8
ENTRY = 0x18
RECORD = 0x40
MAX_ITEMS = 64
MAX_ENTRIES = 4096
MAX_RECORDS = 4096


class PrgDataError(ValueError):
    pass


class ProgressionData(object):
    """The relocation graph of one PrgData.bin, as file offsets."""

    def __init__(self, blob, endian='<'):
        self.blob = blob
        self.endian = endian
        u = lambda o: struct.unpack_from(endian + 'I', blob, o)[0]
        ok = lambda p, n=1: 0 <= p and p + n <= len(blob)
        if len(blob) < 16:
            raise PrgDataError('shorter than the 16-byte root')
        self.word0 = u(0)
        self.item_offset, self.item_count, self.second_offset = u(4), u(8), u(12)
        if not (0 < self.item_count <= MAX_ITEMS and ok(self.item_offset, ITEM * self.item_count)):
            raise PrgDataError('item array outside the file')
        if not ok(self.second_offset):
            raise PrgDataError('second root offset outside the file')
        self.items = []
        spans = [(self.item_offset, ITEM * self.item_count)]
        for i in range(self.item_count):
            eo, ec = u(self.item_offset + ITEM * i), u(self.item_offset + ITEM * i + 4)
            if not (ec <= MAX_ENTRIES and ok(eo, ENTRY * ec)):
                raise PrgDataError('item %d: entry array outside the file' % i)
            spans.append((eo, ENTRY * ec))
            entries = []
            for j in range(ec):
                e = eo + ENTRY * j
                ro, rc = u(e + 0x10), u(e + 0x14)
                records = []
                if rc:
                    if not (rc <= MAX_RECORDS and ok(ro, RECORD * rc)):
                        raise PrgDataError('item %d entry %d: record array outside the file' % (i, j))
                    spans.append((ro, RECORD * rc))
                    for k in range(rc):
                        target = u(ro + RECORD * k + 0x34)
                        if not ok(target):
                            raise PrgDataError('record pointer outside the file')
                        records.append((ro + RECORD * k, target))
                entries.append((e, records))
            self.items.append((eo, entries))
        spans.sort()
        for (a, n), (b, _) in zip(spans, spans[1:]):
            if a + n > b:
                raise PrgDataError('arrays overlap at 0x%X' % b)

    @property
    def entry_count(self):
        return sum(len(entries) for _, entries in self.items)

    @property
    def record_count(self):
        return sum(len(records) for _, entries in self.items for _, records in entries)

    def relocation_sites(self):
        """Every word the executable's fixup adds the load base to, in walk order."""
        out = [4]
        for i, (eo, entries) in enumerate(self.items):
            out.append(self.item_offset + ITEM * i)
            for e, records in entries:
                out.append(e + 0x10)
                out.extend(r + 0x34 for r, _ in records)
        out.append(12)
        return out


def parse(blob, endian='<'):
    """The Burnout 3 walk. Refuses a Revenge file; that is `parse_revenge`'s."""
    return ProgressionData(blob, endian)


# --------------------------------------------------------------------------
# Burnout Revenge: CB4ProgressionDataStruct
# --------------------------------------------------------------------------

REV_ROOT = 0x18
REV_CHAMPIONSHIP = 0x28
REV_CHALLENGE = 0x48
REV_STAGE = 0x18
REV_RANK = 0x18
REV_THRESHOLD = 0x18
REV_MAX = 4096

#: `UpdateChallengeList`'s bound on the profile's key table: `sltiu 0x113` at
#: retail 0x00137480; also the width of `man8ChallengeMedal`,
#: `man8ChallengeRating` and `maChallengeList` in the prototype's debug types.
PROFILE_KEY_CAPACITY = 275

#: `mxFlags` bit the profile's challenge list skips (retail 0x0013741C).
FLAG_NOT_IN_PROFILE = 8

#: EChallengeType, 2005-07-14 PS2 prototype debug info.
CHALLENGE_TYPES = {
    0: 'None', 1: 'Race', 2: 'Crash', 3: 'RoadRage', 4: 'TrafficAttack', 5: 'Eliminator',
    6: 'BurningLap', 7: 'GrandPrix', 8: 'CrashTour', 9: 'CrashbreakerRace', 10: 'PreviewLap',
}

#: ENormalOfflineGameModes, same source. Traffic Attack challenges run in
#: mode 4, which Criterion's enum calls `eNormalOfflineGameModeRevenge`.
STAGE_MODES = {
    0: 'SingleRace', 1: 'LapEliminator', 2: 'BattleRace', 3: 'RoadRage', 4: 'Revenge',
    5: 'BurningLap', 6: 'Survival', 7: 'Crash',
}


class Stage(object):
    __slots__ = ('offset', 'track_id', 'stage_id', 'mode', 'direction', 'raw_tail')

    def __init__(self, blob, o, e):
        self.offset = o
        self.track_id, self.stage_id = struct.unpack_from(e + 'QQ', blob, o)
        self.mode = blob[o + 0x10]
        self.raw_tail = bytes(blob[o + 0x11:o + 0x14] + blob[o + 0x15:o + 0x18])
        self.direction = blob[o + 0x14]


class Challenge(object):
    __slots__ = ('offset', 'vehicle_id', 'upgrade_type', 'vehicle_class', 'vehicle_locale',
                 'requirement_bytes', 'unique_id', 'type', 'threshold_id', 'rank_id', 'reward_vehicle_id',
                 'flags', 'allow_crashbreaker_raw', 'stages')

    def __init__(self, blob, o, e):
        self.offset = o
        self.vehicle_id, = struct.unpack_from(e + 'Q', blob, o)
        self.upgrade_type, self.vehicle_class, self.vehicle_locale = struct.unpack_from(e + 'IIi', blob, o + 8)
        self.requirement_bytes = bytes(blob[o + 0x14:o + 0x18])
        self.unique_id, = struct.unpack_from(e + 'Q', blob, o + 0x18)
        self.type, self.threshold_id, self.rank_id = struct.unpack_from(e + 'IiI', blob, o + 0x20)
        self.reward_vehicle_id, = struct.unpack_from(e + 'Q', blob, o + 0x30)
        self.flags, = struct.unpack_from(e + 'i', blob, o + 0x40)
        self.allow_crashbreaker_raw = blob[o + 0x44]
        self.stages = []

    @property
    def in_profile(self):
        return not (self.flags & FLAG_NOT_IN_PROFILE)


class Championship(object):
    __slots__ = ('offset', 'upgrade_table', 'challenges')

    def __init__(self, blob, o):
        self.offset = o
        self.upgrade_table = bytes(blob[o + 8:o + 0x26])
        self.challenges = []


class RevengeRank(object):
    __slots__ = ('offset', 'id', 'points_needed', 'name_id', 'thresholds')

    def __init__(self, blob, o, e):
        self.offset = o
        self.id, self.points_needed = struct.unpack_from(e + 'ii', blob, o + 8)
        self.name_id, = struct.unpack_from(e + 'Q', blob, o + 0x10)
        self.thresholds = []


class RevengeThreshold(object):
    __slots__ = ('offset', 'id', 'rank_id', 'points_needed', 'name_id')

    def __init__(self, blob, o, e):
        self.offset = o
        self.id, self.rank_id, self.points_needed = struct.unpack_from(e + 'iii', blob, o)
        self.name_id, = struct.unpack_from(e + 'Q', blob, o + 0x10)


class RevengeProgressionData(object):
    """One Burnout Revenge PrgData.bin, walked as the executable's fixups walk it."""

    def __init__(self, blob, endian=None):
        if len(blob) < REV_ROOT:
            raise PrgDataError('shorter than the 0x18-byte CB4ProgressionDataStruct')
        e = endian or detect_endian(blob)
        self.blob, self.endian = blob, e
        u = lambda o: struct.unpack_from(e + 'I', blob, o)[0]
        s = lambda o: struct.unpack_from(e + 'i', blob, o)[0]
        n = len(blob)
        spans = [(0, REV_ROOT, 'root')]

        def array(base, field, count, stride, what):
            if not 0 <= count <= REV_MAX:
                raise PrgDataError('%s: count %d' % (what, count))
            start = base + u(field)
            if count and not (0 <= start and start + count * stride <= n):
                raise PrgDataError('%s: 0x%X x %d outside the file' % (what, start, count))
            if count:
                spans.append((start, count * stride, what))
            return start

        self.version = u(0)
        self.size_field = u(0x14)
        self.relocations = [4]
        self.championships = []
        ca = array(0, 4, u(8), REV_CHAMPIONSHIP, 'championships')
        for i in range(u(8)):
            c = ca + REV_CHAMPIONSHIP * i
            champ = Championship(blob, c)
            self.relocations.append(c)
            xa = array(c, c, u(c + 4), REV_CHALLENGE, 'challenges of championship %d' % i)
            for j in range(u(c + 4)):
                x = xa + REV_CHALLENGE * j
                ch = Challenge(blob, x, e)
                self.relocations.append(x + 0x38)
                sa = array(x, x + 0x38, u(x + 0x3C), REV_STAGE, 'stages of challenge %d.%d' % (i, j))
                ch.stages = [Stage(blob, sa + REV_STAGE * k, e) for k in range(u(x + 0x3C))]
                champ.challenges.append(ch)
            self.championships.append(champ)
        self.meter_offset = 0xC + u(0xC)
        self.relocations.append(0xC)
        self.ranks = []
        ra = array(0xC, 0xC, s(0x10), REV_RANK, 'revenge ranks')
        for i in range(max(0, s(0x10))):
            r = ra + REV_RANK * i
            rank = RevengeRank(blob, r, e)
            self.relocations.append(r)
            ta = array(r, r, s(r + 4), REV_THRESHOLD, 'thresholds of rank %d' % i)
            rank.thresholds = [RevengeThreshold(blob, ta + REV_THRESHOLD * k, e) for k in range(max(0, s(r + 4)))]
            self.ranks.append(rank)
        spans.sort()
        for (a, la, wa), (b, _, wb) in zip(spans, spans[1:]):
            if a + la > b:
                raise PrgDataError('%s overlaps %s at 0x%X' % (wa, wb, b))
        self.data_end = max(a + la for a, la, _ in spans)
        self.gaps = sum(1 for (a, la, _), (b, _, _) in zip(spans, spans[1:]) if a + la != b)

    def challenges(self):
        for c in self.championships:
            for x in c.challenges:
                yield x

    def stages(self):
        for x in self.challenges():
            for t in x.stages:
                yield t

    @property
    def challenge_count(self):
        return sum(len(c.challenges) for c in self.championships)

    @property
    def stage_count(self):
        return sum(len(x.stages) for x in self.challenges())

    def profile_keys(self):
        """The profile's challenge-key table as `UpdateChallengeList` builds it.

        Walk order, flag-8 challenges skipped, each key once, at most
        `PROFILE_KEY_CAPACITY` (the executable drops further keys silently).
        A save is checked against this order, so inserting a challenge
        anywhere but after the last listed one renumbers every later key.
        """
        out = []
        for x in self.challenges():
            if x.in_profile and x.unique_id not in out and len(out) < PROFILE_KEY_CAPACITY:
                out.append(x.unique_id)
        return out


def detect_endian(blob):
    """'<' or '>' from the version word: small on every held file (4 or 7)."""
    le, be = struct.unpack_from('<I', blob, 0)[0], struct.unpack_from('>I', blob, 0)[0]
    if le < 0x100 <= be:
        return '<'
    if be < 0x100 <= le:
        return '>'
    raise PrgDataError('cannot tell the byte order from version word 0x%08X' % le)


def parse_revenge(blob, endian=None):
    """The Burnout Revenge walk. Refuses every held Burnout 3 and Legends file."""
    return RevengeProgressionData(blob, endian)
