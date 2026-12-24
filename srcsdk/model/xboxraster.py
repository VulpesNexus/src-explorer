"""Burnout 2 Xbox's inline native raster, reader only.

RwXboxRasterExtension is declared by held RW3.3 include/xbox/rwcore.h:
52-byte RwRaster followed by texture/palette/locked pointers, then five byte
fields. The native resource's Data at +4 is independently corroborated by
Cxbx-Reloaded src/common/xbe/Xbe.h X_D3DResourceLoc. All 198 held RCX/RCF
raster descriptors use resource=raster+80, one mip level, DXT1 or DXT4/5.
This does not classify intervening vertex allocation slack or license writing.
"""
import collections
import struct

Descriptor = collections.namedtuple('Descriptor',
    'raster resource pixels width height compression levels size')
EXTENSION = 52
RESOURCE = 80
BLOCK_BYTES = {12: 8, 15: 16}

def descriptor(blob, raster, *, relocation_base=0):
    """Read a native resource using explicit file relocation, defaulting to offsets."""
    if type(relocation_base) is not int or not 0 <= relocation_base <= 0xffffffff:
        raise ValueError('Xbox raster relocation base must be an unsigned word.')
    if not isinstance(raster, int) or raster <= 0 or raster + 96 > len(blob):
        raise ValueError('Native Xbox raster header is outside this image.')
    width, height, depth = struct.unpack_from('<3i', blob, raster + 12)
    if not (4 <= width <= 4096 and 4 <= height <= 4096 and depth == 32
            and width & (width - 1) == 0 and height & (height - 1) == 0):
        raise ValueError('Unsupported Xbox raster dimensions/depth.')
    texture, palette, locked, bits = struct.unpack_from('<4I', blob, raster + EXTENSION)
    mip, compression, alpha, aniso, levels = struct.unpack_from('<5B', blob, raster + EXTENSION + 16)
    if texture != relocation_base + raster + RESOURCE or palette or locked or bits or mip != 255:
        raise ValueError('Unsupported Xbox raster extension/resource ownership.')
    if compression not in BLOCK_BYTES or levels != 1 or alpha not in (0, 1):
        raise ValueError('Only one-level Xbox DXT1/DXT4/5 rasters are decoded.')
    resource = texture - relocation_base
    pixels, = struct.unpack_from('<I', blob, resource + 4)
    pixels -= relocation_base
    size = (width // 4) * (height // 4) * BLOCK_BYTES[compression]
    if pixels % 128 or pixels < raster + 96 or pixels + size > len(blob):
        raise ValueError('Native Xbox compressed pixel span is outside its image.')
    return Descriptor(raster, resource, pixels, width, height, compression, levels, size)

def rgba(blob, item):
    from . import pixels
    return pixels.decode_blocks(blob, item.pixels, item.width, item.height,
                                BLOCK_BYTES[item.compression],
                                'punchthrough' if item.compression == 12 else 'interpolated')
