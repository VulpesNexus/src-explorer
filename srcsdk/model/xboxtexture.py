"""Xbox (NV2A) native texture pixels: palettised decode and same-format writers.

Added 2026-10-11 by the external-recompilation harvest (lane b2-media).

What it adds to SRC
-------------------
1. **D3DFMT_P8 rasters** (`_rwD3D8NativeRaster.dxtFormat == 0` with
   rwRASTERFORMATPAL8 or PAL4 in the format word). SRC's `rwtexture` decodes
   only dxtFormat 12/15, so the 80 palettised textures in the held
   `Burnout 2 (Prototype) (RF) (2003-03-28) (Xbox)/Frontend/frontend.ps2`
   (a counted texture dictionary, platform 5) did not decode. Layout,
   verified on those 80 (receipts/xbox-pal-verify.json):
     header (92 B) | palette | pixels
     palette = 256 entries (PAL8) or 32 entries (PAL4; NV2A's smallest
               palette, 16 used on 18/18) of 4-byte D3DCOLOR, bytes B,G,R,A
     pixels  = width*height 8-bit indices in NV2A swizzled (Morton) order
   Witness: same-named DXT textures in the same build's frontend.dic,
   decoded by SRC's own `pixels.decode_blocks`: median mean |RGB diff| 1.94
   against 47.2 for a linear (unswizzled) reading and 12.0 for RGBA palette
   order; 75 of 75 named twins separate from the linear control.
2. **Same-format writers** -- the first Xbox texture re-encoders in SRC:
   * P8: an edited RGBA image is matched against the raster's own palette
     (exact matches only; an unmatched colour refuses), or a new palette of
     the same entry count is supplied. Lossless and size-preserving.
   * DXT1 / DXT3 / DXT5 (codes 0x0C / 0x0E / 0x0F): block-granular. A 4x4
     block whose requested pixels equal the source block's decode is carried
     byte for byte; only changed blocks are encoded (bounding-box endpoints,
     nearest-index selection). Block order is linear (row-major blocks), the
     NV2A rule for compressed formats -- no swizzle.
   A zero edit was certified to change nothing (2026-10-11).

Swizzle provenance: the masked-increment Morton walk follows the rule stated
in the MIT-licensed timftw21/burnout2-recompilation
(knowledge/textures.txt, texture_layout.h `nv2a_unswizzle_texture_2d`,
commit 020ebf03; MIT License, Copyright (c) 2026 b2_recomp contributors);
re-implemented here in Python from that statement as an index map serving
both decode and encode (no C was carried over), and it
is also the convention of xemu and Microsoft's XGSwizzleRect, which the B2
Xbox executable calls (XBOX_TEXTURE_PIPELINE.md 2.6).
Stdlib-only.
"""
import struct

HEADER = 92
PAL8 = 0x2000
PAL4 = 0x4000
BLOCKS = {0x0C: (8, 'punchthrough'), 0x0E: (16, 'explicit'), 0x0F: (16, 'interpolated')}


class NotEncodable(ValueError):
    pass


# --------------------------------------------------------------- swizzle ----
def morton_offsets(width, height):
    """`out[y * width + x]` = element index in NV2A swizzled storage.

    Bits of x and y interleave, x taking the lower bit of each pair, while
    both extents still have bits left; the remaining bits of the longer side
    follow. Power-of-two extents only.
    """
    if width & (width - 1) or height & (height - 1) or width <= 0 or height <= 0:
        raise ValueError('NV2A swizzle needs power-of-two extents.')
    mask_x = mask_y = 0
    bit = dim = 1
    while dim < width or dim < height:
        if dim < width:
            mask_x |= bit
            bit <<= 1
        if dim < height:
            mask_y |= bit
            bit <<= 1
        dim <<= 1
    out = [0] * (width * height)
    oy = 0
    for y in range(height):
        ox = 0
        row = y * width
        for x in range(width):
            out[row + x] = ox | oy
            ox = (ox - mask_x) & mask_x
        oy = (oy - mask_y) & mask_y
    return out


# --------------------------------------------------------------------- P8 ----
def palette_entries(raster_format):
    if raster_format & PAL8:
        return 256
    if raster_format & PAL4:
        return 32
    return 0


def p8_layout(st):
    """(width, height, entries, palette offset, pixel offset) of an Xbox P8 STRUCT."""
    fmt, = struct.unpack_from('<I', st, 72)
    w, h = struct.unpack_from('<HH', st, 80)
    dxt, size = st[87], struct.unpack_from('<I', st, 88)[0]
    entries = palette_entries(fmt)
    if dxt != 0 or not entries or size != w * h or len(st) != HEADER + entries * 4 + w * h:
        raise ValueError('Not a measured Xbox P8 raster (dxtFormat 0, PAL8/PAL4, palette + w*h).')
    return w, h, entries, HEADER, HEADER + entries * 4


def p8_indices(st):
    w, h, entries, pal, pix = p8_layout(st)
    raw = st[pix:pix + w * h]
    return [raw[o] for o in morton_offsets(w, h)]


def p8_palette(st):
    w, h, entries, pal, pix = p8_layout(st)
    return [(st[pal + 4 * i + 2], st[pal + 4 * i + 1], st[pal + 4 * i], st[pal + 4 * i + 3])
            for i in range(entries)]


def p8_rgba(st):
    pal = p8_palette(st)
    out = bytearray()
    for i in p8_indices(st):
        out += bytes(pal[i])
    return bytes(out)


def p8_encode(st, rgba=None, palette=None, indices=None):
    """New STRUCT bytes of the same size: edited pixels and/or palette."""
    w, h, entries, pal_at, pix_at = p8_layout(st)
    pal = list(p8_palette(st)) if palette is None else [tuple(int(c) for c in e) for e in palette]
    if len(pal) != entries or any(len(e) != 4 or not all(0 <= c <= 255 for c in e) for e in pal):
        raise NotEncodable('The palette must keep its %d RGBA entries.' % entries)
    if indices is None:
        if rgba is None:
            indices = p8_indices(st)
        else:
            if len(rgba) != w * h * 4:
                raise NotEncodable('The image must stay %dx%d.' % (w, h))
            lookup = {}
            for i, e in enumerate(pal):
                lookup.setdefault(bytes(e), i)
            src = p8_indices(st)
            indices = []
            for n in range(w * h):
                px = bytes(rgba[4 * n:4 * n + 4])
                # Prefer the source index when it still names this colour, so
                # an unedited pixel keeps a duplicate palette entry it used.
                if bytes(pal[src[n]]) == px:
                    indices.append(src[n])
                elif px in lookup:
                    indices.append(lookup[px])
                else:
                    raise NotEncodable('Pixel %d,%d has a colour the palette does not hold.' % (n % w, n // w))
    if len(indices) != w * h or any(not 0 <= i < entries for i in indices):
        raise NotEncodable('Indices must be %d values below %d.' % (w * h, entries))
    out = bytearray(st)
    for i, e in enumerate(pal):
        out[pal_at + 4 * i:pal_at + 4 * i + 4] = bytes((e[2], e[1], e[0], e[3]))
    plane = bytearray(w * h)
    for n, o in enumerate(morton_offsets(w, h)):
        plane[o] = indices[n]
    out[pix_at:pix_at + w * h] = plane
    return bytes(out)


# -------------------------------------------------------------------- DXT ----
def _rgb565(v):
    return (((v >> 11) & 31) * 255 // 31, ((v >> 5) & 63) * 255 // 63, (v & 31) * 255 // 31)


def _pack565(c):
    return ((c[0] * 31 + 127) // 255) << 11 | ((c[1] * 63 + 127) // 255) << 5 | ((c[2] * 31 + 127) // 255)


def _colours(c0, c1, four):
    a, b = _rgb565(c0), _rgb565(c1)
    if four:
        return [a + (255,), b + (255,),
                tuple((2 * a[k] + b[k]) // 3 for k in range(3)) + (255,),
                tuple((a[k] + 2 * b[k]) // 3 for k in range(3)) + (255,)]
    return [a + (255,), b + (255,), tuple((a[k] + b[k]) // 2 for k in range(3)) + (255,), (0, 0, 0, 0)]


def decode_block(block, code):
    """16 RGBA tuples of one block (same arithmetic as SRC `pixels.decode_blocks`)."""
    size, mode = BLOCKS[code]
    if size == 8:
        c0, c1, bits = struct.unpack_from('<HHI', block, 0)
        cols = _colours(c0, c1, c0 > c1)
        return [cols[(bits >> (2 * i)) & 3] for i in range(16)]
    c0, c1, bits = struct.unpack_from('<HHI', block, 8)
    cols = _colours(c0, c1, True)
    if mode == 'explicit':
        alpha = []
        for i in range(8):
            alpha += [(block[i] & 15) * 17, (block[i] >> 4) * 17]
    else:
        a0, a1 = block[0], block[1]
        abits = int.from_bytes(block[2:8], 'little')
        if a0 > a1:
            table = [a0, a1] + [((6 - i) * a0 + (i + 1) * a1) // 7 for i in range(6)]
        else:
            table = [a0, a1] + [((4 - i) * a0 + (i + 1) * a1) // 5 for i in range(4)] + [0, 255]
        alpha = [table[(abits >> (3 * i)) & 7] for i in range(16)]
    return [cols[(bits >> (2 * i)) & 3][:3] + (alpha[i],) for i in range(16)]


def _dist(a, b):
    return sum((a[k] - b[k]) ** 2 for k in range(3))


def _encode_colour(px, punch, required_four=None):
    opaque = [p for p in px if not punch or p[3] >= 128]
    if not opaque:
        return struct.pack('<HHI', 0, 0, 0xFFFFFFFF)
    # Endpoints: the two most distant colours of the block (exact for any
    # block of at most two colours, up to RGB565 quantization).
    lo = hi = opaque[0]
    best = -1
    for i, a in enumerate(opaque):
        for b in opaque[i:]:
            d = _dist(a, b)
            if d > best:
                best, lo, hi = d, a, b
    c0, c1 = _pack565(hi), _pack565(lo)
    has_transparent = punch and len(opaque) < 16
    if required_four is True and (has_transparent or c0 == c1):
        raise NotEncodable(
            'DXT1 endpoint order would change alpha mode; this block cannot '
            'be encoded in its original four-color mode.')
    if required_four is False:
        if c0 > c1:
            c0, c1 = c1, c0
        four = False
    elif has_transparent:
        if c0 > c1:
            c0, c1 = c1, c0
        four = False
    else:
        if c0 < c1:
            c0, c1 = c1, c0
        if c0 == c1:
            # Four-colour mode needs c0 > c1; equal endpoints decode as three-colour
            # (whose first three entries are still c0, c1, mid), which is exact here.
            four = False
        else:
            four = True
    cols = _colours(c0, c1, four)
    bits = 0
    for i, p in enumerate(px):
        if has_transparent and p[3] < 128:
            sel = 3
        else:
            choices = range(4) if four else range(3)
            sel = min(choices, key=lambda s: _dist(cols[s], p))
        bits |= sel << (2 * i)
    return struct.pack('<HHI', c0, c1, bits)


def _encode_alpha(px, mode):
    a = [p[3] for p in px]
    if mode == 'explicit':
        out = bytearray(8)
        for i in range(8):
            out[i] = ((a[2 * i] + 8) // 17) | (((a[2 * i + 1] + 8) // 17) << 4)
        return bytes(out)
    a0, a1 = max(a), min(a)
    if a0 == a1:
        return bytes((a0, a1)) + bytes(6)
    table = [a0, a1] + [((6 - i) * a0 + (i + 1) * a1) // 7 for i in range(6)]
    bits = 0
    for i, v in enumerate(a):
        sel = min(range(8), key=lambda s: abs(table[s] - v))
        bits |= sel << (3 * i)
    return bytes((a0, a1)) + bits.to_bytes(6, 'little')


def encode_block(px, code, dxt1_four=None):
    size, mode = BLOCKS[code]
    if size == 8:
        return _encode_colour(px, True, required_four=dxt1_four)
    return _encode_alpha(px, mode) + _encode_colour(px, False)


def dxt_encode(source, offset, width, height, code, rgba):
    """`(new pixel bytes, changed block count)` for one DXT level, same size.

    `source[offset:]` holds the original blocks; a block whose requested
    pixels equal its decode is carried unchanged. S57 Q25 [HeartWorthBreaking,
    RT (game)] only tested edits preserving DXT1 endpoint order, so changed
    DXT1 blocks keep the source block's three- or four-color mode or refuse.
    """
    if code not in BLOCKS:
        raise NotEncodable('Xbox D3DFORMAT 0x%02X has no block encoder.' % code)
    size, _ = BLOCKS[code]
    bw, bh = (width + 3) // 4, (height + 3) // 4
    if len(rgba) != width * height * 4:
        raise NotEncodable('The image must stay %dx%d.' % (width, height))
    out = bytearray(source[offset:offset + bw * bh * size])
    if len(out) != bw * bh * size:
        raise NotEncodable('The source pixel span is shorter than its extent.')
    changed = 0
    for by in range(bh):
        for bx in range(bw):
            at = (by * bw + bx) * size
            old = decode_block(bytes(out[at:at + size]), code)
            want = []
            for i in range(16):
                x, y = bx * 4 + (i & 3), by * 4 + (i >> 2)
                if x < width and y < height:
                    o = (y * width + x) * 4
                    want.append(tuple(rgba[o:o + 4]))
                else:
                    want.append(old[i])
            if want == old:
                continue
            original = bytes(out[at:at + size])
            dxt1_four = None
            if code == 0x0C:
                c0, c1 = struct.unpack_from('<HH', original)
                dxt1_four = c0 > c1
            encoded = encode_block(want, code, dxt1_four=dxt1_four)
            if code == 0x0C:
                n0, n1 = struct.unpack_from('<HH', encoded)
                if (n0 > n1) != dxt1_four:
                    raise NotEncodable(
                        'DXT1 endpoint order would change alpha mode in block '
                        '(%d, %d).' % (bx, by))
            out[at:at + size] = encoded
            changed += 1
    return bytes(out), changed


def dxt_rgba(blob, offset, width, height, code):
    size, _ = BLOCKS[code]
    bw = (width + 3) // 4
    out = bytearray(width * height * 4)
    for by in range((height + 3) // 4):
        for bx in range(bw):
            at = offset + (by * bw + bx) * size
            px = decode_block(blob[at:at + size], code)
            for i in range(16):
                x, y = bx * 4 + (i & 3), by * 4 + (i >> 2)
                if x < width and y < height:
                    o = (y * width + x) * 4
                    out[o:o + 4] = bytes(px[i])
    return bytes(out)
