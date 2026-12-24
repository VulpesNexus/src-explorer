"""
srcsdk.codecs.tiff — baseline TIFF images (the Burnout Legends PSP demo's TOCA
Race Driver 2 cursors and fonts, `RD2DEMO/DEBUG/...`). Census 2026-10-23: 11
files: 32 x 32 RGBA cursors, 4- and 8-bit palette cursors with an extra
sample, and two font sheets.

The published TIFF 6.0 baseline, read from its IFD: either byte order (`II*`
or `MM*`), strips, compression 1 (none) or 32773 (PackBits), photometric 0, 1
(grey), 2 (RGB, with an alpha sample when SamplesPerPixel says so) and 3
(palette, its ColorMap scaled from 16 bits; an extra sample after the index is
alpha). Anything else is refused with the tag that says so. Only the first
IFD is read; a file that chains a second one says so in its outline.

Pillow (in this project's environment) is the independent decoder the tests
compare every corpus file with, pixel for pixel; this module does not import
it, so the codec stays stdlib-only.

Read-only.
"""
import struct

from .base import Codec, register
from ..core import outline, preview, provenance
from ..core import spans as spans_mod
from ..core.outline import OutlineNode
from ..validate.framework import Checker

TAG_NAMES = {256: "ImageWidth", 257: "ImageLength", 258: "BitsPerSample",
             259: "Compression", 262: "PhotometricInterpretation",
             273: "StripOffsets", 277: "SamplesPerPixel",
             278: "RowsPerStrip", 279: "StripByteCounts", 284:
             "PlanarConfiguration", 320: "ColorMap", 338: "ExtraSamples",
             306: "DateTime", 305: "Software", 282: "XResolution",
             283: "YResolution", 296: "ResolutionUnit", 274: "Orientation"}
TYPE_SIZE = {1: 1, 2: 1, 3: 2, 4: 4, 5: 8, 6: 1, 7: 1, 8: 2, 9: 4, 10: 8,
             11: 4, 12: 8}

CLAIMS = (
    provenance.Claim(
        "tiff.baseline",
        "TIFF 6.0 baseline: header, first IFD, strips; uncompressed or "
        "PackBits; gray, RGB(A) and palette.",
        provenance.SUP, ("Legends PSP demo",),
        "11 of 11 corpus files decode identically to Pillow.",
        "python -m unittest srcsdk.tests.test_tiff",
        witnesses=(provenance.OFFICIAL, provenance.COMMUNITY)),
)


class Tiff(object):
    def __init__(self, blob, endian):
        self.blob = blob
        self.endian = endian
        self.tags = {}            # tag -> (type, count, values)
        self.ifd = 0
        self.ifd_size = 0
        self.next_ifd = 0
        self.width = self.height = 0
        self.rgba = None
        self.strips = []


def _values(blob, e, typ, count, field_off):
    size = TYPE_SIZE.get(typ, 1) * count
    off = field_off if size <= 4 else struct.unpack_from(e + "I", blob,
                                                         field_off)[0]
    if off + size > len(blob):
        raise ValueError("a tag's %d bytes at 0x%x run past the file"
                         % (size, off))
    if typ in (3, 8):
        return list(struct.unpack_from(e + "%dH" % count, blob, off)), off
    if typ in (4, 9):
        return list(struct.unpack_from(e + "%dI" % count, blob, off)), off
    if typ == 2:
        return [blob[off:off + count].split(b"\0", 1)[0].decode("latin-1")], \
            off
    if typ in (5, 10):
        raw = struct.unpack_from(e + "%dI" % (2 * count), blob, off)
        return [(raw[2 * i], raw[2 * i + 1]) for i in range(count)], off
    return list(blob[off:off + count]), off


def _packbits(data, need):
    out = bytearray()
    i = 0
    while i < len(data) and len(out) < need:
        n = data[i]
        i += 1
        if n < 128:
            out += data[i:i + n + 1]
            i += n + 1
        elif n > 128:
            out += bytes([data[i]]) * (257 - n)
            i += 1
    return bytes(out)


def parse_tiff(blob):
    blob = bytes(blob)
    if blob[:4] == b"II*\0":
        e = "<"
    elif blob[:4] == b"MM\0*":
        e = ">"
    else:
        raise ValueError("not a TIFF: the file begins %s" % blob[:4].hex(" "))
    t = Tiff(blob, e)
    t.ifd = struct.unpack_from(e + "I", blob, 4)[0]
    if t.ifd + 2 > len(blob):
        raise ValueError("the first IFD at 0x%x is outside the file" % t.ifd)
    n = struct.unpack_from(e + "H", blob, t.ifd)[0]
    t.ifd_size = 2 + 12 * n + 4
    if t.ifd + t.ifd_size > len(blob):
        raise ValueError("the IFD's %d entries run past the file" % n)
    for i in range(n):
        o = t.ifd + 2 + 12 * i
        tag, typ, count = struct.unpack_from(e + "HHI", blob, o)
        vals, voff = _values(blob, e, typ, count, o + 8)
        t.tags[tag] = (typ, count, vals, voff)
    t.next_ifd = struct.unpack_from(e + "I", blob, t.ifd + 2 + 12 * n)[0]
    get = lambda tag, d=None: t.tags[tag][2] if tag in t.tags else d
    for need in (256, 257, 273, 279):
        if need not in t.tags:
            raise ValueError("the IFD has no %s tag" % TAG_NAMES[need])
    t.width, t.height = get(256)[0], get(257)[0]
    bps = get(258, [1])
    spp = get(277, [1])[0]
    comp = get(259, [1])[0]
    photo = get(262, [1])[0]
    planar = get(284, [1])[0]
    if comp not in (1, 32773):
        raise ValueError("compression %d is not baseline-uncompressed (1) or "
                         "PackBits (32773)" % comp)
    if planar != 1:
        raise ValueError("planar configuration %d is not read here" % planar)
    if len(set(bps)) != 1 or bps[0] not in (4, 8):
        raise ValueError("bits per sample %s are not 4 or 8 throughout" % bps)
    depth = bps[0]
    offs, counts = get(273), get(279)
    data = bytearray()
    for so, sc in zip(offs, counts):
        if so + sc > len(blob):
            raise ValueError("a strip (%d bytes at 0x%x) runs past the file"
                             % (sc, so))
        t.strips.append((so, sc))
        data += blob[so:so + sc]
    row = (t.width * spp * depth + 7) // 8
    if comp == 32773:
        rows_per = get(278, [t.height])[0]
        data2 = bytearray()
        for so, sc in t.strips:
            data2 += _packbits(blob[so:so + sc], row * rows_per)
        data = data2
    if len(data) < row * t.height:
        raise ValueError("the strips hold %d bytes; %d x %d needs %d"
                         % (len(data), t.width, t.height, row * t.height))
    samples = []
    for y in range(t.height):
        line = data[y * row:(y + 1) * row]
        if depth == 8:
            samples.append(line)
        else:
            samples.append(bytes(v for b in line for v in (b >> 4, b & 15)))
    out = bytearray(t.width * t.height * 4)
    if photo == 3:
        cmap = get(320)
        if not cmap:
            raise ValueError("a palette image with no ColorMap")
        nc = len(cmap) // 3
        pal = [(cmap[i] >> 8, cmap[nc + i] >> 8, cmap[2 * nc + i] >> 8)
               for i in range(nc)]
    for y in range(t.height):
        s = samples[y]
        for x in range(t.width):
            px = s[x * spp:(x + 1) * spp]
            o = (y * t.width + x) * 4
            if photo == 2:
                rgb = bytes(px[:3]) if depth == 8 else bytes(
                    v * 17 for v in px[:3])
                a = (px[3] if depth == 8 else px[3] * 17) if spp > 3 else 255
                out[o:o + 4] = rgb + bytes((a,))
            elif photo in (0, 1):
                v = px[0] if depth == 8 else px[0] * 17
                if photo == 0:
                    v = 255 - v
                a = (px[1] if depth == 8 else px[1] * 17) if spp > 1 else 255
                out[o:o + 4] = bytes((v, v, v, a))
            elif photo == 3:
                idx = px[0]
                r, g, b = pal[idx] if idx < len(pal) else (0, 0, 0)
                a = (px[1] if depth == 8 else px[1] * 17) if spp > 1 else 255
                out[o:o + 4] = bytes((r, g, b, a))
            else:
                raise ValueError("photometric interpretation %d is not "
                                 "read here" % photo)
    t.rgba = bytes(out)
    return t


@register
class TiffCodec(Codec):
    name = "tiff"
    ext = (".tif", ".tiff")
    magic = b"II*\0"
    platform = "any"
    title = "TIFF image"
    claims = CLAIMS

    def match_magic(self, blob):
        return blob is not None and bytes(blob[:4]) in (b"II*\0", b"MM\0*")

    def parse(self, blob, ctx=None):
        return parse_tiff(blob)

    def validate(self, obj, ctx=None):
        c = Checker("tiff")
        c.warn(not obj.next_ifd, "MORE_IFDS", "the file chains a second IFD "
               "at 0x%x, which is not read" % obj.next_ifd, "tiff.baseline")
        return c.done()

    def spans(self, obj, blob, ctx=None):
        led = spans_mod.SpanLedger(len(blob), self.name)
        led.own(0, 8, "tiff/header", claim="tiff.baseline")
        led.own(obj.ifd, obj.ifd_size, "tiff/ifd", claim="tiff.baseline")
        seen = set()
        for tag, (typ, count, _v, voff) in sorted(obj.tags.items()):
            size = TYPE_SIZE.get(typ, 1) * count
            if size > 4 and voff not in seen:
                seen.add(voff)
                led.own(voff, size, "tiff/tag/%d" % tag,
                        claim="tiff.baseline")
        for i, (so, sc) in enumerate(obj.strips):
            led.own(so, sc, "tiff/strip/%d" % i, claim="tiff.baseline")
        return led.seal(reason=spans_mod.PADDING, owner="tiff/(unreferenced)")

    def outline(self, obj, ctx=None):
        fields = []
        for tag, (typ, count, vals, _o) in sorted(obj.tags.items()):
            shown = vals if count <= 8 else "%d values" % count
            fields.append((TAG_NAMES.get(tag, "tag %d" % tag), shown))
        root = OutlineNode("TIFF image", kind=outline.TEXTURE, offset=0,
                           size=len(obj.blob), claim="tiff.baseline",
                           detail="%d x %d" % (obj.width, obj.height),
                           fields=fields, obj=obj)
        return root

    def previews(self, obj, ctx=None):
        return {preview.IMAGE: [preview.ImageTrack(
            "image", width=obj.width, height=obj.height, rgba=obj.rgba,
            obj=obj)]}
