"""
srcsdk.codecs.bitmapfont — the corpus's bitmap fonts: glyph tables and atlases.

Six layouts, one codec each, every one identified by its own bytes:

`critfont` — Criterion's font, `LANGUAGE/FONTS/*.BIN` (Revenge, Dominator's
`SMALL.BIN`) and Burnout 2's `FRONTEND/JAPFONT.BIN`. Tag `4.1v` (little-endian,
PS2 and Xbox), `v1.4` (the same tag byte-reversed, Xbox 360, big-endian) or
`2rev` (Burnout 2). Two record layouts occur and the file does not say which;
the reader takes the one whose hash table checks out (below), and a file on
which neither does is refused:

    +0x00  tag
    +0x04  u32  atlas offset (0 in `2rev`: no atlas in the file)
    32-byte layout: +0x08 four floats (metrics, meaning unmeasured),
                    +0x18 the default glyph's offset, +0x1C 128 bucket offsets,
                    +0x21C one word (zero on every file)
    40-byte layout: +0x08 five floats, +0x1C the default glyph's offset,
                    +0x20 128 bucket offsets
    +0x220 glyph records, 32 or 40 bytes, until the first all-zero record:
           u, v, width, height     the glyph's box in the atlas, as fractions
                                   of the atlas (*inferred*: every box lies
                                   inside the unit square on every file, and
                                   the atlas pixels outside all boxes are
                                   transparent)
           three floats            offsets and advance (*unmeasured* meaning)
           u16 character code      UTF-16 (Hangul, kana and CJK in the Korean,
                                   Japanese and Chinese fonts)
           u16, and 8 more bytes in the 40-byte layout (zero on all)
    atlas  a native texture record: Criterion's PS2 raster record, an Xbox D3D
           texture, or an Xbox 360 tiled texture

  The 128 offsets are a hash table: bucket `b` holds the first record whose
  code satisfies `code % 128 == b`, the records are grouped by bucket, and an
  empty bucket holds the default glyph. A wrong layout guess cannot satisfy
  this, which is why it decides the layout.

`domfont` — Dominator's other fonts (`DIRTYERA.BIN`, `JAPAN.BIN`), which open
with a face name ("ITC Eras Std Medium Bold 17", "Impact 16"):

    +0x00  char face[64]
    +0x40  u32 3; u32 glyph count; u32 character-map count; u32 kerning count
    +0x50  five floats (metrics, meaning unmeasured)
    +0x64  u32 offsets: glyphs, character map, kerning, atlas
    glyphs   32 bytes: x, bottom y, width, height in atlas pixels (*inferred*:
             92-94% of the atlas's ink lies inside the boxes so read, against
             43-80% read as top y or flipped; the alpha channel here is a
             grime texture, not the glyphs), four floats of unmeasured meaning
    char map 8 bytes: u16 code, u16 glyph index, 4 bytes not read (they hold
             stale bytes on some entries)

  *Corrected 2026-11-15; the sentence above is kept as first written.* "The
  alpha channel here is a grime texture, not the glyphs" was this module's
  own decoding defect, not the font: a 4-bit atlas was read through the
  256-entry palette order, which left the strongest half of every glyph's
  coverage transparent and black (`ps2_font_indexed`). Read as 16 entries
  the atlas is white with the glyphs in alpha, like Criterion's. The
  bottom-edge reading of y stands, now measured on alpha
  (`tests/test_bitmapfont`).

  *Corrected again the same day; the lines above are kept.* `mrY` is not the
  box's bottom edge. It is the atlas row of the glyph's baseline, and the
  box's top is `mrBearingY` above it (*inferred*: drawn over the atlas, the
  bottom-edge boxes fit every glyph that sits on the baseline and cut the
  tail off g, j, p, q, and y while riding low on +, *, and =; with the top
  at `mrY - mrBearingY` the share of the atlas's alpha inside the boxes goes
  from 0.92 to 0.96, and what is left is soft edges a pixel outside). The two readings
  agree wherever the bearing equals the height, which is why the first one
  scored 0.92 and looked settled.
    kerning  8 bytes: u16 left glyph, u16 right glyph, s16 adjustment, 2 bytes
             not read
    atlas    Criterion's PS2 raster record

  *Named, and one type corrected, 2026-11-12; the layout above is kept as
  first written.* Dominator's 2007-01-31 prototype `.mdebug`
  (`mdebug/gen3_mdebug.sqlite`) declares the three records (decoded):

    CBoBitmapFont (128)   +0x00 macName[64]   +0x40 mnVersion
        +0x44 muNumGlyphs   +0x48 muNumCharacters   +0x4C muNumKerningPairs
        +0x50 mrHeight   +0x54 mrRecipHeight   +0x58 mrMaxAdvanceX
        +0x5C mrMaxAdvanceY   +0x60 mrBaseline
        +0x64 mpaGlyphs   +0x68 mpaCharacterMap   +0x6C mpaKerningMap
        +0x70 mpTexture   +0x78 mUVScale (two floats)
    CBoBitmapFontGlyph (32)   +0 mrX  +4 mrY  +8 mrWidth  +12 mrHeight
        +16 mrBearingX  +20 mrBearingY  +24 mrAdvanceX
        +28 mbHasKerningPairs (one byte)
    CBoBitmapFontCharacterMapEntry (8)   +0 mu16Character  +2 mu16GlyphIndex
    CBoBitmapFontKerningMapEntry (8)     +0 mu16FirstGlyph
        +2 mu16SecondGlyph  +4 mrKerning (16 bits)

  So the "five floats" are `mrHeight`, `mrRecipHeight`, `mrMaxAdvanceX`,
  `mrMaxAdvanceY`, and `mrBaseline` (and `mrRecipHeight` equals
  `1 / mrHeight` on 7 of 7 files; observed), and the map's and the kerning
  record's unread bytes are structure padding.

  **The glyph's fourth trailing value is not a float, and the corpus settles
  it** (observed 2026-11-12 over the 7 held files, 4 distinct contents, 1,545
  glyphs): byte +28 is 0 or 1 on 1,545 of 1,545, bytes +29..+31 are zero on
  1,545 of 1,545, read as a float the word is 0 or the denormal 1.4e-45, and
  the byte is 1 **exactly** on the glyphs that appear as `mu16FirstGlyph` in
  the kerning map (1,545 of 1,545 agree). The reader therefore reads three
  floats and one flag byte, which is the declared `mbHasKerningPairs`. What
  the name does not say stays as it was: that `mrY` is the box's bottom edge
  is this module's inference from the ink, not the compiler's statement.

`b1font` — Burnout 1 `.fnt` (all platforms):

    +0x00    u32 0x915; u32 length of the block that starts at +0x0C;
             u32 0x304, 0x310 or 0x0C01FFFF (the RenderWare version)
    +0x0C    224 records of 32 bytes, one per character byte 0x20..0xFF:
             i32 texture index (-1: nothing is drawn, the record only
             advances), f32 u0, v0, u1, v1 (the box's corners, as fractions
             of the atlas), f32 width, f32 left spacing, f32 right spacing
    +0x1C0C  u32 texture count (1 on all), 12 bytes the game overwrites at
             load, then the texture names
    end      a RenderWare texture dictionary holding the atlas

  *Corrected 2026-11-13; the earlier reading is kept below because somebody
  will meet it again.* Until then this module read the block from +0x20 as
  "glyphs" of `{f32, f32, u32, pieces {u32 0, seven floats}}` ended by
  0xFFFFFFFF. That grammar consumed every file, which is why it passed: it
  was the same table read 20 bytes late, with each empty record (index -1,
  zero corners) taken for a terminator and each drawn record for a "piece".
  What settled it: the 2001-09-12 PS2 prototype's linker map names
  `CFont::ReadFontStream`, whose loop runs 224 times over 32-byte records and
  whose drawing code indexes `(byte - 0x20) * 32` (*observed* in that
  executable by the 2026-11-13 investigation); and over the 19 distinct held
  files every record's first word is 0 or -1, the count is 1, and the boxes
  read as corners hold the ink (*observed* here: no drawn record is empty of
  ink on any atlas, and 10 of 19 atlases have no ink outside the boxes; the
  rest carry glyphs no record points at).

  The width is the box's aspect, `(u1 - u0) / (v1 - v0)`, in units of the
  text size; a string advances by left spacing + width + right spacing per
  character (*inferred* from the same executable's code; not run). Record N
  is character byte 0x20 + N. The game's text is single-byte: Latin-1 for
  the accented letters it has, a few slots of its own, and in `JAPAN.FNT` a
  table of its own for kana and kanji; which Unicode character each such
  slot is has to be read off the atlas.

  The atlas, per platform (each *observed* by the ink the boxes hold):
  PS2, 8-bit indices in row order followed by 256 palette entries, with no
  transfer packet (`codecs.rwtexture`'s usual PS2 reading does not apply to
  this dictionary); Xbox, P8; GameCube, C8 in 8x4 tiles with an RGB5A3
  palette, **inside the file** (the earlier "GameCube carries no pixels" was
  this module's limitation: the four GameCube atlases decode to the same ink
  counts as their Xbox copies).

`fntm` — EA's `FntM` (`EACN/fonts/*.mfn`, Dominator PSP):

    +0x00  "FntM"; u32 file size; u16 (414 or 415); u16 glyph count; ...
    +0x14  u32 glyph table offset (0x80); +0x18 kerning offset (0 = none);
    +0x30  u32 image header offset
    glyphs 16 bytes (12 on the files whose u16 at +0x0E is 0): u16 code, u8
           width, u8 height, u16 x, u16 y, then bytes of unmeasured meaning;
           a zero-width or zero-height glyph draws nothing
    image  48-byte header {u32, total, 48, pixel bytes, 0, 0, width, height},
           then 4-bit coverage pixels; 208 bytes follow on every file
           (carried, meaning unmeasured)

`dspag` — Legends DS `font8x16.pag`: 512 bytes, 256 BGR555 colors (a palette;
that it is the font's is inferred from the name). Previewed as a 16 x 16
swatch.

`pfr` — Bitstream's Portable Font Resource (`EACN/05_BODY.PFR`, Revenge
Korea): the published header (`PFR1`, version, section sizes and offsets) and
the font name are read; outline glyph programs are not rasterized
(implementation limitation).

Added 2026-11-15 (second pass), each documented at its parser:

* `fpspfont` — the Sony `FPSP` font of the Legends PSP demo disc's launcher
  (`SCEE_DD/psp_font.fnt`), refused until then as a stray `.fnt`
  (`parse_fpsp`).
* Dominator PSP's font arenas (`Frontend/*Font.arena`), whose body
  `codecs.arena` claimed and left undecoded: a bitmap font record and a
  PSP-swizzled atlas (`parse_neko_font`).
* Criterion's `4rev` tag and record layout `32c` (Legends PSP, compiled
  into `BOOT.BIN`), and the PSP raster record after such a font
  (`native_rgba`).

Measured over the census population on 2026-10-23: see `tests/test_bitmapfont`.

Read-only. Stdlib-only.
"""
import struct

from .base import Codec, register
from ..bin.binio import BinaryError
from ..core import outline, preview, provenance
from ..core import spans as spans_mod
from ..core.outline import OutlineNode
from ..validate.framework import Checker
from ..core.counts import counted

REFUSED = (ValueError, struct.error, BinaryError)


def _claim(cid, statement, grade, evidence, witnesses=(provenance.REVERSED,)):
    return provenance.Claim(cid, statement, grade, (), evidence,
                            "python -m unittest srcsdk.tests.test_bitmapfont",
                            witnesses=witnesses)


# ---------------------------------------------------------------- atlases ----
def ps2_font_indexed(blob, offset, r):
    """`(indices, palette)` of a font's PS2 4- or 8-bit atlas record `r`.

    **A 4-bit atlas has 16 palette entries in file order, whatever count the
    record declares.** The PS2 fonts' records declare 256 entries on a 4-bit
    raster; read as 256 the entries pass through the 256-entry order exchange
    and indices 8 to 15 land on empty slots, so the strongest half of the
    glyphs' coverage decoded as transparent and every glyph came out hollow.
    *Observed* 2026-11-15 on every held PS2 font atlas, Criterion's and
    Dominator's named faces alike: the record declares a CLUT 8 entries wide
    and 2 high beside its count of 256; in file order the first 16 entries
    are one unbroken alpha ramp from 0 to full and the 12 after them are
    empty (the file ends there, so 256 entries do not exist); and index 15
    is the most used after 0. Exchanged, the ramp breaks at entry 7 and
    resumes at entry 16, where a 4-bit index cannot reach. Confined to
    fonts: `codecs.txd.ps2_rgba` is unchanged, and whether other 4-bit
    records declare 256 entries over an 8 x 2 CLUT is unmeasured.
    """
    from . import txd
    from ..model import pixels as px
    if r.depth not in (4, 8) or not r.clut:
        raise ValueError("the atlas record is %d bits with%s a palette; only "
                         "indexed 4 and 8 are read here"
                         % (r.depth, "" if r.clut else "out"))
    try:
        indices = px.ps2_indices(blob, offset + r.pixels, r.width, r.height,
                                 r.depth, offset + r.clut)
    except ValueError:
        raise ValueError("the atlas record's pixels do not fit before its "
                         "palette")
    if r.depth == 4:
        return (indices, px.clut_rgba(blob, offset + r.clut, 16))
    buffer_width, origins = txd.ps2_clut_layout(r)
    return (indices,
            px.clut_rgba(blob, offset + r.clut, r.entries or 256,
                         buffer_width, origins[0]))


def native_rgba(blob, offset, size, big_endian=False):
    """`(rgba, width, height, label)` of a native texture record of the kind
    Criterion's fonts embed: PS2 raster, Xbox D3D texture, Xbox 360 tiled."""
    from ..model import gen23raster as ct
    from ..model import pixels as px
    if big_endian:
        return ct.x360_rgba(blob, offset, size)
    # PSP added 2026-11-15: the raster record Legends PSP compiles after a
    # `4rev` font (read by `model.gen23raster`, which already decodes the
    # same record for PSP vehicles). It is tried first because a PSP
    # record's first word can be 0, like a PS2 one's; `family` tells them
    # apart by the GE format word, which a PS2 record does not satisfy.
    if ct.family(blob, offset) == ct.PSP:
        rgba, w, h, label = ct.psp_rgba(blob, offset, size)
        return rgba, w, h, "PSP %s" % label
    w0, w1 = struct.unpack_from("<II", blob, offset)
    if w0 == ct.XBOX_COMMON:
        return ct.xbox_rgba(blob, offset, size)
    if w0 == 0:
        from . import txd
        r = txd.ps2_raster(blob, offset)
        if r.depth == 32:
            if r.pixels + r.width * r.height * 4 > size:
                raise ValueError("32-bit raster does not fit its record")
            return (px.direct_rgba(blob, offset + r.pixels, r.width,
                                   r.height), r.width, r.height, "PS2 32-bit")
        if r.depth == 4 and (r.entries or 16) > 16:
            indices, palette = ps2_font_indexed(blob, offset, r)
            return (px.indexed_to_rgba(indices, palette, r.width, r.height),
                    r.width, r.height, "PS2 4-bit")
        rgba, w, h = txd.ps2_rgba(blob, offset)
        return rgba, w, h, "PS2 %d-bit" % r.depth
    raise ValueError("the atlas record at 0x%x is none of PS2, Xbox or Xbox "
                     "360" % offset)


def _atlas_track(label, blob, offset, size, big_endian, obj=None):
    try:
        rgba, w, h, fmt = native_rgba(blob, offset, size, big_endian)
        return preview.ImageTrack(label, width=w, height=h, rgba=rgba,
                                  note=fmt, obj=obj)
    except REFUSED as exc:
        return preview.ImageTrack(label, note=str(exc), obj=obj)


# ------------------------------------------------------------- critfont -----
#: `3rev` added 2026-11-15: Burnout 3's fonts, compiled into its executables
#: with Burnout 2's `2rev` record layout (`model.fontexchange_more`); no held
#: file begins with it.
#: `4rev` added 2026-11-15 (second pass): Burnout Legends PSP's fonts,
#: compiled into its `BOOT.BIN` (seven on the held retail builds), in the
#: layout `32c` below; no held file begins with it either.
CRIT_TAGS = {b"4.1v": "<", b"v1.4": ">", b"2rev": "<", b"3rev": "<",
             b"4rev": "<"}
RECORDS_AT = 0x220
#: (record size, metric floats at +8, default-glyph word, bucket table).
#: The third is Burnout 2's `2rev`: 32-byte records, four floats and a zero
#: word, then the default and the table one word later than in `4.1v`.
#: The fourth is Legends PSP's `4rev` (added 2026-11-15): five floats as in
#: the 40-byte layout, then a zero word, the default at +0x20, the table at
#: +0x24, one zero word, and 32-byte records from +0x228 (*observed* on the
#: 7 fonts of the held Legends PSP executables: every bucket checks out and
#: every record's code is UTF-16 text, `tests/test_fontexport_more`).
LAYOUTS = {"32": (32, 4, 0x18, 0x1C), "40": (40, 5, 0x1C, 0x20),
           "32b": (32, 4, 0x1C, 0x20), "32c": (32, 5, 0x20, 0x24)}
#: Where each layout's records start.
RECORDS_FROM = {"32": 0x220, "40": 0x220, "32b": 0x220, "32c": 0x228}

CRIT_CLAIMS = (
    _claim("font.crit",
           "Criterion font: tag, atlas offset, metrics, a default glyph and a "
           "128-bucket hash table (code % 128) over glyph records of 32 or "
           "40 bytes from 0x220, then a native atlas.",
           provenance.INF,
           "Census population 2026-10-23: on every file one layout's buckets "
           "all point at the default or at the first record of their bucket."),
)


class Glyph(object):
    __slots__ = ("index", "offset", "size", "code", "box", "extra", "pieces",
                 "named")

    def __init__(self, index, offset, size, code, box, extra, pieces=(),
                 named=()):
        self.index = index
        self.offset = offset
        self.size = size
        self.code = code                # int, or None when unmeasured
        self.box = box                  # (x, y, w, h)
        self.extra = extra              # unmeasured values, raw
        self.pieces = pieces
        #: `((member name, value), ...)` where a debug record names what
        #: `extra` holds (the face-name fonts); empty otherwise.
        self.named = named


class Font(object):
    def __init__(self, kind, blob, endian):
        self.kind = kind
        self.blob = blob
        self.endian = endian
        self.fields = []
        self.glyphs = []
        self.atlas = None               # (offset, size) or None
        self.atlas_note = ""
        self.regions = []               # [(offset, size, owner, own?)]
        self.problems = []              # validation sentences
        self.extra_tracks = []


def _crit_records(blob, e, stride, end, start=RECORDS_AT):
    out = []
    o = start
    while o + stride <= end:
        rec = blob[o:o + stride]
        if not any(rec):
            break
        out.append(o)
        o += stride
    return out


def _crit_try(blob, e, layout, end):
    """Records and a failure count for one layout."""
    stride, nfloat, dflt_at, table_at = LAYOUTS[layout]
    if table_at + 512 > len(blob):
        return None, 1 << 30
    table = struct.unpack_from(e + "128I", blob, table_at)
    default = struct.unpack_from(e + "I", blob, dflt_at)[0]
    recs = _crit_records(blob, e, stride, end, RECORDS_FROM[layout])
    starts = set(recs)
    bad = 0
    for b, off in enumerate(table):
        if off == default and off not in starts:
            continue
        if off not in starts:
            bad += 1
            continue
        code = struct.unpack_from(e + "H", blob, off + 28)[0]
        if code % 128 != b and off != default:
            bad += 1
    if not recs:
        bad += 1
    return (recs, table, default), bad


def parse_crit(blob):
    blob = bytes(blob)
    tag = blob[:4]
    if tag not in CRIT_TAGS:
        raise ValueError("not a Criterion font: the file begins %s, not "
                         "'4.1v', 'v1.4' or '2rev'" % blob[:4].hex(" "))
    e = CRIT_TAGS[tag]
    if len(blob) < RECORDS_AT + 32:
        raise ValueError("a Criterion font's glyph records start at 0x220; "
                         "this file is %d bytes" % len(blob))
    atlas = struct.unpack_from(e + "I", blob, 4)[0]
    if atlas and not RECORDS_AT < atlas < len(blob):
        raise ValueError("the atlas offset 0x%x lies outside the %d-byte file"
                         % (atlas, len(blob)))
    end = atlas or len(blob)
    tries = dict((k, _crit_try(blob, e, k, end)) for k in sorted(LAYOUTS))
    layout = min(tries, key=lambda k: tries[k][1])
    found, bad = tries[layout]
    if bad:
        raise ValueError("no glyph layout's hash table checks out (buckets "
                         "wrong: %s)" % ", ".join(
                             "%s-byte layout %d" % (k, tries[k][1])
                             for k in sorted(tries)))
    recs, table, default = found
    stride, nfloat, dflt_at, table_at = LAYOUTS[layout]
    records_at = RECORDS_FROM[layout]
    f = Font("critfont", blob, e)
    metrics = struct.unpack_from(e + "%df" % nfloat, blob, 8)
    f.fields = [("tag", tag.decode("ascii")),
                ("byte order", "big-endian" if e == ">" else "little-endian"),
                ("record layout", "%d-byte records, table at 0x%x"
                 % (stride, table_at)),
                ("metrics (meaning unmeasured)",
                 ", ".join("%.4g" % m for m in metrics)),
                ("glyphs", len(recs)),
                ("atlas offset", "0x%x" % atlas if atlas else
                 "none (no atlas in this file)")]
    for i, o in enumerate(recs):
        vals = struct.unpack_from(e + "7f", blob, o)
        code = struct.unpack_from(e + "H", blob, o + 28)[0]
        g = Glyph(i, o, stride, code, vals[:4], vals[4:])
        f.glyphs.append(g)
        u, v, w, h = g.box
        if u >= 0 and v >= 0 and (u + w > 1.0005 or v + h > 1.0005):
            f.problems.append("glyph U+%04X's box %s leaves the unit square"
                              % (code, tuple(round(x, 4) for x in g.box)))
    f.regions.append((0, records_at, "font/header", True))
    if recs:
        f.regions.append((records_at, len(recs) * stride, "font/glyphs",
                          True))
    if atlas:
        f.atlas = (atlas, len(blob) - atlas)
    else:
        f.atlas_note = ("this file carries no atlas (its offset is 0); the "
                        "glyphs address a texture stored elsewhere")
    f.default = default
    # Kept for `model.fontimport`, which rebuilds the table (2026-11-15).
    f.layout_key, f.table_at, f.default_at = layout, table_at, dflt_at
    f.records_at = records_at
    return f


# -------------------------------------------------------------- domfont -----
DOM_CLAIMS = (
    _claim("font.dom",
           "Dominator face-name font: 64-byte face name, version 3, glyph / "
           "character-map / kerning counts, metrics, four section offsets; "
           "32-byte glyphs in atlas pixels, 8-byte map and kerning entries; "
           "a PS2 raster atlas.",
           provenance.INF,
           "Census population 2026-10-23: the four sections are contiguous "
           "and sized by their counts on every file; every glyph box lies "
           "inside the atlas."),
)


#: `CBoBitmapFont`'s five floats at +0x50, in file order (decoded from the
#: Dominator 2007-01-31 `.mdebug`).
DOM_METRICS = ("mrHeight", "mrRecipHeight", "mrMaxAdvanceX", "mrMaxAdvanceY",
               "mrBaseline")
#: `CBoBitmapFontGlyph`'s members after the box: three floats at +16, +20,
#: and +24, then one byte at +28. They are what `Glyph.extra` holds.
DOM_GLYPH_MEMBERS = ("mrBearingX", "mrBearingY", "mrAdvanceX",
                     "mbHasKerningPairs")


def _face_name(blob):
    raw = blob[:64].split(b"\0", 1)[0]
    if len(raw) < 3 or not all(32 <= c < 127 for c in raw):
        return None
    if any(blob[len(raw):64]):
        return None
    return raw.decode("ascii")


def _sniff_dom(blob):
    if blob is None or len(blob) < 0x80:
        return False
    if _face_name(blob) is None:
        return False
    ver, ng, nm, nk = struct.unpack_from("<4I", blob, 0x40)
    offs = struct.unpack_from("<4I", blob, 0x64)
    return (ver == 3 and offs[0] == 0x80 and offs[1] == 0x80 + 32 * ng
            and offs[2] == offs[1] + 8 * nm)


def parse_dom(blob):
    blob = bytes(blob)
    name = _face_name(blob) if len(blob) >= 0x80 else None
    if name is None:
        raise ValueError("not a face-name font: the first 64 bytes are not a "
                         "printable name and zero padding")
    ver, ng, nm, nk = struct.unpack_from("<4I", blob, 0x40)
    if ver != 3:
        raise ValueError("face-name font version %d; the reader knows 3" % ver)
    go, mo, ko, ao = struct.unpack_from("<4I", blob, 0x64)
    if not (go == 0x80 and mo == go + 32 * ng and ko == mo + 8 * nm
            and ko + 8 * nk <= ao < len(blob)):
        raise ValueError("the section offsets (0x%x, 0x%x, 0x%x, 0x%x) do not "
                         "fit the counts (%d glyphs, %d map, %d kerning) in a "
                         "%d-byte file" % (go, mo, ko, ao, ng, nm, nk,
                                           len(blob)))
    f = Font("domfont", blob, "<")
    metrics = struct.unpack_from("<5f", blob, 0x50)
    uv_scale = struct.unpack_from("<2f", blob, 0x78)
    from . import txd
    try:
        r = txd.ps2_raster(blob, ao)
        aw, ah = r.width, r.height
    except REFUSED:
        aw = ah = 0
    f.fields = [("face", name), ("version", ver), ("glyphs", ng),
                ("character map entries", nm), ("kerning pairs", nk),
                # One row, "metrics (meaning unmeasured)", until 2026-11-12;
                # the names are CBoBitmapFont's (decoded, Dominator .mdebug).
                ] + [(n, "%.4g" % m) for n, m in zip(DOM_METRICS, metrics)] + [
                ("mUVScale", "%.4g, %.4g" % uv_scale),
                ("atlas", "%d x %d at 0x%x" % (aw, ah, ao))]
    codes = {}
    for i in range(nm):
        code, gi = struct.unpack_from("<HH", blob, mo + 8 * i)
        codes.setdefault(gi, code)
    odd_flags = 0
    for i in range(ng):
        # Seven floats and one flag byte. Until 2026-11-12 this read eight
        # floats ("<8f"); the eighth is `mbHasKerningPairs`, a byte, and the
        # corpus agrees on every glyph (module docstring).
        vals = struct.unpack_from("<7f", blob, go + 32 * i)
        flag = blob[go + 32 * i + 28]
        if flag > 1 or any(bytearray(blob[go + 32 * i + 29:go + 32 * i + 32])):
            odd_flags += 1
        # Stored as x, the glyph's baseline row, width, height; shown
        # top-left, which is `mrBearingY` above that row. Until 2026-11-15
        # this read "bottom y" and put the top at `y - height`: right for a
        # glyph that sits on the baseline, and 2 to 5 pixels high for every
        # descender and raised sign (module docstring).
        x, yb, w, h = vals[:4]
        g = Glyph(i, go + 32 * i, 32, codes.get(i), (x, yb - vals[5], w, h),
                  vals[4:] + (flag,),
                  named=tuple(zip(DOM_GLYPH_MEMBERS, vals[4:] + (flag,))))
        f.glyphs.append(g)
        x, y, w, h = g.box
        # x == -1 marks a glyph with no bitmap (a space), as u == -1 does in
        # `critfont`.
        # Some boxes start up to 4 px above the atlas (y - h < 0) on the
        # corpus files: a box so read overhangs the top edge, by what amount
        # is a fact the reader reports in the outline rather than a fault.
        if aw and x >= 0 and (y < -8 or x + w > aw + 0.5 or y + h > ah + 0.5):
            f.problems.append("glyph %d's box %s leaves the %dx%d atlas"
                              % (i, g.box, aw, ah))
    if odd_flags:
        f.problems.append("%s something other than 0 or 1 and "
                          "three zero bytes at +28, where mbHasKerningPairs "
                          "is declared"
                          % counted(odd_flags, "glyph holds", "glyphs hold"))
    bad = [code for code, gi in (struct.unpack_from("<HH", blob, mo + 8 * i)
                                 for i in range(nm)) if gi >= ng]
    if bad:
        f.problems.append("%d character-map entries name a glyph past the "
                          "%d-glyph table" % (len(bad), ng))
    f.kerning = [struct.unpack_from("<HHh", blob, ko + 8 * i)
                 for i in range(nk)]
    # The orders the game's searches need (2026-11-15). Decoded from the
    # Dominator 2007-01-31 prototype: `CBoBitmapFont::FindGlyphIndex` is a
    # binary search of the map that compares codes as signed 16-bit numbers,
    # and `FindKerningKnownFirstGlyph` a binary search of the kerning map by
    # first glyph. Observed: the 4 held files keep both orders (U+FEFF, read
    # signed, sorts first). A file out of order is reported, not refused.
    signed = [c - 0x10000 if c >= 0x8000 else c for c, _gi in
              (struct.unpack_from("<HH", blob, mo + 8 * i)
               for i in range(nm))]
    if signed != sorted(signed):
        f.problems.append("the character map is not in the order the game's "
                          "binary search needs (codes ascending, read as "
                          "signed 16-bit numbers)")
    if [k[0] for k in f.kerning] != sorted(k[0] for k in f.kerning):
        f.problems.append("the kerning map is not in the order the game's "
                          "binary search needs (first glyph ascending)")
    f.regions += [(0, 0x80, "font/header", True),
                  (go, 32 * ng, "font/glyphs", True),
                  (mo, 8 * nm, "font/charmap", True),
                  (ko, 8 * nk, "font/kerning", True)]
    f.atlas = (ao, len(blob) - ao)
    return f


# --------------------------------------------------------------- b1font -----
B1_MAGIC = 0x915
B1_CLAIMS = (
    _claim("font.b1",
           "Burnout 1 .fnt: 0x915, block length, RenderWare version; 224 "
           "records of 32 bytes, one per character byte 0x20 to 0xFF "
           "(texture index, box corners, width, left and right spacing); a "
           "texture count and names; a RenderWare texture dictionary.",
           provenance.INF,
           "Measured 2026-11-13 on the 19 distinct held files: 224 records "
           "on each, every texture index 0 or -1, the count word 1, and no "
           "drawn record's box empty of ink on any decoded atlas."),
)


#: Burnout 1's table: one record per character byte 0x20..0xFF.
B1_FIRST_BYTE = 0x20
B1_RECORDS = 224
B1_RECORD = 32
B1_TABLE_AT = 0xC
B1_COUNT_AT = B1_TABLE_AT + B1_RECORDS * B1_RECORD      # 0x1C0C
#: GameCube native raster inside a font's dictionary (big-endian), measured
#: on the 4 held GameCube fonts: width and height at +0x60/+0x62, depth at
#: +0x64, a 256-entry RGB5A3 palette at +0x6C, then C8 pixels in 8x4 tiles.
B1_GC_SIZE_AT, B1_GC_DEPTH_AT, B1_GC_PALETTE_AT = 0x60, 0x64, 0x6C


def parse_b1(blob):
    blob = bytes(blob)
    if len(blob) < 0x30 or struct.unpack_from("<I", blob, 0)[0] != B1_MAGIC:
        raise ValueError("not a Burnout 1 font: word 0 is not 0x915")
    _m, length, version = struct.unpack_from("<3I", blob, 0)
    end = 0xC + length
    if end + 12 > len(blob):
        raise ValueError("the font block (0x%x bytes from 0xC) runs past the "
                         "%d-byte file" % (length, len(blob)))
    if length < B1_RECORDS * B1_RECORD + 16:
        raise ValueError("the font block is 0x%x bytes; 224 records of 32 "
                         "bytes and the texture count need 0x%x"
                         % (length, B1_RECORDS * B1_RECORD + 16))
    count = struct.unpack_from("<I", blob, B1_COUNT_AT)[0]
    if not 1 <= count <= 16:
        raise ValueError("the word after the 224 records is %d where the "
                         "texture count belongs" % count)
    f = Font("b1font", blob, "<")
    present = 0
    for i in range(B1_RECORDS):
        at = B1_TABLE_AT + i * B1_RECORD
        tex, u0, v0, u1, v1, width, left, right = struct.unpack_from(
            "<i7f", blob, at)
        if tex != -1 and not 0 <= tex < count:
            raise ValueError("record %d (byte 0x%02X) names texture %d of %d"
                             % (i, B1_FIRST_BYTE + i, tex, count))
        named = (("character byte", "0x%02X" % (B1_FIRST_BYTE + i)),
                 ("texture", tex if tex >= 0 else "none (advance only)"),
                 ("width", width), ("left spacing", left),
                 ("right spacing", right))
        box = (u0, v0, u1 - u0, v1 - v0) if tex >= 0 else ()
        present += tex >= 0
        f.glyphs.append(Glyph(i, at, B1_RECORD, B1_FIRST_BYTE + i, box,
                              (width, left, right), named=named))
    names = blob[B1_COUNT_AT + 16:end].split(b"\0")[:count]
    names = [n.decode("latin-1") for n in names]
    f.fields = [("version word", "0x%x (RenderWare)" % version),
                ("records", B1_RECORDS),
                ("glyphs drawn", present),
                ("textures", ", ".join(names)),
                ("glyph character codes",
                 "record N is character byte 0x20 + N (the game's text is "
                 "single-byte; Latin-1 with a few slots of its own, and a "
                 "table of its own in JAPAN.FNT)")]
    f.regions += [(0, 0xC, "font/header", True),
                  (0xC, length, "font/records", True)]
    f.atlas = (end, len(blob) - end)
    return f


def _b1_tracks(f):
    """Atlas images from the RenderWare dictionary at the block's end."""
    from ..bin import rwchunk
    from . import rwtexture
    off, size = f.atlas
    try:
        chunks = rwchunk.parse_stream(f.blob[off:])
    except REFUSED as exc:
        return [preview.ImageTrack("atlas", note="the RenderWare dictionary "
                                   "does not parse: %s" % exc)]
    structs = []
    for c in chunks:
        for node, _ in c.walk():
            if rwtexture.is_native(node):
                st = node.child(rwchunk.ID_STRUCT)
                structs.append(st.leaf_bytes() if st is not None
                               and not st.is_container else b"")
    out = []
    for at, t in enumerate(rwtexture.decode_all(chunks)):
        if t is None:
            continue
        rgba, note = None, t.note()
        width, height = t.width or 0, t.height or 0
        try:
            if t.platform == rwtexture.PLATFORM_GAMECUBE:
                width, height, rgba = _b1_gamecube(structs[at])
                note = ("GameCube: C8 indices in 8x4 tiles with a 256-entry "
                        "RGB5A3 palette, inside this file's dictionary")
            elif t.platform == rwtexture.PLATFORM_XBOX and t.xbox_palettised:
                rgba = _xbox_p8(t.payload, width, height)
                note = ("Xbox P8: 256 BGRA entries after the 92-byte header, "
                        "then NV2A-swizzled indices; read here because the "
                        "dictionary pads the raster past the size "
                        "model.xboxtexture checks")
            elif t.platform == rwtexture.PLATFORM_PS2 and \
                    len(t.payload) == width * height + 1024:
                rgba = _b1_ps2(t.payload, width, height)
                note = ("PS2 8-bit: indices stored row by row, then a "
                        "256-entry palette (no transfer packet in this "
                        "dictionary)")
            else:
                rgba = t.rgba()
        except REFUSED as exc:
            note = "%s (%s)" % (note, exc)
        out.append(preview.ImageTrack(t.name or "atlas", width=width,
                                      height=height, rgba=rgba,
                                      note=note, obj=t))
    return out


def _b1_ps2(payload, w, h):
    """A font dictionary's PS2 raster: `w * h` indices in row order, then 256
    palette entries (*observed*: the payload is exactly that long on the 10
    held PS2 fonts, and so read the glyph boxes hold all the ink on 6 of
    them, against 133 to 30,636 stray pixels through the transfer-packet
    reading). The palette is taken in the GS's exchanged order (*inferred*:
    on `HAETPS2.FNT` that leaves 0 ink pixels outside the boxes and index
    order leaves 16; the other fonts do not separate the two)."""
    from ..model import pixels as px
    if len(payload) != w * h + 1024 or not w or not h:
        raise ValueError("a font's PS2 raster is %d x %d indices and 1,024 "
                         "palette bytes; this one holds %d bytes"
                         % (w, h, len(payload)))
    return px.indexed_to_rgba(payload[:w * h],
                              px.clut_rgba(payload, w * h, 256), w, h)


def _b1_gamecube(raw):
    """`(width, height, rgba)` of a font dictionary's GameCube raster."""
    from ..model import pixels as px
    if len(raw) < B1_GC_PALETTE_AT + 512:
        raise ValueError("the GameCube raster record is %d bytes, too short "
                         "for a palette" % len(raw))
    w, h = struct.unpack_from(">HH", raw, B1_GC_SIZE_AT)
    depth = raw[B1_GC_DEPTH_AT]
    if depth != 8 or not 0 < w <= 4096 or not 0 < h <= 4096:
        raise ValueError("the GameCube raster says %d x %d at %d bits; only "
                         "8-bit indexed is read" % (w, h, depth))
    return w, h, px.c8_rgba(raw, B1_GC_PALETTE_AT + 512, B1_GC_PALETTE_AT,
                            w, h, 2)


def _xbox_p8(payload, w, h):
    from ..model import pixels as px
    from ..model import xboxtexture
    head = xboxtexture.HEADER
    if head + 1024 + w * h > len(payload):
        raise ValueError("P8 raster needs %d bytes; the struct holds %d"
                         % (head + 1024 + w * h, len(payload)))
    pal = [(payload[head + 4 * i + 2], payload[head + 4 * i + 1],
            payload[head + 4 * i], payload[head + 4 * i + 3])
           for i in range(256)]
    raw = payload[head + 1024:head + 1024 + w * h]
    idx = bytes(raw[o] for o in xboxtexture.morton_offsets(w, h))
    return px.indexed_to_rgba(idx, pal, w, h)


# ----------------------------------------------------------------- FntM -----
FNTM_CLAIMS = (
    _claim("font.fntm",
           "EA FntM: magic, file size, glyph count at +0x0A; 16-byte glyphs "
           "{code, width, height, x, y, ...} at +0x80; an image header at the "
           "+0x30 offset with width, height and 4-bit pixels.",
           provenance.INF,
           "Census population 2026-10-23: the size word equals the file on "
           "every FntM file and the image's pixel bytes are width x height / "
           "2 on all."),
)


def parse_fntm(blob):
    blob = bytes(blob)
    if blob[:4] != b"FntM":
        raise ValueError("not an EA FntM font: the file begins %s"
                         % blob[:4].hex(" "))
    if len(blob) < 0x80:
        raise ValueError("an FntM header is 0x80 bytes; this file is %d"
                         % len(blob))
    size, ver, count, _u, form = struct.unpack_from("<IHHHH", blob, 4)
    gt, kern = struct.unpack_from("<II", blob, 0x14)
    img = struct.unpack_from("<I", blob, 0x30)[0]
    # Glyph records are 16 bytes, or 12 when the u16 at +0x0E is 0 (12 of
    # the 54 files; *inferred*: where a kerning table follows, it starts
    # exactly 12 x count bytes after the glyphs on those files).
    stride = 12 if form == 0 else 16
    if kern and kern != gt + stride * count:
        raise ValueError("%d glyph records of %d bytes from 0x%x do not end "
                         "where the kerning table starts (0x%x)"
                         % (count, stride, gt, kern))
    if gt + stride * count > len(blob) or img + 48 > len(blob):
        raise ValueError("%d glyphs at 0x%x or the image header at 0x%x run "
                         "past the %d-byte file" % (count, gt, img,
                                                    len(blob)))
    ih = struct.unpack_from("<8I", blob, img)
    w, h, pix = ih[6], ih[7], ih[3]
    if ih[2] != 48 or pix != w * h // 2 or img + 48 + pix > len(blob):
        raise ValueError("the image header at 0x%x does not describe 4-bit "
                         "%dx%d pixels inside the file" % (img, w, h))
    f = Font("fntm", blob, "<")
    f.fields = [("file size word", size), ("version (414/415)", ver),
                ("glyphs", count), ("glyph table", "0x%x" % gt),
                ("kerning table", "0x%x" % kern if kern else "none"),
                ("image", "%d x %d, 4-bit, at 0x%x" % (w, h, img + 48))]
    for i in range(count):
        o = gt + stride * i
        code, gw, gh, gx, gy = struct.unpack_from("<HBBHH", blob, o)
        f.glyphs.append(Glyph(i, o, stride, code, (gx, gy, gw, gh),
                              tuple(blob[o + 8:o + stride])))
        # A zero-width or zero-height glyph draws nothing; its x and y are
        # not positions (they read 259, 250 on the glyphs that have them).
        if gw and gh and (gx + gw > w or gy + gh > h):
            f.problems.append("glyph U+%04X's box (%d, %d, %d, %d) leaves the "
                              "%dx%d image" % (code, gx, gy, gw, gh, w, h))
    # Added 2026-11-15. Codes ascend on 9 of 9 held files (observed); the
    # kerning table opens with a count, and a glyph's byte at +11 (in both
    # record sizes) is how many of its entries are its own:
    # summed over the glyphs they equal that count on 7 of 7 files with a
    # table (observed; what an entry holds is not decoded).
    codes = [g.code for g in f.glyphs]
    if codes != sorted(codes) or len(set(codes)) != len(codes):
        f.problems.append("the glyph codes are not strictly ascending, as "
                          "they are on every held file")
    if kern and kern + 4 <= len(blob):
        own = sum(blob[g.offset + 11] for g in f.glyphs)
        said = struct.unpack_from("<I", blob, kern)[0]
        if own != said:
            f.problems.append("the glyphs claim %d kerning entries and the "
                              "table holds %d" % (own, said))
    f.fields.insert(3, ("glyph record size", stride))
    f.regions += [(0, 0x80, "font/header", True),
                  (gt, stride * count, "font/glyphs", True),
                  (img, 48 + pix, "font/image", True)]
    f.image = (img + 48, w, h)
    f.size_word = size
    return f


def fntm_rgba(f):
    """White with the 4-bit value as alpha, low nibble first (the PSP's
    order for 4-bit texels)."""
    start, w, h = f.image
    out = bytearray(w * h * 4)
    out[0::4] = b"\xff" * (w * h)
    out[1::4] = b"\xff" * (w * h)
    out[2::4] = b"\xff" * (w * h)
    alpha = bytearray(w * h)
    raw = f.blob[start:start + w * h // 2]
    alpha[0::2] = bytes((b & 15) * 17 for b in raw)
    alpha[1::2] = bytes((b >> 4) * 17 for b in raw)
    out[3::4] = alpha
    return bytes(out)


# ------------------------------------------------------------------ FPSP ----
FPSP_CLAIMS = (
    _claim("font.fpsp",
           "Sony demo-disc FPSP font: 'FPSP', u32 width, height and cell "
           "height; 256 cells of {u32 x, y, width}, one per character byte; "
           "then width x height 8-bit coverage, row by row.",
           provenance.INF,
           "Measured 2026-11-15 on the one held file (Legends PSP demo "
           "launcher): 16 + 256 x 12 + 512 x 256 bytes is the file's size; "
           "the 222 drawn cells tile the picture in rows 32 pixels apart, "
           "and none of its 31,899 ink pixels lies outside a cell."),
)
FPSP_HEAD = 16
FPSP_CELLS = 256
#: A picture drawn in more than this many cells is the font's
#: missing-glyph box, not a character (observed: one box in 32 cells).
FPSP_MISSING_REPEATS = 4


def parse_fpsp(blob):
    """The Sony `FPSP` font of the Legends PSP demo disc's launcher.

    Decoded 2026-11-15 from the file alone (*observed*, one held file):

        +0x00  "FPSP"; u32 atlas width (512), height (256), cell height (31)
        +0x10  256 cells of 12 bytes, cell N for character byte N:
               u32 x, u32 y, u32 width (0: the byte draws nothing)
        +0xC10 width x height bytes, row by row, unswizzled: 8-bit coverage
               (0 outside every glyph)

    A cell's box is `width x cell height` at `(x, y)`; the cells sit in
    rows 32 pixels apart from y = 1, one pixel between neighbors. The bytes
    are Windows-1252 (*correlated*): of the cells 0x7F to 0x9F, 30 hold
    one identical box (the font's missing-glyph drawing, also at 0xAD) and
    the only two that hold a letter, 0x8E and 0x9E, draw Ž and ž, which is
    what Windows-1252 puts there. Those identical cells are kept with no
    character. The space (0x20) has no cell; the file gives it no width.
    """
    blob = bytes(blob)
    if blob[:4] != b"FPSP":
        raise ValueError("not an FPSP font: the file begins %s"
                         % blob[:4].hex(" "))
    if len(blob) < FPSP_HEAD + FPSP_CELLS * 12:
        raise ValueError("an FPSP font's header and cell table are %d bytes; "
                         "this file is %d" % (FPSP_HEAD + FPSP_CELLS * 12,
                                              len(blob)))
    w, h, line = struct.unpack_from("<3I", blob, 4)
    pix_at = FPSP_HEAD + FPSP_CELLS * 12
    if not (0 < w <= 4096 and 0 < h <= 4096 and 0 < line <= h) or \
            pix_at + w * h != len(blob):
        raise ValueError("the header says a %d x %d atlas with %d-pixel "
                         "cells, which is %d bytes with the table; the file "
                         "is %d" % (w, h, line, pix_at + w * h, len(blob)))
    f = Font("fpsp", blob, "<")
    cells = [struct.unpack_from("<3I", blob, FPSP_HEAD + 12 * c)
             for c in range(FPSP_CELLS)]
    pictures = {}
    for c, (x, y, cw) in enumerate(cells):
        if not cw:
            continue
        if x + cw > w or y + line > h:
            raise ValueError("cell 0x%02X (%d, %d, %d wide) leaves the %d x %d "
                             "atlas" % (c, x, y, cw, w, h))
        pic = (cw, b"".join(blob[pix_at + (y + j) * w + x:
                                 pix_at + (y + j) * w + x + cw]
                            for j in range(line)))
        pictures.setdefault(pic, []).append(c)
    missing = sorted(c for cs in pictures.values()
                     if len(cs) > FPSP_MISSING_REPEATS for c in cs)
    for c, (x, y, cw) in enumerate(cells):
        if not cw:
            continue
        code = None
        if c not in missing:
            try:
                code = ord(bytes([c]).decode("cp1252"))
            except UnicodeDecodeError:
                code = None
        f.glyphs.append(Glyph(len(f.glyphs), FPSP_HEAD + 12 * c, 12, code,
                              (x, y, cw, line), (c,)))
    # The baseline, *inferred* from the ink: the row most digits and
    # capitals end on (35 of 36 on the held file; Q ends two rows lower).
    bottoms = {}
    for g in f.glyphs:
        if g.code is None or not (0x30 <= g.code <= 0x39
                                  or 0x41 <= g.code <= 0x5A):
            continue
        x, y, cw, _l = g.box
        rows = [j for j in range(line) if any(
            blob[pix_at + (y + j) * w + x:pix_at + (y + j) * w + x + cw])]
        if rows:
            bottoms[rows[-1] + 1] = bottoms.get(rows[-1] + 1, 0) + 1
    f.baseline = max(bottoms, key=bottoms.get) if bottoms else line
    f.missing = missing
    f.image = (pix_at, w, h)
    f.line = line
    f.fields = [("atlas", "%d x %d, 8-bit coverage, at 0x%x" % (w, h, pix_at)),
                ("cell height", line),
                ("cells drawn", len(f.glyphs)),
                ("missing-glyph box (cells with no character)",
                 ", ".join("0x%02X" % c for c in missing) or "none"),
                ("baseline (inferred from the ink)", f.baseline),
                ("character bytes", "Windows-1252 (correlated)")]
    f.regions += [(0, FPSP_HEAD, "font/header", True),
                  (FPSP_HEAD, FPSP_CELLS * 12, "font/cells", True),
                  (pix_at, w * h, "font/image", True)]
    return f


def fpsp_rgba(f):
    """White, with the coverage byte as alpha."""
    start, w, h = f.image
    out = bytearray(b"\xff" * (w * h * 4))
    out[3::4] = f.blob[start:start + w * h]
    return bytes(out)


# ----------------------------------------------------- Neko font arena -----
NEKO_CLAIMS = (
    _claim("font.neko",
           "Dominator PSP font arena: 'Neko' head, then a bitmap font record "
           "(face name, counts, offsets from +0x10), 32-byte glyphs, 4-byte "
           "character map, 8-byte kerning, then a texture record with a "
           "PSP-swizzled 4- or 8-bit atlas and an RGBA palette.",
           provenance.INF,
           "Measured 2026-11-15 on the 3 distinct held font arenas (18 "
           "files): every section ends where the next begins and the "
           "palette ends the file; read swizzled, 97 to 99% of the atlas's "
           "alpha lies inside the glyph boxes, against 71 to 85% read "
           "linearly."),
)
NEKO_BASE = 0x10
NEKO_GLYPHS_AT = 0x74
#: The texture record's format word: bits per pixel (observed: 2 on the
#: two 4-bit atlases, 3 on the 8-bit one; each palette is 16 or 256 RGBA
#: entries long and ends the file).
NEKO_FORMAT_DEPTH = {2: 4, 3: 8}


def parse_neko_font(blob):
    """A Dominator PSP font arena (`Frontend/*Font.arena`).

    Decoded 2026-11-15 (*observed* on the 3 distinct held files; offsets
    are from +0x10, where the face name starts, which is how the arena's
    APT sections count too):

        +0x00  char face[64]                 "ITC Eras Std Medium Bold 16"
        +0x40  u32 where the font's data ends (the texture record follows)
        +0x44  f32 height, f32 1 / height    (as `CBoBitmapFont`'s
                                             mrHeight, mrRecipHeight)
        +0x4C  u32 0
        +0x50  u32 glyphs, u32 glyph table (0x74), u32 map entries,
               u32 kerning pairs
        +0x60  three floats                  meaning unmeasured
        +0x6C  u32 character map, u32 kerning table (0 when none)

    *The three floats at +0x60, measured further the same day (the line
    above kept):* they are the PS2 face-name fonts' `mrMaxAdvanceX`,
    `mrMaxAdvanceY`, and `mrBaseline`, the last stored as a fraction of
    `mrHeight` (*correlated*). The same faces on PS2 give the same numbers
    scaled: Eras (PS2 DIRTYERA.BIN, size 17; PSP FrontendFont, size 16)
    has height, max advance x and max advance y all in the ratio 0.914, and
    PS2 mrBaseline / mrHeight = 20.2277 / 23.3333 = 0.8669, which is the
    PSP's third float; Impact (PS2 JAPAN.BIN against PSP JapanFont) gives
    22.1618 / 22 = 1.0074 against 1.0072.
        glyphs   32 bytes, `CBoBitmapFontGlyph` as in the PS2 face-name
                 fonts: x, the baseline's atlas row, width, height, bearing
                 x, bearing y, advance, a kerning flag byte
        map      4 bytes: u16 character (UTF-16), u16 glyph
        kerning  8 bytes: u16 first glyph, u16 second glyph, f32 amount
        texture  char name[64]; +0x44 u16 width, height; +0x48 u32 format
                 (2: 4-bit, 3: 8-bit); +0x70 u32 the width again; +0x80 u32
                 pixels and +0xA0 u32 palette, from the record's start;
                 pixels PSP-swizzled (16 bytes by 8 rows), 4-bit low nibble
                 first; palette RGBA in file order
    """
    blob = bytes(blob)
    if blob[:4] != b"Neko":
        raise ValueError("not a Neko arena: the file begins %s"
                         % blob[:4].hex(" "))
    B = NEKO_BASE
    if len(blob) < B + NEKO_GLYPHS_AT:
        raise ValueError("a font arena's head and font record are %d bytes; "
                         "the file is %d" % (B + NEKO_GLYPHS_AT, len(blob)))
    face = _face_name(blob[B:B + 64])
    if face is None:
        raise ValueError("the arena's name is not a printable face name with "
                         "zero padding")
    (size, height, recip, _z, ng, go, nm, nk, m0, m1, m2, mo,
     ko) = struct.unpack_from("<IffIIIIIfffII", blob, B + 0x40)
    end = ko + 8 * nk if nk else mo + 4 * nm
    if not (go == NEKO_GLYPHS_AT and mo == go + 32 * ng
            and (ko == mo + 4 * nm if nk else ko == 0) and size == end
            and B + size + 0xA4 <= len(blob)):
        raise ValueError("the font record's offsets (glyphs 0x%x, map 0x%x, "
                         "kerning 0x%x, end 0x%x) do not fit its counts (%d, "
                         "%d, %d) in a %d-byte file"
                         % (go, mo, ko, size, ng, nm, nk, len(blob)))
    t = B + size
    tw, th = struct.unpack_from("<HH", blob, t + 0x44)
    fmt = struct.unpack_from("<I", blob, t + 0x48)[0]
    pix, pal = struct.unpack_from("<I", blob, t + 0x80)[0], \
        struct.unpack_from("<I", blob, t + 0xA0)[0]
    depth = NEKO_FORMAT_DEPTH.get(fmt)
    if depth is None:
        raise ValueError("the texture's format word is %d; 2 (4-bit) and 3 "
                         "(8-bit) are read" % fmt)
    entries = 1 << depth
    if not (tw and th and th % 8 == 0 and pix + tw * th * depth // 8 == pal
            and t + pal + 4 * entries == len(blob)):
        raise ValueError("the texture record (%d x %d, %d-bit, pixels at "
                         "+0x%x, palette at +0x%x) does not end the file"
                         % (tw, th, depth, pix, pal))
    f = Font("nekofont", blob, "<")
    codes = {}
    for i in range(nm):
        code, gi = struct.unpack_from("<HH", blob, B + mo + 4 * i)
        codes.setdefault(gi, code)
        if gi >= ng:
            f.problems.append("map entry %d names glyph %d of %d" % (i, gi, ng))
    for i in range(ng):
        o = B + go + 32 * i
        vals = struct.unpack_from("<7f", blob, o)
        flag = blob[o + 28]
        x, yb, w, h = vals[:4]
        f.glyphs.append(Glyph(
            i, o, 32, codes.get(i), (x, yb - vals[5], w, h),
            vals[4:] + (flag,),
            named=tuple(zip(DOM_GLYPH_MEMBERS, vals[4:] + (flag,)))))
    f.kerning = [struct.unpack_from("<HHf", blob, B + ko + 8 * i)
                 for i in range(nk)]
    f.height = height
    f.baseline_fraction = m2
    f.texture = (t, tw, th, depth, t + pix, t + pal)
    f.fields = [("face", face), ("glyphs", ng), ("character map entries", nm),
                ("kerning pairs", nk), ("mrHeight", "%.4g" % height),
                ("mrRecipHeight", "%.4g" % recip),
                ("mrMaxAdvanceX, mrMaxAdvanceY (correlated)",
                 "%.4g, %.4g" % (m0, m1)),
                ("baseline over height (correlated)", "%.4g" % m2),
                ("texture", "%s, %d x %d, %d-bit, PSP-swizzled"
                 % (blob[t:t + 64].split(b"\0", 1)[0].decode("latin-1"),
                    tw, th, depth))]
    f.regions += [(0, B + NEKO_GLYPHS_AT, "font/header", True),
                  (B + go, 32 * ng, "font/glyphs", True),
                  (B + mo, 4 * nm, "font/charmap", True)]
    if nk:
        f.regions.append((B + ko, 8 * nk, "font/kerning", True))
    f.atlas = (t, len(blob) - t)
    return f


def neko_rgba(f):
    """The font arena's atlas: unswizzled, indexed through its palette."""
    from ..model import pixels as px
    t, w, h, depth, pix, pal = f.texture
    row = w * depth // 8
    raw = px.psp_unswizzle(f.blob[pix:pix + row * h], row, h)
    entries = 1 << depth
    palette = [tuple(f.blob[pal + 4 * i:pal + 4 * i + 4])
               for i in range(entries)]
    if depth == 4:
        idx = bytes(v for b in raw for v in (b & 15, b >> 4))
    else:
        idx = raw
    return px.indexed_to_rgba(idx, palette, w, h)


# ---------------------------------------------------------------- DS .pag ----
PAG_CLAIMS = (
    _claim("font.dspag",
           "DS .pag: 256 little-endian BGR555 colors (512 bytes).",
           provenance.INF,
           "4 of 4 files are exactly 512 bytes; entry 1 onward is the "
           "magenta key 0x7C1F on most entries."),
)


def parse_pag(blob):
    blob = bytes(blob)
    if len(blob) != 512:
        raise ValueError("a DS palette page is 512 bytes; this file is %d"
                         % len(blob))
    f = Font("dspag", blob, "<")
    f.colors = list(struct.unpack_from("<256H", blob, 0))
    key = sum(1 for c in f.colors if c & 0x7FFF == 0x7C1F)
    f.fields = [("colors", 256), ("magenta key entries (0x7C1F)", key)]
    f.regions.append((0, 512, "pag/colors", True))
    return f


def pag_rgba(f, cell=8):
    w = h = 16 * cell
    out = bytearray(w * h * 4)
    for i, c in enumerate(f.colors):
        r, g, b = (c & 31) * 255 // 31, ((c >> 5) & 31) * 255 // 31, \
            ((c >> 10) & 31) * 255 // 31
        cx, cy = (i % 16) * cell, (i // 16) * cell
        for y in range(cy, cy + cell):
            for x in range(cx, cx + cell):
                o = (y * w + x) * 4
                out[o:o + 4] = bytes((r, g, b, 255))
    return bytes(out), w, h


# -------------------------------------------------------------------- PFR ----
PFR_CLAIMS = (
    _claim("font.pfr",
           "Bitstream PFR header: 'PFR1', version, a 0x0D0A signature, header "
           "size, logical-font directory, section sizes and offsets in 3-byte "
           "fields.",
           provenance.SUP,
           "The published layout (Bitstream TrueDoc PFR; FreeType's pfrload "
           "reads the same fields); on the corpus file every section lies "
           "inside the file and the font name reads 'Impact'.",
           witnesses=(provenance.OFFICIAL, provenance.COMMUNITY)),
)


def _u24(b, o):
    return (b[o] << 16) | (b[o + 1] << 8) | b[o + 2]


def parse_pfr(blob):
    blob = bytes(blob)
    if blob[:4] != b"PFR1" or len(blob) < 58:
        raise ValueError("not a Portable Font Resource: no 'PFR1' header")
    ver, sig2, hsize, ldsize, ldoff, lfmax = struct.unpack_from(">6H", blob, 4)
    if sig2 != 0x0D0A:
        raise ValueError("the second signature is 0x%04x, not 0x0D0A" % sig2)
    lsize, loff = _u24(blob, 16), _u24(blob, 19)
    pmax = struct.unpack_from(">H", blob, 22)[0]
    psize, poff = _u24(blob, 24), _u24(blob, 27)
    gmax = struct.unpack_from(">H", blob, 30)[0]
    gsize, goff = _u24(blob, 32), _u24(blob, 35)
    for label, o, s in (("logical font", loff, lsize),
                        ("physical font", poff, psize),
                        ("glyph program", goff, gsize)):
        if o + s > len(blob):
            raise ValueError("the %s section (%d bytes at %d) runs past the "
                             "%d-byte file" % (label, s, o, len(blob)))
    count = struct.unpack_from(">H", blob, ldoff)[0] \
        if ldoff + 2 <= len(blob) else 0
    f = Font("pfr", blob, ">")
    name = ""
    phys = blob[poff:poff + psize]
    for i in range(len(phys) - 4):
        run = phys[i:i + 64].split(b"\0", 1)[0]
        if len(run) >= 3 and all(32 <= c < 127 for c in run) and \
                run[:1].isalpha():
            name = run.decode("ascii")
            break
    f.fields = [("version", ver), ("header size", hsize),
                ("logical fonts", count),
                ("logical font section", "%d bytes at %d" % (lsize, loff)),
                ("physical font section", "%d bytes at %d" % (psize, poff)),
                ("glyph program section", "%d bytes at %d" % (gsize, goff)),
                ("font name (first name in the physical font)", name),
                ("last bytes (meaning unmeasured)", blob[-5:].hex(" "))]
    f.regions += [(0, hsize, "pfr/header", True),
                  (loff, lsize, "pfr/logical", False),
                  (poff, psize, "pfr/physical", False),
                  (goff, gsize, "pfr/glyph-programs", False)]
    f.atlas_note = ("outline glyph programs are not rasterized "
                    "(implementation limitation)")
    f.name = name
    return f


# ------------------------------------------------------------ the codecs ----
def _outline(title, f, claim):
    root = OutlineNode(title, kind=outline.CONTAINER, offset=0,
                       size=len(f.blob), claim=claim,
                       grade=provenance.INF,
                       detail="%d glyphs" % len(f.glyphs),
                       fields=f.fields, obj=f)
    gnode = root.add(OutlineNode("glyphs", kind=outline.CONTAINER,
                                 detail=str(len(f.glyphs)), claim=claim,
                                 grade=provenance.INF))
    for g in f.glyphs[:2048]:
        label = ("U+%04X %s" % (g.code, _printable(g.code))
                 if g.code is not None else "glyph %d" % g.index)
        fields = [("index", g.index)]
        if g.box:
            fields.append(("box (x, y, w, h)",
                           ", ".join("%.4g" % v for v in g.box)))
        if g.named:
            fields += [(n, "%.4g" % v if isinstance(v, float) else str(v))
                       for n, v in g.named]
        else:
            fields += [
                  ("unmeasured values", ", ".join(
                      "%.4g" % v if isinstance(v, float) else str(v)
                      for v in g.extra))]
        if g.pieces:
            fields.append(("pieces", len(g.pieces)))
        gnode.add(OutlineNode(label, kind=outline.LEAF, offset=g.offset,
                              size=g.size, claim=claim, grade=provenance.INF,
                              fields=fields))
    if len(f.glyphs) > 2048:
        gnode.add(OutlineNode("... %d more glyphs" % (len(f.glyphs) - 2048)))
    if f.atlas:
        root.add(OutlineNode("atlas", kind=outline.TEXTURE,
                             offset=f.atlas[0], size=f.atlas[1], claim=claim,
                             grade=provenance.INF))
    if f.atlas_note:
        root.add(OutlineNode("atlas", kind=outline.RAW, detail=f.atlas_note,
                             grade=provenance.UNK))
    return root


def _printable(code):
    try:
        ch = chr(code)
    except (ValueError, TypeError):
        return ""
    return ch if ch.isprintable() and code >= 32 else ""


def _spans(name, f, blob):
    led = spans_mod.SpanLedger(len(blob), name)
    for off, size, owner, own in f.regions:
        if size <= 0:
            continue
        if own:
            led.own(off, size, owner, grade=provenance.INF)
        else:
            led.carry(off, size, owner, reason=spans_mod.NOT_MODELLED)
    if f.atlas and f.atlas[1] > 0:
        led.carry(f.atlas[0], f.atlas[1], "%s/atlas" % name,
                  reason=spans_mod.NOT_MODELLED,
                  detail="native texture; decoded for preview")
    return led.seal(reason=spans_mod.UNKNOWN, owner="%s/(unread)" % name)


def _validate(name, f, claim):
    c = Checker(name)
    c.error(bool(f.glyphs), "NO_GLYPHS", "no glyph records were found", claim)
    c.warn(not f.problems, "GLYPH", "; ".join(f.problems[:5]) +
           (" (and %d more)" % (len(f.problems) - 5)
            if len(f.problems) > 5 else ""), claim)
    c.count("glyphs", len(f.glyphs))
    return c.done()


class _FontCodec(Codec):
    platform = "any"
    needs_whole_file = True
    claim_id = ""
    label = ""

    def validate(self, obj, ctx=None):
        return _validate(self.name, obj, self.claim_id)

    def spans(self, obj, blob, ctx=None):
        return _spans(self.name, obj, blob)

    def outline(self, obj, ctx=None):
        return _outline(self.label, obj, self.claim_id)


@register
class CriterionFontCodec(_FontCodec):
    name = "critfont"
    weak_ext = (".bin",)
    magic = b"4.1v"
    title = "Bitmap font (Criterion)"
    claims = CRIT_CLAIMS
    claim_id = "font.crit"
    label = "Criterion bitmap font"

    def match_magic(self, blob):
        return blob is not None and bytes(blob[:4]) in CRIT_TAGS

    def sniff(self, blob):
        return self.match_magic(blob)

    def parse(self, blob, ctx=None):
        return parse_crit(blob)

    def previews(self, obj, ctx=None):
        if not obj.atlas:
            return {}
        off, size = obj.atlas
        return {preview.IMAGE: [_atlas_track("atlas", obj.blob, off, size,
                                             obj.endian == ">", obj)]}


@register
class DominatorFontCodec(_FontCodec):
    name = "domfont"
    weak_ext = (".bin",)
    title = "Bitmap font (Dominator face-name)"
    claims = DOM_CLAIMS
    claim_id = "font.dom"
    label = "Dominator bitmap font"

    def sniff(self, blob):
        return _sniff_dom(blob)

    def match(self, path=None, blob=None):
        # Content is the only claim this layout can make: it has no magic,
        # but its counts and offsets agree with each other, which no other
        # format's bytes are likely to.
        from .base import Match, MAGIC
        if blob is not None and _sniff_dom(blob):
            return Match(self, MAGIC, "face name, version 3 and section "
                                      "offsets that agree with the counts")
        return None

    def parse(self, blob, ctx=None):
        return parse_dom(blob)

    def previews(self, obj, ctx=None):
        off, size = obj.atlas
        return {preview.IMAGE: [_atlas_track("atlas", obj.blob, off, size,
                                             False, obj)]}


@register
class BurnoutOneFontCodec(_FontCodec):
    name = "b1font"
    ext = (".fnt",)
    title = "Bitmap font (Burnout 1)"
    claims = B1_CLAIMS
    claim_id = "font.b1"
    label = "Burnout 1 bitmap font"
    magic = b"\x15\x09\x00\x00"

    def parse(self, blob, ctx=None):
        if bytes(blob[:4]) == b"FPSP":
            raise BinaryError(
                "Sony PSP FPSP font, not a Burnout 1 glyph stream; its glyph "
                "layout is not decoded", 0, "font/header")
        return parse_b1(blob)

    def previews(self, obj, ctx=None):
        tracks = _b1_tracks(obj)
        return {preview.IMAGE: tracks} if tracks else {}


@register
class FntMCodec(_FontCodec):
    name = "fntm"
    ext = (".mfn",)
    magic = b"FntM"
    title = "Bitmap font (EA FntM)"
    claims = FNTM_CLAIMS
    claim_id = "font.fntm"
    label = "EA FntM bitmap font"

    def match(self, path=None, blob=None):
        # .mfn also names C++ source on Dominator discs. Only FntM owns it.
        if blob is not None and bytes(blob[:4]) != b"FntM":
            return None
        return super().match(path, blob)

    def parse(self, blob, ctx=None):
        return parse_fntm(blob)

    def validate(self, obj, ctx=None):
        rep = _validate(self.name, obj, self.claim_id)
        c = Checker(self.name)
        c.error(obj.size_word == len(obj.blob), "SIZE",
                "the size word says %d bytes; the file is %d"
                % (obj.size_word, len(obj.blob)), self.claim_id)
        return rep.extend(c.done())

    def previews(self, obj, ctx=None):
        _s, w, h = obj.image
        return {preview.IMAGE: [preview.ImageTrack(
            "atlas", width=w, height=h, rgba=fntm_rgba(obj),
            note="4-bit coverage as alpha over white", obj=obj)]}


@register
class FpspFontCodec(_FontCodec):
    """Added 2026-11-15. Until then the one held FPSP file was claimed by
    `b1font` through its `.fnt` extension and refused there."""
    name = "fpspfont"
    magic = b"FPSP"
    title = "Bitmap font (Sony FPSP)"
    claims = FPSP_CLAIMS
    claim_id = "font.fpsp"
    label = "Sony FPSP bitmap font"

    def parse(self, blob, ctx=None):
        return parse_fpsp(blob)

    def previews(self, obj, ctx=None):
        _s, w, h = obj.image
        return {preview.IMAGE: [preview.ImageTrack(
            "atlas", width=w, height=h, rgba=fpsp_rgba(obj),
            note="8-bit coverage as alpha over white", obj=obj)]}


@register
class DsPaletteCodec(_FontCodec):
    name = "dspag"
    # Weak: `dscontainer`'s `ds-gfx` owns `.pag` with the DS's other raw
    # tiles and palettes (integration 2026-10-23; both read the four 512-byte
    # files as the same 256 colors).
    weak_ext = (".pag",)
    title = "DS palette page"
    claims = PAG_CLAIMS
    claim_id = "font.dspag"
    label = "DS palette (font page)"

    def parse(self, blob, ctx=None):
        return parse_pag(blob)

    def validate(self, obj, ctx=None):
        c = Checker(self.name)
        c.count("colors", 256)
        return c.done()

    def outline(self, obj, ctx=None):
        root = OutlineNode(self.label, kind=outline.CONTAINER, offset=0,
                           size=512, claim=self.claim_id,
                           grade=provenance.INF, fields=obj.fields, obj=obj)
        for i, c in enumerate(obj.colors):
            root.add(OutlineNode("color %d" % i, offset=2 * i, size=2,
                                 grade=provenance.INF, claim=self.claim_id,
                                 detail="0x%04x" % c))
        return root

    def previews(self, obj, ctx=None):
        rgba, w, h = pag_rgba(obj)
        return {preview.IMAGE: [preview.ImageTrack(
            "palette", width=w, height=h, rgba=rgba,
            note="256 BGR555 entries as a 16 x 16 swatch", obj=obj)]}


@register
class PfrCodec(_FontCodec):
    name = "pfr"
    ext = (".pfr",)
    magic = b"PFR1"
    title = "Bitstream Portable Font Resource"
    claims = PFR_CLAIMS
    claim_id = "font.pfr"
    label = "Portable Font Resource"

    def parse(self, blob, ctx=None):
        return parse_pfr(blob)

    def validate(self, obj, ctx=None):
        c = Checker(self.name)

        c.note("NOT_RASTERIZED", obj.atlas_note, self.claim_id)
        return c.done()
