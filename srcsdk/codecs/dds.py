"""
srcsdk.codecs.dds — DirectDraw surfaces (.dds): header, surfaces, pixels.

Microsoft's documented container: `"DDS "`, a 124-byte `DDS_HEADER` with a
32-byte `DDS_PIXELFORMAT`, then every surface in order — for a cube map, each
present face (+X, -X, +Y, -Y, +Z, -Z) with its whole mip chain before the next.

**Decoded:** DXT1, DXT3 and DXT5 (S3TC / BC1-3, the public block formats) and
uncompressed RGB, RGBA, luminance and alpha surfaces described by bit masks
(8, 16, 24 or 32 bits per pixel). **Refused by name, never guessed:** any other
FourCC (the `DX10` extended header, `ATI1`/`ATI2`, the D3DFMT numeric codes,
...), YUV surfaces, volume textures and a pixel size outside 8-32 bits. A
refused file still parses: its header, its surface list and the sentence
naming what is not decoded are shown, and only the raster is withheld — the
`codecs.png` rule.

DXT interpolation follows the published block arithmetic with integer
division: a color 1/3 of the way between two endpoints is `(2*c0 + c1) // 3`
per channel. Measured 2026-10-23: the first surface of every corpus file is
byte-identical to Pillow's DDS decode (25 of 25). Graphics hardware may
round those interpolants differently by one level; that is not a
disagreement with the file.

Every surface becomes an image track: one per face and mip level, labeled with
both, so a cube map shows six faces rather than one.

Measured 2026-10-23 over the census population (25 files): **25 parse and
decode** — 7 A8R8G8B8 cube maps (six faces each), 15 DXT1, 3 DXT3 (two with mip
chains) — 0 refused, 0 fail. The corpus holds no DXT5 file; the DXT5 path is
exercised by a synthetic block in `tests/test_dds.py`.

Stdlib-only.
"""
import struct

from .base import Codec, register
from ..core import outline, preview, provenance
from ..core import spans as spans_mod
from ..core.outline import OutlineNode
from ..validate.framework import Checker

MAGIC = b"DDS "
HEADER = 128                    # magic + DDS_HEADER

# DDS_HEADER.dwFlags
DDSD_PITCH = 0x8
DDSD_MIPMAPCOUNT = 0x20000
DDSD_LINEARSIZE = 0x80000
DDSD_DEPTH = 0x800000
# DDS_PIXELFORMAT.dwFlags
DDPF_ALPHAPIXELS = 0x1
DDPF_ALPHA = 0x2
DDPF_FOURCC = 0x4
DDPF_RGB = 0x40
DDPF_YUV = 0x200
DDPF_LUMINANCE = 0x20000
# dwCaps2
CUBEMAP = 0x200
FACES = ((0x400, "+X"), (0x800, "-X"), (0x1000, "+Y"), (0x2000, "-Y"),
         (0x4000, "+Z"), (0x8000, "-Z"))
VOLUME = 0x200000

BLOCK_BYTES = {b"DXT1": 8, b"DXT2": 16, b"DXT3": 16, b"DXT4": 16,
               b"DXT5": 16}
DECODED_FOURCC = (b"DXT1", b"DXT3", b"DXT5")

CLAIMS = (
    provenance.Claim(
        "dds.header",
        "DDS: 'DDS ', a 124-byte DDS_HEADER with a 32-byte DDS_PIXELFORMAT, "
        "then each face's mip chain in face order.",
        provenance.OBS, ("Burnout 1 Xbox", "Burnout 3 Xbox", "Legends PSP"),
        "Census population 2026-10-23: 25 of 25 have dwSize 124 and pixel "
        "format size 32, and the surfaces the header declares account for "
        "every byte after the header on 25 of 25.",
        "python -m unittest srcsdk.tests.test_dds",
        witnesses=(provenance.OFFICIAL, provenance.REVERSED)),
    provenance.Claim(
        "dds.decode",
        "S3TC DXT1/3/5 and bit-mask uncompressed surfaces decode by the "
        "published arithmetic.",
        provenance.OBS, ("Burnout 1 Xbox", "Burnout 3 Xbox", "Legends PSP"),
        "Byte-identical to Pillow's DDS decoder on the first surface of 25 "
        "of 25 corpus files (tests/test_dds), 2026-10-23.",
        "python -m unittest srcsdk.tests.test_dds",
        witnesses=(provenance.COMMUNITY, provenance.REVERSED)),
)


def _fourcc_name(fourcc):
    if all(32 <= b < 127 for b in fourcc):
        return "'%s'" % fourcc.decode("ascii")
    return "0x%08X (a D3DFMT code)" % struct.unpack("<I", fourcc)[0]


class Surface(object):
    __slots__ = ("face", "level", "width", "height", "offset", "size")

    def __init__(self, face, level, width, height, offset, size):
        self.face = face
        self.level = level
        self.width = width
        self.height = height
        self.offset = offset
        self.size = size

    @property
    def label(self):
        face = "face %s, " % self.face if self.face else ""
        return "%smip %d (%dx%d)" % (face, self.level, self.width, self.height)

    def __repr__(self):
        return "Surface(%s @%d +%d)" % (self.label, self.offset, self.size)


class Dds(object):
    def __init__(self, blob):
        (self.size_field, self.flags, self.height, self.width, self.pitch,
         self.depth, self.mip_count) = struct.unpack_from("<7I", blob, 4)
        (self.pf_size, self.pf_flags, self.fourcc, self.bit_count,
         self.r_mask, self.g_mask, self.b_mask,
         self.a_mask) = struct.unpack_from("<II4sIIIII", blob, 76)
        (self.caps, self.caps2, self.caps3,
         self.caps4) = struct.unpack_from("<4I", blob, 108)
        self.length = len(blob)
        self.blob = blob
        self.surfaces = []
        self.refusal = self._refusal()
        if not self.refusal:
            self._layout()

    @property
    def cut_short(self):
        """`(bytes it should hold at least, bytes held)` of a cut file, or None."""
        return (self.data_end, self.length) \
            if self.surfaces and self.data_end > self.length else None

    # ---- what this file is ----
    def full_chain(self):
        """Levels in a complete mip chain: floor(log2(max(w, h))) + 1."""
        return max(1, max(self.width, self.height, 1).bit_length())

    @property
    def levels(self):
        """The declared mip count, capped at a full chain: a header may say
        0xFFFFFFFF and no file can hold more levels than halving allows."""
        if self.flags & DDSD_MIPMAPCOUNT and self.mip_count > 0:
            return min(self.mip_count, self.full_chain())
        return 1

    @property
    def faces(self):
        if not self.caps2 & CUBEMAP:
            return [""]
        return [name for bit, name in FACES if self.caps2 & bit]

    @property
    def format_name(self):
        if self.pf_flags & DDPF_FOURCC:
            return _fourcc_name(self.fourcc)
        kind = ("luminance" if self.pf_flags & DDPF_LUMINANCE
                else "alpha" if self.pf_flags & DDPF_ALPHA and not
                self.pf_flags & DDPF_RGB else "RGB")
        alpha = " + alpha" if self.pf_flags & DDPF_ALPHAPIXELS else ""
        return "%d-bit %s%s (R %08X G %08X B %08X A %08X)" % (
            self.bit_count, kind, alpha, self.r_mask, self.g_mask,
            self.b_mask, self.a_mask)

    def _refusal(self):
        if self.caps2 & VOLUME or (self.flags & DDSD_DEPTH and self.depth > 1):
            return "a volume texture (depth %d); volumes are not decoded" \
                   % self.depth
        if self.width == 0 or self.height == 0:
            return "the header declares %dx%d" % (self.width, self.height)
        if self.pf_flags & DDPF_FOURCC:
            if self.fourcc == b"DX10":
                return ("FourCC 'DX10' (the DXGI extended header); not "
                        "decoded")
            if self.fourcc not in DECODED_FOURCC:
                return "FourCC %s; only DXT1, DXT3 and DXT5 are decoded" \
                       % _fourcc_name(self.fourcc)
            return ""
        if self.pf_flags & DDPF_YUV:
            return "a YUV surface; not decoded"
        if not self.pf_flags & (DDPF_RGB | DDPF_LUMINANCE | DDPF_ALPHA):
            return ("pixel format flags 0x%X name neither a FourCC nor RGB, "
                    "luminance or alpha" % self.pf_flags)
        if self.bit_count not in (8, 16, 24, 32):
            return "%d bits per pixel; only 8, 16, 24 and 32 are decoded" \
                   % self.bit_count
        return ""

    def surface_bytes(self, w, h):
        if self.pf_flags & DDPF_FOURCC:
            return (max(1, (w + 3) // 4) * max(1, (h + 3) // 4)
                    * BLOCK_BYTES[self.fourcc])
        return w * h * (self.bit_count // 8)

    def _layout(self):
        pos = HEADER
        for face in self.faces:
            w, h = self.width, self.height
            for level in range(self.levels):
                n = self.surface_bytes(w, h)
                self.surfaces.append(Surface(face, level, w, h, pos, n))
                pos += n
                w, h = max(1, w // 2), max(1, h // 2)
        self.data_end = pos

    @property
    def truncated(self):
        return bool(self.surfaces) and self.data_end > self.length

    # ---- pixels ----
    def rgba(self, surface):
        """RGBA8888 for one surface, or None when the file refuses decoding
        or the surface runs past the end of the file."""
        if self.refusal or surface.offset + surface.size > self.length:
            return None
        data = self.blob[surface.offset:surface.offset + surface.size]
        w, h = surface.width, surface.height
        if self.pf_flags & DDPF_FOURCC:
            return decode_dxt(data, w, h, self.fourcc)
        return decode_masked(data, w, h, self.bit_count, self.pf_flags,
                             (self.r_mask, self.g_mask, self.b_mask,
                              self.a_mask))

    def __repr__(self):
        return "Dds(%dx%d %s, %d surfaces)" % (self.width, self.height,
                                              self.format_name,
                                              len(self.surfaces))


# ---------------------------------------------------------------------------
def _565(v):
    r, g, b = (v >> 11) & 31, (v >> 5) & 63, v & 31
    return ((r << 3) | (r >> 2), (g << 2) | (g >> 4), (b << 3) | (b >> 2))


def _palette(c0, c1, four):
    a, b = _565(c0), _565(c1)
    if four:
        return [a + (255,), b + (255,),
                tuple((2 * x + y) // 3 for x, y in zip(a, b)) + (255,),
                tuple((x + 2 * y) // 3 for x, y in zip(a, b)) + (255,)]
    return [a + (255,), b + (255,),
            tuple((x + y) // 2 for x, y in zip(a, b)) + (255,),
            (0, 0, 0, 0)]


def _alpha5(a0, a1):
    if a0 > a1:
        return [a0, a1] + [((7 - i) * a0 + i * a1) // 7 for i in range(1, 7)]
    return [a0, a1] + [((5 - i) * a0 + i * a1) // 5 for i in range(1, 5)] \
        + [0, 255]


def decode_dxt(data, width, height, fourcc):
    """S3TC blocks -> RGBA8888, row-major, cropped to width x height."""
    bw, bh = max(1, (width + 3) // 4), max(1, (height + 3) // 4)
    step = BLOCK_BYTES[fourcc]
    out = bytearray(width * height * 4)
    unpack = struct.unpack_from
    pos = 0
    for by in range(bh):
        for bx in range(bw):
            alpha = None
            if fourcc == b"DXT3":
                bits = unpack("<Q", data, pos)[0]
                alpha = [((bits >> (4 * i)) & 15) * 17 for i in range(16)]
                cpos = pos + 8
            elif fourcc == b"DXT5":
                a0, a1 = data[pos], data[pos + 1]
                bits = int.from_bytes(data[pos + 2:pos + 8], "little")
                table = _alpha5(a0, a1)
                alpha = [table[(bits >> (3 * i)) & 7] for i in range(16)]
                cpos = pos + 8
            else:
                cpos = pos
            c0, c1, idx = unpack("<HHI", data, cpos)
            pal = _palette(c0, c1, alpha is not None or c0 > c1)
            for py in range(4):
                y = by * 4 + py
                if y >= height:
                    break
                row = y * width
                for px in range(4):
                    x = bx * 4 + px
                    if x >= width:
                        break
                    i = py * 4 + px
                    r, g, b, a = pal[(idx >> (2 * i)) & 3]
                    if alpha is not None:
                        a = alpha[i]
                    o = (row + x) * 4
                    out[o] = r
                    out[o + 1] = g
                    out[o + 2] = b
                    out[o + 3] = a
            pos += step
    return bytes(out)


def _channel(mask):
    """(shift, bits) of a contiguous bit mask, or None for an empty one."""
    if not mask:
        return None
    shift = (mask & -mask).bit_length() - 1
    bits = (mask >> shift).bit_length()
    return shift, bits


def _scale(v, bits):
    if bits >= 8:
        return v >> (bits - 8)
    top = (1 << bits) - 1
    return (v * 255 + top // 2) // top


def decode_masked(data, width, height, bit_count, pf_flags, masks):
    """Bit-mask surfaces -> RGBA8888. Luminance replicates the R mask."""
    nbytes = bit_count // 8
    chans = [_channel(m) for m in masks]
    lum = bool(pf_flags & DDPF_LUMINANCE)
    alpha_only = bool(pf_flags & DDPF_ALPHA) and not pf_flags & (
        DDPF_RGB | DDPF_LUMINANCE)
    has_alpha = bool(pf_flags & (DDPF_ALPHAPIXELS | DDPF_ALPHA))
    out = bytearray(width * height * 4)
    if nbytes == 4 and masks == (0xFF0000, 0xFF00, 0xFF, 0xFF000000):
        # A8R8G8B8 (the corpus' cube maps): BGRA in memory, a byte shuffle.
        n = width * height
        out[0::4] = data[2:4 * n:4]
        out[1::4] = data[1:4 * n:4]
        out[2::4] = data[0:4 * n:4]
        out[3::4] = data[3:4 * n:4] if has_alpha else b"\xff" * n
        return bytes(out)
    for i in range(width * height):
        v = int.from_bytes(data[i * nbytes:(i + 1) * nbytes], "little")
        vals = []
        for ch in chans:
            if ch is None:
                vals.append(None)
            else:
                shift, bits = ch
                vals.append(_scale((v >> shift) & ((1 << bits) - 1), bits))
        r, g, b, a = vals
        if alpha_only:
            r = g = b = 255
            a = a if a is not None else _scale(v & 0xFF, 8)
        elif lum:
            g = b = r = r or 0
        o = i * 4
        out[o] = r or 0
        out[o + 1] = g or 0
        out[o + 2] = b or 0
        out[o + 3] = a if (has_alpha and a is not None) else 255
    return bytes(out)


# ---------------------------------------------------------------------------
@register
class DdsCodec(Codec):
    name = "dds"
    ext = (".dds",)
    magic = MAGIC
    platform = "any"
    needs_whole_file = True
    claims = CLAIMS

    def parse(self, blob, ctx=None):
        blob = bytes(blob)
        if blob[:4] != MAGIC:
            raise ValueError("not a DirectDraw surface: the file begins %s, "
                             "not 'DDS '" % blob[:4].hex(" "))
        if len(blob) < HEADER:
            raise ValueError("a DDS header is 128 bytes; the file is %d"
                             % len(blob))
        dds = Dds(blob)
        if dds.size_field != 124 or dds.pf_size != 32:
            raise ValueError("DDS_HEADER.dwSize is %d and DDS_PIXELFORMAT."
                             "dwSize %d; the format fixes them at 124 and 32"
                             % (dds.size_field, dds.pf_size))
        return dds

    def validate(self, obj, ctx=None):
        c = Checker("dds")
        c.warn(not obj.refusal, "PIXELS_NOT_DECODED", obj.refusal,
               "dds.decode")
        if obj.surfaces:
            c.error(not obj.truncated, "TRUNCATED",
                    "the declared surfaces need %d bytes; the file has %d"
                    % (obj.data_end, obj.length), "dds.header")
            c.warn(obj.data_end >= obj.length, "TRAILING",
                   "%d bytes follow the last declared surface"
                   % (obj.length - obj.data_end), "dds.header")
        if obj.flags & DDSD_MIPMAPCOUNT:
            c.warn(obj.mip_count <= obj.full_chain(), "MIP_COUNT",
                   "the header declares %d mip levels; a %dx%d chain has %d"
                   % (obj.mip_count, obj.width, obj.height,
                      obj.full_chain()), "dds.header")
        c.count("surfaces", len(obj.surfaces))
        return c.done()

    def spans(self, obj, blob, ctx=None):
        led = spans_mod.SpanLedger(len(blob), self.name)
        led.own(0, HEADER, "dds/header", claim="dds.header")
        for i, s in enumerate(obj.surfaces):
            end = min(s.offset + s.size, len(blob))
            if end > s.offset:
                led.own(s.offset, end - s.offset, "dds/surface/%d" % i,
                        claim="dds.decode", detail=s.label)
        return led.seal(reason=(spans_mod.NOT_MODELLED if obj.refusal
                                else spans_mod.UNKNOWN),
                        owner="dds/(not decoded)" if obj.refusal
                        else "dds/(trailing)")

    def outline(self, obj, ctx=None):
        root = OutlineNode(
            "DirectDraw surface", kind=outline.CONTAINER, offset=0,
            size=obj.length, grade=provenance.OBS, claim="dds.header",
            detail="%dx%d %s%s" % (obj.width, obj.height, obj.format_name,
                                   ", cube map" if obj.caps2 & CUBEMAP
                                   else ""),
            fields=[("width", obj.width), ("height", obj.height),
                    ("format", obj.format_name),
                    ("mip levels", obj.levels),
                    ("faces", ", ".join(f for f in obj.faces) or "1"),
                    ("flags", "0x%08X" % obj.flags),
                    ("caps", "0x%08X / 0x%08X" % (obj.caps, obj.caps2)),
                    ("pixels", "decoded" if not obj.refusal
                     else "not decoded -- %s" % obj.refusal)],
            obj=obj)
        root.add(OutlineNode("header", kind=outline.LEAF, offset=0,
                             size=HEADER, claim="dds.header"))
        for s in obj.surfaces:
            root.add(OutlineNode(
                s.label, kind=outline.TEXTURE, offset=s.offset, size=s.size,
                claim="dds.decode", detail="%d bytes" % s.size,
                fields=[("face", s.face or "-"), ("mip", s.level),
                        ("width", s.width), ("height", s.height)], obj=s))
        return root

    def previews(self, obj, ctx=None):
        if obj.refusal:
            return {preview.IMAGE: [preview.ImageTrack(
                "image", width=obj.width, height=obj.height,
                note="not decoded: %s" % obj.refusal, obj=obj)]}
        out = []
        for s in obj.surfaces:
            rgba = obj.rgba(s)
            out.append(preview.ImageTrack(
                s.label, width=s.width, height=s.height, rgba=rgba,
                note="" if rgba else "the surface runs past the end of the "
                                     "file", obj=s))
        return {preview.IMAGE: out}
