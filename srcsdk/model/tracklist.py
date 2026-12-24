"""
srcsdk.model.tracklist -- `Tracks/tlist.bin`, the track registry of Burnout Revenge and Dominator.

A 4,096-byte image of the class the game loads it into. Named by each title's
prototype debug types; the loader reads it whole into the game object
(Revenge retail `SLUS_212.42` f9cce86b...: `CB4Game::Prepare`, load site
0x00103864, destination this+0x277A0, size 0x1000; same-build).

    Burnout Revenge  CB4TrackList (2005-07-14 PS2 prototype), 52 slots
        +0x000 mnVersionNumber (4)          +0x004 mnTrackCount
        +0x008 mabTrackIsPointToPoint[52]   +0x0D8 mabTrackIsRightHandDrive[52]
        +0x1A8 mabTrackArePlayerHeadlightsOn[52]
        +0x278 maTrackIDs[52] (GtID)        +0x418 mapTrackStrings[52] (runtime)
    Burnout Dominator  CBoTrackList (2007-01-31 PS2 prototype), 50 slots
        +0x008 mabTrackIsPointToPoint[50]   +0x0D0 mabTrackIsRightHandDrive[50]
        +0x198 maTrackIDs[50]               +0x328 mapTrackStrings[50]
        +0x3F0 mpNextList (runtime)

What the retail code does with it (Revenge, same-build, names correlated through
`rev_ps2_retail_map_v1`): `CB4TrackList::GetTrackIndexFromID` (0x002567A8) is a
linear search, so a track's number is its slot; `CreateTrackPathFromID`
(0x00256588) builds `tracks/` + characters 0-1 + `/` + 3-4 + `_` + 6-7 + `/`
of the decoded ID; `GetTrackLocale` (0x00256848) maps region and the digit at
character 4 to `EB4TrackLocale` (`locale` below, branch for branch).

Measured over every held copy:

* Revenge retail (PS2, Xbox, Xbox 360, all regions; 3 prototypes): 37 tracks,
  `US_K1_V1` .. `AS_S3_V2`; no track is point-to-point; right-hand drive on the
  25 US and EU tracks; player headlights on 3 Asian tracks. Dominator: 25.
* **Bytes past `mnTrackCount` in every array are not zero** -- high-entropy
  leftovers of the tool that wrote the file -- so a reader must stop at the
  count and a writer may not assume zeros there.
* **The Xbox 360 files byte-swap two flag arrays but not the third**: the
  headlight array holds `01 00 00 00` where the swapped arrays hold
  `00 00 00 01`. `read` reports such a word by its low byte.
* The version word does not identify the layout: Burnout 3's tlist (version 4)
  keeps its IDs at 0x408 and the Revenge demos' (version 4) at 0x608. Only the
  two named layouts are read here; anything else is refused by the checks.

S57 Q9 [HeartWorthBreaking, CODE + RT (emu), Revenge SLUS-21242]: the
per-track stats block at 0x01F66900 is also 52 wide, has no bounds check,
and index 52 overwrote other track fields in emulator replay. This reader
refuses a 53rd track before indexing either array. No Revenge TLIST writer
was found in srcsdk/model, srcsdk/codecs, or srcsdk/tools on 2026-10-25;
this is a reader and capacity refusal, not a claim of a working append route.

Credit: the slot count, the three flag columns and the ID array were first
described by HeartWorthBreaking's independent Burnout 3 -> Revenge PS2 port
notes (2026-10-12); the names and the measurements above are SRC's.
"""
import struct

from ..core import gtid

SIZE = 0x1000

LAYOUTS = {
    'revenge': dict(capacity=52, ids=0x278, strings=0x418,
                    flags=(('point_to_point', 0x008), ('right_hand_drive', 0x0D8),
                           ('player_headlights_on', 0x1A8))),
    'dominator': dict(capacity=50, ids=0x198, strings=0x328,
                      flags=(('point_to_point', 0x008), ('right_hand_drive', 0x0D0))),
}

#: EB4TrackLocale, 2005-07-14 PS2 prototype debug info.
LOCALES = ('Detroit', 'Tokyo', 'Rome', 'LosAngeles', 'Montana', 'Florida', 'Switzerland', 'HongKong')
LOCALE_NONE = 8


class TrackListError(ValueError):
    pass


class Track(object):
    __slots__ = ('slot', 'id', 'name', 'flags')

    def __init__(self, slot, value, name, flags):
        self.slot, self.id, self.name, self.flags = slot, value, name, flags

    @property
    def folder(self):
        return folder(self.name)

    @property
    def locale(self):
        return locale(self.name)


class TrackList(object):
    def __init__(self, blob, layout='revenge', endian='<'):
        if layout not in LAYOUTS:
            raise TrackListError('unknown layout %r' % layout)
        if len(blob) != SIZE:
            raise TrackListError('%d bytes; the class is %d' % (len(blob), SIZE))
        L = LAYOUTS[layout]
        self.layout, self.endian = layout, endian
        self.version, self.count = struct.unpack_from(endian + 'ii', blob, 0)
        if not 0 < self.count <= L['capacity']:
            if L['capacity'] == 52 and self.count > L['capacity']:
                raise TrackListError(
                    'a 53rd Revenge track is refused: TLIST and the per-track '
                    'stats block are 52 wide; retail has no index-52 bounds '
                    'check (S57 Q9, HeartWorthBreaking, RT (emu))')
            raise TrackListError('count %d outside 1..%d' % (self.count, L['capacity']))
        self.capacity = L['capacity']
        self.tracks = []
        for i in range(self.count):
            value, = struct.unpack_from(endian + 'Q', blob, L['ids'] + 8 * i)
            try:
                name = gtid.decode(value)
            except gtid.GtIDError:
                raise TrackListError('slot %d: 0x%016X is not a GtID' % (i, value))
            flags = {}
            for key, base in L['flags']:
                raw = blob[base + 4 * i:base + 4 * i + 4]
                word, = struct.unpack(endian + 'I', raw)
                if word not in (0, 1):
                    # the one measured exception: a flag word left in the other byte order
                    other, = struct.unpack(('<' if endian == '>' else '>') + 'I', raw)
                    if other not in (0, 1):
                        raise TrackListError('slot %d: %s word 0x%08X is not a flag' % (i, key, word))
                    word = other
                flags[key] = bool(word)
            self.tracks.append(Track(i, value, name, flags))
        if len(set(t.id for t in self.tracks)) != self.count:
            raise TrackListError('a track ID is listed twice')

    def index(self, name_or_id):
        """`GetTrackIndexFromID`: the slot, or -1."""
        for t in self.tracks:
            if name_or_id in (t.id, t.name):
                return t.slot
        return -1


def read(blob, layout='revenge', endian='<'):
    return TrackList(blob, layout, endian)


def folder(track_id):
    """`CreateTrackPathFromID`: `US_S2_V1` -> `tracks/US/S2_V1/`."""
    t = track_id if isinstance(track_id, str) else gtid.decode(track_id)
    return 'tracks/%s/%s_%s/' % (t[0:2], t[3:5], t[6:8])


def locale(track_id):
    """`CB4TrackList::GetTrackLocale` (Revenge retail 0x00256848), branch for branch.

    The region is the **first character alone** (`GetTrackRegion`, 0x002567E0:
    `U` 0, `E` 1, `A` 2, anything else 3). US: 1 Detroit, 2 Florida,
    3 Los Angeles, 4 Montana. EU: 1 or 2 Rome, 3 Switzerland. AS: 1 Hong Kong,
    2 or 3 Tokyo. Anything else: 8, none.
    """
    t = track_id if isinstance(track_id, str) else gtid.decode(track_id)
    if len(t) < 5 or not t[4].isdigit():
        return LOCALE_NONE
    region, digit = t[0], int(t[4])
    table = {'U': {1: 0, 2: 5, 3: 3, 4: 4}, 'E': {1: 2, 2: 2, 3: 6}, 'A': {1: 7, 2: 1, 3: 1}}
    return table.get(region, {}).get(digit, LOCALE_NONE)
