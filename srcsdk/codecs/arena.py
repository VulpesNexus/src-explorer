"""
srcsdk.codecs.arena — Burnout Dominator PSP `.arena` (`Neko`) front-end blocks.

876 files, all under `PSP_GAME/USRDIR/Frontend/` on the six Dominator PSP
builds (146 each). Every one begins with the same 16-byte head and a name:

    +0x00  "Neko"
    +0x04  u32 1, u32 0, u32 0                                    observed
    +0x10  char name[128]   the screen or font name ("AH_Lobby_Join")

and then one of two bodies.

**APT screens (858 of 876; observed).** At +0x90 four u32 section offsets,
each **relative to +0x10** (the end of the head):

    section 0  +0x90 -> 0xA0   EA APT movie data, beginning "Apt Data:74\\x1A"
    section 1                  EA APT constant file, "Apt constant file\\x1A"
    section 2                  8 bytes: u32, u32 (a count and an offset;
                               unmeasured)
    section 3  to end of file  8 bytes on 366 files; on 492 a run of
                               (id, offset) pairs and float data follows
                               (unmeasured; plausibly APT shape geometry)

The checks: section 0 is 0x90 and lands on `Apt Data:`, section 1 lands on
`Apt constant file`, the four ascend and lie inside the file -- 858 of 858
(observed, `test_arena`).

The **constant file** is decoded: after its 20-byte magic, `u32 a` (meaning
unmeasured; varies 32-1,968), `u32 count`, `u32 32` (its own header size on
858 of 858), then `count` x {u32 type, u32 value}. Type 1 is a string, the
value its offset **from the start of the constant file**, NUL-terminated
(every string offset lands inside the file on 858 of 858; the strings read as
ActionScript names -- `Prepare`, `CommonInclude`, `mbVisible`); type 4 is a
32-bit value, shown as an integer (whether it is an integer or a float is
unmeasured). The movie data itself is not decoded here (the APT movie format
is the front-end package's subject); it is a member.

**Font arenas (18 of 876; observed head, unmeasured body).** `FrontendFont`,
`JapanFont`, `SystemFont`: the name is the font face (`ITC Eras Std Medium
Bold 16`, `Impact 15`, `Tahoma 16`) and the body is float metrics; shown as a
font arena whose layout is not decoded.

*Decoded 2026-11-15; the paragraph above is kept as first written.* The body
is a bitmap font (glyphs, character map, kerning) and its atlas, a
PSP-swizzled 4- or 8-bit texture with an RGBA palette:
`codecs.bitmapfont.parse_neko_font` reads it, this codec previews the atlas,
and `tools.fontexport` exports it.

Section 2 decoded 2026-12-05: it indexes shape geometry, with material
and draw records read by parse_shapes. The earlier unmeasured descriptions
above are retained as history. Section 3 indexes textures (Noesis source and
whole-corpus header/range control); geometry payloads share its tail region.

Textures decoded 2026-12-24 (`parse_textures`): the record is the one a font
arena's atlas has. 276 of the 858 APT arenas hold 1,758 of them, 293 per
build; the pictures of the menus' tracks, events, and buttons are there and
nowhere else.

Read-only; stdlib only.
"""
import struct

from .base import Codec, register
from ..core import locator as locator_mod
from ..core import outline, preview, provenance
from ..core import spans as spans_mod
from ..core.outline import OutlineNode
from ..validate.framework import Checker

MAGIC = b"Neko"
HEAD = 0x10
NAME = 0x80
TABLE = 0x90
APT_DATA = b"Apt Data:"
APT_CONST = b"Apt constant file"
CONST_HEAD = 32
TEXT = getattr(preview, "TEXT", "text")

CLAIMS = (
    provenance.Claim(
        "arena.head", "Neko arena: magic, u32 1, two zero words, name[128].",
        provenance.OBS, ("Dominator PSP",), "876 of 876.",
        "python -m unittest srcsdk.tests.test_arena",
        witnesses=(provenance.REVERSED,)),
    provenance.Claim(
        "arena.sections", "APT arenas: four section offsets at +0x90, each "
        "relative to +0x10: APT movie data, APT constant file, two small "
        "tables.", provenance.OBS, ("Dominator PSP",),
        "Section 0 lands on 'Apt Data:' and section 1 on 'Apt constant file' "
        "on 858 of 858; the rest are font arenas.",
        "python -m unittest srcsdk.tests.test_arena",
        witnesses=(provenance.REVERSED,)),
    provenance.Claim(
        "arena.const", "APT constant file: magic[20], u32, u32 count, u32 32, "
        "then {type, value}; type 1 values are string offsets from the "
        "constant file's start.", provenance.INF, ("Dominator PSP",),
        "Every string offset lands inside the file on 858 of 858 and reads as "
        "a NUL-terminated identifier.",
        "python -m unittest srcsdk.tests.test_arena",
        witnesses=(provenance.REVERSED,)),
    provenance.Claim(
        "arena.textures", "Section 3: u32 count, u32 pointer to {id, "
        "pointer} rows; each a font atlas's texture record: name[64], u16 "
        "width and height at +0x44, format at +0x48 (3: 8-bit), a row's "
        "pixels at +0x70, pixels and palette at +0x80 and +0xA0.",
        provenance.OBS, ("Dominator PSP",),
        "1,758 of 1,758 records: pixels of row x height bytes end at an "
        "RGBA palette of 256, which ends inside the file.",
        "python -m unittest srcsdk.tests.test_arena",
        witnesses=(provenance.REVERSED,)),
)


class Section(object):
    __slots__ = ("index", "label", "offset", "size")

    def __init__(self, index, label, offset, size):
        self.index = index
        self.label = label
        self.offset = offset
        self.size = size


class Constant(object):
    __slots__ = ("index", "kind", "value", "text")

    def __init__(self, index, kind, value, text=None):
        self.index = index
        self.kind = kind
        self.value = value
        self.text = text



#: A texture record, from its own start.
TEXTURE_HEAD = 0xA8
TEXTURE_DEPTH = {2: 4, 3: 8}


class Texture(object):
    """One picture of a menu screen, 4 or 8 bits through an RGBA palette."""
    __slots__ = ("id", "offset", "name", "width", "height", "stride",
                 "depth", "pixels", "palette")

    def __init__(self, ident, offset, name, width, height, stride, depth,
                 pixels, palette):
        self.id, self.offset, self.name = ident, offset, name
        self.width, self.height, self.depth = width, height, depth
        self.stride = stride            # a row in the file, in pixels
        self.pixels, self.palette = pixels, palette      # in the file

    @property
    def end(self):
        return self.palette + 4 * (1 << self.depth)

    @property
    def label(self):
        return "texture %d" % self.id


def parse_textures(blob, section_offset):
    """`(textures, bytes needed)`: section 3's index and what each record
    states. No pixel is read. A record the file ends before is left out, and
    counts in what is needed (`Arena.cut_short`)."""
    n = len(blob)
    if section_offset + 8 > n:
        return [], 0
    count, pointer = struct.unpack_from("<2I", blob, section_offset)
    table = HEAD + pointer
    if not count:
        return [], 0
    if table + 8 * count > n:
        raise ValueError("arena texture index of %d rows leaves the %d-byte "
                         "file" % (count, n))
    out, needed = [], 0
    for i in range(count):
        ident, pointer = struct.unpack_from("<2I", blob, table + 8 * i)
        at = HEAD + pointer
        if at + TEXTURE_HEAD > n:
            needed = max(needed, at + TEXTURE_HEAD)
            continue
        width, height, word = struct.unpack_from("<2HI", blob, at + 0x44)
        stride, = struct.unpack_from("<I", blob, at + 0x70)
        pixels, = struct.unpack_from("<I", blob, at + 0x80)
        palette, = struct.unpack_from("<I", blob, at + 0xA0)
        depth = TEXTURE_DEPTH.get(word)
        if depth is None or not height or not 0 < width <= stride or \
                pixels + stride * height * depth // 8 != palette:
            raise ValueError("arena texture %d (%d x %d, format %d) is not "
                             "laid out as the ones held" % (
                                 ident, width, height, word))
        out.append(Texture(
            ident, at, blob[at:at + 64].split(b"\0", 1)[0].decode("latin-1"),
            width, height, stride, depth, at + pixels, at + palette))
        needed = max(needed, out[-1].end)
    return out, needed


def texture_rgba(blob, texture):
    """The pixels of one `Texture`, unswizzled and through its palette."""
    from ..model import pixels as px
    row = texture.stride * texture.depth // 8
    raw = px.psp_unswizzle(
        blob[texture.pixels:texture.pixels + row * texture.height], row,
        texture.height)
    if texture.depth == 4:
        raw = bytes(v for b in raw for v in (b & 15, b >> 4))
    palette = [tuple(blob[at:at + 4])
               for at in range(texture.palette, texture.end, 4)]
    if texture.stride != texture.width:
        raw = b"".join(raw[k * texture.stride:k * texture.stride
                           + texture.width] for k in range(texture.height))
    return px.indexed_to_rgba(raw, palette, texture.width, texture.height)


class ShapeBatch(object):
    """A 56-byte PSP draw record; unknown words remain verbatim."""
    def __init__(self, offset, words, vertices, auxiliary, auxiliary_size=0,
                 auxiliary_following_word_in_file=False):
        self.offset, self.words = offset, words
        self.vertices, self.auxiliary = vertices, auxiliary
        self.stride, self.vertex_count = words[5], words[6]
        self.auxiliary_size = auxiliary_size
        self.auxiliary_following_word_in_file = auxiliary_following_word_in_file


class ShapeMaterial(object):
    def __init__(self, offset, words, scales, batches):
        self.offset, self.words, self.scales = offset, words, scales
        self.texture_cache, self.texture_id = words[:2]
        self.batches = batches


class Shape(object):
    def __init__(self, ident, offset, tag, materials):
        self.id, self.offset, self.tag = ident, offset, tag
        self.materials = materials


def parse_shapes(blob, section_offset):
    """Read section 2's shape index and its material/draw records.

    Static consumer: ULAS-42095 PSP BOOT.BIN, PRX-relative 0x3ce0c
    (ID lookup), 0x3ce70/0x3cc4c (texture binding), 0x3c75c (draw walk),
    and 0x1c20c/0x1c6a8 (submission). The index points relative to +16;
    material and draw arrays are relative to the shape, while vertex and
    auxiliary pointers are relative to each draw record. All 2,610 shapes
    and 3,606 draw records in 858 APT arenas satisfy these bounds. This is
    a read-only layout: tag, cache, and unknown draw words are preserved,
    not synthesized. Movie identity is separate (six Demo_Results headers
    fail the normal APT movie signature check).
    """
    n = len(blob)
    def bounded(at, size, what):
        if at < 0 or size < 0 or at > n or size > n - at:
            raise ValueError("arena %s leaves the %d-byte file" % (what, n))
    def words(at, count, what):
        bounded(at, count * 4, what)
        return struct.unpack_from("<%dI" % count, blob, at)
    count, pointer = words(section_offset, 2, "shape index head")
    table = HEAD + pointer
    if not count:
        return []
    bounded(table, count * 8, "shape index")
    shapes = []
    for i in range(count):
        ident, pointer = words(table + i * 8, 2, "shape index entry")
        at = HEAD + pointer
        tag, materials, rel = words(at, 3, "shape head")
        bounded(at + rel, materials * 24, "shape material array")
        material_rows = []
        for j in range(materials):
            m = at + rel + j * 24
            mw = words(m, 6, "shape material")
            scales = struct.unpack_from("<2f", blob, m + 8)
            batch_at, batches = at + mw[4], mw[5]
            bounded(batch_at, batches * 56, "shape draw array")
            draw_rows = []
            for k in range(batches):
                p = batch_at + k * 56
                bw = words(p, 14, "shape draw record")
                vertices = p + bw[0]
                if bw[6] and vertices < p + 56:
                    raise ValueError("arena vertices overlap their draw record")
                bounded(vertices, bw[5] * bw[6], "shape vertices")
                auxiliary = p + bw[2] if bw[2] else None
                auxiliary_size = 0
                following_word = False
                if auxiliary is not None:
                    if auxiliary < p + 56:
                        raise ValueError("arena auxiliary stream overlaps its draw record")
                    # The bitmap has one bit per vertex, with at least one
                    # initial word read. A consumer may prefetch a following
                    # word, but 468 retail records end at the serialized bits.
                    # Requiring a file sentinel would reject those records.
                    auxiliary_size = max(1, (bw[6] + 31) // 32) * 4
                    bounded(auxiliary, auxiliary_size, "shape auxiliary stream")
                    following_word = auxiliary + auxiliary_size + 4 <= n
                draw_rows.append(ShapeBatch(p, bw, vertices, auxiliary,
                                            auxiliary_size, following_word))
            material_rows.append(ShapeMaterial(m, mw, scales, draw_rows))
        shapes.append(Shape(ident, at, tag, material_rows))
    return shapes


class Arena(object):
    def __init__(self, kind, name, words, sections, constants, const_head,
                 strings_span, length):
        self.kind = kind                # "apt" | "font"
        self.name = name
        self.words = words
        self.sections = sections
        self.constants = constants
        self.const_head = const_head    # (a, count, header size) or None
        self.strings_span = strings_span
        self.length = length
        self.font = None                # `bitmapfont.Font` of a font arena
        self.font_error = ""
        self.shapes = []
        self.textures = []
        self.needed = 0                 # where its last picture ends
        self.blob = b""

    @property
    def cut_short(self):
        """`(bytes it should hold at least, bytes held)` of a cut file, or None."""
        return (self.needed, self.length) \
            if self.needed > self.length else None


SECTION_LABELS = ("APT movie data", "APT constant file", "shape index head",
                  "shape and texture payloads")


def parse_arena(blob):
    blob = bytes(blob)
    n = len(blob)
    if blob[:4] != MAGIC:
        raise ValueError("not a Neko arena: the file begins %s"
                         % blob[:4].hex(" "))
    if n < TABLE:
        raise ValueError("an arena head and name are 144 bytes; the file is "
                         "%d" % n)
    words = struct.unpack_from("<3I", blob, 4)
    name = blob[HEAD:HEAD + NAME].split(b"\0", 1)[0].decode("latin-1")
    offs = struct.unpack_from("<4I", blob, TABLE) if n >= TABLE + 16 else ()
    is_apt = (len(offs) == 4 and offs[0] == TABLE
              and blob[HEAD + offs[0]:HEAD + offs[0] + 9] == APT_DATA)
    if not is_apt:
        arena = Arena("font", name, words, [], [], None, None, n)
        # The font body, read since 2026-11-15 by `codecs.bitmapfont`
        # (`parse_neko_font`); one that does not read is still a font arena
        # and says why in its validation.
        from . import bitmapfont
        try:
            arena.font = bitmapfont.parse_neko_font(blob)
        except bitmapfont.REFUSED as exc:
            arena.font, arena.font_error = None, str(exc)
        return arena
    starts = [HEAD + o for o in offs] + [n]
    if not all(starts[i] <= starts[i + 1] for i in range(4)):
        raise ValueError("the arena's section offsets do not ascend inside "
                         "the file: %s" % [hex(o) for o in offs])
    sections = [Section(i, SECTION_LABELS[i], starts[i],
                        starts[i + 1] - starts[i]) for i in range(4)]
    cs = sections[1].offset
    if blob[cs:cs + 17] != APT_CONST:
        raise ValueError("section 1 at %d does not begin 'Apt constant file'"
                         % cs)
    a, count, hsize = struct.unpack_from("<3I", blob, cs + 20)
    if cs + CONST_HEAD + 8 * count > n:
        raise ValueError("%d constants of 8 bytes run past the %d-byte file"
                         % (count, n))
    consts = []
    lo, hi = n, 0
    for i in range(count):
        kind, value = struct.unpack_from("<II", blob, cs + CONST_HEAD + 8 * i)
        text = None
        if kind == 1:
            at = cs + value
            end = blob.find(b"\0", at)
            if not 0 <= at < n or end < 0:
                raise ValueError("constant %d's string offset %d leaves the "
                                 "file" % (i, value))
            text = blob[at:end].decode("latin-1")
            lo, hi = min(lo, at), max(hi, end + 1)
        consts.append(Constant(i, kind, value, text))
    span = (lo, hi - lo) if hi > lo else None
    arena = Arena("apt", name, words, sections, consts, (a, count, hsize),
                  span, n)
    arena.textures, arena.needed = parse_textures(blob, sections[3].offset)
    try:
        arena.shapes = parse_shapes(blob, sections[2].offset)
    except ValueError:
        if arena.needed <= n:           # else the file is cut before them
            raise
    arena.blob = blob
    return arena


@register
class ArenaCodec(Codec):
    name = "arena"
    title = "Criterion arena (Neko): EA APT front-end screen or font"
    ext = (".arena",)
    magic = MAGIC
    platform = "psp"
    needs_whole_file = True
    claims = CLAIMS

    def parse(self, blob, ctx=None):
        return parse_arena(blob)

    def validate(self, obj, ctx=None):
        c = Checker(self.name)
        c.warn(obj.words == (1, 0, 0), "HEAD_WORDS",
               "head words %s; 876 of 876 corpus files have (1, 0, 0)"
               % (obj.words,), "arena.head")
        if obj.kind == "apt":
            c.warn(obj.const_head[2] == CONST_HEAD, "CONST_HEAD",
                   "constant-file header size %d; 32 on every corpus file"
                   % obj.const_head[2], "arena.const")
            c.count("constants", len(obj.constants))
            c.count("shapes", len(obj.shapes))
            c.count("textures", len(obj.textures))
            c.error(obj.cut_short is None, "CUT_SHORT",
                    "the pictures need %d bytes and the file has %d"
                    % (obj.cut_short or (0, 0)), "arena.textures")
            c.count("strings", sum(1 for k in obj.constants if k.kind == 1))
            other = sorted(set(k.kind for k in obj.constants) - {1, 4})
            c.warn(not other, "CONST_TYPE",
                   "constant types %s are not 1 or 4" % other, "arena.const")
            c.note("MOVIE_UNDECODED", "how the screen moves is not read; its "
                   "pictures and its words are", "arena.sections")
        elif obj.font is not None:
            c.note("FONT", "a font arena: %d glyphs on a %d x %d atlas, read "
                   "by codecs.bitmapfont (parse_neko_font)"
                   % (len(obj.font.glyphs), obj.font.texture[1],
                      obj.font.texture[2]), "arena.head")
        else:
            c.note("FONT_UNDECODED", "a font arena whose body does not read "
                   "as the layout decoded on the held ones: %s"
                   % obj.font_error, "arena.head")
        return c.done()

    def spans(self, obj, blob, ctx=None):
        led = spans_mod.SpanLedger(len(blob), self.name)
        led.own(0, TABLE, "arena/head", grade=provenance.OBS,
                claim="arena.head")
        if obj.kind != "apt":
            return led.seal()
        led.own(TABLE, 16, "arena/sections", grade=provenance.OBS,
                claim="arena.sections")
        s0, s1 = obj.sections[0], obj.sections[1]
        if s0.size:
            led.carry(s0.offset, s0.size, "arena/apt-movie",
                      reason=spans_mod.NOT_MODELLED,
                      detail="APT movie data; a member")
        cend = s1.offset + CONST_HEAD + 8 * len(obj.constants)
        led.own(s1.offset, cend - s1.offset, "arena/apt-constants",
                grade=provenance.INF, claim="arena.const")
        if obj.strings_span and obj.strings_span[0] >= cend:
            led.own(obj.strings_span[0], obj.strings_span[1],
                    "arena/apt-strings", grade=provenance.INF,
                    claim="arena.const")
        for t in obj.textures:
            if t.end <= len(blob):
                led.own(t.offset, t.end - t.offset,
                        "arena/texture[%d]" % t.id, grade=provenance.OBS,
                        claim="arena.textures")
        return led.seal()

    def outline(self, obj, ctx=None):
        root = OutlineNode(
            "Neko arena (%s)" % ("APT screen" if obj.kind == "apt" else
                                 "font"),
            kind=outline.CONTAINER, offset=0, size=obj.length,
            grade=provenance.OBS, claim="arena.head", detail=obj.name,
            fields=[("name", obj.name), ("kind", obj.kind),
                    ("head words", "%d, %d, %d" % obj.words)], obj=obj)
        root.add(OutlineNode("head", kind=outline.LEAF, offset=0, size=TABLE,
                             grade=provenance.OBS, claim="arena.head"))
        if obj.kind != "apt":
            root.add(OutlineNode("font body", kind=outline.LEAF,
                                 offset=TABLE, size=obj.length - TABLE,
                                 grade=provenance.UNK,
                                 detail="float metrics; not decoded"))
            return root
        for s in obj.sections:
            node = OutlineNode(s.label, kind=outline.FILE, offset=s.offset,
                               size=s.size, grade=provenance.OBS,
                               claim="arena.sections",
                               fields=[("index", s.index)], obj=s)
            if s.index == 1:
                a, count, hs = obj.const_head
                node.fields.update({"word a (unmeasured)": a,
                                    "constants": count,
                                    "header size": hs})
                for k in obj.constants[:300]:
                    node.add(OutlineNode(
                        "#%d %s" % (k.index, "string" if k.kind == 1 else
                                    "type %d" % k.kind),
                        kind=outline.LEAF, grade=provenance.INF,
                        claim="arena.const",
                        detail=k.text if k.text is not None else
                        "%d (0x%08X)" % (k.value, k.value)))
            if s.index == 3:
                for t in obj.textures:
                    node.add(OutlineNode(
                        t.label, kind=outline.LEAF, offset=t.offset,
                        size=t.end - t.offset, grade=provenance.OBS,
                        claim="arena.textures",
                        detail="%s, %d x %d, %d-bit" % (
                            t.name, t.width, t.height, t.depth), obj=t))
            root.add(node)
        return root

    def members(self, obj, ctx=None):
        keys = ("apt-movie", "apt-constants", "table", "tail")
        return [locator_mod.Member(keys[s.index], label=s.label,
                                   kind=outline.FILE, opens=s.size > 0,
                                   size=s.size, extent=(s.offset, s.size)
                                   if s.size else None, obj=s)
                for s in obj.sections]

    def previews(self, obj, ctx=None):
        if obj.kind != "apt":
            if obj.font is None:
                return {}
            from . import bitmapfont
            _t, w, h, depth, _p, _q = obj.font.texture
            return {preview.IMAGE: [preview.ImageTrack(
                "atlas", width=w, height=h,
                rgba=bitmapfont.neko_rgba(obj.font),
                note="%d-bit, PSP-swizzled, through its RGBA palette" % depth,
                obj=obj)]}
        from . import plaintext
        found = {}
        if obj.textures:
            found[preview.IMAGE] = [preview.ImageTrack(
                t.label, width=t.width, height=t.height,
                rgba=(lambda t=t: texture_rgba(obj.blob, t))
                if t.end <= obj.length else None,
                note="" if t.end <= obj.length else
                "the file ends before this picture does", obj=t)
                for t in obj.textures]
        lines = ["%5d  %s" % (k.index, k.text if k.text is not None else
                              "type %d: %d" % (k.kind, k.value))
                 for k in obj.constants]
        if lines:
            found[TEXT] = [plaintext.TextTrack(
                "APT constants", text="\n".join(lines), encoding="latin-1",
                lines=len(lines), obj=obj)]
        return found
