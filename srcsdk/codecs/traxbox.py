"""srcsdk.codecs.traxbox — the vehicles of an Xbox Burnout 2 traffic library.

`codecs.tra` reads the header, the 26 `TrafficCarStructure` records, and the
skins of a revision 0x2001 library, which are the PlayStation 2's. This module
reads the two things that are not: the render objects and the wheels.

Measured on the three held libraries (retail NTSC-U and PAL, prototype of
2003-03-28), which hold the same 387 vehicle objects each [observed]::

    render object, 52 bytes (48 on PlayStation 2)
      +0   u32  1             the vertex buffer resource's reference count
      +4   u32  vertex data   an address inside this file
      +8   u32  0             the resource's lock word
      +12  u32  index data    an address inside this file, u16 each
      +16  u32  index count   a triangle strip
      +20  4f   material color
      +36  u32  0 x 3
      +48  u32  draw flag     1, 2, 4, or 0x100

Object for object, the counts per level, the color, and the draw flag equal the
PlayStation 2 library's on 387 of 387. The flag 0x100 is the glass: the 42
objects that carry it are the 42 whose PlayStation 2 record clears texture
mapping (`GIF PRIM` 0x4C against 0x5C), so their coordinates are no lookup and
they are drawn in their color alone.

The vertex element is the race car's 40-byte crash pair (`xboxmesh.LAYOUTS
["car40"]`): the span to the next buffer is 40 x (max index + 1), within the
padding to the next resource, on every object but the few followed by a texture.

**The wheels are eight objects, not one.** The PlayStation 2 header names one
wheel mesh and its texture, and the draw picks a tile of that texture by
`mnWheelID`. The Xbox header spends its eight pointer words on one mesh per
wheel type, coordinates already in the atlas, and puts `mpWheelTexture` in the
word after them, at +48. Slots 0, 1, 2, 3, 4, and 6 are filled, which are
exactly the wheel types the 26 records name. The wheel element is the 24-byte
one (`wheel24`), its normals unit length to 0.2 percent.

The retail discs wear other hubcaps than the PlayStation 2, and that is in the
file, not in this reader. On the prototype, slot i's coordinates fall on the
tile the PlayStation 2 draws for wheel type i, for all six filled slots. The two
retail libraries hold the same sheet and re-authored wheels (60 triangles for
56, coordinates in 0.75 to 1.75 where the prototype has 0 to 1), and their slots
fall on tiles 1, 3, 2, 0, 2, and 4: the buses take the trucks' hub, the taxi and
the van a steel rim [observed]. That `mnWheelID` picks the slot is [inferred]
from the filled slots and the prototype's agreement; no draw was traced.

Read-only: nothing here writes. Stdlib-only.
"""
import struct

from ..model import xboxmesh

OBJECT_SIZE = 52
#: Header word that holds `mpWheelTexture`, after the eight wheel objects.
WHEEL_TEXTURE = 48
UNTEXTURED = 0x100


class IndexedBlock(object):
    """One render object's buffers, checked against the file."""

    __slots__ = ("vertex_offset", "index_offset", "index_count", "vertices",
                 "layout", "colour", "flag")

    def __init__(self, vertex_offset, index_offset, index_count, vertices,
                 layout, colour, flag):
        self.vertex_offset = vertex_offset
        self.index_offset = index_offset
        self.index_count = index_count
        self.vertices = vertices
        self.layout = layout
        self.colour = colour
        self.flag = flag

    def mesh(self, blob, name, materials):
        return xboxmesh.build_layout_mesh(
            blob, self.vertex_offset, self.index_offset, self.index_count,
            self.layout, name=name, materials=materials)


def wheel_texture_pointer(lib):
    return struct.unpack_from(lib.endian + "I", lib.blob, WHEEL_TEXTURE)[0]


def read(lib, offset, wheel=False):
    """The `IndexedBlock` of the record at `offset`, or None."""
    blob = lib.blob
    if offset is None or offset + OBJECT_SIZE > len(blob):
        return None
    refs, vertices, lock, indices, count = struct.unpack_from(
        "<5I", blob, offset)
    colour = struct.unpack_from("<4f", blob, offset + 20)
    flag, = struct.unpack_from("<I", blob, offset + 48)
    at, index_at = lib.offset_of(vertices), lib.offset_of(indices)
    if refs != 1 or lock or at is None or index_at is None or not count:
        return None
    used = xboxmesh.indices(blob, index_at, count)
    if len(used) != count:
        return None
    layout = "wheel24" if wheel else "car40"
    n = max(used) + 1
    # All 720 objects of both files that are held use every vertex up to the
    # highest, so one that names more of them than it has corners is damaged.
    # One wrong offset made 144 of those, with 940,000 vertices (2026-12-25).
    if n > count or at + n * xboxmesh.LAYOUTS[layout]["stride"] > len(blob):
        return None
    return IndexedBlock(at, index_at, count, n, layout, colour, flag)


def render_state(lib, model, kind, level, index):
    """`{material color, textured}` in the words `codecs.rcx` uses."""
    from .rcx import MATERIAL_COLOUR, TEXTURED
    from .tra import KIND_FLYING, KIND_WHEEL, paint_state
    if kind == KIND_WHEEL:
        return {}
    pointer = (model.flying_objects if kind == KIND_FLYING
               else model.lod_objects)[level]
    base = lib.offset_of(pointer)
    block = None if base is None else read(lib, base + index * OBJECT_SIZE)
    if block is None:
        return {}
    return dict(paint_state(model, kind, index, block.flag), **{
        MATERIAL_COLOUR: tuple(float(c) for c in block.colour),
        TEXTURED: block.flag != UNTEXTURED})


def blocks(lib, model, levels=(0,), include_flying=True, include_wheels=False):
    """`tra.render_blocks` for this family: the same rows, `IndexedBlock`s."""
    from . import tra
    if lib.base is None:
        return
    groups = [(tra.KIND_LOD, model.num_lod_objects, model.lod_objects)]
    if include_flying:
        groups.append((tra.KIND_FLYING, model.num_flying_objects,
                       model.flying_objects))
    if include_wheels and 0 <= model.wheel_id < len(lib.header_pointers):
        groups.append((tra.KIND_WHEEL,
                       [model.num_wheels] * tra.NUM_LOD_LEVELS,
                       [lib.header_pointers[model.wheel_id]]
                       * tra.NUM_LOD_LEVELS))
    for kind, counts, pointers in groups:
        wheel = kind == tra.KIND_WHEEL
        for level in levels:
            if level >= len(pointers) or level >= len(counts):
                continue
            base = lib.offset_of(pointers[level]) if pointers[level] else None
            if base is None:
                continue
            for k in tra.held(lib, kind, counts[level], base, OBJECT_SIZE):
                transform = tra._placement(model, kind, k)
                if transform is False:
                    continue
                block = read(lib, base + (0 if wheel else k * OBJECT_SIZE),
                             wheel)
                if block is not None:
                    yield kind, level, k, block, transform
