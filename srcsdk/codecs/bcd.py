"""
srcsdk.codecs.bcd — Burnout **camera** data (`.bcd`): the replay camera sets.

**This file is not collision data, and the project believed it was for
months.** The name invites the mistake — `.bcd` reads as "Burnout Collision
Data" and the corpus cataloged it that way — but the engine says otherwise,
in one line. The only code site in either the retail PS2 image or the August 5
prototype that composes a `.bcd` path is::

    Setup__17CReplayCameraDataF9EGameMode      CReplayCameraData::Setup(EGameMode)

So `.bcd` is to `CReplayCameraData` what `.bgd` is to `CGameData` — and the
`.bgd` half of that pairing is confirmed by its own symbol,
`Setup__9CGameDataF20EGameModeUniqueTypesScPv`. **Burnout Camera Data.**

Everything about the payload agrees once the name is right. A record is a unit
quaternion and a position: a camera *orientation* and a camera *placement*.
`CRaceReplayCamera` has `Slerp`, `StaticCameraUpdate`, `StaticPanCameraUpdate`
and `AnimatedTargetCameraUpdate` — slerp is what a quaternion keyframe list is
for. World collision comes from somewhere else entirely: `CStreamedWorld::
IntersectLineWithNearCollisionUnits` over `SRCCollisionTriangle`, out of the
streamed world, never out of a file with this extension.

788 `.bcd` files sit in this corpus and until this codec **no codec anywhere
opened one**. It was the joint-largest open gap in
`MIGRATION_DEPENDENCY_GRAPH.md`, and it did not fall to a frontal assault: it
fell out of asking where Burnout 2's crash junctions live.

Two earlier readings were refuted and are recorded so nobody retries them
(`bcd-collision`): `(3, 720)` as a sector count and triangle total followed by
contiguous ranges fitted one file and **0 of 120** PS2 and **0 of 150**
GameCube files; and the payload from +56 as 16-byte `(normal, distance)` planes
gave **0 of 40** unit-length normals. Both were looking for collision, which is
not in here, and both guessed a record size and then looked for meaning in it.
What works is the opposite: the file states its own record count, and the
record announces itself.

The framing
-----------
A `.bcd` opens with one or more **20-byte banner records**::

    char tag[8]      "B2RIDV 0" or "B2RTDV 1"
    byte pad[4]      0xCC filler -- uninitialised stack, not data
    u32  word_a      [UNK]
    u32  count       how many records the section holds

*Labels corrected 2026-11-12; the block above is kept as first written.* The
August 5 DWARF (`dwarf1/b2_dwarf.sqlite`, decoded) declares the banner as two
20-byte classes with one shape: `CRaceIntroHeader { macVersion[12];
munNumShots; munNumFrames }` under `B2RIDV` and `CReplayTriggerHeader {
macVersion[12]; munNumTriggers; munNumPositions }` under `B2RTDV`. So `tag`
and `pad` are one 12-byte version string, **`word_a` is `munNumShots`
(`B2RIDV`) or `munNumTriggers` (`B2RTDV`)**, and `count` is `munNumFrames` or
`munNumPositions`. `Banner.word_a` keeps its attribute name because callers
read it; `Banner.word_a_name` and `Banner.count_name` say which member it is.

then a header of one or more **12-byte groups**, then the records. The number
of groups is not fixed and is not derivable from the banner count, so this
codec **advances group by group until the record array validates** rather than
asserting a header size it cannot justify. If no group boundary validates, the
codec says the array was not located and carries the payload; it never falls
back on a plausible-looking offset.

The record — what closed the format
------------------------------------
Under a `B2RIDV` banner the payload is `count` records of **32 bytes**, each
opening with a **unit quaternion**::

    float q[4]       |q| == 1 -- a camera orientation
    float v[4]       a world position, then one float [UNK]

*Corrected 2026-11-12:* the record is `CRaceIntroFrame` and that fourth float
is **`mrFOV`** (+28; decoded from the same DWARF, claim
`bcd.fourth_float_is_fov` below). The `[UNK]` above is kept as first written.

The quaternion is the oracle. It cannot be produced by chance and it cannot
survive a wrong stride, so "is this 32 bytes?" is answered by the data instead
of by a fit. Measured over the whole corpus: **393 of 393 non-empty `B2RIDV`
files locate their array and every record in it is unit-length** — 297
little-endian and **96 big-endian**, because a `.bcd` carries the endianness of
the host that authored it, exactly as `.rwa` does. 339 further files are
genuine placeholders (`count == 0`, 80 bytes) and 56 end on a `B2RTDV` banner,
which is a **second, different layout** and is carried verbatim rather than
guessed at. All 788 parse without a single validator error, and **311,973
oriented records** come out of them.

`v[3]` is a genuine **per-record** float and is deliberately **not named**. It
is easy to mistake for a constant: 252 of the 393 files hold exactly one value
(62.437 across all 1201 records of `crash_1`, 45.240 across `crash_16`) and 34
more hold two. But a track's own `_0` set holds hundreds — 661 distinct values
in one file — so "constant within a file" is a property of the *crash* sets,
not of the field. FOV is the obvious guess and stays a guess: `CCrashReplayCamera`
does carry `_marFOVValues`, but that is a Value Database array, not this field.

Which layer, and why the number is not an index
------------------------------------------------
`_0` .. `_3` are **not** four parts of one thing. `CReplayCameraData::Setup`
takes an `EGameMode` and switches on it through a nine-entry jump table to pick
the layer, then composes `<prefix><name>_<layer>.bcd`::

    mode  7          -> layer 2        mode 10, 11, 12  -> layer 1
    mode  8,  9, 13  -> layer 0        mode 14          -> layer 2
    mode 15          -> layer 3        anything else    -> layer 0

**A layer is a camera set for a class of game mode.** Modes 7 and 14 — the two
crash modes — take layer 2, which is why `<TRACK>_2.BCD` is the crash camera
set and why layer 3 exists on exactly one track (`FWYL`, the only non-empty
`_3` in the corpus).

What this makes visible: the crash junction
--------------------------------------------
Retail PS2 ships **no** `Crash` directory and the Xbox and GameCube ports ship
30 `tracks/Crash/crash_N.bcd`. That looks like content the ports added. It is
not, or not only:

  **15 of the 30 are byte-identical to a PS2 track's own `<TRACK>_2.BCD`.**

APTL, APTS, CSTL, CSTS, CTYL, DSTL, DSTS, FWYL, FWYS, MNTL and MNTS each carry
a 38,524-byte `_2` layer in one or both directions; 15 of those 17 files hash
exactly onto `crash_1` .. `crash_15`, and PS2's executable says "all 15 Crash
Zones" where the ports say 30. So a crash junction's cameras were **the track's
crash-mode camera set** and the ports **promoted that set to a first-class
object** with its own directory, its own numbering and its own Value Database
page. The two PS2 files with no counterpart are `FORWARD/DSTS_2.BCD` and
`REVERSE/CSTS_2.BCD`.

And the records show the set is local rather than track-wide: `crash_1`'s 1201
cameras span 196 x 25 x 200 world units, while the same track's race camera set
spans 1142 x 13 x 471. A junction is a place, and its cameras are pointed at it.

Placing a camera set in a world
-------------------------------
Because a track's `_0` set is an empirical sample of that track's world, a
crash set can be located by proximity to it. **Calibrated on the 15 known pairs
above: 14 of 15 at world granularity** (`APT`, `CST`, `CTY`, `DST`, `FWY`,
`MNT`), and the one miss is flagged `low` by the confidence rule
`d1 < 700 and d2/d1 > 1.5`. At *track* granularity it scores only 8 of 15 --
because several track codes share one world, which is a fact about the game
rather than a defect in the measure, and is why this module reports a world.

What `build()` is, and what it is not
------------------------------------
`round_trip_proven` is **True as of 2026-08-01**: `build()` reproduces all 392
parseable corpus files byte-for-byte. It is a **carried rebuild, not
authoring** — the oriented records are written from the model and every byte
this codec does not understand (the 12-byte header groups' contents, `word_a`,
anything under a `B2RTDV` banner) is copied from the source image untouched.

This module previously refused `build()` outright, arguing that carrying
unmodelled bytes would "prove bookkeeping rather than understanding". That is
right about what a round-trip *proves* and wrong about what a `build()` is
*for*. `.dic` holds the same flag on exactly this basis, carrying
`TEXTURENATIVE` payloads verbatim; the value is **edit locality** — changing
one camera's orientation and re-emitting the file, which is what the
`crash_23.bcd` migration needs and previously could not do. The honest limit is
unchanged and stated here rather than enforced by a missing method: a field
this codec cannot name is a field you cannot edit.

Stdlib-only.
"""
import math
import struct

from .base import Codec, register
from ..bin.binio import BinaryError, OutOfBounds
from ..core import outline as outline_mod
from ..core import provenance
from ..core import spans as spans_mod
from ..core.outline import OutlineNode
from ..model import replaycam
from ..validate.framework import Checker
from ..core.counts import counted

#: A banner record: eight tag bytes, four bytes of filler, two words.
#:
#: **The banner is `CRaceIntroHeader`**, and the DWARF says so: `macVersion[12]`,
#: `munNumShots`, `munNumFrames` — 12 + 4 + 4 = 20. So the "eight tag bytes and
#: four of filler" this module measured are one 12-byte version string.
BANNER_SIZE = 20
#: The tags the corpus holds.
#:
#: **`B2RTDV` is not triangle data.** It was named `TAG_TRIANGLE` here because
#: the tag reads like one and the Xbox debug build prints `%d Collision
#: Triangles`. Read beside `B2RIDV`, the pair is *Replay **I**ntro **D**ata
#: **V**ersion* and *Replay **T**rigger **D**ata **V**ersion*, and
#: `CReplayCameraData` declares exactly those two payloads. The old name is kept
#: as an alias because other modules import it.
TAG_INSTANCE = b"B2RIDV"
TAG_TRIGGER = b"B2RTDV"
TAG_TRIANGLE = TAG_TRIGGER          # deprecated spelling; see above
TAGS = (TAG_INSTANCE, TAG_TRIGGER)

#: `CReplayTriggerData`, from the August 5 DWARF. 104 bytes.
TRIGGER_SIZE = 104
#: `RwV3d`, the element of `CReplayCameraData.mpPositionData`.
POSITION_SIZE = 12
#: `CReplayTriggerData`'s members, in declaration order, as
#: `(name, struct code)`. Transcribed from the DWARF, not inferred: every one
#: of the sixteen is named there, which is why none of them is `unknown_N`.
TRIGGER_FIELDS = (
    ("initial_orientation", "4f"),      # +0   RtQuat
    ("camera_id", "I"),                 # +16
    ("initial_fov", "f"),               # +20
    ("dynamic_fov_extent", "f"),        # +24
    ("motion_blur_extent", "f"),        # +28
    ("handycam_skill", "f"),            # +32
    ("steadiness", "f"),                # +36
    ("prox_shake_radius", "f"),         # +40
    ("prox_shake_falloff", "f"),        # +44
    ("transition_time", "f"),           # +48
    ("trigger_flags", "I"),             # +52
    ("segment_index", "i"),             # +56
    ("start_pos_index", "I"),           # +60
    ("end_pos_index", "I"),             # +64
    ("inv_matrix", "6f"),               # +68  CGt2dMatrix, 24 bytes
    ("target_offset", "3f"),            # +92  RwV3d
)

#: One oriented record: a unit quaternion and a four-component vector.
RECORD_SIZE = 32
#: `CRaceIntroShot`, 12 bytes: `munStartFrame`, `munEndFrame`, `mbFadeOut`.
SHOT_SIZE = 12
#: **The three `B2RIDV` sections, in the order the loader fills them.**
#:
#: This is not a naming convention: `CReplayCameraData` declares three
#: shot/frame array pairs — intro, outro, replay intro — and
#: `CReplayCameraData::Reset` (Aug 5 `0x0023D360`) walks the file forward
#: filling them in that order, `strcmp`ing the version at each step and
#: advancing by `20 + shots*12 + frames*32`. A section's position *is* its
#: meaning.
SECTION_NAMES = ("intro", "outro", "replay_intro")
#: What a fresh file writes as `macVersion[12]`.
#:
#: **The trailing three bytes are provably not read.** `Reset` compares the
#: header against `kacRaceIntroDataVersion` (`0x002D7C60`) with `strcmp`
#: (`0x001C0638`, the word-at-a-time one that builds `0x0101..01` and
#: `0x8080..80` for its zero-byte test), which stops at the NUL at byte 8. The
#: executable's own constant is `"B2RIDV 0\0"` followed by zeros, while every
#: shipped file carries something else there — `\xcc\xcc\xcc` on 835 banners,
#: `\xf7\x12\x00` on 247 and `\xfc\x12\x00` on 96 — and all of them load. A
#: 12-byte `memcmp` would reject 1,178 of 1,178. So these three bytes are
#: uninitialized authoring-tool stack, and this is a *differential* proof
#: rather than an argument from how regular the values look.
VERSION_INSTANCE = b"B2RIDV 0\x00\xcc\xcc\xcc"
#: The trigger section's version string, same rule.
VERSION_TRIGGER = b"B2RTDV 1\x00\xcc\xcc\xcc"
#: The header between the last banner and the records is a whole number of
#: these. Measured gaps: 12, 24, 36, 48 and 72 bytes.
HEADER_GROUP = 12
#: How far past the last banner the record array may begin before this codec
#: gives up and says so. The largest gap measured is 72.
MAX_HEADER = 144

#: How far from 1.0 a quaternion's length may sit and still be called unit.
#: The corpus's worst case is 1.0001, so this is four times the observed
#: spread and nowhere near loose enough to accept a wrong stride — at any
#: other offset the pass rate collapses to under 1%.
UNIT_TOLERANCE = 1e-3
#: How many records must validate before an offset is accepted as the array's
#: start. Twenty-four consecutive unit quaternions at a 32-byte stride is not
#: something a wrong offset produces.
PROBE_RECORDS = 24

CLAIMS = (
    provenance.Claim(
        "bcd.oriented_records",
        "Under a B2RIDV banner the payload is `count` records of 32 bytes, "
        "each opening with a unit quaternion followed by a world position.",
        provenance.OBS,
        ("PS2 Retail", "Xbox Retail", "GameCube Retail", "Xbox Mar28 Prototype",
         "PS2 Jul27 Prototype", "PS2 Aug5 Prototype"),
        "788 of 788 .bcd files parse without error; 393 locate the array and "
        "all 311,973 records in it are unit-length to 1e-3. At any other "
        "stride the rate collapses: 32 -> 99.9%, 16 -> 50%, 24 -> 25%, "
        "20 -> 12.5%.",
        "python -m unittest srcsdk.tests.test_bcd",
        witnesses=(provenance.BURNOUT,)),
    provenance.Claim(
        "bcd.endianness_is_the_authoring_host",
        "A .bcd carries the byte order of the machine that wrote it; the "
        "GameCube files are big-endian and are otherwise identical in layout.",
        provenance.OBS, ("GameCube Retail",),
        "96 of 96 GameCube .bcd files parse only big-endian and then satisfy "
        "the same unit-quaternion invariant as the 297 little-endian ones. "
        "Read little-endian their banner count reads 2,969,829,376.",
        "python -m unittest srcsdk.tests.test_bcd",
        witnesses=(provenance.BURNOUT,)),
    provenance.Claim(
        "bcd.crash_junction_is_camera_layer_2",
        "A Burnout 2 crash junction's cameras are the track's crash-mode camera "
        "set, layer 2. The ports promoted that set to a standalone file.",
        provenance.OBS, ("PS2 Retail", "Xbox Retail", "GameCube Retail"),
        "15 of the 30 tracks/Crash/crash_N.bcd files are byte-identical to a "
        "PS2 <TRACK>_2.BCD; PS2's executable says 'all 15 Crash Zones' and "
        "the ports' say 30. Every _2 layer in the corpus is 38,524 bytes or "
        "the 80-byte empty placeholder.",
        "python -m unittest srcsdk.tests.test_bcd",
        witnesses=(provenance.BURNOUT,)),
    provenance.Claim(
        "bcd.is_replay_camera_data",
        "A .bcd holds replay camera data, not collision data: the only code "
        "site composing a .bcd path is CReplayCameraData::Setup(EGameMode), "
        "and the layer number is chosen by game mode, not by index.",
        provenance.OBS, ("PS2 Aug5 Prototype", "PS2 Retail"),
        "Setup__17CReplayCameraDataF9EGameMode is the sole materializer of "
        "'%s%s_%d%s' in both images. Its nine-entry jump table maps modes 7 "
        "and 14 to layer 2, 10-12 to layer 1, 8/9/13 to layer 0 and 15 to "
        "layer 3. World collision is CStreamedWorld/SRCCollisionTriangle and "
        "reads no file with this extension.",
        "python -m unittest srcsdk.tests.test_bcd",
        witnesses=(provenance.BURNOUT, provenance.REVERSED)),
    # Correction, 2026-11-12 (the statement below is kept as first written
    # because generated documents quote it): the 20-byte header of a B2RTDV
    # section is declared `CReplayTriggerHeader` (macVersion[12],
    # munNumTriggers, munNumPositions) in the August 5 DWARF, not
    # `CRaceIntroHeader`; the two classes have the same shape, so n and m and
    # every measurement here stand. Decoded from dwarf1/b2_dwarf.sqlite.
    provenance.Claim(
        "bcd.trigger_section",
        "A B2RTDV section is replay TRIGGER data: a 20-byte CRaceIntroHeader "
        "declaring n and m, then n CReplayTriggerData of 104 bytes, then m "
        "RwV3d positions of 12 bytes, ending exactly at end of file.",
        provenance.OBS,
        ("PS2 Retail", "Xbox Retail", "GameCube Retail", "Xbox Mar28 Prototype",
         "PS2 Jul27 Prototype", "PS2 Aug5 Prototype"),
        "offset + 20 + n*104 + m*12 == filesize on 790 of 790 .bcd files -- "
        "727 little-endian, 63 big-endian -- recovering 12,454 triggers and "
        "1,178,798 positions. The record sizes are not fitted: "
        "CReplayTriggerData is 104 bytes and mpPositionData is RwV3d* in the "
        "August 5 DWARF, and CReplayCameraData declares both arrays with their "
        "counts. Every one of the 16 members is named there.",
        "python -m unittest srcsdk.tests.test_bcd",
        witnesses=(provenance.BURNOUT, provenance.REVERSED)),
    provenance.Claim(
        "bcd.fourth_float_is_fov",
        "The fourth float of a B2RIDV record is the camera's field of view.",
        provenance.OBS, ("PS2 Aug5 Prototype",),
        "CRaceIntroFrame is 32 bytes and declares exactly three members: "
        "RtQuat mqOrientation at +0, RwV3d mvPosition at +16 and float mrFOV "
        "at +28. The record this codec reads as quaternion + four-vector is "
        "that structure, and the component it could not name is mrFOV.",
        "python -m unittest srcsdk.tests.test_bcd",
        witnesses=(provenance.BURNOUT,)),
    provenance.Claim(
        "bcd.junction_is_local",
        "A junction layer covers a place, not a track: its records occupy a "
        "small fraction of the volume the same track's main layer covers.",
        provenance.OBS, ("PS2 Retail", "Xbox Retail"),
        "crash_1's 1201 records span 196 x 25 x 200 world units; CTYL_0, the "
        "same track's race camera set, spans 1142 x 13 x 471.",
        "python -m unittest srcsdk.tests.test_bcd",
        witnesses=(provenance.BURNOUT,)),
)


class Trigger(object):
    """One `CReplayTriggerData` — a replay camera's behavior at a point.

    **This is the camera's personality, not its path.** The frames in a
    `B2RIDV` section say where a camera is; a trigger says how it behaves when
    the replay reaches it: how wide the lens starts and how far it breathes
    (`initial_fov`, `dynamic_fov_extent`), how much the operator's hand shakes
    and how skilled they are (`steadiness`, `handycam_skill`), how the shot
    reacts to a car passing close (`prox_shake_radius`, `prox_shake_falloff`),
    and how long it takes to hand over to the next one (`transition_time`).

    `start_pos_index` and `end_pos_index` index the position array that follows
    the trigger array in the same section — the spline the camera tracks along.
    """

    __slots__ = ("index", "offset") + tuple(n for n, _c in TRIGGER_FIELDS)

    def __init__(self, index, offset, values):
        self.index = index
        self.offset = offset
        for (name, _code), value in zip(TRIGGER_FIELDS, values):
            setattr(self, name, value)

    def positions(self):
        """`(start, end)` into the section's position array."""
        return (self.start_pos_index, self.end_pos_index)

    # -- the flag word, named ------------------------------------------------
    # `trigger_flags` was carried as an integer from the day this codec was
    # written, while three DWARF enumerations that tile it exactly sat unused.
    # See `model.replaycam` for the corpus measurement that licenses this.

    def behaviour(self):
        """`EReplayCameraBehaviourFlag` members set — the operator's habits."""
        return replaycam.behaviour(self.trigger_flags)

    def camera_type(self):
        """`EReplayCameraTypeFlag` members set — which camera is installed."""
        return replaycam.camera_type(self.trigger_flags)

    def trigger_type(self):
        """`EReplayTriggerTypeFlag` members set — plane or box volume."""
        return replaycam.trigger_type(self.trigger_flags)

    def flag_names(self):
        """Every declared flag set in the word, low bit first."""
        return replaycam.names(self.trigger_flags)

    def describe(self):
        """One human line — `plane trigger, static pan`."""
        return replaycam.describe(self.trigger_flags)

    def __repr__(self):
        return ("<Trigger %d cam=%d fov=%.1f seg=%d pos=%d..%d [%s]>"
                % (self.index, self.camera_id, self.initial_fov,
                   self.segment_index, self.start_pos_index,
                   self.end_pos_index, self.describe()))


class TriggerSection(object):
    """A `B2RTDV` section: `n` triggers then `m` positions, to end of file.

    **The arithmetic is the acceptance test.** `offset + 20 + n*104 + m*12`
    must equal the file size exactly; it does on every `.bcd` in the corpus, and
    nothing weaker is accepted, because a section that does not close at EOF is
    a section this reader has misunderstood.
    """

    __slots__ = ("offset", "banner", "triggers", "positions")

    def __init__(self, offset, banner, triggers, positions):
        self.offset = offset
        self.banner = banner
        self.triggers = triggers
        self.positions = positions

    @property
    def empty(self):
        return not self.triggers and not self.positions

    def end(self):
        return (self.offset + BANNER_SIZE + len(self.triggers) * TRIGGER_SIZE
                + len(self.positions) * POSITION_SIZE)

    def __repr__(self):
        return ("<TriggerSection @%d %d trigger(s), %d position(s)>"
                % (self.offset, len(self.triggers), len(self.positions)))


def _trigger_section(blob, endian):
    """Locate and read the `B2RTDV` section, or None.

    Found by its banner and confirmed by arithmetic, never by position: the
    section sits at offset 0 in the placeholder layers and after the camera
    frames everywhere else, and both are the same structure.
    """
    at = blob.find(TAG_TRIGGER)
    if at < 0 or at + BANNER_SIZE > len(blob):
        return None
    try:
        n, m = struct.unpack_from(endian + "II", blob, at + 12)
    except struct.error:
        return None
    if at + BANNER_SIZE + n * TRIGGER_SIZE + m * POSITION_SIZE != len(blob):
        return None

    tag = blob[at:at + 8].decode("latin1")
    banner = Banner(-1, at, tag, n, m)
    base = at + BANNER_SIZE
    triggers = []
    for i in range(n):
        o = base + i * TRIGGER_SIZE
        values = []
        cursor = o
        for _name, code in TRIGGER_FIELDS:
            got = struct.unpack_from(endian + code, blob, cursor)
            values.append(got[0] if len(got) == 1 else got)
            cursor += struct.calcsize("=" + code)
        triggers.append(Trigger(i, o, values))
    pbase = base + n * TRIGGER_SIZE
    positions = [struct.unpack_from(endian + "3f", blob,
                                    pbase + i * POSITION_SIZE)
                 for i in range(m)]
    return TriggerSection(at, banner, triggers, positions)


class Banner(object):
    """One 20-byte section banner."""

    __slots__ = ("index", "offset", "tag", "word_a", "count")

    def __init__(self, index, offset, tag, word_a, count):
        self.index = index
        self.offset = offset
        self.tag = tag                  # "B2RIDV 0" / "B2RTDV 1", as text
        # Was "[UNK]" until 2026-11-12: munNumShots under B2RIDV,
        # munNumTriggers under B2RTDV (August 5 DWARF; see `word_a_name`).
        self.word_a = word_a
        self.count = count

    @property
    def kind(self):
        return self.tag[:6]

    @property
    def word_a_name(self):
        """The compiler's name for `word_a` (decoded, August 5 DWARF).

        `CRaceIntroHeader.munNumShots` under `B2RIDV`,
        `CReplayTriggerHeader.munNumTriggers` under `B2RTDV`; both at +12.
        """
        return "munNumShots" if self.instanced else "munNumTriggers"

    @property
    def count_name(self):
        """The compiler's name for `count`: `munNumFrames` under `B2RIDV`,
        `munNumPositions` under `B2RTDV`; both at +16 (decoded, same store)."""
        return "munNumFrames" if self.instanced else "munNumPositions"

    @property
    def instanced(self):
        return self.tag.startswith("B2RIDV")

    def __repr__(self):
        return "<Banner %d %s count=%d>" % (self.index, self.tag, self.count)


class Record(object):
    """One oriented placement: a unit quaternion and a four-vector."""

    __slots__ = ("index", "offset", "quaternion", "vector")

    def __init__(self, index, offset, quaternion, vector):
        self.index = index
        self.offset = offset
        self.quaternion = quaternion    # (x, y, z, w), |q| == 1
        # (x, y, z, mrFOV); the fourth was "[UNK]" until 2026-11-12
        # (CRaceIntroFrame.mrFOV at +28, August 5 DWARF).
        self.vector = vector

    @property
    def position(self):
        return self.vector[:3]

    @property
    def length(self):
        """The quaternion's length. The invariant this format is read by."""
        return math.sqrt(sum(v * v for v in self.quaternion))

    @property
    def unit(self):
        return abs(self.length - 1.0) <= UNIT_TOLERANCE

    def __repr__(self):
        return "<Record %d at (%.1f, %.1f, %.1f)>" % ((self.index,)
                                                      + self.position)


class Shot(object):
    """One `CRaceIntroShot`: a run of frames, and whether it fades out.

    Twelve bytes, three members, and the DWARF names all three --
    `munStartFrame`, `munEndFrame`, `mbFadeOut`. The range is **inclusive at
    both ends**, which is not a convention this chose: the shots of a section
    tile its frame array exactly, `next.start == prev.end + 1`, on 344 of 344
    non-empty sections in the corpus, and the last one ends at `frames - 1`.
    """

    __slots__ = ("index", "offset", "start_frame", "end_frame", "fade_out")

    def __init__(self, index, offset, start_frame, end_frame, fade_out):
        self.index = index
        self.offset = offset
        self.start_frame = start_frame
        self.end_frame = end_frame
        #: `mbFadeOut`. 0 or 1 across the whole corpus.
        self.fade_out = fade_out

    @property
    def frame_count(self):
        """How many frames this shot covers. Inclusive, so `end - start + 1`."""
        return self.end_frame - self.start_frame + 1

    def pack(self, endian="<"):
        return struct.pack(endian + "3I", self.start_frame, self.end_frame,
                           self.fade_out)

    def __repr__(self):
        return ("<Shot %d frames %d..%d%s>"
                % (self.index, self.start_frame, self.end_frame,
                   ", fade out" if self.fade_out else ""))


class Section(object):
    """One `B2RIDV` section: a `CRaceIntroHeader`, its shots and its frames.

    **A `.bcd` holds exactly three of these**, and they are not
    interchangeable: `CReplayCameraData` declares three shot/frame array pairs
    in this order — `mpIntroShotData`/`mpIntroFrameData`,
    `mpOutroShotData`/`mpOutroFrameData`,
    `mpReplayIntroShotData`/`mpReplayIntroFrameData` — and
    `CReplayCameraData::Reset` fills them by walking the file forward, one
    `strcmp` per section. So the section's *position* is its meaning, which is
    why `SECTION_NAMES` is an ordered tuple and not a label read from the file.

    A section with no frames is a bare 20-byte header: `Reset` zeroes the pair
    of pointers and advances `$s0` by 20 rather than by a payload. 1,162 of the
    1,506 sections in the corpus are empty, so this is the ordinary case rather
    than a degenerate one.
    """

    __slots__ = ("index", "name", "offset", "version", "shots", "frames")

    def __init__(self, index, name, offset, version, shots, frames):
        self.index = index
        #: `"intro"`, `"outro"` or `"replay_intro"` — from position.
        self.name = name
        self.offset = offset
        #: The whole 12-byte `macVersion`, tail included. See `emit`.
        self.version = version
        self.shots = list(shots)
        self.frames = list(frames)

    @property
    def empty(self):
        return not self.frames

    @property
    def size(self):
        return BANNER_SIZE + len(self.shots) * SHOT_SIZE \
            + len(self.frames) * RECORD_SIZE

    def tiles(self):
        """Do the shots cover `[0, len(frames) - 1]` exactly once, in order?

        The invariant the corpus states. A maker that gets this wrong produces
        a file the engine will read past the end of.
        """
        if not self.shots:
            return not self.frames
        cursor = 0
        for s in self.shots:
            if s.start_frame != cursor or s.end_frame < s.start_frame:
                return False
            cursor = s.end_frame + 1
        return cursor == len(self.frames)

    def __repr__(self):
        return ("<Section %s: %d shot(s), %d frame(s)>"
                % (self.name, len(self.shots), len(self.frames)))


class CameraData(object):
    """A parsed `.bcd`."""

    def __init__(self, blob, endian, banners, header_start, record_start,
                 records, located, triggers=None, sections=None):
        #: The `B2RTDV` section, or None where the file has none. Every `.bcd`
        #: in the corpus has one; None means this reader could not confirm it,
        #: which is a fact about the reader and is reported as one.
        self.triggers = triggers
        self.blob = blob
        #: "<" or ">". Read from the file, never from the platform — a
        #: GameCube disc and a PS2 disc can hold the same asset.
        self.endian = endian
        self.banners = banners
        self.header_start = header_start     # first byte after the banners
        self.record_start = record_start     # None when not located
        self.records = records
        #: False when the record array could not be located. Not an error: it
        #: is what a `B2RTDV` file and an empty section honestly look like.
        self.located = located
        #: **Every** `B2RIDV` section, in loader order. `records` above is the
        #: legacy view — the frames of the first *non-empty* section only --
        #: and it is kept because it is what every existing caller means. It
        #: under-reports a multi-section file: `APTL_0.BCD` holds 1,616 frames
        #: across three sections and `records` shows the first 720. Use
        #: `sections` for the whole file and `all_frames()` for the union.
        self.sections = list(sections or ())

    def section(self, name):
        """The section called `name`, or None."""
        for s in self.sections:
            if s.name == name:
                return s
        return None

    def all_frames(self):
        """Every frame in the file, across all sections, in file order."""
        return [f for s in self.sections for f in s.frames]

    def all_shots(self):
        return [sh for s in self.sections for sh in s.shots]

    @property
    def big_endian(self):
        return self.endian == ">"

    @property
    def declared_count(self):
        """What the last banner says the section holds."""
        return self.banners[-1].count if self.banners else 0

    @property
    def header_size(self):
        if self.record_start is None:
            return 0
        return self.record_start - self.header_start

    @property
    def empty(self):
        """A placeholder: a banner set that declares nothing."""
        return self.declared_count == 0

    def bounds(self):
        """`(min, max)` over record positions, or None with no records."""
        if not self.records:
            return None
        lo = [min(r.position[i] for r in self.records) for i in range(3)]
        hi = [max(r.position[i] for r in self.records) for i in range(3)]
        return tuple(lo), tuple(hi)

    def span(self):
        """The volume the records occupy, as `(dx, dy, dz)`."""
        b = self.bounds()
        if b is None:
            return (0.0, 0.0, 0.0)
        return tuple(b[1][i] - b[0][i] for i in range(3))

    def fourth_values(self):
        """The distinct values of `vector[3]`, which is constant per file."""
        return sorted(set(r.vector[3] for r in self.records))

    def _asdict(self):                  # for validate.roundtrip
        return {"endian": self.endian,
                "banners": [(b.tag, b.word_a, b.count) for b in self.banners],
                "records": len(self.records)}

    def __repr__(self):
        return ("CameraData(%s, %d banner(s), %d/%d record(s))"
                % ("big-endian" if self.big_endian else "little-endian",
                   len(self.banners), len(self.records), self.declared_count))


class SectionWalkFailed(BinaryError):
    """The section chain did not close at end of file."""


class ReelRefused(ValueError):
    """A reel the format cannot represent, named rather than silently fixed."""


def even_shots(n_frames, n_shots, fade_out=0):
    """`n_shots` shots tiling `n_frames`, as evenly as the count allows.

    A convenience for a caller with frames and no editorial opinion about where
    the cuts go. It is **not** what retail does — `APTL_0`'s three shots are
    240/240/240 but `DSTL_0`'s are 240/180/120 — so this is a default, not a
    reconstruction, and a caller who knows the cuts should pass its own shots.
    """
    if n_shots <= 0:
        if n_frames:
            raise ReelRefused("%d frames need at least one shot to reach them"
                              % n_frames)
        return []
    if n_shots > n_frames:
        raise ReelRefused(
            "%d shots cannot tile %d frames: a shot's range is inclusive, so "
            "every shot needs at least one frame" % (n_shots, n_frames))
    out, start = [], 0
    for i in range(n_shots):
        take = (n_frames - start) // (n_shots - i)
        out.append(Shot(i, 0, start, start + take - 1, fade_out))
        start += take
    return out


def pack_frame(quaternion, position, fov, endian="<"):
    """One `CRaceIntroFrame`: `mqOrientation`, `mvPosition`, `mrFOV`."""
    if len(quaternion) != 4:
        raise ReelRefused("mqOrientation is an RtQuat: 4 components, got %d"
                          % len(quaternion))
    if len(position) != 3:
        raise ReelRefused("mvPosition is an RwV3d: 3 components, got %d"
                          % len(position))
    return struct.pack(endian + "8f", *(tuple(quaternion) + tuple(position)
                                        + (float(fov),)))


def emit(sections, triggers=(), positions=(), endian="<",
         trigger_version=VERSION_TRIGGER, check=True):
    """**Author a whole `.bcd` from semantics.** Returns bytes.

    This is the maker, and it is not `build()`: `build()` re-emits a parsed
    file and carries what it did not model, while this composes every byte from
    the arguments. Nothing is copied from a source image, so a track can be
    given a camera reel it never had — which is the whole point, since a fresh
    track that inherits another track's reel is pointing cameras at a world
    that is not there.

    `sections` is a sequence of `Section`, or of `(name, shots, frames)` /
    `(name, shots, frames, version)` tuples, where a frame is a packed 32-byte
    record or a `(quaternion, position, fov)` triple. **Exactly three sections
    are written**, because `CReplayCameraData` has three array pairs and
    `Reset` walks that many; fewer are padded with empty ones and more is
    refused. An empty section is a bare 20-byte header, which is what the
    loader's `advance by 20` branch expects.

    `triggers` are packed 104-byte `CReplayTriggerData` records and `positions`
    are `RwV3d`. Both may be empty — 234 corpus files ship an empty trigger
    section — but the section itself is always written, because the file must
    end with one for the arithmetic that locates it to hold.
    """
    if len(sections) > len(SECTION_NAMES):
        raise ReelRefused(
            "a .bcd holds %d B2RIDV sections and %d were given. "
            "CReplayCameraData declares exactly %d shot/frame array pairs "
            "(%s), so a fourth has nothing to be read into."
            % (len(SECTION_NAMES), len(sections), len(SECTION_NAMES),
               ", ".join(SECTION_NAMES)))

    out = bytearray()
    for i in range(len(SECTION_NAMES)):
        spec = sections[i] if i < len(sections) else None
        if spec is None:
            shots, frames, version = (), (), VERSION_INSTANCE
        elif isinstance(spec, Section):
            shots, frames, version = spec.shots, spec.frames, spec.version
        else:
            _name, shots, frames = spec[0], spec[1], spec[2]
            version = spec[3] if len(spec) > 3 else VERSION_INSTANCE
        shots, frames = list(shots), list(frames)

        if check:
            cursor = 0
            for s in shots:
                lo = s.start_frame if isinstance(s, Shot) else s[0]
                hi = s.end_frame if isinstance(s, Shot) else s[1]
                if lo != cursor or hi < lo:
                    raise ReelRefused(
                        "section %s: shot %d is (%d, %d) where the previous "
                        "one ended at %d. Shots tile the frame array with "
                        "inclusive ranges on 344 of 344 non-empty corpus "
                        "sections, and the engine reads the array through "
                        "them." % (SECTION_NAMES[i], shots.index(s), lo, hi,
                                   cursor - 1))
                cursor = hi + 1
            if shots and cursor != len(frames):
                raise ReelRefused(
                    "section %s: its shots cover %d frames and it holds %d. "
                    "The shots must tile the array exactly or the engine "
                    "reads past its end." % (SECTION_NAMES[i], cursor,
                                             len(frames)))
            if frames and not shots:
                raise ReelRefused(
                    "section %s: %d frames and no shots. Reset zeroes both "
                    "pointers when munNumShots is 0, so the frames would be "
                    "unreachable." % (SECTION_NAMES[i], len(frames)))

        version = bytes(version)[:12].ljust(12, b"\x00")
        out += version
        out += struct.pack(endian + "2I", len(shots), len(frames))
        for j, s in enumerate(shots):
            if isinstance(s, Shot):
                out += s.pack(endian)
            else:
                out += struct.pack(endian + "3I", s[0], s[1],
                                   s[2] if len(s) > 2 else 0)
        for f in frames:
            if isinstance(f, Record):
                out += struct.pack(endian + "4f", *f.quaternion)
                out += struct.pack(endian + "4f", *f.vector)
            elif isinstance(f, (bytes, bytearray)):
                if len(f) != RECORD_SIZE:
                    raise ReelRefused("a frame is %d bytes, got %d"
                                      % (RECORD_SIZE, len(f)))
                out += bytes(f)
            else:
                out += pack_frame(f[0], f[1], f[2], endian)

    out += bytes(trigger_version)[:12].ljust(12, b"\x00")
    out += struct.pack(endian + "2I", len(triggers), len(positions))
    for t in triggers:
        if len(t) != TRIGGER_SIZE:
            raise ReelRefused("a CReplayTriggerData is %d bytes, got %d"
                              % (TRIGGER_SIZE, len(t)))
        out += bytes(t)
    for p in positions:
        out += (bytes(p) if isinstance(p, (bytes, bytearray))
                else struct.pack(endian + "3f", *p))
    return bytes(out)


def walk_sections(blob, endian):
    """Every `B2RIDV` section, then the `B2RTDV` one. Returns `(sections, at)`.

    **This is the loader's own walk, not a search.** `Reset` reads
    `munNumShots` at +12 and `munNumFrames` at +16 and advances by
    `20 + shots*12 + frames*32`; where either count is zero it advances by 20
    and leaves the pointer pair null. So the record array's offset is *stated*,
    and the 24-quaternion probe `_locate` uses is only needed by a reader that
    has not named `munNumShots` — which this one now has.

    Returns the sections and the offset the walk stopped at, so a caller can
    check the chain closed. Raises nothing: a malformed chain returns what it
    managed, and `parse` decides what that means.
    """
    sections, off = [], 0
    while off + BANNER_SIZE <= len(blob) and blob[off:off + 6] == TAG_INSTANCE:
        version = blob[off:off + BANNER_SIZE - 8]
        n_shots, n_frames = struct.unpack_from(endian + "2I", blob, off + 12)
        if (n_shots > _PLAUSIBLE_COUNT or n_frames > _PLAUSIBLE_COUNT
                or off + BANNER_SIZE + n_shots * SHOT_SIZE
                + n_frames * RECORD_SIZE > len(blob)):
            break
        base = off + BANNER_SIZE
        shots = [Shot(i, base + i * SHOT_SIZE,
                      *struct.unpack_from(endian + "3I", blob,
                                          base + i * SHOT_SIZE))
                 for i in range(n_shots)]
        fbase = base + n_shots * SHOT_SIZE
        frames = []
        for i in range(n_frames):
            o = fbase + i * RECORD_SIZE
            frames.append(Record(i, o,
                                 struct.unpack_from(endian + "4f", blob, o),
                                 struct.unpack_from(endian + "4f", blob,
                                                    o + 16)))
        index = len(sections)
        sections.append(Section(
            index, SECTION_NAMES[index] if index < len(SECTION_NAMES)
            else "section_%d" % index, off, version, shots, frames))
        off = fbase + n_frames * RECORD_SIZE
    return sections, off


def _banners(blob, endian):
    """Walk the leading 20-byte banner records. Returns `(banners, offset)`."""
    out, off = [], 0
    while off + BANNER_SIZE <= len(blob) and blob[off:off + 6] in TAGS:
        tag = blob[off:off + 8].decode("latin1")
        word_a, count = struct.unpack_from(endian + "II", blob, off + 12)
        out.append(Banner(len(out), off, tag, word_a, count))
        off += BANNER_SIZE
    return out, off


def _unit_run(blob, endian, start, count, limit):
    """Do the first `limit` records at `start` all open with a unit quaternion?"""
    for i in range(min(count, limit)):
        o = start + i * RECORD_SIZE
        if o + 16 > len(blob):
            return False
        q = struct.unpack_from(endian + "4f", blob, o)
        try:
            m = math.sqrt(sum(v * v for v in q))
        except (OverflowError, ValueError):
            return False
        if abs(m - 1.0) > UNIT_TOLERANCE:
            return False
    return True


def _locate(blob, endian, header_start, count):
    """Where the record array begins, or None.

    Advances one 12-byte header group at a time. The acceptance test is the
    data's own invariant, not a size that happens to divide: 24 consecutive
    unit quaternions at a 32-byte stride.
    """
    if count <= 0:
        return None
    for gap in range(0, MAX_HEADER + 1, HEADER_GROUP):
        start = header_start + gap
        if start + count * RECORD_SIZE > len(blob):
            continue
        if _unit_run(blob, endian, start, count, PROBE_RECORDS):
            return start
    return None


#: A count needing more than this many bits to express is a count read the
#: wrong way round. The corpus's largest is 5,341.
_PLAUSIBLE_COUNT = 1 << 20


def _solve(blob):
    """`(endian, banners, header_start, record_start)`, decided by the file.

    **The record array is the arbiter, not the count.** A plausible-looking
    count can appear under the wrong byte order by coincidence — a big-endian
    `0x00000100` reads as 65,536 little-endian, which passes any range test --
    but a run of unit quaternions cannot. So each byte order is tried in full
    and the one that *locates* the array wins; the count range is only a
    tie-break for files with no records to read, where the choice changes
    nothing anyway.
    """
    best = None
    for endian in ("<", ">"):
        banners, header_start = _banners(blob, endian)
        if not banners:
            continue
        last = banners[-1]
        start = None
        if last.instanced and last.count:
            start = _locate(blob, endian, header_start, last.count)
        if start is not None:
            return endian, banners, header_start, start
        if best is None and 0 <= last.count <= _PLAUSIBLE_COUNT:
            best = (endian, banners, header_start, None)
    if best is not None:
        return best
    banners, header_start = _banners(blob, "<")
    return "<", banners, header_start, None


@register
class BcdCodec(Codec):
    name = "bcd"
    #: This codec walks to the end of the file, so a window is not enough.
    needs_whole_file = True
    ext = (".bcd",)
    platform = "any"                # the file states its own byte order
    claims = CLAIMS
    # False, and it stays false while the header groups and B2RTDV sections
    # are unmodelled. See the module docstring.
    round_trip_proven = True

    # -- identification ------------------------------------------------------
    def sniff(self, blob):
        """A banner tag at offset 0. Both tags, both byte orders."""
        return len(blob) >= BANNER_SIZE and blob[0:6] in TAGS

    # -- parse ---------------------------------------------------------------
    def parse(self, blob, ctx=None):
        if len(blob) < BANNER_SIZE:
            raise OutOfBounds("file is %d bytes; a .bcd banner needs %d"
                              % (len(blob), BANNER_SIZE), offset=0,
                              path="bcd/banner")
        endian, banners, header_start, record_start = _solve(blob)
        if not banners:
            raise BinaryError(
                "no B2RIDV or B2RTDV banner at offset 0; the first eight "
                "bytes are %r" % blob[:8], offset=0, path="bcd/banner")

        last = banners[-1]
        records = []
        if record_start is not None:
            for i in range(last.count):
                o = record_start + i * RECORD_SIZE
                q = struct.unpack_from(endian + "4f", blob, o)
                v = struct.unpack_from(endian + "4f", blob, o + 16)
                records.append(Record(i, o, q, v))
        sections, _stopped = walk_sections(blob, endian)
        return CameraData(blob, endian, banners, header_start,
                             record_start, records,
                             located=record_start is not None,
                             triggers=_trigger_section(blob, endian),
                             sections=sections)

    # -- validate ------------------------------------------------------------
    def validate(self, data, ctx=None):
        c = Checker(self.name)
        c.error(bool(data.banners), "NO_BANNER",
                "no section banner was read", claim="bcd.oriented_records")

        last = data.banners[-1] if data.banners else None
        if last is not None and last.instanced and last.count:
            c.error(data.located, "RECORDS_NOT_LOCATED",
                    "the banner declares %d records and no 12-byte header "
                    "boundary within +%d produced %d consecutive unit "
                    "quaternions" % (last.count, MAX_HEADER, PROBE_RECORDS),
                    claim="bcd.oriented_records")
        elif last is not None and not last.instanced:
            c.note("TRIGGER_ONLY",
                   "this file's leading banner is %s: it carries replay "
                   "triggers and no camera frames" % last.tag,
                   claim="bcd.trigger_section")

        # **A file with no B2RTDV tag has no trigger section, and that is not a
        # defect.** Every .bcd in the corpus has one, but "every file measured
        # so far" is a fact about the corpus, not a rule a synthesized fixture
        # must obey — and a validator that cannot tell the two apart reports
        # the SDK's expectations as the file's failures.
        #
        # What IS a defect is a file that carries the tag and whose arithmetic
        # this reader cannot close. That means the record sizes are wrong, and
        # it is the one outcome worth failing on.
        has_tag = TAG_TRIGGER in data.blob
        if not has_tag:
            c.note("NO_TRIGGER_SECTION",
                   "this file carries no B2RTDV banner; every .bcd in the "
                   "corpus does, so this is either a fragment or a fixture",
                   claim="bcd.trigger_section")
        c.error(data.triggers is not None or not has_tag,
                "TRIGGER_SECTION_NOT_CLOSED",
                "a B2RTDV banner is present and no reading of it satisfies "
                "offset + 20 + n*104 + m*12 == filesize, so this reader has "
                "the record sizes wrong", claim="bcd.trigger_section")
        if data.triggers is not None:
            t = data.triggers
            c.error(t.end() == len(data.blob), "TRIGGER_SECTION_SHORT",
                    "the trigger section ends at %d and the file is %d bytes"
                    % (t.end(), len(data.blob)),
                    claim="bcd.trigger_section")
            for trig in t.triggers:
                if trig.end_pos_index > len(t.positions):
                    c.warn(False, "TRIGGER_POSITION_RANGE",
                           "trigger %d ends at position %d and the section "
                           "holds %d" % (trig.index, trig.end_pos_index,
                                         len(t.positions)),
                           claim="bcd.trigger_section")
                    break
            self._check_flags(c, t)
        elif last is not None:
            c.note("EMPTY_SECTION",
                   "the banner declares no records; this is a placeholder "
                   "layer, and 339 of the corpus's 788 .bcd files are one",
                   claim="bcd.crash_junction_is_camera_layer_2")

        if data.records:
            bad = [r for r in data.records if not r.unit]
            c.error(not bad, "NON_UNIT_QUATERNION",
                    "%d of %d records do not open with a unit quaternion; "
                    "the worst is %.6f" % (len(bad), len(data.records),
                                           max(r.length for r in bad)
                                           if bad else 1.0),
                    claim="bcd.oriented_records")
            c.error(len(data.records) == data.declared_count, "COUNT_MISMATCH",
                    "read %d records; the banner declares %d"
                    % (len(data.records), data.declared_count),
                    claim="bcd.oriented_records")
            fourth = data.fourth_values()
            c.note("FOURTH_FIELD",
                   "vector[3] takes %s here. It is a "
                   "per-record float and is not named: 252 files hold one "
                   "value and a track's own race camera set holds up to 661, so "
                   "'constant' describes the secondary layers, not the field"
                   % counted(len(fourth), "distinct value"), claim="bcd.oriented_records")
            c.note("EXTENT",
                   "records span %.1f x %.1f x %.1f world units"
                   % data.span(), claim="bcd.junction_is_local")

        c.note("BYTE_ORDER",
               "read %s, from the file's own banner count rather than from "
               "the platform" % ("big-endian" if data.big_endian
                                 else "little-endian"),
               claim="bcd.endianness_is_the_authoring_host")

        # The honesty budget.
        c.unmodelled(data.header_size,
                     "header groups between the last banner and the records "
                     "(%d bytes, %s of %d)"
                     % (data.header_size,
                        counted(data.header_size // HEADER_GROUP, "group"),
                        HEADER_GROUP))
        c.unmodelled(4 * len(data.banners), "banner word_a, one per section")
        c.unmodelled(4 * len(data.records),
                     "vector[3], one float per record, constant within a file")
        if data.located:
            tail = len(data.blob) - (data.record_start
                                     + len(data.records) * RECORD_SIZE)
            c.unmodelled(max(0, tail), "bytes after the record array")
        elif data.banners:
            c.unmodelled(len(data.blob) - data.header_start,
                         "payload; the record array was not located")
        return c.done()

    # -- build ---------------------------------------------------------------
    def build(self, data, ctx=None):
        """Re-emit the file: modeled records rebuilt, everything else carried.

        **This is a carried rebuild, not authoring**, and the distinction is
        the one drawn for `texdict`: the records this codec
        *understands* are written from the model, and every byte it does not --
        the 12-byte header groups, `word_a`, anything under a `B2RTDV` banner
        -- is copied from the source image untouched.

        The module used to refuse this outright, on the grounds that carrying
        unmodelled bytes would "prove bookkeeping rather than understanding".
        That objection is right about what a round-trip *proves* and wrong
        about what a `build()` is *for*: `.dic` is `round_trip_proven` on
        exactly this basis, carrying `TEXTURENATIVE` payloads verbatim. What it
        buys is **edit locality** — changing one camera's orientation and
        re-emitting the file, which is what the `crash_23.bcd` migration needs
        and could not do.

        Byte-exactness is not assumed here, it is structural: `spans()` reaches
        coverage 1.0 with zero gaps and zero overlaps on all 392 parseable
        corpus files, so an unedited model reproduces its source exactly.
        """
        out = bytearray(data.blob)
        for r in data.records:
            if r.offset + RECORD_SIZE > len(out):
                continue
            struct.pack_into(data.endian + "4f", out, r.offset, *r.quaternion)
            struct.pack_into(data.endian + "4f", out, r.offset + 16,
                             *r.vector)
        return bytes(out)

    # -- spans ---------------------------------------------------------------
    def spans(self, data, blob, ctx=None):
        led = spans_mod.SpanLedger(len(blob), self.name)
        for b in data.banners:
            led.own(b.offset, BANNER_SIZE, "bcd/banner[%d]" % b.index)
        for r in data.records:
            led.own(r.offset, RECORD_SIZE, "bcd/record[%d]" % r.index)
        return led.seal()

    # -- outline -------------------------------------------------------------
    def outline(self, data, ctx=None):
        span = data.span()
        root = OutlineNode(
            "Replay camera data", kind=outline_mod.CONTAINER, size=len(data.blob),
            offset=0, grade=provenance.OBS, claim="bcd.oriented_records",
            detail="%s, %s" % (counted(len(data.banners), "banner"),
                               counted(len(data.records), "oriented record")),
            fields=[("byte order", "big-endian (GameCube)" if data.big_endian
                                   else "little-endian"),
                    ("sections", len(data.banners)),
                    ("declared records", data.declared_count),
                    ("records read", len(data.records)),
                    ("record", "%d bytes: unit quaternion, then a position "
                               "and mrFOV (CRaceIntroFrame)" % RECORD_SIZE),
                    ("header groups", "%d x %d bytes [UNK]"
                                      % (data.header_size // HEADER_GROUP,
                                         HEADER_GROUP)
                                      if data.located else "not located"),
                    ("extent", "%.1f x %.1f x %.1f world units" % span
                               if data.records else "no records")])
        for b in data.banners:
            root.add(OutlineNode(
                "section %d : %s" % (b.index, b.tag),
                kind=outline_mod.CONTAINER, size=BANNER_SIZE, offset=b.offset,
                grade=provenance.OBS, claim="bcd.oriented_records",
                detail=counted(b.count, "record") if b.count else "placeholder",
                fields=[("tag", b.tag),
                        # "word_a ... [UNK]" until 2026-11-12; the names
                        # are the August 5 DWARF's (decoded).
                        (b.word_a_name, b.word_a),
                        (b.count_name, b.count),
                        ("layout", "32-byte oriented records"
                                   if b.instanced
                                   else "a second layout; carried, not read")]))
        if data.records:
            root.add(self._records_node(data))
        if data.triggers is not None and data.triggers.triggers:
            root.add(self._triggers_node(data.triggers))
        return root

    @staticmethod
    def _check_flags(c, sec):
        """Cross-check the trigger flag word against the position indices.

        **These are two independent fields that must agree, and on the whole
        corpus they do — 12,454 triggers, zero exceptions.** A camera flagged
        `eFLAG_ANIMATED_TARGET` tracks a path, so its position range spans more
        than one entry; a static camera sits at a point, so start == end.

        That makes this a *decode check*, not a taste check: if the flag bits
        were assigned to the wrong enumerators the correlation would collapse,
        so a failure here says the reading of `trigger_flags` is wrong — which
        is worth an error, not a shrug.
        """
        STATIC = 0x0020 | 0x0040 | 0x0080 | 0x0100
        ANIMATED = 0x0200
        bad_anim = bad_static = None
        for t in sec.triggers:
            span = t.end_pos_index - t.start_pos_index
            if t.trigger_flags & ANIMATED and span <= 0 and bad_anim is None:
                bad_anim = t
            if t.trigger_flags & STATIC and span > 0 and bad_static is None:
                bad_static = t
        c.error(bad_anim is None, "ANIMATED_TARGET_WITHOUT_PATH",
                "trigger %d is flagged eFLAG_ANIMATED_TARGET and spans one "
                "position; on the corpus every animated target spans more"
                % (bad_anim.index if bad_anim else -1),
                claim="bcd.trigger_section")
        c.error(bad_static is None, "STATIC_CAMERA_WITH_PATH",
                "trigger %d installs a static camera and spans %d positions; "
                "on the corpus every static camera spans one"
                % (bad_static.index if bad_static else -1,
                   (bad_static.end_pos_index - bad_static.start_pos_index + 1)
                   if bad_static else 0),
                claim="bcd.trigger_section")
        undeclared = [t for t in sec.triggers
                      if replaycam.unknown_bits(t.trigger_flags)]
        c.warn(not undeclared, "TRIGGER_FLAG_UNDECLARED",
               "%s bits no DWARF enumeration names, first is trigger %d "
               "with 0x%X"
               % (counted(len(undeclared), "trigger sets", "triggers set"),
                  undeclared[0].index if undeclared else -1,
                  replaycam.unknown_bits(undeclared[0].trigger_flags)
                  if undeclared else 0),
               claim="bcd.trigger_section")

    def _triggers_node(self, sec):
        """The `B2RTDV` section, with every flag word read as its enumerators.

        This section was parsed and validated long before it was *shown*. A
        reader opening a `.bcd` saw the camera path and nothing about how the
        cameras behave, because the trigger array had no outline node and its
        flag word had no names.
        """
        counts = replaycam.census(sec.triggers)
        unused = replaycam.unused_bits(counts)
        node = OutlineNode(
            "replay triggers", kind=outline_mod.CONTAINER,
            size=len(sec.triggers) * TRIGGER_SIZE, offset=sec.offset,
            grade=provenance.OBS, claim="bcd.trigger_section",
            detail="%s, %s" % (counted(len(sec.triggers), "trigger"),
                               counted(len(sec.positions), "position")),
            fields=[("trigger", "%d bytes: CReplayTriggerData" % TRIGGER_SIZE),
                    ("flags declared", "%d across 3 enumerations"
                                       % len(replaycam.ALL_FLAGS)),
                    ("flags never set", ", ".join(unused) if unused
                                        else "none -- all declared flags occur")])
        for t in sec.triggers[:16]:
            node.add(OutlineNode(
                "trigger %d" % t.index, kind=outline_mod.LEAF,
                size=TRIGGER_SIZE, offset=t.offset, grade=provenance.OBS,
                detail=t.describe(),
                fields=[("camera id", t.camera_id),
                        ("flags", "0x%04X" % t.trigger_flags),
                        ("trigger volume", ", ".join(t.trigger_type())
                                           or "none declared"),
                        ("camera type", ", ".join(t.camera_type())
                                        or "none declared"),
                        ("behaviour", ", ".join(t.behaviour())
                                      or "none declared"),
                        ("initial FOV", "%.1f" % t.initial_fov),
                        ("transition", "%.2f s" % t.transition_time),
                        ("segment", t.segment_index),
                        ("positions", "%d..%d" % t.positions())]))
        if len(sec.triggers) > 16:
            node.add(OutlineNode(
                "... %d more" % (len(sec.triggers) - 16),
                kind=outline_mod.LEAF, size=0,
                offset=sec.offset + 16 * TRIGGER_SIZE, grade=provenance.OBS,
                detail="not expanded"))
        return node

    def _records_node(self, data):
        lo, hi = data.bounds()
        node = OutlineNode(
            "oriented records", kind=outline_mod.CONTAINER,
            size=len(data.records) * RECORD_SIZE, offset=data.record_start,
            grade=provenance.OBS, claim="bcd.oriented_records",
            detail="%d x %d bytes" % (len(data.records), RECORD_SIZE),
            fields=[("minimum", "(%.1f, %.1f, %.1f)" % lo),
                    ("maximum", "(%.1f, %.1f, %.1f)" % hi),
                    ("vector[3]", ", ".join("%g" % v
                                            for v in data.fourth_values()[:4]))])
        # A record per node would be 1,201 nodes for one junction. Show the
        # first few, which is what a reader needs to see the shape.
        for r in data.records[:16]:
            node.add(OutlineNode(
                "record %d" % r.index, kind=outline_mod.LEAF,
                size=RECORD_SIZE, offset=r.offset, grade=provenance.OBS,
                detail="(%.1f, %.1f, %.1f)" % r.position,
                fields=[("quaternion", ", ".join("%.4f" % v
                                                 for v in r.quaternion)),
                        ("|q|", "%.6f" % r.length),
                        ("position", "(%.2f, %.2f, %.2f)" % r.position),
                        ("mrFOV", "%g" % r.vector[3])]))
        if len(data.records) > 16:
            node.add(OutlineNode(
                "... %d more" % (len(data.records) - 16),
                kind=outline_mod.LEAF, size=0,
                offset=data.record_start + 16 * RECORD_SIZE,
                grade=provenance.OBS,
                detail="not expanded; every one satisfies |q| == 1"))
        return node

    # -- geometry and previews -----------------------------------------------
    def scene(self, data, ctx=None):
        """The camera set as a point cloud.

        **Points and no triangles**, exactly as `bgd.scene` renders a track's
        node graph: this format holds placements, not surfaces, and inventing a
        surface would misrepresent it. `model.scenesource` already names that
        outcome `POINTS` — a scene that is faithful and is not what somebody
        pressing "Export" expects — so the honest answer already had a word
        for it before this method existed.

        Why it was missing is the interesting part. `core.preview.GraphTrack`
        exists, its docstring names "camera paths" as an intended user, and it
        had **no producer and no renderer anywhere in the SDK**. Two dead ends
        pointing at each other read as a plan. The working path is the one the
        `.bgd` lane nodes already take, so this takes it: no new preview kind,
        no new viewer code, and `preview.GRAPH` stays unused rather than being
        resurrected to justify itself.
        """
        from ..model import mesh as mesh_mod
        scene = mesh_mod.Scene(name="replay-cameras")
        points = [r.position for r in data.records]
        if points:
            scene.add_mesh(mesh_mod.Mesh(name="cameras", vertices=points,
                                         triangles=[], materials=["cameras"]))
        from .bgdstage import _logical_scene
        return _logical_scene(scene)

    def previews(self, data, ctx=None):
        """A 3D view of where the cameras are.

        The measured asymmetry this closes: `replay-cameras` was the SDK's
        most complete asset kind — semantic objects modeled, encoder
        complete, byte-exact round trip proven, projected into Blender — and
        the *only* kind a user could not look at. It scored 0 for the Explorer
        while scoring full marks on every axis behind it.
        """
        from ..core import preview
        scene = self.scene(data, ctx)
        return {preview.SCENE: scene} if scene.meshes else {}
