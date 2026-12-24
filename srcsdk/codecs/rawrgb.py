"""
srcsdk.codecs.rawrgb — the NETGUI backgrounds `NETGUI/BG.RGB`, `BG2.RGB`,
`BG_PAL.RGB` (Burnout 3 and Revenge PS2). Census 2026-10-23: 45 files of three
sizes.

No header: the pixels of a 640-pixel-wide screen, row-major, top-down. The
file states neither the depth nor the height, and both readings that fit a
size are tried and the one whose rows line up is taken (mean RGB difference
between vertically adjacent pixels, measured):

    BG.RGB      860,160 = 640 x 448 x 3   (1.9, against 169 as 640 x 336 x 4)
    BG_PAL.RGB  983,040 = 640 x 512 x 3   (1.5, against 157 as 640 x 384 x 4)
    BG2.RGB   1,146,880 = 640 x 448 x 4   (2.8; no 3-byte reading fits)

BG2's fourth byte is PS2 alpha, 0..0x80 (0x80 opaque), and is doubled to
0..255 as the GS does. The width of 640 is *inferred* (the only width at
which every file's rows line up; the PAL file is the 512-line one).

Read-only. Stdlib-only.
"""
from .base import Codec, register
from ..core import outline, preview, provenance
from ..core import spans as spans_mod
from ..core.outline import OutlineNode
from ..validate.framework import Checker

WIDTH = 640

CLAIMS = (
    provenance.Claim(
        "rgb.layout",
        "Headerless 640-wide raster, 3 bytes (RGB) or 4 (RGBA with PS2 alpha) "
        "per pixel; the depth is the one whose rows line up.",
        provenance.INF, ("Burnout 3 PS2", "Revenge PS2"),
        "45 of 45 files: one reading's vertical neighbor difference is under "
        "3 and the other's over 150.",
        "python -m unittest srcsdk.tests.test_rawrgb",
        witnesses=(provenance.REVERSED,)),
)


class Raster(object):
    def __init__(self, blob, depth, height, scores):
        self.blob = blob
        self.depth = depth
        self.height = height
        self.scores = scores            # {depth: vertical difference}

    def rgba(self):
        n = WIDTH * self.height
        out = bytearray(n * 4)
        b = self.blob
        out[0::4] = b[0::self.depth][:n]
        out[1::4] = b[1::self.depth][:n]
        out[2::4] = b[2::self.depth][:n]
        if self.depth == 4:
            out[3::4] = bytes(min(255, a * 2) for a in b[3::4][:n])
        else:
            out[3::4] = b"\xff" * n
        return bytes(out)


def vertical_difference(blob, depth, width=WIDTH, step=37):
    stride = depth * width
    n = total = 0
    for i in range(0, len(blob) - stride - depth, depth * step):
        total += (abs(blob[i] - blob[i + stride])
                  + abs(blob[i + 1] - blob[i + stride + 1])
                  + abs(blob[i + 2] - blob[i + stride + 2]))
        n += 1
    return total / float(n) if n else None


def parse_rgb(blob):
    blob = bytes(blob)
    scores = {}
    for depth in (3, 4):
        if len(blob) % (WIDTH * depth) == 0 and len(blob) >= WIDTH * depth * 2:
            scores[depth] = vertical_difference(blob, depth)
    if not scores:
        raise ValueError("%d bytes is not a whole number of 640-pixel rows "
                         "at 3 or 4 bytes per pixel" % len(blob))
    depth = min(scores, key=lambda d: scores[d])
    if scores[depth] > 40:
        raise ValueError("no reading lines the rows up (vertical difference "
                         "%.1f at the best depth, %d)" % (scores[depth], depth))
    return Raster(blob, depth, len(blob) // (WIDTH * depth), scores)


@register
class RawRgbCodec(Codec):
    name = "rawrgb"
    ext = (".rgb",)
    platform = "ps2"
    title = "Raw screen raster (NETGUI)"
    claims = CLAIMS

    def parse(self, blob, ctx=None):
        return parse_rgb(blob)

    def validate(self, obj, ctx=None):
        c = Checker("rawrgb")
        if obj.depth == 4:
            hi = max(obj.blob[3::4])
            c.warn(hi <= 0x80, "ALPHA", "alpha reaches 0x%02x, above the "
                   "PS2 0x80" % hi, "rgb.layout")
        return c.done()

    def spans(self, obj, blob, ctx=None):
        led = spans_mod.SpanLedger(len(blob), self.name)
        led.own(0, len(blob), "rgb/pixels", grade=provenance.INF,
                claim="rgb.layout")
        return led.seal()

    def outline(self, obj, ctx=None):
        return OutlineNode(
            "Raw raster", kind=outline.TEXTURE, offset=0, size=len(obj.blob),
            grade=provenance.INF, claim="rgb.layout",
            detail="%d x %d, %d bytes per pixel" % (WIDTH, obj.height,
                                                   obj.depth),
            fields=[("width (inferred)", WIDTH), ("height", obj.height),
                    ("bytes per pixel", obj.depth),
                    ("row agreement by depth", ", ".join(
                        "%d: %.1f" % (d, s) for d, s in sorted(
                            obj.scores.items())))], obj=obj)

    def previews(self, obj, ctx=None):
        return {preview.IMAGE: [preview.ImageTrack(
            "image", width=WIDTH, height=obj.height, rgba=obj.rgba(),
            note="%d bytes per pixel" % obj.depth, obj=obj)]}
