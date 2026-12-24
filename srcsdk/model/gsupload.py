"""srcsdk.model.gsupload — run a PS2 texture's own upload, then read it back.

A Generation 2/3 PS2 `CGtTexture` does not only hold pixels: it holds the whole
GS program that puts them in video memory, and the `TEX0` and `MIPTBP`
registers the game samples them through. This module executes that program over
a model of GS local memory and reads each level through the registers the
record states. Nothing about a layout is assumed: a level is wherever
`MIPTBP1`/`MIPTBP2` say it is, whatever its size and depth.

It stands beside `model.pixels.unswizzle8`/`unswizzle4`, the fast readers of
level 0, for the two things they cannot do:

* **mip levels**, which are uploaded several to a page, each at its own
  `TRXPOS`, so a level's bytes alone do not say how it is interleaved; and
* **an independent check of level 0.** The two share no code: one is the page
  arithmetic of a finished surface, the other is the memory itself.

The record, from its +60, and the program from its +256::

    +60   u64 TEX0      TBP0, TBW, PSM, TW, TH, CBP, CPSM
    +68   u64 TEX1      MXL in bits 2..4: the number of mip levels below 0
    +76   u64 MIPTBP1, u64 MIPTBP2   (base, width) of levels 1..3 and 4..6
    +256  u32 groups, u32 runtime address, u32 groups, u32 0
    +272  one 64-byte DMA group per upload:
            cnt tag and a GIF A+D packet writing BITBLTBUF (0x50), then
            a ref tag: quadword count and the record-relative address of a run
          each run is GIF packets: A+D TRXPOS/TRXREG/TRXDIR, then IMAGE data

The page, block and column orders below are the GS's own (8 KiB pages of 32
blocks of 256 bytes; buffer widths in units of 64 pixels). They are checked in
`tests.test_gsupload`: each is a bijection, and the program read back equals
`pixels.unswizzle8`/`unswizzle4` on real records.

Stdlib-only.
"""
import struct

from . import pixels as px

PSMCT32, PSMCT24, PSMCT16 = 0x00, 0x01, 0x02
PSMT8, PSMT4 = 0x13, 0x14

TEX0_AT, TEX1_AT, MIPTBP_AT = 60, 68, 76
PROGRAM_AT = 256
GROUP_BYTES = 64

#: Block numbers inside a page, `[row][column]`. PSMT8 shares PSMCT32's order
#: and PSMT4 shares PSMCT16's.
_BLOCKS_32 = px.PSMCT32_PAGE_BLOCKS
_BLOCKS_16 = ((0, 2, 8, 10), (1, 3, 9, 11), (4, 6, 12, 14), (5, 7, 13, 15),
              (16, 18, 24, 26), (17, 19, 25, 27), (20, 22, 28, 30),
              (21, 23, 29, 31))


def _cells_32():
    """Byte offset in a block of each PSMCT32 texel, 8 x 8."""
    return [[4 * (16 * (y >> 1) + 2 * (y & 1) + (x & 1) + 4 * (x >> 1))
             for x in range(8)] for y in range(8)]


def _cells_16():
    """Byte offset in a block of each PSMCT16 texel, 16 x 8."""
    row = (0, 2, 8, 10, 16, 18, 24, 26, 1, 3, 9, 11, 17, 19, 25, 27)
    return [[2 * (32 * (y >> 1) + 4 * (y & 1) + row[x]) for x in range(16)]
            for y in range(8)]


def _cells_8():
    """Byte offset in a block of each PSMT8 texel, 16 x 16.

    A column is four rows. Its first two rows and its last two hold the same
    words in halves exchanged left for right, and odd columns exchange them
    the other way round.
    """
    out = [[0] * 16 for _ in range(16)]
    row = (0, 4, 16, 20, 32, 36, 48, 52, 2, 6, 18, 22, 34, 38, 50, 54)
    for y in range(16):
        column, line = y >> 2, y & 3
        swapped = (line >> 1) ^ (column & 1)
        for x in range(16):
            at = row[x ^ 4] if swapped else row[x]
            out[y][x] = 64 * column + at + 8 * (line & 1) + (line >> 1)
    return out


def _cells_4():
    """Nibble offset in a block of each PSMT4 texel, 32 x 16."""
    out = [[0] * 32 for _ in range(16)]
    row = [8 * (4 * (x >> 1 & 3) + (x & 1)) + 2 * (x >> 3) for x in range(32)]
    for y in range(16):
        column, line = y >> 2, y & 3
        swapped = (line >> 1) ^ (column & 1)
        for x in range(32):
            at = row[x ^ 4] if swapped else row[x]
            out[y][x] = 128 * column + at + 16 * (line & 1) + (line >> 1)
    return out


#: psm: page width and height, block width and height, block order, cells, bits
_LAYOUTS = {
    PSMCT32: (64, 32, 8, 8, _BLOCKS_32, _cells_32(), 32),
    PSMCT24: (64, 32, 8, 8, _BLOCKS_32, _cells_32(), 32),
    PSMCT16: (64, 64, 16, 8, _BLOCKS_16, _cells_16(), 16),
    PSMT8: (128, 64, 16, 16, _BLOCKS_32, _cells_8(), 8),
    PSMT4: (128, 128, 32, 16, _BLOCKS_16, _cells_4(), 4),
}


class UploadRefused(ValueError):
    """A record whose upload program this module will not run, with a reason."""


def _addresses(psm, base, width64, x0, y0, width, height):
    """Row lists of texel addresses: bytes, or nibbles for PSMT4."""
    pw, ph, bw, bh, blocks, cells, bits = _LAYOUTS[psm]
    pages_wide = max(1, width64 * 64 // pw)
    unit = 512 if bits == 4 else 256
    out = []
    for y in range(y0, y0 + height):
        page_row = (y // ph) * pages_wide
        block_row = blocks[(y % ph) // bh]
        cell_row = cells[y % bh]
        row = []
        for x in range(x0, x0 + width):
            block = base + 32 * (page_row + x // pw) + block_row[(x % pw) // bw]
            row.append(block * unit + cell_row[x % bw])
        out.append(row)
    return out


class Memory(object):
    """Sparse GS local memory: 256-byte blocks, made as they are written."""

    def __init__(self):
        self.blocks = {}

    def _block(self, number):
        got = self.blocks.get(number)
        if got is None:
            got = self.blocks[number] = bytearray(256)
        return got

    def write(self, psm, base, width64, x0, y0, width, height, data):
        """One host-to-local transfer of `width` x `height` texels."""
        if psm not in _LAYOUTS:
            raise UploadRefused("transfer format 0x%02X is not modelled" % psm)
        size = {PSMCT32: 4, PSMCT24: 3, PSMCT16: 2, PSMT8: 1}.get(psm)
        rows = _addresses(psm, base, width64, x0, y0, width, height)
        need = width * height * size if size else (width * height + 1) // 2
        if need > len(data):
            raise UploadRefused("a %dx%d transfer needs %d bytes and carries "
                                "%d" % (width, height, need, len(data)))
        at = 0
        for row in rows:
            for a in row:
                if size:
                    block = self._block(a >> 8)
                    block[a & 255:(a & 255) + size] = data[at:at + size]
                    at += size
                else:
                    v = data[at >> 1] >> (4 * (at & 1)) & 15
                    block, o = self._block(a >> 9), (a & 511)
                    keep = block[o >> 1] & (0xF0 if not o & 1 else 0x0F)
                    block[o >> 1] = keep | v << (4 * (o & 1))
                    at += 1

    def read(self, psm, base, width64, width, height):
        """`bytes`: 4 per texel for PSMCT32/24, 2 for PSMCT16, else 1 index."""
        out = bytearray()
        empty = bytes(256)
        bits = _LAYOUTS[psm][6]
        for row in _addresses(psm, base, width64, 0, 0, width, height):
            for a in row:
                if bits == 4:
                    b = self.blocks.get(a >> 9, empty)[(a & 511) >> 1]
                    out.append(b >> (4 * (a & 1)) & 15)
                else:
                    o = a & 255
                    out += self.blocks.get(a >> 8, empty)[o:o + bits // 8]
        return bytes(out)


def _words(blob, at, fmt):
    if at < 0 or at + struct.calcsize(fmt) > len(blob):
        raise UploadRefused("the upload program runs past the file")
    return struct.unpack_from(fmt, blob, at)


def uploads(blob, offset, end=None):
    """`[(psm, base, width64, x, y, width, height, data offset, bytes)]`."""
    end = len(blob) if end is None else end
    groups = _words(blob, offset + PROGRAM_AT, "<I")[0]
    if not 1 <= groups <= 16:
        raise UploadRefused("the record states %d upload groups" % groups)
    out = []
    for g in range(groups):
        at = offset + PROGRAM_AT + 16 + g * GROUP_BYTES
        value, register = _words(blob, at + 32, "<2Q")
        ref, address = _words(blob, at + 48, "<2I")
        if register != 0x50 or (ref >> 28) & 7 != 3:
            raise UploadRefused("upload group %d is not a BITBLTBUF write and "
                                "a ref tag" % g)
        base, width64 = value >> 32 & 0x3FFF, value >> 48 & 0x3F
        psm = value >> 56 & 0x3F
        pos = offset + address
        stop = pos + (ref & 0xFFFF) * 16
        if stop > end:
            raise UploadRefused("upload group %d runs past the record" % g)
        x = y = w = h = 0
        while pos + 16 <= stop:
            tag = _words(blob, pos, "<Q")[0]
            loops, flag, regs = tag & 0x7FFF, tag >> 58 & 3, tag >> 60 & 15
            pos += 16
            if flag == 2:
                size = loops * 16
                if not (w and h) or pos + size > stop:
                    raise UploadRefused("an image packet does not fit its run")
                out.append((psm, base, width64, x, y, w, h, pos, size))
                pos += size
            elif flag == 0 and regs == 1:
                for _ in range(loops):
                    v, r = _words(blob, pos, "<2Q")
                    pos += 16
                    if r == 0x51:
                        x, y = v >> 32 & 0x7FF, v >> 48 & 0x7FF
                    elif r == 0x52:
                        w, h = v & 0xFFF, v >> 32 & 0xFFF
            else:
                raise UploadRefused("a GIF packet of an unexpected kind")
    return out


def level_registers(blob, offset):
    """`(psm, [(base, width64, width, height)])` of every level the record
    binds, level 0 first."""
    tex0 = _words(blob, offset + TEX0_AT, "<Q")[0]
    tex1 = _words(blob, offset + TEX1_AT, "<Q")[0]
    width, height = _words(blob, offset + 12, "<2I")
    psm = tex0 >> 20 & 0x3F
    if psm not in _LAYOUTS:
        raise UploadRefused("texture format 0x%02X is not modelled" % psm)
    if (1 << (tex0 >> 26 & 15), 1 << (tex0 >> 30 & 15)) != (width, height):
        raise UploadRefused("TEX0 states another size than the raster")
    out = [(tex0 & 0x3FFF, tex0 >> 14 & 0x3F, width, height)]
    chain = _words(blob, offset + MIPTBP_AT, "<2Q")
    for level in range(1, min(6, tex1 >> 2 & 7) + 1):
        word = chain[(level - 1) // 3] >> (20 * ((level - 1) % 3))
        out.append((word & 0x3FFF, word >> 14 & 0x3F,
                    max(1, width >> level), max(1, height >> level)))
    return psm, out


def stored_levels(blob, offset, end=None):
    """`(psm, [(base, width64, width, height)])` of the levels the record both
    binds and uploads, level 0 first.

    `TEX1.MXL` alone does not say how many there are: it reads 6 on every
    record without a chain. The program does. One upload is one level, and an
    indexed record's last upload is its palette.
    """
    psm, registers = level_registers(blob, offset)
    transfers = len(uploads(blob, offset, end))
    return psm, registers[:max(1, transfers - (psm in (PSMT8, PSMT4)))]


def level_texels(blob, offset, end=None, levels=None):
    """`(psm, [(width, height, texels)])` — the levels as the GS holds them.

    Texels are palette indices for PSMT8 and PSMT4, and raw R, G, B, A bytes
    for PSMCT32. `levels` names the ones wanted; the uploads of level 0 are
    skipped when it is not among them.
    """
    psm, registers = stored_levels(blob, offset, end)
    wanted = range(len(registers)) if levels is None else levels
    memory = Memory()
    for k, (u_psm, base, w64, x, y, w, h, at, size) in enumerate(
            uploads(blob, offset, end)[:len(registers)]):
        if k or 0 in wanted:
            memory.write(u_psm, base, w64, x, y, w, h, blob[at:at + size])
    return psm, [registers[k][2:] + (memory.read(psm, *registers[k]),)
                 for k in wanted]
