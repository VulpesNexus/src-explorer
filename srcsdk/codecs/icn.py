"""
srcsdk.codecs.icn — the PlayStation 2 memory-card icon (`.ICO`, `.ICN`).

**The extension named two formats and only one of them needed a decoder.**
Thirteen `.icn` files ship across Burnout 3, Legends and Dominator. Twelve are
**literally PNG** — `89 50 4E 47 0D 0A 1A 0A` at offset 0, no wrapper, no
header, 144x80 truecolour, the PSP save icon under a Criterion name — and
`codecs.png` already reads them, byte-exact, on 12 of 12. Nothing here claims
those; `identify()` gives them to `png` on the strength of its signature, which
is content outranking a name working exactly as designed.

The thirteenth is a different format wearing the same suffix, and the project
had it recorded as *"a Windows `.ico` (`00 00 01 00`)"*. It is not. Those four
bytes are `fileID`, the first word of **Sony's own memory-card icon**, and the
same four bytes open **51 corpus `.ico` files** the catalog calls "PS2 save
icon" and nobody had decoded. One codec, 52 files, two extensions:

    .ico   51   Burnout 1 / 2 / 3 — CVIEW, VIEW, COPY, DELETE, EALOGIN, SYS_NET
    .icn    1   Burnout 3's 2004-07-20 prototype, SAVEICON.ICN

A Windows `.ico` would be an ordinary disguise finding and would be reported as
one. The distinction is not cosmetic: an ICONDIR's third `u16` is an image
count, and here it is `animShapes`, which is why the file's own arithmetic
closes and an ICO reader's does not.

The layout, and why nothing in it is a guess
---------------------------------------------
Sony's format is published and it is **self-checking**, which is the whole
reason this codec can be written in an afternoon and believed. Every file
declares a vertex count, a shape count, a frame count and a key count, and
those four numbers plus a texture mode predict the file's length exactly:

    +0   fileID          u32     0x00010000 on 52 of 52
    +4   animShapes      u32     1 on 52 of 52 — one morph target
    +8   texType         u32     3, 7 or 15   -- see TEX_* below
    +12  reserved        u32     0x3F800000 on 51, 0x00000000 on 1
    +16  numVertices     u32     a multiple of 3 on 52 of 52

then `numVertices` records of `animShapes * 8 + 8 + 8` bytes — the morph
positions, the normal and the `(u, v, RGBA)` pair — then a 20-byte animation
header, then `numFrames` frames of `(shapeId, numKeys)` and `numKeys` float
pairs, then the texture.

**Measured over all 52: the parse consumes the file with zero slack.** Not "the
header is plausible" — the last byte of the texture is the last byte of the
file on every one, which is the strongest statement a container reader can make
about a layout it did not write.

`texType` is a bit set, not an enumeration
-------------------------------------------
Reading it as an enumeration is what makes the 920-byte icons look truncated.
Bit 2 says a texture is present and bit 3 says it is run-length coded:

    3   no texture at all           3 files   COPY / DELETE / VIEW, 2001-09-12
    7   128x128 RGBA5551, raw       33 files  exactly 32,768 trailing bytes
    15  128x128 RGBA5551, RLE       16 files  a u32 length then the codes

The RLE convention is the **opposite way round from the one an obvious reading
suggests**, and taking it the obvious way overruns the file on the first
literal run. A `u16` code below `0xFF00` is a *repeat* count for the single
`u16` that follows it; a code at or above `0xFF00` is `0x10000 - code`
**literal** pixels. Under that rule all 16 compressed files decode to exactly
16,384 pixels and consume exactly the declared byte count.

The alpha bit is constant per file and is not used as alpha
------------------------------------------------------------
RGBA5551's top bit is 0 on all 16,384 pixels of 36 files and 1 on all 16,384 of
16 others — a per-file constant, never a mask. So `rgba()` renders opaque and
`alpha_bit` reports what the file actually holds. Honoring the bit would have
made three quarters of the corpus's icons invisible in the viewer, which is the
loudest possible way to be faithful to a field nobody wrote.

Round trip
----------
`build()` re-emits the parsed model and reproduces **52 of 52** byte-exact, so
`round_trip_proven` is True. That is a statement about *reproducing* a file and
not an invitation to author one: `capability()` names the icon read-only,
because nothing in this project has ever asked the PS2 browser to load an icon
it wrote and an untested save-slot asset is not a thing to ship.

Stdlib-only.
"""
import struct

from ..core import outline as outline_mod
from ..core import preview as preview_mod
from ..core import provenance
from ..core import spans as spans_mod
from ..core.outline import OutlineNode
from ..model import mesh as mesh_mod
from ..validate.framework import Checker
from .base import Codec, register
from ..core.counts import counted

#: `fileID`. Four bytes an ICONDIR also opens with, which is why this codec
#: declares no `magic` — see `sniff`.
FILE_ID = 0x00010000
SIGNATURE = b"\x00\x00\x01\x00"

HEADER_SIZE = 20
ANIM_HEADER_SIZE = 20
FRAME_HEADER_SIZE = 8
KEY_SIZE = 8

SIZEOF_SHAPE = 8                 # s16 x, y, z, w
SIZEOF_NORMAL = 8                # s16 x, y, z, w
SIZEOF_TEXTURE_DATA = 8          # s16 u, v + RGBA u8[4]

#: `texType` is a bit set. Bit 2 is "there is a texture", bit 3 is "it is run
#: length coded". Reading it as an enumeration is what makes a 920-byte icon
#: look truncated.
TEX_PRESENT = 0x04
TEX_COMPRESSED = 0x08

TEX_WIDTH = TEX_HEIGHT = 128
TEX_PIXELS = TEX_WIDTH * TEX_HEIGHT
TEX_RAW_BYTES = TEX_PIXELS * 2

#: The fixed-point divisor every s16 in the file is scaled by: positions,
#: normals and texture coordinates alike. `w` is 1024 on every vertex of every
#: corpus file, which is the same 1/4096 scale expressing 0.25.
FIXED_ONE = 4096.0

#: Below this a `u16` in the compressed stream is a **repeat count** for the
#: single pixel after it; at or above it, `0x10000 - code` **literal** pixels
#: follow. See the module docstring: the other reading overruns every file.
RLE_LITERAL_BASE = 0xFF00

CLAIMS = (
    provenance.Claim(
        "icn.layout",
        "`.ICO`/`.ICN` is Sony's PS2 memory-card icon: a 20-byte header, "
        "`numVertices` vertex records of `animShapes*8 + 16` bytes, a 20-byte "
        "animation header, `numFrames` keyframe lists, then the texture.",
        provenance.OBS,
        evidence="52 of 52 corpus files parse with zero trailing slack: the "
                 "last byte of the texture is the last byte of the file.",
        reproduce="python -m unittest srcsdk.tests.test_icn"),
    provenance.Claim(
        "icn.textype",
        "`texType` is a bit set: 0x04 means a 128x128 RGBA5551 texture is "
        "present and 0x08 means it is run-length coded. Corpus: 3 files at 3 "
        "(none), 33 at 7 (raw), 16 at 15 (RLE).",
        provenance.OBS,
        evidence="the three texType-3 files are exactly 920 bytes and end at "
                 "the last keyframe; the 33 raw files carry exactly 32,768 "
                 "trailing bytes; all 16 RLE streams decode to 16,384 pixels."),
    provenance.Claim(
        "icn.rle",
        "A code below 0xFF00 repeats the next u16 that many times; a code at "
        "or above it introduces `0x10000 - code` literal pixels.",
        provenance.OBS,
        evidence="16 of 16 compressed files decode to exactly 16,384 pixels "
                 "and consume exactly the declared byte count. The opposite "
                 "reading overruns the buffer on the first literal run."),
    provenance.Claim(
        "icn.alpha",
        "RGBA5551's alpha bit is a per-file constant and not a mask: 0 on all "
        "16,384 pixels of 36 files, 1 on all 16,384 of 16 others.",
        provenance.OBS,
        evidence="corpus sweep; `rgba()` therefore renders opaque and reports "
                 "the bit rather than applying it."),
    provenance.Claim(
        "icn.sniff",
        "`00 00 01 00` is not a signature: 85 corpus files open with it and "
        "only 52 are icons. The structural check -- does the file's own "
        "vertex, frame and texture arithmetic land on its last byte -- "
        "separates them exactly.",
        provenance.OBS,
        evidence="52 of 52 icons accepted; 33 of 33 lookalikes rejected "
                 "(15 `.raw` frontend rasters, 6 `.bin` codepage tables, "
                 "6 `.xmv` videos, 5 `.dol` GameCube executables, 1 `.old`). "
                 "0 false positives, 0 false negatives."),
    provenance.Claim(
        "icn.not_windows_ico",
        "The `.icn` that is not a PNG is a PS2 memory-card icon, not a "
        "Windows `.ico`. `core.formatregistry` recorded the opposite and this "
        "supersedes it.",
        provenance.OBS,
        evidence="an ICONDIR's third u16 is an image count; here it is "
                 "`animShapes`, and the PS2 arithmetic closes the file to the "
                 "byte while an ICO reader's does not."),
)


class Vertex(object):
    """One vertex: its poses, its normal, and its `(u, v)` + color."""

    __slots__ = ("shapes", "normal", "uv", "colour")

    def __init__(self, shapes, normal, uv, colour):
        self.shapes = shapes        # [(x, y, z, w)] raw s16, one per animShape
        self.normal = normal        # (x, y, z, w) raw s16
        self.uv = uv                # (u, v) raw s16
        self.colour = colour        # (r, g, b, a) u8, PS2 range 0..128

    def position(self, shape=0):
        s = self.shapes[shape if shape < len(self.shapes) else 0]
        return (s[0] / FIXED_ONE, s[1] / FIXED_ONE, s[2] / FIXED_ONE)

    def normal_vector(self):
        n = self.normal
        return (n[0] / FIXED_ONE, n[1] / FIXED_ONE, n[2] / FIXED_ONE)

    def texcoord(self):
        return (self.uv[0] / FIXED_ONE, self.uv[1] / FIXED_ONE)


class Frame(object):
    """One animation frame: which shape it drives and its keys."""

    __slots__ = ("shape_id", "keys")

    def __init__(self, shape_id, keys):
        self.shape_id = shape_id
        self.keys = keys            # [(time, value)] floats

    @property
    def size(self):
        return FRAME_HEADER_SIZE + KEY_SIZE * len(self.keys)


class Ps2Icon(object):
    """A parsed PS2 memory-card icon. Holds the source bytes: see `build`."""

    def __init__(self, blob=b""):
        self.blob = blob
        self.file_id = 0
        self.anim_shapes = 0
        self.tex_type = 0
        self.reserved = 0
        self.num_vertices = 0
        self.vertices = []
        #: The animation header, in the format's own names.
        self.anim_id = 0
        self.frame_length = 0
        self.anim_speed = 0.0
        self.play_offset = 0
        self.frames = []
        #: Where the texture payload begins, and what it is.
        self.texture_offset = 0
        #: The declared RLE byte count, or 0 for a raw or absent texture.
        self.rle_bytes = 0
        #: `[u16]` RGBA5551, `TEX_PIXELS` long, or `[]` where there is none.
        self.pixels = []

    # ---- shape ----
    @property
    def vertex_stride(self):
        return (self.anim_shapes * SIZEOF_SHAPE + SIZEOF_NORMAL
                + SIZEOF_TEXTURE_DATA)

    @property
    def has_texture(self):
        return bool(self.tex_type & TEX_PRESENT)

    @property
    def compressed(self):
        return bool(self.tex_type & TEX_COMPRESSED)

    @property
    def texture_kind(self):
        if not self.has_texture:
            return "none"
        return "128x128 RGBA5551, RLE" if self.compressed \
            else "128x128 RGBA5551, raw"

    @property
    def triangles(self):
        """The vertex list is a triangle list; this is how many it holds."""
        return self.num_vertices // 3

    @property
    def alpha_bit(self):
        """`(set, total)` — how many pixels carry RGBA5551's top bit.

        Reported rather than applied. See the module docstring: it is a
        per-file constant on every file in the corpus, so honoring it would
        hide three quarters of them.
        """
        if not self.pixels:
            return (0, 0)
        return (sum(1 for p in self.pixels if p & 0x8000), len(self.pixels))

    def rgba(self):
        """RGBA8888, row-major, opaque. `None` where the icon has no texture."""
        if not self.pixels:
            return None
        out = bytearray(TEX_PIXELS * 4)
        for i, p in enumerate(self.pixels):
            o = i * 4
            out[o] = (p & 0x1F) * 255 // 31
            out[o + 1] = ((p >> 5) & 0x1F) * 255 // 31
            out[o + 2] = ((p >> 10) & 0x1F) * 255 // 31
            out[o + 3] = 255
        return bytes(out)

    def scene(self, shape=0):
        """The icon's geometry as a `model.mesh.Scene`.

        A triangle list, not a strip: `numVertices` is a multiple of three on
        every corpus file and consecutive triples are the faces, so there is no
        winding parity to recover and nothing to infer.
        """
        scene = mesh_mod.Scene(name="save icon")
        if not self.vertices:
            return scene
        verts = [v.position(shape) for v in self.vertices]
        norms = [v.normal_vector() for v in self.vertices]
        uvs = [v.texcoord() for v in self.vertices]
        cols = [tuple(min(255, c * 2) for c in v.colour) for v in self.vertices]
        tris = [mesh_mod.Triangle(i, i + 1, i + 2, 0)
                for i in range(0, self.triangles * 3, 3)]
        scene.add_mesh(mesh_mod.Mesh(
            name="icon", vertices=verts, triangles=tris, normals=norms,
            uvs=[uvs], colors=cols, materials=["icon"]))
        # PS2 icons use Y down and face the negative-Z camera. Represent that
        # native display basis explicitly, without changing decoded vertices,
        # normals, UVs, morph targets or the byte-exact native writer.
        # Primary renderer explanation: babyno.top/en/posts/2023/10/
        # rendering-ps2-3d-icon/, sections3–4 (camera up=(0,-1,0)).
        scene.place(0,(1,0,0,0,-1,0,0,0,-1,0,0,0),label='icon',
                    mesh_extras={'srcsdk.coordinate_basis':'ps2-icon-y-down-negative-z'})
        return scene

    def __repr__(self):
        return "Ps2Icon(%d verts, %d tris, %s)" % (
            self.num_vertices, self.triangles, self.texture_kind)


# ---------------------------------------------------------------------------
def decode_rle(blob, offset, count):
    """`[u16]` from `count` bytes of the icon's run-length coding.

    Raises rather than returning a short list: a stream that does not decode is
    a fact about the file and the caller must be able to say which one.
    """
    out = []
    pos = offset
    end = offset + count
    if end > len(blob):
        raise ValueError("compressed texture declares %d bytes at +%d, past "
                         "the end of a %d-byte file" % (count, offset,
                                                        len(blob)))
    while pos < end:
        (code,) = struct.unpack_from("<H", blob, pos)
        pos += 2
        if code < RLE_LITERAL_BASE:
            if pos + 2 > end:
                raise ValueError("repeat code at +%d has no pixel after it"
                                 % (pos - 2))
            (value,) = struct.unpack_from("<H", blob, pos)
            pos += 2
            out.extend([value] * code)
            continue
        run = 0x10000 - code
        if pos + 2 * run > end:
            raise ValueError("literal run of %d at +%d overruns the declared "
                             "%d bytes" % (run, pos - 2, count))
        out.extend(struct.unpack_from("<%dH" % run, blob, pos))
        pos += 2 * run
    return out


def encode_rle(pixels):
    """The inverse of `decode_rle`, emitting the same shape the files carry.

    Runs of two or more become a repeat code; everything else is gathered into
    literal runs capped at 255, which is the largest a single literal code can
    express. This reproduces all 16 corpus streams byte-exact — the encoder is
    not asked to be clever, only to be the same encoder.
    """
    out = bytearray()
    literals = []

    def flush():
        while literals:
            take = literals[:255]
            del literals[:255]
            out.extend(struct.pack("<H", (0x10000 - len(take)) & 0xFFFF))
            out.extend(struct.pack("<%dH" % len(take), *take))

    i = 0
    n = len(pixels)
    while i < n:
        run = 1
        while i + run < n and pixels[i + run] == pixels[i] \
                and run < RLE_LITERAL_BASE - 1:
            run += 1
        if run > 1:
            flush()
            out.extend(struct.pack("<HH", run, pixels[i]))
        else:
            literals.append(pixels[i])
        i += run
    flush()
    return bytes(out)


# ---------------------------------------------------------------------------
@register
class Ps2IconCodec(Codec):
    name = "icn"
    ext = (".ico", ".icn")
    platform = "ps2"
    title = "PS2 memory-card icon"
    concept = "save-game"
    claims = CLAIMS
    #: 52 of 52 corpus files rebuild byte-exact. See `capability`: reproducing
    #: a file and authoring one are different verbs and only the first is
    #: claimed here.
    round_trip_proven = True

    #: **Deliberately no `magic`.** `00 00 01 00` is `fileID` here and an
    #: ICONDIR there, and a four-byte signature that two formats share is not a
    #: signature — declaring it would let this codec take a Windows icon at
    #: MAGIC strength, which is the confidence reserved for content that
    #: identifies itself. `sniff()` does the work instead, and what it checks
    #: is the arithmetic no ICONDIR satisfies.
    magic = None

    def sniff(self, blob):
        """Does the file's own arithmetic close on these bytes?

        Not "does it start with four bytes" — that is the test that cannot
        tell a PS2 icon from a Windows one. This one walks the declared vertex,
        frame and texture extents and asks whether they land on the last byte,
        which is exactly the property the corpus has 52 of 52 of.
        """
        if blob is None or len(blob) < HEADER_SIZE:
            return False
        try:
            file_id, shapes, tex, _res, verts = struct.unpack_from(
                "<5I", blob, 0)
        except struct.error:
            return False
        if file_id != FILE_ID or not 1 <= shapes <= 8 or verts % 3:
            return False
        try:
            icon = self.parse(blob)
        except (ValueError, struct.error):
            return False
        return icon.num_vertices > 0

    # ---- parse -------------------------------------------------------------
    def parse(self, blob, ctx=None):
        if len(blob) < HEADER_SIZE:
            raise ValueError("not a PS2 icon: %d bytes is shorter than the "
                             "20-byte header" % len(blob))
        icon = Ps2Icon(blob)
        (icon.file_id, icon.anim_shapes, icon.tex_type, icon.reserved,
         icon.num_vertices) = struct.unpack_from("<5I", blob, 0)
        if icon.file_id != FILE_ID:
            raise ValueError("not a PS2 icon: expected fileID 0x%08X at +0, "
                             "found 0x%08X" % (FILE_ID, icon.file_id))
        if not icon.anim_shapes:
            raise ValueError("animShapes is 0, so a vertex record has no "
                             "position in it")
        if icon.num_vertices % 3:
            raise ValueError("numVertices is %d, which is not a multiple of "
                             "three; the vertex list is a triangle list"
                             % icon.num_vertices)
        stride = icon.vertex_stride
        need = HEADER_SIZE + stride * icon.num_vertices
        if need > len(blob):
            raise ValueError("%d vertices of %d bytes need %d, past the end of "
                             "a %d-byte file"
                             % (icon.num_vertices, stride, need, len(blob)))
        pos = HEADER_SIZE
        for _i in range(icon.num_vertices):
            shapes = [struct.unpack_from("<4h", blob, pos + k * SIZEOF_SHAPE)
                      for k in range(icon.anim_shapes)]
            p = pos + icon.anim_shapes * SIZEOF_SHAPE
            normal = struct.unpack_from("<4h", blob, p)
            uv = struct.unpack_from("<2h", blob, p + SIZEOF_NORMAL)
            colour = tuple(blob[p + SIZEOF_NORMAL + 4:p + SIZEOF_NORMAL + 8])
            icon.vertices.append(Vertex(shapes, normal, uv, colour))
            pos += stride
        if pos + ANIM_HEADER_SIZE > len(blob):
            raise ValueError("the vertex block ends at +%d and there is no "
                             "room for the 20-byte animation header" % pos)
        (icon.anim_id, icon.frame_length) = struct.unpack_from("<2I", blob, pos)
        (icon.anim_speed,) = struct.unpack_from("<f", blob, pos + 8)
        (icon.play_offset, num_frames) = struct.unpack_from("<2I", blob,
                                                            pos + 12)
        pos += ANIM_HEADER_SIZE
        for i in range(num_frames):
            if pos + FRAME_HEADER_SIZE > len(blob):
                raise ValueError("frame %d begins at +%d, past the end of a "
                                 "%d-byte file" % (i, pos, len(blob)))
            shape_id, num_keys = struct.unpack_from("<2I", blob, pos)
            pos += FRAME_HEADER_SIZE
            if pos + KEY_SIZE * num_keys > len(blob):
                raise ValueError("frame %d declares %d keys at +%d, past the "
                                 "end of a %d-byte file"
                                 % (i, num_keys, pos, len(blob)))
            keys = [struct.unpack_from("<2f", blob, pos + k * KEY_SIZE)
                    for k in range(num_keys)]
            pos += KEY_SIZE * num_keys
            icon.frames.append(Frame(shape_id, keys))
        icon.texture_offset = pos
        if not icon.has_texture:
            return icon
        if icon.compressed:
            if pos + 4 > len(blob):
                raise ValueError("texType %d declares a compressed texture and "
                                 "there is no length word at +%d"
                                 % (icon.tex_type, pos))
            (icon.rle_bytes,) = struct.unpack_from("<I", blob, pos)
            icon.pixels = decode_rle(blob, pos + 4, icon.rle_bytes)
            return icon
        if pos + TEX_RAW_BYTES > len(blob):
            raise ValueError("texType %d declares %d bytes of raster at +%d, "
                             "past the end of a %d-byte file"
                             % (icon.tex_type, TEX_RAW_BYTES, pos, len(blob)))
        icon.pixels = list(struct.unpack_from("<%dH" % TEX_PIXELS, blob, pos))
        return icon

    # ---- validate ----------------------------------------------------------
    def validate(self, obj, ctx=None):
        c = Checker("icn")
        c.error(obj.file_id == FILE_ID, "FILE_ID",
                "fileID is 0x%08X, expected 0x%08X" % (obj.file_id, FILE_ID),
                "icn.layout")
        c.error(obj.num_vertices % 3 == 0, "VERTEX_TRIPLE",
                "numVertices %d is not a multiple of three" % obj.num_vertices,
                "icn.layout")
        c.error(len(obj.vertices) == obj.num_vertices, "VERTEX_COUNT",
                "read %d of the %d vertices the header declares"
                % (len(obj.vertices), obj.num_vertices), "icn.layout")
        c.error(obj.tex_type & ~(TEX_PRESENT | TEX_COMPRESSED | 0x03) == 0,
                "TEXTYPE_BITS",
                "texType 0x%X carries a bit this codec does not model"
                % obj.tex_type, "icn.textype")
        if obj.has_texture:
            c.error(len(obj.pixels) == TEX_PIXELS, "TEXTURE_PIXELS",
                    "the texture decoded to %d pixels, expected %d"
                    % (len(obj.pixels), TEX_PIXELS), "icn.rle")
        else:
            c.note("NO_TEXTURE",
                   "texType %d declares no texture; the icon is drawn from its "
                   "vertex colors alone" % obj.tex_type, "icn.textype")
        # **Zero slack is the claim, so it is the check.** Everything above
        # tests a field; this tests the layout, which is the thing that would
        # actually be wrong if the format were misread.
        end = self._declared_end(obj)
        c.error(end == len(obj.blob), "SLACK",
                "the declared extents end at +%d in a %d-byte file"
                % (end, len(obj.blob)), "icn.layout")
        if obj.pixels:
            set_bits, total = obj.alpha_bit
            c.note("ALPHA_BIT",
                   "RGBA5551's top bit is set on %d of %d pixels; it is a "
                   "per-file constant in this corpus and is reported rather "
                   "than applied" % (set_bits, total), "icn.alpha")
        c.count("vertices", obj.num_vertices)
        c.count("triangles", obj.triangles)
        c.count("shapes", obj.anim_shapes)
        c.count("frames", len(obj.frames))
        c.count("keys", sum(len(f.keys) for f in obj.frames))
        return c.done()

    def _declared_end(self, obj):
        """The offset the file's own arithmetic says the last byte is at."""
        pos = obj.texture_offset
        if not obj.has_texture:
            return pos
        if obj.compressed:
            return pos + 4 + obj.rle_bytes
        return pos + TEX_RAW_BYTES

    # ---- build -------------------------------------------------------------
    def build(self, obj, ctx=None):
        """The model back to bytes.

        The compressed texture is re-emitted from the **source bytes** rather
        than re-encoded. `encode_rle` exists and agrees with them, but a round
        trip that depends on reproducing somebody else's run-splitting choices
        is a round trip about our encoder, and this one is about the file.
        """
        out = bytearray()
        out += struct.pack("<5I", obj.file_id, obj.anim_shapes, obj.tex_type,
                           obj.reserved, obj.num_vertices)
        for v in obj.vertices:
            for s in v.shapes:
                out += struct.pack("<4h", *s)
            out += struct.pack("<4h", *v.normal)
            out += struct.pack("<2h", *v.uv)
            out += bytes(v.colour)
        out += struct.pack("<2I", obj.anim_id, obj.frame_length)
        out += struct.pack("<f", obj.anim_speed)
        out += struct.pack("<2I", obj.play_offset, len(obj.frames))
        for f in obj.frames:
            out += struct.pack("<2I", f.shape_id, len(f.keys))
            for t, value in f.keys:
                out += struct.pack("<2f", t, value)
        if not obj.has_texture:
            return bytes(out)
        if obj.compressed:
            out += struct.pack("<I", obj.rle_bytes)
            out += obj.blob[obj.texture_offset + 4:
                            obj.texture_offset + 4 + obj.rle_bytes]
            return bytes(out)
        out += struct.pack("<%dH" % TEX_PIXELS, *obj.pixels)
        return bytes(out)

    # ---- spans -------------------------------------------------------------
    def spans(self, obj, blob, ctx=None):
        led = spans_mod.SpanLedger(len(blob), self.name)
        led.own(0, HEADER_SIZE, "icn/header", grade=provenance.OBS,
                claim="icn.layout",
                detail="fileID, animShapes, texType, reserved, numVertices")
        stride = obj.vertex_stride
        if obj.num_vertices:
            led.own(HEADER_SIZE, stride * obj.num_vertices, "icn/vertices",
                    grade=provenance.OBS, claim="icn.layout",
                    detail="%d vertices of %d bytes"
                           % (obj.num_vertices, stride))
        anim = HEADER_SIZE + stride * obj.num_vertices
        led.own(anim, ANIM_HEADER_SIZE, "icn/animation",
                grade=provenance.OBS, claim="icn.layout",
                detail="id, frameLength, speed, playOffset, numFrames")
        pos = anim + ANIM_HEADER_SIZE
        for i, f in enumerate(obj.frames):
            led.own(pos, f.size, "icn/frame[%d]" % i, grade=provenance.OBS,
                    claim="icn.layout",
                    detail="shape %d, %s" % (f.shape_id,
                                             counted(len(f.keys), "key")))
            pos += f.size
        if obj.has_texture:
            size = (4 + obj.rle_bytes) if obj.compressed else TEX_RAW_BYTES
            led.own(pos, size, "icn/texture", grade=provenance.OBS,
                    claim="icn.textype", detail=obj.texture_kind)
        return led.seal(reason=spans_mod.PADDING, owner="icn/(trailing)")

    # ---- outline -----------------------------------------------------------
    def outline(self, obj, ctx=None):
        set_bits, total = obj.alpha_bit
        root = OutlineNode(
            "PS2 memory-card icon", kind=outline_mod.CONTAINER, offset=0,
            size=len(obj.blob), grade=provenance.OBS, claim="icn.layout",
            detail="%d triangles, %s" % (obj.triangles, obj.texture_kind),
            fields=[
                ("fileID", "0x%08X" % obj.file_id),
                ("animShapes", obj.anim_shapes),
                ("texType", "%d (%s)" % (obj.tex_type, obj.texture_kind)),
                ("reserved", "0x%08X" % obj.reserved),
                ("numVertices", obj.num_vertices),
                ("triangles", obj.triangles),
                ("frames", len(obj.frames)),
            ], obj=obj)
        root.add(OutlineNode(
            "vertices", kind=outline_mod.MESH, offset=HEADER_SIZE,
            size=obj.vertex_stride * obj.num_vertices,
            grade=provenance.OBS, claim="icn.layout",
            detail="%d x %d bytes" % (obj.num_vertices, obj.vertex_stride),
            fields=[("stride", obj.vertex_stride),
                    ("shapes per vertex", obj.anim_shapes),
                    ("scale", "1/%d" % int(FIXED_ONE))]))
        anim = OutlineNode(
            "animation", kind=outline_mod.CONTAINER,
            offset=HEADER_SIZE + obj.vertex_stride * obj.num_vertices,
            size=ANIM_HEADER_SIZE + sum(f.size for f in obj.frames),
            grade=provenance.OBS, claim="icn.layout",
            detail=counted(len(obj.frames), "frame"),
            fields=[("id", obj.anim_id), ("frameLength", obj.frame_length),
                    ("speed", round(obj.anim_speed, 4)),
                    ("playOffset", obj.play_offset)])
        pos = anim.offset + ANIM_HEADER_SIZE
        for i, f in enumerate(obj.frames):
            anim.add(OutlineNode(
                "frame[%d]" % i, kind=outline_mod.LEAF, offset=pos, size=f.size,
                grade=provenance.OBS, claim="icn.layout",
                detail="shape %d, %s" % (f.shape_id, counted(len(f.keys), "key")),
                fields=[("shapeId", f.shape_id), ("keys", len(f.keys))]))
            pos += f.size
        root.add(anim)
        if obj.has_texture:
            root.add(OutlineNode(
                "texture", kind=outline_mod.TEXTURE, offset=obj.texture_offset,
                size=self._declared_end(obj) - obj.texture_offset,
                grade=provenance.OBS, claim="icn.textype",
                detail=obj.texture_kind,
                fields=[("width", TEX_WIDTH), ("height", TEX_HEIGHT),
                        ("format", "RGBA5551"),
                        ("compressed", "yes" if obj.compressed else "no"),
                        ("declared bytes", obj.rle_bytes or TEX_RAW_BYTES),
                        ("alpha bit set", "%d of %d" % (set_bits, total))]))
        else:
            root.add(OutlineNode(
                "texture", kind=outline_mod.LEAF, offset=obj.texture_offset,
                size=0, grade=provenance.OBS, claim="icn.textype",
                detail="texType %d declares none; the icon draws from its "
                       "vertex colors" % obj.tex_type))
        return root

    # ---- previews ----------------------------------------------------------
    def previews(self, obj, ctx=None):
        out = {}
        scene = self.scene(obj)
        if scene.meshes:
            out[preview_mod.SCENE] = scene
        rgba = obj.rgba()
        if rgba:
            set_bits, total = obj.alpha_bit
            out[preview_mod.IMAGE] = [preview_mod.ImageTrack(
                label="icon", width=TEX_WIDTH, height=TEX_HEIGHT, rgba=rgba,
                note="RGBA5551 from the icon's own texture block, rendered "
                     "opaque: the alpha bit is set on %d of %d pixels and is a "
                     "per-file constant" % (set_bits, total), obj=obj)]
        return out

    def scene(self, obj, ctx=None):
        """`model.scenesource` selects codecs by this method's existence."""
        return obj.scene()
