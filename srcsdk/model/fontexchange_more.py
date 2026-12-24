"""
srcsdk.model.fontexchange_more — the font layouts `tools.fontexport` reaches
through one hook (`convert`): fonts whose table or pixels live inside an
executable (Burnout 2 on every platform, Burnout 3, Revenge Xbox), and
Legends DS's tile fonts. Written 2026-11-15.

What each one is, with the evidence, because they are not equal:

**Burnout 2 NTSC-J: the Japanese font is in the executable.** `SLPS_253.51`
holds a Criterion `2rev` font at file offset 0x1D7BD0 (*observed*: the tag
there, and `codecs.bitmapfont.parse_crit` on the bytes from it checks its
hash table): 395 glyphs, codes UTF-16, no atlas in it. Its pixels are the
512 x 512 `japFont` texture of that build's `FRONTEND/GLOBAL.DIC` (a
texture no other Burnout 2 build's dictionary has). *Decoded and measured*:
laid on `japFont`, the boxes hold all of its alpha (0 pixels of ink outside,
0 empty boxes); flipped top to bottom they leave 12,951 pixels outside and 5
boxes empty. The record is the `4.1v` one (`fontexchange.from_reader`):
bearing and advance are whole pixels on 395 of 395, and offset plus box
height lands on the header's baseline (25.78 px) for A, E, H, I, 0, 1, and
the full stop. The characters: every one of the 309 distinct non-ASCII
characters in the executable's own Japanese strings (UTF-8, prefixed `JJ`)
is in the font, and the font has 8 the strings do not use (*correlated*);
20 glyphs drawn from the atlas by their codes were read by eye as those
characters (*observed*).

`FRONTEND/JAPFONT.BIN` (79 glyphs, the same `2rev` layout) is not this font
and is still not exported: its header says an atlas twice as tall as wide,
no texture in that build's `GLOBAL.DIC` (120) or `FRONTEND.PS2` (82) holds
its boxes' ink, and the executable names neither the file nor any other
font file (searched: every printable run of four or more bytes containing
"font" or ".bin"). Where its atlas is, if it exists, is *unmeasured*.

*Measured further 2026-11-15 (second pass); the paragraph above stands.*
`JAPFONT.BIN` holds no Japanese: its 79 records are A to Z, a to z, the
digits, 17 punctuation marks (with ’ and ×), and one record coded U+7A92
whose box is a 28 x 29 block at the atlas's corner. Its boxes are whole
pixels on a 128 x 256 atlas (widths in 1/128, heights in 1/256), and its
glyphs are the executable font's Latin ones drawn one pixel wider: 25 of
its 78 shared characters have the same box size there, 53 are a pixel
wider (*observed*). No held texture of that shape fits it: every 1:2
texture of every held Burnout 2 build's dictionaries and front-end
packages (217), and every exported font atlas of that shape (27), leaves
at least 19% of its ink outside the boxes and 5 boxes or more empty; the
executable holds no 128 x 256 raster record. The atlas is not on the disc
(*observed* within that search). `tools.fontexport` now says so instead of
"the atlas did not decode", and takes `--atlas` for it should one turn up.

**And the game never loads it: a dead file** (*inferred*, the same day).
`SLPS_253.51` names the seven other files of `FRONTEND/` by literal path
(`frontend/global.dic`, `frontend/frontend.ps2`, `frontend/view.ico`, and
the four `.dff`), and no string in it ends in `.bin` or `.BIN`; its format
strings build only `.dat`, `.bgd`, `.PSS`, and `iop/*.irx` names. No byte
of any of the build's 775 other files spells "japfont" in any case, ASCII
or UTF-16, except the texture name `japFont` (in the executable and in
`GLOBAL.DIC`), which is the 512 x 512 texture the executable's own font
draws on. So nothing on the disc names JAPFONT.BIN.

**Burnout 3: every font is in the executable.** No held Burnout 3 build
has a font file; each executable compiles in Criterion fonts tagged `3rev`
(a tag new here, `2rev`'s record layout), each followed by a texture record
whose raster holds its atlas and whose name says which it is: GlobalFont,
HeadFont, and SmallFont (PS2 and Xbox, retail, prototypes, and demos;
HeadFont is a display face of about 30 capitals), and JapanFont and
JapanHeadFont in the NTSC-J build. *Decoded and measured* over the game
executables of all 21 held Burnout 3 builds, and Revenge's 7 Xbox ones
(`tests/test_fontexport_more`): every font's boxes leave no ink outside on
PS2 (4-bit rasters) and at most a soft DXT edge on Xbox (up to 310 pixels),
no box is empty, and flipped they leave thousands outside.
The NTSC-J build's first font (838 glyphs) has no texture after it; its
atlas is `EAJapanFont` in `DATA/FRONTEND.TXD` (0 pixels outside, 0 empty;
flipped, 9,094 and 38), so that executable needs `--atlas`. The codes are
UTF-16 and are what the game's text uses (*correlated*): the 155 distinct
characters of NTSC-U `GLOBALUS.BIN`'s 4,006 strings are all in GlobalFont
and in SmallFont, and of NTSC-J `GLOBALJA.BIN`'s 745 all but one (U+6B73)
are in JapanFont. Burnout Revenge's Xbox executables carry one more such
font (`4.1v`, with its atlas inside, named Small).

**Burnout Legends PSP: seven fonts in `BOOT.BIN`** (added 2026-11-15, second
pass). Tagged `4rev`, with a layout of their own (`codecs.bitmapfont`
`LAYOUTS["32c"]`: records from 0x228), the same record and the same codes
(UTF-16). Six are followed, within 0x100 bytes, by a PSP raster record
(`model.gen23raster.psp_rgba`, T4) and its name: JapanFont, GlobalFont,
HeadFont, SmallFont, HUDFont, KoreaFont. *Decoded and measured* on the 7
held executables that are not placeholders (`tests/test_fontexport_psp`):
no ink outside any box on any of them; one box empty per font at most, a
code-0 tail record; flipped, thousands of pixels fall outside. The record's floats read as
elsewhere (`fontexchange.from_reader`): on the NTSC-U v2.00 executable the
x bearing and advance are whole pixels on every record of the six fonts,
and the y offset plus the box's height of A, E, H, I, 0, 1, and the full
stop lands on one row on five of the six fonts (the digits-only HUDFont's
0 and 1 end a pixel apart), the header's baseline (19.17 px on
GlobalFont, as `metrics[2]` x `H / metrics[1]` gives; *observed*). Unlike
`4.1v`, those y offsets are not whole pixels. The first
font (812 or 813 glyphs, kana and kanji) has no raster after it, and no
texture of the build's three `.txd` files holds its ink (searched: every
texture of the header's shape; *observed*), so it is left out with a note:
where its atlas is, is *unmeasured*.
Searched further the same day: the executable pairs its six other fonts
with their rasters in a table of (font, raster, flags) at file 0x36AC90
(NTSC-U v2.00), and the font-set code from address 0x3A364 (file offset
= address + 0x80) loads the same pairs by address (*observed* in the MIPS
code); the first font is in neither, and its address appears once, stored
by code (address 0x3A470)
into a font-set structure beside the Global, Small, Head, and Korea fonts.
It is a smaller cut of the JapanFont face (its em 26.24 to JapanFont's
22.08 per atlas width, and 299 of its shared boxes 0.842 of the size) on
a 512 x 512 atlas of its own. No square PSP raster record of 256, 512, or
1024 pixels in the 838 files of the NTSC-U v2.00 or the Asia build (153
per build), and no texture of the three `.txd` files at any shape, holds
its boxes' ink (*proven negative* over that space).
Widened the same night to all ten held Legends PSP builds (the demo, the
prototype, Asia, Korea, both NTSC-J, both NTSC-U, both PAL): no fit in any;
the Japanese discs hold the same data files as the NTSC-U v2.00 one, at
the same sizes (only the executables and `upload.dat` differ). The font is
stored on a language-conditional path (*decoded* from the MIPS code): the
font-set function at 0x3A2D0 switches on a game language that 0x8C2C
returns, and only the value 2 stores it; 2 is what the PSP system language
Japanese maps to (the jump table at 0x2AACD0, after a call that asks the
system parameter with id 8). 0x8C2C reads a setting at +0x2F3B4 of its
argument first: 2 forces language 2, 4 forces 7, 5 forces 0, 1 and 3 take
the system language but turn 2 and 7 into 0, and any other value passes
the system language through; which setting each SKU holds is
*unmeasured*. So the font is meant for Japanese play, and neither held
Japanese build carries an atlas for it. And the
game's Japanese text (`Globalja.bin`, 3,762 strings, 657 distinct
non-ASCII characters) needs 227 characters this font lacks, against 1
for JapanFont (*correlated*): it is not the face the Japanese text is
drawn in. Writing these back is not done
(`model.fontimport` refuses fonts inside executables).

**Burnout 2 Xbox and GameCube retail: the `impact2` atlas is in the
executable.** On Xbox, `default.xbe` carries a RenderWare texture-native
chunk named `impact2` (*observed* at 0x2DB300 in both regions' retail
executables; DXT5, 256 x 256, decoded by `codecs.rwtexture`). On GameCube,
`main.dol` carries it raw, after a 16-byte head `u32 byte count, u32 width,
u32 height, u32 bits per pixel` padded with 0xCC to 32 bytes (*observed*:
the DOL's texture-name list ends `... bmedal, impact2, b2logo`, and the only
two such heads are a 256 x 256 8-bit picture and a 256 x 128 16-bit one, in
that order). The 8 bits are GX IA4, alpha in the high nibble (*inferred*:
read so, the tables' boxes leave 5 pixels of 28,998 outside and none empty;
read with the nibbles the other way round, or the byte whole as I8, they do
not, `tests/test_fontexport_more`). The 2003-03-28 Xbox prototype still
keeps `impact2` in `Frontend/global.dic`, so `--atlas` serves it as on PS2.

**Legends DS tile fonts.** Each `.chr` is the `0x12345678` LZSS container
(`codecs.dscontainer`): 256 colors, then 8x8 tiles at 8 bpp. A glyph is
`cols x rows` consecutive tiles, row-major, which is how the DS lays out a
sprite in one-dimensional mapping (*inferred* from the pictures: so read,
strokes continue across every tile seam; read any other way they break,
which the test measures). Palette index 0 is transparent, as it is for every
DS sprite.

* `menus/smallfont.chr`: 85 glyphs of 16 x 16. **It is `font8x16.raw`'s face
  in `font8x16.raw`'s cell order**: cropped to its ink, glyph k is pixel for
  pixel the same shape as `font8x16.raw` cell k on 85 of 85 (*observed*;
  shifted one cell along, on 4, icons drawn like their neighbor). So the
  game's character lookup for `font8x16.raw` (`--arm9`, `--region`) names
  its characters too (*correlated*). The ARM9 binary holds two more 256-byte lookups beside that
  one (NTSC-U 0x85718 and 0x85818); which font each serves is *unmeasured*,
  and 0x85818 differs from `font8x16.raw`'s on '+', '#', and the trademark
  sign only.
* `menus/bigfont.chr` (76 glyphs of 16 x 16), `overlay/ig_big_font.chr` (73
  of 8 x 16) and `overlay/ig_small_font.chr` (77 of 8 x 8): exported with
  their glyphs numbered and **unmapped**. By eye they hold the same kind of
  set (A to Z, digits, accented capitals, punctuation), but no measurement
  ties a cell to a character: the shape comparison that settles
  `smallfont.chr` finds nothing (other faces), and the one lookup whose
  layout fits `bigfont.chr` (0x85718, read four tiles a glyph) disagrees
  with its picture, which has no '0'.

*Mapped since 2026-11-15; the bullets above are kept as first written.*
The three are in font8x16's cell order too, measured by ink size rather
than shape (`DS_CELL_MAPS`, `tests/test_fontexport_more`): ig_big_font and
ig_small_font cell for cell over the 72 character cells, bigfont the same
with font8x16's '0' left out (it has none; '1' is its glyph 26). So
font8x16's lookup names their characters (*correlated*), and their icons
stay unmapped. Which lookup the game's code uses for each is not read from
the code: the ARM9 holds three one-line functions, each indexing one of
the three 256-byte tables, and their callers were found (HUD code calls
the 0x85918 one) but not traced to a sheet. There are no overlays to look
in: both ARM9 and ARM7 overlay tables are empty and the ARM9 is not
compressed (its module parameters state no compressed end; *observed*).

`game_data/menus/menufont.raw` (and its `.pag`) is a dead file
(*inferred*): every other font file is named in the ARM9 by a literal path
(`game_data\\menus\\bigfont.chr` and so on, each with a word pointing at
it), and no byte of the ARM9, the ARM7, or any of the 721 files of either
DS build spells "menufont" in ASCII or UTF-16 except the cartridge's own
file-name table. With no overlays, no other code exists to load it.

The advance of a DS tile glyph is the rightmost ink column plus one: a
stand-in, *inferred* from nothing but the picture; the game's spacing for
these fonts is not decoded. The baseline is *unmeasured* (the cell height
stands in).

Stdlib-only.
"""
import os
import re
import struct

from . import b2font, fontexchange, fontpair

#: Criterion font tags searched for inside an executable.
CRIT_TAGS = (b"2rev", b"3rev", b"4rev", b"4.1v", b"v1.4")
ATLAS_LABELS = ("impact", "impact2")
#: The GameCube head's padding byte, and the alignment it pads to.
GC_PAD, GC_ALIGN = 0xCC, 32
#: Legends DS tile fonts: path suffix -> (glyph columns, rows in tiles,
#: glyphs a sheet row, how a glyph maps to a `font8x16.raw` cell, so that
#: that font's lookup names it). The last was a bool (only smallfont
#: mapped) until 2026-11-15; `DS_CELL_MAPS` says what each name means.
DS_CHR_FONTS = {
    "game_data/menus/smallfont.chr": (2, 2, 8, "same"),
    "game_data/menus/bigfont.chr": (2, 2, 8, "no-zero"),
    "game_data/overlay/ig_big_font.chr": (1, 2, 16, "same-72"),
    "game_data/overlay/ig_small_font.chr": (1, 1, 16, "same-72"),
}


def _no_zero(g):
    """bigfont has no '0': its cells are font8x16's with cell 26 left out,
    up to the '/' (font8x16 cell 71); its last five are icons."""
    if g < 26:
        return g
    return g + 1 if g + 1 <= 71 else None


#: Glyph index -> font8x16 cell, per kind. *Correlated* (2026-11-15,
#: `tests/test_fontexport_more`): over the 72 character cells, each sheet's
#: cropped ink width and height correlate with font8x16's in that order
#: (r = 1.00 / 1.00 smallfont; 0.83 / 0.88 ig_big_font; 0.75 / 0.94
#: ig_small_font; 0.94 / 0.83 bigfont with its '0' left out) and not
#: shifted one cell (r 0.45 / 0.67 at most). Cells 72 and up are icons
#: (stars, a disc, arrows) and stay unmapped, except on smallfont, whose
#: shapes match font8x16's own icons one for one.
DS_CELL_MAPS = {
    "same": lambda g: g,
    "same-72": lambda g: g if g < 72 else None,
    "no-zero": _no_zero,
}


class Track(object):
    """The little of a `core.preview.ImageTrack` a conversion reads."""

    def __init__(self, label, width, height, rgba, note=""):
        self.label = label
        self.width = width
        self.height = height
        self.rgba = bytes(rgba)
        self.note = note
        self.viewable = bool(rgba) and width > 0 and height > 0


# ----------------------------------------------- fonts inside an executable --
def record_count(font):
    """How many of a Criterion font's records are its own when nothing after
    them is zero: the records in bucket order (`code % 128` never falls),
    then the default glyph if it is the next one.

    A font in a file ends at its atlas or at an all-zero record; one compiled
    into an executable is followed by its atlas's raster record, which the
    reader would go on taking for glyphs (*observed*: Burnout 3 NTSC-J's
    first font read as 1,642 records, of which 837 are in bucket order and
    the rest are the next font and its pixels). On the 64 fonts found in
    held executables the default glyph is the record after the last
    bucket's (*observed*), so it is counted when it is there."""
    stride = font.glyphs[0].size if font.glyphs else 32
    last, n = -1, 0
    for g in font.glyphs:
        if g.code % 128 < last:
            break
        last, n = g.code % 128, n + 1
    if n < len(font.glyphs) and getattr(font, "default", None) == \
            getattr(font, "records_at", 0x220) + n * stride:
        n += 1
    return n


def embedded_crit(blob):
    """`[(offset, codecs.bitmapfont.Font)]`: Criterion fonts compiled into an
    executable (not at its first byte, where the file is itself a font),
    each read from its own records' bytes. A font that carries its atlas
    keeps `atlas` as its offset from the font's tag."""
    from ..codecs import bitmapfont
    blob = bytes(blob)
    if blob[:4] in bitmapfont.CRIT_TAGS:
        return []
    out = []
    for tag in CRIT_TAGS:
        at = blob.find(tag)
        while at != -1:
            if at % 4 == 0 and at:
                try:
                    font = bitmapfont.parse_crit(blob[at:])
                except bitmapfont.REFUSED:
                    font = None
                if font is not None and font.glyphs:
                    atlas = font.atlas
                    n = record_count(font) if not atlas else len(font.glyphs)
                    end = font.records_at + n * font.glyphs[0].size
                    if atlas:
                        own = bitmapfont.parse_crit(blob[at:at + atlas[0]]
                                                    + b"\0" * 64)
                        own.atlas = atlas
                    else:
                        own = bitmapfont.parse_crit(blob[at:at + end])
                    out.append((at, own))
            at = blob.find(tag, at + 1)
    return sorted(out, key=lambda pair: pair[0])


#: How far past an embedded font's last record its atlas's raster record is
#: looked for (observed: 0x60 to 0x80 on every hit).
ATLAS_REACH = 0x100
_NAME = re.compile(rb"([A-Za-z][A-Za-z0-9_]{3,31})\0")


def embedded_atlas(blob, at, font):
    """The atlas of a Criterion font compiled into an executable, as a
    `Track` named after the texture name stored with it, or None.

    A font that states its atlas offset (`4.1v`) is read there. One that
    does not (`2rev`, `3rev`) is followed in Burnout 3's executables by a
    texture record: its raster record starts within `ATLAS_REACH` bytes of
    the last glyph record, and the texture's name (GlobalFont, HeadFont,
    SmallFont, JapanFont, JapanHeadFont) follows it (*observed*). The first
    PS2 or Xbox raster record there that decodes to a power-of-two picture
    is taken; that it is the font's is what the test measures (the boxes
    hold its ink)."""
    from ..codecs import bitmapfont
    from . import gen23raster
    blob = bytes(blob)
    if font.atlas:
        start = at + font.atlas[0]
        offsets = [start]
    else:
        start = at + len(font.blob)
        offsets = range(start, min(len(blob) - 16, start + ATLAS_REACH), 4)
    for off in offsets:
        if struct.unpack_from("<I", blob, off)[0] not in (
                0, gen23raster.XBOX_COMMON) and \
                gen23raster.family(blob, off) != gen23raster.PSP:
            continue
        try:
            rgba, w, h, fmt = bitmapfont.native_rgba(blob, off,
                                                     len(blob) - off)
        except bitmapfont.REFUSED + (IndexError,):
            continue
        if w not in (64, 128, 256, 512, 1024) or \
                h not in (64, 128, 256, 512, 1024):
            continue
        named = _NAME.search(blob, start, off + 0x200)
        label = named.group(1).decode("ascii") if named else "font-%x" % at
        return Track(label, w, h, rgba, "%s raster record compiled into the "
                     "executable at 0x%x" % (fmt, off))
    return None


def crit_score(font, width, height, rgba, flip=False):
    """`(ink pixels, ink outside every box, drawn boxes with no ink)` for a
    Criterion font's fractional boxes laid on a picture; `flip` turns the
    boxes upside down (the control)."""
    mask = bytearray(width * height)
    empty = 0
    for g in font.glyphs:
        u, v, w, h = g.box
        if u < 0 or not w or not h:
            continue
        x0, x1 = u * width, (u + w) * width
        y0, y1 = v * height, (v + h) * height
        if flip:
            y0, y1 = height - y1, height - y0
        ink = 0
        for y in range(max(0, int(y0)), min(height, int(y1 + 0.999))):
            row = y * width
            for x in range(max(0, int(x0)), min(width, int(x1 + 0.999))):
                mask[row + x] = 1
                ink += rgba[(row + x) * 4 + 3] > 0
        empty += not ink
    total = outside = 0
    for i in range(width * height):
        if rgba[i * 4 + 3]:
            total += 1
            outside += not mask[i]
    return total, outside, empty


def pick_atlas(font, tracks):
    """The one texture of `tracks` whose ink the font's boxes hold, or a
    `ValueError` saying why there is not exactly one.

    The table names no texture, so the pixels are found by what the boxes
    hold: every drawn box has ink and under 1% of the ink lies outside the
    boxes. Only textures whose shape the header implies are tried (its
    first two metrics are the atlas's width and height over the em, so
    their ratio is the atlas's) and whose em comes to 8 pixels or more."""
    import struct as _struct
    m0, m1 = _struct.unpack_from(font.endian + "2f", font.blob, 8)
    if not (m0 > 0 and m1 > 0):
        raise ValueError("the font's header gives no atlas shape")
    found = []
    for t in tracks:
        if not getattr(t, "viewable", False) or t.label.lower() in ATLAS_LABELS:
            continue
        if abs(t.width / float(t.height) - m0 / m1) > 1e-3 or t.width / m0 < 8:
            continue
        total, outside, empty = crit_score(font, t.width, t.height, t.rgba)
        if total and not empty and outside * 100 < total:
            found.append(t)
    if len(found) != 1:
        raise ValueError("%s texture in the dictionary holds this table's "
                         "ink" % ("no" if not found else "more than one"))
    return found[0]


def _rw_atlas(blob):
    """Xbox: a RenderWare texture-native chunk named impact or impact2."""
    from ..bin import rwchunk
    from ..codecs import rwtexture
    at = blob.find(b"\x15\x00\x00\x00")
    while at != -1:
        if at % 4 == 0 and at + 24 <= len(blob):
            size, version, child = struct.unpack_from("<3I", blob, at + 4)
            if child == 1 and 64 < size <= len(blob) - at - 12 \
                    and version & 0xFFFF == 0xFFFF:
                try:
                    decoded = rwtexture.decode_all(
                        rwchunk.parse_stream(blob[at:at + 12 + size]))
                except (ValueError, struct.error, IndexError, KeyError):
                    decoded = []
                for t in decoded:
                    if t is not None and (t.name or "").lower() in ATLAS_LABELS:
                        return Track(t.name, t.width, t.height, t.rgba(),
                                     "a RenderWare texture compiled into the "
                                     "executable at 0x%x" % at)
        at = blob.find(b"\x15\x00\x00\x00", at + 1)
    return None


def gc_heads(blob, width, height):
    """GameCube: `[(head offset, pixel offset)]` of every 8-bit picture of
    the given size stored raw after a `{bytes, width, height, bits}` head."""
    want = struct.pack(">4I", width * height, width, height, 8)
    out = []
    at = blob.find(want)
    while at != -1:
        pixels = (at + 16 + GC_ALIGN - 1) // GC_ALIGN * GC_ALIGN
        if at % 4 == 0 and set(blob[at + 16:pixels]) <= {GC_PAD} \
                and pixels + width * height <= len(blob):
            out.append((at, pixels))
        at = blob.find(want, at + 1)
    return out


def _gc_atlas(blob, raster):
    from ..codecs import gctpl
    heads = gc_heads(blob, *raster)
    if len(heads) != 1:
        return None
    at, pixels = heads[0]
    return Track("impact2", raster[0], raster[1],
                 gctpl.ia4_rgba(blob, pixels, raster[0], raster[1]),
                 "GX IA4 compiled into the executable at 0x%x" % pixels)


def atlas_in_executable(blob, tables):
    """The Burnout 2 front-end font atlas an Xbox or GameCube executable
    carries itself, or None."""
    blob = bytes(blob)
    if not tables:
        return None
    if all(t.endian == ">" for t in tables):
        return _gc_atlas(blob, tuple(tables[0].raster))
    return _rw_atlas(blob)


def _dictionary(path):
    from ..codecs import base as codec_base
    with open(path, "rb") as handle:
        blob = handle.read()
    codec = codec_base.identify(path, blob)
    if codec is None:
        return []
    obj = codec.parse(blob, codec_base.Context(source=path))
    return [t for t in codec.previews(obj).get("image", [])
            if getattr(t, "viewable", False)]


def from_embedded_crit(font, offset, track, face, blob):
    """A Criterion font compiled into an executable, on its atlas."""
    out = fontexchange.from_reader(font, track, face)
    out.native = dict(out.native, executable_offset=offset,
                      atlas=track.label,
                      codes="the record's UTF-16 code: what the game's text "
                            "decodes to")
    out.source = dict(fontexchange._source(font.blob),
                      executable=fontexchange._source(blob))
    return out


def executable(blob, atlas=None):
    """`[(name, Font)]` for an executable this module completes, or None to
    leave it to `tools.fontexport` as before.

    Completed: a Burnout 2 Xbox or GameCube retail executable named alone,
    whose `impact2` it carries; any executable holding Criterion fonts of
    its own (Burnout 3 on PS2 and Xbox, Revenge on Xbox, Burnout 2 NTSC-J),
    each on the atlas compiled after it or, failing that, the texture of
    the dictionary `atlas` whose ink its boxes hold. Burnout 2's tables on
    PS2 still need `--atlas` for `impact2`, as before."""
    tables = b2font.find(blob)
    embedded = embedded_crit(blob)
    if not tables and not embedded:
        return None
    tracks = _dictionary(atlas) if atlas else []
    fonts = []
    if tables:
        if atlas:
            picked = [t for t in tracks if t.label.lower() in ATLAS_LABELS]
            track = picked[0] if picked else None
        else:
            track = atlas_in_executable(blob, tables)
        if track is None or (atlas and not embedded):
            return None
        for n, table in enumerate(tables):
            face = "%s-%d" % (track.label.lower(), n)
            fonts.append((face, fontexchange.from_b2(table, track, face,
                                                     blob)))
    skipped = []
    for offset, font in embedded:
        own = embedded_atlas(blob, offset, font)
        if own is None and tracks:
            # Since 2026-11-15 a font no texture of the named dictionary
            # holds is left out with a sentence, and the executable's other
            # fonts are still exported (Legends PSP: the first of its seven
            # has no atlas in any held file). Until then it refused them all.
            try:
                own = pick_atlas(font, tracks)
            except ValueError as exc:
                skipped.append(
                    "the Criterion font at 0x%x (%d glyphs) is not exported: "
                    "no atlas is compiled after it, and %s"
                    % (offset, len(font.glyphs), exc))
                continue
        if own is None:
            raise ValueError("this executable holds a Criterion font at 0x%x "
                             "whose pixels are a texture of a front-end "
                             "dictionary: name it with --atlas" % offset)
        fonts.append((own.label, from_embedded_crit(font, offset, own,
                                                    own.label, blob)))
    if not fonts and skipped:
        raise ValueError(skipped[0])
    out = Converted(fonts)
    out.skipped = skipped
    return out


class Converted(list):
    """`[(name, Font)]`, and `skipped`: a sentence per font left out."""
    skipped = ()


# ------------------------------------------------- Legends DS tile fonts ----
def ds_chr_kind(path):
    """The `DS_CHR_FONTS` row for a path, or None."""
    low = path.replace("\\", "/").lower()
    for suffix, row in DS_CHR_FONTS.items():
        if low.endswith("/" + suffix) or low == suffix:
            return row
    return None


def ds_glyph_indices(tiles, glyph, cols, rows):
    """A glyph's palette indices, `(cols * 8) x (rows * 8)`, row-major: its
    tiles taken `cols x rows` in a row, as the DS lays out a sprite."""
    from ..codecs import dscontainer as dc
    w = cols * 8
    out = bytearray(w * rows * 8)
    for k in range(cols * rows):
        vals = dc.tile_pixels(tiles, glyph * cols * rows + k, 8)
        tx, ty = (k % cols) * 8, (k // cols) * 8
        for y in range(8):
            out[(ty + y) * w + tx:(ty + y) * w + tx + 8] = bytes(
                vals[y * 8:y * 8 + 8])
    return bytes(out)


def ds_seam_breaks(tiles, count, cols, rows, order="row"):
    """Of the pixel pairs that face each other across a glyph's inner tile
    seams, the share where one is ink and the other is not. Low when the
    tiles are put together the way they were drawn; `order="column"` puts
    them column-major (the control)."""
    from ..codecs import dscontainer as dc
    per = cols * rows
    if per == 1:
        return 0.0
    pairs = breaks = 0
    for g in range(count // per):
        cells = {}
        for k in range(per):
            pos = (k % cols, k // cols) if order == "row" else \
                (k // rows, k % rows)
            cells[pos] = dc.tile_pixels(tiles, g * per + k, 8)
        for (cx, cy), vals in cells.items():
            right = cells.get((cx + 1, cy))
            below = cells.get((cx, cy + 1))
            for y in range(8):
                if right is not None:
                    a, b = vals[y * 8 + 7] != 0, right[y * 8] != 0
                    pairs += a or b
                    breaks += a != b
            for x in range(8):
                if below is not None:
                    a, b = vals[56 + x] != 0, below[x] != 0
                    pairs += a or b
                    breaks += a != b
    return breaks / float(pairs) if pairs else 0.0


def from_ds_chr(blob, path, ds_lookup=None, face=None):
    """A Legends DS tile font (`DS_CHR_FONTS`): the `.chr` file's bytes, its
    path (which says the glyph size), and `font8x16.raw`'s 256-byte lookup
    when held and the font is in that font's cell order."""
    from ..codecs import dscontainer as dc
    kind = ds_chr_kind(path)
    if kind is None:
        raise ValueError("no Legends DS tile font is known at this path")
    cols, rows, per_row, cell_map = kind
    mapped = cell_map is not None
    cell_of = DS_CELL_MAPS[cell_map] if mapped else (lambda g: None)
    model = dc.parse_chr(blob, ".chr")
    payload = model.payload
    if payload.kind != "tiles" or payload.bpp != 8:
        raise ValueError("this .chr does not hold 8-bpp tiles")
    colors = dc.palette(payload.data, 0)
    tiles = payload.data[dc.PALETTE_BYTES:]
    count = payload.count // (cols * rows)
    gw, gh = cols * 8, rows * 8
    width = per_row * gw
    height = (count + per_row - 1) // per_row * gh
    rgba = bytearray(width * height * 4)
    glyph_indices = []
    for g in range(count):
        idx = ds_glyph_indices(tiles, g, cols, rows)
        glyph_indices.append(idx)
        x0, y0 = (g % per_row) * gw, (g // per_row) * gh
        for y in range(gh):
            for x in range(gw):
                v = idx[y * gw + x]
                if v:                  # index 0 is transparent on the DS
                    at = ((y0 + y) * width + x0 + x) * 4
                    rgba[at:at + 4] = colors[v]
    face = face or os.path.splitext(os.path.basename(path))[0]
    page = fontpair.Page(fontexchange._safe(face), width, height, bytes(rgba))
    bytes_of = {}
    if ds_lookup is not None and mapped:
        if len(ds_lookup) != 256:
            raise ValueError("the DS character lookup is 256 bytes; got %d"
                             % len(ds_lookup))
        for byte in range(0x21, 0x100):
            # As in `fontexchange.from_ds_sheet`: 0 is both 'A' and "no
            # glyph", so only the letters claim it.
            if ds_lookup[byte] == 0 and byte not in (0x41, 0x61):
                continue
            if byte in fontexchange.UNDEFINED_1252:
                continue
            bytes_of.setdefault(ds_lookup[byte], []).append(byte)
    glyphs = []
    for g, idx in enumerate(glyph_indices):
        right = 0
        for y in range(gh):
            for x in range(gw - 1, right - 1, -1):
                if idx[y * gw + x]:
                    right = x + 1
                    break
        cell = cell_of(g)
        mapped_bytes = bytes_of.get(cell, []) if cell is not None else []
        code = (ord(bytes([mapped_bytes[0]]).decode("cp1252"))
                if mapped_bytes else None)
        glyphs.append(fontpair.Glyph(
            index=g, code=code, page=0, x=float((g % per_row) * gw),
            y=float((g // per_row) * gh), width=float(gw), height=float(gh),
            xoffset=0.0, yoffset=0.0, xadvance=float(right),
            native={"bytes": mapped_bytes,
                    "advance": "inferred stand-in: the rightmost ink column "
                               "plus one; the game's spacing is not decoded"}))
    if not mapped:
        lookup = "none: no measurement ties a cell to a character"
    elif ds_lookup is None:
        lookup = "not held (font8x16.raw's lookup names these cells)"
    elif cell_map == "same":
        lookup = "font8x16.raw's, which shares this font's cell order"
    else:
        lookup = ("font8x16.raw's, through this sheet's cell order (%s; "
                  "correlated by ink size, not read from the game's code)"
                  % cell_map)
    return fontpair.Font(
        face=face, size=gh, line_height=float(gh), base=float(gh),
        pages=[page], glyphs=glyphs, kernings=[], layout="ds-chr-font",
        native={"ink": "light", "glyph_tiles": [cols, rows],
                "lookup": lookup, "base": "unmeasured"},
        source=fontexchange._source(blob))


# ------------------------------------------------------------- the hook -----
#: First bytes of a TrueType or OpenType file.
SFNT_TAGS = (b"\x00\x01\x00\x00", b"OTTO", b"true")


def convert(path, blob, atlas=None, ds_lookup=None):
    """`[(name, Font)]` when this module converts the file, else None. Two
    outline fonts are refused with a sentence of their own: a TrueType file
    (Revenge's `EACN/05_BODY.TTF`, `05_TITLE.TTF`) is already the editable
    form, and a Bitstream PFR (`05_BODY.PFR`) is outlines this SDK does not
    rasterize."""
    head = bytes(blob[:4])
    if head in SFNT_TAGS and path.lower().endswith((".ttf", ".otf")):
        raise ValueError("this is already a TrueType font, which font tools "
                         "open as it is: use the file itself; there is "
                         "nothing to convert")
    if head == b"PFR1":
        raise ValueError("a Bitstream PFR outline font: its glyph programs "
                         "are not rasterized here (implementation "
                         "limitation), so there is no bitmap to export")
    kind = ds_chr_kind(path)
    if kind is not None and bytes(blob[:4]) == b"\x78\x56\x34\x12":
        face = os.path.splitext(os.path.basename(path))[0]
        return [(face, from_ds_chr(blob, path, ds_lookup, face))]
    return executable(blob, atlas)
