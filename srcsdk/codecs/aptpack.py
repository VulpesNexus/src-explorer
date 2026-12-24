"""
srcsdk.codecs.aptpack — Criterion's front-end pack (magic `@y0&`): named APT
movies, each with the textures it draws.

Burnout Revenge and Burnout Dominator keep their front end in `FE/*.BIN`
(`FEMAIN`, `CAFE`, `INGAME*`, Revenge's `LOADSC<n>` loading screens). Every one
of those 1,050 corpus files is this container (census 2026-10-23: 646 PS2, 194
Xbox, 210 Xbox 360; 10,153 members).

**Container.** Little-endian on PS2 and Xbox; every field byte-reversed on
Xbox 360, the magic included:

    +0x00  8 bytes  40 79 30 26 37 e5 92 95   (95 92 e5 37 26 30 79 40 on X360)
    +0x08  u32      member count
    +0x0C  u32      table offset: 0x40 on PS2, 0x80 on Xbox, 0x1000 on X360
                    (1,050 of 1,050); the bytes from +0x10 to it are zero
    table  u32[count]  pointers to the member records, which follow it
    record { u32 name offset, u32 data offset }
    names  NUL-terminated ASCII
    data   each member at its data offset, aligned; a member runs to the next
           member's data offset (ascending on 1,050 of 1,050) or to the end

Member names are unique in 1,031 files; 19 repeat one name for two members of
equal size (Revenge `INGAMEGP`/`INGAMESP` `b4revengemeter`, Xbox 360
`InGameCR` `popuptextures`). Both are listed, keyed `#<index>`.

**Member** (offsets relative to the member's start), measured on 10,153 of
10,153 members:

    +0x00  u32  0
    +0x04  u32  texture count
    +0x08  u32  texture table offset (u32[count] record offsets)
    +0x0C  u32  APT data offset   -> "Apt Data:<version>\\x1a"
    +0x10  u32  APT constants offset -> "Apt constant file\\x1a\\0\\0"
    +0x14  u32  offset of a table this reader does not interpret (unmeasured;
                the member orders the regions APT data, constants, this
                table, texture table, textures on 10,153 of 10,153)
    +0x18  u32  0, +0x1C u32 0

The APT data and constants are Electronic Arts' APT (a Flash-derived UI
runtime) in the layout the community describes for EA's SAGE games (the
OpenSAGE project's `AptFile` reader is the public description); what is read
here is checked against every corpus member rather than taken from it:

* constants: the 20-byte magic, the movie's offset in the APT data, an item
  count, the item array's offset (32 on all), then 8-byte items {type, value};
  type 1 is a string whose value is its offset in the constants (every type-1
  item on 10,153 members lands on a NUL-terminated string). Types 3-8 are
  carried with their counts; their meaning is **unmeasured** here.
* movie: a character of type 9 opening `{type, 0x09876543}` at the stated
  offset (10,153 of 10,153), then frames (count, pointer), a pointer,
  characters (count, pointer), screen width and height, milliseconds per frame,
  imports (count, pointer), exports (count, pointer). Character slot 0 is the
  movie itself on all; null slots equal the import count on all (25,803);
  every non-null slot opens with the signature. An Image character (type 7)
  names a texture by number, 1-based into the member's texture table (18,339
  of 18,351; the 12 others name a number beyond the table and are reported).
  Exports are {name pointer, character id} and name the textures
  (`Image14_01.tif`), which is how textures get their labels here.

**Textures** are per platform and decoded per record: PS2 records are
Criterion's raster record (the one `codecs.txd` reads; 4- and 8-bit indexed
and tightly packed RGB24 decode through `txd.ps2_rgba`, 32-bit direct through
`model.pixels`); Xbox
records are D3D texture resources and Xbox 360 records carry a GPU fetch
constant, both read by `model.gen23raster` (by `model.consoletexture`, now a
re-export of it, until the 2026-10-24 merge). Every image previews and
exports as PNG through the ordinary image path.

Measured 2026-10-23 over the census population (1,050 files): see
`tests/test_aptpack.py` for the counts it holds the corpus to.

S57 Q23 [HeartWorthBreaking, Revenge front-end code + RT (game),
2026-10-25] describes an in-place relocation walk: Push and ConstantPool
operands and Push item-list entries become absolute pointers; function name
and parameter pointers are relocated; Jump and If stay relative. There is
no relocation table. Their insertion of records into the constant file
softlocked the front end. Their unknown location enum loaded
`undefined.swf` and left the event screen without its key handler. The
loader address remains unknown. These are the author's claims, not a SRC
decode. Search space for an Apt writer: this module's two codecs,
`srcsdk/model/consoletexture.py`, and `srcsdk/tools/` (2026-10-25). None
exposes a constant-record insertion; this remains read-only.

Read-only. Stdlib-only.
"""
import collections
import struct

from .base import Codec, register
from ..bin.binio import BinaryError
from ..core import locator as locator_mod
from ..core import outline, preview, provenance
from ..core import spans as spans_mod
from ..core.outline import OutlineNode
from ..validate.framework import Checker

MAGIC = b"\x40\x79\x30\x26\x37\xe5\x92\x95"
MAGIC_BE = MAGIC[::-1]
APT_MAGIC = b"Apt Data:"
CONST_MAGIC = b"Apt constant file\x1a\x00\x00"
SIGNATURE = 0x09876543
MEMBER_HEADER = 32
MAX_NAME = 256

#: Character types as the community's APT readers name them. Only 9 (movie)
#: and 7 (image) are interpreted here; the others are counted.
CHARACTER_TYPES = {1: "shape", 2: "text", 3: "font", 4: "button",
                   5: "sprite", 6: "sound", 7: "image", 8: "morph",
                   9: "movie", 10: "static text", 11: "none", 12: "video"}

PS2, XBOX, X360, UNKNOWN = "ps2", "xbox", "x360", "unknown"
FAMILY_LABEL = {PS2: "PS2 raster record", XBOX: "Xbox D3D texture",
                X360: "Xbox 360 tiled texture", UNKNOWN: "unrecognized"}
TABLE_FAMILY = {0x40: PS2, 0x80: XBOX, 0x1000: X360}

CLAIMS = (
    provenance.Claim(
        "apt.container",
        "`@y0&` pack: 8-byte magic (byte-reversed on Xbox 360), member count, "
        "table offset; a table of pointers to {name offset, data offset} "
        "records; members at ascending, aligned data offsets.",
        provenance.OBS, ("Revenge", "Dominator"),
        "Census population 2026-10-23: 1,050 of 1,050 files parse; table "
        "offsets 0x40/0x80/0x1000 by platform; data offsets ascend.",
        "python -m unittest srcsdk.tests.test_aptpack",
        witnesses=(provenance.REVERSED,)),
    provenance.Claim(
        "apt.member",
        "A member opens with 8 words: 0, texture count, texture table, APT "
        "data, APT constants, an uninterpreted table, 0, 0.",
        provenance.OBS, ("Revenge", "Dominator"),
        "10,153 of 10,153 members: 'Apt Data:' and 'Apt constant file' sit "
        "at the stated offsets and the regions are in the stated order.",
        "python -m unittest srcsdk.tests.test_aptpack",
        witnesses=(provenance.REVERSED,)),
    provenance.Claim(
        "apt.movie",
        "EA APT data and constants: constant items {type, value} with type 1 "
        "a string offset; a type-9 movie character with screen size, frames, "
        "characters, imports and exports; type-7 image characters naming "
        "textures by 1-based number.",
        provenance.INF, ("Revenge", "Dominator"),
        "10,153 of 10,153 movies carry the 0x09876543 signature at the "
        "offset the constants state; 18,339 of 18,351 image characters name "
        "a texture inside the table; 500,378 of 500,378 exports resolve.",
        "python -m unittest srcsdk.tests.test_aptpack",
        witnesses=(provenance.COMMUNITY, provenance.REVERSED)),
    provenance.Claim(
        "apt.texture",
        "Texture records: PS2 Criterion raster records, Xbox D3D texture "
        "resources, Xbox 360 records with a GPU fetch constant and tiled "
        "texels.",
        provenance.INF, ("Revenge", "Dominator"),
        "Every record's declared size fits its extent (PS2 10,449, Xbox "
        "2,968, Xbox 360 4,942); the same loading screen decodes to the "
        "same picture from the PS2 and Xbox copies.",
        "python -m unittest srcsdk.tests.test_aptpack",
        witnesses=(provenance.REVERSED,)),
)


class AptRefused(ValueError):
    """Bytes this module will not read, with the reason as a sentence."""


class AptEntry(object):
    __slots__ = ("index", "name", "name_offset", "offset", "size",
                 "record_offset", "movie", "error")

    def __init__(self, index, name, name_offset, offset, record_offset):
        self.index = index
        self.name = name
        self.name_offset = name_offset
        self.offset = offset
        self.size = 0
        self.record_offset = record_offset
        self.movie = None
        self.error = ""

    def __repr__(self):
        return "AptEntry(%r @0x%x +%d)" % (self.name, self.offset, self.size)


class AptTexture(object):
    __slots__ = ("number", "offset", "size", "family", "width", "height",
                 "format", "record_name", "names", "note")

    def __init__(self, number, offset, size, family):
        self.number = number            # 1-based, as image characters name it
        self.offset = offset            # absolute in the blob
        self.size = size
        self.family = family
        self.width = self.height = 0
        self.format = ""
        self.record_name = ""
        self.names = ()                 # export names of the images using it
        self.note = ""

    @property
    def label(self):
        return self.names[0] if self.names else "texture %d" % self.number

    def __repr__(self):
        return "AptTexture(%d %s %dx%d)" % (self.number, self.family,
                                            self.width, self.height)


class AptMovie(object):
    """One member: its header, APT movie summary, constants and textures."""

    def __init__(self, base, size, endian):
        self.base = base
        self.size = size
        self.endian = endian
        self.words = ()
        self.version = ""
        self.const_items = 0
        self.const_types = collections.Counter()
        self.strings = []
        self.movie_offset = 0
        self.frames = self.characters = 0
        self.width = self.height = self.ms_per_frame = 0
        self.imports = 0
        self.exports = []               # [(name, character id)]
        self.character_types = collections.Counter()
        self.bad_characters = 0
        self.images = []                # [(character id, texture number)]
        self.textures = []

    @property
    def texture_count(self):
        return self.words[1]

    def region(self, i):
        return self.base + self.words[i]

    def images_out_of_range(self):
        return [(c, t) for c, t in self.images
                if not 1 <= t <= len(self.textures)]


# --------------------------------------------------------------- helpers ----
def byte_order(blob):
    head = bytes(blob[:8])
    if head == MAGIC:
        return "<"
    if head == MAGIC_BE:
        return ">"
    return None


def _cstring(blob, offset, limit, what):
    if not 0 <= offset < limit:
        raise AptRefused("%s at 0x%x lies outside 0..0x%x"
                         % (what, offset, limit))
    end = blob.find(b"\0", offset, min(limit, offset + MAX_NAME))
    if end < 0:
        raise AptRefused("%s at 0x%x has no NUL within %d bytes"
                         % (what, offset, MAX_NAME))
    return blob[offset:end].decode("latin-1")


def _family(blob, offset, endian):
    if endian == ">":
        return X360
    if offset + 8 > len(blob):
        return UNKNOWN
    w0, w1 = struct.unpack_from("<II", blob, offset)
    if w0 == 0x00040001 and w1 == 0x80:
        return XBOX
    if w0 == 0:
        return PS2
    return UNKNOWN


def _describe_texture(blob, tex, endian):
    """Fill width/height/format from the record without decoding pixels."""
    from ..model import gen23raster as ct
    try:
        if tex.family == PS2:
            from . import txd
            r = txd.ps2_raster(blob, tex.offset)
            tex.width, tex.height = r.width, r.height
            tex.format = "%d-bit" % r.depth
            tex.record_name = r.name
        elif tex.family == XBOX:
            r = ct.xbox_record(blob, tex.offset, tex.size)
            tex.width, tex.height = r["width"], r["height"]
            tex.format = r["label"] or "code 0x%02x" % r["code"]
            tex.record_name = r["name"]
        elif tex.family == X360:
            r = ct.x360_record(blob, tex.offset, tex.size)
            tex.width, tex.height = r["width"], r["height"]
            tex.format = r["label"] or "format 0x%02x" % r["format"]
            tex.record_name = r["name"]
        else:
            tex.note = "the record matches no known texture family"
    except (ValueError, struct.error, BinaryError) as exc:
        tex.note = str(exc)


def decode_texture(blob, tex):
    """`(rgba, width, height)` of one texture, or raise ValueError."""
    from ..model import gen23raster as ct
    from ..model import pixels as pixels_mod
    if tex.family == PS2:
        from . import txd
        r = txd.ps2_raster(blob, tex.offset)
        if r.depth == 24:
            # Use the shared strict no-CLUT, packed-row contract and keep
            # the read inside this texture rather than an adjacent member.
            if tex.size <= 0:
                raise AptRefused("RGB24 requires a nonempty texture extent")
            try:
                return txd.ps2_rgba(blob, tex.offset, extent=tex.size)
            except txd.RasterRefused as exc:
                raise AptRefused(str(exc)) from exc
        if r.depth == 32:
            if r.pixels <= 0xA8 or r.pixels + r.width * r.height * 4 > tex.size:
                raise AptRefused("32-bit record states pixels at +%d; they do "
                                 "not fit its %d bytes" % (r.pixels, tex.size))
            return (pixels_mod.direct_rgba(blob, tex.offset + r.pixels,
                                           r.width, r.height),
                    r.width, r.height)
        rgba, w, h = txd.ps2_rgba(blob, tex.offset)
        return rgba, w, h
    if tex.family == XBOX:
        rgba, w, h, _label = ct.xbox_rgba(blob, tex.offset, tex.size)
        return rgba, w, h
    if tex.family == X360:
        rgba, w, h, _label = ct.x360_rgba(blob, tex.offset, tex.size)
        return rgba, w, h
    raise AptRefused("texture %d matches no known texture family" % tex.number)


def parse_movie(blob, base, end, endian):
    """One member, `[base, end)` of `blob`, or raise `AptRefused`."""
    size = end - base
    if size < MEMBER_HEADER:
        raise AptRefused("a member is at least %d bytes; this one is %d"
                         % (MEMBER_HEADER, size))
    m = AptMovie(base, size, endian)
    U = lambda o: struct.unpack_from(endian + "I", blob, o)[0]
    m.words = struct.unpack_from(endian + "8I", blob, base)
    zero, ntex, textab, apt, const, table5 = m.words[:6]
    for label, off in (("texture table", textab), ("APT data", apt),
                       ("APT constants", const), ("uninterpreted table",
                                                  table5)):
        if not MEMBER_HEADER <= off <= size:
            raise AptRefused("the member header puts the %s at +0x%x, outside "
                             "its %d bytes" % (label, off, size))
    if textab + 4 * ntex > size:
        raise AptRefused("%d texture offsets from +0x%x run past the member"
                         % (ntex, textab))
    A, C = base + apt, base + const
    if blob[A:A + len(APT_MAGIC)] != APT_MAGIC:
        raise AptRefused("no 'Apt Data:' at the stated +0x%x (found %s)"
                         % (apt, blob[A:A + 9].hex(" ")))
    stop = blob.find(b"\x1a", A, A + 16)
    m.version = blob[A + len(APT_MAGIC):stop].decode("latin-1") \
        if stop > 0 else "?"
    if blob[C:C + len(CONST_MAGIC)] != CONST_MAGIC:
        raise AptRefused("no 'Apt constant file' at the stated +0x%x" % const)
    m.movie_offset, m.const_items, items = struct.unpack_from(
        endian + "3I", blob, C + 20)
    if C + items + 8 * m.const_items > end:
        raise AptRefused("%d constant items from +0x%x run past the member"
                         % (m.const_items, items))
    pool_end = base + table5
    for i in range(m.const_items):
        t, v = struct.unpack_from(endian + "II", blob, C + items + 8 * i)
        m.const_types[t] += 1
        if t == 1:
            s = C + v
            stop = blob.find(b"\0", s, pool_end) if C <= s < pool_end else -1
            m.strings.append(blob[s:stop].decode("latin-1")
                             if stop >= 0 else None)
    M = A + m.movie_offset
    if not A <= M <= C - 60:
        raise AptRefused("the constants put the movie at +0x%x of the APT "
                         "data, outside it" % m.movie_offset)
    f = struct.unpack_from(endian + "15I", blob, M)
    if f[0] != 9 or f[1] != SIGNATURE:
        raise AptRefused("no movie character (type 9, signature 0x09876543) "
                         "at +0x%x; found type %d, 0x%08x"
                         % (m.movie_offset, f[0], f[1]))
    (m.frames, _fp, _p, m.characters, chptr, m.width, m.height,
     m.ms_per_frame, m.imports, _ip, nexp, expp, _n) = f[2:]
    if A + chptr + 4 * m.characters > C or A + expp + 8 * nexp > C:
        raise AptRefused("the movie's character or export table runs past "
                         "the APT data")
    for i in range(m.characters):
        cp = U(A + chptr + 4 * i)
        if not cp:
            continue
        if A + cp + 12 > C:
            m.bad_characters += 1
            continue
        t, s = struct.unpack_from(endian + "II", blob, A + cp)
        if s != SIGNATURE:
            m.bad_characters += 1
            continue
        m.character_types[t] += 1
        if t == 7:
            m.images.append((i, U(A + cp + 8)))
    for i in range(nexp):
        np_, cid = struct.unpack_from(endian + "II", blob, A + expp + 8 * i)
        try:
            name = _cstring(blob, A + np_, C, "export name")
        except AptRefused:
            name = None
        m.exports.append((name, cid))
    # textures
    offs = list(struct.unpack_from(endian + "%dI" % ntex, blob,
                                   base + textab)) if ntex else []
    ordered = sorted(offs)
    ends = dict(zip(ordered, ordered[1:] + [size]))
    by_char = collections.defaultdict(list)
    for name, cid in m.exports:
        if name is not None:
            by_char[cid].append(name)
    names_of = collections.defaultdict(list)
    for cid, number in m.images:
        for name in by_char.get(cid, ()):
            if name not in names_of[number]:
                names_of[number].append(name)
    for i, off in enumerate(offs):
        if not textab + 4 * ntex <= off < size:
            raise AptRefused("texture %d's record at +0x%x is outside the "
                             "member" % (i + 1, off))
        tex = AptTexture(i + 1, base + off, ends[off] - off,
                         _family(blob, base + off, endian))
        tex.names = tuple(names_of.get(i + 1, ()))
        _describe_texture(blob, tex, endian)
        m.textures.append(tex)
    return m


class AptPack(object):
    def __init__(self, endian, count, table, entries, length, head_zero,
                 blob=b""):
        self.blob = blob
        self.endian = endian
        self.count = count
        self.table = table
        self.entries = entries
        self.length = length
        self.head_zero = head_zero

    @property
    def family(self):
        return TABLE_FAMILY.get(self.table, UNKNOWN) if self.endian == "<" \
            else X360

    def textures(self):
        for e in self.entries:
            if e.movie is not None:
                for t in e.movie.textures:
                    yield e, t

    def __repr__(self):
        return "AptPack(%s, %d members)" % (self.family, len(self.entries))


def parse_pack(blob):
    """`AptPack`, or raise `AptRefused` with a sentence."""
    blob = bytes(blob)
    e = byte_order(blob)
    if e is None:
        raise AptRefused("not a front-end APT pack: the file begins %s, not "
                         "40 79 30 26 37 e5 92 95 or its reverse"
                         % blob[:8].hex(" "))
    n = len(blob)
    if n < 16:
        raise AptRefused("a pack header is 16 bytes; this file is %d" % n)
    count, table = struct.unpack_from(e + "II", blob, 8)
    if not 16 <= table <= n or table + 4 * count > n:
        raise AptRefused("a table of %d pointers at 0x%x does not fit the "
                         "%d-byte file" % (count, table, n))
    entries = []
    for i in range(count):
        pt = struct.unpack_from(e + "I", blob, table + 4 * i)[0]
        if pt + 8 > n or pt < table:
            raise AptRefused("member %d's record pointer 0x%x is outside the "
                             "file" % (i, pt))
        no, do = struct.unpack_from(e + "II", blob, pt)
        name = _cstring(blob, no, n, "member %d's name" % i)
        if not table + 4 * count <= do < n:
            raise AptRefused("member %d (%r) starts at 0x%x, outside the "
                             "%d-byte file" % (i, name, do, n))
        entries.append(AptEntry(i, name, no, do, pt))
    ordered = sorted(entries, key=lambda x: x.offset)
    for a, b in zip(ordered, ordered[1:] + [None]):
        a.size = (b.offset if b is not None else n) - a.offset
    for x in entries:
        try:
            x.movie = parse_movie(blob, x.offset, x.offset + x.size, e)
        except (AptRefused, struct.error) as exc:
            x.error = str(exc) if isinstance(exc, AptRefused) else \
                "the member's structure runs past its bytes (%s)" % exc
    return AptPack(e, count, table, entries, n, not any(blob[16:table]), blob)


def _sniff_movie(blob):
    """Is `blob` (a standalone member) an APT movie? Returns its byte order."""
    if blob is None or len(blob) < MEMBER_HEADER:
        return None
    for e in ("<", ">"):
        w = struct.unpack_from(e + "8I", blob, 0)
        if w[0] != 0 or w[6] or w[7]:
            continue
        a, c = w[3], w[4]
        if not MEMBER_HEADER <= a < c:
            continue
        if blob[a:a + len(APT_MAGIC)] != APT_MAGIC:
            continue
        if c + len(CONST_MAGIC) <= len(blob) and \
                blob[c:c + len(CONST_MAGIC)] != CONST_MAGIC:
            continue
        return e
    return None


def parse_member_blob(blob):
    blob = bytes(blob)
    e = _sniff_movie(blob)
    if e is None:
        raise AptRefused("not an APT movie member: no 'Apt Data:' at the "
                         "offset its header states in either byte order")
    return MovieBlob(blob, parse_movie(blob, 0, len(blob), e))


class MovieBlob(object):
    def __init__(self, blob, movie):
        self.blob = blob
        self.movie = movie


# ---------------------------------------------------------- presentation ----
def _movie_fields(m):
    types = ", ".join("%s %d" % (CHARACTER_TYPES.get(t, "type %d" % t), c)
                      for t, c in sorted(m.character_types.items()))
    return [("APT version", m.version),
            ("screen", "%d x %d" % (m.width, m.height)),
            ("frames", m.frames),
            ("ms per frame", m.ms_per_frame),
            ("characters", m.characters),
            ("character types", types),
            ("imports", m.imports),
            ("exports", len(m.exports)),
            ("textures", len(m.textures))]


def _movie_nodes(m, parent):
    A = m.region(3)
    C = m.region(4)
    T5 = m.region(5)
    TT = m.region(2)
    parent.add(OutlineNode(
        "member header", kind=outline.LEAF, offset=m.base,
        size=MEMBER_HEADER, claim="apt.member",
        fields=[("texture count", m.words[1]),
                ("texture table", "+0x%x" % m.words[2]),
                ("APT data", "+0x%x" % m.words[3]),
                ("APT constants", "+0x%x" % m.words[4]),
                ("uninterpreted table", "+0x%x" % m.words[5])]))
    node = parent.add(OutlineNode(
        "APT movie", kind=outline.LEAF, offset=A, size=C - A,
        grade=provenance.INF, claim="apt.movie",
        detail="%d x %d, %d frames, %d characters"
               % (m.width, m.height, m.frames, m.characters),
        fields=_movie_fields(m)))
    for name, cid in m.exports[:256]:
        node.add(OutlineNode(name if name is not None else "(unreadable name)",
                             kind=outline.LEAF, grade=provenance.INF,
                             claim="apt.movie", detail="export -> character %d"
                             % cid))
    if len(m.exports) > 256:
        node.add(OutlineNode("... %d more exports" % (len(m.exports) - 256),
                             kind=outline.LEAF, grade=provenance.INF))
    cnode = parent.add(OutlineNode(
        "APT constants", kind=outline.LEAF, offset=C, size=T5 - C,
        grade=provenance.INF, claim="apt.movie",
        detail="%d items, %d strings" % (m.const_items, len(m.strings)),
        fields=[("item types", ", ".join(
            "type %d: %d%s" % (t, c, " (strings)" if t == 1 else
                               " (meaning unmeasured)")
            for t, c in sorted(m.const_types.items())))]))
    for s in m.strings[:128]:
        cnode.add(OutlineNode(s if s is not None else "(string outside pool)",
                              kind=outline.LEAF, grade=provenance.INF,
                              claim="apt.movie", detail="string"))
    if len(m.strings) > 128:
        cnode.add(OutlineNode("... %d more strings" % (len(m.strings) - 128),
                              kind=outline.LEAF, grade=provenance.INF))
    parent.add(OutlineNode(
        "uninterpreted table", kind=outline.RAW, offset=T5, size=TT - T5,
        grade=provenance.UNK, detail="meaning unmeasured; carried"))
    tnode = parent.add(OutlineNode(
        "textures", kind=outline.CONTAINER, offset=TT,
        size=4 * len(m.textures), claim="apt.texture",
        detail="%d" % len(m.textures)))
    for t in m.textures:
        tnode.add(OutlineNode(
            t.label, kind=outline.TEXTURE, offset=t.offset, size=t.size,
            grade=provenance.INF if t.family != UNKNOWN else provenance.UNK,
            claim="apt.texture",
            detail="%d x %d %s" % (t.width, t.height, t.format),
            fields=[("texture number", t.number),
                    ("family", FAMILY_LABEL[t.family]),
                    ("format", t.format), ("width", t.width),
                    ("height", t.height),
                    ("record name", t.record_name),
                    ("exported as", ", ".join(t.names) or "(none)")]
            + ([("note", t.note)] if t.note else []), obj=t))


def _movie_spans(m, led, prefix):
    A, C, T5, TT = m.region(3), m.region(4), m.region(5), m.region(2)
    led.own(m.base, MEMBER_HEADER, prefix + "header", claim="apt.member")
    if C > A:
        led.carry(A, C - A, prefix + "apt-data", reason=spans_mod.NOT_MODELLED,
                  detail="APT movie: header, characters and exports read; "
                         "frames, shapes and bytecode carried")
    head = 32 + 8 * m.const_items
    led.own(C, min(head, T5 - C), prefix + "constants",
            grade=provenance.INF, claim="apt.movie")
    if T5 - C > head:
        led.carry(C + head, T5 - C - head, prefix + "constant-pool",
                  reason=spans_mod.NOT_MODELLED,
                  detail="string pool, read through the item table")
    if TT > T5:
        led.carry(T5, TT - T5, prefix + "uninterpreted-table",
                  reason=spans_mod.UNKNOWN, detail="meaning unmeasured")
    if m.textures:
        led.own(TT, 4 * len(m.textures), prefix + "texture-table",
                claim="apt.member")
    for t in m.textures:
        if t.family == UNKNOWN:
            led.carry(t.offset, t.size, prefix + "texture/%d" % t.number,
                      reason=spans_mod.UNKNOWN)
        else:
            led.own(t.offset, t.size, prefix + "texture/%d" % t.number,
                    grade=provenance.INF, claim="apt.texture")


def _texture_tracks(blob, pairs):
    tracks = []
    for prefix, t in pairs:
        try:
            rgba, w, h = decode_texture(blob, t)
            note = ""
        except (ValueError, struct.error, BinaryError) as exc:
            rgba, w, h, note = None, t.width, t.height, str(exc)
        tracks.append(preview.ImageTrack(prefix + t.label, width=w, height=h,
                                         rgba=rgba, note=note, obj=t))
    return tracks


def _validate_movie(c, m, where):
    c.error(not m.bad_characters, "CHARACTER_SIGNATURE",
            "%d character slots lack the 0x09876543 signature"
            % m.bad_characters, "apt.movie", where)
    out = m.images_out_of_range()
    c.warn(not out, "IMAGE_TEXTURE",
           "%d image characters name a texture number beyond the %d-entry "
           "table (character, number): %s" % (len(out), len(m.textures),
                                              out[:5]), "apt.movie", where)
    missing = sum(1 for s in m.strings if s is None)
    c.error(not missing, "CONST_STRING",
            "%d string constants point outside the pool" % missing,
            "apt.movie", where)
    unknown = [t.number for t in m.textures if t.family == UNKNOWN]
    c.error(not unknown, "TEXTURE_FAMILY",
            "textures %s match no known record family" % unknown[:10],
            "apt.texture", where)
    noted = [(t.number, t.note) for t in m.textures if t.note]
    c.warn(not noted, "TEXTURE_RECORD", "texture records the reader "
           "refused: %s" % noted[:3], "apt.texture", where)
    c.count("textures", len(m.textures))
    c.count("characters", m.characters)


@register
class AptPackCodec(Codec):
    name = "aptpack"
    ext = ()
    weak_ext = (".bin",)
    magic = MAGIC
    platform = "any"
    title = "Front-end APT pack (@y0&)"
    needs_whole_file = True
    claims = CLAIMS

    def match_magic(self, blob):
        return blob is not None and byte_order(blob) is not None

    def sniff(self, blob):
        return self.match_magic(blob)

    def parse(self, blob, ctx=None):
        return parse_pack(blob)

    def validate(self, obj, ctx=None):
        c = Checker("aptpack")
        c.warn(obj.head_zero, "HEADER_PAD", "bytes 0x10..0x%x are not zero"
               % obj.table, "apt.container")
        c.warn(obj.table in TABLE_FAMILY, "TABLE_OFFSET",
               "table offset 0x%x is not 0x40, 0x80 or 0x1000" % obj.table,
               "apt.container")
        names = [x.name for x in obj.entries]
        # A fact about 19 corpus files (`b4revengemeter` twice in Revenge's
        # INGAMEGP/INGAMESP, `popuptextures` twice in its Xbox 360 InGameCR),
        # not a defect: both copies are listed and keyed by index.
        c.warn(len(set(names)) == len(names), "DUPLICATE_NAME",
               "%d member names repeat; those members are keyed '#<index>'"
               % (len(names) - len(set(names))), "apt.container")
        for x in obj.entries:
            where = x.name
            if x.error:
                c.error(False, "MEMBER", x.error, "apt.member", where)
                continue
            _validate_movie(c, x.movie, where)
        c.count("members", len(obj.entries))
        return c.done()

    def spans(self, obj, blob, ctx=None):
        led = spans_mod.SpanLedger(len(blob), self.name)
        led.own(0, 16, "apt/header", claim="apt.container")
        led.own(obj.table, 4 * obj.count, "apt/table", claim="apt.container")
        seen = set()
        for x in obj.entries:
            led.own(x.record_offset, 8, "apt/record/%d" % x.index,
                    claim="apt.container")
            if x.name_offset not in seen:
                seen.add(x.name_offset)
                led.own(x.name_offset, len(x.name) + 1,
                        "apt/name/%d" % x.index, claim="apt.container")
            if x.movie is None:
                led.carry(x.offset, x.size, "apt/member/%d" % x.index,
                          reason=spans_mod.UNKNOWN, detail=x.error)
            else:
                _movie_spans(x.movie, led, "apt/member/%d/" % x.index)
        return led.seal(reason=spans_mod.PADDING, owner="apt/(padding)")

    def outline(self, obj, ctx=None):
        root = OutlineNode(
            "Front-end APT pack", kind=outline.CONTAINER, offset=0,
            size=obj.length, claim="apt.container",
            detail="%d members, %s" % (len(obj.entries),
                                       FAMILY_LABEL.get(obj.family,
                                                        obj.family)),
            fields=[("byte order", "big-endian" if obj.endian == ">"
                     else "little-endian"),
                    ("members", obj.count),
                    ("table offset", "0x%x" % obj.table),
                    ("textures", sum(1 for _ in obj.textures()))], obj=obj)
        for x in obj.entries:
            m = x.movie
            node = root.add(OutlineNode(
                x.name, kind=outline.FILE, offset=x.offset, size=x.size,
                claim="apt.member",
                detail=(x.error if m is None else
                        "%d x %d movie, %d textures"
                        % (m.width, m.height, len(m.textures))),
                fields=[("index", x.index), ("offset", x.offset),
                        ("size", x.size)], obj=x))
            if m is not None:
                _movie_nodes(m, node)
        return root

    def previews(self, obj, ctx=None):
        multi = len(obj.entries) > 1
        pairs = [((x.name + "/") if multi else "", t)
                 for x, t in obj.textures()]
        tracks = _texture_tracks(obj.blob, pairs)
        return {preview.IMAGE: tracks} if tracks else {}

    def members(self, obj, ctx=None):
        """Keyed by the stated member name; a repeated name is keyed
        `#<index>` (none in the corpus) and validation names it."""
        names = collections.Counter(x.name for x in obj.entries)
        out = []
        for x in obj.entries:
            key = x.name if x.name and names[x.name] == 1 else "#%d" % x.index
            out.append(locator_mod.Member(
                key, label=x.name or key, kind=outline.FILE,
                opens=x.size > 0, size=x.size, extent=(x.offset, x.size),
                obj=x))
        return out


@register
class AptMovieCodec(Codec):
    """One `@y0&` member opened on its own (through the pack's locator).

    Identified by content: a zero first word, `Apt Data:` at the offset the
    header's fourth word states and, when it lies inside the bytes read,
    `Apt constant file` at the fifth, in either byte order.
    """
    name = "aptmovie"
    ext = ()
    magic = APT_MAGIC              # nominal; `match_magic` does the reading
    platform = "any"
    title = "APT movie with its textures (front-end pack member)"
    needs_whole_file = True
    claims = CLAIMS

    def match_magic(self, blob):
        return _sniff_movie(blob) is not None

    def sniff(self, blob):
        return self.match_magic(blob)

    def parse(self, blob, ctx=None):
        return parse_member_blob(blob)

    def validate(self, obj, ctx=None):
        c = Checker("aptmovie")
        _validate_movie(c, obj.movie, "")
        return c.done()

    def spans(self, obj, blob, ctx=None):
        led = spans_mod.SpanLedger(len(blob), self.name)
        _movie_spans(obj.movie, led, "movie/")
        return led.seal(reason=spans_mod.PADDING, owner="movie/(padding)")

    def outline(self, obj, ctx=None):
        m = obj.movie
        root = OutlineNode("APT movie member", kind=outline.CONTAINER,
                           offset=0, size=m.size, claim="apt.member",
                           detail="%d x %d movie, %d textures"
                                  % (m.width, m.height, len(m.textures)),
                           fields=_movie_fields(m), obj=obj)
        _movie_nodes(m, root)
        return root

    def previews(self, obj, ctx=None):
        tracks = _texture_tracks(obj.blob, [("", t)
                                            for t in obj.movie.textures])
        return {preview.IMAGE: tracks} if tracks else {}
