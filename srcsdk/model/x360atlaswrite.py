"""srcsdk.model.x360atlaswrite — encode RGBA into an Xbox 360
8_8_8_8 tiled texture record's texels, the inverse of
`model.gen23raster.x360_rgba` for format 0x06.

Why: until 2026-12-11 `model.fontimport._crit_pixels` refused every Xbox
360 font atlas ("only a PlayStation 2 atlas of 4 or 8 bits is encoded
(capability gap; this one is an Xbox 360 texture)"). Three of Burnout
Revenge X360's four fonts
(Big, BigDistressed, Small; PAL 29FD0247 and NTSC-U, byte-identical) are
format 0x06, tiled, endian 2 (8-in-32); Digital is 0x13 (DXT2/3) and is out
of scope here.

Provenance: written 2026-12-11 from this SDK's own reader
(`gen23raster.tiled_offset`, `_swap`, `_x360_layout`, `x360_rgba`), run
backwards. No external code. Xerenge (shipa-2/Xerenge cee4424c,
rexglue/src/game_font.cpp, GPL-3.0-or-later) writes the same atlases at
runtime (EXTERNAL_RECOMP_OBSERVED); its tiling arithmetic was compared with
SRC's `tiled_offset` over every texel of a 256x256 and a 512x512 surface
(0 mismatches) and is not used here. Called by `model.fontimport`
(`_x360_pixels`) since 2026-12-11; the sentence this replaced, kept: "Not
yet called by `model.fontimport`, which still refuses an Xbox 360 atlas."

Stdlib only.
"""
import struct

from . import gen23raster as gr


def encode_8888(blob, offset, rgba):
    """`(texel start, bytes)` to put over the record at `offset` so that
    `gr.x360_rgba` reads back `rgba`. Refuses anything but format 0x06.

    Texels the picture does not cover (tile padding) keep the bytes the
    record had, so an unchanged picture encodes to the record's own bytes.
    """
    r = gr.x360_raster(blob, offset)
    f = gr._x360_fields(blob, offset)
    if f["format"] != 0x06:
        raise gr.RasterRefused("only 8_8_8_8 (0x06) is encoded here; this "
                               "record is format 0x%02x" % f["format"], offset)
    w, h = r.width, r.height
    if len(rgba) != w * h * 4:
        raise ValueError("the picture is %d bytes; a %dx%d record needs %d"
                         % (len(rgba), w, h, w * h * 4))
    ew, eh, log_bpp, pitch, rows, unit = gr._x360_layout(
        0x06, w, h, f["pitch"], f["tiled"])
    need = pitch * rows * unit
    # undo the endian swap on the old bytes, write in reading order, swap back
    data = bytearray(gr._swap(blob[r.data_at:r.data_at + need], f["endian"]))
    for y in range(eh):
        for x in range(ew):
            s = (gr.tiled_offset(x, y, pitch, log_bpp) if f["tiled"]
                 else y * pitch + x) * 4
            p = (y * w + x) * 4
            # x360_rgba reads B, G, R, A after the swap
            data[s] = rgba[p + 2]
            data[s + 1] = rgba[p + 1]
            data[s + 2] = rgba[p]
            data[s + 3] = rgba[p + 3]
    return r.data_at, gr._swap(bytes(data), f["endian"])


def apply(blob, offset, rgba):
    """New file bytes with the record's texels replaced; same length."""
    at, data = encode_8888(blob, offset, rgba)
    out = bytearray(blob)
    out[at:at + len(data)] = data
    return bytes(out)
