"""srcsdk.codecs.inputreplay — Burnout 1 and Burnout 2 **input** replays.

One format family, five file roles, 404 corpus files (104 Burnout 1, 300
Burnout 2):

  ========================================  =====  =======  ================
  file                                      title  version  population
  ========================================  =====  =======  ================
  ``TRACKS/REPLAY<n><N|P>[OLD].DAT``        B1     16       104
  ``TRACKS/<T>/REPLAY.DAT``                 B2     32       8 (demos, protos)
  ``TRACKS/FORWARD/<T>/L<n>REPLAY.DAT``     B2     32       20
  ``.../DREPLAY<N|P>[XBOX|GCN].DAT``        B2     32       104
  ``.../L<n>INTRO<N|P>[GCN].DAT``           B2     32       168
  ========================================  =====  =======  ================

**What these files are not.** They hold no car positions, orientations or
camera keys. They are what the player's pad did, one record per simulation
tick, and the engine re-drives the race from them: the Burnout 2 simulation is
fixed-step (`CTimer::NextFrame` selects 1/60 or 1/50 s from four constants and
reads no clock — `Reversing/Documentation/COMPETITION_VERIFICATION_PROTOCOL.md`
§3.1), so a path exists only by re-running the physics. The SDK has no such
simulator, so **a spatial path is not decodable from these bytes**; that is a
property of the format, stated by its own types, not a gap in this reader.

The census labels ``L<n>INTRO<N|P>.DAT`` "level intro camera". That label is
wrong, and the bytes say so: all 168 carry the replay header (``Version ==
32``, ``size == 32 + 6 * NumFrames`` exactly) and every one has ``GameMode ==
15``, which the Aug 5 DWARF's ``EGameMode`` names ``eGAMEMODE_DRIVINGLESSON``
[decoded]. The retail executable's path table lists ``%sL%dIntroN.dat`` beside
``%sReplay.dat`` and ``%sDReplayN.dat`` [observed, SLUS_204.97 retail at
0x208c4f..0x208cb0]. So they are **driving-lesson intro recordings**: inputs
the engine plays to demonstrate a lesson. That they are consumed by
`CReplay` like the others is inferred from the shared path table and the
shared header; the call site was not traced. The lesson's camera
(`CRaceIntroFrame`: quaternion, position, FOV) is a different structure and is
not in these files.

Layouts, from the debug types
-----------------------------
Burnout 2 (Aug 5 2002 DWARF, `Race/CReplay.cpp`)::

    t_REPLAY_HEADER  32 bytes  Version, NumFrames, GameMode (schar),
                               Track (schar), CarID schar[4] at +10,
                               Color RwRGBA[4] at +14, 2 bytes to +32
    ReplayFrame       6 bytes  left, right, accel, brake (uchar),
                               gears (schar), hash (uchar)

Burnout 1 (2001-09-12 PAL prototype DWARF)::

    t_REPLAY_HEADER  20 bytes  Version, NumFrames, GameMode, Track,
                               CarID schar[4] at +10, Color schar[4] at +14
    ReplayFrame      10 bytes  left, right, accel, brake, gears,
                               carpos uchar[4], hash

**No corpus file uses the 10-byte Burnout 1 frame.** The prototype ships no
replay, and all 104 Burnout 1 files satisfy ``size == 20 + 6 * k`` with
``k >= NumFrames`` [observed]: the shipping frame is six bytes, the Burnout 2
layout without ``carpos`` (inferred from the size arithmetic and the Burnout 2
type; the field order of the six is the Burnout 2 DWARF's). Version 16 sits in
the slot Burnout 2 fills with 32.

Two measured irregularities
---------------------------
* **Stale frames after ``NumFrames``** (Burnout 1, 9 Xbox files). The file
  holds ``k > NumFrames`` whole frames; the surplus reads as ordinary frames
  (accelerator at 255, the gear bit set) [observed]. The game plays
  ``NumFrames`` (the B1 `CReplay` carries `mNumFrames`); the surplus is
  carried and reported, never played. Reading it as a recording buffer the
  save did not clear is inferred.
* **Xbox-recorded Burnout 2 headers put ``CarID`` at +12, not +10** (72
  files: the 2003-03-28 prototype and both AC-025 retail discs). Bytes +10 and
  +11 are uninitialized stack (``51 bf``, ``93 3f``) and the four colors fill
  +16..+31 with their alpha bytes at +19/+23/+27/+31 [observed]. The PS2 and
  GameCube files match the DWARF (+10, colors to +30). The codec picks the
  layout whose four color alpha bytes are all 0xFF, which separates the two on
  every corpus file (the test proves it), and names the layout it used.

Byte order: GameCube writes ``Version`` and ``NumFrames`` big-endian; the
codec decides by which reading yields a known version and a frame count the
file size can hold, never by platform name.

Enumerations are named from the debug builds (`EGameMode`, `ETrackID`,
`ECarID`; Aug 5 for Burnout 2, 2001-09-12 for Burnout 1). **Whether retail
renumbered any of them is unmeasured**, so every name is printed beside its
number and labeled with the build it came from.

Read-only (no `build()`): a byte-exact writer would be trivial, but nothing
the engine accepts has been proven, and an input edit is a desync unless the
whole race is re-simulated.

Stdlib-only.
"""
import os
import re
import struct

from .base import Codec, register
from ..core import outline as outline_mod
from ..core import preview, provenance
from ..core.outline import OutlineNode
from ..validate.framework import Checker

VERSION_B1 = 16
VERSION_B2 = 32
HEADER = {VERSION_B1: 20, VERSION_B2: 32}
FRAME = 6
#: CReplay's buffer cap in the Aug 5 build (0x10AAA ticks, CVP §3.2).
MAX_FRAMES = 0x10AAA

#: Debug-build enumerations, transcribed from the DWARF (scratch probe over
#: `bin.dwarf1`, 2026-10-23). Keyed by header version.
GAME_MODES = {
    VERSION_B2: (
        "eGAMEMODE_FRONTEND", "eGAMEMODE_ONEPLAYERRACE",
        "eGAMEMODE_ONEPLAYERGRANDPRIX", "eGAMEMODE_ONEPLAYERPURSUIT",
        "eGAMEMODE_ONEPLAYERCHAMPIONSHIPPURSUIT", "eGAMEMODE_ONEPLAYERFACEOFF",
        "eGAMEMODE_ONEPLAYERCHAMPIONSHIPFACEOFF", "eGAMEMODE_ONEPLAYERCRASH",
        "eGAMEMODE_ONEPLAYERTIMEATTACK", "eGAMEMODE_ONEPLAYERFREERUN",
        "eGAMEMODE_TWOPLAYERSSRACE", "eGAMEMODE_TWOPLAYERSSFACEOFF",
        "eGAMEMODE_TWOPLAYERSSPURSUIT", "eGAMEMODE_TURNBASEDGAME",
        "eGAMEMODE_TURNBASEDCRASH", "eGAMEMODE_DRIVINGLESSON",
        "eGAMEMODE_ILINKRACE", "eGAMEMODE_ILINKFREERUN", "eGAMEMODE_CREDITS",
        "eGAMEMODE_DEMOLOOP", "eGAMEMODE_CARVIEWER"),
    VERSION_B1: (
        "eGAMEMODE_NONE", "eGAMEMODE_SINGLEPLAYER",
        "eGAMEMODE_HEADTOHEAD_EASY", "eGAMEMODE_HEADTOHEAD_MEDIUM",
        "eGAMEMODE_HEADTOHEAD_HARD", "eGAMEMODE_CHAMPIONSHIP",
        "eGAMEMODE_DUEL", "eGAMEMODE_SURVIVAL", "eGAMEMODE_TIMEATTACK",
        "eGAMEMODE_FIREENGINE"),
}
TRACKS = {
    VERSION_B2: (
        "eTRACK_CITY_LONG", "eTRACK_AIRPORT_SHORT", "eTRACK_AIRPORT_LONG",
        "eTRACK_DESERT_SHORT", "eTRACK_DESERT_LONG", "eTRACK_FREEWAY_SHORT",
        "eTRACK_FREEWAY_LONG", "eTRACK_COAST_SHORT", "eTRACK_COAST_LONG",
        "eTRACK_MOUNTAIN_SHORT", "eTRACK_MOUNTAIN_LONG", "eTRACK_PTP_1",
        "eTRACK_PTP_2", "eTRACK_PTP_3", "eTRACK_CITY_LONG_REV",
        "eTRACK_AIRPORT_SHORT_REV", "eTRACK_AIRPORT_LONG_REV",
        "eTRACK_DESERT_SHORT_REV", "eTRACK_DESERT_LONG_REV",
        "eTRACK_FREEWAY_SHORT_REV", "eTRACK_FREEWAY_LONG_REV",
        "eTRACK_COAST_SHORT_REV", "eTRACK_COAST_LONG_REV",
        "eTRACK_MOUNTAIN_SHORT_REV", "eTRACK_MOUNTAIN_LONG_REV",
        "eTRACK_PTP_1_REV", "eTRACK_PTP_2_REV", "eTRACK_PTP_3_REV"),
    VERSION_B1: (
        "eTRACK_USA2", "eTRACK_USA2REV", "eTRACK_USA3", "eTRACK_USA3REV",
        "eTRACK_USA4", "eTRACK_USA4REV", "eTRACK_USA5REV", "eTRACK_USAM",
        "eTRACK_USAMREV", "eTRACK_EUROPE2", "eTRACK_EUROPE2REV",
        "eTRACK_EUROPE3", "eTRACK_EUROPE3REV", "eTRACK_EUROPE4",
        "eTRACK_EUROPEM", "eTRACK_EUROPEMREV"),
}
CARS = {
    VERSION_B2: (
        "eCAR_COMPACT", "eCAR_COUPE", "eCAR_SPORT", "eCAR_ROADSTER",
        "eCAR_PICKUP", "eCAR_MUSCLE", "eCAR_SUV", "eCAR_COMPACT_CS",
        "eCAR_COUPE_CS", "eCAR_SPORT_CS", "eCAR_ROADSTER_CS",
        "eCAR_PICKUP_CS", "eCAR_MUSCLE_CS", "eCAR_SUV_CS", "eCAR_POLICE",
        "eCAR_HOTROD", "eCAR_OVALRACER", "eCAR_JAPANESE_MUSCLE",
        "eCAR_SUPER", "eCAR_CLASSIC", "eCAR_GANGSTER",
        "eCAR_DRIVING_SCHOOL"),
    VERSION_B1: (
        "eCAR_COMPACT", "eCAR_COUPE", "eCAR_HARDTOP", "eCAR_MUSCLE",
        "eCAR_JAPMUSCLE", "eCAR_LUXURY", "eCAR_PICKUP", "eCAR_LORRY",
        "eCAR_FIREENGINE", "eCAR_BUS"),
}
ENUM_SOURCE = {VERSION_B2: "Burnout 2 2002-08-05 prototype DWARF",
               VERSION_B1: "Burnout 1 2001-09-12 prototype DWARF"}

#: Header layouts. `cars` is the CarID offset, `colors` the color block's.
LAYOUT_DWARF = "dwarf"          # CarID at +10, as the debug type declares
LAYOUT_XBOX = "xbox-recorded"   # CarID at +12 (Burnout 2 Xbox discs)
_LAYOUTS = {LAYOUT_DWARF: (10, 14), LAYOUT_XBOX: (12, 16)}

#: The role a file name gives, for the outline only. Content decides the
#: format; the name only says which of the five uses this recording serves.
_ROLES = (
    (re.compile(r"^l(\d)intro([np])"), "driving-lesson intro recording"),
    (re.compile(r"^l(\d)replay"), "driving-lesson replay"),
    (re.compile(r"^dreplay([np])"), "attract-mode demo replay"),
    (re.compile(r"^replay(\d)([np])(old)?\."), "attract-mode demo replay"),
    (re.compile(r"^replay\."), "race replay"),
)

CLAIMS = (
    provenance.Claim(
        "inputreplay.header",
        "A replay opens with t_REPLAY_HEADER: Version, NumFrames, GameMode, "
        "Track, CarID[4], Color[4] (20 bytes in Burnout 1, 32 in Burnout 2).",
        provenance.SUP, ("Burnout 1", "Burnout 2"),
        "Both DWARF types (2001-09-12 B1, 2002-08-05 B2); every corpus file "
        "(404) carries version 16 or 32 and a NumFrames its size holds.",
        "python -m unittest srcsdk.tests.test_inputreplay",
        witnesses=(provenance.BURNOUT, provenance.REVERSED)),
    provenance.Claim(
        "inputreplay.frame",
        "Each tick is a 6-byte ReplayFrame: left, right, accel, brake, "
        "gears, hash.",
        provenance.SUP, ("Burnout 1", "Burnout 2"),
        "Burnout 2 DWARF; Burnout 1 by size arithmetic on all 104 files "
        "(its DWARF frame is 10 bytes and no shipped file uses it).",
        "python -m unittest srcsdk.tests.test_inputreplay",
        witnesses=(provenance.BURNOUT, provenance.REVERSED)),
    provenance.Claim(
        "inputreplay.no-positions",
        "A replay holds pad input, not positions: a path needs the engine's "
        "physics re-run on these inputs.",
        provenance.SUP, ("Burnout 1", "Burnout 2"),
        "ReplayFrame declares no position; the fixed-step simulation and "
        "the gCRBHash per-tick fingerprint (CVP section 3).",
        "", witnesses=(provenance.BURNOUT, provenance.REVERSED)),
    provenance.Claim(
        "inputreplay.xbox-layout",
        "Xbox-recorded Burnout 2 headers place CarID at +12 and the colors "
        "at +16..+31.",
        provenance.INF, ("Burnout 2 Xbox",),
        "Observed on 72 files: alpha bytes 0xFF at +19/+23/+27/+31 and "
        "uninitialized bytes at +10/+11. No Xbox debug type was read.",
        "python -m unittest srcsdk.tests.test_inputreplay",
        witnesses=(provenance.REVERSED, provenance.INFERENCE)),
    provenance.Claim(
        "inputreplay.lesson",
        "L<n>INTRO and L<n>REPLAY files are driving-lesson recordings "
        "(GameMode 15), not intro camera paths.",
        provenance.SUP, ("Burnout 2",),
        "GameMode 15 = eGAMEMODE_DRIVINGLESSON (Aug 5 DWARF) on all 188; "
        "the replay size rule holds on all 188.",
        "python -m unittest srcsdk.tests.test_inputreplay",
        witnesses=(provenance.BURNOUT, provenance.REVERSED)),
)


class Header(object):
    __slots__ = ("version", "num_frames", "game_mode", "track", "car_ids",
                 "colors", "layout", "endian", "size", "slack")

    def __init__(self, **kw):
        for k in self.__slots__:
            setattr(self, k, kw.get(k))

    @property
    def generation(self):
        return "Burnout 1" if self.version == VERSION_B1 else "Burnout 2"


class InputReplay(object):
    """A decoded replay: header, the played frames, and any stale surplus."""

    __slots__ = ("header", "frames", "stale", "size", "role", "region")

    def __init__(self, header, frames, stale, size, role="", region=""):
        self.header = header
        self.frames = frames        # bytes, 6 * NumFrames
        self.stale = stale          # bytes past NumFrames (whole frames)
        self.size = size
        self.role = role
        self.region = region

    @property
    def num_frames(self):
        return len(self.frames) // FRAME

    @property
    def stale_frames(self):
        return len(self.stale) // FRAME

    def frame(self, i):
        f = self.frames[FRAME * i:FRAME * i + FRAME]
        left, right, accel, brake = f[0], f[1], f[2], f[3]
        gears = f[4] - 256 if f[4] > 127 else f[4]
        return {"tick": i, "left": left, "right": right, "accel": accel,
                "brake": brake, "gears": gears, "hash": f[5],
                "steer": (right - left) / 255.0}

    def iter_frames(self):
        for i in range(self.num_frames):
            yield self.frame(i)

    def channel_stats(self):
        """Per-channel measurements over the played frames."""
        out = {}
        n = self.num_frames
        if not n:
            return out
        for k, name in enumerate(("left", "right", "accel", "brake",
                                  "gears", "hash")):
            vals = self.frames[k::FRAME]
            out[name] = {"min": min(vals), "max": max(vals),
                         "distinct": len(set(vals)),
                         "nonzero": sum(1 for v in vals if v)}
        both = sum(1 for i in range(n)
                   if self.frames[FRAME * i] and self.frames[FRAME * i + 1])
        out["left_and_right_same_tick"] = both
        return out

    @property
    def tick_rate(self):
        """60 or 50 Hz when the file name states the region, else None."""
        return {"N": 60, "P": 50}.get(self.region)

    def to_dict(self, frames=True):
        h = self.header
        d = {"format": "input replay", "generation": h.generation,
             "version": h.version, "num_frames": h.num_frames,
             "game_mode": h.game_mode, "track": h.track,
             "car_ids": list(h.car_ids), "colors": [list(c) for c in h.colors],
             "header_layout": h.layout, "byte_order":
             "big" if h.endian == ">" else "little",
             "stale_frames": self.stale_frames, "role": self.role,
             "region": self.region,
             "enum_names_from": ENUM_SOURCE[h.version],
             "game_mode_name": enum_name(GAME_MODES, h.version, h.game_mode),
             "track_name": enum_name(TRACKS, h.version, h.track),
             "car_names": [enum_name(CARS, h.version, c) for c in h.car_ids],
             "positions": None,
             "positions_note": "not in the file: a replay is pad input; a "
                               "path needs the engine's physics re-run"}
        if frames:
            d["frames"] = list(self.iter_frames())
        return d


def enum_name(table, version, value):
    names = table.get(version, ())
    if value == -1:
        return "none (-1)"
    if 0 <= value < len(names):
        return names[value]
    return "out of range"


def _schar(v):
    return v - 256 if v > 127 else v


def read_header(blob, whole=True):
    """Decode the header, deciding byte order by content. Raises ValueError.

    `whole=False` skips the size checks, for a window that may end before
    the frames do (the corpus's longest replay is 67,700 bytes)."""
    if len(blob) < 8:
        raise ValueError("%d bytes is too short for a replay header (8 bytes "
                         "of version and frame count at least)" % len(blob))
    for endian in ("<", ">"):
        version, num = struct.unpack_from(endian + "ii", blob)
        if version in HEADER:
            break
    else:
        raise ValueError(
            "the first word is neither 16 (Burnout 1) nor 32 (Burnout 2) in "
            "either byte order, so this is not a t_REPLAY_HEADER")
    hsize = HEADER[version]
    if len(blob) < hsize:
        raise ValueError("a version-%d replay header is %d bytes and the file "
                         "has %d" % (version, hsize, len(blob)))
    if num < 0 or num > MAX_FRAMES:
        raise ValueError("NumFrames %d is outside 0..%d, the engine's replay "
                         "buffer" % (num, MAX_FRAMES))
    body = len(blob) - hsize
    if whole and body < FRAME * num:
        raise ValueError("NumFrames says %d ticks (%d bytes) and only %d "
                         "bytes follow the header: truncated"
                         % (num, FRAME * num, body))
    if whole and body % FRAME:
        raise ValueError("%d bytes follow the header, not a whole number of "
                         "6-byte frames" % body)
    if version == VERSION_B1:
        layout = LAYOUT_DWARF
        cars = tuple(_schar(b) for b in blob[10:14])
        colors = tuple((_schar(b),) for b in blob[14:18])
        slack = bytes(blob[18:20])
    else:
        alphas = {name: sum(1 for k in range(4)
                            if blob[off[1] + 4 * k + 3] == 0xFF)
                  for name, off in _LAYOUTS.items()}
        layout = (LAYOUT_XBOX if alphas[LAYOUT_XBOX] > alphas[LAYOUT_DWARF]
                  else LAYOUT_DWARF)
        coff, koff = _LAYOUTS[layout]
        cars = tuple(_schar(b) for b in blob[coff:coff + 4])
        colors = tuple(tuple(blob[koff + 4 * k:koff + 4 * k + 4])
                       for k in range(4))
        slack = bytes(blob[10:12] if layout == LAYOUT_XBOX else blob[30:32])
    return Header(version=version, num_frames=num, game_mode=_schar(blob[8]),
                  track=_schar(blob[9]), car_ids=cars, colors=colors,
                  layout=layout, endian=endian, size=hsize, slack=slack)


def role_of(source):
    """`(role, region)` from a file name, or ("", "")."""
    name = os.path.basename(str(source or "")).lower()
    for pat, role in _ROLES:
        m = pat.match(name)
        if m:
            region = ""
            for g in m.groups():
                if g in ("n", "p"):
                    region = g.upper()
            return role, region
    return "", ""


def parse(blob, source=""):
    blob = bytes(blob)
    h = read_header(blob)
    start = h.size
    end = start + FRAME * h.num_frames
    role, region = role_of(source)
    return InputReplay(h, blob[start:end], blob[end:], len(blob), role,
                       region)


# ---- preview: a strip chart, because the recording is a time series ------
_W, _H = 1024, 200
_BG = (24, 26, 30, 255)
_GRID = (60, 64, 72, 255)
_STEER = (90, 170, 255, 255)
_ACCEL = (90, 210, 120, 255)
_BRAKE = (240, 96, 80, 255)
_GEAR = (230, 200, 90, 255)


def chart_rgba(rep, width=_W, height=_H):
    """Steering (top band), accelerator and brake (middle), gear bit
    (bottom), one column per time bucket. Pure Python, RGBA8888."""
    px = bytearray(_BG * (width * height))
    bands = ((0, 80), (84, 164), (168, height))

    def put(x, y, c):
        if 0 <= x < width and 0 <= y < height:
            o = 4 * (y * width + x)
            px[o:o + 4] = bytes(c)

    for top, bot in bands:
        for x in range(width):
            put(x, bot - 1, _GRID)
    mid = (bands[0][0] + bands[0][1]) // 2
    for x in range(width):
        put(x, mid, _GRID)
    n = rep.num_frames
    if not n:
        return bytes(px)
    f = rep.frames
    for x in range(width):
        a = x * n // width
        b = max(a + 1, (x + 1) * n // width)
        steer = [(f[6 * i + 1] - f[6 * i]) for i in range(a, b)]
        acc = [f[6 * i + 2] for i in range(a, b)]
        brk = [f[6 * i + 3] for i in range(a, b)]
        gear = any(f[6 * i + 4] for i in range(a, b))
        for v in (min(steer), max(steer)):
            y = mid - int(v * 38 / 255.0)
            lo, hi = sorted((mid, y))
            for yy in range(lo, hi + 1):
                put(x, yy, _STEER)
        ya = bands[1][1] - 2 - int(max(acc) * 76 / 255.0)
        put(x, ya, _ACCEL)
        put(x, ya + 1, _ACCEL)
        yb = bands[1][1] - 2 - int(max(brk) * 76 / 255.0)
        if max(brk):
            put(x, yb, _BRAKE)
            put(x, yb + 1, _BRAKE)
        if gear:
            for yy in range(bands[2][0] + 8, bands[2][1] - 8):
                put(x, yy, _GEAR)
    return bytes(px)


@register
class InputReplayCodec(Codec):
    name = "inputreplay"
    weak_ext = (".dat",)
    platform = "any"
    title = "Input replay (pad recording)"
    claims = CLAIMS
    schema = "t_REPLAY_HEADER"

    def sniff(self, blob):
        try:
            # A window shorter than the file cannot be size-checked; a
            # whole small file can, and must be.
            windowed = len(blob) >= (1 << 16)
            h = read_header(bytes(blob[:64]) if windowed else bytes(blob),
                            whole=not windowed)
        except (ValueError, struct.error):
            return False
        # A window may hold less than the frames; the version, a sane count
        # and a known game mode are the content test.
        names = GAME_MODES[h.version]
        return 0 <= h.game_mode < len(names)

    def parse(self, blob, ctx=None):
        return parse(blob, (ctx.source if ctx else "") or "")

    def validate(self, obj, ctx=None):
        c = Checker(self.name)
        h = obj.header
        c.error(0 <= h.game_mode < len(GAME_MODES[h.version]), "GAME_MODE",
                "GameMode %d is outside the %s's EGameMode"
                % (h.game_mode, ENUM_SOURCE[h.version]),
                claim="inputreplay.header")
        c.warn(h.track == -1 or 0 <= h.track < len(TRACKS[h.version]),
               "TRACK", "Track %d is outside the debug build's ETrackID"
               % h.track, claim="inputreplay.header")
        for k, car in enumerate(h.car_ids):
            c.warn(car == -1 or 0 <= car < len(CARS[h.version]), "CAR",
                   "CarID[%d] = %d is outside the debug build's ECarID"
                   % (k, car), claim="inputreplay.header")
        stats = obj.channel_stats()
        if stats:
            c.warn(stats["left_and_right_same_tick"] == 0, "STEER_BOTH",
                   "%d ticks press left and right at once; the recorder "
                   "splits one analog axis into two halves"
                   % stats["left_and_right_same_tick"],
                   claim="inputreplay.frame")
        if obj.stale:
            c.note("STALE_FRAMES",
                   "%d whole frames follow NumFrames; carried, never played"
                   % obj.stale_frames, claim="inputreplay.frame")
        c.note("NO_POSITIONS",
               "the file holds pad input only; car positions and camera "
               "paths come from re-running the race and are not decodable "
               "here", claim="inputreplay.no-positions")
        rep = c.done()
        rep.stats.update(frames=obj.num_frames, stale_frames=obj.stale_frames)
        return rep

    def outline(self, obj, ctx=None):
        h = obj.header
        v = h.version
        rate = obj.tick_rate
        dur = ("%s at %d Hz (rate from the file name's N/P)"
               % (preview.format_duration(obj.num_frames / float(rate)), rate)
               if rate else "unmeasured (no N/P in the name)")
        fields = [
            ("generation", "%s (version %d) [decoded]" % (h.generation, v)),
            ("role", (obj.role or "unnamed") + " (from the file name)"),
            ("byte order", "big-endian" if h.endian == ">" else
             "little-endian"),
            ("ticks", "%d [decoded]" % h.num_frames),
            ("duration", dur),
            ("game mode", "%d = %s (%s)" % (h.game_mode, enum_name(
                GAME_MODES, v, h.game_mode), ENUM_SOURCE[v])),
            ("track", "%d = %s (%s; retail numbering unmeasured)"
             % (h.track, enum_name(TRACKS, v, h.track), ENUM_SOURCE[v])),
            ("cars", ", ".join("%d %s" % (c, enum_name(CARS, v, c))
                               for c in h.car_ids)),
            ("colors", ", ".join(
                "#%02x%02x%02x%02x" % c if len(c) == 4 else "index %d" % c[0]
                for c in h.colors)),
            ("header layout", "%s (CarID at +%d)"
             % (h.layout, _LAYOUTS.get(h.layout, (10,))[0])),
            ("positions", "none in the file: pad input only [decoded "
             "from the frame type]"),
        ]
        root = OutlineNode("Input replay", kind=outline_mod.CONTAINER,
                           offset=0, size=obj.size, grade=provenance.SUP,
                           claim="inputreplay.header",
                           detail="%s, %d ticks" % (h.generation,
                                                    h.num_frames),
                           fields=fields, obj=obj)
        root.add(OutlineNode("t_REPLAY_HEADER", offset=0, size=h.size,
                             grade=provenance.SUP, claim="inputreplay.header",
                             detail="%d bytes" % h.size,
                             fields=[("slack bytes", h.slack.hex() or "-")]))
        stats = obj.channel_stats()
        frames = root.add(OutlineNode(
            "ReplayFrame[%d]" % obj.num_frames, kind=outline_mod.CONTAINER,
            offset=h.size, size=len(obj.frames), grade=provenance.SUP,
            claim="inputreplay.frame", detail="6 bytes per tick",
            fields=[(k, "min %(min)d max %(max)d, %(distinct)d distinct, "
                     "%(nonzero)d nonzero" % s)
                    for k, s in stats.items() if isinstance(s, dict)]))
        step = max(1, obj.num_frames // 200)
        for i in range(0, obj.num_frames, step):
            fr = obj.frame(i)
            frames.add(OutlineNode(
                "tick %d" % i, offset=h.size + FRAME * i, size=FRAME,
                grade=provenance.SUP, claim="inputreplay.frame",
                detail="steer %+.2f accel %d brake %d gears %d hash %02x"
                       % (fr["steer"], fr["accel"], fr["brake"], fr["gears"],
                          fr["hash"])))
        if obj.stale:
            root.add(OutlineNode(
                "stale frames (%d, not played)" % obj.stale_frames,
                offset=h.size + len(obj.frames), size=len(obj.stale),
                grade=provenance.INF, claim="inputreplay.frame",
                detail="past NumFrames"))
        return root

    def previews(self, obj, ctx=None):
        return {preview.IMAGE: [preview.ImageTrack(
            "input channels", width=_W, height=_H, rgba=chart_rgba(obj),
            note="Steering (blue, top), accelerator (green) and brake (red), "
                 "gear bit (yellow), over %d ticks [decoded]. A replay holds "
                 "no positions, so there is no 3D path." % obj.num_frames,
            obj=obj)]}


def to_json(obj):
    """The whole recording as a JSON-ready dict (header + every tick)."""
    return obj.to_dict(frames=True)


def to_csv(obj):
    """One CSV row per tick, as text."""
    rows = ["tick,left,right,accel,brake,gears,hash,steer"]
    for fr in obj.iter_frames():
        rows.append("%(tick)d,%(left)d,%(right)d,%(accel)d,%(brake)d,"
                    "%(gears)d,%(hash)d,%(steer).6f" % fr)
    return "\n".join(rows) + "\n"
