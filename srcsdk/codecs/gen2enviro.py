"""
Generation 2/3 track environment — `ENVIRO.DAT`.

Fog, sun, specular, corona, weather and day/night for one track.
`model.enviro` owns the layout, which is `CB4EnvironmentData` as the debug
database declares it; this file turns it into the answers a codec must give.

**`.dat` is a weak extension** and four Generation 2/3 containers share it. The
claim here is the one thing none of the other three can accidentally satisfy:
**`mSunMoonDirection` at +128 is a unit vector**, and the four texture members
after it resolve to offsets inside the file.
"""
from ..core import outline as outline_mod
from ..core import provenance
from ..core import spans as spans_mod
from ..model import enviro as enviro_mod
from .base import Checker, Codec, OutlineNode, register


class Gen2EnviroCodec(Codec):

    ext = ()
    weak_ext = (".dat",)
    name = "gen2enviro"
    title = "Generation 2/3 track environment"
    concept = "track-world-visual"
    #: Measured, not `validate.corpus` (no Burnout 2 build holds an
    #: `ENVIRO.DAT`): every `ENVIRO.DAT` in the corpus the codec sniffs
    #: rebuilds byte for byte, 1,822 of 1,822 on 2026-10-02, and an edit to the
    #: record survives a re-parse and stays inside it (`tests/test_gen2_build`).
    round_trip_proven = True
    claims = enviro_mod.CLAIMS

    def sniff(self, blob):
        return enviro_mod.sniff(blob)

    def parse(self, blob, ctx=None):
        return enviro_mod.solve(blob)

    def build(self, t, ctx=None):
        return enviro_mod.build(t)

    def outline(self, t, ctx=None):
        root = OutlineNode(
            "Track environment", kind=outline_mod.CONTAINER, offset=0,
            size=len(t.blob), grade=provenance.OBS, claim="enviro.root",
            fields=[("time of day", t.time_of_day),
                    ("sun color", _rgb(t.sun)),
                    ("specular color", _rgb(t.specular)),
                    ("sun/moon direction", _rgb(t.direction)),
                    ("corona radius", round(t.corona_radius, 4)),
                    ("interpolated", t.bracketed),
                    ("byte order", "big" if t.big_endian else "little")])
        for label, info in (("minimum", t.minimum), ("maximum", t.maximum)):
            node = OutlineNode(
                "%s environment" % label, kind=outline_mod.LEAF,
                offset=0 if label == "minimum" else enviro_mod.INFO_BYTES,
                size=enviro_mod.INFO_BYTES, grade=provenance.OBS,
                claim="enviro.root",
                fields=[("mFogColour", _rgb(info.colour))]
                + [(f, round(getattr(info, f), 4))
                   for f in enviro_mod.INFO_FIELDS])
            root.children.append(node)
        textures = OutlineNode(
            "textures (%d)" % len(t.textures), kind=outline_mod.CONTAINER,
            grade=provenance.OBS, claim="enviro.root",
            detail="the lid and the four sides of the sky box, embedded in "
                   "this file" if t.is_box else
                   "the sky gradient, the clouds, the cloud environment map "
                   "and the sun or moon, embedded in this file")
        for name in t.members:
            at = t.textures.get(name)
            textures.children.append(OutlineNode(
                name, kind=outline_mod.RAW, offset=at, grade=provenance.OBS,
                claim="enviro.root",
                detail=("at %d" % at) if at else "null",
                fields=[("offset", at or 0)]))
        root.children.append(textures)
        return root

    def spans(self, t, blob, ctx=None):
        led = spans_mod.SpanLedger(len(blob), self.name)
        led.own(0, enviro_mod.HEADER_BYTES, "enviro/CB4EnvironmentData",
                grade=provenance.OBS, claim="enviro.root",
                editability=spans_mod.EDITABLE,
                detail="fog, sun, specular, corona, weather, day/night")
        # The four textures are `RwRaster`-family payloads this codec has not
        # read. Carrying them names the bytes without claiming them.
        return led.seal(reason=spans_mod.NOT_MODELLED,
                        owner="enviro/(sky textures)")

    def validate(self, t, ctx=None):
        c = Checker(self.name)
        length = sum(v * v for v in t.direction[:3]) ** 0.5
        c.error(abs(length - 1.0) <= enviro_mod.UNIT_TOLERANCE,
                "SUN_DIRECTION_NOT_UNIT",
                "mSunMoonDirection has length %.4f" % length,
                claim="enviro.root")
        c.error(bool(t.textures), "NO_TEXTURE_RESOLVES",
                "no texture member lands inside the file", claim="enviro.root")
        # A zero maximum is how a track says it has no second environment, so
        # this is a **note**, not a warning: most corpus files carry one.
        if not t.bracketed:
            c.note("ENVIRONMENT_NOT_INTERPOLATED",
                   "mrFogDistance is 0 in the maximum, so this track states "
                   "one environment rather than a pair to blend between",
                   claim="enviro.root")
        c.warn(t.minimum.mrOverallBrightness > 0, "BRIGHTNESS_ZERO",
               "mrOverallBrightness is 0, which would render the world black",
               claim="enviro.brightness-is-not-the-missing-gain")
        c.note("ENVIRONMENT",
               "%s, fog %g..%g, precipitation %g"
               % (t.time_of_day, t.fog_distance[0], t.fog_distance[1],
                  t.weather[0]), claim="enviro.root")
        return c.report


def _rgb(values, places=3):
    if not values:
        return ""
    return "(" + ", ".join("%.*f" % (places, v) for v in values[:3]) + ")"


register(Gen2EnviroCodec)


def register_texture_provider():
    """Claim Generation 2/3 `ENVIRO.DAT` in `model.texturecapability`.

    Keyed on this codec for the reason `codecs.gen2static`'s is. The four
    sky textures are PS2 `CGtTexture`s like a track's, one level each on
    every held retail file, so the same planner writes them
    (`model.mipchain.enviro_survey`); a 32 bpp member is refused by name.
    Added 2026-10-24.
    """
    from ..model import mipchain
    from ..model import texturecapability as tc
    return tc.register(tc.surveyed_provider(
        "environment", (Gen2EnviroCodec.name,), mipchain.enviro_survey,
        "srcsdk.model.mipchain"))
