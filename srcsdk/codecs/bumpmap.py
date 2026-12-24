"""
srcsdk.codecs.bumpmap — Burnout 3 and Revenge Xbox `Graphics/<n>.bum`, an
animated bump (normal-perturbation) map: `0.bum` to `16.bum`, 17 frames in
each of 15 Xbox builds. Census 2026-10-23: 255 files, every one 43,008 bytes.

No header. What is read, and what it rests on:

* **The first 32,768 bytes are a 128 x 128 map of two signed bytes per texel
  (du, dv), in linear rows** (*inferred*): over those bytes, vertical
  neighbors differ least at a 256-byte stride (4.6-4.7, against 7.7 or more
  at every other stride tried), the values cluster around zero, and the
  picture so read is a coherent ripple field, where a Morton (swizzled)
  reading doubles the neighbor difference (8.4 against 4.1).
* **The 17 files are an animation** (*observed*): consecutive frames differ
  by 3.3-3.4 per component, frames six apart by 14.3-15.0
  (`tests/test_bumpmap`).
* **The remaining 10,240 bytes are not read.** 10,240 bytes are exactly a
  64 x 64 and a 32 x 32 level of the same texel, but that reading fails the
  mip test: the box-filtered 128 x 128 level agrees with this file's
  "64 x 64 level" no better than with other frames' (8.8 against 8.5-8.8),
  and the region's own best row stride is 64 bytes, not 128. Their layout is
  unmeasured, and they are carried.

The preview shows the 128 x 128 map as a normal map: red = 128 + du, green =
128 + dv, blue = the z that makes the normal unit length.

Read-only. Stdlib-only.
"""
import math
import struct

from .base import Codec, register
from ..core import outline, preview, provenance
from ..core import spans as spans_mod
from ..core.outline import OutlineNode
from ..validate.framework import Checker

SIZE = 43008
WIDTH = 128
MAP_BYTES = WIDTH * WIDTH * 2

CLAIMS = (
    provenance.Claim(
        "bum.layout",
        "43,008 bytes, no header: a 128 x 128 map of signed (du, dv) byte "
        "pairs in linear rows, then 10,240 bytes of unmeasured layout.",
        provenance.INF, ("Burnout 3 Xbox", "Revenge Xbox"),
        "255 of 255 files are 43,008 bytes; row stride and frame-to-frame "
        "agreement are measured in the test.",
        "python -m unittest srcsdk.tests.test_bumpmap",
        witnesses=(provenance.REVERSED,)),
)


class BumpMap(object):
    def __init__(self, blob):
        self.blob = blob

    def texels(self):
        raw = struct.unpack_from("<%db" % (2 * WIDTH * WIDTH), self.blob, 0)
        return list(zip(raw[0::2], raw[1::2]))

    def rgba(self):
        out = bytearray(WIDTH * WIDTH * 4)
        for k, (du, dv) in enumerate(self.texels()):
            x, y = du / 127.0, dv / 127.0
            z = math.sqrt(max(0.0, 1.0 - x * x - y * y))
            out[4 * k:4 * k + 4] = bytes((max(0, min(255, 128 + du)),
                                          max(0, min(255, 128 + dv)),
                                          int(round(z * 127)) + 128, 255))
        return bytes(out)


def parse_bum(blob):
    blob = bytes(blob)
    if len(blob) != SIZE:
        raise ValueError("a .bum is 43,008 bytes; this file is %d"
                         % len(blob))
    return BumpMap(blob)


@register
class BumpMapCodec(Codec):
    name = "bum"
    ext = (".bum",)
    platform = "xbox"
    title = "Bump map (Xbox, animated)"
    claims = CLAIMS

    def parse(self, blob, ctx=None):
        return parse_bum(blob)

    def validate(self, obj, ctx=None):
        c = Checker("bum")
        c.note("UNREAD_TAIL", "10,240 bytes after the 128 x 128 map are "
               "carried; their layout is unmeasured", "bum.layout")
        return c.done()

    def spans(self, obj, blob, ctx=None):
        led = spans_mod.SpanLedger(len(blob), self.name)
        led.own(0, MAP_BYTES, "bum/map", grade=provenance.INF,
                claim="bum.layout")
        led.carry(MAP_BYTES, SIZE - MAP_BYTES, "bum/tail",
                  reason=spans_mod.UNKNOWN,
                  detail="10,240 bytes, layout unmeasured")
        return led.seal()

    def outline(self, obj, ctx=None):
        root = OutlineNode("Bump map frame", kind=outline.CONTAINER,
                           offset=0, size=SIZE, grade=provenance.INF,
                           claim="bum.layout", detail="128 x 128 (du, dv)",
                           fields=[("map", "128 x 128, 2 signed bytes per "
                                    "texel, linear rows (inferred)")],
                           obj=obj)
        root.add(OutlineNode("map", kind=outline.TEXTURE, offset=0,
                             size=MAP_BYTES, grade=provenance.INF,
                             claim="bum.layout", detail="128 x 128"))
        root.add(OutlineNode("tail", kind=outline.RAW, offset=MAP_BYTES,
                             size=SIZE - MAP_BYTES, grade=provenance.UNK,
                             detail="10,240 bytes, layout unmeasured"))
        return root

    def previews(self, obj, ctx=None):
        return {preview.IMAGE: [preview.ImageTrack(
            "map", width=WIDTH, height=WIDTH, rgba=obj.rgba(),
            note="normal map: red du, green dv, blue derived z", obj=obj)]}
