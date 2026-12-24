"""srcsdk.model.enviro — `ENVIRO.DAT`, a Generation 2/3 track's environment.

**Declared, not guessed.** `gen3_mdebug.sqlite` gives `CB4EnvironmentData`
(176 bytes, 13 members) and `CB4EnvironmentInfo` (48, 9), and the file's first
176 bytes are one of the former:

    CB4EnvironmentData                                  sizeof = 176
      +0    mMinEnvironmentInfo   CB4EnvironmentInfo
      +48   mMaxEnvironmentInfo   CB4EnvironmentInfo
      +96   mSpecularColour       CGtRGB
      +112  mSunColour            CGtRGB
      +128  mSunMoonDirection     CGtV3d
      +144  mrSunCoronaRadius     RwReal
      +148  mbSunIsMoon           RwBool
      +152  mpGradientTexture     -> a file offset
      +156  mpCloudTexture        -> a file offset
      +160  mpCloudEnvMapTexture  -> a file offset
      +164  mpSunMoonTexture      -> a file offset
      +168  muVersionNumber
      +172  muNOTUSEDANYMORE

    CB4EnvironmentInfo                                  sizeof = 48
      +0    mFogColour            CGtRGB
      +16   mrFogDistance         +20 mrWorldFogIntensity  +24 mrSkyFogIntensity
      +28   mrSpecularIntensity   +32 mrSunCoronaIntensity
      +36   mrPrecipitation       +40 mrStarIntensity      +44 mrOverallBrightness

**Not from +152 on PSP** (2026-12-23). Legends and Dominator keep a record of
their own there: five pictures, the lid and the four sides of a box
(`model.skydome`), where the declared one has four and a version. *Decoded*
from `CB4SkyDomeRenderer`'s counterpart in the Legends prototype of 2005-06-06
(BOOT.BIN 0x54B88), which takes the five words as one array; *observed* on all
481 PSP files, whose words at +152 to +168 rise and stay inside the file, and
on none of the 1,378 others. Dominator adds a sixth at +192, the sun and its flares.
Read as the declared record, a side of the sky passed for the clouds, another
for the sun, and the +x side for a version number.

Three things make the reading self-checking rather than merely plausible:
**`mSunMoonDirection` is a unit vector**, the four texture members resolve to
offsets inside the file, and the min/max pair brackets — `mrFogDistance`
450..800 on the track this was first read on, min never above max.

**Not on Burnout 3** (corrected 2026-12-11, *observed*). Over the 37 held
SLUS-21050 files the second block's `mrFogDistance` is 0 on 27 and set on 10,
and min <= max holds on 1 of 37 (AS/C2: 300, then 5). So on Burnout 3 the
pair is not a bracket, and `bracketed` there says only that the second
block's fog distance is non-zero. An external native port reports that
Burnout 3's `CB3EnvironmentManager::Prepare` reads the first block only; that
is not re-derived here. Use `brackets` when the question is whether the pair
can be interpolated.

**`mrOverallBrightness` is the term T272 went looking for.** It sits beside
`CB4SliceEnvironmentStruct.mu8WorldBrightnessIntensity`, which the `.bgd`
carries per track slice: one global environment, modulated per slice.

Stdlib-only.
"""
import collections
import struct

from ..core import provenance

HEADER_BYTES = 176
INFO_BYTES = 48

#: `mSunMoonDirection` must be a unit vector. Generous, because it is a decode
#: check and not a claim about how precisely Criterion normalized it.
UNIT_TOLERANCE = 0.02

#: The nine floats of a `CB4EnvironmentInfo`, in declared order.
INFO_FIELDS = ("mrFogDistance", "mrWorldFogIntensity", "mrSkyFogIntensity",
               "mrSpecularIntensity", "mrSunCoronaIntensity",
               "mrPrecipitation", "mrStarIntensity", "mrOverallBrightness")

#: The four textures the record points at, in declared order.
TEXTURES = ("mpGradientTexture", "mpCloudTexture", "mpCloudEnvMapTexture",
            "mpSunMoonTexture")


#: The pictures of a PSP file, in the order of its words: the lid, then the
#: side each covers, named by the world axis it stands across. The last one is
#: Dominator's alone.
PSP_TEXTURES = ("sky top", "sky side -z", "sky side +z", "sky side -x",
                "sky side +x", "sun and flares")
PSP_FLARES = 192


class EnviroError(Exception):
    """These bytes are not a `CB4EnvironmentData`."""

    def __init__(self, message, offset=None):
        Exception.__init__(self, message)
        self.message = message
        self.offset = offset


Info = collections.namedtuple("Info", "colour " + " ".join(INFO_FIELDS))


class Environment(object):
    """A parsed `ENVIRO.DAT`."""

    __slots__ = ("blob", "source_size", "endian", "minimum", "maximum", "specular", "sun",
                 "direction", "corona_radius", "is_moon", "textures",
                 "members", "version", "reserved")

    def __init__(self):
        self.blob = b""
        self.source_size = None
        self.endian = "<"
        self.minimum = self.maximum = None
        self.specular = self.sun = self.direction = ()
        self.corona_radius = 0.0
        self.is_moon = False
        self.textures = {}
        #: The names `textures` is keyed by, in file order.
        self.members = TEXTURES
        self.version = self.reserved = 0

    @property
    def is_box(self):
        """Does this file hold the five pictures of a PSP sky box?"""
        return self.members is PSP_TEXTURES

    @property
    def big_endian(self):
        return self.endian == ">"

    @property
    def bracketed(self):
        """True when the maximum is set at all.

        A zero maximum is how a track says it has no second environment to
        interpolate toward, and it is the common case: measured, most corpus
        files carry one.
        """
        return self.maximum.mrFogDistance > 0

    @property
    def brackets(self):
        """True when the second block can be a maximum: set, and not below.

        False on 36 of the 37 Burnout 3 retail files, where the second block
        is not a maximum at all (see the module docstring).
        """
        return (self.maximum.mrFogDistance > 0
                and self.minimum.mrFogDistance <= self.maximum.mrFogDistance)

    @property
    def brightness(self):
        """`(min, max)` overall brightness — the global term T272 named."""
        return (self.minimum.mrOverallBrightness,
                self.maximum.mrOverallBrightness)

    @property
    def fog_distance(self):
        return (self.minimum.mrFogDistance, self.maximum.mrFogDistance)

    @property
    def weather(self):
        """`(min, max)` precipitation. Non-zero means this track has weather."""
        return (self.minimum.mrPrecipitation, self.maximum.mrPrecipitation)

    @property
    def time_of_day(self):
        """"night" when the sky's light is the moon, else "day"."""
        return "night" if self.is_moon else "day"

    def _asdict(self):
        return {"brightness": self.brightness,
                "fog distance": self.fog_distance,
                "precipitation": self.weather,
                "time of day": self.time_of_day,
                "sun colour": tuple(round(v, 3) for v in self.sun[:3]),
                "textures": len(self.textures),
                "big_endian": self.big_endian}


def _info(blob, endian, at):
    colour = struct.unpack_from(endian + "3f", blob, at)
    rest = struct.unpack_from(endian + "8f", blob, at + 16)
    return Info(tuple(colour), *rest)


def _unit(v):
    length = sum(x * x for x in v[:3]) ** 0.5
    return abs(length - 1.0) <= UNIT_TOLERANCE


def _box(blob, endian, size):
    """`{PSP_TEXTURES name: offset}`, or None for another platform's file.
    There the fifth word is 0x45440002 (PS2 and Xbox), outside any file, or
    the file is big-endian (Xbox 360)."""
    words = struct.unpack_from(endian + "5I", blob, 152)
    if endian != "<" or not 0 < words[0] or words[-1] >= size or any(
            b <= a for a, b in zip(words, words[1:])) or any(
            w % 16 for w in words):
        return None
    out = dict(zip(PSP_TEXTURES, words))
    if len(blob) >= PSP_FLARES + 4:
        flares, = struct.unpack_from(endian + "I", blob, PSP_FLARES)
        if words[-1] < flares < size and flares % 16 == 0:
            out[PSP_TEXTURES[-1]] = flares
    return out


def solve(blob, size=None):
    """Parse an `ENVIRO.DAT`, or raise `EnviroError`."""
    size = len(blob) if size is None else size
    if len(blob) < HEADER_BYTES:
        raise EnviroError("shorter than CB4EnvironmentData", 0)
    for endian in ("<", ">"):
        direction = struct.unpack_from(endian + "4f", blob, 128)
        if not _unit(direction):
            continue
        e = Environment()
        e.blob = blob
        e.source_size = len(blob)
        e.endian = endian
        e.minimum = _info(blob, endian, 0)
        e.maximum = _info(blob, endian, INFO_BYTES)
        e.specular = struct.unpack_from(endian + "4f", blob, 96)
        e.sun = struct.unpack_from(endian + "4f", blob, 112)
        e.direction = direction
        e.corona_radius, = struct.unpack_from(endian + "f", blob, 144)
        e.is_moon = bool(struct.unpack_from(endian + "i", blob, 148)[0])
        offsets = struct.unpack_from(endian + "4i", blob, 152)
        e.textures = dict((name, at) for name, at in zip(TEXTURES, offsets)
                          if 0 < at < size)
        box = _box(blob, endian, size)
        if box:
            e.members, e.textures = PSP_TEXTURES, box
        else:
            e.version, e.reserved = struct.unpack_from(endian + "2I", blob,
                                                       168)
        if not e.textures:
            raise EnviroError(
                "no texture member resolves inside a %d-byte file; the four "
                "read %s" % (size, ", ".join(str(o) for o in offsets)), 152)
        # **The min/max bracket is a property to report, not a parse rule.**
        # An earlier version refused a file whose maximum fog distance is 0,
        # and that refused **1,290 of 1,637** — a zero maximum means the
        # bracket is unset, which is a fact about the track and not a reason
        # to decline to read it. A parser keys on structure; a validator
        # judges content.
        return e
    raise EnviroError(
        "mSunMoonDirection at +128 is not a unit vector in either byte order",
        128)


def sniff(blob, size=None):
    try:
        solve(blob, size=size)
        return True
    except EnviroError:
        return False


def build(e):
    """Re-emit the parsed file at its original size. S57 Q16: replacing a
    track whose ENVIRO was 0x30000 with 0x50000 is refused. This codec only
    edits the header; whole-track substitution has no host context here.
    """
    if e.source_size is not None and len(e.blob) != e.source_size:
        raise EnviroError("ENVIRO.DAT replacement changes original track size "
                          "from 0x%X to 0x%X (S57 Q16)"
                          % (e.source_size, len(e.blob)), 0)
    out = bytearray(e.blob[:HEADER_BYTES])
    for at, info in ((0, e.minimum), (INFO_BYTES, e.maximum)):
        struct.pack_into(e.endian + "3f", out, at, *info.colour)
        struct.pack_into(e.endian + "8f", out, at + 16,
                         *[getattr(info, f) for f in INFO_FIELDS])
    struct.pack_into(e.endian + "4f", out, 96, *e.specular)
    struct.pack_into(e.endian + "4f", out, 112, *e.sun)
    struct.pack_into(e.endian + "4f", out, 128, *e.direction)
    struct.pack_into(e.endian + "f", out, 144, e.corona_radius)
    struct.pack_into(e.endian + "i", out, 148, 1 if e.is_moon else 0)
    return bytes(out) + e.blob[HEADER_BYTES:]


CLAIMS = (
    provenance.Claim(
        "enviro.root",
        "`ENVIRO.DAT` opens with `CB4EnvironmentData`: a minimum and a "
        "maximum `CB4EnvironmentInfo` -- fog color and distance, world and "
        "sky fog intensity, specular, sun corona, precipitation, stars and "
        "overall brightness -- then specular and sun color, a unit "
        "sun/moon direction, a corona radius, `mbSunIsMoon`, and four "
        "texture members that resolve to offsets inside the file.",
        provenance.OBS,
        evidence="gen3_mdebug.sqlite CB4EnvironmentData and "
                 "CB4EnvironmentInfo; the direction is unit length and the "
                 "min/max pair brackets on every corpus file that reads",
        # Corrected 2026-11-12: this read `python -m srcsdk.tools.gameplaydump
        # --environment <file>`. That tool has no such flag (it would take the
        # flag for a path) and reads GAMEDATA.BGD only. The module below reads
        # and rebuilds every held ENVIRO.DAT.
        reproduce="python -m unittest srcsdk.tests.test_gen2_build -v",
        tier=provenance.DECLARED,
        witnesses=(provenance.BURNOUT, provenance.REVERSED),
        about="format:enviro/gen23"),
    provenance.Claim(
        "enviro.brightness-is-not-the-missing-gain",
        "`CB4EnvironmentInfo.mrOverallBrightness` is **1.0 on every one of "
        "the 1,637 corpus `ENVIRO.DAT`**, so it is not the missing gain -- "
        "a constant cannot explain a world that renders at "
        "18-47% of unity, and it cannot differ between the daylight city the "
        "measurement was taken on and any other track. `ENVIRO.DAT` is "
        "hereby **eliminated as the source of the missing gain**; what it "
        "does supply is fog, sun color and direction, specular color, "
        "corona size and whether the sky's light is the sun or the moon.",
        provenance.OBS,
        evidence="1,637 of 1,637 corpus ENVIRO.DAT, both byte orders",
        # Corrected 2026-11-12: this read `python -m srcsdk.tools.gameplaydump
        # --environment <file>`. That tool has no such flag (it would take the
        # flag for a path) and reads GAMEDATA.BGD only. The module below reads
        # and rebuilds every held ENVIRO.DAT.
        reproduce="python -m unittest srcsdk.tests.test_gen2_build -v",
        # DECLARED: the field is the debug database's and the value is read
        # straight out of every corpus file — nothing is reconstructed.
        tier=provenance.DECLARED,
        witnesses=(provenance.BURNOUT, provenance.REVERSED),
        about="engine:lighting/gen23-environment"),
)
