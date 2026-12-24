"""
srcsdk.model.stagehed -- Burnout Revenge `Data/stagehed.bin`, the front end's stage headers.

The file is a `CB4GameDataStruct` header (2,440 bytes, as at the head of every
track's GAMEDATA.BGD) of which only two words are used, followed by
`mnNumStages` copies of `CB4GameStageDataStruct`. Names: 2005-07-14 PS2
prototype debug types. It loads into `eMB_FrontEndStageHeaders`, a 0x55000-byte
block on retail `SLUS_212.42` (f9cce86b...; `CB4MemoryManager::GetBlockSize`
case 20 -> block object +0xE80, sized 0x55000 in `CB4MemoryManagerPS2::Construct`,
same-build), and the front end finds a record by track ID and stage ID
(`CB4MenuChoices::GetGameStageData`, retail 0x00181CD0, name correlated).

    +0x000  muVersionNumber   16 on PS2 and Xbox, 18 on Xbox 360
    +0x008  ID and offset tables of the BGD header: zero in every held file
    +0x968  mnNumStages
    +0x988  records: 1,000 bytes (v16) or 1,008 bytes (v18, Xbox 360)

    record  +0x000 maDrivers[...]      +0x390 mTrackID   +0x398 mStageID
            +0x3A0 mrGold/Silver/BronzeThreshold, +0x3AC mrTimeLimit
            +0x3B0 mnNumDrivers  +0x3B4 mnNumLaps  +0x3B8.. data-set sizes/offsets
            (Xbox 360: every field from mTrackID on sits 8 bytes later)

The words after the thresholds are not the same ones in every version
(`EVENT_WORDS`). Until 2026-12-23 Revenge's three were read in all of them: on
Burnout 3 and Legends the whole number 15 was shown as a time limit of 2.1e-44,
and Dominator's laps were its race time.

Measured: retail PS2 and Xbox, every region: version 16, 221 records, room for
one more inside the shipped size; 212 distinct stage IDs; every stage of
PrgData.bin has a header naming the same track; the 14 headers PrgData never
names are all `US_S7_V1` with Burnout 3-style stage IDs (`0A0100USC2V1` ...).
Each header equals its stage's record in the track's GAMEDATA.BGD except the
data-set offset words (the BGD's are file-relative there), and, for the ten
copies of `F0USK110DEMO`, the medal thresholds and time limit, which differ
per copy while the BGD holds one record. Xbox 360: version 18, 207 records,
198 distinct, none outside PrgData.

Credit: the count at 0x968, the 1,000-byte records from 0x988 and the one
free record were first described by HeartWorthBreaking's independent Burnout 3
-> Revenge PS2 port notes (2026-10-12).
"""
import struct

HEADER = 0x988
COUNT = 0x968
GEOMETRY = {16: (1000, 0), 18: (1008, 8)}

#: The words from +0x3AC to the first data set, by version. 16 and 19 are
#: declared (2005-07-14 and 2007-01-31 debug types), 18 is 16 on Xbox 360. The
#: others are [decoded] against GAMEDATA.BGD, whose record is the same one: on
#: version 7 both words equal the driver and lap counts there on 17 of 17, and
#: on 11 the laps do on 102 of 102 while the PS2 twin gives the other names.
#: None is a word nobody has read the meaning of: 15 and 20 on most records of
#: versions 8 and 9, zero on every record of 11.
EVENT_WORDS = {
    7: ('drivers', 'laps'),
    8: (None, None, 'drivers', 'laps'),
    9: (None, None, 'drivers', 'laps'),
    11: (None, None, 'drivers', 'race_time', 'laps'),
    16: ('time_limit', 'drivers', 'laps'),
    18: ('time_limit', 'drivers', 'laps'),
    19: ('time_limit', 'drivers', 'race_time', 'laps'),
}
#: Where those words begin, from the record (before a version's own shift).
EVENT_AT = 0x3AC


class StageHeaderError(ValueError):
    pass


class StageHeader(object):
    """`time_limit` and `race_time` are None where the version has none.
    `unread` is `[(offset in the record, whole number)]`."""

    __slots__ = ('index', 'offset', 'track_id', 'stage_id', 'gold', 'silver', 'bronze', 'time_limit',
                 'drivers', 'race_time', 'laps', 'unread')

    def __init__(self, blob, i, o, shift, e, version):
        self.index, self.offset = i, o
        base = o + 0x390 + shift
        self.track_id, self.stage_id = struct.unpack_from(e + 'QQ', blob, base)
        self.gold, self.silver, self.bronze = struct.unpack_from(e + '3f', blob, base + 0x10)
        self.time_limit = self.race_time = None
        self.unread = []
        for k, name in enumerate(EVENT_WORDS[version]):
            at = EVENT_AT + shift + 4 * k
            value, = struct.unpack_from(e + ('f' if name == 'time_limit' else 'i'), blob, o + at)
            if name is None:
                self.unread.append((at, value))
            else:
                setattr(self, name, value)


class StageHeaders(object):
    def __init__(self, blob, endian='<'):
        if len(blob) < HEADER:
            raise StageHeaderError('shorter than the 0x988-byte header')
        self.version, = struct.unpack_from(endian + 'I', blob, 0)
        if self.version not in GEOMETRY:
            raise StageHeaderError('version %d: no measured record size' % self.version)
        self.record_size, shift = GEOMETRY[self.version]
        self.count, = struct.unpack_from(endian + 'i', blob, COUNT)
        if not 0 <= self.count or HEADER + self.count * self.record_size > len(blob):
            raise StageHeaderError('%d records of %d bytes do not fit in %d'
                                   % (self.count, self.record_size, len(blob)))
        self.spare = (len(blob) - HEADER) // self.record_size - self.count
        self.records = [StageHeader(blob, i, HEADER + i * self.record_size, shift, endian,
                                    self.version)
                        for i in range(self.count)]

    def find(self, track_id, stage_id):
        """The first header with this track and stage, or None. (Which copy the front end picks
        when a stage has several -- `F0USK110DEMO` has ten -- was not traced.)"""
        for r in self.records:
            if r.track_id == track_id and r.stage_id == stage_id:
                return r
        return None


def read(blob, endian='<'):
    return StageHeaders(blob, endian)
