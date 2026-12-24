"""
srcsdk.model.b2font — Burnout 2's fonts: glyph tables compiled into the executable.

Burnout 2 ships no font file. Its glyph pixels are one texture in the front
end's dictionary (`impact` in the 2002-08-05 prototype and earlier, `impact2`
from the 2002-08-31 prototypes on), and every glyph's rectangle is a row of a
static table in the executable's data, `CMenuGfx::maFonts`: an array of
`C2dFont`, each opening with a `C2dFontStreamData`.

Names and offsets are *decoded* from the 2002-08-05 prototype's DWARF
(`dwarf1/b2_dwarf.sqlite`) and its link map; that the drawing code indexes the
table by `byte - 32` was *observed* in that executable's disassembly by the
2026-11-13 investigation, and the layout is *observed* here by what the boxes
hold (`tests/test_b2font`):

    C2dFontStreamData (4496 bytes)
      +0   u16 mnRasterWidth, u16 mnRasterHeight
      +4   f32 mrHeight      the line's height as a fraction of the raster
      +8   f32 mrBaseline
      +12  f32 mrXHeight
      +16  C2dFontChar maChars[224]      one per character byte 0x20..0xFF
    C2dFontChar (20 bytes)
      +0   f32 u, f32 v      the box's top-left corner, as fractions
      +8   f32 mrWidth       the box's width, as a fraction
      +12  f32 mrKernLeft, +16 f32 mrKernRight
    C2dFont (4508 bytes) = the above, then RwRaster* mpRaster,
      f32 mrWidthScale, C2dFontChar* mpCharIndex (all three zero on disc)

A character with `u == 0` is not drawn; it still advances by its width and
kerns. The box is `mrHeight` tall for every glyph: there is no per-glyph
vertical offset and no pair kerning. Codes 0x80 to 0x9F follow Windows-1252
(*correlated*: curly quotes, dashes and the trademark sign share or have boxes
where that code page puts them).

**The table is found by its shape, not by an address.** Every build links it
somewhere else, GameCube stores it big-endian, and the Xbox executables hold
three. `find()` scans for a header whose raster is a power of two, whose three
metrics are fractions, and whose 224 rows are all in range with enough of them
drawn. What it returns is checked against the atlas by the test, which is what
makes a hit a font and not a coincidence.

Read-only. Stdlib-only.
"""
import struct

FIRST_BYTE = 0x20
CHARS = 224
CHAR_SIZE = 20
HEADER_SIZE = 16
DATA_SIZE = HEADER_SIZE + CHARS * CHAR_SIZE          # 4496
FONT_SIZE = DATA_SIZE + 12                           # 4508
#: A hit needs at least this many drawn characters (the digits-only font of
#: the prototypes has 10 or so; anything sparser is not told from noise).
MIN_DRAWN = 10
_SIZES = (64, 128, 256, 512, 1024)


class Char(object):
    __slots__ = ("byte", "u", "v", "width", "kern_left", "kern_right")

    def __init__(self, byte, u, v, width, kern_left, kern_right):
        self.byte = byte
        self.u = u
        self.v = v
        self.width = width
        self.kern_left = kern_left
        self.kern_right = kern_right

    @property
    def drawn(self):
        """The game's own test: a box whose left edge is at 0 is not drawn."""
        return self.u != 0.0

    def __repr__(self):
        return "Char(0x%02X, u=%.5f, v=%.5f, width=%.5f)" % (
            self.byte, self.u, self.v, self.width)


class Table(object):
    """One `C2dFontStreamData`, where it was found, and its 224 rows."""

    def __init__(self, offset, endian, raster, height, baseline, x_height,
                 chars):
        self.offset = offset
        self.endian = endian
        self.raster = raster                # (width, height) in pixels
        self.height = height
        self.baseline = baseline
        self.x_height = x_height
        self.chars = chars

    @property
    def drawn(self):
        return [c for c in self.chars if c.drawn]

    def box(self, char):
        """`(x, y, width, height)` of a drawn character in raster pixels."""
        w, h = self.raster
        return (char.u * w, char.v * h, char.width * w, self.height * h)

    def data(self, blob):
        return bytes(blob[self.offset:self.offset + DATA_SIZE])


def _plausible(value, low, high):
    return value == value and low <= value <= high


def read(blob, offset, endian="<"):
    """The table at `offset`, or a `ValueError` saying what is not a font."""
    if offset < 0 or offset + DATA_SIZE > len(blob):
        raise ValueError("a font table is %d bytes; %d are left at 0x%x"
                         % (DATA_SIZE, max(0, len(blob) - offset), offset))
    rw, rh, height, baseline, x_height = struct.unpack_from(
        endian + "HHfff", blob, offset)
    if rw not in _SIZES or rh not in _SIZES:
        raise ValueError("the raster size at 0x%x is %d x %d, not a power of "
                         "two a front-end texture uses" % (offset, rw, rh))
    if not (_plausible(height, 1.0 / rh, 0.5)
            and _plausible(baseline, 0.0, 2.0)
            and _plausible(x_height, 0.0, 2.0)):
        raise ValueError("the line metrics at 0x%x are not fractions"
                         % offset)
    chars = []
    for i in range(CHARS):
        u, v, width, left, right = struct.unpack_from(
            endian + "5f", blob, offset + HEADER_SIZE + i * CHAR_SIZE)
        if not (_plausible(u, 0.0, 1.0) and _plausible(v, 0.0, 1.0)
                and _plausible(width, 0.0, 1.0)
                and _plausible(left, -0.25, 0.25)
                and _plausible(right, -0.25, 0.25)):
            raise ValueError("row %d (byte 0x%02X) at 0x%x is out of range"
                             % (i, FIRST_BYTE + i, offset))
        if u and (u + width > 1.0 + 1e-6 or v + height > 1.0 + 1e-6):
            raise ValueError("row %d (byte 0x%02X) at 0x%x leaves the raster"
                             % (i, FIRST_BYTE + i, offset))
        chars.append(Char(FIRST_BYTE + i, u, v, width, left, right))
    table = Table(offset, endian, (rw, rh), height, baseline, x_height, chars)
    if len(table.drawn) < MIN_DRAWN:
        raise ValueError("only %d characters are drawn at 0x%x"
                         % (len(table.drawn), offset))
    if chars[0].drawn:
        raise ValueError("the space at 0x%x has a box" % offset)
    return table


def find(blob, endians=("<", ">")):
    """Every font table in an executable, in file order.

    A candidate is any aligned position whose first four bytes are two
    front-end raster sizes; `read` then decides. Overlapping hits cannot
    occur: a table is 4,496 bytes of floats, and a second header inside it
    would have to be two of them.
    """
    blob = bytes(blob)
    out = []
    for endian in endians:
        for rw in _SIZES:
            for rh in _SIZES:
                needle = struct.pack(endian + "HH", rw, rh)
                at = blob.find(needle)
                while at != -1:
                    if at % 4 == 0:
                        try:
                            out.append(read(blob, at, endian))
                        except ValueError:
                            pass
                    at = blob.find(needle, at + 1)
    out.sort(key=lambda t: t.offset)
    return out


def score(tables, width, height, rgba, threshold=0):
    """`(ink pixels, ink outside every box, drawn characters with no ink)`
    for one table or for several laid on the same raster.

    Ink is alpha above `threshold`. This is the check that turns "a table of
    plausible floats" into "this font's boxes": the tables laid on the atlas
    they belong to leave almost nothing outside, and on another atlas they do
    not. **Give it every font that shares the raster.** The prototypes' atlas
    holds two fonts' glyphs (the 27-pixel face and the 35-pixel digits), so
    one table alone leaves the other's ink outside (5,730 pixels of 24,525
    for the face alone on the 2002-08-05 prototype, 593 for both).
    """
    if isinstance(tables, Table):
        tables = [tables]
    mask = bytearray(width * height)
    empty = 0
    for table in tables:
        for char in table.drawn:
            x, y, w, h = table.box(char)
            ink = 0
            for py in range(max(0, int(y)), min(height, int(y + h + 0.999))):
                for px in range(max(0, int(x)),
                                min(width, int(x + w + 0.999))):
                    mask[py * width + px] = 1
                    ink += rgba[(py * width + px) * 4 + 3] > threshold
            empty += not ink
    total = outside = 0
    for i in range(width * height):
        if rgba[i * 4 + 3] > threshold:
            total += 1
            outside += not mask[i]
    return total, outside, empty
