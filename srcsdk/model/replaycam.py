"""
srcsdk.model.replaycam — the `.bcd` trigger flag word, decomposed.

`CReplayTriggerData.trigger_flags` is a single 32-bit word, and the `.bcd`
codec has carried it as an integer since it was written. The DWARF declares
**three** enumerations that between them tile that word exactly:

    EReplayCameraBehaviourFlag   1, 2, 4, 8, 16          what the operator does
    EReplayCameraTypeFlag        32 .. 1024              what kind of camera
    EReplayTriggerTypeFlag       2048, 4096              what shape the trigger

Nothing in the SDK named any of them. `tools.convergence` reported camera 0/5
and replay 0/2 for months, which is the exploitation gap in its purest form:
the bytes were parsed, the enum was decoded, and the two were never introduced.

**The three enums are one bit space, and the corpus proves it.** Across
**12,454 triggers in 313 `.bcd` files**, every set bit falls inside
`0x0001..0x1000` and every one of those bits is named by one of the three
enums. Not one bit outside the union appears, and the word is never zero-only
in a way the union cannot explain.

    bit  0x0001  eFLAG_DYNAMIC_FOV            1804
    bit  0x0002  eFLAG_MOTION_BLUR             252
    bit  0x0004  eFLAG_PROXIMITY_SHAKE         235
    bit  0x0008  eFLAG_HANDYCAM                137
    bit  0x0010  eFLAG_STEADINESS                0   ← declared, never set
    bit  0x0020  eFLAG_STATIC_CAMERA           647
    bit  0x0040  eFLAG_STATIC_PAN_CAMERA      5461
    bit  0x0080  eFLAG_STATIC_CAR_CAMERA        50
    bit  0x0100  eFLAG_STATIC_INCAR_CAMERA    1822
    bit  0x0200  eFLAG_ANIMATED_TARGET        3333
    bit  0x0400  eFLAG_ANIMATED_TARGET_END    1141
    bit  0x0800  eFLAG_TRIGGERTYPE_PLANE     12021
    bit  0x1000  eFLAG_TRIGGERTYPE_BOX         433

**`eFLAG_STEADINESS` is declared and never set in any shipped `.bcd`.** That is
reported, not hidden: `Trigger.steadiness` is a float that is read regardless,
so the flag most likely gates a feature the shipping camera sets always or
never. An enumerator with zero occurrences is a finding about the corpus, and
`unused_bits()` exists so it stays visible.

The commonest words read as sentences once decomposed: `0x840` (3,722
triggers) is a plane trigger driving a static pan camera; `0xA00` (2,845) is a
plane trigger with an animated target.
"""
import collections

#: `EReplayCameraBehaviourFlag` — how the virtual operator behaves.
BEHAVIOUR_FLAGS = (
    (0x0001, "eFLAG_DYNAMIC_FOV"),
    (0x0002, "eFLAG_MOTION_BLUR"),
    (0x0004, "eFLAG_PROXIMITY_SHAKE"),
    (0x0008, "eFLAG_HANDYCAM"),
    (0x0010, "eFLAG_STEADINESS"),
)

#: `EReplayCameraTypeFlag` — what kind of camera the trigger installs.
CAMERA_TYPE_FLAGS = (
    (0x0020, "eFLAG_STATIC_CAMERA"),
    (0x0040, "eFLAG_STATIC_PAN_CAMERA"),
    (0x0080, "eFLAG_STATIC_CAR_CAMERA"),
    (0x0100, "eFLAG_STATIC_INCAR_CAMERA"),
    (0x0200, "eFLAG_ANIMATED_TARGET"),
    (0x0400, "eFLAG_ANIMATED_TARGET_END"),
)

#: `EReplayTriggerTypeFlag` — the volume that fires the trigger.
TRIGGER_TYPE_FLAGS = (
    (0x0800, "eFLAG_TRIGGERTYPE_PLANE"),
    (0x1000, "eFLAG_TRIGGERTYPE_BOX"),
)

ALL_FLAGS = BEHAVIOUR_FLAGS + CAMERA_TYPE_FLAGS + TRIGGER_TYPE_FLAGS

#: Every bit any of the three enums names. A set bit outside this mask is a
#: build storing something the Aug 5 DWARF does not declare — worth surfacing,
#: never worth masking away.
KNOWN_MASK = 0
for _bit, _name in ALL_FLAGS:
    KNOWN_MASK |= _bit

_NAMES = dict(ALL_FLAGS)

#: Display labels, for the Explorer and package summaries.
SHORT = {
    0x0001: "dynamic FOV", 0x0002: "motion blur", 0x0004: "proximity shake",
    0x0008: "handycam", 0x0010: "steadiness",
    0x0020: "static", 0x0040: "static pan", 0x0080: "static car",
    0x0100: "static in-car", 0x0200: "animated target",
    0x0400: "animated target end",
    0x0800: "plane trigger", 0x1000: "box trigger",
}


def _split(value, table):
    return [name for bit, name in table if value & bit]


def behaviour(value):
    """`EReplayCameraBehaviourFlag` members set in `value`."""
    return _split(value, BEHAVIOUR_FLAGS)


def camera_type(value):
    """`EReplayCameraTypeFlag` members set in `value`."""
    return _split(value, CAMERA_TYPE_FLAGS)


def trigger_type(value):
    """`EReplayTriggerTypeFlag` members set in `value`."""
    return _split(value, TRIGGER_TYPE_FLAGS)


def names(value):
    """Every declared flag set in `value`, low bit first."""
    return _split(value, ALL_FLAGS)


def unknown_bits(value):
    """Set bits no enum names. Zero on the whole corpus; not assumed to stay so."""
    return value & ~KNOWN_MASK


def describe(value):
    """One human line — `plane trigger, static pan` — for user-visible output.

    Undeclared bits are appended in hex rather than dropped, because a reader
    who sees `+0x8000?` learns something and a reader who sees a silently
    truncated description does not.
    """
    parts = [SHORT.get(bit, name) for bit, name in ALL_FLAGS if value & bit]
    extra = unknown_bits(value)
    if extra:
        parts.append("+0x%X?" % extra)
    return ", ".join(parts) if parts else "no flags"


def census(triggers):
    """`{bit: n}` over an iterable of `Trigger`, for the corpus-wide report."""
    out = collections.Counter()
    for t in triggers:
        for bit, _name in ALL_FLAGS:
            if t.trigger_flags & bit:
                out[bit] += 1
    return out


def unused_bits(counts):
    """Declared flags that never occur. Documented, not suppressed."""
    return [name for bit, name in ALL_FLAGS if not counts.get(bit)]


# ---------------------------------------------------------------- composing --
# Everything above reads a shipped reel. Everything below composes one, which
# is what a fresh track needs: a world with no `.bcd` of its own either has no
# replay cameras or borrows another track's, and a borrowed reel points at
# geometry that is not there.
import math


class ReelRefused(ValueError):
    """A reel that cannot be composed, said out loud rather than fudged."""


def _sub(a, b):
    return (a[0] - b[0], a[1] - b[1], a[2] - b[2])


def _cross(a, b):
    return (a[1] * b[2] - a[2] * b[1],
            a[2] * b[0] - a[0] * b[2],
            a[0] * b[1] - a[1] * b[0])


def _norm(v):
    m = math.sqrt(v[0] * v[0] + v[1] * v[1] + v[2] * v[2])
    if m < 1e-9:
        return None
    return (v[0] / m, v[1] / m, v[2] / m)


def look_at(eye, target, up=(0.0, 1.0, 0.0)):
    """The unit quaternion of a camera at `eye` looking at `target`.

    **The quaternion is the format's own invariant**, so this has to produce a
    genuinely unit one rather than something close: `codecs.bcd` locates a
    record array by finding 24 consecutive unit quaternions, and every one of
    the 223,846 shipped frames is unit to 1e-3. A reel whose quaternions are
    not unit is a reel this project's own reader would refuse.

    Built from an orthonormal basis rather than from Euler angles, because the
    basis is what a rotation matrix is and the conversion from one is exact.
    Returns `(x, y, z, w)` — the component order `RtQuat` uses and the order
    `Record.quaternion` reads.
    """
    forward = _norm(_sub(target, eye))
    if forward is None:
        raise ReelRefused(
            "the camera and its target are at the same point, so there is no "
            "direction to look in")
    right = _norm(_cross(up, forward))
    if right is None:
        # looking straight along `up`: any roll is as good as any other, so
        # pick a stable one rather than dividing by zero.
        right = _norm(_cross((0.0, 0.0, 1.0), forward)) or (1.0, 0.0, 0.0)
    true_up = _cross(forward, right)

    # column-major basis → quaternion, by the branch that keeps the largest
    # denominator. The naive single-branch form loses precision exactly where
    # a track's cameras live, which is why this is the four-way one.
    m00, m01, m02 = right[0], true_up[0], forward[0]
    m10, m11, m12 = right[1], true_up[1], forward[1]
    m20, m21, m22 = right[2], true_up[2], forward[2]
    trace = m00 + m11 + m22
    if trace > 0.0:
        s = math.sqrt(trace + 1.0) * 2.0
        w, x, y, z = 0.25 * s, (m21 - m12) / s, (m02 - m20) / s, (m10 - m01) / s
    elif m00 > m11 and m00 > m22:
        s = math.sqrt(1.0 + m00 - m11 - m22) * 2.0
        w, x, y, z = (m21 - m12) / s, 0.25 * s, (m01 + m10) / s, (m02 + m20) / s
    elif m11 > m22:
        s = math.sqrt(1.0 + m11 - m00 - m22) * 2.0
        w, x, y, z = (m02 - m20) / s, (m01 + m10) / s, 0.25 * s, (m12 + m21) / s
    else:
        s = math.sqrt(1.0 + m22 - m00 - m11) * 2.0
        w, x, y, z = (m10 - m01) / s, (m02 + m20) / s, (m12 + m21) / s, 0.25 * s
    q = _norm((x, y, z)) and (x, y, z, w)
    m = math.sqrt(x * x + y * y + z * z + w * w)
    if m < 1e-9:
        raise ReelRefused("the basis produced a zero quaternion")
    return (x / m, y / m, z / m, w / m)


#: What the corpus's frames actually carry as `mrFOV`, to two places. Used as
#: the default so a composed reel sits inside the range the engine ships with
#: rather than at a number this module invented.
CORPUS_FOV = 62.44


#: Retail intros run about 720 frames over two to four cuts, at a median camera
#: pace of 0.05-2 meters per frame across the 30 PS2 tracks. These three
#: framings are a default for a generated reel, not Criterion's editing.
INTRO_FRAMINGS = ((8.0, 18.0, 0.0), (3.0, 14.0, 7.0), (14.0, 26.0, -5.0))
INTRO_PACE = 1.0
#: Meters either side of a sample used for its heading, so a sharp route corner
#: turns the camera over a second or two rather than in one frame.
INTRO_SMOOTHING = 40.0


def reel_stretch(point_at, end, frames, height, back, side, pace=INTRO_PACE,
                 smoothing=INTRO_SMOOTHING, fov=CORPUS_FOV):
    """Frames for one shot that follows the route and stops at distance `end`.

    `point_at(distance)` returns the route point at an arc length and wraps.
    """
    if frames < 1 or pace <= 0 or smoothing <= 0:
        raise ReelRefused("a shot needs frames, a positive pace and smoothing")
    out = []
    for i in range(frames):
        distance = end - (frames - 1 - i) * pace
        p = point_at(distance)
        ahead = point_at(distance + smoothing)
        behind = point_at(distance - smoothing)
        forward = _norm(_sub(ahead, behind)) or (0.0, 0.0, 1.0)
        right = _norm(_cross((0.0, 1.0, 0.0), forward)) or (1.0, 0.0, 0.0)
        eye = (p[0] - forward[0] * back + right[0] * side,
               p[1] - forward[1] * back + height + right[1] * side,
               p[2] - forward[2] * back + right[2] * side)
        out.append((look_at(eye, p), eye, float(fov)))
    return out


def reel_from_route(positions, every=1, height=8.0, back=18.0, side=0.0,
                    fov=CORPUS_FOV, loop=True):
    """Frames for a chase reel along a route. Returns `[(quat, pos, fov)]`.

    `positions` is the route's own world points — a `.bgd` node array, or a
    centerline. Camera `i` sits `back` behind sample `i` along the route's
    local direction, `height` above it and `side` to its right, and looks at
    the sample. So the reel is derived from the track's geometry and carries no
    trace of any other track, which is the property a fresh world needs.

    **This is a default reel, not a reconstruction of Criterion's.** Retail
    reels are hand-cut — `DSTL_0`'s three shots are 240/180/120 frames, not
    240/240/240 — and nothing here recovers an editorial decision. What it
    does guarantee is that every frame is a valid `CRaceIntroFrame` pointing at
    the track it was built from.
    """
    pts = [tuple(float(c) for c in p[:3]) for p in positions][::max(1, every)]
    if len(pts) < 2:
        raise ReelRefused(
            "a reel needs at least two route points to have a direction; "
            "got %d" % len(pts))
    out = []
    n = len(pts)
    for i, p in enumerate(pts):
        nxt = pts[(i + 1) % n] if loop else pts[min(i + 1, n - 1)]
        prv = pts[(i - 1) % n] if loop else pts[max(i - 1, 0)]
        forward = _norm(_sub(nxt, prv)) or (0.0, 0.0, 1.0)
        right = _norm(_cross((0.0, 1.0, 0.0), forward)) or (1.0, 0.0, 0.0)
        eye = (p[0] - forward[0] * back + right[0] * side,
               p[1] - forward[1] * back + height + right[1] * side,
               p[2] - forward[2] * back + right[2] * side)
        out.append((look_at(eye, p), eye, float(fov)))
    return out
