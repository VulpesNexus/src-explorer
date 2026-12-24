"""
srcsdk.model.gen23raster — the Generation 2/3 `CGtTexture` on Xbox, Xbox 360
and PSP, decoded to RGBA.

`model.gen2track.Texture` reads the PS2 record, which opens with an inline
`RwRaster` whose `cpPixels` and `palette` words address an indexed, GS-swizzled
plane. The other three platforms serialize the same engine object as their own
native texture resource, so the PS2 words at +4 and +8 mean something else on
each of them. This module reads those three records and nothing else; the PS2
path is untouched.

**The record decides the family, never a title or a path.** `family()` tests
each record's own invariant (below); the three never overlap, and a record that
satisfies none is refused with the reason.

Xbox (NV2A), little-endian — the D3D8 texture resource
------------------------------------------------------
Measured over every texture of every Xbox `STATIC.DAT` the corpus holds
(278 files, 55,588 records, 2026-10-23, *observed*):

    +0x00  u32  D3DResource.Common   0x00040001 on 55,588 of 55,588
    +0x04  u32  D3DResource.Data     the pixel data's offset in the record:
                                     0x80 on every record of every retail
                                     and demo Xbox STATIC.DAT; it varies
                                     (112 to 224) only on the Burnout 3 Xbox
                                     2004-06-22 prototype, on 1,655 of its
                                     1,703 records
    +0x0C  u32  D3DFORMAT word       format code bits 8-15, mip levels 16-19,
                                     log2 width 20-23, log2 height 24-27
    +0x34  u32  the format code again, then width and height (Burnout 3 and
                Revenge agree with the format word; the name that follows
                moves by four bytes between them, so it is searched, not read)

*Corrected 2026-10-23* (a read-only measurement over the Xbox STATIC.DAT
records, *observed*: Burnout 3 NTSC-U, PAL and Asia retail, the 2004-07-28
prototype, both Burnout 3 Xbox demos, Revenge Xbox retail and its five
demos are 0x80 throughout). The Data row above read "the pixel data's offset
in the record (112 to 200; 128 on most)": the variation belongs to one
prototype (where it reaches 224), and "most" hid that every retail and demo
record is 0x80.

Formats seen in track databases: 0x0C DXT1, 0x0E DXT2/3, 0x0F DXT4/5 — and
nothing else. Compressed formats are stored in linear block order on NV2A; the
uncompressed ones (`0x06`, `0x07`, `0x3A`, swizzled) decode through the Morton
order `model.xboxtexture` already owns. *Superseded sentence, kept:* "Same
field reading as `model.consoletexture` (added the same day for the front-end
packs, a separate population), reached independently from different files."
— true until 2026-10-24, when the two readers were measured against each
other and merged here (below).

**0x3A**, front-end packs only (3 records, the Revenge Xbox retail
`BURNOUT_LOGO.tif` title bar): 4 bytes a texel by the record size, Morton
swizzled, R, G, B, A in memory (read as `D3DFMT_A8B8G8R8`; the code-to-name
step is *inferred*, so the label keeps "(inferred)"). The channel order is
*correlated* with an independent reader: the same picture's PS2 32-bit twin
(`txd.ps2_rgba`, five retail builds) matches it with mean |RGB| 0.0 over
13,587 opaque texels, and the B, G, R, A reading does not (52.3); the Morton
reading's vertical variation is 6.2 against 25.7 read linearly.

Xbox 360 (Xenos), big-endian — name, sizes, fetch constant, tiled texels
-----------------------------------------------------------------------
Fields measured over the first 40 Xbox 360 `STATIC.DAT` (7,220 records,
*observed*); the family test below recognises 47,677 of 47,677 records in all
259:

    +0x00  char name[32]
    +0x20  u16 width, u16 height
    +0x2C  u32 record size (the distance to the next record on the records
               checked by hand; `model.consoletexture` measured the same field
               on 4,942 of 4,942 front-end records)
    +0x30  u32 0x1000 on 7,220 of 7,220 — where the texels start; read as the
               data offset (*inferred* from the constant and the record size)
    +0x44  GPUTEXTURE_FETCH_CONSTANT, six big-endian dwords:
             dword0 bit 31 tiled, bits 22-30 pitch / 32, bits 0-1 type (2)
             dword1 bits 0-5 data format, bits 6-7 endian swap
             dword2 bits 0-12 width - 1, bits 13-25 height - 1

Formats seen: 0x12 DXT1 (1,707), 0x13 DXT2/3 (3,693), 0x06 8_8_8_8 (1,778),
all tiled; and 0x02 `k_8` (42), linear. The untiling is the published
`XGAddress2DTiledOffset` arithmetic (re-written from the formula; no code
carried), applied to 4x4 blocks for DXT and to texels otherwise.

PSP (GE), little-endian — the record the vehicle raster bind reads
-----------------------------------------------------------------
The fields are the ones `model.pspvehicleskin` decoded from the consumer (the
raster bind in Legends `BOOT.BIN` and Dominator ULAS-42095), and a track
database's textures carry the same record. Measured over every PSP
`STATIC.DAT` (479 files, 61,263 records, *observed*): `+4` is 0 on all of them
(which is why the PS2 reading decodes the record's own header), level 0 is at
+272, the swizzle word is 1, and the GE format agrees with the depth:

    +0x08  palette offset (record-relative)
    +0x0C  width, +0x10 height, +0x14 depth
    +0x38 + 8k   level k pixel offset (record-relative)
    +0x84  TPSM: 5 = T8, 4 = T4, 3 = 8888
    +0xB2  level count
    +0x104 nonzero -> swizzled storage (16-byte x 8-row GE blocks)

The CLUT is 8888 with alpha 0..255 (the bind's CMODE), so no PS2 alpha scaling
or CSM1 exchange applies.

One reader for these records, since 2026-10-24
----------------------------------------------
`model.consoletexture` (P4, 2026-10-23: the front-end `@y0&` packs,
`LOADSCRN.BIN` and font atlases) read the same three record families and is
now a re-export of this module. Before the merge both readers were run over
every record their callers reach (*observed*, 2026-10-24, a one-off sweep
recorded in the explorer-redesign program log): 187,917 records, 21,045
distinct by content — `STATIC.DAT` Xbox 55,588, Xbox 360 47,677, PSP 61,263;
`.txd` Xbox 4,474, Xbox 360 2,632, PSP 6,728; Xbox vehicle paint 1,115;
`@y0&` Xbox 2,968, Xbox 360 4,942; `LOADSCRN.BIN` Xbox 162, PSP 304; font
atlases Xbox 24, Xbox 360 40. **On every record both decoded (21,028
distinct) the RGBA is byte-identical.** The 17 distinct records (342 occurrences) only one decoded were each settled
by an oracle, and the merged reader keeps the side the oracle chose:

* 66 Xbox `.txd` P8 records with source depth 4 (Burnout 3 Xbox demo): only
  this module decoded, with 32 palette entries; `consoletexture` read 256 and
  refused. The record's own extent decides: the palette offset + 128 bytes
  equals the extent on all 11 distinct records, and their planes use indices
  0..15 (the 256-entry records use indices above 31 on 148 of 157).
* 3 Xbox `@y0&` 0x3A records: only `consoletexture` decoded; the reading moved
  here (the PS2 twin above is the oracle).
* 273 Xbox 360 `STATIC.DAT` `k_8` linear records (Revenge prototype and Korea):
  only this module decoded. The declared record size is 0x1000 + pitch x height
  exactly on the 256 x 256 ones, and the linear reading is smoother than the
  same bytes untiled (vertical variation 2.1 vs 7.8, 13.0 vs 24.8).

`xbox_record` and `x360_record` (the header statement a lister reads without
decoding, with the front-end's +0x44 Xbox name) came over from
`consoletexture` with it; the texel readers here were already the superset.

Mip levels and palettes, since 2026-12-23
-----------------------------------------
Every level a record stores and every palette it states is decoded.
`tests.test_gen23levels` compares each level with a box reduction of level 0,
which a wrong offset or interleave cannot satisfy.

* **Xbox**: levels follow each other from `D3DResource.Data`, DXT in block
  order (a level never under one block) and the rest Morton swizzled. A P8
  record's palettes are its +0x14 table.
* **Xbox 360**: the fetch constant's last two words state the last level
  (dword 4 bits 6-9), whether small levels are packed (dword 5 bit 11) and the
  level chain's offset from the texels in 4 KiB pages (dword 5 bits 12-31;
  a runtime address where there is no chain). A level is padded to 32
  elements each way, a linear one to a 256-byte row, and to 4 KiB; every level
  whose shorter side is 16 texels or less shares one tail, at the hardware's
  own offsets (`_x360_tail`). That includes level 0 of a small packed texture.
* **PSP**: +0x38 + 8k states each level's offset, +0xB2 how many; palettes
  follow the levels, +0xB0 how many.

Stdlib-only.
"""
import collections
import functools
import struct

from . import pixels as px
from . import xboxtexture

XBOX = "xbox"
X360 = "x360"
PSP = "psp"

FAMILIES = (XBOX, X360, PSP)


class RasterRefused(ValueError):
    """A record this module will not decode, carrying the reason.

    Shaped like the SDK's other deciding exceptions (`message`, `offset`,
    `path`) so `core.diagnostics.located` reports it as a refusal.
    """

    def __init__(self, message, offset=None, path="gen23raster"):
        ValueError.__init__(self, message)
        self.message = message
        self.offset = offset
        self.path = path


#: What a decoded record states about itself.
Raster = collections.namedtuple(
    "Raster", "family offset width height format_label levels name "
              "data_at size_hint")


# ------------------------------------------------------------------ Xbox ----
XBOX_COMMON = 0x00040001
XBOX_DATA = 0x04
XBOX_FORMAT = 0x0C
XBOX_FORMATS = {
    0x0C: ("DXT1", "blocks", 8, "punchthrough"),
    0x0E: ("DXT2/3", "blocks", 16, "explicit"),
    0x0F: ("DXT4/5", "blocks", 16, "interpolated"),
    0x06: ("A8R8G8B8", "swizzled32", 4, None),
    0x07: ("X8R8G8B8", "swizzled32", 4, None),
    0x3A: ("A8B8G8R8 (inferred)", "swizzled32", 4, None),
}
#: The front-end packs' records are this long before the texels
#: (`D3DResource.Data` = 0x80 on 2,968 of 2,968 `@y0&` Xbox records).
XBOX_HEADER = 0x80


def _xbox_name(blob, offset):
    """The first printable run of 3+ characters in +0x40..+0x70, or ""."""
    for at in range(offset + 0x40, offset + 0x70, 4):
        raw = blob[at:at + 32].split(b"\0", 1)[0]
        if len(raw) >= 3 and raw[:1].isalpha() and all(32 <= c < 127 for c in raw):
            return raw.decode("ascii")
    return ""


def xbox_raster(blob, offset):
    if offset < 0 or offset + 0x70 > len(blob):
        raise RasterRefused("an Xbox texture record needs 0x70 bytes at %d"
                            % offset, offset)
    common, data, _lock, fmt = struct.unpack_from("<4I", blob, offset)
    if common != XBOX_COMMON:
        raise RasterRefused("record opens 0x%08x, not the D3D texture "
                            "resource word 0x%08x" % (common, XBOX_COMMON),
                            offset)
    code = (fmt >> 8) & 0xFF
    w = 1 << ((fmt >> 20) & 15)
    h = 1 << ((fmt >> 24) & 15)
    label = ("P8" if code == 0x0B else
             XBOX_FORMATS.get(code, ("Xbox format 0x%02x" % code,))[0])
    return Raster(XBOX, offset, w, h, label, (fmt >> 16) & 15,
                  _xbox_name(blob, offset), offset + data, code)


def xbox_record(blob, offset, size):
    """`dict` of what an Xbox record states, without decoding it.

    From `model.consoletexture` (2026-10-24), for `codecs.aptpack`, which lists
    every texture of a pack. The name is the front-end packs' `char[]` at
    +0x44, a decimal texture number there ("1", "2", ...), which
    `xbox_raster`'s search for a name of three letters or more skips by
    design. `label` is None for a format code this module does not decode.
    """
    if offset + XBOX_HEADER > len(blob) or size < XBOX_HEADER:
        raise RasterRefused("an Xbox texture record is at least %d bytes; "
                            "this one has %d" % (XBOX_HEADER, size), offset)
    r = xbox_raster(blob, offset)
    w2, h2 = struct.unpack_from("<II", blob, offset + 0x38)
    name = blob[offset + 0x44:offset + 0x64].split(b"\0", 1)[0]
    known = r.size_hint == XBOX_P8 or r.size_hint in XBOX_FORMATS
    return {"code": r.size_hint, "levels": r.levels, "width": r.width,
            "height": r.height, "data": r.data_at - offset,
            "palette": _u32le(blob, offset + XBOX_PALETTES),
            "stated": (w2, h2), "name": name.decode("latin-1"),
            "format_word": _u32le(blob, offset + XBOX_FORMAT),
            "label": r.format_label if known else None}


#: `D3DFMT_P8` — palettised, swizzled indices. Track textures never use it;
#: every Xbox **vehicle** paint does (60 of 60 sampled, Burnout 3 and Revenge).
XBOX_P8 = 0x0B
#: Where a P8 record lists its palettes: up to eight record-relative offsets
#: from +0x14, the first zero ending the list. Eight is the PS2 vehicle's
#: paint-scheme ceiling (`codecs.bgv.MAX_PALETTES`), and the slot after the
#: eighth is the format code again (+0x34).
XBOX_PALETTES = 0x14
XBOX_PALETTE_SLOTS = 8


def xbox_palettes(blob, offset):
    """Record-relative offsets of a P8 record's palettes, in slot order.

    Measured on the Burnout 3 `HEVY/Car13.btv` record: six offsets 0x480
    apart, the first exactly where the 512 x 256 index plane ends
    (`D3DResource.Data` + width x height). Each names a `D3DPalette`
    (`xbox_palette_colours`). Population in `tests.test_gen2platforms`.
    """
    out = []
    for k in range(XBOX_PALETTE_SLOTS):
        at = offset + XBOX_PALETTES + 4 * k
        if at + 4 > len(blob):
            break
        rel = _u32le(blob, at)
        if not rel:
            break
        out.append(rel)
    return out


def _u32le(blob, at):
    return struct.unpack_from("<I", blob, at)[0]


#: A palette slot names a `D3DPalette`, not colors: `{u32 Common, u32 Data,
#: u32 Lock}`, where Common's middle half is `D3DCOMMON_TYPE_PALETTE` and its
#: top two bits the size (256, 128, 64, or 32 entries), and Data is where the
#: colors are, record-relative like the texture's own. **Decoded 2026-12-23**
#: over the 3,127 palettes of every distinct Xbox Generation 2/3 vehicle and
#: dictionary: Common is 0x00030001 (0xC0030001 on the 13 authored at 4 bits)
#: and Data the slot plus 64 on every one. The header had been read as the
#: first sixteen colors until then, so every palettized picture on the console
#: was drawn sixteen entries out: right shapes, and a yellow number plate red.
XBOX_PALETTE_TYPE = 3


def xbox_palette_entries(blob, offset):
    """The size a P8 record's first `D3DPalette` states: 256 or 32."""
    slots = xbox_palettes(blob, offset)
    return 256 >> (_u32le(blob, offset + slots[0]) >> 30) if slots else 0


def xbox_palette_colours(blob, offset, slot, limit):
    """The RGBA entries of the `D3DPalette` at `slot`, `limit` the first byte
    past the record."""
    at = offset + slot
    if at + 12 > limit:
        raise RasterRefused("a palette record runs past the texture's", offset)
    common, data = struct.unpack_from("<2I", blob, at)
    if (common >> 16 & 7) != XBOX_PALETTE_TYPE:
        raise RasterRefused("palette slot +0x%x is not a D3DPalette" % slot,
                            offset)
    # Artwork of 4 bits stores the sixteen colors it uses of its 32.
    count = min(256 >> (common >> 30), (limit - offset - data) // 4)
    if data < slot + 12 or count < 16:
        raise RasterRefused("a palette's colors run past the record", offset)
    raw = blob[offset + data:offset + data + 4 * count]
    return [(raw[i + 2], raw[i + 1], raw[i], raw[i + 3])
            for i in range(0, 4 * count, 4)]


def xbox_p8_rgba(blob, offset, palette=0, extent=None, level=0):
    """A P8 record through one of its palettes (B, G, R, A entries)."""
    r = xbox_raster(blob, offset)
    if r.size_hint != XBOX_P8:
        raise RasterRefused("not a P8 record (format 0x%02x)" % r.size_hint,
                            offset)
    pals = xbox_palettes(blob, offset)
    if not 0 <= palette < len(pals):
        raise RasterRefused("palette %d of %d" % (palette, len(pals)), offset)
    at, w, h, need = _xbox_level(r, level)
    limit = len(blob) if extent is None else min(len(blob), offset + extent)
    if at + need > limit:
        raise RasterRefused("P8 %dx%d runs past the record" % (w, h), offset)
    # The next palette ends this one, and so does the record.
    pal = xbox_palette_colours(blob, offset, pals[palette], min(
        [limit] + [offset + p for p in pals if p > pals[palette]]))
    pal += [(0, 0, 0, 0)] * (256 - len(pal))
    order = xboxtexture.morton_offsets(w, h)
    raw = blob[at:at + need]
    idx = bytes(raw[o] for o in order)
    return px.indexed_to_rgba(idx, pal, w, h), w, h, "P8"


def _xbox_level(r, level):
    """`(offset, width, height, bytes)` of one level of an Xbox raster."""
    spec = XBOX_FORMATS.get(r.size_hint)
    kind, unit = ("swizzled", 1) if r.size_hint == XBOX_P8 else spec[1:3]
    at = r.data_at
    for k in range(level + 1):
        w, h = max(1, r.width >> k), max(1, r.height >> k)
        need = (((w + 3) // 4) * ((h + 3) // 4) * unit if kind == "blocks"
                else w * h * unit)
        if k < level:
            at += need
    return at, w, h, need


def xbox_rgba(blob, offset, extent=None, level=0, palette=0):
    r = xbox_raster(blob, offset)
    if r.size_hint == XBOX_P8:
        return xbox_p8_rgba(blob, offset, palette, extent, level)
    spec = XBOX_FORMATS.get(r.size_hint)
    if spec is None:
        raise RasterRefused("Xbox format code 0x%02x is not decoded here "
                            "(0x0C, 0x0E, 0x0F, 0x0B, 0x06, 0x07, 0x3A are)"
                            % r.size_hint, offset)
    label, kind, unit, mode = spec
    s0, w, h, need = _xbox_level(r, level)
    limit = len(blob) if extent is None else min(len(blob), offset + extent)
    if s0 + need > limit:
        raise RasterRefused("%s %dx%d needs %d bytes at +%d; the record ends "
                            "first" % (label, w, h, need, s0 - offset),
                            offset)
    if kind == "blocks":
        return px.decode_blocks(blob, s0, w, h, unit, mode), w, h, label
    order = xboxtexture.morton_offsets(w, h)
    out = bytearray(w * h * 4)
    if r.size_hint == 0x3A:                 # R, G, B, A in memory
        for i, o in enumerate(order):
            out[4 * i:4 * i + 4] = blob[s0 + 4 * o:s0 + 4 * o + 4]
        return bytes(out), w, h, label
    for i, o in enumerate(order):           # B, G, R, A in memory
        s = s0 + 4 * o
        out[4 * i] = blob[s + 2]
        out[4 * i + 1] = blob[s + 1]
        out[4 * i + 2] = blob[s]
        out[4 * i + 3] = blob[s + 3] if r.size_hint == 0x06 else 255
    return bytes(out), w, h, label


# -------------------------------------------------------------- Xbox 360 ----
X360_SIZES = 0x20
X360_RECORD_SIZE = 0x2C
X360_DATA = 0x30
X360_FETCH = 0x44
X360_FORMATS = {
    0x12: ("DXT1", 8, "punchthrough"),
    0x13: ("DXT2/3", 16, "explicit"),
    0x14: ("DXT4/5", 16, "interpolated"),
    0x06: ("8_8_8_8", 4, None),
    0x02: ("8", 1, None),
}


def tiled_offset(x, y, width, log_bpp):
    """Element index of `(x, y)` in a Xenos tiled surface `width` elements
    wide — the published `XGAddress2DTiledOffset` arithmetic. `log_bpp` is
    log2 of the bytes per element: 0 for 8-bit, 2 for 32-bit, 3 for a DXT1
    block, 4 for a DXT2-5 block."""
    aligned = (width + 31) & ~31
    macro = ((x >> 5) + (y >> 5) * (aligned >> 5)) << (log_bpp + 7)
    micro = ((x & 7) + ((y & 6) << 2)) << log_bpp
    off = (macro + ((micro & ~15) << 1) + (micro & 15)
           + ((y & 8) << (3 + log_bpp)) + ((y & 1) << 4))
    return (((off & ~511) << 3) + ((off & 448) << 2) + (off & 63)
            + ((y & 16) << 7)
            + (((((y & 8) >> 2) + (x >> 3)) & 3) << 6)) >> log_bpp


def _swap(data, endian):
    """Undo the fetch constant's endian field: 1 = 8-in-16, 2 = 8-in-32."""
    if endian == 1:
        out = bytearray(len(data))
        out[0::2] = data[1::2]
        out[1::2] = data[0::2]
        return bytes(out)
    if endian == 2:
        out = bytearray(len(data))
        out[0::4] = data[3::4]
        out[1::4] = data[2::4]
        out[2::4] = data[1::4]
        out[3::4] = data[0::4]
        return bytes(out)
    return bytes(data)


def _x360_fields(blob, offset):
    d0, d1, d2, _d3, d4, d5 = struct.unpack_from(">6I", blob,
                                                 offset + X360_FETCH)
    last = d4 >> 6 & 15
    return {"last_level": last, "packed": bool(d5 >> 11 & 1),
            "chain_at": (d5 >> 12) * 4096 if last else 0,
            "type": d0 & 3, "tiled": bool(d0 >> 31),
            "pitch": ((d0 >> 22) & 0x1FF) * 32,
            "format": d1 & 0x3F, "endian": (d1 >> 6) & 3,
            "width": (d2 & 0x1FFF) + 1, "height": ((d2 >> 13) & 0x1FFF) + 1}


def x360_raster(blob, offset):
    if offset < 0 or offset + X360_FETCH + 24 > len(blob):
        raise RasterRefused("an Xbox 360 texture record needs %d bytes at %d"
                            % (X360_FETCH + 24, offset), offset)
    f = _x360_fields(blob, offset)
    if f["type"] != 2:
        raise RasterRefused("fetch constant type %d is not a texture (2)"
                            % f["type"], offset)
    w2, h2 = struct.unpack_from(">HH", blob, offset + X360_SIZES)
    if (w2, h2) != (f["width"], f["height"]):
        raise RasterRefused("the record states %dx%d and its fetch constant "
                            "%dx%d" % (w2, h2, f["width"], f["height"]),
                            offset)
    data = struct.unpack_from(">I", blob, offset + X360_DATA)[0]
    size = struct.unpack_from(">I", blob, offset + X360_RECORD_SIZE)[0]
    name = blob[offset:offset + 32].split(b"\0", 1)[0]
    label = X360_FORMATS.get(f["format"], ("Xenos format 0x%02x"
                                           % f["format"],))[0]
    return Raster(X360, offset, f["width"], f["height"], label,
                  f["last_level"] + 1,
                  name.decode("latin-1"), offset + data, size)


#: Where the texels start: the word at +0x30 states it, and it is 0x1000 on
#: every record measured — the fixed offset `model.consoletexture` read gave
#: byte-identical pixels to the +0x30 reading on all 4,328 distinct Xbox 360
#: records both decoded (2026-10-24). A record shorter than this is refused
#: by `x360_record`.
X360_HEADER = 0x1000


def x360_record(blob, offset, size):
    """`dict` of what an Xbox 360 record states, without decoding it.

    From `model.consoletexture` (2026-10-24), for `codecs.aptpack`. Unlike
    `x360_raster` it reports a record whose sizes or fetch-constant type
    disagree instead of refusing it; `label` is None for a data format this
    module does not decode.
    """
    if offset + X360_FETCH + 24 > len(blob) or size < X360_HEADER:
        raise RasterRefused("an Xbox 360 texture record is at least 0x%x "
                            "bytes; this one has %d" % (X360_HEADER, size),
                            offset)
    f = _x360_fields(blob, offset)
    w2, h2 = struct.unpack_from(">HH", blob, offset + X360_SIZES)
    out = dict(f)
    out.update(stated=(w2, h2),
               total=struct.unpack_from(">I", blob,
                                        offset + X360_RECORD_SIZE)[0],
               name=blob[offset:offset + 32].split(b"\0", 1)[0]
               .decode("latin-1"),
               label=X360_FORMATS.get(f["format"], (None,))[0])
    return out


def _x360_layout(fmt, width, height, pitch, tiled=True):
    """`(elements wide, elements high, log2 bytes per element, element pitch,
    rows, bytes per element)` of a level-0 surface; an element is a texel or a
    4 x 4 block. Tiled surfaces are padded to 32-element macro tiles each way;
    a linear one is `pitch` wide (bytes / texels, as the fetch constant states
    it) and exactly as high as the picture."""
    _label, unit, mode = X360_FORMATS[fmt]
    blocks = mode is not None
    if blocks:
        ew, eh = (width + 3) // 4, (height + 3) // 4
        log_bpp = 3 if unit == 8 else 4
    else:
        ew, eh = width, height
        log_bpp = {4: 2, 1: 0}[unit]
    if tiled:
        pitch_ = max((pitch // 4) if blocks else pitch, ew)
        pitch_ = (pitch_ + 31) & ~31
        rows_ = (eh + 31) & ~31
    else:
        pitch_ = max((pitch // 4) if blocks else pitch, ew)
        rows_ = eh
    return ew, eh, log_bpp, pitch_, rows_, unit


def x360_padded_size(fmt, width, height, pitch, tiled=True):
    """Bytes level 0 occupies from the texel start (`model.consoletexture`'s
    name for it, kept; the arithmetic is `_x360_layout`'s)."""
    _ew, _eh, _lb, pitch_, rows_, unit = _x360_layout(fmt, width, height,
                                                      pitch, tiled)
    return pitch_ * rows_ * unit


#: Levels whose shorter side is at most 16 texels (log2 4) are packed.
_X360_TAIL_LOG = 4
_X360_PAGE = 4096
_X360_LINEAR_ROW = 256


def _log2_up(value):
    return (value - 1).bit_length()


def _x360_tail(width, height, level):
    """`(first packed level, x, y)` of a packed `level`, in texels, or None.

    The published packed-mip arrangement (Xenia `GetPackedMipOffset`,
    re-written from the rule): the first three sit 16, 8 and 4 texels along
    the shorter direction, the rest along the longer one.
    """
    lw, lh = _log2_up(width), _log2_up(height)
    first = max(0, min(lw, lh) - _X360_TAIL_LOG)
    if level < first:
        return None
    k = level - first
    wide = lw > lh
    if k < 3:
        near = 16 >> k
        return (first, 0, near) if wide else (first, near, 0)
    far = (1 << (max(lw, lh) - first)) >> (k - 2)
    return (first, far, 0) if wide else (first, 0, far)


def _x360_level(f, width, height, level):
    """Where one level is and how its surface is laid out.

    `(offset from the texels, elements wide, elements high, log2 bytes per
    element, element pitch, rows, bytes per element, x, y)`; x and y are the
    level's corner inside its surface, in elements.
    """
    fmt, tiled = f["format"], f["tiled"]
    _label, unit, mode = X360_FORMATS[fmt]
    side = 4 if mode is not None else 1

    def surface(k):
        w, h = max(1, width >> k), max(1, height >> k)
        pitch = f["pitch"] if k == 0 else (
            max(w, 32 * side) if tiled else max(w, _X360_LINEAR_ROW // unit))
        return _x360_layout(fmt, w, h, pitch, tiled)

    def size(layout, tail):
        rows = max(layout[4], 32) if tail else layout[4]
        need = layout[3] * rows * layout[5]
        return (need + _X360_PAGE - 1) // _X360_PAGE * _X360_PAGE

    tail = _x360_tail(width, height, level) if f["packed"] else None
    holder = tail[0] if tail else level
    at = 0
    if holder:
        at = f["chain_at"]
        for k in range(1, holder):
            at += size(surface(k), False)
    ew, eh = ((max(1, width >> level) + side - 1) // side,
              (max(1, height >> level) + side - 1) // side)
    _w, _h, log_bpp, pitch, rows, unit = surface(holder)
    x, y = (tail[1] // side, tail[2] // side) if tail else (0, 0)
    return at, ew, eh, log_bpp, pitch, max(rows, y + eh), unit, x, y


@functools.lru_cache(maxsize=16)
def _x360_cells(x0, y0, ew, eh, pitch, log_bpp, unit, tiled):
    """Byte offset of each element of a level, in row order."""
    if tiled:
        return tuple(tiled_offset(x, y, pitch, log_bpp) * unit
                     for y in range(y0, y0 + eh) for x in range(x0, x0 + ew))
    return tuple((y * pitch + x) * unit
                 for y in range(y0, y0 + eh) for x in range(x0, x0 + ew))


def x360_rgba(blob, offset, extent=None, level=0, palette=0):
    r = x360_raster(blob, offset)
    f = _x360_fields(blob, offset)
    spec = X360_FORMATS.get(f["format"])
    if spec is None:
        raise RasterRefused("Xenos data format 0x%02x is not decoded here "
                            "(0x12, 0x13, 0x14, 0x06, 0x02 are)" % f["format"],
                            offset)
    if not 0 <= level <= f["last_level"]:
        raise RasterRefused("level %d of %d" % (level, r.levels), offset)
    label, unit, mode = spec
    limit = len(blob) if extent is None else min(len(blob), offset + extent)
    blocks = mode is not None
    at, ew, eh, log_bpp, pitch, rows_, unit, x0, y0 = _x360_level(
        f, r.width, r.height, level)
    w, h = max(1, r.width >> level), max(1, r.height >> level)
    start = r.data_at + at
    need = pitch * rows_ * unit
    if start + need > limit:
        raise RasterRefused("%s %dx%d needs %d bytes at +%d; the record ends "
                            "first" % (label, w, h, need, start - offset),
                            offset)
    data = _swap(blob[start:start + need], f["endian"])
    linear = b"".join([data[s:s + unit] for s in _x360_cells(
        x0, y0, ew, eh, pitch, log_bpp, unit, f["tiled"])])
    if blocks:
        return (px.decode_blocks(bytes(linear), 0, w, h, unit, mode),
                w, h, label)
    if unit == 1:
        out = bytearray(w * h * 4)
        out[0::4] = linear
        out[1::4] = linear
        out[2::4] = linear
        out[3::4] = b"\xff" * (w * h)
        return bytes(out), w, h, label
    # 8_8_8_8 after the 8-in-32 swap reads B, G, R, A — D3DFMT_A8R8G8B8.
    out = bytearray(w * h * 4)
    out[0::4] = linear[2::4]
    out[1::4] = linear[1::4]
    out[2::4] = linear[0::4]
    out[3::4] = linear[3::4]
    return bytes(out), w, h, label


# ------------------------------------------------------------------- PSP ----
PSP_PALETTE = 0x08
PSP_WIDTH = 0x0C
PSP_LEVELS = 0x38
PSP_TPSM = 0x84
PSP_NAME = 0x8C
PSP_LEVEL_COUNT = 0xB2
PSP_SWIZZLED = 0x104
#: The older record of `SUPR/OLD/Car13.bgv` (six retail discs of Legends), a car
#: left over from before the release: the pixels start at +240 instead of +272,
#: and the swizzle word is at +224. The fields before it are the same
#: [decoded; the six copies are one file]. Writing it stays refused.
PSP_OLD_LEVEL0 = 0xF0
PSP_OLD_SWIZZLED = 0xE0
PSP_TPSM_DEPTH = {5: 8, 4: 4, 3: 32}
PSP_FORMAT_LABEL = {5: "T8", 4: "T4", 3: "8888"}


def _psp_swizzled_at(blob, offset):
    """Where the record's swizzle word is: its last field before the pixels."""
    level0 = struct.unpack_from("<I", blob, offset + PSP_LEVELS)[0]
    return PSP_OLD_SWIZZLED if level0 == PSP_OLD_LEVEL0 else PSP_SWIZZLED


def psp_raster(blob, offset):
    if offset < 0 or offset + PSP_SWIZZLED + 4 > len(blob):
        raise RasterRefused("a PSP raster record needs %d bytes at %d"
                            % (PSP_SWIZZLED + 4, offset), offset)
    w, h, depth = struct.unpack_from("<3I", blob, offset + PSP_WIDTH)
    tpsm = struct.unpack_from("<I", blob, offset + PSP_TPSM)[0]
    if PSP_TPSM_DEPTH.get(tpsm) != depth:
        raise RasterRefused("GE format %d and depth %d do not agree; the bind "
                            "decodes T8, T4 and 8888 with a matching depth"
                            % (tpsm, depth), offset)
    if not (w and h and not w & (w - 1) and not h & (h - 1)):
        raise RasterRefused("the record states %dx%d, not a power of two"
                            % (w, h), offset)
    level0 = struct.unpack_from("<I", blob, offset + PSP_LEVELS)[0]
    if level0 <= _psp_swizzled_at(blob, offset):
        raise RasterRefused("level 0 is stated at +%d, inside the record's own "
                            "header" % level0, offset)
    return Raster(PSP, offset, w, h, PSP_FORMAT_LABEL[tpsm],
                  blob[offset + PSP_LEVEL_COUNT],
                  blob[offset+PSP_NAME:offset+PSP_NAME+32].split(b"\0",1)[0].decode("ascii",errors="replace"),
                  offset + level0, depth)


PSP_PALETTE_COUNT = 0xB0


def psp_palettes(blob, offset):
    """How many palettes a PSP record states; 1 for a direct-color one."""
    r = psp_raster(blob, offset)
    return max(1, blob[offset + PSP_PALETTE_COUNT]) if r.size_hint != 32 else 1


def psp_rgba(blob, offset, extent=None, level=0, palette=0):
    r = psp_raster(blob, offset)
    depth = r.size_hint
    if not 0 <= level < max(1, r.levels):
        raise RasterRefused("level %d of %d" % (level, r.levels), offset)
    w, h = max(1, r.width >> level), max(1, r.height >> level)
    at = offset + struct.unpack_from("<I", blob,
                                     offset + PSP_LEVELS + 8 * level)[0]
    word = _psp_swizzled_at(blob, offset)
    swizzled = struct.unpack_from("<I", blob, offset + word)[0]
    row = px.psp_buffer_bytes(w, depth)
    rows_ = h if not swizzled else (h + px.PSP_BLOCK_ROWS - 1) // px.PSP_BLOCK_ROWS * px.PSP_BLOCK_ROWS
    limit = len(blob) if extent is None else min(len(blob), offset + extent)
    if at <= offset + word or at + row * rows_ > limit:
        raise RasterRefused("level %d (%d x %d bytes) runs past the record"
                            % (level, row, rows_), offset)
    raw = blob[at:at + row * rows_]
    if swizzled:
        raw = px.psp_unswizzle(raw, row, rows_)
    if depth == 32:
        return (b"".join(raw[y * row:y * row + 4 * w] for y in range(h)),
                w, h, r.format_label)
    entries = 256 if depth == 8 else 16
    pal_at = (offset + struct.unpack_from("<I", blob, offset + PSP_PALETTE)[0]
              + 4 * entries * palette)
    if pal_at + 4 * entries > limit:
        raise RasterRefused("the %d-entry palette runs past the record"
                            % entries, offset)
    pal = [tuple(blob[pal_at + 4 * i:pal_at + 4 * i + 4])
           for i in range(entries)]
    if depth == 4:
        # Low nibble first, as the GE reads T4 (and as `pspvehicleskin` does).
        idx = bytearray()
        for y in range(h):
            line = raw[y * row:(y + 1) * row]
            idx += bytes(v for b in line for v in (b & 15, b >> 4))[:w]
        idx = bytes(idx)
    else:
        idx = b"".join(raw[y * row:y * row + w] for y in range(h))
    return px.indexed_to_rgba(idx, pal, w, h), w, h, r.format_label


# ----------------------------------------------------------------- shared ----
def family(blob, offset, big_endian=False):
    """`XBOX`, `X360`, `PSP`, or `None` — read off the record's own fields.

    Big-endian is X360 only; little-endian is Xbox when the D3D resource word
    opens the record and PSP when the GE format agrees with the depth. A PS2
    record satisfies neither (its +0 is 0 and its +0x84 is inside the CLUT
    pointer table), which is why `None` is the PS2 answer here.
    """
    try:
        if big_endian:
            x360_raster(blob, offset)
            return X360
        if offset + 4 <= len(blob) and \
                struct.unpack_from("<I", blob, offset)[0] == XBOX_COMMON:
            return XBOX
        psp_raster(blob, offset)
        if struct.unpack_from("<I", blob, offset + 4)[0] == 0:
            return PSP
    except (RasterRefused, struct.error):
        return None
    return None


def raster(blob, offset, big_endian=False):
    """The record's own statement, or raise `RasterRefused`."""
    fam = family(blob, offset, big_endian)
    if fam == XBOX:
        return xbox_raster(blob, offset)
    if fam == X360:
        return x360_raster(blob, offset)
    if fam == PSP:
        return psp_raster(blob, offset)
    raise RasterRefused("record at %d is not an Xbox, Xbox 360 or PSP "
                        "texture this module reads" % offset, offset)


def rgba(blob, offset, big_endian=False, extent=None, level=0, palette=0):
    """`(rgba, width, height, format label, family)` of one level, or raise."""
    fam = family(blob, offset, big_endian)
    fn = {XBOX: xbox_rgba, X360: x360_rgba, PSP: psp_rgba}.get(fam)
    if fn is None:
        raise RasterRefused("record at %d is not an Xbox, Xbox 360 or PSP "
                            "texture this module reads" % offset, offset)
    out = fn(blob, offset, extent, level, palette)
    return out + (fam,)


def stored(blob, offset, big_endian=False, extent=None):
    """`(raster, palettes, levels)` — what the record holds and this decodes.

    `levels` counts the ones whose bytes are inside the record; a chain a
    record states and does not hold whole ends where the bytes do. Raises
    `RasterRefused` when level 0 itself does not decode.
    """
    r = raster(blob, offset, big_endian)
    limit = len(blob) if extent is None else min(len(blob), offset + extent)
    count, levels = 1, 0
    if r.family == XBOX:
        if r.size_hint != XBOX_P8 and r.size_hint not in XBOX_FORMATS:
            xbox_rgba(blob, offset, extent)
        if r.size_hint == XBOX_P8:
            count = len(xbox_palettes(blob, offset))
            limit = min([limit] + [offset + at for at in
                                   xbox_palettes(blob, offset)
                                   if offset + at > r.data_at])
        ends = [sum(_xbox_level(r, k)[::3]) for k in range(max(1, r.levels))]
    elif r.family == X360:
        f = _x360_fields(blob, offset)
        if f["format"] not in X360_FORMATS:
            x360_rgba(blob, offset, extent)
        ends = []
        for k in range(f["last_level"] + 1):
            at, _w, _h, _b, pitch, rows, unit, _x, _y = _x360_level(
                f, r.width, r.height, k)
            ends.append(r.data_at + at + pitch * rows * unit)
    else:
        count = psp_palettes(blob, offset)
        ends = []
        for k in range(max(1, min(8, r.levels))):
            at = struct.unpack_from("<I", blob, offset + PSP_LEVELS + 8 * k)[0]
            row = px.psp_buffer_bytes(max(1, r.width >> k), r.size_hint)
            ends.append(offset + at + row * max(1, r.height >> k)
                        if at > _psp_swizzled_at(blob, offset) else limit + 1)
    for end in ends:
        if end > limit:
            break
        levels += 1
    if not levels or not count:
        rgba(blob, offset, big_endian, extent)          # says which it is
        raise RasterRefused("the record states no level this reader finds",
                            offset)
    return r, count, levels


def tracks(blob, offset, big_endian, extent, label, obj=None,
           palette_label="%s color %d"):
    """`[preview.ImageTrack]` — one per palette, each with its mip levels.

    Pixels decode when asked for; a record that will not decode is one track
    carrying the reason.
    """
    from ..core import preview
    try:
        r, count, levels = stored(blob, offset, big_endian, extent)
    except RasterRefused as exc:
        width = height = 0
        try:
            r = raster(blob, offset, big_endian)
            width, height = r.width, r.height
        except RasterRefused:
            pass
        return [preview.ImageTrack(label=label, width=width, height=height,
                                   note="not decoded: %s" % exc.message,
                                   obj=obj)]

    def decode(level, palette):
        return lambda: rgba(blob, offset, big_endian, extent, level,
                            palette)[0]

    said = note(r.family, r.format_label)
    return [preview.ImageTrack(
        label=palette_label % (label, k) if k else label, width=r.width,
        height=r.height, rgba=decode(0, k), obj=obj,
        note=said if count == 1 else "%s Color %d of %d." % (said, k, count),
        levels=[preview.ImageLevel(max(1, r.width >> n), max(1, r.height >> n),
                                   decode(n, k)) for n in range(1, levels)])
        for k in range(count)]


def note(family_name, label, swizzled_label=True):
    """The evidence sentence a preview carries."""
    return {
        XBOX: "Xbox %s, NV2A D3D texture resource (D3DFORMAT word at +12, "
              "pixels at D3DResource.Data). Evidence claim "
              "gen23raster.xbox [OBS]." % label,
        X360: "Xbox 360 %s, Xenos tiled (fetch constant at +0x44, "
              "XGAddress2DTiledOffset untiled). Evidence claim "
              "gen23raster.x360 [OBS]." % label,
        PSP: "PSP %s, GE record (level 0 at +0x38, %s). Evidence claim "
             "gen23raster.psp [OBS]."
             % (label, "16x8 block swizzle" if swizzled_label else "linear"),
    }.get(family_name, label)
