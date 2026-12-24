"""
srcsdk.model.pixels — turning native texture payloads into RGBA.

The hardware layouts, kept out of `codecs.rwtexture` for the same reason
`model.ps2mesh` is kept out of `codecs.rcx`: the *descriptor* is a property of
the RenderWare stream and the *pixel layout* is a property of the console, and
the same layout serves any container that carries it.

Nothing here guesses an extent. Every offset and length a caller passes in was
read out of the file — a PS2 payload states its own transfer geometry in GS
registers, and an Xbox payload states its `imageSize`. What this module supplies
is only the part that is a documented property of the graphics hardware: how a
block-compressed block expands, and how a GS page interleaves.

**The oracle is cross-platform agreement.** 107 texture names occur in both the
PS2 and the Xbox dictionaries and 106 of them have identical dimensions, so the
two decoders here are checked against *each other* — two independent layouts,
two independent implementations, one image. That is what promotes the swizzle
from "the algorithm everyone uses" to something this project has measured.
`validate.textures` runs the comparison over the corpus.

**Every layout here is a permutation, and both directions share one address
function.** `unswizzle8` gathers through `ps2_page_offsets` and `swizzle8`
scatters through the same array, so an encoder cannot drift from the decoder
that validated it — there is no second copy of the arithmetic to edit. The same
rule puts the CSM1 exchange in one involution used by `clut_rgba` and
`clut_bytes` alike. This is the module-level form of *a fact has exactly one
owner*, and it is what makes the round trip a proof rather than a coincidence.

Stdlib-only.
"""
import array
import operator
import struct

#: PS2 alpha is 0..128, not 0..255 — the GS treats 0x80 as fully opaque. A
#: texture decoded without this correction is uniformly half-transparent.
PS2_ALPHA_MAX = 0x80

#: Bytes per 4x4 block, measured from the corpus by `codecs.rwtexture`:
#: `imageSize / blocks` is exactly 8.0 for compression 12 (70 textures) and
#: exactly 16.0 for compression 15 (130), with no outliers.
BLOCK_BYTES = {12: 8, 15: 16}


# --------------------------------------------------------------- PS2 CLUT ----
#: Which of a PSMCT32 page's 32 blocks holds each 8x8 patch, block index by
#: `[block row][block column]`. A PSMCT32 page is 64x32 pixels; the GS User's
#: Manual prints this table and a Criterion `.txd` uses it to name where each
#: of a record's palettes starts. `psmct32_block_origin` inverts it.
PSMCT32_PAGE_BLOCKS = ((0, 1, 4, 5, 16, 17, 20, 21),
                       (2, 3, 6, 7, 18, 19, 22, 23),
                       (8, 9, 12, 13, 24, 25, 28, 29),
                       (10, 11, 14, 15, 26, 27, 30, 31))

_BLOCK_ORIGIN = {}
for _by, _row in enumerate(PSMCT32_PAGE_BLOCKS):
    for _bx, _b in enumerate(_row):
        _BLOCK_ORIGIN[_b] = (_bx * 8, _by * 8)
del _by, _bx, _b, _row


def psmct32_block_origin(block):
    """GS block number → the `(x, y)` pixel it starts at inside its page.

    Blocks beyond the first page repeat the same table, so a block number is
    reduced modulo 32 and its page contributes 32 rows.
    """
    x, y = _BLOCK_ORIGIN[block % 32]
    return (x, y + (block // 32) * 32)


def clut_rgba(blob, offset, entries, buffer_width=16, origin=(0, 0), *,
              native_alpha=False):
    """`entries` PSMCT32 CLUT entries → [(r, g, b, a)].

    The GS stores a 256-entry CLUT in CSM1 order, which is not index order: the
    two middle groups of eight within every group of thirty-two are exchanged,
    i.e. bits 3 and 4 of the index are swapped. A 16-entry CLUT is small enough
    that the exchange never applies.

    Recovered by cross-platform agreement rather than asserted — decoding
    without the exchange leaves every 8-pixel band mis-colored, and the Xbox
    copies of the same textures say which is right.

    **A CLUT is a picture, not a list.** The 256 entries are a 16x16 patch of a
    PSMCT32 buffer that may be wider than 16, and then consecutive rows of the
    patch are *not* consecutive in the file: row `y` starts `buffer_width`
    entries after row `y - 1`. `buffer_width=16` is the historical default and
    reproduces the flat reading exactly, entry for entry, so every caller that
    does not know its buffer's shape is unaffected. `codecs.txd` passes the
    shape a PS2 record declares for itself; see `PS2_FRONTEND_CLUT_LAYOUT.md`.

    `native_alpha=True` preserves the stored GS alpha byte, including values
    above unity (128). The default scales alpha for display as before. Native
    framebuffer arithmetic must use the stored byte; display alpha cannot
    recover it after scaling and saturation. This does not change RGB or CSM1.
    """
    if type(native_alpha) is not bool:
        raise TypeError("native_alpha must be a bool")
    out = []
    ox, oy = origin
    for i in range(entries):
        src = csm1_index(i) if entries > 16 else i
        o = offset + ((oy + (src >> 4)) * buffer_width + ox + (src & 15)) * 4
        if o < 0 or o + 4 > len(blob):
            out.append((0, 0, 0, 0))
            continue
        r, g, b, a = blob[o], blob[o + 1], blob[o + 2], blob[o + 3]
        out.append((r, g, b, a if native_alpha else _alpha(a)))
    return out


def clut_write(dst, offset, palette, entries, buffer_width=16,
               origins=((0, 0),)):
    """Write one palette into every `origins` patch of a CLUT buffer, in place.

    The exact inverse of `clut_rgba` at each origin, and the only writer that
    knows about a multi-palette buffer. `dst` is a mutable buffer; nothing
    outside the patches is touched, which is what keeps a rewritten record
    byte-identical everywhere the palette does not reach.

    Writing the *same* palette into every patch is deliberate where a record
    carries one patch per paint color: the picture we author has one color, so
    every bank has to name it or the icon changes with a car's paint and stops
    being the car.
    """
    for ox, oy in origins:
        for i in range(entries):
            src = csm1_index(i) if entries > 16 else i
            o = offset + ((oy + (src >> 4)) * buffer_width
                          + ox + (src & 15)) * 4
            if o < 0 or o + 4 > len(dst):
                continue
            r, g, b, a = palette[i] if i < len(palette) else (0, 0, 0, 0)
            dst[o] = r
            dst[o + 1] = g
            dst[o + 2] = b
            dst[o + 3] = _unalpha(a)


def csm1_index(i):
    """Index → position in a CSM1-ordered 256-entry CLUT.

    **An involution** — it exchanges bits 3 and 4, so applying it twice is the
    identity and the same function serves both directions. That is why
    `clut_bytes` can invert `clut_rgba` without a second table.

    RenderWare's PS2 driver writes exactly this exchange, which promotes the
    ordering from *measured here* to *stated by the vendor*:

        static const RwInt32 swapPalIndexBits[4] = {0, 0x10, 0x08, 0x18};
        #define CONV8BITPALINDEX(x) (((x) & 0xE7) | swapPalIndexBits[((x)>>3)&3])
            -- RW310/rwsdk/driver/sky2/skyconv.c, used by copyRGBAPalette

    `0xE7` is `~0x18`, and the table maps the pair (bit4, bit3) 00->00, 01->10,
    10->01, 11->11. The driver applies it while *writing* the CLUT and this
    module applies it while *reading* one; both are correct because the mapping
    is its own inverse.
    """
    return (i & ~0x18) | ((i & 0x08) << 1) | ((i & 0x10) >> 1)


def clut_bytes(palette, entries):
    """[(r, g, b, a)] → the CLUT bytes a PS2 raster stores. Inverse of
    `clut_rgba`.

    Two conventions to undo, and only one of them can lose anything:

    * **CSM1 order** is a permutation and undone exactly, by the involution
      above.
    * **Alpha** is stored 0..128 and read as `min(a * 2, 255)`. Inverting it as
      `(a + 1) // 2` recovers every value the GS can hold — an even result
      halves exactly and 255 maps back to 0x80. It is *not* invertible for a
      stored byte above 0x80, which the hardware never produces and **no raster
      in the corpus contains**: 5,786 PS2 rasters, zero entries above 0x80.

    A palette shorter than `entries` is padded with transparent black rather
    than refused, because a 4 bpp CLUT transfer is 24 entries wide and only the
    first 16 are addressable — the excess is padding in the file too.
    """
    out = bytearray(entries * 4)
    for i in range(entries):
        dst = (csm1_index(i) if entries > 16 else i) * 4
        r, g, b, a = palette[i] if i < len(palette) else (0, 0, 0, 0)
        out[dst] = r
        out[dst + 1] = g
        out[dst + 2] = b
        out[dst + 3] = _unalpha(a)
    return bytes(out)


def _unalpha(a):
    """0..255 → the 0..128 byte the GS stores. Inverse of `_alpha`."""
    return (a + 1) // 2


def _alpha(a):
    """0..128 → 0..255, by doubling and clamping the top value.

    `a * 2` rather than `a * 255 // 128`: the two differ by at most one LSB, and
    the corpus says which. Against the Xbox copies of the same 99 textures the
    doubling form scores a mean alpha difference of **0.740** and the rescaling
    form **1.390** — so the engine's own conversion is the cheap one, which is
    unsurprising for a PS2 title. Independent corroboration: the Noesis plugin
    `tex_Burnout2.py` uses `alpha * 2` with the same `0x100 -> 0xFF` clamp; the
    number above is this project's, measured after reading it.
    """
    doubled = a * 2
    return 255 if doubled >= 256 else doubled


# ------------------------------------------------------- PS2 page interleave --
#: `{(width, height): array('i')}` — the swizzled byte offset of each linear
#: pixel, in row-major order. Built once per shape because a track's rasters
#: repeat a handful of sizes: `APTL.PSS` alone holds 160 textures over 17
#: distinct shapes.
_PAGE_OFFSETS = {}


def ps2_page_offsets(width, height):
    """Linear pixel index → its byte offset in a PSMT8 page layout.

    **The single owner of the GS interleave.** `unswizzle8` gathers through it
    and `swizzle8` scatters through it, so the two can never disagree; before
    this existed the decoder held the arithmetic inline and an encoder would
    have had to restate it.

    An 8-bit texture is uploaded as PSMCT32 at half its width and half its
    height — the file says so, in `TRXREG` — and read back as PSMT8 at full
    size. This is the address arithmetic that makes those two views agree; it is
    the GS's page/block/column interleave and not a Burnout 2 invention.

    **It is a bijection onto `0 .. width*height-1`** for every shape in the
    corpus (17 distinct shapes from 16x16 to 256x256, checked exhaustively by
    `test_ps2encode`), which is the property that makes the inverse exist at
    all. A shape where it is not would be a fact about the layout, so the
    encoder checks rather than assumes.
    """
    key = (width, height)
    got = _PAGE_OFFSETS.get(key)
    if got is not None:
        return got
    out = array.array("i", bytes(4 * width * height))
    i = 0
    for y in range(height):
        block_row = (y & ~0xF) * width
        swap = (((y + 2) >> 2) & 1) * 4
        ypos = ((((y & ~3) >> 1) + (y & 1)) & 7) * width * 2
        ybyte = (y >> 1) & 1
        for x in range(width):
            # `(x >> 2) & 2` selects bit 3 of x. Writing it as
            # `((x >> 2) & 1) * 2` selects bit 2 instead, which leaves the
            # colors and the overall image correct and displaces every group
            # of eight columns — a logo still legible enough to look plausible
            # in a thumbnail. The cross-platform metric only fell from 16.5 to
            # 8.7 rather than to the noise floor; the screenshot is what showed
            # it, so both are kept as checks.
            out[i] = (block_row + (x & ~0xF) * 2 + ypos
                      + ((x + swap) & 7) * 4 + ybyte + ((x >> 2) & 2))
            i += 1
    _PAGE_OFFSETS[key] = out
    return out


def unswizzle8(src, width, height):
    """PSMT8 page layout → linear indices."""
    offsets = ps2_page_offsets(width, height)
    if len(src) >= width * height > 1 and max(offsets) < len(src):
        return bytes(_gather(width, height)(src))
    out = bytearray(width * height)
    n = len(src)
    for i in range(width * height):
        pos = offsets[i]
        out[i] = src[pos] if pos < n else 0
    return bytes(out)


#: `{(width, height): itemgetter}` over `ps2_page_offsets`, for the ordinary
#: case of a whole payload. Same addresses, read in one call.
_GATHERS = {}


def _gather(width, height):
    got = _GATHERS.get((width, height))
    if got is None:
        got = operator.itemgetter(*ps2_page_offsets(width, height))
        _GATHERS[(width, height)] = got
    return got


def ps2_storage(width, height, depth):
    """The extent an indexed raster of this size is *stored* at.

    The GS receives whole blocks: an upload is never narrower than one block
    (32 texels at 4 bpp, 16 at 8 bpp) nor shorter than four rows, and a raster
    smaller than that sits in the block's top-left corner with padding beside
    it. Every record states it, in `TRXREG`: twice the register's size is this
    extent on all 2,800 distinct records of the Generation 2/3 dictionaries.

    Reading `width * height` bytes instead took the padding for texels, and
    drew the narrow rasters (`fxgravel`, `Circuit_glow`, 79 of 2,719 distinct
    indexed dictionary records) as noise in the right colours.
    `tests.test_gsupload` runs the record's own upload as the check.
    """
    return max(width, 32 if depth == 4 else 16), max(height, 4)


def ps2_indices(blob, offset, width, height, depth, limit=None):
    """One linear index per texel of a PS2 indexed raster, or `ValueError`.

    `limit` is the first offset the texels may not reach (a palette, the end
    of a record); the file's end when not given.
    """
    if depth not in (4, 8):
        raise ValueError("a PS2 indexed raster is 4 or 8 bits, not %d" % depth)
    across, down = ps2_storage(width, height, depth)
    need = across * down * depth // 8
    end = len(blob) if limit is None else min(limit, len(blob))
    if offset < 0 or offset + need > end:
        raise ValueError("a %dx%d raster at %d bits is stored in %d bytes and "
                         "%d are there" % (width, height, depth, need,
                                           max(0, end - offset)))
    raw = blob[offset:offset + need]
    out = (unswizzle8 if depth == 8 else unswizzle4)(raw, across, down)
    return crop_rows(out, across, width, height)


def ps2_rgba(blob, offset, palette, width, height, depth, limit=None):
    """A PS2 raster as RGBA: indexed with its flat palette, or direct color."""
    if depth == 32:
        if offset < 0 or offset + width * height * 4 > len(blob):
            raise ValueError("a %dx%d raster at 32 bits ends outside the file"
                             % (width, height))
        return direct_rgba(blob, offset, width, height)
    return indexed_to_rgba(ps2_indices(blob, offset, width, height, depth,
                                       limit),
                           clut_rgba(blob, palette, 256 if depth == 8 else 16),
                           width, height)


def ps2_chain(blob, offset, palette, width, height, depth):
    """`[(width, height, decode)]` — the mip levels stored behind an indexed
    PS2 raster at `offset`, read off their GS transfer packets.

    Empty where the texels have no packet before them (a raster the loader
    has already unpacked) or carry one level.
    """
    from . import rasterchain
    if palette <= offset:
        return []
    chain = rasterchain.walk(blob, offset - rasterchain.PACKET_BYTES,
                             palette - rasterchain.PACKET_BYTES)

    def decode(transfer, w, h):
        across, down = transfer.extent
        texels = ps2_indices(blob, transfer.data, across, down, depth,
                             transfer.end)
        return indexed_to_rgba(
            crop_rows(texels, across, w, h),
            clut_rgba(blob, palette, 256 if depth == 8 else 16), w, h)

    out = []
    for k, transfer in enumerate(chain[1:], 1):
        w, h = max(1, width >> k), max(1, height >> k)
        if ps2_level_storage(w, h, depth) != transfer.extent:
            break
        out.append((w, h, lambda t=transfer, w=w, h=h: decode(t, w, h)))
    return out


def crop_rows(texels, across, width, height, unit=1):
    """The top-left `width` x `height` of rows `across` texels wide."""
    if across == width:
        return texels[:width * height * unit]
    return b"".join(texels[y * across * unit:(y * across + width) * unit]
                    for y in range(height))


def ps2_level_storage(width, height, depth):
    """`ps2_storage` for a level below 0, which is also never under 8 rows."""
    across, down = ps2_storage(width, height, depth)
    return across, max(down, 8)


def swizzle8(indices, width, height):
    """Linear indices → PSMT8 page layout. Exact inverse of `unswizzle8`.

    Scatters through the same offsets the decoder gathers through, so
    `swizzle8(unswizzle8(raw)) == raw` holds by construction rather than by
    agreement. Measured anyway, because "by construction" is a claim about code
    and the corpus is a claim about the world: **5,786 of 5,786 PS2 rasters**
    reproduce their stored pixel bytes exactly.

    **The denominator, stated 2026-09-03 because it was not.** 5,786 is
    `119 + 5,667`: 119 textures in `FRONTEND/GLOBAL.DIC` and 5,667 across the
    30 `.pss` worlds of `Burnout 2 (Retail) (NTSC-U) (SLUS-20497) (PS2)`, both
    re-counted that day. Without it the number reads as a contradiction of the
    5,667 four hundred lines below in the GameCube block, and of
    `codecs/pss.py`'s "5,667 PS2 and 8,207 GameCube textures all resolve" —
    they are the same corpus counted with and without the frontend dictionary,
    not two answers. `model/encoders.py:206` carries the same split and was
    the only place that did.

    An index array shorter than the image is padded with 0 — the same
    tolerance `unswizzle8` shows a short payload, and for the same reason: a
    truncated file should read as a truncated image, not raise.
    """
    offsets = ps2_page_offsets(width, height)
    out = bytearray(width * height)
    n = len(indices)
    for i in range(width * height):
        out[offsets[i]] = indices[i] if i < n else 0
    return bytes(out)


def ps2_plane(indices, width, height, depth):
    """The stored bytes of an indexed raster: the inverse of `ps2_indices`.

    Padding texels of a raster narrower than a block are written as 0.
    """
    across, down = ps2_storage(width, height, depth)
    if (across, down) != (width, height):
        indices = b"".join(bytes(indices[y * width:(y + 1) * width])
                           + bytes(across - width) for y in range(height))
        indices += bytes(across * (down - height))
    return (swizzle8 if depth == 8 else swizzle4)(indices, across, down)


def unswizzle4(src, width, height):
    """PSMT4 page layout → one linear index per pixel.

    **Expand the nibbles first, then de-interleave at eight bits.** The order
    matters and the first version had it backward: de-interleaving the packed
    bytes over a half-width image and splitting afterward scores a mean RGB
    difference of **35.63** against the Xbox copies, while expanding first and
    de-interleaving the full-size result scores **2.95** — comparable to the
    8-bit path's 3.53, i.e. at the compression noise floor. Only the 128x64
    textures came out right the wrong way round, which is what made the error
    look size-dependent rather than ordered.

    Low nibble first within each byte.

    The ordering came from reading the Noesis plugin `tex_Burnout2.py`, which
    expands 4-bit to 8-bit and then calls `imageUntwiddlePS2(..., 8)`. It
    supplied the hypothesis; the number above is this project's own measurement
    against its own oracle. Independent corroboration, not authority.
    """
    expanded = b"".join([_NIBBLES[byte] for byte in src])
    return unswizzle8(expanded, width, height)


#: Both nibbles of every byte value, low first.
_NIBBLES = tuple(bytes((b & 15, b >> 4)) for b in range(256))


def swizzle4(indices, width, height):
    """Linear 4-bit indices → PSMT4 page layout. Inverse of `unswizzle4`.

    **De-interleave at eight bits, then pack the nibbles** — the mirror of the
    decoder's expand-then-de-interleave, in the reverse order. Doing it the
    other way round is the same ordering error the decoder made, seen from the
    writing side.

    One index per byte on the way in, low nibble first on the way out. An index
    above 15 is masked rather than refused here; `model.texture` is where a
    palette too large for the depth is rejected, because that is a fact about
    the image and not about the page layout.
    """
    expanded = swizzle8(indices, width, height)
    out = bytearray(len(expanded) // 2)
    for i in range(0, len(expanded) - 1, 2):
        out[i // 2] = (expanded[i] & 0x0F) | ((expanded[i + 1] & 0x0F) << 4)
    return bytes(out)


class PaletteRefused(ValueError):
    """An image this module will not turn into a palette, and why."""


def exact_palette(rgba, entries):
    """The image's own distinct colors as a palette, or raise.

    **There is still no quantizer here, and this is not one.** `rgba_to_indexed`
    says why in its own words — approximating a color silently changes an
    image a caller believed was being carried — and the same rule decides what
    this does when an image has more colors than the palette holds: it
    refuses, and says how many it found. Reducing an image is a decision, and a
    decision belongs to whoever is authoring the picture.

    Colors are returned in first-appearance order, which makes the operation
    deterministic and makes a re-encode of a decoded image reproduce that
    image exactly (though not necessarily the original's palette *order* --
    see `rgba_to_indexed` on duplicate entries).
    """
    seen = {}
    order = []
    for i in range(0, len(rgba), 4):
        key = (rgba[i], rgba[i + 1], rgba[i + 2], rgba[i + 3])
        if key not in seen:
            seen[key] = len(order)
            order.append(key)
            if len(order) > entries:
                break
    if len(order) > entries:
        distinct = len(set(
            (rgba[i], rgba[i + 1], rgba[i + 2], rgba[i + 3])
            for i in range(0, len(rgba), 4)))
        raise PaletteRefused(
            "this image holds %d distinct colours and the palette holds %d. "
            "Reduce it before encoding: this module approximates nothing, for "
            "the reason rgba_to_indexed states" % (distinct, entries))
    return order + [(0, 0, 0, 0)] * (entries - len(order))


def median_cut(rgba, entries):
    """Reduce an image to at most `entries` colors. **Opt-in, never a fallback.**

    `exact_palette` refuses an image with too many colors and `rgba_to_indexed`
    refuses to approximate one, both deliberately: an encoder that quietly
    changed a picture would be taking an authoring decision on somebody's
    behalf. This is that decision, available by name, so that a caller who
    *wants* a render reduced can say so and a caller who does not still gets a
    refusal.

    Median cut, and the plain one: split the box with the widest channel range
    at that channel's median, repeatedly, then average each box. Deterministic
    -- the same image always gives the same palette — because a build that
    cannot be repeated cannot be checked. Alpha is a fourth channel rather than
    a special case, so a transparent background survives as its own box.

    Returns RGBA bytes, not indices: the result is an image, and it goes back
    through `exact_palette` like any other. That keeps one encoder rather than
    two, and it means the reduction can be inspected as a picture before it is
    committed to a file.
    """
    px = [(rgba[i], rgba[i + 1], rgba[i + 2], rgba[i + 3])
          for i in range(0, len(rgba), 4)]
    if len(set(px)) <= entries:
        return bytes(rgba)
    boxes = [list(set(px))]
    while len(boxes) < entries:
        widest = None
        for k, box in enumerate(boxes):
            if len(box) < 2:
                continue
            for ch in range(4):
                lo = min(c[ch] for c in box)
                hi = max(c[ch] for c in box)
                if widest is None or hi - lo > widest[0]:
                    widest = (hi - lo, k, ch)
        if widest is None or widest[0] == 0:
            break
        _span, k, ch = widest
        box = sorted(boxes[k], key=lambda c: c[ch])
        half = len(box) // 2
        boxes[k:k + 1] = [box[:half], box[half:]]
    table = {}
    for box in boxes:
        if not box:
            continue
        rep = tuple(sum(c[ch] for c in box) // len(box) for ch in range(4))
        for c in box:
            table[c] = rep
    out = bytearray(len(rgba))
    for i, c in enumerate(px):
        r, g, b, a = table.get(c, c)
        out[i * 4] = r
        out[i * 4 + 1] = g
        out[i * 4 + 2] = b
        out[i * 4 + 3] = a
    return bytes(out)


def rgba_to_indexed(rgba, palette):
    """RGBA bytes + palette → one index per pixel. Inverse of
    `indexed_to_rgba`.

    **Exact matching only.** A color that is not in the palette is reported
    rather than approximated: returns `(indices, unmatched)`, where `unmatched`
    counts the pixels that took the fallback index 0. There is no quantizer in
    the SDK and inventing one here would silently change an image a user
    believed was being carried through — the same failure the `unavailable`
    contract exists to prevent, one layer down.

    Duplicate palette entries resolve to the lowest index. That is lossy for
    round-tripping a file whose palette repeats a color, and it is why the
    authoring path carries *indices* wherever it can and reaches for this
    function only when starting from a true-color image.
    """
    lookup = {}
    for i, entry in enumerate(palette):
        lookup.setdefault(tuple(entry), i)
    out = bytearray(len(rgba) // 4)
    unmatched = 0
    for i in range(len(out)):
        o = i * 4
        got = lookup.get((rgba[o], rgba[o + 1], rgba[o + 2], rgba[o + 3]))
        if got is None:
            unmatched += 1
            got = 0
        out[i] = got
    return bytes(out), unmatched


def direct_rgba(blob, offset, width, height):
    """PSMCT32 pixels straight to RGBA. No palette, no page interleave.

    A 32-bit GS texture is direct color, so there is nothing to look up and
    nothing to de-interleave — only the alpha convention applies, and that is
    the same `a * 2` the CLUT uses. The Noesis plugins confirm the shape by
    omitting their untwiddle call on this path; the SDK needs no inference here
    because a 32-bit surface has no layout freedom left.
    """
    out = bytearray(width * height * 4)
    for i in range(width * height):
        o = offset + i * 4
        if o + 4 > len(blob):
            break
        d = i * 4
        out[d] = blob[o]
        out[d + 1] = blob[o + 1]
        out[d + 2] = blob[o + 2]
        out[d + 3] = _alpha(blob[o + 3])
    return bytes(out)


#: The last few conversions, keyed by their inputs. **A redundancy guard, and
#: the number is measured**: opening one retail car ran this 853 times for 14
#: distinct arguments — one key 479 times — at 6.8 s of an 18.9 s open,
#: because every view that wants a picture asks for it again.
#:
#: The function is pure and returns `bytes`, so a cached answer cannot be
#: mutated by whoever receives it. That is exactly what makes memoising this
#: one safe and memoising `ps2mesh.build_mesh` — 451x redundant in the same
#: profile, and returning a live `Mesh` — not.
_RGBA_MEMO = {}
_RGBA_MEMO_MAX = 24


def forget_rgba():
    """Drop the guard. For tests, and after a raster is edited in place."""
    _RGBA_MEMO.clear()


def indexed_to_rgba(indices, palette, width, height):
    """Indices + palette → RGBA bytes, row-major, top-down."""
    try:
        key = (bytes(indices), tuple(palette), width, height)
    except TypeError:
        # An unhashable palette is a caller passing something exotic; the
        # conversion still runs, it simply is not remembered.
        key = None
    if key is not None:
        hit = _RGBA_MEMO.get(key)
        if hit is not None:
            return hit
    table = [bytes(entry[:4]) for entry in palette[:256]]
    table += [b"\0\0\0\0"] * (256 - len(table))
    total = width * height
    result = b"".join([table[i] for i in indices[:total]])
    result += b"\0" * (4 * total - len(result))
    if key is not None:
        if len(_RGBA_MEMO) >= _RGBA_MEMO_MAX:
            # **Bounded by count, and the bound is small on purpose.** A
            # 256x256 RGBA image is 256 KiB; twenty-four of them is 6 MiB,
            # which is the whole budget this guard is allowed to spend.
            _RGBA_MEMO.clear()
        _RGBA_MEMO[key] = result
    return result


# ------------------------------------------------------------- Xbox blocks ---
def _rgb565(v):
    return (((v >> 11) & 0x1F) * 255 // 31,
            ((v >> 5) & 0x3F) * 255 // 63,
            (v & 0x1F) * 255 // 31)


def _colour_block(blob, off, opaque):
    """The 8-byte DXT1 color block → four (r, g, b, a) entries."""
    c0, c1, bits = struct.unpack_from("<HHI", blob, off)
    r0, g0, b0 = _rgb565(c0)
    r1, g1, b1 = _rgb565(c1)
    if c0 > c1 or opaque:
        c2 = ((2 * r0 + r1) // 3, (2 * g0 + g1) // 3, (2 * b0 + b1) // 3, 255)
        c3 = ((r0 + 2 * r1) // 3, (g0 + 2 * g1) // 3, (b0 + 2 * b1) // 3, 255)
    else:
        c2 = ((r0 + r1) // 2, (g0 + g1) // 2, (b0 + b1) // 2, 255)
        c3 = (0, 0, 0, 0)               # the 1-bit-alpha punchthrough case
    return [(r0, g0, b0, 255), (r1, g1, b1, 255), c2, c3], bits


#: The blocks of a 2048 x 2048 picture. See `decode_blocks`.
MAX_BLANK_BLOCKS = 512 * 512


def decode_blocks(blob, offset, width, height, block_bytes, alpha_mode):
    """Block-compressed pixels → RGBA bytes.

    `alpha_mode` is `"punchthrough"` for an 8-byte block, or `"explicit"` /
    `"interpolated"` for the two 16-byte forms — DXT3's four-bit alpha table
    and DXT5's two endpoints plus three-bit indices. Which of those two a
    compression code selects is decided by measurement, not by this function:
    see `codecs.rwtexture`.

    A block past the end of the data is blank, so a cut picture still shows its
    top. A size that is both past 2048 x 2048 and past the data is a damaged
    header and not a picture, and painting its blanks took minutes: ValueError.
    """
    bw, bh = (width + 3) // 4, (height + 3) // 4
    if bw * bh > MAX_BLANK_BLOCKS \
            and offset + bw * bh * block_bytes > len(blob):
        raise ValueError("a %dx%d picture needs %d bytes and %d are there"
                         % (width, height, bw * bh * block_bytes,
                            max(0, len(blob) - offset)))
    blank = (b"\0" * 16, b"\0" * 16, b"\0" * 16, b"\0" * 16)
    size = len(blob)
    rows = []
    for by in range(bh):
        lines = ([], [], [], [])
        for bx in range(bw):
            base = offset + (by * bw + bx) * block_bytes
            if base + block_bytes > size:
                texels = blank
            else:
                colours, bits = _colour_block(
                    blob, base + block_bytes - 8, block_bytes != 8)
                c = [bytes(v) for v in colours]
                texels = [c[bits >> s & 3] + c[bits >> s + 2 & 3]
                          + c[bits >> s + 4 & 3] + c[bits >> s + 6 & 3]
                          for s in (0, 8, 16, 24)]
                if block_bytes != 8:
                    alpha = _alpha_block(blob, base, alpha_mode)
                    whole = bytearray(b"".join(texels))
                    whole[3::4] = bytes(alpha)
                    texels = (whole[0:16], whole[16:32], whole[32:48],
                              whole[48:64])
            for line, four in zip(lines, texels):
                line.append(four)
        for line in lines:
            rows.append(b"".join(line)[:width * 4])
    return b"".join(rows[:height])


def _alpha_block(blob, off, mode):
    """The 8 bytes preceding a 16-byte block's color half."""
    if mode == "explicit":                       # DXT3: 16 x 4-bit
        out = []
        for i in range(8):
            v = blob[off + i]
            out.append((v & 0x0F) * 17)
            out.append(((v >> 4) & 0x0F) * 17)
        return out
    # DXT5: two endpoints then 16 x 3-bit indices
    a0, a1 = blob[off], blob[off + 1]
    bits = int.from_bytes(blob[off + 2:off + 8], "little")
    # The interpolation weights must sum to the divisor, or the result leaves
    # the byte range — `(7 - i) + (i + 1)` is 8, not 7, which is how the first
    # version of this produced values above 255.
    if a0 > a1:
        table = [a0, a1] + [((6 - i) * a0 + (i + 1) * a1) // 7
                            for i in range(6)]
    else:
        table = [a0, a1] + [((4 - i) * a0 + (i + 1) * a1) // 5
                            for i in range(4)] + [0, 255]
    return [table[(bits >> (3 * i)) & 7] for i in range(16)]


# ---------------------------------------------------------------- measures ---
def mean_abs_difference(a, b):
    """Mean per-channel RGB difference between two RGBA buffers, 0..255.

    The cross-platform oracle's metric. Alpha is excluded: the two consoles
    quantize it differently by design (PS2 stores 0..128, DXT3 stores 4 bits),
    so an alpha difference says nothing about whether the color layout is right.
    """
    n = min(len(a), len(b)) // 4
    if not n:
        return None
    total = 0
    for i in range(n):
        o = i * 4
        total += (abs(a[o] - b[o]) + abs(a[o + 1] - b[o + 1])
                  + abs(a[o + 2] - b[o + 2]))
    return total / float(n * 3)


def neighbour_variation(rgba, width, height):
    """Mean absolute difference between horizontally adjacent pixels.

    A wrongly de-interleaved image scrambles 8-pixel columns, which raises this
    sharply while leaving the histogram untouched — so it separates a swizzle
    error from a palette error.
    """
    if width < 2 or height < 1:
        return None
    total, n = 0, 0
    for y in range(height):
        row = y * width * 4
        for x in range(width - 1):
            o = row + x * 4
            total += (abs(rgba[o] - rgba[o + 4])
                      + abs(rgba[o + 1] - rgba[o + 5])
                      + abs(rgba[o + 2] - rgba[o + 6]))
            n += 3
    return total / float(n) if n else None


# ---------------------------------------------------------------------------
# GameCube (Flipper GX) texture formats.
# ---------------------------------------------------------------------------
# **These are what a Burnout 2 GameCube `.pss` actually holds**, and the reason
# the platform reported 0 of 8,207 textures decoded was not a missing algorithm.
# It was `codecs/pss.py` reading `RwRaster.cpPixels` at +4 and `.palette` at +8,
# which are the **PS2** members. On GameCube those two words are zero and the
# real pointers live in a native extension after the 52-byte `RwRaster`:
#
#     raster +64   GX texture format code
#     raster +76   palette pointer
#     raster +80   pixel pointer
#
# both resolving through the file's own relocation base. Measured over the 30
# retail GameCube `.pss` files: the pixel pointer is non-null on **8,207 of
# 8,207** rasters, and the format census is **CMPR 5,653 - I4 2,542 -
# RGB5A3 12**. So the classification was never "missing asset"; it was
# "incorrect parser", and the two are only distinguishable by looking.
#
# **The looking is now a re-runnable gate**, because until 2026-09-03 the
# sentence above was an assertion and the zero it corrects was still stated in
# five other places: `Reversing/Documentation/harnesses/gcraster/
# gcraster_gate.py`, six sections, 6 of 6 passing on 2026-09-03 (results in
# `RESULT_2026-09-03.json` beside it). What it establishes, in the order that
# matters:
#
#   * the OLD read (`cpPixels` at +4) returns **0 of 8,207** on GameCube -- and
#     **5,667 of 5,667** on the PS2 build, which is the positive control. The
#     reader was never broken; it was pointed at the wrong field, so the zero
#     could not have come out non-zero whatever those files contained. It was
#     a measurement of "does GameCube fill in PS2's members", not of whether
#     GameCube pixels decode.
#   * the NEW read locates and fully decodes **8,207 of 8,207**, with the
#     census above reproduced exactly.
#   * the decode is right and not merely present: scored against the
#     same-named PS2 texture over **914 distinct texture names** -- 5,649
#     raster instances, because a name recurs in up to 30 of the 30 worlds
#     (`d_arrws` 30 times, `d_barrier` 26) -- the median per-channel
#     difference is **3.731 of 255 per name** (4.168 if the instances are
#     counted, which weights one shared road sign thirty times), with three
#     names matching exactly. Against **25.361 per name** for the same bytes
#     read one 32-byte GX tile off: a 6.8x separation, required on both
#     denominators. Without that mutation control the 8,207 would only say
#     the pointer resolved.
#
#     *This block said "over **5,649 shared names**" until 2026-09-03. That
#     was the raster-instance count wearing the word "names", and the
#     harness's own helper already recorded the true figure -- "all 914
#     distinct PS2 names also occur on GameCube" -- four lines from where it
#     was mislabelled. Corrected, and the gate now prints and asserts both
#     denominators so the number cannot drift back.*
#
# Every GX format stores pixels in **tiles**, not scanlines, and the tile shape
# is a property of the format rather than of the image. All the tiles here are
# 32 bytes, which is the GX texture cache line.
#
#: `(tile width, tile height, bytes per tile)` per format.
GX_TILE = {
    "cmpr": (8, 8, 32),
    "i4": (8, 8, 32),
    "i8": (8, 4, 32),
    "rgb5a3": (4, 4, 32),
    "ia4": (8, 4, 32),
    "ia8": (4, 4, 32),
    "rgb565": (4, 4, 32),
    "rgba8": (4, 4, 64),
    "c4": (8, 8, 32),
    "c8": (8, 4, 32),
}

#: GX format codes, as they appear at `raster+64`.
GX_I4 = 0x00
GX_I8 = 0x01
GX_IA4 = 0x02
GX_IA8 = 0x03
GX_RGB565 = 0x04
GX_RGB5A3 = 0x05
GX_RGBA8 = 0x06
GX_C4 = 0x08
GX_C8 = 0x09
GX_CMPR = 0x0E
#: The tile kind of every format above, for sizing a level.
GX_KIND = {GX_I4: "i4", GX_I8: "i8", GX_IA4: "ia4", GX_IA8: "ia8",
           GX_RGB565: "rgb565", GX_RGB5A3: "rgb5a3", GX_RGBA8: "rgba8",
           GX_C4: "c4", GX_C8: "c8", GX_CMPR: "cmpr"}
#: TLUT formats: `GX_TL_RGB565` and `GX_TL_RGB5A3`.
GX_TL_RGB565, GX_TL_RGB5A3 = 1, 2

GX_FORMAT_NAME = {
    0x00: "I4", 0x01: "I8", 0x02: "IA4", 0x03: "IA8", 0x04: "RGB565",
    0x05: "RGB5A3", 0x06: "RGBA8", 0x08: "C4", 0x09: "C8", 0x0A: "C14X2",
    0x0E: "CMPR",
}


def gx_payload_size(width, height, kind):
    """Bytes one mip level of `kind` occupies, with GX tile padding.

    The padding is neither optional nor an estimate: a 4x2 CMPR image still
    costs a whole 8x8 tile. Sizing without it walks into the next level.
    """
    tw, th, tb = GX_TILE[kind]
    return ((width + tw - 1) // tw) * ((height + th - 1) // th) * tb


def _gx_tiles(width, height, kind):
    """`(x, y)` of each tile's top-left, in the order GX stores them."""
    tw, th, _ = GX_TILE[kind]
    for ty in range((height + th - 1) // th):
        for tx in range((width + tw - 1) // tw):
            yield tx * tw, ty * th


def cmpr_rgba(blob, offset, width, height):
    """GX_TF_CMPR → RGBA bytes.

    CMPR is DXT1 with three GameCube differences, and each was confirmed by
    scoring the result against the **PS2 copy of the same-named texture** --
    identical art, a different encoder, and the oracle this project already
    uses for cross-platform pixel work:

      * the two RGB565 endpoints and the selector word are **big-endian**
      * blocks are grouped into **8x8 tiles of four 4x4 sub-blocks** in 2x2
        order, rather than running linearly across the image
      * selector pairs run **most-significant first**, so pixel 0 of a row is
        the top two bits of the word

    A fourth difference is the transparent selector. DXT1 makes it black; here
    it is the average of the two endpoints at alpha 0. The files show it: the
    11,454 fully transparent blocks of Burnout 2's five cut-out traffic skins
    all store two different endpoints, whose average is 14 to 41 levels from
    PS2's color where black is 65 to 181 away. It is visible, because the
    traffic draws those texels opaque and a filter mixes them into every edge.

    Read as little-endian linear DXT1 — which `decode_blocks` does, correctly,
    for Xbox — it produces noise. They stay separate functions: sharing one
    behind a flag would make the Xbox path carry a GameCube concern.
    """
    out = bytearray(width * height * 4)
    pos = offset
    for ox, oy in _gx_tiles(width, height, "cmpr"):
        for sy in (0, 4):
            for sx in (0, 4):
                if pos + 8 > len(blob):
                    return bytes(out)
                c0, c1 = struct.unpack_from(">HH", blob, pos)
                bits, = struct.unpack_from(">I", blob, pos + 4)
                pos += 8
                r0, g0, b0 = _rgb565(c0)
                r1, g1, b1 = _rgb565(c1)
                if c0 > c1:
                    cols = ((r0, g0, b0, 255), (r1, g1, b1, 255),
                            ((2 * r0 + r1) // 3, (2 * g0 + g1) // 3,
                             (2 * b0 + b1) // 3, 255),
                            ((r0 + 2 * r1) // 3, (g0 + 2 * g1) // 3,
                             (b0 + 2 * b1) // 3, 255))
                else:
                    middle = ((r0 + r1) // 2, (g0 + g1) // 2, (b0 + b1) // 2)
                    cols = ((r0, g0, b0, 255), (r1, g1, b1, 255),
                            middle + (255,), middle + (0,))
                for py in range(4):
                    y = oy + sy + py
                    if y >= height:
                        continue
                    for pxi in range(4):
                        x = ox + sx + pxi
                        if x >= width:
                            continue
                        sel = (bits >> (30 - 2 * (py * 4 + pxi))) & 3
                        r, g, b, a = cols[sel]
                        o = (y * width + x) * 4
                        out[o] = r
                        out[o + 1] = g
                        out[o + 2] = b
                        out[o + 3] = a
    return bytes(out)


def i4_rgba(blob, offset, width, height):
    """GX_TF_I4 → RGBA bytes. Four-bit intensity, replicated to RGB.

    Alpha equals the intensity, which is how GX samples it. The high nibble is
    the **left** pixel of the pair.
    """
    out = bytearray(width * height * 4)
    pos = offset
    for ox, oy in _gx_tiles(width, height, "i4"):
        for py in range(8):
            for pxi in range(0, 8, 2):
                if pos >= len(blob):
                    return bytes(out)
                byte = blob[pos]
                pos += 1
                for half in (0, 1):
                    v = (byte >> 4) if half == 0 else (byte & 0xF)
                    v = v * 255 // 15
                    x, y = ox + pxi + half, oy + py
                    if x >= width or y >= height:
                        continue
                    o = (y * width + x) * 4
                    out[o] = out[o + 1] = out[o + 2] = v
                    out[o + 3] = v
    return bytes(out)


def i8_rgba(blob, offset, width, height):
    """GX_TF_I8 → RGBA bytes. Eight-bit intensity, 8x4 tiles."""
    out = bytearray(width * height * 4)
    pos = offset
    for ox, oy in _gx_tiles(width, height, "i8"):
        for py in range(4):
            for pxi in range(8):
                if pos >= len(blob):
                    return bytes(out)
                v = blob[pos]
                pos += 1
                x, y = ox + pxi, oy + py
                if x >= width or y >= height:
                    continue
                o = (y * width + x) * 4
                out[o] = out[o + 1] = out[o + 2] = v
                out[o + 3] = v
    return bytes(out)


def rgb5a3_rgba(blob, offset, width, height):
    """GX_TF_RGB5A3 → RGBA bytes. **Two layouts in one format**, by bit 15.

    Set means opaque RGB555; clear means ARGB3444. Reading it as one or the
    other loses either the alpha or three bits of color on every pixel that
    took the other branch.
    """
    out = bytearray(width * height * 4)
    pos = offset
    for ox, oy in _gx_tiles(width, height, "rgb5a3"):
        for py in range(4):
            for pxi in range(4):
                if pos + 2 > len(blob):
                    return bytes(out)
                v, = struct.unpack_from(">H", blob, pos)
                pos += 2
                if v & 0x8000:
                    r = ((v >> 10) & 0x1F) * 255 // 31
                    g = ((v >> 5) & 0x1F) * 255 // 31
                    b = (v & 0x1F) * 255 // 31
                    a = 255
                else:
                    a = ((v >> 12) & 0x7) * 255 // 7
                    r = ((v >> 8) & 0xF) * 255 // 15
                    g = ((v >> 4) & 0xF) * 255 // 15
                    b = (v & 0xF) * 255 // 15
                x, y = ox + pxi, oy + py
                if x >= width or y >= height:
                    continue
                o = (y * width + x) * 4
                out[o] = r
                out[o + 1] = g
                out[o + 2] = b
                out[o + 3] = a
    return bytes(out)


def _gx_grid(w, h, tw, th):
    for ty in range(0, h, th):
        for tx in range(0, w, tw):
            yield tx, ty


def ia8_rgba(blob, off, w, h):
    out = bytearray(w * h * 4)
    pos = off
    for tx, ty in _gx_grid(w, h, 4, 4):
        for y in range(ty, ty + 4):
            for x in range(tx, tx + 4):
                a, i = blob[pos], blob[pos + 1]
                pos += 2
                if x < w and y < h:
                    o = (y * w + x) * 4
                    out[o:o + 4] = bytes((i, i, i, a))
    return bytes(out)


def ia4_rgba(blob, off, w, h):
    out = bytearray(w * h * 4)
    pos = off
    for tx, ty in _gx_grid(w, h, 8, 4):
        for y in range(ty, ty + 4):
            for x in range(tx, tx + 8):
                v = blob[pos]
                pos += 1
                if x < w and y < h:
                    a, i = (v >> 4) * 17, (v & 15) * 17
                    o = (y * w + x) * 4
                    out[o:o + 4] = bytes((i, i, i, a))
    return bytes(out)


def rgb565_rgba(blob, off, w, h):
    out = bytearray(w * h * 4)
    pos = off
    for tx, ty in _gx_grid(w, h, 4, 4):
        for y in range(ty, ty + 4):
            for x in range(tx, tx + 4):
                v = struct.unpack_from(">H", blob, pos)[0]
                pos += 2
                if x < w and y < h:
                    o = (y * w + x) * 4
                    out[o:o + 4] = bytes((((v >> 11) & 31) * 255 // 31,
                                          ((v >> 5) & 63) * 255 // 63,
                                          (v & 31) * 255 // 31, 255))
    return bytes(out)


def rgba8_rgba(blob, off, w, h):
    """RGBA8: each 4 x 4 tile is 32 bytes of AR pairs then 32 of GB."""
    out = bytearray(w * h * 4)
    pos = off
    for tx, ty in _gx_grid(w, h, 4, 4):
        for k in range(16):
            x, y = tx + k % 4, ty + k // 4
            a, r = blob[pos + 2 * k], blob[pos + 2 * k + 1]
            g, b = blob[pos + 32 + 2 * k], blob[pos + 33 + 2 * k]
            if x < w and y < h:
                o = (y * w + x) * 4
                out[o:o + 4] = bytes((r, g, b, a))
        pos += 64
    return bytes(out)


#: `{GX format code: (decoder, tile kind)}`. A code that is not here is
#: reported as unsupported rather than decoded as whichever format fits — the
#: same rule `ps2mesh` follows for an unrecognised VU address.
GX_DECODERS = {
    GX_CMPR: (cmpr_rgba, "cmpr"),
    GX_I4: (i4_rgba, "i4"),
    GX_I8: (i8_rgba, "i8"),
    GX_RGB5A3: (rgb5a3_rgba, "rgb5a3"),
    GX_IA4: (ia4_rgba, "ia4"),
    GX_IA8: (ia8_rgba, "ia8"),
    GX_RGB565: (rgb565_rgba, "rgb565"),
    GX_RGBA8: (rgba8_rgba, "rgba8"),
}


def gx_rgba(blob, offset, width, height, code, palette_offset=None,
            palette_format=None):
    """Decode one GX mip level, or None when the format has no decoder."""
    if code in (GX_C4, GX_C8):
        if palette_offset is None or palette_format not in (1, 2):
            return None
        reader = c8_rgba if code == GX_C8 else c4_rgba
        return reader(blob, offset, palette_offset, width, height,
                      palette_format)
    entry = GX_DECODERS.get(code)
    if entry is None:
        return None
    return entry[0](blob, offset, width, height)


def gx_tlut(blob, offset, entries, palette_format):
    """`[(r, g, b, a)]` of an RGB565 (1) or RGB5A3 (2) palette."""
    if palette_format not in (1, 2):
        raise ValueError('unsupported TLUT format; expected RGB565 or RGB5A3')
    if not 0 <= offset <= len(blob) - 2 * entries:
        raise ValueError('short GX palette')
    pal = []
    for v in struct.unpack_from('>%dH' % entries, blob, offset):
        if palette_format == 1:
            pal.append((((v >> 11) & 31) * 255 // 31,
                        ((v >> 5) & 63) * 255 // 63, (v & 31) * 255 // 31, 255))
        elif v & 32768:
            pal.append((((v >> 10) & 31) * 255 // 31,
                        ((v >> 5) & 31) * 255 // 31, (v & 31) * 255 // 31, 255))
        else:
            pal.append((((v >> 8) & 15) * 17, ((v >> 4) & 15) * 17,
                        (v & 15) * 17, ((v >> 12) & 7) * 255 // 7))
    return pal


def c4_rgba(blob, pixel_offset, palette_offset, width, height, palette_format):
    """GX_TF_C4: 8x8 tiles of nibbles, high nibble left, 16-entry TLUT."""
    pal = [bytes(v) for v in gx_tlut(blob, palette_offset, 16, palette_format)]
    if pixel_offset < 0 or pixel_offset + gx_payload_size(width, height, "c4") > len(blob):
        raise ValueError('short C4 index buffer')
    out = bytearray(width * height * 4)
    pos = pixel_offset
    for x0, y0 in _gx_tiles(width, height, "c4"):
        for y in range(y0, y0 + 8):
            for x in range(x0, x0 + 8, 2):
                byte = blob[pos]
                pos += 1
                if y < height:
                    if x < width:
                        o = (y * width + x) * 4
                        out[o:o + 4] = pal[byte >> 4]
                    if x + 1 < width:
                        o = (y * width + x + 1) * 4
                        out[o:o + 4] = pal[byte & 15]
    return bytes(out)


def c8_rgba(blob, pixel_offset, palette_offset, width, height, palette_format):
    """B1 GC C8: 8x4 tiles, 256-entry RGB565/RGB5A3 TLUT.

    Original prototype 0x80109C24 copies native+32 to RwRaster.palette;
    0x8005E5B4..EC passes native+32 and native+16 to the TLUT initializer.
    Native extension starts at raster+52: palette+84, format+68.
    189 held C8 rasters across three B1 GC builds; no writer claim.
    """
    if palette_format not in (1, 2):
        raise ValueError('unsupported C8 TLUT format; expected RGB565 or RGB5A3')
    if not (0 < width <= 4096 and 0 < height <= 4096):
        raise ValueError('invalid dimensions')
    size = ((width + 7) // 8) * ((height + 3) // 4) * 32
    if not 0 <= pixel_offset <= len(blob) - size:
        raise ValueError('short C8 index buffer')
    if not 0 <= palette_offset <= len(blob) - 512:
        raise ValueError('short C8 palette')
    pal = gx_tlut(blob, palette_offset, 256, palette_format)
    out = bytearray(width * height * 4)
    pos = pixel_offset
    for y0 in range(0, height, 4):
        for x0 in range(0, width, 8):
            for dy in range(4):
                for dx in range(8):
                    value = pal[blob[pos]]
                    pos += 1
                    x = x0 + dx
                    y = y0 + dy
                    if x < width and y < height:
                        out[(y * width + x) * 4:(y * width + x + 1) * 4] = bytes(value)
    return bytes(out)


# ------------------------------------------------------------- PSP GE swizzle ---
#: A swizzled PSP texture stores its rows in blocks **16 bytes wide and 8 rows
#: tall**, block after block across a row of blocks, whatever the pixel depth.
#: The block is a property of the GE, and whether a texture uses it is the
#: TMODE bit a consumer sets: Legends and Dominator's vehicle raster bind
#: (`model.pspvehicleskin`) sets it from the record's +0x104 word. Measured
#: over 2,039 held PSP vehicle rasters: decoded this way every one is smoother
#: than the linear reading (median neighbour difference 8.45 against 20.50),
#: and every one of 378 mip chains agrees better with its parent level.
PSP_BLOCK_BYTES = 16
PSP_BLOCK_ROWS = 8


def psp_buffer_bytes(width, depth):
    """Row pitch in bytes of a swizzled level: never narrower than one block."""
    return max(PSP_BLOCK_BYTES, width * depth // 8)


def psp_swizzle_offsets(row_bytes, height):
    """`[stored byte -> linear byte]` for one swizzled surface; both directions use it."""
    blocks = row_bytes // PSP_BLOCK_BYTES
    out = []
    for by in range(0, height, PSP_BLOCK_ROWS):
        for bx in range(blocks):
            for row in range(PSP_BLOCK_ROWS):
                base = (by + row) * row_bytes + bx * PSP_BLOCK_BYTES
                out.extend(range(base, base + PSP_BLOCK_BYTES))
    return out


def psp_unswizzle(src, row_bytes, height):
    """Stored (swizzled) bytes -> linear rows. `height` must be a multiple of 8."""
    order = psp_swizzle_offsets(row_bytes, height)
    if len(src) < len(order):
        raise ValueError("PSP surface holds %d bytes and its extent needs %d"
                         % (len(src), len(order)))
    out = bytearray(len(order))
    for stored, linear in enumerate(order):
        out[linear] = src[stored]
    return bytes(out)


def psp_swizzle(linear, row_bytes, height):
    """Linear rows -> stored bytes; the exact inverse of `psp_unswizzle`."""
    order = psp_swizzle_offsets(row_bytes, height)
    if len(linear) < len(order):
        raise ValueError("PSP surface holds %d bytes and its extent needs %d"
                         % (len(linear), len(order)))
    return bytes(linear[i] for i in order)



def gs_psmct32_rgba(vram, base_pointer, buffer_width, width, height, *, origin=(0,0)):
    """Read raw RGBA bytes from a complete 4 MiB GS local-memory snapshot.

    base_pointer is TEX0.TBP0 in 256-byte blocks; buffer_width is TEX0.TBW
    in 64-pixel units. This is PSMCT32 only, not a linear host transfer or a
    savestate parser. Explicit origin and extent use GS pixel coordinates.
    Page/block/word addresses wrap in GS memory; alpha bytes remain native
    (128 unity), with no display conversion, palette, flip or interpolation.
    A caller must establish the target's actual descriptor and snapshot time.
    """
    if len(vram) != 4*1024*1024:
        raise ValueError("GS local memory requires exactly 4 MiB")
    for name,value,low,high in (("Base pointer",base_pointer,0,16383),
                               ("Buffer width",buffer_width,1,63),
                               ("Width",width,1,2048),("Height",height,1,2048)):
        if type(value) is not int or not low <= value <= high:
            raise ValueError(name+" is outside the supported GS read range")
    origin=tuple(origin)
    if len(origin)!=2 or any(type(v) is not int or v<0 for v in origin):
        raise ValueError("GS origin requires two nonnegative pixel coordinates")
    ox,oy=origin
    if ox+width>2048 or oy+height>2048:
        raise ValueError("GS read exceeds the pixel coordinate domain")
    result=bytearray(width*height*4)
    out=0
    for y in range(oy,oy+height):
        page_row=(y//32)*buffer_width
        blocks=PSMCT32_PAGE_BLOCKS[(y&31)//8]
        word_y=((y&6)<<3)+((y&1)<<1)
        for x in range(ox,ox+width):
            page=page_row+x//64
            block=blocks[(x&63)//8]
            word=word_y+(x&1)+((x&6)<<1)
            address=(base_pointer*256+page*8192+block*256+word*4)&0x3FFFFF
            result[out:out+4]=vram[address:address+4]
            out+=4
    return bytes(result)
