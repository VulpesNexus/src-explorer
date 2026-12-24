"""
srcsdk.codecs.gctpl — Nintendo GameCube `.tpl` texture palettes (Burnout 1
`misc/burnout.tpl`, `fxcorona.tpl`, `icon.tpl`; Burnout 2 `banner.tpl`,
`icon.tpl`). Census 2026-10-23: 13 files, 34 images.

Nintendo's published layout (the Dolphin SDK's TPL; community references
such as YAGCD agree), big-endian:

    +0x00  u32 0x0020AF30
    +0x04  u32 image count
    +0x08  u32 offset of the image table (0x0C)
    table  count x { u32 image header offset, u32 palette header offset }
    image header  u16 height, u16 width, u32 format, u32 data offset,
                  u32 wrapS, u32 wrapT, u32 min filter, u32 mag filter,
                  f32 LOD bias, u8 edge LOD, u8 min LOD, u8 max LOD, u8
    palette header (formats 8, 9, 10)  u16 entries, u8, u8, u32 format,
                  u32 data offset

Formats in the corpus: RGB5A3 (5) on 31 images and IA8 (3) on 3. Level 0 of
every image is decoded: RGB5A3, I4, I8, CMPR and C8 through `model.pixels`
(the GX decoders the `.pss` work validated), IA4, IA8, RGB565 and RGBA8
from the same tiling rules, in the same module since 2026-12-23. The second witness is the console's own picture:
`icon.tpl` and `banner.tpl` are the memory-card icon and banner, and the
Burnout 1 GameCube disc banner (`opening.bnr`, `codecs.gcbanner`) carries the
same 96 x 32 picture as `misc/burnout.tpl` (`tests/test_gctpl`).

Read-only. Stdlib-only.
"""
import struct

from .base import Codec, register
from ..core import outline, preview, provenance
from ..core import spans as spans_mod
from ..core.outline import OutlineNode
from ..model import pixels
from ..validate.framework import Checker

MAGIC = b"\x00\x20\xaf\x30"
FORMATS = {0: "I4", 1: "I8", 2: "IA4", 3: "IA8", 4: "RGB565", 5: "RGB5A3",
           6: "RGBA8", 8: "C4", 9: "C8", 10: "C14X2", 14: "CMPR"}
#: (tile width, tile height, bits per texel)
TILES = {0: (8, 8, 4), 1: (8, 4, 8), 2: (8, 4, 8), 3: (4, 4, 16),
         4: (4, 4, 16), 5: (4, 4, 16), 6: (4, 4, 32), 8: (8, 8, 4),
         9: (8, 4, 8), 10: (4, 4, 16), 14: (8, 8, 4)}

CLAIMS = (
    provenance.Claim(
        "tpl.layout",
        "Nintendo TPL: magic 0x0020AF30, image count, table of {image "
        "header, palette header} offsets; GX-tiled image data.",
        provenance.SUP, ("Burnout 1 GC", "Burnout 2 GC"),
        "13 of 13 files parse; every image's tiled level 0 fits the file; "
        "the banner image equals the disc banner's picture.",
        "python -m unittest srcsdk.tests.test_gctpl",
        witnesses=(provenance.OFFICIAL, provenance.COMMUNITY,
                   provenance.REVERSED)),
)


class TplImage(object):
    __slots__ = ("index", "header", "width", "height", "format", "data",
                 "palette", "size", "lods")

    def __init__(self, index, header, width, height, fmt, data, palette,
                 lods):
        self.index = index
        self.header = header
        self.width = width
        self.height = height
        self.format = fmt
        self.data = data
        self.palette = palette            # (entries, format, offset) or None
        tw, th, bpp = TILES.get(fmt, (4, 4, 16))
        self.size = (((width + tw - 1) // tw) * ((height + th - 1) // th)
                     * tw * th * bpp // 8)
        self.lods = lods


class Tpl(object):
    def __init__(self, blob, images, table):
        self.blob = blob
        self.images = images
        self.table = table


def parse_tpl(blob):
    blob = bytes(blob)
    if blob[:4] != MAGIC:
        raise ValueError("not a TPL: the file begins %s, not 00 20 af 30"
                         % blob[:4].hex(" "))
    if len(blob) < 12:
        raise ValueError("a TPL header is 12 bytes")
    count, table = struct.unpack_from(">II", blob, 4)
    if not 1 <= count <= 1024 or table + 8 * count > len(blob):
        raise ValueError("%d images from a table at 0x%x do not fit the "
                         "%d-byte file" % (count, table, len(blob)))
    images = []
    for i in range(count):
        ih, ph = struct.unpack_from(">II", blob, table + 8 * i)
        if ih + 0x24 > len(blob):
            raise ValueError("image %d's header at 0x%x is outside the file"
                             % (i, ih))
        h, w, fmt, data = struct.unpack_from(">HHII", blob, ih)
        lods = struct.unpack_from(">BBB", blob, ih + 0x21)
        if fmt not in FORMATS:
            raise ValueError("image %d states GX format %d, which TPL does "
                             "not define" % (i, fmt))
        pal = None
        if ph:
            if ph + 12 > len(blob):
                raise ValueError("image %d's palette header is outside the "
                                 "file" % i)
            n, _u, _p, pf, pd = struct.unpack_from(">HBBII", blob, ph)
            pal = (n, pf, pd)
        img = TplImage(i, ih, w, h, fmt, data, pal, lods)
        if data + img.size > len(blob):
            raise ValueError("image %d (%dx%d %s) needs %d bytes from 0x%x; "
                             "the file is %d" % (i, w, h, FORMATS[fmt],
                                                 img.size, data, len(blob)))
        images.append(img)
    return Tpl(blob, images, table)


#: The GX readers, owned by `model.pixels` with the formats' other two users.
ia4_rgba, ia8_rgba = pixels.ia4_rgba, pixels.ia8_rgba
rgb565_rgba, rgba8_rgba = pixels.rgb565_rgba, pixels.rgba8_rgba

LOCAL = {2: ia4_rgba, 3: ia8_rgba, 4: rgb565_rgba, 6: rgba8_rgba}


def image_rgba(tpl, img):
    from ..model import pixels as px
    if img.format in LOCAL:
        return LOCAL[img.format](tpl.blob, img.data, img.width, img.height)
    pal_off = pal_fmt = None
    if img.palette:
        _n, pal_fmt, pal_off = img.palette
        pal_fmt = {0: None, 1: 1, 2: 2}.get(pal_fmt, pal_fmt)
    out = px.gx_rgba(tpl.blob, img.data, img.width, img.height, img.format,
                     pal_off, pal_fmt)
    if out is None:
        raise ValueError("GX format %s has no decoder here"
                         % FORMATS[img.format])
    return out


@register
class TplCodec(Codec):
    name = "tpl"
    ext = (".tpl",)
    magic = MAGIC
    platform = "gc"
    title = "GameCube texture palette (TPL)"
    claims = CLAIMS

    def parse(self, blob, ctx=None):
        return parse_tpl(blob)

    def validate(self, obj, ctx=None):
        c = Checker("tpl")
        c.count("images", len(obj.images))
        return c.done()

    def spans(self, obj, blob, ctx=None):
        led = spans_mod.SpanLedger(len(blob), self.name)
        led.own(0, 12, "tpl/header", claim="tpl.layout")
        led.own(obj.table, 8 * len(obj.images), "tpl/table",
                claim="tpl.layout")
        for img in obj.images:
            led.own(img.header, 0x24, "tpl/image/%d/header" % img.index,
                    claim="tpl.layout")
            led.own(img.data, img.size, "tpl/image/%d/level0" % img.index,
                    claim="tpl.layout")
        return led.seal(reason=spans_mod.NOT_MODELLED,
                        owner="tpl/(mips or padding)")

    def outline(self, obj, ctx=None):
        root = OutlineNode("GameCube TPL", kind=outline.CONTAINER, offset=0,
                           size=len(obj.blob), claim="tpl.layout",
                           detail="%d images" % len(obj.images),
                           fields=[("images", len(obj.images))], obj=obj)
        for img in obj.images:
            root.add(OutlineNode(
                "image %d" % img.index, kind=outline.TEXTURE,
                offset=img.data, size=img.size, claim="tpl.layout",
                detail="%d x %d %s" % (img.width, img.height,
                                       FORMATS[img.format]),
                fields=[("width", img.width), ("height", img.height),
                        ("format", FORMATS[img.format]),
                        ("LOD (edge, min, max)", img.lods),
                        ("palette", img.palette or "none")], obj=img))
        return root

    def previews(self, obj, ctx=None):
        tracks = []
        for img in obj.images:
            try:
                rgba = image_rgba(obj, img)
                note = FORMATS[img.format]
            except (ValueError, struct.error) as exc:
                rgba, note = None, str(exc)
            tracks.append(preview.ImageTrack(
                "image %d" % img.index, width=img.width, height=img.height,
                rgba=rgba, note=note, obj=img))
        return {preview.IMAGE: tracks}
