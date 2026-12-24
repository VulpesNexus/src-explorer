"""
srcsdk.codecs.png — PNG rasters (.png).

Burnout 1's September 12 2001 prototype ships 80 `.png` files as *source art*:
checkpoint signage, direction arrows, HUD elements. They sit beside the `.dff`
models that already render, and until now the Explorer showed them as hex.

This is not a Criterion format, and that is exactly why it is here. PNG is fully
specified, so there is nothing to reverse-engineer and nothing to guess — the
decode is either right or obviously wrong. It also completes a seam the SDK
declared and left open: `core.preview.ImageTrack` says "declared now so the
viewer and the decoder can be built in either order". This is the decoder half.
`codecs.rwtexture` decodes TEXTURENATIVE pixels through the same preview kind
and inherits the same viewer, which is the seam working as intended — two
unrelated decoders, one viewer, neither knowing about the other.

Scope, deliberately narrow. Every `.png` in the corpus is non-interlaced, so
Adam7 is refused with a reason rather than half-implemented. Color types 0/2/3/6
and bit depths 1/2/4/8 are decoded; 16-bit is refused the same way. A file this
codec cannot decode still *parses* — the chunk list, dimensions and color type
are reported, and only the raster is withheld — because a user is better served
by "here is the header, the pixels need Adam7 support" than by a failure.

Round-trip is exact by construction: the chunks are kept as read and re-emitted,
so `build()` is faithful even for a file whose pixels this codec declines.

Stdlib-only (`zlib` is stdlib).
"""
import struct
import zlib

from .base import Codec, register
from ..core import outline, preview, provenance
from ..core import spans as spans_mod
from ..core.outline import OutlineNode
from ..validate.framework import Checker

SIGNATURE = b"\x89PNG\r\n\x1a\n"
SIG_SIZE = len(SIGNATURE)
CHUNK_OVERHEAD = 12                 # length(4) + type(4) + crc(4)

#: color type → (channels, human name)
COLOUR = {0: (1, "grayscale"), 2: (3, "truecolor"), 3: (1, "palette"),
          4: (2, "grayscale+alpha"), 6: (4, "truecolor+alpha")}


class PngChunk(object):
    __slots__ = ("offset", "type", "payload", "crc")

    def __init__(self, offset, type_, payload, crc):
        self.offset = offset
        self.type = type_
        self.payload = payload
        self.crc = crc

    @property
    def total_size(self):
        return CHUNK_OVERHEAD + len(self.payload)

    @property
    def crc_ok(self):
        return zlib.crc32(self.type + self.payload) & 0xFFFFFFFF == self.crc

    def __eq__(self, other):
        return (isinstance(other, PngChunk) and self.type == other.type
                and self.payload == other.payload and self.crc == other.crc)

    def __repr__(self):
        return "<%s %d bytes @%d>" % (self.type.decode("latin1"),
                                      len(self.payload), self.offset)


class Png(object):
    """Domain model: the chunk sequence, plus the header it declares."""

    def __init__(self, chunks):
        self.chunks = chunks
        self.width = self.height = 0
        self.bit_depth = self.colour_type = 0
        self.compression = self.filter_method = self.interlace = 0
        ihdr = self.chunk(b"IHDR")
        if ihdr is not None and len(ihdr.payload) >= 13:
            (self.width, self.height, self.bit_depth, self.colour_type,
             self.compression, self.filter_method,
             self.interlace) = struct.unpack_from(">IIBBBBB", ihdr.payload, 0)

    # ---- shape ----
    def chunk(self, type_):
        for c in self.chunks:
            if c.type == type_:
                return c
        return None

    def chunks_of(self, type_):
        return [c for c in self.chunks if c.type == type_]

    @property
    def channels(self):
        return COLOUR.get(self.colour_type, (0, "?"))[0]

    @property
    def colour_name(self):
        return COLOUR.get(self.colour_type, (0, "unknown"))[1]

    @property
    def palette(self):
        p = self.chunk(b"PLTE")
        if p is None:
            return []
        d = p.payload
        return [(d[i], d[i + 1], d[i + 2]) for i in range(0, len(d) - 2, 3)]

    @property
    def alpha_palette(self):
        t = self.chunk(b"tRNS")
        return list(t.payload) if t is not None else []

    @property
    def total_size(self):
        return SIG_SIZE + sum(c.total_size for c in self.chunks)

    @property
    def decodable(self):
        """Whether `rgba()` can produce a raster, and why not when it cannot."""
        if self.interlace:
            return False, ("interlaced (Adam7); no file in the corpus uses it, "
                           "so it is refused rather than half-implemented")
        if self.colour_type not in COLOUR:
            return False, "unknown color type %d" % self.colour_type
        if self.bit_depth not in (1, 2, 4, 8):
            return False, ("bit depth %d; only 1/2/4/8 are decoded"
                           % self.bit_depth)
        if not self.chunks_of(b"IDAT"):
            return False, "no IDAT chunk"
        return True, ""

    def __repr__(self):
        return "Png(%dx%d, %d-bit %s, %d chunks%s)" % (
            self.width, self.height, self.bit_depth, self.colour_name,
            len(self.chunks), ", interlaced" if self.interlace else "")

    @property
    def text(self):
        """`{key: value}` from every `tEXt` chunk, in file order.

        Where the residue no image format represents comes back from — the
        RenderWare scalars an indexed export wrote. A malformed chunk (no NUL
        separator) is skipped rather than raising: a foreign PNG is allowed to
        carry whatever it likes, and none of it is load-bearing here.
        """
        out = {}
        for c in self.chunks_of(b"tEXt"):
            if b"\x00" not in c.payload:
                continue
            key, _sep, value = c.payload.partition(b"\x00")
            out[key.decode("latin-1")] = value.decode("latin-1")
        return out

    def indices(self):
        """One palette index per pixel, row-major, or None.

        **Only for color type 3.** A true-color PNG has no index space, and
        returning something for one would invite a caller to treat a quantized
        guess as the file's own data — `model.pixels.rgba_to_indexed` is the
        explicit path for that, and it reports what it could not match.

        This is the reading half of the lossless texture round trip: the
        indices come back exactly as written, so an unedited export re-encodes
        to the bytes it came from.
        """
        if self.colour_type != 3:
            return None
        ok, _why = self.decodable
        if not ok:
            return None
        raw = zlib.decompress(b"".join(c.payload
                                       for c in self.chunks_of(b"IDAT")))
        lines = _unfilter(raw, self.width, self.height, self.bit_depth, 1)
        out = bytearray()
        for line in lines[:self.height]:
            out += _samples(line, self.width, self.bit_depth, 1)[:self.width]
        return bytes(out)

    def rgba_palette(self):
        """`[(r, g, b, a)]` — `PLTE` joined with `tRNS`.

        Entries `tRNS` does not reach are opaque, which is PNG's own rule and
        why the writer may omit the chunk entirely.
        """
        alpha = self.alpha_palette
        return [(r, g, b, alpha[i] if i < len(alpha) else 255)
                for i, (r, g, b) in enumerate(self.palette)]

    # ---- the raster ----
    def rgba(self):
        """RGBA8888, row-major, or None when `decodable` says no."""
        ok, _why = self.decodable
        if not ok:
            return None
        raw = zlib.decompress(b"".join(c.payload
                                       for c in self.chunks_of(b"IDAT")))
        lines = _unfilter(raw, self.width, self.height, self.bit_depth,
                          self.channels)
        return _to_rgba(lines, self)


# ---------------------------------------------------------------------------
def _unfilter(raw, width, height, depth, channels):
    """Undo the per-scanline filters. Returns one bytes object per row."""
    bpp = max(1, (depth * channels + 7) // 8)
    stride = (width * channels * depth + 7) // 8
    out = []
    prev = bytearray(stride)
    pos = 0
    for _y in range(height):
        if pos >= len(raw):
            break
        ftype = raw[pos]
        pos += 1
        line = bytearray(raw[pos:pos + stride])
        if len(line) < stride:
            line.extend(b"\x00" * (stride - len(line)))
        pos += stride
        if ftype == 1:                                   # Sub
            for i in range(bpp, stride):
                line[i] = (line[i] + line[i - bpp]) & 0xFF
        elif ftype == 2:                                 # Up
            for i in range(stride):
                line[i] = (line[i] + prev[i]) & 0xFF
        elif ftype == 3:                                 # Average
            for i in range(stride):
                a = line[i - bpp] if i >= bpp else 0
                line[i] = (line[i] + ((a + prev[i]) >> 1)) & 0xFF
        elif ftype == 4:                                 # Paeth
            for i in range(stride):
                a = line[i - bpp] if i >= bpp else 0
                b = prev[i]
                c = prev[i - bpp] if i >= bpp else 0
                p = a + b - c
                pa, pb, pc = abs(p - a), abs(p - b), abs(p - c)
                pr = a if (pa <= pb and pa <= pc) else (b if pb <= pc else c)
                line[i] = (line[i] + pr) & 0xFF
        elif ftype != 0:
            raise ValueError("unknown PNG row filter %d" % ftype)
        out.append(bytes(line))
        prev = line
    return out


def _samples(line, width, depth, channels):
    """Expand one packed scanline into per-channel byte samples."""
    if depth == 8:
        return line
    out = bytearray()
    per_byte = 8 // depth
    mask = (1 << depth) - 1
    want = width * channels
    for byte in line:
        for k in range(per_byte):
            if len(out) >= want:
                break
            out.append((byte >> (8 - depth * (k + 1))) & mask)
    return bytes(out)


def _to_rgba(lines, png):
    w, h, ct, depth = png.width, png.height, png.colour_type, png.bit_depth
    ch = png.channels
    pal = png.palette
    tpal = png.alpha_palette
    # A low-bit-depth grayscale sample is an index into 2**depth levels.
    grey_scale = 255 // max(1, (1 << depth) - 1) if depth < 8 else 1
    out = bytearray(w * h * 4)
    for y, line in enumerate(lines[:h]):
        s = _samples(line, w, depth, ch)
        base = y * w * 4
        for x in range(w):
            o = base + x * 4
            if ct == 3:
                idx = s[x] if x < len(s) else 0
                r, g, b = pal[idx] if idx < len(pal) else (0, 0, 0)
                a = tpal[idx] if idx < len(tpal) else 255
            elif ct == 0:
                v = (s[x] if x < len(s) else 0) * grey_scale
                r = g = b = v
                a = 255
            elif ct == 4:
                i = x * 2
                v = s[i] if i < len(s) else 0
                r = g = b = v
                a = s[i + 1] if i + 1 < len(s) else 255
            elif ct == 2:
                i = x * 3
                r = s[i] if i < len(s) else 0
                g = s[i + 1] if i + 1 < len(s) else 0
                b = s[i + 2] if i + 2 < len(s) else 0
                a = 255
            else:                                        # 6
                i = x * 4
                r = s[i] if i < len(s) else 0
                g = s[i + 1] if i + 1 < len(s) else 0
                b = s[i + 2] if i + 2 < len(s) else 0
                a = s[i + 3] if i + 3 < len(s) else 255
            out[o] = r
            out[o + 1] = g
            out[o + 2] = b
            out[o + 3] = a
    return bytes(out)


# ---------------------------------------------------------------------------
@register
class PngCodec(Codec):
    name = "png"
    ext = (".png",)
    platform = "any"
    round_trip_proven = False        # earned by the corpus harness, not asserted

    #: `Codec.match_magic` already compares this at `magic_offset` and already
    #: handles `blob is None`, which `identify(path=...)` passes. Overriding it
    #: here would duplicate shared logic — and the first attempt did, dropping
    #: the None guard and breaking `identify()` for every codec in the registry.
    magic = SIGNATURE

    def sniff(self, blob):
        return (blob is not None
                and len(blob) >= SIG_SIZE + CHUNK_OVERHEAD
                and blob[:SIG_SIZE] == SIGNATURE
                and blob[12:16] == b"IHDR")

    # ---- parse ----
    def parse(self, blob, ctx=None):
        if blob[:SIG_SIZE] != SIGNATURE:
            raise ValueError("not a PNG: the 8-byte signature is missing")
        chunks = []
        pos = SIG_SIZE
        n = len(blob)
        while pos + 8 <= n:
            (length,) = struct.unpack_from(">I", blob, pos)
            type_ = blob[pos + 4:pos + 8]
            end = pos + 8 + length
            if end + 4 > n:
                raise ValueError(
                    "truncated PNG: chunk %r at +%d declares %d bytes, past "
                    "the end of a %d-byte file"
                    % (type_.decode("latin1", "replace"), pos, length, n))
            payload = blob[pos + 8:end]
            (crc,) = struct.unpack_from(">I", blob, end)
            chunks.append(PngChunk(pos, type_, payload, crc))
            pos = end + 4
            if type_ == b"IEND":
                break
        if not chunks:
            raise ValueError("not a PNG: no chunks after the signature")
        if chunks[0].type != b"IHDR":
            raise ValueError("not a PNG: first chunk is %r, expected IHDR"
                             % chunks[0].type.decode("latin1", "replace"))
        return Png(chunks)

    # ---- validate ----
    def validate(self, obj, ctx=None):
        c = Checker("png")
        c.error(obj.chunk(b"IHDR") is not None, "NO_IHDR",
                "file has no IHDR chunk", "png.header")
        c.error(obj.width > 0 and obj.height > 0, "EMPTY_RASTER",
                "IHDR declares %dx%d" % (obj.width, obj.height), "png.header")
        c.error(obj.colour_type in COLOUR, "COLOUR_TYPE",
                "unknown color type %d" % obj.colour_type, "png.header")
        c.error(obj.chunk(b"IEND") is not None, "NO_IEND",
                "file has no IEND chunk", "png.chunks")
        bad = [c2.type.decode("latin1", "replace")
               for c2 in obj.chunks if not c2.crc_ok]
        c.error(not bad, "CRC_MISMATCH",
                "chunk CRC fails for: %s" % ", ".join(bad), "png.chunks")
        if obj.colour_type == 3:
            c.error(obj.chunk(b"PLTE") is not None, "NO_PALETTE",
                    "palette image with no PLTE chunk", "png.palette")
        ok, why = obj.decodable
        c.warn(ok, "PIXELS_NOT_DECODED", why or "", "png.raster")
        c.count("width", obj.width)
        c.count("height", obj.height)
        c.count("chunks", len(obj.chunks))
        c.count("palette_entries", len(obj.palette))
        return c.done()

    # ---- build ----
    def build(self, obj, ctx=None):
        """Signature then the chunks as read — faithful, never re-encoded.

        The pixels are not re-compressed. Re-deflating would change the bytes
        of a file this codec is only *reading*, turning a lossless open into a
        rewrite, and would make round-trip depend on matching zlib's exact
        output.
        """
        out = [SIGNATURE]
        for c in obj.chunks:
            out.append(struct.pack(">I", len(c.payload)))
            out.append(c.type)
            out.append(c.payload)
            out.append(struct.pack(">I", c.crc))
        return b"".join(out)

    # ---- spans ----
    def spans(self, obj, blob, ctx=None):
        led = spans_mod.SpanLedger(len(blob), self.name)
        led.own(0, SIG_SIZE, "png/signature", grade=provenance.OBS,
                claim="png.header", detail="the 8-byte PNG signature")
        for c in obj.chunks:
            led.own(c.offset, c.total_size,
                    "png/%s" % c.type.decode("latin1", "replace"),
                    grade=provenance.OBS, claim="png.chunks",
                    detail="%d bytes of payload" % len(c.payload))
        return led.seal(reason=spans_mod.PADDING, owner="png/(trailing)")

    # ---- outline ----
    def outline(self, obj, ctx=None):
        ok, why = obj.decodable
        root = OutlineNode(
            "PNG image", kind=outline.CONTAINER, offset=0,
            size=obj.total_size, grade=provenance.OBS, claim="png.header",
            detail="%dx%d %s" % (obj.width, obj.height, obj.colour_name),
            fields=[
                ("width", obj.width),
                ("height", obj.height),
                ("bit depth", obj.bit_depth),
                ("color type", "%d (%s)" % (obj.colour_type,
                                             obj.colour_name)),
                ("interlace", "Adam7" if obj.interlace else "none"),
                ("palette entries", len(obj.palette) or "-"),
                ("chunks", len(obj.chunks)),
                ("pixels", "decoded" if ok else "not decoded -- %s" % why),
            ], obj=obj)
        for c in obj.chunks:
            root.add(OutlineNode(
                c.type.decode("latin1", "replace"), kind=outline.LEAF,
                offset=c.offset, size=c.total_size,
                grade=provenance.OBS, claim="png.chunks",
                detail="%d bytes" % len(c.payload),
                fields=[("payload bytes", len(c.payload)),
                        ("CRC", "0x%08X %s" % (c.crc,
                                               "ok" if c.crc_ok else "BAD"))]))
        return root

    # ---- previews ----
    def previews(self, obj, ctx=None):
        ok, why = obj.decodable
        rgba = obj.rgba() if ok else None
        return {preview.IMAGE: [preview.ImageTrack(
            label="image", width=obj.width, height=obj.height, rgba=rgba,
            note="" if ok else why, obj=obj)]}
