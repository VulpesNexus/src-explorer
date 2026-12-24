"""The Generation 2/3 replay camera system — `CB4CameraMovie`.

**Recovered by following code, not by hunting bytes.** The chain is:

    CB4GameData::Prepare            @0x2aa920  jal, with a0 = this + 1344
      CB4CameraMovieManager::Prepare@0x273df0  reads 30,720 bytes from the
                                               *same* `CGTFile` every other
                                               section comes from, then
      CB4CameraMovie::FixUp         @0x243448  walks two arrays
        CB4CameraTrigger::FixUp     @0x243508  addu $v0, $v0, $a0
        CB4CameraReel::FixUp        @0x2434e8  addu $v0, $v0, $a0

`Prepare` materializes the literal **30720** into `$a2` and calls the file's
read method once, so the movie is a *fixed-size block*, not a counted section:
it is the last 30,720 bytes of `GAMEDATA.BGD`. That is why no camera file
appears in a Generation 2/3 track folder and why the executable composes no
camera path — there is no separate file to name. Generation 1 kept replay
cameras in `.bcd`; Generation 2/3 moved them into the gameplay file's tail.

**Both fix-ups add the record's own address**, exactly like
`CB4AILaneStruct::Fixup`, so a stored pointer is a byte offset relative to
*that record*, and a stored zero stays zero (both leaves branch around the
add). This is the third fix-up base this project has had to tell apart --
whole-file, section-relative and record-relative all look alike in a hex dump
and none of them survives being guessed.

Layout, entirely from the debug database (`CB4CameraMovie`, 10 members):

    +0     mnVersionNumber      +16 mnMaxNumTriggers
    +4     mnNumReels           +20 mnMaxNumReels
    +8     mnNumTriggers        +24 mnMaxNumKeyFrames
    +12    mnNumKeyFrames
    +28    maCameraTriggers   [mnMaxNumTriggers]  32 B
    +2076  maCameraReels      [mnMaxNumReels]     16 B
    +3100  maCameraKeyFrames  [mnMaxNumKeyFrames] 32 B

The three arrays do **not** fill the block — 28 + 2048 + 1024 + 26016 =
29,116 against 30,720, leaving 1,604 bytes of padding. A first search for the
movie required them to tile and found nothing in any build; the capacities are
a compile-time constant and the block size is a separate round number, and
only the file could say so.
"""
import collections
import struct

from ..core import provenance

# ---------------------------------------------------------------------------
# What the executable states
# ---------------------------------------------------------------------------
MOVIE_BYTES = 30720                 # the literal in `Prepare`'s `addiu $a2`
HEADER_BYTES = 28

TRIGGERS_AT = 28                    # `addiu $s1, $s2, 28`
TRIGGER_BYTES = 32                  # `addiu $s1, $s1, 32`
REELS_AT = 2076                     # `addiu $s1, $s2, 2076`
REEL_BYTES = 16                     # `addiu $s1, $s1, 16`
KEYFRAMES_AT = 3100                 # the member offset; no loop — see below
KEYFRAME_BYTES = 32

#: `EB4KeyFrameType` / `EBoKeyFrameType`. The two builds **disagree on 5 and
#: 6** — Revenge has `Num`=5 `Video`=6, Dominator has `Video`=5 `Num`=6 — so
#: a name is looked up per generation and never assumed. `eKeyFrame_Num` is a
#: count sentinel that drifted, which is exactly the trap
#: `model.enums` records: a terminator is not a value.
TRIGGER_TYPES = {
    "revenge": {0: "CrashIntro", 1: "CrashOutro", 2: "RaceIntro",
                3: "RaceOutro", 4: "CrashReel", 5: "Num", 6: "Video",
                7: "Aftermath", 8: "None", 9: "Replay"},
    "dominator": {0: "CrashIntro", 1: "CrashOutro", 2: "RaceIntro",
                  3: "RaceOutro", 4: "CrashReel", 5: "Video", 6: "Num",
                  7: "Aftermath", 8: "None", 9: "Replay"},
}
DEFAULT_TYPES = TRIGGER_TYPES["revenge"]


#: `muQuat` is a **smallest-three 10:10:10:2** unit quaternion: three signed
#: 10-bit components scaled by `sqrt(0.5)`, and a 2-bit index naming which
#: component was dropped and reconstructed from the others. Measured on 811
#: corpus quaternions: unit length within 0.02 on **100.00%** at this packing,
#: against 6.29% for four signed bytes and 2.71% for four unsigned. Same
#: standard that settled Xbox `NORMPACKED3`.
QUAT_BITS = 10
QUAT_SCALE = 0.7071067811865476          # sqrt(0.5)


def unpack_quat(word):
    """`(x, y, z, w)` from a packed `muQuat`, or None if it does not close.

    Returns None rather than clamping when the three stored components
    already exceed unit length — a value that cannot be a quaternion is a
    fact about the bytes, and silently normalizing it would hide a wrong
    field offset behind plausible-looking rotations.
    """
    mask = (1 << QUAT_BITS) - 1
    half = 1 << (QUAT_BITS - 1)
    dropped = (word >> (3 * QUAT_BITS)) & 0x3
    small = []
    for i in range(3):
        v = (word >> (QUAT_BITS * i)) & mask
        if v >= half:
            v -= (1 << QUAT_BITS)
        small.append(v / float(half) * QUAT_SCALE)
    rest = sum(c * c for c in small)
    if rest > 1.0:
        return None
    out = list(small)
    out.insert(dropped, (1.0 - rest) ** 0.5)
    return tuple(out)


class CameraMovieError(Exception):
    """The bytes are not a camera movie, and the message says how we know."""


Trigger = collections.namedtuple(
    "Trigger", "index type_id type_name x y z reel_number radius reel "
               "start_time")
Reel = collections.namedtuple(
    "Reel", "index padding key_frame_count first_key_frame track_start")
KeyFrame = collections.namedtuple(
    "KeyFrame", "index start_time x y z quat flags race_car fov "
                "catmull_velocity catmull_segment_length")


class Movie(object):
    """One `CB4CameraMovie`: triggers, reels and key frames, joined."""

    __slots__ = ("offset", "endian", "version", "max_triggers", "max_reels",
                 "max_key_frames", "triggers", "reels", "key_frames",
                 "unresolved")

    def __init__(self, **kw):
        for k in self.__slots__:
            setattr(self, k, kw.get(k))

    def reel_of(self, trigger):
        """The `Reel` a trigger fires, or None where the pointer was null.

        Resolved through `mpReel`, which the engine fixed up, **never**
        through `mnReelNumber`. An earlier draft of this docstring asserted
        the two agree; measured over the Revenge corpus they agree on **31 of
        320** triggers, and `mnReelNumber` matches the trigger's ordinal
        *within its own type* on **299 of 320**. That is what the API says it
        is — `GetReelFromTriggerType(EB4KeyFrameType, int)` takes a type and
        an index, so the number identifies a reel among those of one type and
        is not a subscript into `maCameraReels`.
        """
        if trigger.reel is None:
            return None
        idx = (trigger.reel - REELS_AT) // REEL_BYTES
        if 0 <= idx < len(self.reels):
            return self.reels[idx]
        return None

    def key_frames_of(self, reel):
        """The key frames a reel owns, in time order as stored."""
        if reel.first_key_frame is None:
            return []
        start = (reel.first_key_frame - KEYFRAMES_AT) // KEYFRAME_BYTES
        if start < 0:
            return []
        return self.key_frames[start:start + reel.key_frame_count]

    def __repr__(self):
        return ("<CameraMovie v%s %d trigger(s) %d reel(s) %d key frame(s)>"
                % (self.version, len(self.triggers), len(self.reels),
                   len(self.key_frames)))


# ---------------------------------------------------------------------------
# Finding it
# ---------------------------------------------------------------------------
def _header(blob, off, endian):
    return struct.unpack_from(endian + "7i", blob, off)


def plausible(blob, off, endian):
    """Does a `CB4CameraMovie` header sit at `off`?

    Every test is the structure's own arithmetic. The capacities are
    compile-time constants, so they cannot exceed what the block holds; the
    counts cannot exceed the capacities; and the arrays must fit between their
    declared offsets.
    """
    if off < 0 or off + MOVIE_BYTES > len(blob):
        return False
    ver, reels, trigs, keys, mtrig, mreel, mkeys = _header(blob, off, endian)
    if not (0 <= ver < 1 << 20):
        return False
    if not (0 < mtrig and 0 < mreel and 0 < mkeys):
        return False
    if not (0 <= trigs <= mtrig and 0 <= reels <= mreel
            and 0 <= keys <= mkeys):
        return False
    # Each array must lie inside the block, at its declared offset.
    if TRIGGERS_AT + TRIGGER_BYTES * mtrig > REELS_AT:
        return False
    if REELS_AT + REEL_BYTES * mreel > KEYFRAMES_AT:
        return False
    return KEYFRAMES_AT + KEYFRAME_BYTES * mkeys <= MOVIE_BYTES


def find(blob, endian="<", declared=None):
    """Where the movie is, or None.

    **Prefer the file's own declaration.** A `.bgd` section table names a
    `CameraData` section, and on Revenge's `K1_V1` it reads 1,374,208 ..
    1,404,928 — 30,720 bytes, exactly the movie. Pass that offset as
    `declared` and it is checked, not trusted; the tail is only the fallback
    for a caller that has not parsed the section table.

    The tail works because the loader reaches the movie by reading forward
    through one `CGTFile`, so the block sits where the sections left the
    stream. A build that carries no movie — Burnout 3's container does not --
    returns None rather than a header read out of whatever happens to be
    there.
    """
    if declared is not None and plausible(blob, declared, endian):
        return declared
    at = len(blob) - MOVIE_BYTES
    if plausible(blob, at, endian):
        return at
    return None


# ---------------------------------------------------------------------------
# Reading it
# ---------------------------------------------------------------------------
def _fixed(value, record_at):
    """Undo `addu $v0, $v0, $a0`: a stored zero is a null, never an offset."""
    if value == 0:
        return None
    return record_at + value


def read(blob, endian="<", offset=None, flavour="revenge"):
    """The `Movie` at `offset`, or at the tail if none is given."""
    at = find(blob, endian) if offset is None else offset
    if at is None:
        raise CameraMovieError(
            "no CB4CameraMovie header at the tail of this %d-byte file: the "
            "last %d bytes do not satisfy the structure's own arithmetic "
            "(capacities must be positive, counts must not exceed them, and "
            "the three arrays must fit between their declared offsets)"
            % (len(blob), MOVIE_BYTES))
    if not plausible(blob, at, endian):
        raise CameraMovieError(
            "the bytes at %d are not a CB4CameraMovie header" % at)

    ver, n_reels, n_trigs, n_keys, mtrig, mreel, mkeys = _header(
        blob, at, endian)
    names = TRIGGER_TYPES.get(flavour, DEFAULT_TYPES)
    unresolved = 0

    triggers = []
    for i in range(n_trigs):
        rec = at + TRIGGERS_AT + TRIGGER_BYTES * i
        (kind, x, y, z, reel_no, radius, reel_ptr,
         start) = struct.unpack_from(endian + "i3fifif", blob, rec)
        reel = _fixed(reel_ptr, TRIGGERS_AT + TRIGGER_BYTES * i)
        if reel_ptr and reel is None:
            unresolved += 1
        triggers.append(Trigger(i, kind, names.get(kind), x, y, z, reel_no,
                                radius, reel, start))

    reels = []
    for i in range(n_reels):
        rec = at + REELS_AT + REEL_BYTES * i
        pad, n_kf, kf_ptr, track_start = struct.unpack_from(
            endian + "2iif", blob, rec)
        first = _fixed(kf_ptr, REELS_AT + REEL_BYTES * i)
        if kf_ptr and first is None:
            unresolved += 1
        reels.append(Reel(i, pad, n_kf, first, track_start))

    frames = []
    for i in range(n_keys):
        rec = at + KEYFRAMES_AT + KEYFRAME_BYTES * i
        (t, x, y, z, quat, flags, car, fov, vel,
         seg) = struct.unpack_from(endian + "f3f2I2B1H1f", blob, rec)
        frames.append(KeyFrame(i, t, x, y, z, quat, flags, car, fov, vel, seg))

    return Movie(offset=at, endian=endian, version=ver, max_triggers=mtrig,
                 max_reels=mreel, max_key_frames=mkeys, triggers=triggers,
                 reels=reels, key_frames=frames, unresolved=unresolved)


# ---------------------------------------------------------------------------
# What this module claims
# ---------------------------------------------------------------------------
CLAIMS = (
    provenance.Claim(
        "cameramovie.location",
        "The Generation 2/3 replay camera movie is the .bgd's CameraData "
        "section, 30,720 bytes at the tail of the file.",
        provenance.OBS,
        "`CB4CameraMovieManager::Prepare` @0x273df0 materializes the literal "
        "30720 into $a2 and calls one read method on the CGTFile its caller "
        "`CB4GameData::Prepare` @0x2aa920 passes -- the same file handle "
        "(this+1648) every other section is read from. There is no separate "
        "camera file: the executable composes streamed.dat, static.dat, "
        "enviro.dat, propinst.dat and Gamedata.bgd and nothing else. The "
        "section table has declared this all along -- Revenge K1_V1 section 5 "
        "is `CameraData` at 1,374,208..1,404,928, which is exactly the block; "
        "`model.gameplay` simply had no reader for it, so 30 KB of every "
        "Generation 3 .bgd was carried rather than owned."),
    provenance.Claim(
        "cameramovie.record-relative",
        "A camera pointer is an offset from its own record.",
        provenance.OBS,
        "`CB4CameraTrigger::FixUp` @0x243508 and `CB4CameraReel::FixUp` "
        "@0x2434e8 are each five instructions and both do `addu $v0, $v0, "
        "$a0`, where $a0 is the record. Both branch around the add when the "
        "stored word is zero, so a null pointer stays null."),
    provenance.Claim(
        "cameramovie.capacities-are-constants",
        "mnMaxNumTriggers/Reels/KeyFrames are compile-time capacities, not "
        "lengths, and they do not fill the block.",
        provenance.OBS,
        "64 / 64 / 813 on every corpus movie measured, against counts that "
        "vary per track. 28 + 32*64 + 16*64 + 32*813 = 29,116 of 30,720, so "
        "1,604 bytes are padding -- a first search that required the arrays "
        "to tile the block found no movie in any build."),
    provenance.Claim(
        "cameramovie.trigger-is-not-a-place",
        "A Generation 2/3 camera trigger carries no position and no volume.",
        provenance.OBS,
        "mrX, mrY, mrZ, mrRadius and mrStartTime read exactly 0.0 on all "
        "11,338 triggers in the corpus. The trigger is a (type, number) key "
        "that names a reel, which is what `GetReelFromTriggerType` and "
        "`PlayFirstReelFromTrigger` take. Spatial selection is done from the "
        "*key frames* instead -- `PlayClosestReelFromTrigger` goes through "
        "`GetNearestReelKeyFrameIndex(reel, car)`. So Generation 1's four "
        "`.bcd` camera layers correspond to Generation 2/3's trigger TYPES, "
        "not to any camera volume; there are no camera volumes to find."),
    provenance.Claim(
        "cameramovie.quaternion-packing",
        "muQuat is a smallest-three 10:10:10:2 unit quaternion.",
        provenance.OBS,
        "Unit length within 0.02 on 100.00% of 811 corpus quaternions at "
        "this packing, against 6.29% for four signed bytes and 2.71% for "
        "four unsigned bytes."),
    provenance.Claim(
        "cameramovie.burnout3-carries-none",
        "Burnout 3's .bgd carries no CB4CameraMovie.",
        provenance.OBS,
        "The (64, 64, 813) capacity signature appears nowhere in any of the "
        "36 Burnout 3 retail NTSC-U `.bgd` -- not at the tail and not at any "
        "offset. Burnout 3's container declares version 9 against Revenge's "
        "17 and Dominator's 19. Where Burnout 3 keeps its replay cameras is "
        "unknown, and it has no type-bearing debug witness, so this "
        "records an absence in one file rather than an absence in the game."),
)
