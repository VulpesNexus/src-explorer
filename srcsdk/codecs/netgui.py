"""
srcsdk.codecs.netgui — Sony NETGUI font packages (`NETGUI/EUROPEAN.PF`,
`JAPANESE.PF`, `KOREAN.PF`; Burnout 3 and Revenge PS2). Census 2026-10-23: 21
files. NETGUI is Sony's network-lobby middleware; these are its fonts, not
Criterion's.

    +0x00  u32 0, u32 0
    +0x08  u32 file size
    +0x10  char name[64]
    +0x50  s16 ascent, s16 descent, u32 line height (the first face's)
    +0x58  u32 face count; then that many u32 face offsets
    face   +0x00 8 bytes zero; +0x08 u32 face size; +0x0C u32 0;
           +0x10 u32 8 or 0 (meaning unmeasured); +0x14 two floats (1.0);
           +0x1C u16 cell width, u16 cell height; s16 ascent, s16 descent,
           u32 line height; u32 glyph count; u32 bitmap offset; u32 (1 or 4,
           meaning unmeasured); then three {u32 offset or count} tables and
           a 16-entry palette (offsets from the face's start):
             A  u32 offset            (64 bytes, meaning unmeasured)
             B  u32 count, u32 offset (u16 per character code of the face's
                                       range: the glyph index, 0xFFFF for
                                       none; *inferred*: the ASCII faces
                                       hold 95 entries counting 0..94, and
                                       on every face the indices used lie
                                       in 0..count-1)
             C  u32 count, u32 offset (16-byte glyph metrics, one per glyph,
                                       or one shared by all on some faces)
             u32 0, u32 offset D, u32 palette count (16), u32 palette offset
    bitmaps one cell per glyph, 4 bits per pixel, the cell's rows padded to
           a 16-byte multiple, low nibble first (*inferred*: the glyphs are
           legible so read, inspected 2026-10-23)
    palette 16 RGBA entries with PS2 alpha (0..0x80, doubled here)

Every face is previewed as an atlas of its glyph cells, 32 to a row. What
each table means beyond its size is left raw and labeled unmeasured.

Read-only. Stdlib-only.
"""
import struct

from .base import Codec, register
from ..core import outline, preview, provenance
from ..core import spans as spans_mod
from ..core.outline import OutlineNode
from ..validate.framework import Checker

CLAIMS = (
    provenance.Claim(
        "netgui.pf",
        "NETGUI font package: size word, name, face table; faces of 4-bit "
        "glyph cells with a 16-entry PS2-alpha palette, glyph metrics and a "
        "character map.",
        provenance.INF, ("Burnout 3 PS2", "Revenge PS2"),
        "Census population 2026-10-23: the size word equals the file on 21 of "
        "21; every face's tables end where the next begins.",
        "python -m unittest srcsdk.tests.test_netgui",
        witnesses=(provenance.REVERSED,)),
)


class Face(object):
    def __init__(self, offset):
        self.offset = offset
        self.size = 0
        self.cell = (0, 0)
        self.metrics = ()
        self.count = 0
        self.bitmaps = 0
        self.mode = 0
        self.tables = {}
        self.palette = []
        self.stride = 0


class Package(object):
    def __init__(self, blob, name, faces, size_word):
        self.blob = blob
        self.name = name
        self.faces = faces
        self.size_word = size_word


def parse_pf(blob):
    blob = bytes(blob)
    n = len(blob)
    if n < 0x60 or any(blob[:8]):
        raise ValueError("not a NETGUI font package: it does not open with "
                         "eight zero bytes and a header")
    size = struct.unpack_from("<I", blob, 8)[0]
    if size != n:
        raise ValueError("the size word says %d bytes; the file is %d"
                         % (size, n))
    name = blob[0x10:0x50].split(b"\0", 1)[0].decode("latin-1")
    count = struct.unpack_from("<I", blob, 0x58)[0]
    if not 1 <= count <= 256 or 0x5C + 4 * count > n:
        raise ValueError("face count %d is outside 1..256 or its offsets do "
                         "not fit" % count)
    offs = struct.unpack_from("<%dI" % count, blob, 0x5C)
    faces = []
    for fo in offs:
        if fo + 0x70 > n:
            raise ValueError("a face at 0x%x lies outside the file" % fo)
        f = Face(fo)
        f.size = struct.unpack_from("<I", blob, fo + 8)[0]
        cw, ch, asc, desc = struct.unpack_from("<HHhh", blob, fo + 0x1C)
        lh, cnt, bm, mode = struct.unpack_from("<4I", blob, fo + 0x24)
        a_off, b_cnt, b_off, c_cnt, c_off, _z, d_off, p_cnt, p_off = \
            struct.unpack_from("<9I", blob, fo + 0x34)
        f.cell, f.metrics = (cw, ch), (asc, desc, lh)
        f.count, f.bitmaps, f.mode = cnt, bm, mode
        f.stride = (cw * ch // 2 + 15) // 16 * 16
        f.tables = {"A (meaning unmeasured)": (a_off, b_off - a_off),
                    "B glyph index per character (inferred)": (b_off, 2 * b_cnt),
                    "C glyph metrics": (c_off, 16 * c_cnt),
                    "palette": (p_off, 4 * p_cnt)}
        if bm + f.stride * cnt > a_off:
            raise ValueError("face at 0x%x: %d cells of %d bytes from +0x%x "
                             "run into table A at +0x%x"
                             % (fo, cnt, f.stride, bm, a_off))
        if p_cnt != 16 or fo + p_off + 64 > n:
            raise ValueError("face at 0x%x: palette of %d entries at +0x%x"
                             % (fo, p_cnt, p_off))
        if c_cnt not in (1, cnt):
            raise ValueError("face at 0x%x: %d metrics for %d glyphs"
                             % (fo, c_cnt, cnt))
        po = fo + p_off
        f.palette = [(blob[po + 4 * i], blob[po + 4 * i + 1],
                      blob[po + 4 * i + 2], min(255, blob[po + 4 * i + 3] * 2))
                     for i in range(16)]
        faces.append(f)
    return Package(blob, name, faces, size)


def face_atlas(pkg, f, columns=32):
    cw, ch = f.cell
    cols = min(columns, f.count)
    rows = (f.count + cols - 1) // cols
    w, h = cols * cw, rows * ch
    out = bytearray(w * h * 4)
    base = f.offset + f.bitmaps
    blob = pkg.blob
    for g in range(f.count):
        gx, gy = (g % cols) * cw, (g // cols) * ch
        src = base + g * f.stride
        for i in range(cw * ch):
            byte = blob[src + i // 2]
            v = byte & 15 if i % 2 == 0 else byte >> 4
            x, y = gx + i % cw, gy + i // cw
            o = (y * w + x) * 4
            out[o:o + 4] = bytes(f.palette[v])
    return w, h, bytes(out)


@register
class NetguiFontCodec(Codec):
    name = "netguifont"
    ext = (".pf",)
    platform = "ps2"
    title = "NETGUI font package (Sony)"
    needs_whole_file = True
    claims = CLAIMS

    def parse(self, blob, ctx=None):
        return parse_pf(blob)

    def validate(self, obj, ctx=None):
        c = Checker("netguifont")
        c.count("faces", len(obj.faces))
        c.count("glyphs", sum(f.count for f in obj.faces))
        return c.done()

    def spans(self, obj, blob, ctx=None):
        led = spans_mod.SpanLedger(len(blob), self.name)
        led.own(0, 0x5C + 4 * len(obj.faces), "pf/header",
                grade=provenance.INF, claim="netgui.pf")
        for i, f in enumerate(obj.faces):
            led.own(f.offset, 0x58, "pf/face/%d/header" % i,
                    grade=provenance.INF, claim="netgui.pf")
            led.own(f.offset + f.bitmaps, f.stride * f.count,
                    "pf/face/%d/bitmaps" % i, grade=provenance.INF,
                    claim="netgui.pf")
            for label, (off, size) in f.tables.items():
                if size > 0:
                    if "unmeasured" in label:
                        led.carry(f.offset + off, size,
                                  "pf/face/%d/%s" % (i, label.split()[0]),
                                  reason=spans_mod.UNKNOWN)
                    else:
                        led.own(f.offset + off, size, "pf/face/%d/%s"
                                % (i, label.split()[0]), grade=provenance.INF,
                                claim="netgui.pf")
        return led.seal()

    def outline(self, obj, ctx=None):
        root = OutlineNode(
            "NETGUI font package", kind=outline.CONTAINER, offset=0,
            size=len(obj.blob), grade=provenance.INF, claim="netgui.pf",
            detail="%d faces" % len(obj.faces),
            fields=[("name", obj.name), ("faces", len(obj.faces))], obj=obj)
        for i, f in enumerate(obj.faces):
            node = root.add(OutlineNode(
                "face %d" % i, kind=outline.CONTAINER, offset=f.offset,
                size=f.size, grade=provenance.INF, claim="netgui.pf",
                detail="%d glyphs, %d x %d cells" % (f.count, f.cell[0],
                                                     f.cell[1]),
                fields=[("cell", "%d x %d" % f.cell),
                        ("ascent, descent, line height", f.metrics),
                        ("glyphs", f.count),
                        ("mode word (meaning unmeasured)", f.mode),
                        ("cell stride", f.stride)]))
            for label, (off, size) in f.tables.items():
                node.add(OutlineNode(label, offset=f.offset + off, size=size,
                                     grade=provenance.UNK if "unmeasured"
                                     in label else provenance.INF,
                                     claim="netgui.pf"))
        return root

    def previews(self, obj, ctx=None):
        tracks = []
        for i, f in enumerate(obj.faces):
            w, h, rgba = face_atlas(obj, f)
            tracks.append(preview.ImageTrack(
                "face %d" % i, width=w, height=h, rgba=rgba,
                note="%d glyph cells, 32 to a row" % f.count, obj=f))
        return {preview.IMAGE: tracks}
