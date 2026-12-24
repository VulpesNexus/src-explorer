"""
srcsdk.model.dsfontimport — an edited font pair written back into Legends DS.

The return path of `model.fontexchange.from_ds_sheet` (`font8x16.raw`) and
`model.fontexchange_more.from_ds_chr` (the LZSS tile fonts). Written
2026-11-15. No file I/O: a caller reads and writes.

**Pixels are palette indices.** Both layouts store one palette index per
pixel and keep the palette elsewhere (`font8x16.pag`, or the 256 colors at
the head of a `.chr`'s payload), so a picture goes back as indices: a pixel
that still shows what the file's picture shows keeps the file's index; a
painted one takes the palette entry of its exact color, else the nearest
(from entry 1: index 0 is what the DS draws transparent), and a pixel made
fully transparent takes index 0. The palette itself is not written.

**`font8x16.raw` (`sheet_write`).** The sheet's 88 cells are fixed: a box
cannot move or grow and the sheet cannot gain cells (what size the game
loads is unmeasured). The character mapping is the game's 256-byte lookup
in the ARM9 binary (`lookup_at`): giving a cell another character sets the
lookup's entry for that character's Windows-1252 byte to the cell, and sets
the byte it had before to 0, which is what the table holds for the bytes it
does not draw (89 of the 223 bytes from 0x21 hold 0 in both held builds,
'A' and 'a' among them, observed). A cell that draws nothing (85 to 87 on
the held sheet) can be drawn and given a character: that is how a glyph is
added here. Two limits follow from 0 doubling as cell 0: no byte can be
sent to cell 0 ('A') other than the two that are, and cell 0 cannot be
given another character. The advance is the game's rule from the ink and
is not stored, so an edited advance is not written (the notes say so).

**The tile fonts (`chr_write`).** `smallfont.chr`, `bigfont.chr`,
`ig_big_font.chr` and `ig_small_font.chr`: the pixels only. The payload is
re-encoded with `model.dslzss`, Okumura's encoder, which gives back every
held container's stream byte for byte (`tests/test_dsfontimport`), so an
unedited file is unchanged and an edited one is encoded the way the game's
files were. The glyph count is the tile count, whose limit in the game is
unmeasured, so glyphs are neither added nor removed; the characters are not
in the file (`smallfont.chr` shares `font8x16.raw`'s lookup by cell order,
correlated), so they are changed through that sheet.

A written file that reads back proves the reader and the writer agree, not
that the console accepts it: nothing here has run on a DS.
"""
import struct

from . import fontexchange, fontexchange_more
from .fontimport import FontRefused, _n

#: Where the menu text drawer's lookup sits in the ARM9 binary, by region
#: (RAM address minus 0x02000000), as `tools.fontexport.DS_LOOKUP_AT`.
LOOKUP_AT = {"ntsc-u": 0x85918, "pal": 0x85938}
SHEET_WIDTH, CELL = 128, 16
_EPS = 1e-6


def _has_signature(table):
    """'A' to 'Z' send to cells 0 to 25 and '0' to '9' to 26 to 35."""
    return (len(table) == 256 and table[0x41:0x5B] == bytes(range(26))
            and table[0x30:0x3A] == bytes(range(26, 36)))


def lookup_at(arm9):
    """`(offset, region)` of `font8x16.raw`'s lookup in an ARM9 binary.

    Each held build's lookup is the only one of the two offsets that holds
    the signature (`_has_signature`; observed on the NTSC-U and PAL ARM9).
    The binary holds two more tables with the signature (0x200 and 0x100
    before it) that serve other fonts, unmeasured, so the signature alone
    does not find it."""
    found = [(at, region) for region, at in sorted(LOOKUP_AT.items())
             if _has_signature(bytes(arm9[at:at + 256]))]
    if len(found) != 1:
        raise FontRefused(
            "this ARM9 binary does not hold font8x16.raw's character lookup "
            "where the NTSC-U or PAL retail build keeps it; name the ARM9 of "
            "the build the font came from (.srcsdk/rom-regions/arm9.bin)")
    return found[0]


def _byte(code):
    """The Windows-1252 byte of a character, or None."""
    try:
        raw = chr(code).encode("cp1252")
    except (UnicodeEncodeError, ValueError, TypeError):
        return None
    return raw[0] if len(raw) == 1 and raw[0] >= 0x21 else None


def _distance(a, b):
    return sum((a[i] - b[i]) ** 2 for i in range(3))


def requantize(indices, old_rgba, new_rgba, colors):
    """`(indices, inexact pixels)`: a painted picture back as palette
    indices; a pixel that shows what it showed keeps its index."""
    out = bytearray(indices)
    exact, nearest, inexact = {}, {}, 0
    for i, color in enumerate(colors):
        if i:
            exact.setdefault(bytes(color[:3]), i)
    for i in range(len(indices)):
        at = i * 4
        new = new_rgba[at:at + 4]
        if new == old_rgba[at:at + 4]:
            continue
        if new[3] == 0:
            out[i] = 0
            continue
        key = bytes(new[:3])
        if key in exact:
            out[i] = exact[key]
            continue
        if key not in nearest:
            nearest[key] = min(range(1, len(colors)),
                               key=lambda k: _distance(key, colors[k]))
        out[i] = nearest[key]
        inexact += 1
    return bytes(out), inexact


def _boxes(font, ref, mine, theirs):
    page = font.pages[0]
    if len(font.pages) != 1 or (page.width, page.height) != (
            ref.pages[0].width, ref.pages[0].height):
        raise FontRefused("the file's picture is %d x %d and the pair's is "
                          "%d x %d; its size is fixed"
                          % (ref.pages[0].width, ref.pages[0].height,
                             page.width, page.height))
    added = sorted(set(mine) - set(theirs))
    removed = sorted(set(theirs) - set(mine))
    if added or removed:
        raise FontRefused(
            "the pair has %s and the file %s: this font's cells are fixed "
            "(capability gap: what size the game loads is unmeasured). To "
            "give a character a new glyph, draw it in a cell that draws "
            "nothing and give that cell's line the character's id"
            % (_n(len(mine), "glyph", "glyphs"),
               _n(len(theirs), "glyph", "glyphs")))
    notes, advances = [], 0
    for i, g in mine.items():
        old = theirs[i]
        if any(abs(getattr(g, k) - getattr(old, k)) > _EPS
               for k in ("x", "y", "width", "height")):
            raise FontRefused("glyph %d's box was moved or resized; this "
                              "font's cells are fixed, so draw inside the "
                              "cell instead" % i)
        if any(abs(getattr(g, k) - getattr(old, k)) > _EPS
               for k in ("xoffset", "yoffset", "xadvance")):
            advances += 1
    if advances:
        notes.append("%s an edited offset or advance; this font stores "
                     "neither (the advance comes from the ink), so they were "
                     "not written" % _n(advances, "glyph has", "glyphs have"))
    if font.kernings:
        notes.append("%s ignored: this font has none"
                     % _n(len(font.kernings), "kerning pair", "kerning pairs"))
    return notes


def _sheet_track(blob, colors):
    width, height = SHEET_WIDTH, len(blob) // SHEET_WIDTH
    rgba = b"".join(bytes(colors[v]) for v in blob[:width * height])
    return fontexchange_more.Track("font8x16", width, height, rgba)


def sheet_write(blob, font, palette_blob, arm9=None):
    """`(new sheet, bytes changed, new ARM9 or None, ARM9 bytes changed,
    notes)` for `font8x16.raw`, its 512-byte `.pag`, and, when the pair's
    characters are to be written, the build's ARM9 binary."""
    from ..codecs import dscontainer as dc
    if font.layout != "ds-font8x16":
        raise FontRefused("this font's layout is %r, not Legends DS's "
                          "font8x16.raw" % (font.layout or "unknown"))
    if palette_blob is None or len(palette_blob) != 512:
        raise FontRefused("font8x16.raw's colors are in font8x16.pag beside "
                          "it (512 bytes); it was not found")
    if not blob or len(blob) % (SHEET_WIDTH * CELL):
        raise FontRefused("this is not a sheet of 16 x 16 cells, eight to a "
                          "row")
    colors = dc.palette(palette_blob)
    at = table = None
    if arm9 is not None:
        at, _region = lookup_at(arm9)
        table = bytes(arm9[at:at + 256])
    ref = fontexchange.from_ds_sheet(blob, _sheet_track(blob, colors), table,
                                     font.face)
    mine = dict((g.index, g) for g in font.glyphs)
    theirs = dict((g.index, g) for g in ref.glyphs)
    notes = _boxes(font, ref, mine, theirs)
    recoded = sorted(i for i in mine if mine[i].code != theirs[i].code)
    new_arm9, arm9_changed = None, 0
    if recoded and table is None:
        raise FontRefused(
            "the pair gives cells characters, and a cell's character is the "
            "game's lookup in the ARM9 binary: name the ARM9 of the build "
            "(.srcsdk/rom-regions/arm9.bin) so it can be compared and "
            "written")
    if recoded and table is not None:
        lookup = bytearray(table)
        for i in recoded:
            g, old = mine[i], theirs[i]
            if i == 0 or g.code is None:
                raise FontRefused(
                    "glyph %d cannot be given %s: the lookup's 0 means both "
                    "cell 0 and a byte that draws nothing, so cell 0 keeps "
                    "'A' and 'a', and no other byte can be sent there"
                    % (i, "no character" if g.code is None
                       else "U+%04X" % g.code))
            byte = _byte(g.code)
            if byte is None:
                raise FontRefused(
                    "U+%04X has no single Windows-1252 byte, and the game's "
                    "text finds a cell by that byte; give glyph %d a "
                    "character of that code page" % (g.code, i))
            if old.code is not None:
                was = _byte(old.code)
                if was is not None and lookup[was] == i:
                    lookup[was] = 0
            if lookup[byte] and lookup[byte] != i:
                notes.append("byte 0x%02X also drew cell %d (a further byte "
                             "of it); it now draws cell %d"
                             % (byte, lookup[byte], i))
            lookup[byte] = i
        new_arm9 = bytearray(arm9)
        new_arm9[at:at + 256] = lookup
        arm9_changed = sum(1 for a, b in zip(table, lookup) if a != b)
        new_arm9 = bytes(new_arm9)
    page = font.pages[0]
    indices, inexact = requantize(blob, ref.pages[0].rgba, page.rgba, colors)
    if inexact:
        notes.append("%s took the nearest of the palette's colors; the "
                     "palette is kept" % _n(inexact, "painted pixel",
                                            "painted pixels"))
    out = bytes(indices)
    if new_arm9 is not None:
        # What the game does with the table: each glyph's byte must lead to
        # its cell. (The pair shows one character a cell, its lowest byte,
        # so a cell that keeps a lower further byte shows that one when
        # exported again; its new byte still draws it.)
        written = new_arm9[at:at + 256]
        wrong = [i for i, g in mine.items() if g.code is not None
                 and written[_byte(g.code)] != i]
        if wrong:
            raise FontRefused("the written lookup does not read back as the "
                              "pair's characters (cells %s); nothing was "
                              "written" % ", ".join(map(str, wrong[:8])))
        notes.append("the ARM9 binary's lookup was written; put it back into "
                     "the cartridge image with a DS ROM tool. It reads back "
                     "through this SDK, which shows the reader and the "
                     "writer agree and nothing more: no DS has run it")
    changed = sum(1 for a, b in zip(blob, out) if a != b)
    return out, changed, new_arm9, arm9_changed, notes


def chr_write(blob, path, font, arm9=None):
    """`(new file bytes, bytes changed, notes)` for a Legends DS tile font
    (`fontexchange_more.DS_CHR_FONTS`): its pixels, re-encoded."""
    from ..codecs import dscontainer as dc
    from . import dslzss
    if font.layout != "ds-chr-font":
        raise FontRefused("this font's layout is %r, not a Legends DS tile "
                          "font" % (font.layout or "unknown"))
    kind = fontexchange_more.ds_chr_kind(path)
    if kind is None:
        raise FontRefused("no Legends DS tile font is known at this path; "
                          "the file name says the glyph size")
    cols, rows, per_row, mapped = kind
    model = dc.parse_chr(blob, ".chr")
    payload = model.payload
    if payload.kind != "tiles" or payload.bpp != 8:
        raise FontRefused("this .chr does not hold 8-bit tiles")
    table = None
    if arm9 is not None and mapped:
        at, _region = lookup_at(arm9)
        table = bytes(arm9[at:at + 256])
    ref = fontexchange_more.from_ds_chr(blob, path, table, font.face)
    mine = dict((g.index, g) for g in font.glyphs)
    theirs = dict((g.index, g) for g in ref.glyphs)
    notes = _boxes(font, ref, mine, theirs)
    if table is not None or not mapped:
        moved = [i for i in mine if mine[i].code != theirs[i].code]
        if moved:
            raise FontRefused(
                "glyph %d was given another character; this file holds no "
                "characters (%s), so change them through font8x16.raw's "
                "pair" % (moved[0], "they are font8x16.raw's lookup, shared "
                          "by cell order" if mapped else "none are known"))
    elif any(g.code is not None for g in font.glyphs):
        notes.append("the characters were not compared (no ARM9 named); this "
                     "file holds none, so none were written")
    colors = dc.palette(payload.data, 0)
    tiles = bytearray(payload.data[dc.PALETTE_BYTES:])
    gw, gh = cols * 8, rows * 8
    page, old_page = font.pages[0], ref.pages[0]
    inexact = 0
    for g in range(len(ref.glyphs)):
        x0, y0 = (g % per_row) * gw, (g // per_row) * gh
        idx = fontexchange_more.ds_glyph_indices(bytes(tiles), g, cols, rows)
        old_rgba, new_rgba = bytearray(), bytearray()
        for y in range(gh):
            at = ((y0 + y) * page.width + x0) * 4
            old_rgba += old_page.rgba[at:at + gw * 4]
            new_rgba += page.rgba[at:at + gw * 4]
        if old_rgba == new_rgba:
            continue
        new_idx, miss = requantize(idx, bytes(old_rgba), bytes(new_rgba),
                                   colors)
        inexact += miss
        for k in range(cols * rows):
            tx, ty = (k % cols) * 8, (k // cols) * 8
            tile = (g * cols * rows + k) * dc.TILE8
            for y in range(8):
                tiles[tile + y * 8:tile + y * 8 + 8] = new_idx[
                    (ty + y) * gw + tx:(ty + y) * gw + tx + 8]
    if inexact:
        notes.append("%s took the nearest of the palette's colors; the "
                     "palette is kept" % _n(inexact, "painted pixel",
                                            "painted pixels"))
    data = payload.data[:dc.PALETTE_BYTES] + bytes(tiles)
    if data == payload.data:
        return bytes(blob), 0, notes
    stream = dslzss.encode(data)
    out = dc.MAGIC_CHR + struct.pack("<I", len(stream)) + stream
    if model.padding:
        out += bytes(-len(out) % 4)
    if dc.parse_chr(out, ".chr").payload.data != data:
        raise FontRefused("the re-encoded file does not decode to the edited "
                          "tiles; nothing was written")
    notes.append("re-encoded with Okumura's LZSS, which gives back every held "
                 "container byte for byte; it decodes through this SDK, which "
                 "shows the reader and the writer agree and nothing more: no "
                 "DS has run it")
    changed = (sum(1 for a, b in zip(blob, out) if a != b)
               if len(out) == len(blob) else len(out))
    return out, changed, notes
