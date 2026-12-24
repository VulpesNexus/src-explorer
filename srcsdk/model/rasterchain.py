r"""
srcsdk.model.rasterchain — a PS2 raster payload is a chain of GS transfers.

**A `.pss` raster's pixels are not a blob, they are a DMA packet chain**, and
until this module existed the SDK could only see the first link of it. Every
mip level and the CLUT sit behind an 80-byte GS transfer packet that states, in
the hardware's own registers, how many bytes follow and what rectangle they
cover. That is why `textureedit.plan_raster` could replace a base level and
leave a stale mip tail: it wrote `width * height * depth / 8` bytes and had no
way to ask what came after them.

The packet, decoded
-------------------
Eighty bytes, five quadwords, and every field is a GS register the PS2
programming manual names::

    +0   GIFtag   NLOOP = 3, NREG = 1, REGS = A+D, FLG = PACKED
    +16  TRXPOS   (0x51)  destination position -- zero for a whole level
    +32  TRXREG   (0x52)  RRW in bits 0..11, RRH in bits 32..43
    +48  TRXDIR   (0x53)  transfer direction
    +64  GIFtag   FLG = IMAGE, NLOOP = payload quadwords

`RwRaster.mpPixels` points at the byte **after** the first packet, and
`.palette` at the byte after the CLUT's packet — so a walk starts at
`pixels_offset - PACKET_BYTES` and the region between the two pointers is the
whole chain.

Two measurements this module rests on
-------------------------------------
**TRXREG is half the level's extent, in both depths.** A 128x128 raster
transfers `RRW=64, RRH=32`… no: `64x64`, and a 128x128 8-bpp raster also
transfers `64x64`. The GS is being handed a PSMCT32 rectangle in both cases and
the texel format is applied on the read side, so `(RRW * 2, RRH * 2)` recovers
the level's *padded* extent whatever the depth is. Checked against every
mipmapped raster in `CTYL.PSS` and `AS/C2_V1/STATIC.DAT`.

**A level is padded up to the GS block, and the block is depth-dependent.**
PSMT4's block is 32x16 texels and PSMT8's is 16x16, so the mip chains of a
128x128 raster at the two depths are::

    4 bpp   128x128  64x64  32x32  32x16  32x8      (8192 2048 512 256 128 B)
    8 bpp   128x128  64x64  32x32  16x16  16x8    (16384 4096 1024 256 128 B)

Five levels each — mip 0 through mip 4 — with the same *logical* extents
`128, 64, 32, 16, 8` and different padding. That correspondence is what makes a
4->8 carry a per-level operation rather than a re-layout; see
`model.texturecarry`.

Stdlib-only. No I/O.
"""
import collections
import struct

#: The GS transfer packet that precedes every level and every CLUT.
PACKET_BYTES = 80

#: GS register addresses, as the packet's A+D pairs name them.
REG_TRXPOS = 0x51
REG_TRXREG = 0x52
REG_TRXDIR = 0x53

#: GIFtag `FLG`.
FLG_PACKED = 0
FLG_IMAGE = 2

#: A GIF transfer counts quadwords, so a payload is always a multiple of this.
QWORD = 16


class Transfer(collections.namedtuple(
        "Transfer", "packet data length rrw rrh")):
    """One GS upload: where its packet is, where its bytes are, how many.

    `rrw`/`rrh` are the register's own values. `extent` is the padded texel
    rectangle they describe, which is what an encoder has to fill — not the
    mip's logical size, which is smaller whenever the level is below the
    depth's block.
    """

    __slots__ = ()

    @property
    def extent(self):
        return (self.rrw * 2, self.rrh * 2)

    @property
    def end(self):
        return self.data + self.length


def parse_packet(blob, offset):
    """The `Transfer` beginning at `offset`, or None if no packet is there.

    **Structural, not heuristic.** Every field that has one legal value is
    checked — the A+D loop count, the register count, both `FLG`s — so a run
    of zero padding, a CLUT's pixels or a neighboring record cannot be read as
    a level. That is what lets a walk terminate on the data rather than on an
    arithmetic prediction the file might not honor.
    """
    if offset < 0 or offset + PACKET_BYTES > len(blob):
        return None
    tag = struct.unpack_from("<Q", blob, offset)[0]
    if (tag & 0x7FFF) != 3:
        return None
    if ((tag >> 58) & 3) != FLG_PACKED or ((tag >> 60) & 0xF) != 1:
        return None
    regs = {}
    for i in range(3):
        data, addr = struct.unpack_from("<QQ", blob, offset + 16 + i * 16)
        regs[addr & 0xFF] = data
    if REG_TRXREG not in regs or REG_TRXDIR not in regs:
        return None
    trxreg = regs[REG_TRXREG]
    image = struct.unpack_from("<Q", blob, offset + 64)[0]
    if ((image >> 58) & 3) != FLG_IMAGE:
        return None
    length = (image & 0x7FFF) * QWORD
    if not length or offset + PACKET_BYTES + length > len(blob):
        return None
    return Transfer(offset, offset + PACKET_BYTES, length,
                    trxreg & 0xFFF, (trxreg >> 32) & 0xFFF)


def walk(blob, first_packet, limit=None):
    """Every consecutive `Transfer` from `first_packet`. Never guesses a size.

    Stops at the first offset that does not hold a packet — the zero padding a
    4-bpp chain ends with — or at `limit`, which a caller passes as the CLUT
    packet's offset so a chain cannot swallow its own palette.
    """
    out = []
    off = first_packet
    end = len(blob) if limit is None else min(limit, len(blob))
    while off < end:
        got = parse_packet(blob, off)
        if got is None or got.end > end:
            break
        out.append(got)
        off = got.end
    return out


def levels(blob, raster):
    """The pixel chain of one parsed `RwRaster`: mip 0 first.

    Bounded by the CLUT's own packet, which is `palette_offset - PACKET_BYTES`
    -- the pointer the record already carries, not a length this module
    computes.
    """
    if not raster.pixels_offset or not raster.palette_offset:
        return []
    return walk(blob, raster.pixels_offset - PACKET_BYTES,
                raster.palette_offset - PACKET_BYTES)


def clut(blob, raster):
    """The CLUT's own `Transfer`, or None.

    A 4-bpp CLUT transfers 24 entries and an 8-bpp one 256, and the record says
    nothing about either; the packet does.
    """
    if not raster.palette_offset:
        return None
    return parse_packet(blob, raster.palette_offset - PACKET_BYTES)


def source_levels(blob, texture):
    """The pixel chain of a Generation 2/3 `CGtTexture`.

    Its `pixels`/`palette` members are **relative to the record**, which is the
    trap `B3_B2_TEXTURE_MAPPING.md` §5 owns; resolving them is the caller's
    job everywhere else in the SDK and it is done here once so a carry cannot
    get it wrong differently from a decode.
    """
    base = texture.offset
    return walk(blob, base + texture.pixels - PACKET_BYTES,
                base + texture.palette - PACKET_BYTES)


def source_clut(blob, texture):
    """The CLUT `Transfer` of a Generation 2/3 `CGtTexture`, or None."""
    return parse_packet(blob, texture.offset + texture.palette - PACKET_BYTES)


def mip_extent(width, height, level):
    """The **logical** extent of mip `level`. Never below 1x1.

    Distinct from `Transfer.extent`, which is the padded rectangle the GS is
    handed. The difference is the whole reason a 4-bpp and an 8-bpp chain of
    the same raster have different byte counts at the tail and the same number
    of levels.
    """
    return (max(1, width >> level), max(1, height >> level))


def describe(transfers):
    """One line per level. For a ledger, and for a person reading one."""
    out = []
    for i, t in enumerate(transfers):
        w, h = t.extent
        out.append("level %d %dx%d %d B at +%d" % (i, w, h, t.length, t.data))
    return out
