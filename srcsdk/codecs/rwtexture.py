"""
srcsdk.codecs.rwtexture — semantic decoding of RenderWare native textures.

The second semantic layer, built the same way as `rwgeometry`: it sits on the
already-proven `rwstream` chunk tree, interprets the interior of specific
leaves, and has no `build()`. Editing a texture dictionary still goes through
`texdict`/`rwstream`, which preserves every byte this module does not model, so
a wrong reading here can never corrupt a file.

What this decodes, and what it deliberately does not
----------------------------------------------------
It decodes the **descriptor**: platform, name, mask name, filter and addressing
modes, dimensions, depth, mip level count, format code, and the exact extent of
the pixel and palette regions.

It **also decodes pixels**, on every layout the corpus holds pixels for: PS2
4-, 8- and 32-bit, and both Xbox block sizes. `NativeTexture.rgba()` returns RGBA
bytes and `image_tracks()` turns a dictionary into rows the Explorer's Image tab
renders.

Counted 2026-07-29, **per title**, because evidence about Burnout 1 is evidence
about Burnout 1 until it is located in a Burnout 2 image:

  * **Burnout 2** — the title this SDK gates on, and the denominator the tests
    assert. 319 descriptors in three `.dic` dictionaries: **119 PS2** (110 PAL8,
    9 PAL4) and **200 Xbox** (70 DXT1, 130 DXT4/DXT5). All 319 decode and all
    319 render. No GameCube dictionary is present.
  * **Burnout 1** — compatibility corpus. 302 descriptors: 82 PS2, 110 Xbox,
    and **110 GameCube**, and all 302 render since 2026-12-23.

*Superseded, kept because its search will be re-run:* this paragraph said the
110 GameCube descriptors "carry no pixel payload at all — the dictionary is a
manifest". Nobody had read past the platform word. Each record states its
size, its raster format and its payload length, the length equals the GX size
of that format to the byte on 110 of 110, and the pictures are the PS2
build's (`_decode_gamecube`).

The three facts that closed the pixel layouts were all read out of the data:

  * a PS2 payload is **two GS transfer packets**, and the raster info block
    states the length of each, so the palette's position is stated rather than
    searched for;
  * the second packet's `TRXREG` gives the CLUT geometry, which is why 4 bpp
    looked anomalous — its CLUT transfer is 8x3 and only 16 entries are used;
  * which alpha form each Xbox compression code uses, decided by comparing the
    alpha channel against the PS2 copies of the same textures.

Why the layouts are trustworthy
-------------------------------
Every reading here is checked by arithmetic on the real corpus, not asserted:

  * **Xbox.** 92-byte header, then `imageSize` bytes. `92 + imageSize` equals
    the declared payload length for **200 of 200** textures — no exceptions,
    no slack. A wrong header size or a misplaced `imageSize` field could not
    survive that.
  * **Xbox compression.** `imageSize` divided by the number of 4x4 blocks is
    exactly 8.0 for every `dxtFormat == 12` texture (70) and exactly 16.0 for
    every `dxtFormat == 15` texture (130). Two clean integers over 200 samples,
    zero outliers. **Which DXT variant produces them is no longer a shape
    hypothesis:** 12 and 15 are the Xbox `D3DFORMAT` codes for DXT1 and
    DXT4/DXT5, and both the measured block size and the measured alpha form
    agree with those names. Only DXT4-versus-DXT5 stays open, and the two share
    one code, so no reading of this field could separate them.
  * **Xbox mipmaps.** `rwRASTERFORMATMIPMAP` in the format word and
    `numMipLevels` a few bytes later are read from different fields and agree on
    310 of 310 — flag clear exactly when there is one level. Both offsets are
    therefore right, and neither was assumed from the other.
  * **PS2.** The raster chunk tiles into a 64-byte info header and a payload,
    for 119 of 119. The payload exceeds `width * height * depth / 8` by a
    constant that depends only on the depth and not at all on the image size:
    **1184 bytes on all 110 8-bit textures and 256 on all 9 4-bit ones**. A
    residual that stays fixed while the pixel count varies over a 128x range is
    a strong statement that the pixel extent is computed correctly. The
    residual's composition is now recovered as well — see `PS2_NON_PIXEL_BYTES`.
  * **PS2 format and depth.** The format word's palette bit and the separately
    stored depth agree on 201 of 201: PAL8 with 8 bpp, PAL4 with 4 bpp, neither
    with 32. Two fields, two offsets, one agreement.

Where the descriptor is officially specified
--------------------------------------------
It largely is, since 2026-07-29. The PS2 side is `_rwSkyNativeRaster` in
RenderWare's own `banull.c`; the Xbox side is `_rwD3D8NativeTexture` followed by
`_rwD3D8NativeRaster` in `d3d8texdic.c`; the platform ids are `RwPlatformID` in
`batype.h`; the format bits are `RwRasterFormat` in `rwcore.h`. Field names here
follow those structures rather than this project's earlier invented ones.

What that does **not** settle is which of them Burnout uses and how — a
specification proves a layout exists, not that this engine chose it. So every
claim below still carries the corpus measurement that decided it, and
`provenance.witness_ceiling` refuses to let a specification alone be graded as
an observation.

Stdlib-only.
"""
import collections
import struct

from ..bin import rwchunk
from ..core import provenance
from ..validate.framework import Checker

# ----------------------------------------------------------- platform id -----
# The native texture's first word, and it is drawn from **two different
# namespaces** depending on which driver wrote the file. Worth stating plainly,
# because reading one as the other is how a GameCube dictionary comes out looking
# like a corrupt PS2 one.
#
# 1. `RwPlatformID`, first-party, from `batype.h` — and Criterion committed to
#    it in the header: "These are the Criterion internal platform identifies.
#    IMPORTANT NOTE: DO NOT UNDER ANY CIRCUMSTANCES CHANGE THESE VALUES."
#
#        rwID_PCD3D7 = 1, rwID_PCOGL = 2, rwID_MAC = 3, rwID_PS2 = 4,
#        rwID_XBOX = 5, rwID_GAMECUBE = 6, rwID_SOFTRAS = 7,
#        rwID_PCD3D8 = 8, rwID_PCD3D9 = 9, rwID_PSP = 10
#
#    The D3D8 driver writes `nativeTexture.id = rwID_PCD3D8` (8); the Xbox driver
#    writes 5, which is what the corpus holds. So the Xbox id is now officially
#    named rather than borrowed from a community enum.
#
# 2. A **FOURCC**, which is what the PS2 texture path writes instead --
#    'PS2\0' = 0x00325350, not `rwID_PS2` = 4. The enum value does appear on PS2,
#    but for native *geometry* (`world/pipe/p2/sky2/native.c` uses `rwID_PS2`),
#    never for a texture. The two are not interchangeable and nothing in the
#    corpus mixes them.
PLATFORM_PS2 = 0x00325350       # FOURCC 'PS2\0' — not rwID_PS2
PLATFORM_XBOX = 5               # rwID_XBOX
PLATFORM_GAMECUBE = 6           # rwID_GAMECUBE
PLATFORM_D3D8 = 8               # rwID_PCD3D8 — PC, absent from this corpus
PLATFORM_NAMES = {PLATFORM_PS2: "ps2", PLATFORM_XBOX: "xbox",
                  PLATFORM_GAMECUBE: "gamecube", PLATFORM_D3D8: "d3d8"}

# GameCube writes its platform id **big-endian**, so the word reads as
# 0x06000000 on a little-endian host. That is not a GameCube quirk of this
# format: the RenderWare chunk *header* is always little-endian, while a chunk's
# *payload* carries the authoring host's byte order. The same rule was
# established independently on RWA wave banks and on the Value Database
# container, and this is the third witness for it.
PLATFORM_BIG_ENDIAN = {PLATFORM_GAMECUBE}

XBOX_HEADER_SIZE = 92       # measured: 92 + imageSize == payload, 200/200
PS2_INFO_SIZE = 64          # the raster info sub-chunk, 119/119

# Bytes of payload a PS2 texture carries beyond its pixels, **by depth**.
# Measured: 1184 on all 110 8-bit textures and 256 on all 9 4-bit ones, exactly,
# with no dependence on image size.
#
# **The composition is now recovered, and it is not what the arithmetic
# suggested.** The payload is two GS transfer packets, and the raster info block
# states the length of each: the words at +48 and +52 sum to the payload length
# on 119 of 119 textures. Each packet opens with 80 bytes of GIF tags — an A+D
# tag writing TRXPOS/TRXREG/TRXDIR, then an IMAGE tag whose NLOOP is the data
# length — so the residual is 80 + 80 + the CLUT, and the earlier "160 bytes of
# overhead" was simply the two tag blocks.
#
# The CLUT size comes from the packet's own TRXREG, which is why 4 bpp looked
# anomalous: the CLUT transfer is 16x16 (1024 B, 256 entries) at 8 bpp and
# **8x3 (96 B)** at 4 bpp, where only the first 16 entries are used and the rest
# is padding. 1184 = 80 + 80 + 1024 and 256 = 80 + 80 + 96, exactly.
#
# A 32-bit texture has no CLUT, so it is one packet: 80 bytes of tags. The two
# the Burnout 1 and 2 PS2 discs hold (`fxgravel` is one) have exactly that, and
# their raster info states a CLUT region of 0 (2026-12-23). They were reported
# as a depth nobody had measured.
PS2_NON_PIXEL_BYTES = {8: 1184, 4: 256, 32: 80}

# The GS transfer packet that opens each PS2 region: an A+D GIFtag with three
# register writes (16 + 3*16), then an IMAGE GIFtag (16). Measured constant
# across the corpus, and cross-checked against the NLOOP fields it contains.
PS2_PACKET_BYTES = 80
OFF_PS2_REGION_SIZES = 48   # two words in the raster info: image, then CLUT
# CLUT entries the engine actually indexes, by depth. The transfer is larger at
# 4 bpp (24 entries) and the excess is never addressable.
PS2_CLUT_ENTRIES = {8: 256, 4: 16}

# Depths whose page interleave is established. **Both**, now: 8 bpp measures a
# mean RGB difference of 3.53 against the Xbox copies of the same textures and
# 4 bpp measures 2.95, once the nibbles are expanded *before* de-interleaving
# rather than after. The earlier 35.63 was an ordering error, not a missing
# layout — see `model.pixels.unswizzle4`.
PS2_DECODED_DEPTHS = (32, 8, 4)

# Bytes per 4x4 block, measured from imageSize over block count on 200 Xbox
# textures with zero outliers.
XBOX_BLOCK_BYTES = {12: 8, 14: 16, 15: 16}

# The field these codes live in is officially `_rwD3D8NativeRaster.dxtFormat`,
# commented "1-5 for DXT format 0 for normal" — but **Burnout's Xbox textures do
# not hold 1..5, they hold 12 and 15**, and that is a platform difference rather
# than a disagreement. On Xbox the byte carries a raw `D3DFORMAT`, whose DXT
# codes two independent witnesses in the corpus put at exactly those values:
#
#   * NV2A hardware:  NV097_SET_TEXTURE_FORMAT_COLOR_L_DXT1_A1R5G5B5 == 0x0C
#                     (nxdk-master/lib/pbkit/nv_regs.h:547)
#   * Xbox D3DFORMAT: D3DFMT_DXT1 == 0x0C, DXT2/DXT3 == 0x0E, DXT4/DXT5 == 0x0F
#                     (librw-master/src/d3d/rwxbox.h:150)
#
# So the names are no longer a shape hypothesis: 12 **is** DXT1 and 15 **is**
# DXT4-or-DXT5. The pair genuinely cannot be separated by the code — DXT4 and
# DXT5 share 0x0F — and both are 16-byte blocks with interpolated alpha, which
# is why the measured block size and alpha form agree with either. They differ
# only in whether RGB is premultiplied by alpha, and the measured RGB agreement
# with the PS2 copies (mean 3.53, i.e. plain DXT quantization) fits the
# non-premultiplied form; DXT5 is therefore the better reading of the two, and
# is an inference, not the measurement.
XBOX_DXT_NAMES = {0: "uncompressed", 12: "DXT1", 14: "DXT2/DXT3",
                  15: "DXT4/DXT5"}
XBOX_COMPRESSION_HINT = {12: "DXT1 -- 8 B/4x4 block, punchthrough alpha",
                         14: "DXT2/DXT3 -- 16 B/4x4 block, explicit alpha",
                         15: "DXT4/DXT5 -- 16 B/4x4 block, interpolated alpha"}

# **Which alpha form each code uses is measured**, not assumed, and the D3DFORMAT
# names above agree with the measurement independently. Decoding the 106 textures
# that occur on both consoles and comparing the *alpha* channel against the PS2
# copies gives a mean difference of 8.86 for the interpolated form and 39.92 for
# the explicit four-bit table — a 4.5x separation on the one channel that
# distinguishes them, over the whole shared set. The RGB halves are identical
# either way, which is why an RGB metric could never have decided it.
# Code 14 is the D3DFORMAT of the explicit table, read here as the Generation
# 2/3 records read it (`model.gen23raster.XBOX_FORMATS`).
XBOX_ALPHA_MODE = {12: "punchthrough", 14: "explicit", 15: "interpolated"}

FILTER_NAMES = {0: "none", 1: "nearest", 2: "linear", 3: "mipnearest",
                4: "miplinear", 5: "linearmipnearest", 6: "linearmiplinear"}
ADDRESS_NAMES = {0: "none", 1: "wrap", 2: "mirror", 3: "clamp", 4: "border"}

# ------------------------------------------------------- raster format -------
# `RwRasterFormat`, quoted from RenderWare's own `rwcore.h`. [OFFICIAL]
#
# The field is two bytes wide and packs two things: the high byte is the pixel
# format class, the low byte is the *raster type* (4 == rwRASTERTYPETEXTURE).
# The PS2 driver writes it in one line, which is where the packing is stated
# rather than guessed:
#
#     nativeRaster.format = ((RwUInt16) raster->cFormat << 8) | raster->cType;
#         -- rwsdk/driver/nullsky/banull.c, writeTEXToStream
#
# Named here so Explorer can print "8888 | PAL8, texture" instead of a number.
RASTER_FORMAT_1555 = 0x0100
RASTER_FORMAT_565 = 0x0200
RASTER_FORMAT_4444 = 0x0300
RASTER_FORMAT_LUM8 = 0x0400
RASTER_FORMAT_8888 = 0x0500
RASTER_FORMAT_888 = 0x0600
RASTER_FORMAT_555 = 0x0A00
RASTER_FORMAT_PIXEL_MASK = 0x0F00

RASTER_PIXEL_NAMES = {
    0x0100: "1555", 0x0200: "565", 0x0300: "4444", 0x0400: "LUM8",
    0x0500: "8888", 0x0600: "888", 0x0700: "16", 0x0800: "24", 0x0900: "32",
    0x0A00: "555",
}
#: Modifier bits, ORed into the high byte alongside the pixel format.
RASTER_FORMAT_AUTOMIPMAP = 0x1000
RASTER_FORMAT_PAL8 = 0x2000
RASTER_FORMAT_PAL4 = 0x4000
RASTER_FORMAT_MIPMAP = 0x8000
RASTER_MODIFIER_NAMES = collections.OrderedDict([
    (RASTER_FORMAT_PAL4, "PAL4"), (RASTER_FORMAT_PAL8, "PAL8"),
    (RASTER_FORMAT_MIPMAP, "MIPMAP"), (RASTER_FORMAT_AUTOMIPMAP, "AUTOMIPMAP"),
])
#: `RwRasterType`, the low byte. Only NORMAL and TEXTURE are reachable from a
#: stream; the others are runtime-only raster kinds.
RASTER_TYPE_NAMES = {0: "normal", 1: "zbuffer", 2: "camera",
                     4: "texture", 5: "cameratexture"}

# `_rwSkyNativeRaster.version`, quoted from the PS2 driver's own read and write
# paths. [OFFICIAL] The three values it may take are stated by an RWASSERT:
#
#     RWASSERT((nativeRaster.version == 0) || (nativeRaster.version == 1)
#              || (nativeRaster.version == 2) || (nativeRaster.version == 0xffff));
#
# and 0xFFFF is documented in the same function as the sign extension an *older*
# 32-bit `format` field left behind — which is exactly why the field is a pair
# of 16-bit halves rather than one word, and exactly the mistake this codec made
# until 2026-07-29.
PS2_RASTER_VERSION_NAMES = {
    0: "0 - plain: pixels then palette, contiguous",
    1: "1 - twiddled 8-bit in the original format",
    2: "2 - ALTTEXFORM: the payload is DMA data, palette located separately",
    0xFFFF: "0xFFFF - sign extension from a pre-split 32-bit format field",
}
#: The version at which the palette stops following the pixels. The driver's
#: reader only does `raster->palette = raster->cpPixels + rasExt->sysMemSize`
#: when `version < 2`, so at version 2 the palette's position must be read from
#: the transfer — which is what `image_region`/`clut_region` do.
PS2_RASTER_VERSION_DMA = 2


def format_description(format_code, packed_type=True):
    """A raster format word as words: "8888 | PAL8".

    `packed_type` says whether the low byte carries an RwRasterType, which is a
    **platform difference, not a format difference** — the two drivers store the
    same information in different places:

      * **PS2** packs both: `format = (cFormat << 8) | cType`.
      * **D3D8 / Xbox** writes `format = RwRasterGetFormat(raster)` — flags
        only, low byte zero — and puts the type in its own `type` field.

    Returns "" for a missing code. Unrecognised bits are reported as a residue
    rather than dropped, so a format this table does not cover still prints
    something a reader can act on.
    """
    if not format_code:
        return ""
    pixel = format_code & RASTER_FORMAT_PIXEL_MASK
    parts = [RASTER_PIXEL_NAMES.get(pixel, "pixel:0x%04X" % pixel)]
    residue = format_code & 0xF000
    for bit, name in RASTER_MODIFIER_NAMES.items():
        if format_code & bit:
            parts.append(name)
            residue &= ~bit
    if residue:
        parts.append("unmodelled:0x%04X" % residue)
    out = " | ".join(parts)
    if not packed_type:
        return out
    rtype = format_code & 0xFF
    return "%s, %s" % (out, RASTER_TYPE_NAMES.get(rtype, "type:%d" % rtype))


class NativeTexture(object):
    """One decoded TEXTURENATIVE descriptor.

    `pixels_decoded` is always False and is a field rather than an omission on
    purpose: a consumer asking "can I show this image?" gets an answer instead
    of an absence, and the day T32 closes the flag flips in one place.
    """

    __slots__ = ("platform", "name", "mask", "filtering", "addressing_u",
                 "addressing_v", "width", "height", "depth", "levels",
                 "format_code", "raster_version", "raster_type",
                 "compression", "has_alpha",
                 "pixel_bytes", "extra_bytes", "payload_bytes", "offset",
                 "payload", "image_region", "clut_region", "payload_offset",
                 "gx_code", "gx_palette", "gx_palette_format", "gx_data")

    def __init__(self, **kw):
        for k in self.__slots__:
            setattr(self, k, kw.get(k))

    @property
    def pixels_decoded(self):
        """Can `rgba()` return an image for this texture?

        Was a class-level False for as long as T32 was open. It is now a
        *measured* property of the individual texture: the layouts that
        cross-platform agreement confirmed decode, and the one it did not
        (PS2 4 bpp) still reports why.
        """
        if self.platform == PLATFORM_XBOX:
            return ((self.compression in XBOX_BLOCK_BYTES or self.xbox_palettised)
                    and bool(self.payload) and bool(self.width))
        if self.platform == PLATFORM_PS2:
            return (self.depth in PS2_DECODED_DEPTHS and bool(self.payload)
                    and (self.depth == 32 or self.image_region is not None))
        if self.platform == PLATFORM_GAMECUBE:
            return self.gx_code is not None
        return False

    @property
    def xbox_palettised(self):
        """An Xbox D3DFMT_P8 raster: dxtFormat 0 with PAL8 or PAL4 in the format word.

        Layout measured on the 80 held in the RF 2003-03-28 Xbox prototype's
        Frontend/frontend.ps2 (b2-media lane, 2026-10-11): palette of 256 or
        32 BGRA entries, then width*height NV2A-swizzled 8-bit indices. See
        `model.xboxtexture`.
        """
        return (self.platform == PLATFORM_XBOX and self.compression == 0
                and bool((self.format_code or 0) & (RASTER_FORMAT_PAL8 | RASTER_FORMAT_PAL4)))

    def rgba(self):
        """Decoded pixels as RGBA bytes, row-major and top-down, or None.

        The extents are the file's own — an Xbox `imageSize`, a PS2 region
        length out of the raster info block. Only the interleave comes from
        `model.pixels`, and only where the corpus confirmed it.
        """
        if not self.pixels_decoded:
            return None
        from ..model import pixels as px
        try:
            if self.xbox_palettised:
                from ..model import xboxtexture
                return xboxtexture.p8_rgba(self.payload)
            if self.platform == PLATFORM_XBOX:
                return px.decode_blocks(
                    self.payload, XBOX_HEADER_SIZE, self.width, self.height,
                    XBOX_BLOCK_BYTES[self.compression],
                    XBOX_ALPHA_MODE.get(self.compression, "interpolated"))
            if self.platform == PLATFORM_GAMECUBE:
                return self._gx_rgba(self.gx_data, self.width, self.height)
            start = PS2_PACKET_BYTES
            if self.depth == 32:
                # Direct color: no CLUT region to reach past, nothing to
                # de-interleave. Two Burnout 1 textures take this path.
                return px.direct_rgba(self.payload, start,
                                      self.width, self.height)
            entries = PS2_CLUT_ENTRIES.get(self.depth, 256)
            palette = px.clut_rgba(
                self.payload, self.image_region + PS2_PACKET_BYTES, entries)
            indices = px.ps2_indices(self.payload, start, self.width,
                                     self.height, self.depth,
                                     self.image_region)
            return px.indexed_to_rgba(indices, palette,
                                      self.width, self.height)
        except Exception:                           # noqa: BLE001
            return None

    def _gx_rgba(self, at, width, height):
        from ..model import pixels as px
        return px.gx_rgba(self.payload, at, width, height, self.gx_code,
                          self.gx_palette, self.gx_palette_format)

    def level_pictures(self):
        """`[(width, height, decoder)]` of the mip levels below level 0.

        Every one is a picture this record stores. Levels that a record counts
        and does not hold are not listed.
        """
        from ..model import pixels as px
        out = []
        if not self.pixels_decoded:
            return out
        if self.platform == PLATFORM_GAMECUBE:
            at = self.gx_data + px.gx_payload_size(
                self.width, self.height, px.GX_KIND[self.gx_code])
            for k in range(1, self.levels or 1):
                w, h = max(1, self.width >> k), max(1, self.height >> k)
                out.append((w, h, lambda a=at, w=w, h=h:
                            self._gx_rgba(a, w, h)))
                at += px.gx_payload_size(w, h, px.GX_KIND[self.gx_code])
        elif self.platform == PLATFORM_XBOX and not self.xbox_palettised:
            # Each level is a size word and its blocks, like level 0's.
            at = XBOX_HEADER_SIZE + self.pixel_bytes
            unit = XBOX_BLOCK_BYTES[self.compression]
            mode = XBOX_ALPHA_MODE[self.compression]
            for k in range(1, self.levels or 1):
                w, h = max(1, self.width >> k), max(1, self.height >> k)
                need = ((w + 3) // 4) * ((h + 3) // 4) * unit
                if at + 4 + need > len(self.payload) or \
                        struct.unpack_from("<I", self.payload, at)[0] != need:
                    break
                out.append((w, h, lambda a=at + 4, w=w, h=h:
                            px.decode_blocks(self.payload, a, w, h, unit,
                                             mode)))
                at += 4 + need
        elif self.platform == PLATFORM_PS2 and self.depth in (4, 8):
            out = px.ps2_chain(self.payload, PS2_PACKET_BYTES,
                               self.image_region + PS2_PACKET_BYTES,
                               self.width, self.height, self.depth)
        return out

    @property
    def platform_name(self):
        return PLATFORM_NAMES.get(self.platform, "0x%08X" % (self.platform or 0))

    @property
    def format_name(self):
        """The raster format word as words, or "" if there is none.

        Only the PS2 driver packs the raster type into the low byte; D3D8 and
        Xbox keep it in their own `type` field, exposed as `raster_type`.
        """
        return format_description(self.format_code,
                                  packed_type=self.platform == PLATFORM_PS2)

    @property
    def raster_type_name(self):
        """`RwRasterType` as a word, wherever the descriptor states one.

        On PS2 it is the low byte of the format word; on Xbox it is a field of
        its own that this codec discarded until 2026-07-29.
        """
        t = self.raster_type
        if t is None and self.platform == PLATFORM_PS2 and self.format_code:
            t = self.format_code & 0xFF
        if t is None:
            return ""
        return RASTER_TYPE_NAMES.get(t, "type:%d" % t)

    @property
    def dxt_name(self):
        """The Xbox `dxtFormat` byte as a D3DFORMAT name, or "" elsewhere."""
        if self.platform != PLATFORM_XBOX or self.compression is None:
            return ""
        return XBOX_DXT_NAMES.get(self.compression,
                                  "D3DFORMAT 0x%02X" % self.compression)

    @property
    def raster_version_name(self):
        """The PS2 native-raster version as a sentence, or "" off PS2."""
        if self.raster_version is None:
            return ""
        return PS2_RASTER_VERSION_NAMES.get(
            self.raster_version, "%d - not one of the four the driver asserts"
            % self.raster_version)

    @property
    def palette_bits(self):
        """Bits per index the *format word* declares, or None if unpalettised.

        Worth having separately from `depth` because the two agreeing is an
        oracle: a palettised raster's index width must equal its depth, and it
        does on all 201 PS2 textures in the corpus. Disagreement would mean the
        format word or the depth was being read from the wrong offset.
        """
        if not self.format_code:
            return None
        if self.format_code & RASTER_FORMAT_PAL4:
            return 4
        if self.format_code & RASTER_FORMAT_PAL8:
            return 8
        return None

    @property
    def bytes_per_block(self):
        """Measured bytes per 4x4 block, or None where blocks do not apply."""
        return XBOX_BLOCK_BYTES.get(self.compression)

    def expected_pixel_bytes(self):
        """Pixel bytes implied by the descriptor, or None if not computable.

        This is the oracle the decode is checked against — a number derived
        from the *header* which must agree with a number read from the *file*.
        """
        if self.width is None or self.height is None:
            return None
        blk = self.bytes_per_block
        if blk is not None:
            return ((self.width + 3) // 4) * ((self.height + 3) // 4) * blk
        if self.depth:
            return self.width * self.height * self.depth // 8
        return None

    def undecodable_reason(self):
        """Why there is no image, in a sentence a user can act on. "" if there is."""
        if self.pixels_decoded:
            return ""
        if self.platform == PLATFORM_XBOX:
            return ("dxtFormat %s (%s) is not one of the two the corpus "
                    "measures block sizes for"
                    % (self.compression, self.dxt_name or "unnamed"))
        if self.platform == PLATFORM_GAMECUBE:
            return ("GameCube native texture (rwID_GAMECUBE, big-endian) "
                    "whose record does not state a GX format of the size it "
                    "holds -- see claim rwtex.gc_pixels")
        if self.platform == PLATFORM_PS2:
            if self.depth not in PS2_DECODED_DEPTHS:
                return ("PS2 %d-bit pixels: only 4- and 8-bit indexed and "
                        "32-bit direct are established" % (self.depth or 0))
            return "this texture's payload or transfer regions did not decode"
        return "unrecognised native platform %s" % self.platform_name

    def note(self):
        """One line for a viewer row: how the image was obtained, or why not."""
        if not self.pixels_decoded:
            return self.undecodable_reason()
        if self.xbox_palettised:
            return ("Xbox D3DFMT_P8: a %d-entry BGRA palette, then 8-bit indices in "
                    "NV2A swizzled order. Measured on 80 RF-prototype textures against "
                    "their DXT twins (b2-media lane, 2026-10-11)."
                    % (256 if (self.format_code or 0) & RASTER_FORMAT_PAL8 else 32))
        if self.platform == PLATFORM_XBOX:
            return ("%s: %d bytes per 4x4 block with %s alpha, both measured "
                    "over 200 textures and both agreeing with the Xbox "
                    "D3DFORMAT the code names. Evidence claim "
                    "rwtexture.xbox_alpha [SUP]."
                    % (self.dxt_name, XBOX_BLOCK_BYTES[self.compression],
                       XBOX_ALPHA_MODE.get(self.compression, "?")))
        if self.platform == PLATFORM_GAMECUBE:
            return ("GameCube %s, tiled; the record's payload length is that "
                    "format's size to the byte. Evidence claim "
                    "rwtex.gc_pixels [SUP]."
                    % _gx_name(self.gx_code))
        if self.depth == 32:
            return ("PS2 32-bit direct color: no palette and no page "
                    "interleave. Evidence claim rwtex.ps2_pixels [SUP].")
        return ("PS2 %d-bit indexed: CLUT of %d entries read at the offset the "
                "raster info states, de-interleaved as a GS page. Evidence "
                "claim rwtexture.ps2_pixels [SUP]."
                % (self.depth, PS2_CLUT_ENTRIES.get(self.depth, 0)))

    def __repr__(self):
        return "NativeTexture(%r, %dx%d, %s, %d B)" % (
            self.name, self.width or 0, self.height or 0, self.platform_name,
            self.payload_bytes or 0)


def is_native(chunk):
    return chunk is not None and chunk.type_id == rwchunk.ID_TEXTURENATIVE


def decode(chunk):
    """A TEXTURENATIVE chunk → NativeTexture, or None if it does not decode.

    Never raises: an unfamiliar native texture must still be listable, and a
    dictionary must still open. The caller distinguishes "no descriptor" from
    "descriptor with no pixels" by the return value.
    """
    if not is_native(chunk) or not chunk.is_container:
        return None
    st = chunk.child(rwchunk.ID_STRUCT)
    if st is None or st.is_container or len(st.leaf_bytes()) < 8:
        return None
    platform = struct.unpack_from("<I", st.leaf_bytes(), 0)[0]
    if platform == PLATFORM_XBOX:
        return _decode_xbox(chunk, st)
    if platform == PLATFORM_PS2:
        return _decode_ps2(chunk, st)
    if platform_of(platform) == PLATFORM_GAMECUBE:
        return _decode_gamecube(chunk, st, platform)
    return None


def platform_of(word):
    """The platform a first-word value names, whichever byte order wrote it.

    Only tries the byte swap for values that are *implausible* read directly --
    a small `RwPlatformID` is never mistaken for a byte-swapped one, because the
    swap of a value under 256 has its low three bytes zero.
    """
    if word in PLATFORM_NAMES:
        return word
    swapped = struct.unpack("<I", struct.pack(">I", word))[0]
    if swapped in PLATFORM_BIG_ENDIAN:
        return swapped
    return None


#: `RwPlatformID` -> the platform code `core.identity.PLATFORM_WORDS` uses.
#: `d3d8` is deliberately absent: it is a PC native texture, and this project's
#: platform codes name the consoles it holds. Answering `""` for one is the
#: honest outcome -- the format was read, and what it names is not a platform
#: this SDK has a word for.
PLATFORM_CODE = {PLATFORM_PS2: "ps2", PLATFORM_XBOX: "xbox",
                 PLATFORM_GAMECUBE: "gc"}


def platform_of_stream(stream_or_chunks):
    """The platform the first TEXTURENATIVE in a stream names, or `""`.

    The verdict-facing entry point for `platform_of`: a texture dictionary
    states its target in the first word of each native texture's STRUCT chunk,
    which is a **declaration in the bytes** and not an inference from the
    directory or the extension. Takes chunks rather than a blob because the
    prefix in front of a `.dic` belongs to `codecs.texdict` and the stream
    belongs to `bin.rwchunk`; asking for either here would be a second owner
    for knowledge that already has one.

    The first native texture answers for the dictionary: a `.dic` is built for
    one target, and `validate_textures` already reports a dictionary whose
    natives disagree. `""` when nothing native is reachable, when the word is
    not an `RwPlatformID` in either byte order, or when it names a platform
    outside `PLATFORM_CODE`.
    """
    chunks = getattr(stream_or_chunks, "chunks", stream_or_chunks)
    for c in chunks:
        for node, _ in c.walk():
            if not is_native(node) or not node.is_container:
                continue
            st = node.child(rwchunk.ID_STRUCT)
            if st is None or st.is_container or len(st.leaf_bytes()) < 8:
                continue
            word = platform_of(struct.unpack_from("<I", st.leaf_bytes(), 0)[0])
            if word is None:
                continue
            return PLATFORM_CODE.get(word, "")
    return ""


def _gx_name(code):
    from ..model import pixels as px
    return px.GX_FORMAT_NAME.get(code, "0x%02X" % (code or 0))


#: GameCube native texture, big-endian: a 104-byte header, the palette if the
#: raster format names one, the payload length, and the payload.
#:
#:     +0   u32 6 (rwID_GAMECUBE)   +4 u32 filter and address
#:     +8   four words, (0, 1, 1, 0xC0000000) on 110 of 110
#:     +24  char name[32]           +56 char mask[32]
#:     +88  u32 raster format       +92 u32 has alpha
#:     +96  u16 width, u16 height   +100 u8 depth, levels, raster type, code
#:     +104 palette (512 bytes PAL8, 32 bytes PAL4), u32 length, payload
GC_HEADER_SIZE = 104
#: The code byte at +103 is the GX format, or 0xFF when the raster format says
#: it: CMPR (14) on 56 records, IA8 (3) on one, 0xFF on the other 53.
GC_CODE_FROM_FORMAT = 0xFF


def _decode_gamecube(chunk, st, raw):
    """GameCube: the header above, and the GX format it and the length agree on.

    Every held record is measured: 110 per build in the Burnout 1 prototype
    and both retail builds (`frontend.dic` 43, `texture.dic` 66,
    `loading.dic` 1). The payload length equals the GX size of the stated
    format, summed over the stated levels, on 110 of 110; a record where it
    does not is listed without pixels rather than read as the nearest format.
    """
    from ..model import pixels as px
    b = st.leaf_bytes()
    empty = NativeTexture(platform=PLATFORM_GAMECUBE, name="", mask="",
                          payload_bytes=st.size, offset=chunk.offset,
                          payload=b"")
    if len(b) < GC_HEADER_SIZE + 4:
        return empty
    fa, = struct.unpack_from(">I", b, 4)
    fmt, alpha, w, h, depth, levels, rtype, code = struct.unpack_from(
        ">IIHHBBBB", b, 88)
    at, palette, palette_format = GC_HEADER_SIZE, None, None
    pixel = fmt & RASTER_FORMAT_PIXEL_MASK
    if fmt & (RASTER_FORMAT_PAL8 | RASTER_FORMAT_PAL4):
        code = px.GX_C8 if fmt & RASTER_FORMAT_PAL8 else px.GX_C4
        palette, at = at, at + (512 if code == px.GX_C8 else 32)
        palette_format = {RASTER_FORMAT_565: px.GX_TL_RGB565,
                          RASTER_FORMAT_4444: px.GX_TL_RGB5A3}.get(pixel)
    elif code == GC_CODE_FROM_FORMAT:
        code = {RASTER_FORMAT_565: px.GX_RGB565,
                RASTER_FORMAT_4444: px.GX_RGB5A3,
                RASTER_FORMAT_8888: px.GX_RGBA8}.get(pixel)
    size = struct.unpack_from(">I", b, at)[0] if at + 4 <= len(b) else 0
    kind = px.GX_KIND.get(code)
    known = (w and h and kind
             and (palette is None or palette_format is not None)
             and size == sum(px.gx_payload_size(max(1, w >> k), max(1, h >> k),
                                                kind)
                             for k in range(max(1, levels)))
             and at + 4 + size <= len(b))
    return NativeTexture(
        platform=PLATFORM_GAMECUBE,
        name=b[24:56].split(b"\0")[0].decode("latin1"),
        mask=b[56:88].split(b"\0")[0].decode("latin1"),
        filtering=fa & 0xFF, addressing_u=(fa >> 8) & 0xF,
        addressing_v=(fa >> 12) & 0xF,
        width=w, height=h, depth=depth, levels=max(1, levels), format_code=fmt,
        raster_type=rtype, has_alpha=bool(alpha), pixel_bytes=size,
        payload_bytes=st.size, offset=chunk.offset, payload=b,
        gx_code=code if known else None, gx_palette=palette,
        gx_palette_format=palette_format, gx_data=at + 4)


def _decode_xbox(chunk, st):
    """Xbox: everything is in one 92-byte header, pixels follow inline.

    The header is `_rwD3D8NativeTexture` followed by `_rwD3D8NativeRaster`
    followed by the first mip level's size word — three official structures,
    and 8 + 32 + 32 + 16 + 4 is exactly the measured 92:

        _rwD3D8NativeTexture {RwInt32 id; RwInt32 filterAndAddress;
                              RwChar name[32]; RwChar mask[32]}
        _rwD3D8NativeRaster  {RwInt32 format; RwBool alpha;
                              RwUInt16 width, height;
                              RwUInt8 depth, numMipLevels, type, dxtFormat}
        RwUInt32 level0 size

    `alpha` is a full 4-byte `RwBool`, which is why an earlier reading here saw
    a 2-byte flag plus 2 unknown bytes: the "unknown" half was its high half,
    always zero.
    """
    b = st.leaf_bytes()
    if len(b) < XBOX_HEADER_SIZE:
        return None
    platform, fa = struct.unpack_from("<II", b, 0)
    name = b[8:40].split(b"\0")[0].decode("latin1")
    mask = b[40:72].split(b"\0")[0].decode("latin1")
    (fmt, has_alpha, w, h, depth, levels, raster_type,
     dxt_format, image_size) = struct.unpack_from("<IIHHBBBBI", b, 72)
    return NativeTexture(
        platform=platform, name=name, mask=mask,
        filtering=fa & 0xFF, addressing_u=(fa >> 8) & 0xF,
        addressing_v=(fa >> 12) & 0xF,
        width=w, height=h, depth=depth, levels=levels, format_code=fmt,
        raster_type=raster_type,
        compression=dxt_format, has_alpha=bool(has_alpha),
        pixel_bytes=image_size, extra_bytes=0,
        payload_bytes=len(b) - XBOX_HEADER_SIZE, offset=chunk.offset,
        payload=b)


def _decode_ps2(chunk, st):
    """PS2: an 8-byte STRUCT, two STRINGs, then a raster chunk that itself
    tiles into a 64-byte info block and the pixel payload."""
    b = st.leaf_bytes()
    fa = struct.unpack_from("<I", b, 4)[0]
    names = [c.leaf_bytes().split(b"\0")[0].decode("latin1")
             for c in chunk.children
             if c.type_id == rwchunk.ID_STRING and not c.is_container]
    raster = None
    for c in chunk.children:
        if (c.type_id == rwchunk.ID_STRUCT and not c.is_container
                and c.size > PS2_INFO_SIZE):
            raster = c
            break
    if raster is None:
        return None
    try:
        parts = rwchunk.parse_stream(raster.leaf_bytes())
    except Exception:                               # noqa: BLE001 - reported
        return None
    if len(parts) < 2 or parts[0].size < 16:
        return None
    info = parts[0].leaf_bytes()
    # `_rwSkyNativeRaster` begins {RwInt32 width, height, depth; RwUInt16
    # format; RwUInt16 version; ...}. The two 16-bit halves were read as one
    # 32-bit `format` until 2026-07-29, which inflated every reported format
    # code by `version << 16` — see the note in `format_description`.
    w, h, depth = struct.unpack_from("<3I", info, 0)
    fmt, raster_version = struct.unpack_from("<2H", info, 12)
    body = parts[1].leaf_bytes()
    payload = parts[1].size
    # **Where the payload lives in the stream that was parsed**, so a caller can
    # write to it rather than only read it. `parts` were parsed out of the
    # raster chunk's leaf bytes, so their offsets are relative to
    # `raster.offset + HEADER`; adding one more header reaches the data. A
    # caller adds its own container prefix (`TexDictionary.prefix_size`) --
    # this module does not know it is inside a `.dic`.
    payload_offset = (raster.offset + rwchunk.HEADER_SIZE
                      + parts[1].offset + rwchunk.HEADER_SIZE)
    pixels = w * h * depth // 8 if depth else 0
    # The raster info states the length of each GS transfer region. Their sum
    # equals the payload on 119 of 119 textures, which is what makes the CLUT's
    # position a fact read out of the file rather than a search for it.
    image_region = clut_region = None
    if len(info) >= OFF_PS2_REGION_SIZES + 8:
        image_region, clut_region = struct.unpack_from(
            "<2I", info, OFF_PS2_REGION_SIZES)
        if image_region + clut_region != payload:
            image_region = clut_region = None
    return NativeTexture(
        platform=PLATFORM_PS2,
        name=names[0] if names else "", mask=names[1] if len(names) > 1 else "",
        filtering=fa & 0xFF, addressing_u=(fa >> 8) & 0xF,
        addressing_v=(fa >> 12) & 0xF,
        width=w, height=h, depth=depth, levels=1, format_code=fmt,
        raster_version=raster_version,
        compression=None, has_alpha=None,
        pixel_bytes=pixels, extra_bytes=payload - pixels,
        payload_bytes=payload, offset=chunk.offset,
        payload=body, image_region=image_region, clut_region=clut_region,
        payload_offset=payload_offset)


def decode_all(stream_or_chunks):
    """Every TEXTURENATIVE reachable from a stream, in file order.

    Undecodable entries become None rather than being dropped, so the result
    stays index-aligned with the dictionary's own texture order.
    """
    chunks = getattr(stream_or_chunks, "chunks", stream_or_chunks)
    out = []
    for c in chunks:
        for node, _ in c.walk():
            if is_native(node):
                out.append(decode(node))
    return out


# --------------------------------------------------------------- previews ----
def image_tracks(textures):
    """`[NativeTexture]` → `[core.preview.ImageTrack]`, in dictionary order.

    One row per texture whether or not it decoded: an undecoded texture keeps
    its name, its dimensions and its reason, which is the graceful-degradation
    rule applied to rasters. Every container that carries native textures calls
    this, so `.dic`, an embedded dictionary inside a `.dff` and any future
    container light up the Image tab through one function.
    """
    from ..core import preview
    out = []
    for t in textures:
        if t is None:
            continue
        out.append(preview.ImageTrack(
            label="%s%s" % (t.name or "(unnamed)",
                            "  [%s]" % t.mask if t.mask else ""),
            width=t.width or 0, height=t.height or 0,
            rgba=t.rgba if t.pixels_decoded else None, note=t.note(), obj=t,
            levels=[preview.ImageLevel(w, h, decode)
                    for w, h, decode in t.level_pictures()]))
    return out


# ------------------------------------------------------------- validation ----
def validate_textures(textures, subject="rwtexture"):
    """Check each descriptor against itself. The size agreement is the test.

    A descriptor is only trustworthy if a number derived from the header
    matches a number read from the file. Everything else here is a range check.
    """
    c = Checker(subject)
    for i, t in enumerate(textures):
        where = "texture[%d]" % i
        if t is None:
            c.warn(False, "UNDECODED_NATIVE",
                   "native texture descriptor did not decode",
                   "rwtex.native", where)
            continue
        where = "texture[%d] %r" % (i, t.name)
        if t.platform == PLATFORM_GAMECUBE and t.pixels_decoded:
            c.count("textures")
            c.count("pixel_bytes", t.pixel_bytes or 0)
            continue
        if t.platform == PLATFORM_GAMECUBE:
            # Declined by design, with a named reason. Counting it as a defect
            # would make a GameCube dictionary look broken when it is merely
            # unmodelled — the distinction `decline-is-not-a-defect` insists on.
            c.warn(False, "GAMECUBE_UNMODELLED", t.undecodable_reason(),
                   "rwtex.gc_pixels", where)
            c.count("textures")
            continue
        c.error(bool(t.width and t.height), "ZERO_EXTENT",
                "texture declares %dx%d" % (t.width or 0, t.height or 0),
                "rwtex.native", where)
        expect = t.expected_pixel_bytes()
        if expect is not None and t.pixel_bytes is not None:
            c.error(expect == t.pixel_bytes, "PIXEL_SIZE_MISMATCH",
                    "header implies %d pixel bytes, the file declares %d"
                    % (expect, t.pixel_bytes), "rwtex.size", where)
        if t.platform == PLATFORM_XBOX:
            # **`pixel_bytes` is the BASE level; the payload is the whole mip
            # chain.** Demanding equality is right for a single-level texture
            # and wrong for a mipmapped one, and it survived because Burnout 2
            # never ships a mipmapped Xbox raster: **401 of 401 are one level
            # and equal.** Burnout 1 does — **2,450 of 2,452 carry 5 to 10
            # levels**, and every one of them was reported as an ERROR the
            # moment a Generation 0 dictionary was opened. 41 errors on one
            # frontend file, none of them a fact about the file.
            #
            # So the law is stated per level count, which is what the data
            # supports: equality where there is one level (403 of 403), and
            # strictly greater where there are more (2,450 of 2,450). The
            # *exact* chain arithmetic is deliberately **not** asserted — the
            # observed payloads run about 4/3 of the base, consistent with a
            # full chain, and exceed the naive sum by 36–73 bytes per texture
            # in a pattern nobody has measured. Claiming a formula here would
            # be inventing a padding rule to make a test pass.
            if (t.levels or 1) > 1:
                c.error((t.payload_bytes or 0) > (t.pixel_bytes or 0),
                        "XBOX_MIPCHAIN_TOO_SMALL",
                        "payload is %d bytes and the base level alone needs "
                        "%d, with %d mip levels declared"
                        % (t.payload_bytes or 0, t.pixel_bytes or 0, t.levels),
                        "rwtex.size", where)
            elif t.xbox_palettised:
                entries = 256 if (t.format_code or 0) & RASTER_FORMAT_PAL8 else 32
                c.error(t.payload_bytes == (t.pixel_bytes or 0) + 4 * entries,
                        "XBOX_PAYLOAD_SLACK",
                        "payload is %d bytes for a %d-entry palette and %d of pixels"
                        % (t.payload_bytes or 0, entries, t.pixel_bytes or 0),
                        "rwtex.size", where)
            else:
                c.error(t.payload_bytes == t.pixel_bytes, "XBOX_PAYLOAD_SLACK",
                        "payload is %d bytes for %d of pixels"
                        % (t.payload_bytes or 0, t.pixel_bytes or 0),
                        "rwtex.size", where)
            c.warn(t.compression in XBOX_BLOCK_BYTES or t.xbox_palettised, "UNKNOWN_COMPRESSION",
                   "dxtFormat %s (%s) has no measured block size"
                   % (t.compression, t.dxt_name or "unnamed"),
                   "rwtex.xbox", where)
            # The MIPMAP flag and the level count are read from different
            # offsets in different fields, so their agreeing is an oracle for
            # both. It holds on 310 of 310 Xbox textures: flag clear ↔ exactly
            # one level, flag set ↔ five or more.
            c.error(bool((t.format_code or 0) & RASTER_FORMAT_MIPMAP)
                    == ((t.levels or 1) > 1), "XBOX_MIPMAP_DISAGREE",
                    "rwRASTERFORMATMIPMAP is %s but numMipLevels is %s"
                    % (bool((t.format_code or 0) & RASTER_FORMAT_MIPMAP),
                       t.levels), "rwtex.raster_format", where)
        elif t.platform == PLATFORM_PS2:
            # The residual is the PS2 oracle: for a given depth it must not
            # drift with image size, or the pixel extent is computed wrong.
            want = PS2_NON_PIXEL_BYTES.get(t.depth)
            if want is None:
                c.warn(False, "PS2_UNMEASURED_DEPTH",
                       "no residual has been measured for %s-bit textures"
                       % t.depth, "rwtex.ps2", where)
            else:
                c.error(t.extra_bytes == want, "PS2_RESIDUAL",
                        "payload exceeds pixels by %d bytes; every other "
                        "%d-bit texture in the corpus exceeds by %d"
                        % (t.extra_bytes, t.depth, want), "rwtex.ps2", where)
            # Two checks the format/version split made possible. Both are
            # agreements between independently-read fields, which is what makes
            # them oracles rather than range checks.
            c.error((t.format_code or 0) & 0xFF == 4, "PS2_RASTER_TYPE",
                    "raster type is %d, not 4 (rwRASTERTYPETEXTURE) -- the "
                    "format word is probably not being read at info+12"
                    % ((t.format_code or 0) & 0xFF), "rwtex.raster_format",
                    where)
            if t.palette_bits is not None:
                c.error(t.palette_bits == t.depth, "PS2_PALETTE_DEPTH",
                        "format declares PAL%d but depth is %s"
                        % (t.palette_bits, t.depth), "rwtex.raster_format",
                        where)
            c.warn(t.raster_version in PS2_RASTER_VERSION_NAMES,
                   "PS2_RASTER_VERSION",
                   "native raster version %s is not one of the four the PS2 "
                   "driver asserts (0, 1, 2, 0xFFFF)" % t.raster_version,
                   "rwtex.raster_format", where)
        c.count("textures")
        c.count("pixel_bytes", t.pixel_bytes or 0)
    # The honesty budget, split by whether the bytes are actually understood.
    # It used to charge every payload byte as unmodelled and cite T32, which
    # overstated the debt once the pixel layouts closed: a decoded raster's
    # bytes are carried verbatim *and* understood, and only the first of those
    # is what "unmodelled" was measuring.
    opaque = sum(t.payload_bytes or 0 for t in textures
                 if t is not None and not t.pixels_decoded)
    c.unmodelled(opaque, "native texture payloads with no decoded layout "
                         "(GameCube rasters, and any unmeasured dxtFormat)")
    c.count("decoded_payload_bytes",
            sum(t.payload_bytes or 0 for t in textures
                if t is not None and t.pixels_decoded))
    return c.done()


def summarise(textures):
    """Counts by platform, format and size — what a dictionary contains."""
    got = [t for t in textures if t is not None]
    return collections.OrderedDict([
        ("textures", len(textures)),
        ("decoded", len(got)),
        # Distinct from `decoded`: a GameCube descriptor decodes and still has no
        # image, so a viewer needs both numbers to say anything true.
        ("rendered", sum(1 for t in got if t.pixels_decoded)),
        ("platforms", collections.Counter(t.platform_name for t in got)),
        ("formats", collections.Counter(
            t.format_name or "unnamed" for t in got)),
        ("dxt", collections.Counter(
            t.dxt_name for t in got if t.dxt_name)),
        ("pixel_bytes", sum(t.pixel_bytes or 0 for t in got)),
    ])


# ---------------------------------------------------------- provenance -------
CLAIMS = (
    provenance.Claim(
        "rwtex.native",
        "A TEXTURENATIVE chunk's STRUCT begins with a platform id: 5 for "
        "Xbox, 0x00325350 ('PS2\\0') for PS2. The Xbox form is a single "
        "92-byte header {u32 platform; u32 filterAddressing; char name[32]; "
        "char mask[32]; u32 rasterFormat; u16 hasAlpha; u16 unknown; u16 "
        "width; u16 height; u8 depth; u8 numLevels; u8 type; u8 compression; "
        "u32 imageSize} followed by the pixels. The PS2 form is an 8-byte "
        "STRUCT, a name STRING, a mask STRING, and a raster chunk holding a "
        "64-byte info block ({RwInt32 width, height, depth; RwUInt16 format; "
        "RwUInt16 version; ...}, i.e. `_rwSkyNativeRaster`) and the pixel "
        "payload.",
        provenance.SUP,
        builds=("PS2 Retail", "Xbox Retail"),
        witnesses=(provenance.OFFICIAL, provenance.BURNOUT,
                   provenance.COMMUNITY),
        evidence="Structure is librw's (vendored, clean-room) and the platform "
                 "ids are its Platform enum. What raises this above a borrowed "
                 "reading is that the corpus checks it exactly: on Xbox, "
                 "92 + imageSize equals the declared payload for 200 of 200 "
                 "textures across two dictionaries; on PS2 the raster chunk "
                 "tiles into exactly a 64-byte info block plus one payload for "
                 "119 of 119, and the decoded names match the texture names "
                 "the .dff materials reference and the names CRenderer::Init "
                 "looks up ('glass', 'glassb', 'impact2'). The PS2 info "
                 "block's field names and widths are now first-party: "
                 "`_rwSkyNativeRaster` in rwsdk/driver/nullsky/banull.c.",
        reproduce="python -m unittest srcsdk.tests.test_rwtexture"),
    provenance.Claim(
        "rwtex.raster_format",
        "The PS2 native raster's word at info+12 is two 16-bit halves, not one "
        "32-bit format: `RwUInt16 format` then `RwUInt16 version`. `format` "
        "packs `(cFormat << 8) | cType`, so its high byte is an RwRasterFormat "
        "and its low byte an RwRasterType (4 == texture). `version` is 0, 1, 2 "
        "or 0xFFFF, and at version 2 (ALTTEXFORM) the payload is DMA data and "
        "the palette does not follow the pixels.",
        provenance.OBS,
        builds=("PS2 Retail",),
        witnesses=(provenance.OFFICIAL, provenance.BURNOUT),
        tier=provenance.DECLARED,
        about="src://format/rwtexture/ps2raster",
        evidence="Specified and then measured, which is why this is [OBS] and "
                 "not [SUP]. Specified: `struct __rwSkyNativeRaster` declares "
                 "the two RwUInt16 halves, `writeTEXToStream` writes "
                 "`((RwUInt16) raster->cFormat << 8) | raster->cType` into the "
                 "first, and `readTEXFromStream` asserts the second is one of "
                 "0/1/2/0xFFFF and skips `palette = cpPixels + sysMemSize` "
                 "whenever it is >= 2. Measured: over all 201 PS2 textures in "
                 "the corpus (Burnout 2's 119 plus Burnout 1's 82) the halves "
                 "take exactly three format values -- "
                 "0x0504, 0x2504, 0x4504 -- and version is 2 on every one. "
                 "Every format value has raster type 4 and a pixel format of "
                 "8888, and the palette bit agrees with the declared depth on "
                 "201 of 201 (PAL8 <-> 8 bpp x164, PAL4 <-> 4 bpp x35, "
                 "unpalettised <-> 32 bpp x2). Read as one u32 the same field "
                 "yields 0x00022504, which is not a legal RwRasterFormat at "
                 "all -- the defect was invisible precisely because nothing "
                 "downstream tried to decode the number.",
        reproduce="python -m unittest srcsdk.tests.test_rwtexture"),
    provenance.Claim(
        "rwtex.size",
        "An Xbox native texture's imageSize is exactly 8 bytes per 4x4 block "
        "when compression == 12 and exactly 16 when compression == 15. A PS2 "
        "native texture's payload is exactly width * height * depth / 8 plus a "
        "constant that depends only on the depth: 1184 bytes at 8 bpp and 256 "
        "at 4 bpp.",
        provenance.OBS,
        builds=("PS2 Retail", "Xbox Retail"),
        witnesses=(provenance.BURNOUT, provenance.REVERSED),
        evidence="Measured, not imported. imageSize divided by block count is "
                 "8.0 for all 70 compression-12 textures and 16.0 for all 130 "
                 "compression-15 textures -- two exact integers over 200 "
                 "samples with zero outliers. On PS2 the residual is 1184 for "
                 "all 110 8-bit textures and 256 for all 9 4-bit ones, "
                 "unchanged across images from 32x8 to 256x256, i.e. constant "
                 "while the pixel count varies 128-fold. The residual's "
                 "*composition* is now recovered -- see rwtex.ps2_regions. "
                 "The 160-versus-192 puzzle dissolved once the two GS transfer "
                 "packets were read: 1184 = 80 + 80 + 1024 and "
                 "256 = 80 + 80 + 96.",
        reproduce="python -m unittest srcsdk.tests.test_rwtexture"),
    provenance.Claim(
        "rwtex.ps2_regions",
        "A PS2 native payload is two GS transfer packets, and the raster info "
        "block states the length of each at +48 and +52. Every packet opens "
        "with 80 bytes of GIF tags -- an A+D tag writing TRXPOS, TRXREG and "
        "TRXDIR, then an IMAGE tag whose NLOOP is the data length. The second "
        "packet's TRXREG gives the CLUT geometry: 16x16 (1024 B, 256 entries) "
        "at 8 bpp and 8x3 (96 B, of which 16 entries are addressable) at 4 bpp.",
        provenance.OBS,
        builds=("PS2 Retail",),
        witnesses=(provenance.OFFICIAL, provenance.BURNOUT,
                   provenance.REVERSED),
        evidence="The two declared region lengths sum to the payload length on "
                 "119 of 119 textures, and the first region minus "
                 "width*height*depth/8 is exactly 80 on all 119 -- both "
                 "depths, images from 32x8 to 256x256. The GIF tags decode as "
                 "well-formed GS register writes: NLOOP 3 with REGS 0x0E, then "
                 "an IMAGE tag whose qword count times 16 equals the pixel "
                 "byte count exactly. This is what closes the palette's "
                 "position. **The "
                 "\"DMA data\" reading is now first-party as well:** the "
                 "native raster's `version` is 2 on all 201 PS2 textures, and "
                 "version 2 is the PS2 driver's own ALTTEXFORM case, commented "
                 "'We have dma data in the texture' -- which is also why the "
                 "driver declines to place the palette at cpPixels + "
                 "sysMemSize at that version. The measurement found the shape; "
                 "the specification names it.",
        reproduce="python -m unittest srcsdk.tests.test_pixels"),
    provenance.Claim(
        "rwtex.ps2_pixels",
        "PS2 8-bit indexed pixels decode: the CLUT is PSMCT32 in CSM1 order "
        "(index bits 3 and 4 exchanged) with alpha scaled from 0..128, and the "
        "image is de-interleaved as a GS PSMT8 page.",
        provenance.SUP,
        builds=("PS2 Retail", "Xbox Retail"),
        witnesses=(provenance.BURNOUT, provenance.REVERSED,
                   provenance.COMMUNITY),
        evidence="Cross-platform agreement, which is available because 106 "
                 "texture names occur in both the PS2 and the Xbox "
                 "dictionaries with identical dimensions. Decoding both sides "
                 "independently -- an indexed GS page against a block-"
                 "compressed Direct3D surface, no shared code -- gives a mean "
                 "RGB difference of 3.53 over the 99 shared 8-bit textures, "
                 "worst case 6.93, which is DXT quantization. The alternatives "
                 "separate cleanly: without the page de-interleave the same "
                 "measurement is 16.49, without the CSM1 exchange 4.91, "
                 "without either 18.06. **4 bpp closed the same way** once the "
                 "nibbles were expanded before de-interleaving rather than "
                 "after: 35.63 -> 2.95 over the 7 shared 4-bit textures. That "
                 "ordering was read from the Noesis plugin tex_Burnout2.py and "
                 "then proven here against this corpus -- independent "
                 "corroboration, not adoption. The alpha convention (a*2 with "
                 "0x100 clamped, rather than a*255/128) came the same way and "
                 "moves the mean alpha difference from 1.390 to 0.740. 32 bpp "
                 "is direct color and needs no interleave at all.",
        reproduce="python -m unittest srcsdk.tests.test_pixels"),
    provenance.Claim(
        "rwtex.xbox_alpha",
        "Xbox compression 15 carries interpolated alpha (two endpoints and "
        "three-bit indices), not an explicit four-bit table; compression 12 is "
        "the 8-byte block with punchthrough alpha.",
        provenance.SUP,
        builds=("Xbox Retail", "PS2 Retail"),
        witnesses=(provenance.BURNOUT, provenance.REVERSED,
                   provenance.COMMUNITY),
        evidence="Decided on the one channel that distinguishes the two forms. "
                 "Over the 106 textures shared with the PS2 dictionary, the "
                 "mean alpha difference against the PS2 copies is 4.40 for the "
                 "interpolated form and 40.18 for the explicit table -- a "
                 "9-fold separation. The RGB halves of the two forms are "
                 "identical, which is why the size measurement in rwtex.size "
                 "could never have decided it and why this needed the PS2 side "
                 "to exist.",
        reproduce="python -m unittest srcsdk.tests.test_pixels"),
    provenance.Claim(
        "rwtex.gc_pixels",
        "A GameCube native texture states its GX format -- a code byte, or "
        "0xFF and the raster format word -- and carries its palette, its "
        "payload length, and every mip level after its header. This corrects "
        "the earlier reading, 'no pixel input at all', which looked at the "
        "PS2 raster's members.",
        provenance.SUP,
        builds=("GC Retail",),
        witnesses=(provenance.BURNOUT, provenance.REVERSED),
        evidence="The payload length equals the format's GX size, summed over "
                 "the stated levels, on 110 of 110 records of each Burnout 1 "
                 "GameCube build. Of the 105 names the Xbox build holds too, "
                 "92 are the same picture within 16 of 255, alpha included. "
                 "The other 13 are ten soft-edged sheets stored as CMPR, whose "
                 "alpha is one bit, and three opening screens. On PS2 it is 69 "
                 "of 79.",
        reproduce="python -m unittest srcsdk.tests.test_rwtexture"),
)
