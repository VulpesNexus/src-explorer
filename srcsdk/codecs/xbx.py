"""
srcsdk.codecs.xbx — the original Xbox save image (`saveimage.xbx`): an XDK
packed resource (`XPR0`) holding one 64 x 64 DXT1 texture.

What the corpus holds (observed, 2026-10-23)
--------------------------------------------
Ten files, all `Data/Mem/saveimage.xbx` (spelled `data/mem/` on six discs), on
every Burnout Revenge Xbox and Xbox 360 build that carries a `Mem` folder:
three original Xbox retail discs (`EA-118`: Asia, NTSC-U, PAL) and seven Xbox
360 discs (the 2006-02-07 PAL prototype and six retail). **All ten are one
file**: 4,096 bytes, SHA-256 `fdaef682abfb695e…` on 10 of 10. Ten copies are
one witness to the layout, not ten (Standing Method §8), so every "10 of 10"
below is a statement that the copies agree, and the layout rests on one
specimen plus the public descriptions in `COMMUNITY_EVIDENCE_REGISTER.md`.

**It is an original-Xbox file on both consoles.** The format is the Xbox 1
XDK's: `XPR0`, little-endian, a D3D8 resource header whose format word is the
NV2A's `NV097_SET_TEXTURE_FORMAT` layout (the Xbox 360's packed resource is
`XPR2`, big-endian). The Xbox executable names it — `data\\Mem\\SaveImage.xbx`
and `saveimage.xbx` in `default.xbe` (observed) — and the Xbox Dashboard draws
a save's `SaveImage.xbx` at 64 x 64 (xboxdevwiki). On the Xbox 360 discs it
sits beside `SaveAndShareThumbnail.png` and `SaveGameProfileThumbnail.png`,
which are what the 360 shows; whether the 360 executable reads the `.xbx` at
all is **unmeasured** (its `default.xex` is compressed, so a string search
there says nothing). *Inferred:* a carried-over asset of the Xbox port. The
census label "Xbox 360 save image" names the disc, not the format.

The layout, field by field
--------------------------
::

    +0x000  magic         "XPR0"
    +0x004  total size    4096         == the file, 10 of 10
    +0x008  header size   2048         one 2,048-byte sector
    +0x00C  resource 0    20 bytes: X_D3DResource + X_D3DPixelContainer
            Common        0x00040001   refcount 1, type 4 (texture)
            Data          0            offset of the pixels FROM THE HEADER END
            Lock          0
            Format        0x06610C29   see below
            Size          0            power-of-two texture: no linear size
    +0x020  terminator    0xFFFFFFFF
    +0x024  padding       2,012 x 0xAD, to the header size
    +0x800  pixels        2,048 bytes = 16 x 16 DXT1 blocks, to the last byte

`Format` 0x06610C29, bit field by bit field (`X_D3DFORMAT_*` in Cxbx-Reloaded,
the same split xboxdevwiki gives the GPU register)::

    bits  0-1  DMA channel     1   channel A
    bit   2    cube map        0
    bit   3    border source   1   D3DTSS_BORDERCOLOR
    bits  4-7  dimensions      2
    bits  8-15 format          0x0C  DXT1 (COLOR_L_DXT1_A1R5G5B5)
    bits 16-19 mip levels      1
    bits 20-23 log2 width      6   64
    bits 24-27 log2 height     6   64
    bits 28-31 log2 depth      0

**Exactly one texture is inside.** The resource walk meets the terminator
after one 20-byte header, and that texture's 2,048 bytes end on the file's
last byte: no second resource, no mip chain, no slack (observed).

**`Data` is relative to the end of the header**, not the start of the file:
it is 0 and the pixels are at 0x800. xboxdevwiki's "offset of the resource's
data in the file" is refined, not contradicted — XboxToolkit reads the pixels
at the header size too (see the register).

The pixels
----------
NV2A keeps compressed formats linear (row-major 4 x 4 blocks, no swizzle).
`codecs.dds.decode_dxt` decodes them, and **Pillow's own DDS decoder agrees on
4,096 of 4,096 pixels** when the payload is wrapped in a DDS header
(`tests/test_xbx.py`): two independent decoders, one answer. 143 blocks are in
four-color mode and 113 in three-color mode (`c0 <= c1`), and **no texel
uses the transparent index**: the image is opaque.

Round trip and edit
-------------------
`build()` re-emits the parsed model and reproduces 10 of 10 byte-exact, so
`round_trip_proven` is True — one content, ten copies, as above.

The edit route is a PNG of the same size (`export_png`, `import_png`,
`write_png_edit`). A 4 x 4 block whose requested pixels equal its own decode is
**carried byte for byte**, so an unedited PNG writes the file it came from and
only the blocks a person touched are re-encoded, by `encode_dxt1` (written
here; stdlib). It shares `codecs.dds`'s color arithmetic on purpose: the
carry test compares against the decoder the export used, so the two cannot
disagree about whether a block changed. DXT1 has one bit of alpha, so a PNG
alpha below 128 becomes the transparent texel and anything else opaque, and
the report counts every pixel that rounding moved.

A written save image is a statement about SRC's encoder and the DXT1 block
format, **not about the Dashboard**: nothing in this project has shown an
Xbox or an emulator drawing an edited one (Standing Method §3).

Stdlib-only.
"""
import math
import struct

from ..core import outline, preview, provenance
from ..core import spans as spans_mod
from ..core.outline import OutlineNode
from ..validate.framework import Checker
from . import dds as dds_mod
from .base import Codec, register
from ..core.counts import counted

XPR0 = b"XPR0"
TERMINATOR = 0xFFFFFFFF
#: The XDK bundler's header fill byte (xboxdevwiki; observed on 2,012 of
#: 2,012 header bytes past the terminator).
PAD_BYTE = 0xAD
SECTOR = 2048
FILE_HEADER = 12
RESOURCE_SIZE = 20

COMMON_REFCOUNT_MASK = 0x0000FFFF
COMMON_TYPE_SHIFT = 16
COMMON_TYPE_MASK = 0x7
TYPE_TEXTURE = 4
#: `X_D3DCOMMON_TYPE_*`, for naming what this reader refuses.
TYPE_NAMES = {0: "vertex buffer", 1: "index buffer", 2: "push buffer",
              3: "palette", 4: "texture", 5: "surface", 6: "fixup"}

#: The Xbox D3D format codes that are block-compressed, with their block size.
#: NV2A stores these linearly; every other code is swizzled or linear raw
#: color, which no corpus save image uses and this reader does not size.
D3DFMT = {0x0C: "DXT1", 0x0E: "DXT3", 0x0F: "DXT5"}
BLOCK_BYTES = {0x0C: 8, 0x0E: 16, 0x0F: 16}
DXT1 = 0x0C

CLAIMS = (
    provenance.Claim(
        "xbox.xpr",
        "`.xbx` is an Xbox XDK packed resource: `XPR0`, total size, header "
        "size, 20-byte D3D texture headers (Common, Data, Lock, Format, Size) "
        "ended by 0xFFFFFFFF, the header padded with 0xAD to its size, and "
        "each texture's pixels at header size + Data.",
        provenance.OBS, ("Burnout Revenge Xbox", "Burnout Revenge Xbox 360"),
        "10 of 10 corpus files (one content, SHA-256 fdaef682...): total == "
        "file size, one texture header, terminator at +0x20, 2,012 bytes of "
        "0xAD, 2,048 bytes of pixels ending on the last byte.",
        "python -m unittest srcsdk.tests.test_xbx",
        witnesses=(provenance.COMMUNITY, provenance.REVERSED)),
    provenance.Claim(
        "xbox.xpr.format",
        "The texture's Format word is NV2A's: DMA channel, cube map, border, "
        "dimensions, D3D format code, mip levels and log2 width, height and "
        "depth in nibbles. The save image is 0x06610C29: 2D, DXT1, one level, "
        "64 x 64.",
        provenance.OBS, ("Burnout Revenge Xbox", "Burnout Revenge Xbox 360"),
        "the decoded extent and format size the pixel span exactly (2,048 = "
        "16 x 16 x 8), and the decode matches Pillow's DDS reader on 4,096 of "
        "4,096 pixels.",
        "python -m unittest srcsdk.tests.test_xbx",
        witnesses=(provenance.COMMUNITY, provenance.REVERSED)),
    provenance.Claim(
        "xbox.xpr.data_offset",
        "`Data` is an offset from the end of the header, not from the start "
        "of the file.",
        provenance.OBS, ("Burnout Revenge Xbox", "Burnout Revenge Xbox 360"),
        "Data is 0 and the 2,048 pixel bytes are the file's last 2,048, after "
        "a 2,048-byte header; read as a file offset, the pixels would be the "
        "header itself.",
        "python -m unittest srcsdk.tests.test_xbx",
        witnesses=(provenance.REVERSED,)),
    provenance.Claim(
        "xbox.xbx.platform",
        "The Xbox 360 discs carry the original-Xbox file: the same bytes as "
        "the three Xbox retail discs, beside the PNG thumbnails the 360 "
        "uses.",
        provenance.INF, ("Burnout Revenge Xbox 360",),
        "one SHA-256 across 3 Xbox and 7 Xbox 360 builds; the Xbox XBE names "
        "data\\Mem\\SaveImage.xbx; whether the 360 XEX reads it is "
        "unmeasured (compressed image).",
        witnesses=(provenance.REVERSED, provenance.INFERENCE)),
)


# ---------------------------------------------------------------- model ----
def _level_bytes(code, width, height, levels):
    """Bytes of a block-compressed mip chain, level 0 first."""
    step = BLOCK_BYTES[code]
    total = 0
    w, h = width, height
    for _l in range(max(1, levels)):
        total += max(1, (w + 3) // 4) * max(1, (h + 3) // 4) * step
        w, h = max(1, w >> 1), max(1, h >> 1)
    return total


class Texture(object):
    """One D3D texture resource: its 20-byte header and its pixel blocks."""

    __slots__ = ("index", "header_offset", "common", "data", "lock",
                 "format", "size", "offset", "blocks")

    def __init__(self, index, header_offset, common, data, lock, fmt, size):
        self.index = index
        self.header_offset = header_offset
        self.common = common
        self.data = data
        self.lock = lock
        self.format = fmt
        self.size = size
        #: Absolute offset of the pixels in the file (header size + `data`).
        self.offset = 0
        #: The pixel bytes, every mip level. Replace this to edit.
        self.blocks = b""

    # Common
    @property
    def refcount(self):
        return self.common & COMMON_REFCOUNT_MASK

    @property
    def type(self):
        return (self.common >> COMMON_TYPE_SHIFT) & COMMON_TYPE_MASK

    # Format
    @property
    def dma(self):
        return self.format & 0x3

    @property
    def cubemap(self):
        return bool(self.format & 0x4)

    @property
    def border(self):
        return bool(self.format & 0x8)

    @property
    def dimensions(self):
        return (self.format >> 4) & 0xF

    @property
    def code(self):
        return (self.format >> 8) & 0xFF

    @property
    def format_name(self):
        return D3DFMT.get(self.code, "format 0x%02X" % self.code)

    @property
    def levels(self):
        return (self.format >> 16) & 0xF

    @property
    def width(self):
        return 1 << ((self.format >> 20) & 0xF)

    @property
    def height(self):
        return 1 << ((self.format >> 24) & 0xF)

    @property
    def depth(self):
        return 1 << ((self.format >> 28) & 0xF)

    @property
    def data_length(self):
        return _level_bytes(self.code, self.width, self.height, self.levels)

    @property
    def level0_length(self):
        return _level_bytes(self.code, self.width, self.height, 1)

    def rgba(self):
        """Level 0 as RGBA8888, row-major."""
        return dds_mod.decode_dxt(self.blocks[:self.level0_length],
                                  self.width, self.height,
                                  self.format_name.encode())

    def __repr__(self):
        return "Texture(%dx%d %s, %d level(s), +0x%X)" % (
            self.width, self.height, self.format_name, self.levels,
            self.offset)


class Xpr(object):
    """A parsed `XPR0`. Holds the source bytes so `build` can carry the
    regions it does not model."""

    def __init__(self, blob):
        self.blob = blob
        self.magic = XPR0
        self.total = 0
        self.header_size = 0
        self.textures = []
        #: Offset of the 0xFFFFFFFF terminator.
        self.terminator_offset = 0
        #: The header bytes after the terminator, carried verbatim.
        self.padding = b""
        #: Every byte from the header end to the total size, as read. `build`
        #: lays each texture's `blocks` over it.
        self.data_region = b""

    # The shape `codecs.consolesys` gave callers before the move.
    @property
    def header(self):
        return self.header_size

    @property
    def length(self):
        return len(self.blob)

    @property
    def resources(self):
        return [(t.common, t.data, t.lock, t.format, t.size)
                for t in self.textures]

    @property
    def image(self):
        """`(width, height, rgba, note)` of texture 0, or None."""
        if not self.textures:
            return None
        t = self.textures[0]
        return (t.width, t.height, t.rgba(), t.format_name)

    @property
    def padding_fill(self):
        """The one byte the padding repeats, or None when it is not uniform."""
        if not self.padding:
            return None
        first = self.padding[0]
        return first if self.padding.count(first) == len(self.padding) \
            else None

    @property
    def data_end(self):
        """Where the last texture's pixels end, absolute."""
        if not self.textures:
            return self.header_size
        return max(t.offset + t.data_length for t in self.textures)

    def __repr__(self):
        return "Xpr(%d bytes, %d texture(s))" % (self.total,
                                                 len(self.textures))


def parse_xpr(blob):
    """`Xpr` from bytes, or `ValueError` naming the field it stopped on."""
    blob = bytes(blob)
    if len(blob) < FILE_HEADER or blob[:4] != XPR0:
        raise ValueError("not an XPR0 resource: the file begins %s, and an "
                         "Xbox packed resource begins 58 50 52 30 ('XPR0')"
                         % (blob[:4].hex(" ") or "with nothing"))
    x = Xpr(blob)
    x.total, x.header_size = struct.unpack_from("<II", blob, 4)
    if x.total != len(blob):
        raise ValueError("XPR0 declares a total size of %d bytes and the file "
                         "is %d bytes" % (x.total, len(blob)))
    if not FILE_HEADER + 4 <= x.header_size <= x.total:
        raise ValueError("XPR0 declares a header of %d bytes, which does not "
                         "fit between the 12-byte file header and the "
                         "%d-byte file" % (x.header_size, x.total))
    pos = FILE_HEADER
    while True:
        if pos + 4 > x.header_size:
            raise ValueError("no 0xFFFFFFFF terminator before the header ends "
                             "at +0x%X; the resource list runs off it"
                             % x.header_size)
        (common,) = struct.unpack_from("<I", blob, pos)
        if common == TERMINATOR:
            break
        kind = (common >> COMMON_TYPE_SHIFT) & COMMON_TYPE_MASK
        if kind != TYPE_TEXTURE:
            raise ValueError(
                "resource %d at +0x%X is a %s (type %d); this reader models "
                "textures only, and does not know the header length of any "
                "other type" % (len(x.textures), pos,
                                TYPE_NAMES.get(kind, "resource"), kind))
        if pos + RESOURCE_SIZE > x.header_size:
            raise ValueError("texture header %d at +0x%X runs past the header "
                             "end at +0x%X" % (len(x.textures), pos,
                                               x.header_size))
        t = Texture(len(x.textures), pos,
                    *struct.unpack_from("<5I", blob, pos))
        if t.cubemap or t.dimensions != 2:
            raise ValueError("texture %d is %s; this reader models 2D "
                             "textures only" % (t.index, "a cube map"
                                                if t.cubemap else
                                                "%d-dimensional"
                                                % t.dimensions))
        if t.size:
            raise ValueError("texture %d declares a linear size 0x%08X (a "
                             "non-power-of-two texture); this reader models "
                             "power-of-two textures only" % (t.index, t.size))
        if t.code not in BLOCK_BYTES:
            raise ValueError("texture %d is D3D format 0x%02X; this reader "
                             "sizes the block formats DXT1, DXT3 and DXT5 "
                             "only" % (t.index, t.code))
        t.offset = x.header_size + t.data
        end = t.offset + t.data_length
        if end > x.total:
            raise ValueError("texture %d (%dx%d %s, %s) needs %d "
                             "bytes at +0x%X, past the end of the %d-byte "
                             "file" % (t.index, t.width, t.height,
                                       t.format_name,
                                       counted(t.levels, "level"),
                                       t.data_length, t.offset, x.total))
        t.blocks = blob[t.offset:end]
        x.textures.append(t)
        pos += RESOURCE_SIZE
    x.terminator_offset = pos
    x.padding = blob[pos + 4:x.header_size]
    x.data_region = blob[x.header_size:x.total]
    return x


def build_xpr(x):
    """The model back to bytes: the inverse of `parse_xpr`."""
    out = bytearray(XPR0)
    out += struct.pack("<II", x.total, x.header_size)
    for t in x.textures:
        out += struct.pack("<5I", t.common, t.data, t.lock, t.format, t.size)
    out += struct.pack("<I", TERMINATOR)
    out += x.padding
    if len(out) != x.header_size:
        raise ValueError("the rebuilt header is %d bytes and declares %d"
                         % (len(out), x.header_size))
    region = bytearray(x.data_region)
    for t in x.textures:
        if len(t.blocks) != t.data_length:
            raise ValueError("texture %d holds %d pixel bytes and its header "
                             "declares %d" % (t.index, len(t.blocks),
                                              t.data_length))
        region[t.data:t.data + len(t.blocks)] = t.blocks
    out += region
    if len(out) != x.total:
        raise ValueError("the rebuilt file is %d bytes and declares %d"
                         % (len(out), x.total))
    return bytes(out)


# -------------------------------------------------------------- encoder ----
def _q565(c):
    r, g, b = (min(255, max(0, int(round(v)))) for v in c)
    return ((r * 31 + 127) // 255) << 11 | ((g * 63 + 127) // 255) << 5 \
        | ((b * 31 + 127) // 255)


def _split565(v):
    return (v >> 11) & 31, (v >> 5) & 63, v & 31


def _join565(r, g, b):
    return (r << 11) | (g << 5) | b


def _fit(c0, c1, four, px, clear):
    """`(sse, bits)` of one endpoint pair over a block. The palette is
    `codecs.dds`'s, so the error is the decoder's error."""
    pal = dds_mod._palette(c0, c1, four)
    choices = (0, 1, 2, 3) if four else (0, 1, 2)
    sse = 0
    bits = 0
    for i in range(16):
        if clear[i]:
            bits |= 3 << (2 * i)
            continue
        p = px[i]
        best = None
        for s in choices:
            e = pal[s]
            d = (e[0] - p[0]) ** 2 + (e[1] - p[1]) ** 2 + (e[2] - p[2]) ** 2
            if best is None or d < best:
                best, sel = d, s
        sse += best
        bits |= sel << (2 * i)
    return sse, bits


def _modes(a, b, transparent):
    """The `(c0, c1, four)` encodings two 565 endpoints allow."""
    hi, lo = max(a, b), min(a, b)
    out = [(lo, hi, False)]                     # three-color: c0 <= c1
    if not transparent and hi != lo:
        out.append((hi, lo, True))              # four-color: c0 > c1
    return out


def _least_squares(px, clear, bits, four):
    """Endpoints that minimize the error for a fixed index assignment."""
    weight = ({0: 1.0, 1: 0.0, 2: 2 / 3.0, 3: 1 / 3.0} if four
              else {0: 1.0, 1: 0.0, 2: 0.5})
    aa = ab = bb = 0.0
    ap = [0.0, 0.0, 0.0]
    bp = [0.0, 0.0, 0.0]
    for i in range(16):
        if clear[i]:
            continue
        w = weight[(bits >> (2 * i)) & 3]
        v = 1.0 - w
        aa += w * w
        ab += w * v
        bb += v * v
        for k in range(3):
            ap[k] += w * px[i][k]
            bp[k] += v * px[i][k]
    det = aa * bb - ab * ab
    if abs(det) < 1e-9:
        return None
    a = [(ap[k] * bb - bp[k] * ab) / det for k in range(3)]
    b = [(bp[k] * aa - ap[k] * ab) / det for k in range(3)]
    return a, b


def _principal(points):
    """The two extremes of `points` along their principal axis."""
    n = float(len(points))
    mean = [sum(p[k] for p in points) / n for k in range(3)]
    cov = [[0.0] * 3 for _k in range(3)]
    for p in points:
        d = [p[k] - mean[k] for k in range(3)]
        for r in range(3):
            for c in range(3):
                cov[r][c] += d[r] * d[c]
    axis = [1.0, 1.0, 1.0]
    for _i in range(8):
        nxt = [sum(cov[r][c] * axis[c] for c in range(3)) for r in range(3)]
        norm = math.sqrt(sum(v * v for v in nxt))
        if norm < 1e-9:
            return mean, mean
        axis = [v / norm for v in nxt]
    proj = [sum((p[k] - mean[k]) * axis[k] for k in range(3)) for p in points]
    lo, hi = min(proj), max(proj)
    return ([mean[k] + lo * axis[k] for k in range(3)],
            [mean[k] + hi * axis[k] for k in range(3)])


def encode_block(pixels, required_four=None, source_block=None):
    """Eight bytes of DXT1 for 16 RGBA texels (row-major in the block).

    An alpha below 128 is the transparent texel and forces three-color
    mode; every other texel is fitted in RGB. Candidates: the colors
    themselves (exact for a block of up to two colors), the bounding box,
    the principal axis, then least squares on the best assignment and a
    one-step search of each 565 endpoint component, kept while it lowers the
    error. With required_four, only the source block's endpoint order is
    allowed (S57 Q25); an impossible mode is refused. Deterministic: the
    same pixels and mode always give the same bytes.
    """
    clear = [p[3] < 128 for p in pixels]
    transparent = any(clear)
    px = [p[:3] for p in pixels]
    pts = [px[i] for i in range(16) if not clear[i]]
    if not pts:
        return struct.pack("<HHI", 0, 0, 0xFFFFFFFF)
    unique = sorted(set(pts))
    cands = []
    if len(unique) <= 4:
        for i, a in enumerate(unique):
            for b in unique[i:]:
                cands.append((_q565(a), _q565(b)))
    lo = [min(p[k] for p in pts) for k in range(3)]
    hi = [max(p[k] for p in pts) for k in range(3)]
    cands.append((_q565(lo), _q565(hi)))
    if len(unique) > 2:
        a, b = _principal(pts)
        cands.append((_q565(a), _q565(b)))
    if source_block is not None:
        # Re-encoding the source decode must remain an exact candidate in
        # its own mode, even when RGB565 quantization would choose others.
        cands.append(struct.unpack_from("<HH", source_block))
    if required_four and not transparent:
        # A solid edit can still stay in four-color mode: one endpoint is
        # the exact 565 color and the other is its nearest distinct code.
        # Without this pair there is no c0 > c1 candidate at all.
        cands += [(a, a + 1 if a < 0xFFFF else a - 1)
                  for a, b in cands if a == b]
    def modes(a, b):
        return [m for m in _modes(a, b, transparent)
                if required_four is None or m[2] == required_four]

    best = None
    for a, b in cands:
        for c0, c1, four in modes(a, b):
            sse, bits = _fit(c0, c1, four, px, clear)
            if best is None or sse < best[0]:
                best = (sse, c0, c1, four, bits)
    if best is None:
        raise ValueError(
            'DXT1 endpoint order would change alpha mode; the requested '
            'block cannot be encoded in the source mode (S57 Q25).')
    if best[0]:
        ls = _least_squares(px, clear, best[4], best[3])
        if ls is not None:
            a, b = _q565(ls[0]), _q565(ls[1])
            for c0, c1, four in modes(a, b):
                sse, bits = _fit(c0, c1, four, px, clear)
                if sse < best[0]:
                    best = (sse, c0, c1, four, bits)
    limits = (31, 63, 31)
    rounds = 0
    while best[0] and rounds < 16:
        rounds += 1
        improved = False
        ends = [list(_split565(best[1])), list(_split565(best[2]))]
        for e in range(2):
            for k in range(3):
                for step in (-1, 1):
                    trial = [list(ends[0]), list(ends[1])]
                    trial[e][k] += step
                    if not 0 <= trial[e][k] <= limits[k]:
                        continue
                    a, b = _join565(*trial[0]), _join565(*trial[1])
                    for c0, c1, four in modes(a, b):
                        sse, bits = _fit(c0, c1, four, px, clear)
                        if sse < best[0]:
                            best = (sse, c0, c1, four, bits)
                            improved = True
        if not improved:
            break
    return struct.pack("<HHI", best[1], best[2], best[4])


def normalize(rgba):
    """`(rgba, rounded)`: alpha folded to DXT1's one bit, the way the decoder
    returns it (a transparent texel decodes as 0, 0, 0, 0), and how many
    pixels that moved."""
    out = bytearray(rgba)
    rounded = 0
    for o in range(0, len(out), 4):
        a = out[o + 3]
        if a < 128:
            if out[o:o + 4] != b"\0\0\0\0":
                rounded += a != 0
                out[o:o + 4] = b"\0\0\0\0"
        elif a != 255:
            rounded += 1
            out[o + 3] = 255
    return bytes(out), rounded


class EditReport(object):
    """What an encode carried, what it re-encoded, and how far it landed."""

    __slots__ = ("width", "height", "blocks", "carried", "encoded",
                 "pixels_requested", "pixels_off", "rmse", "max_error",
                 "alpha_rounded")

    def __init__(self, width, height):
        self.width = width
        self.height = height
        self.blocks = 0
        self.carried = 0
        self.encoded = 0
        #: Pixels whose request differs from the source decode.
        self.pixels_requested = 0
        #: Pixels whose written decode differs from the (normalized) request.
        self.pixels_off = 0
        #: RGB error of the written decode against the request, over all
        #: pixels, in 8-bit levels.
        self.rmse = 0.0
        self.max_error = 0
        self.alpha_rounded = 0

    @property
    def unchanged(self):
        return self.encoded == 0

    def sentence(self):
        if self.unchanged:
            return ("no pixel changed: all %d DXT1 blocks were carried byte "
                    "for byte" % self.blocks)
        return ("%d of %d DXT1 blocks re-encoded and %d carried byte for "
                "byte; %d pixels asked to change; the written image is "
                "within %d levels of the PNG (RMSE %.2f), %d pixels "
                "differing%s" % (
                    self.encoded, self.blocks, self.carried,
                    self.pixels_requested, self.max_error, self.rmse,
                    self.pixels_off,
                    "; %d alphas rounded to DXT1's one bit"
                    % self.alpha_rounded if self.alpha_rounded else ""))


def encode_dxt1(rgba, width, height, source=None, force=False):
    """`(blocks, EditReport)` — DXT1 for an RGBA8888 image.

    With `source` (the existing blocks), a block whose requested pixels equal
    its own decode is carried byte for byte; `force` re-encodes every block
    anyway, which is how the encoder's own error is measured. Changed blocks
    preserve their source endpoint order (alpha mode), per S57 Q25.
    """
    if width % 4 or height % 4 or width <= 0 or height <= 0:
        raise ValueError("DXT1 is written in 4 x 4 blocks and %dx%d is not "
                         "a multiple of four" % (width, height))
    if len(rgba) != width * height * 4:
        raise ValueError("%d bytes of RGBA for a %dx%d image, which needs %d"
                         % (len(rgba), width, height, width * height * 4))
    want, rounded = normalize(rgba)
    bw, bh = width // 4, height // 4
    report = EditReport(width, height)
    report.alpha_rounded = rounded
    report.blocks = bw * bh
    if source is not None:
        source = bytes(source)
        if len(source) < report.blocks * 8:
            raise ValueError("the source holds %d bytes and %d blocks need %d"
                             % (len(source), report.blocks,
                                report.blocks * 8))
        old = dds_mod.decode_dxt(source[:report.blocks * 8], width, height,
                                 b"DXT1")
        report.pixels_requested = sum(
            1 for o in range(0, len(want), 4) if want[o:o + 4] != old[o:o + 4])
    out = bytearray()
    for by in range(bh):
        for bx in range(bw):
            texels = []
            same = source is not None
            for y in range(4):
                o = ((by * 4 + y) * width + bx * 4) * 4
                row = want[o:o + 16]
                if same and row != old[o:o + 16]:
                    same = False
                texels.extend(tuple(row[i:i + 4]) for i in range(0, 16, 4))
            at = (by * bw + bx) * 8
            if same and not force:
                out += source[at:at + 8]
                report.carried += 1
            else:
                required_four = None
                if source is not None:
                    old_c0, old_c1 = struct.unpack_from("<HH", source, at)
                    required_four = old_c0 > old_c1
                block = encode_block(
                    texels, required_four=required_four,
                    source_block=source[at:at + 8] if source is not None else None)
                if required_four is not None:
                    new_c0, new_c1 = struct.unpack_from("<HH", block)
                    if (new_c0 > new_c1) != required_four:
                        raise ValueError(
                            'DXT1 endpoint order would change alpha mode in '
                            'block (%d, %d) (S57 Q25).' % (bx, by))
                out += block
                report.encoded += 1
    got = dds_mod.decode_dxt(bytes(out), width, height, b"DXT1")
    se = 0
    for o in range(0, len(want), 4):
        diff = [abs(got[o + k] - want[o + k]) for k in range(3)]
        if max(diff) or got[o + 3] != want[o + 3]:
            report.pixels_off += 1
        report.max_error = max(report.max_error, max(diff))
        se += sum(d * d for d in diff)
    report.rmse = math.sqrt(se / float(width * height * 3))
    return bytes(out), report


# ----------------------------------------------------------- edit route ----
def _texture_for_edit(x, index):
    if not 0 <= index < len(x.textures):
        raise ValueError("this packed resource holds %s and texture %d was "
                         "asked for" % (counted(len(x.textures), "texture"),
                                        index))
    t = x.textures[index]
    if t.code != DXT1:
        raise ValueError("texture %d is %s and SRC encodes DXT1 only"
                         % (index, t.format_name))
    if t.levels != 1:
        raise ValueError("texture %d has %d mip levels and SRC writes a "
                         "single level; every corpus save image has one"
                         % (index, t.levels))
    return t


def replace_texture(blob, rgba, index=0):
    """`(new file bytes, EditReport)` with texture `index` replaced by an
    RGBA8888 image of the same size. Every other byte is carried."""
    x = parse_xpr(blob)
    t = _texture_for_edit(x, index)
    if len(rgba) != t.width * t.height * 4:
        raise ValueError("the image holds %d bytes of RGBA and the %dx%d "
                         "texture needs %d; keep the size"
                         % (len(rgba), t.width, t.height,
                            t.width * t.height * 4))
    t.blocks, report = encode_dxt1(rgba, t.width, t.height, source=t.blocks)
    return build_xpr(x), report


def export_png(blob, index=0):
    """Texture `index` as an RGBA PNG, the file a person edits."""
    from ..model import export as export_mod
    x = parse_xpr(blob)
    if not 0 <= index < len(x.textures):
        raise ValueError("this packed resource holds %s and texture %d was "
                         "asked for" % (counted(len(x.textures), "texture"),
                                        index))
    t = x.textures[index]
    return export_mod.png_bytes(t.width, t.height, t.rgba())


def import_png(blob, png, index=0):
    """`(new file bytes, EditReport)` from an edited PNG of the same size.

    Refuses, with the reason, a PNG this SDK cannot decode or one whose size
    is not the texture's: a DXT1 texture's extent is declared in its resource
    header and its data length follows from it, so a resized picture is a
    different file, not an edit.
    """
    from . import png as png_mod
    x = parse_xpr(blob)
    t = _texture_for_edit(x, index)
    doc = png_mod.PngCodec().parse(png)
    ok, why = doc.decodable
    if not ok:
        raise ValueError("the PNG cannot be read: %s" % why)
    if (doc.width, doc.height) != (t.width, t.height):
        raise ValueError("the PNG is %dx%d and the save image is %dx%d; the "
                         "size is fixed by the resource header, so keep it"
                         % (doc.width, doc.height, t.width, t.height))
    return replace_texture(blob, doc.rgba(), index)


def write_png_edit(source_path, png_path, outpath, index=0):
    """Write `source_path` with an edited PNG to `outpath`; return the report.

    Never in place: `core.atomicwrite` refuses the source as a destination,
    and the new file appears in one step or not at all.
    """
    from ..core import atomicwrite, openable
    why = atomicwrite.destination_refusal(source_path, outpath)
    if why:
        raise ValueError(str(why))
    blob = openable.read_bytes(source_path)
    with open(png_path, "rb") as fh:
        png = fh.read()
    out, report = import_png(blob, png, index)
    atomicwrite.write_bytes(outpath, out)
    return report


# ---------------------------------------------------------------- codec ----
@register
class XprCodec(Codec):
    name = "xpr"
    title = "Xbox save image (XPR0 packed resource)"
    ext = (".xbx",)
    magic = XPR0
    platform = "xbox"
    concept = "save-game"
    claims = CLAIMS
    #: 10 of 10 corpus files rebuild byte-exact (one content). The edit route
    #: is `import_png`; see the module docstring for what it does and does
    #: not prove.
    round_trip_proven = True

    def parse(self, blob, ctx=None):
        return parse_xpr(blob)

    def build(self, obj, ctx=None):
        return build_xpr(obj)

    def validate(self, obj, ctx=None):
        c = Checker(self.name)
        c.error(obj.total == len(obj.blob), "TOTAL_SIZE",
                "the declared total size %d is not the file's %d bytes"
                % (obj.total, len(obj.blob)), "xbox.xpr")
        c.warn(obj.header_size % SECTOR == 0, "HEADER_ALIGN",
               "the header size %d is not a multiple of %d"
               % (obj.header_size, SECTOR), "xbox.xpr")
        c.warn(not obj.padding or obj.padding_fill == PAD_BYTE, "PADDING",
            "the header padding is not uniformly 0x%02X; it is carried "
            "verbatim" % PAD_BYTE, "xbox.xpr")
        c.warn(bool(obj.textures), "NO_TEXTURE",
               "the resource list holds no texture", "xbox.xpr")
        for t in obj.textures:
            c.warn(t.lock == 0, "LOCK",
                   "texture %d's Lock word is 0x%08X, not 0" % (t.index,
                                                               t.lock),
                   "xbox.xpr")
            c.note("TEXTURE",
                   "texture %d: %dx%d %s, %s, refcount %d, %d bytes "
                   "at +0x%X" % (t.index, t.width, t.height, t.format_name,
                                 counted(t.levels, "level"), t.refcount,
                                 t.data_length,
                                 t.offset), "xbox.xpr.format")
        # Zero slack is the layout claim, so it is the check: the last
        # texture's last byte is the file's last byte.
        c.error(obj.data_end == obj.total, "SLACK",
                "the textures end at +0x%X in a %d-byte file"
                % (obj.data_end, obj.total), "xbox.xpr")
        c.count("textures", len(obj.textures))
        return c.done()

    def spans(self, obj, blob, ctx=None):
        led = spans_mod.SpanLedger(len(blob), self.name)
        led.own(0, FILE_HEADER, "xpr/header", grade=provenance.OBS,
                claim="xbox.xpr", detail="magic, total size, header size")
        for t in obj.textures:
            led.own(t.header_offset, RESOURCE_SIZE,
                    "xpr/resource[%d]" % t.index, grade=provenance.OBS,
                    claim="xbox.xpr.format",
                    detail="Common, Data, Lock, Format, Size")
        led.own(obj.terminator_offset, 4, "xpr/terminator",
                grade=provenance.OBS, claim="xbox.xpr", detail="0xFFFFFFFF")
        if obj.padding and obj.padding_fill == PAD_BYTE:
            # The bundler's fill, read and rebuilt: interpreted, not carried.
            # Mixed padding falls to `seal` below and is carried verbatim.
            led.own(obj.terminator_offset + 4, len(obj.padding),
                    "xpr/padding", grade=provenance.OBS, claim="xbox.xpr",
                    detail="%d x 0x%02X" % (len(obj.padding), PAD_BYTE))
        for t in obj.textures:
            led.own(t.offset, t.data_length, "xpr/texture[%d]" % t.index,
                    grade=provenance.OBS, claim="xbox.xpr.format",
                    detail="%dx%d %s" % (t.width, t.height, t.format_name))
        return led.seal(reason=spans_mod.PADDING, owner="xpr/(padding)")

    def outline(self, obj, ctx=None):
        fill = obj.padding_fill
        root = OutlineNode(
            "Xbox packed resource (save image)", kind=outline.CONTAINER,
            offset=0, size=len(obj.blob), grade=provenance.OBS,
            claim="xbox.xpr",
            detail=counted(len(obj.textures), "texture"),
            fields=[("magic", "XPR0"), ("total size", obj.total),
                    ("header size", obj.header_size),
                    ("textures", len(obj.textures)),
                    ("padding", "%d x 0x%02X" % (len(obj.padding), fill)
                     if fill is not None else "%d bytes, mixed"
                     % len(obj.padding))], obj=obj)
        for t in obj.textures:
            root.add(OutlineNode(
                "resource %d" % t.index, kind=outline.LEAF,
                offset=t.header_offset, size=RESOURCE_SIZE,
                grade=provenance.OBS, claim="xbox.xpr.format",
                detail="%dx%d %s" % (t.width, t.height, t.format_name),
                fields=[("Common", "0x%08X" % t.common),
                        ("refcount", t.refcount),
                        ("type", "%d (%s)" % (t.type,
                                              TYPE_NAMES.get(t.type, "?"))),
                        ("Data", t.data), ("Lock", t.lock),
                        ("Format", "0x%08X" % t.format),
                        ("DMA channel", t.dma),
                        ("border source", "yes" if t.border else "no"),
                        ("dimensions", t.dimensions),
                        ("format code", "0x%02X (%s)" % (t.code,
                                                         t.format_name)),
                        ("mip levels", t.levels),
                        ("width", t.width), ("height", t.height),
                        ("Size", "0x%08X" % t.size)]))
        for t in obj.textures:
            root.add(OutlineNode(
                "texture %d" % t.index, kind=outline.TEXTURE,
                offset=t.offset, size=t.data_length, grade=provenance.OBS,
                claim="xbox.xpr.format",
                detail="%dx%d %s, linear blocks" % (t.width, t.height,
                                                    t.format_name),
                fields=[("width", t.width), ("height", t.height),
                        ("format", t.format_name),
                        ("blocks", t.data_length // BLOCK_BYTES[t.code])]))
        return root

    def previews(self, obj, ctx=None):
        tracks = []
        for t in obj.textures:
            tracks.append(preview.ImageTrack(
                "save image" if t.index == 0 else "texture %d" % t.index,
                width=t.width, height=t.height, rgba=t.rgba(),
                note="%s from the packed resource's own texture; the Xbox "
                     "Dashboard draws a save image at 64 x 64"
                     % t.format_name, obj=t))
        return {preview.IMAGE: tracks} if tracks else {}
