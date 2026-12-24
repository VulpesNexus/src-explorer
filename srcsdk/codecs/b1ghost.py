"""srcsdk.codecs.b1ghost — Burnout 1 Xbox ghost recordings (`Ghost.dat`).

48 corpus files, one per track folder on each of the four Burnout 1 Xbox
builds (`tracks/<track>/Ghost.dat`, `tracks/rev/<track>/Ghost.dat`); **12
distinct payloads**, each byte-identical across the four builds [observed,
SHA-256]. These are the only decoded recordings in the corpus that carry a
**car path**: positions and orientations, sampled, in world coordinates.

The layout is the 2001-09-12 PAL prototype's DWARF, and the file matches it
to the byte::

    t_GHOSTHEADER    12 bytes   int Version (1), int NumGhostFrames,
                                float CurrGhostTime
    CGhostCarFrame   76 bytes   float mNextFrameRatio
                                RwV3d    pos            (mpFrame Matrix pos)
                                CSmallVec at, up        (3 x schar each)
                                uchar    mCurrentUnit
                                schar    mSteeringAngle
                                schar    mPrevBrake
                                schar    mPad1
                                sshort   wheel angles[10]
                                CSmallVec wheel positions[10]

``size == 12 + 76 * NumGhostFrames`` holds on 48 of 48 [observed]. The
prototype's Xbox build is not the image the type came from, so the
correspondence is **decoded on the PS2 type and checked on the Xbox bytes**:

* ``at`` and ``up`` are unit vectors scaled by 127 — their lengths sit within
  a few counts of 127 and they are perpendicular (the test bounds both) —
  which is what a `CSmallVec` direction must be if the field order is right;
* every frame's position lies inside the floor footprint of some stream unit
  of the same folder's `.xbw` (38,272 of 38,272 frames; `b1xbox`, an
  independent file and reader), so the positions are world coordinates on the
  track they sit beside.

**A reading this module tested and refuted.** ``mCurrentUnit`` was first read
as the `.xbw` unit the car stands in. It is not: the unit whose footprint
holds the position matches it on 2,136 of 38,272 frames, and its values run
0..17 and 255 on every track, whatever the track's unit count (48 to 166)
[observed]. Eighteen is the length of `SRCStreamStructureTag.worldUnits`
(2001-09-12 DWARF), so a **streaming-slot index** (255 = none) is inferred;
the slot-to-unit mapping lives in the running game, not in the file.

``mNextFrameRatio`` is 1.0 on most frames and larger (2, 25, 30, ...) only
before a long or stationary stretch; a step after a ratio-1 frame never
exceeds 33 m over 38,272 frames, while steps after larger ratios reach 261 m
[observed]. So the sampling is adaptive and the ratio scales the interval to
the next frame (inferred from the name and that correlation).

Not decoded: what ``CurrGhostTime`` measures exactly (it grows with the frame
count, 0.24 to 0.50 s per frame across the twelve [observed]; the DWARF calls
it the current ghost time, so a duration in seconds is inferred), the units of
the wheel angles (they grow monotonically, an accumulated rotation, inferred)
and the scale of the wheel positions (schar, local to the car; unmeasured).

`BURNOUT_ARCHAEOLOGY.md` says no developer ghost data ships on any disc; these
48 files are the counter-example (the executable names `RewardDeveloperGhost`
and the profile carries `mbDeveloperGhostLocked`). Whether these are the ghost
that reward unlocks is **not established here**.

Read-only. Stdlib-only.
"""
import math
import struct

from .base import Codec, register
from . import trackpath
from ..core import outline as outline_mod
from ..core import preview, provenance
from ..core.outline import OutlineNode
from ..validate.framework import Checker

HEADER = 12
FRAME = 76
VERSION = 1
#: A bound well above any held file (2,322 frames), so a corrupt count is
#: refused before it allocates anything.
MAX_FRAMES = 200000

CLAIMS = (
    provenance.Claim(
        "b1ghost.layout",
        "Ghost.dat is t_GHOSTHEADER (Version, NumGhostFrames, CurrGhostTime) "
        "followed by NumGhostFrames 76-byte CGhostCarFrame records.",
        provenance.SUP, ("Burnout 1 Xbox",),
        "2001-09-12 prototype DWARF; size rule on 48 of 48 corpus files; "
        "at/up vectors measure as 127-scaled perpendicular unit vectors.",
        "python -m unittest srcsdk.tests.test_b1ghost",
        witnesses=(provenance.BURNOUT, provenance.REVERSED)),
    provenance.Claim(
        "b1ghost.world",
        "Ghost positions are world coordinates of the track in the same "
        "folder.",
        provenance.SUP, ("Burnout 1 Xbox",),
        "Every frame lies inside some unit footprint of that folder's .xbw "
        "(38,272 of 38,272).",
        "python -m unittest srcsdk.tests.test_b1ghost",
        witnesses=(provenance.BURNOUT, provenance.REVERSED)),
    provenance.Claim(
        "b1ghost.unit",
        "mCurrentUnit is a streaming-slot index (0..17, 255 = none), not a "
        ".xbw unit index.",
        provenance.INF, ("Burnout 1 Xbox",),
        "Values 0..17 and 255 on all twelve tracks; agrees with the "
        "containing .xbw unit on 2,136 of 38,272 frames; "
        "SRCStreamStructureTag.worldUnits has 18 slots.",
        "python -m unittest srcsdk.tests.test_b1ghost",
        witnesses=(provenance.BURNOUT, provenance.INFERENCE)),
    provenance.Claim(
        "b1ghost.time",
        "CurrGhostTime is the recording's duration in seconds.",
        provenance.INF, ("Burnout 1 Xbox",),
        "DWARF name only; the value grows with the frame count "
        "(0.24-0.50 s per frame).",
        "", witnesses=(provenance.BURNOUT, provenance.INFERENCE)),
)


class GhostFrame(object):
    __slots__ = ("ratio", "pos", "at", "up", "unit", "steer", "brake",
                 "pad", "wheel_angles", "wheel_pos")

    def __init__(self, raw):
        self.ratio, x, y, z = struct.unpack_from("<4f", raw)
        self.pos = (x, y, z)
        self.at = struct.unpack_from("3b", raw, 16)
        self.up = struct.unpack_from("3b", raw, 19)
        self.unit, self.steer, self.brake, self.pad = struct.unpack_from(
            "Bbbb", raw, 22)
        self.wheel_angles = struct.unpack_from("<10h", raw, 26)
        self.wheel_pos = [struct.unpack_from("3b", raw, 46 + 3 * k)
                          for k in range(10)]

    def at_unit(self):
        return tuple(c / 127.0 for c in self.at)

    def up_unit(self):
        return tuple(c / 127.0 for c in self.up)

    def to_dict(self):
        return {"ratio": self.ratio, "pos": list(self.pos),
                "at": list(self.at), "up": list(self.up),
                "unit": self.unit, "steering": self.steer,
                "prev_brake": self.brake, "pad": self.pad,
                "wheel_angles": list(self.wheel_angles),
                "wheel_positions": [list(w) for w in self.wheel_pos]}


class Ghost(object):
    __slots__ = ("version", "time", "frames", "size")

    def __init__(self, version, time, frames, size):
        self.version = version
        self.time = time
        self.frames = frames
        self.size = size

    def positions(self):
        return [f.pos for f in self.frames]

    def length(self):
        p = self.positions()
        return sum(math.dist(a, b) for a, b in zip(p, p[1:]))

    def to_dict(self):
        return {"format": "Burnout 1 ghost recording",
                "version": self.version, "num_frames": len(self.frames),
                "curr_ghost_time": self.time,
                "time_note": "DWARF name CurrGhostTime; a duration in "
                             "seconds is inferred",
                "path_length": self.length(),
                "frames": [f.to_dict() for f in self.frames]}


def parse(blob):
    blob = bytes(blob)
    if len(blob) < HEADER:
        raise ValueError("%d bytes is shorter than the 12-byte "
                         "t_GHOSTHEADER" % len(blob))
    version, n, t = struct.unpack_from("<iif", blob)
    if version != VERSION:
        raise ValueError("t_GHOSTHEADER.Version is %d; every Burnout 1 ghost "
                         "is version 1" % version)
    if not 0 <= n <= MAX_FRAMES:
        raise ValueError("NumGhostFrames %d is not a plausible count" % n)
    if len(blob) != HEADER + FRAME * n:
        raise ValueError("NumGhostFrames %d needs %d bytes and the file has "
                         "%d: not a whole ghost" % (n, HEADER + FRAME * n,
                                                    len(blob)))
    if not math.isfinite(t) or t < 0:
        raise ValueError("CurrGhostTime %r is not a time" % t)
    frames = [GhostFrame(blob[HEADER + FRAME * i:HEADER + FRAME * (i + 1)])
              for i in range(n)]
    for i, f in enumerate(frames):
        if not all(math.isfinite(c) and abs(c) < 1e6 for c in f.pos):
            raise ValueError("frame %d's position %r is not a world "
                             "coordinate" % (i, f.pos))
    return Ghost(version, t, frames, len(blob))


def max_step(ghost):
    """The longest step after a frame whose mNextFrameRatio is 1.0."""
    p = ghost.positions()
    return max((math.dist(p[i], p[i + 1]) for i in range(len(p) - 1)
                if ghost.frames[i].ratio == 1.0), default=0.0)


def orientation_stats(ghost):
    """`(max |len-127| of at, of up, max |at.up|/127^2)` over all frames."""
    da = du = dot = 0.0
    for f in ghost.frames:
        la = math.sqrt(sum(c * c for c in f.at))
        lu = math.sqrt(sum(c * c for c in f.up))
        da = max(da, abs(la - 127))
        du = max(du, abs(lu - 127))
        dot = max(dot, abs(sum(a * b for a, b in zip(f.at, f.up)))
                  / (127.0 * 127.0))
    return da, du, dot


@register
class GhostCodec(Codec):
    name = "b1ghost"
    weak_ext = (".dat",)
    platform = "xbox"
    title = "Ghost recording (car path)"
    claims = CLAIMS
    schema = "CGhostCarFrame"

    def sniff(self, blob):
        if len(blob) < HEADER:
            return False
        version, n, t = struct.unpack_from("<iif", blob)
        if version != VERSION or not 0 < n <= MAX_FRAMES:
            return False
        if len(blob) < (1 << 16):
            return len(blob) == HEADER + FRAME * n
        return math.isfinite(t) and t >= 0

    def parse(self, blob, ctx=None):
        return parse(blob)

    def validate(self, obj, ctx=None):
        c = Checker(self.name)
        da, du, dot = orientation_stats(obj)
        c.warn(da <= 4 and du <= 4, "ORIENTATION_LENGTH",
               "an at/up vector is %.1f counts from 127 (127-scaled unit "
               "vectors expected)" % max(da, du), claim="b1ghost.layout")
        c.warn(dot <= 0.08, "ORIENTATION_DOT",
               "at and up are %.2f from perpendicular" % dot,
               claim="b1ghost.layout")
        jump = max_step(obj)
        c.warn(jump < 40.0, "JUMP", "a frame whose next-frame ratio is 1 is "
               "followed by a %.1f m step (the corpus never exceeds 33 m)"
               % jump, claim="b1ghost.layout")
        c.note("TIME", "CurrGhostTime %.2f s over %d frames (duration in "
               "seconds inferred)" % (obj.time, len(obj.frames)),
               claim="b1ghost.time")
        rep = c.done()
        rep.stats.update(frames=len(obj.frames), path_length=obj.length())
        return rep

    def outline(self, obj, ctx=None):
        n = len(obj.frames)
        units = sorted(set(f.unit for f in obj.frames))
        lo, hi = (trackpath.bounds(obj.positions()) if n
                  else ((0, 0, 0), (0, 0, 0)))
        root = OutlineNode(
            "Ghost recording", kind=outline_mod.CONTAINER, offset=0,
            size=obj.size, grade=provenance.SUP, claim="b1ghost.layout",
            detail="%d frames, %.0f m path" % (n, obj.length()),
            fields=[("version", "%d [decoded]" % obj.version),
                    ("frames", "%d [decoded]" % n),
                    ("CurrGhostTime", "%.3f (seconds, inferred)" % obj.time),
                    ("path length", "%.1f m (sum of frame-to-frame "
                     "distances) [decoded]" % obj.length()),
                    ("bounds", "(%.1f, %.1f, %.1f) .. (%.1f, %.1f, %.1f)"
                     % (lo + hi)),
                    ("stream slots used", "%d: %s (mCurrentUnit; a "
                     "slot index, inferred)" % (
                        len(units), ", ".join(str(u) for u in units[:40])))],
            obj=obj)
        root.add(OutlineNode("t_GHOSTHEADER", offset=0, size=HEADER,
                             grade=provenance.SUP, claim="b1ghost.layout"))
        frames = root.add(OutlineNode(
            "CGhostCarFrame[%d]" % n, kind=outline_mod.CONTAINER,
            offset=HEADER, size=FRAME * n, grade=provenance.SUP,
            claim="b1ghost.layout", detail="76 bytes each"))
        step = max(1, n // 250)
        for i in range(0, n, step):
            f = obj.frames[i]
            frames.add(OutlineNode(
                "frame %d" % i, offset=HEADER + FRAME * i, size=FRAME,
                grade=provenance.SUP, claim="b1ghost.layout",
                detail="(%.1f, %.1f, %.1f) slot %d" % (f.pos + (f.unit,)),
                fields=[("at", "%s (/127)" % (f.at,)),
                        ("up", "%s (/127)" % (f.up,)),
                        ("steering", "%d (units unmeasured)" % f.steer),
                        ("prev brake", "%d" % f.brake),
                        ("next-frame ratio", "%.4f" % f.ratio)]))
        return root

    def paths(self, obj):
        return [("ghost", obj.positions(), False)]

    def scene(self, obj, ctx=None):
        return trackpath.scene_of("ghost", self.paths(obj))

    def previews(self, obj, ctx=None):
        out = {}
        scene = self.scene(obj, ctx)
        if scene.meshes:
            out[preview.SCENE] = scene
        if obj.frames:
            # Heading ticks every few frames: where the car points.
            ticks = []
            step = max(1, len(obj.frames) // 60)
            for i in range(0, len(obj.frames), step):
                f = obj.frames[i]
                ticks.append(preview.Marker(
                    "frame %d" % i, f.pos, f.at_unit(), kind="heading",
                    role="ghost car", grade=provenance.SUP,
                    note="at vector /127, stream slot %d" % f.unit))
            out[preview.MARKERS] = [preview.MarkersTrack(
                "ghost headings", ticks, role="ghost car",
                grade=provenance.SUP,
                note="CGhostCarFrame at vectors, decoded on the 2001-09-12 "
                     "DWARF type", obj=obj)]
        return out

    def with_track(self, obj, world=None, racing_lines=(), collision=None):
        """The ghost path over its track, as one Scene.

        Takes models already parsed by `b1xbox` (`world`, `collision`) and
        `b1tables` (`racing_lines`, `[(label, RacingLine)]`); reads no file,
        because which siblings belong together is the caller's decision.
        All share one coordinate space (the tests join them)."""
        from . import b1xbox
        scene = (b1xbox.xbw_scene(world, name="ghost on track")
                 if world is not None else
                 trackpath.scene_of("ghost on track", []))
        if collision is not None:
            col = b1xbox.hit_scene(collision)
            for k, m in enumerate(col.meshes):
                i = scene.add_mesh(m)
                scene.place(i, label=m.name,
                            extras={"srcsdk.group": "collision"})
        for label, line in racing_lines:
            i = scene.add_mesh(trackpath.polyline_mesh(label, line.points()))
            scene.place(i, label=label, extras={"srcsdk.group": "paths"})
        i = scene.add_mesh(trackpath.polyline_mesh("ghost",
                                                   obj.positions(),
                                                   material="ghost"))
        scene.place(i, label="ghost", extras={"srcsdk.group": "paths"})
        return scene

    def export_obj(self, obj, source_name="Ghost.dat"):
        return trackpath.path_obj_bytes(self.paths(obj), source_name)

    def export_json(self, obj):
        return trackpath.path_json_bytes(obj.to_dict())
