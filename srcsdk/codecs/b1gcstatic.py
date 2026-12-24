"""srcsdk.codecs.b1gcstatic — the scenery geometry of a Burnout 1 GameCube `.pss`.

`codecs.pss` reads the file's header, atmosphere, clumps, and textures on both
platforms. What differs is what an atomic's `RpGeometry` holds: PS2 keeps a DMA
chain behind the mesh cache, GameCube a native resource. This reads the second.

`model.rwgcinstance` reads the same resource out of a car, where the arrays are
packed into 16-bit integers. Here they are RenderWare's own floats, on every
one of the 388 atomics of the 50 held files [observed]::

    RpGeometry +32   RpMaterial **, count        PS2 has them at +16
               +96   RpMeshHeader *              {.., u16 meshes, .., first}
               +100  resource *
    resource   +26   u16 GX index type           3 on 262, 2 on 126
               +30   u8[4] pitches               12, 12, 4, 8
               +48   u32[4] pointers             position, normal, color, UV
               +92   {u32 size, u32 pointer}[]   one display list per mesh

Positions and normals are three floats, a UV is two, and a color is R, G, B, A
bytes in PS2's own scale, where 128 is full brightness: EU2's sky averages 127
on both platforms [decoded]. Every list is strips alone and walks to its
padding.
"""
import struct

from ..model import gxworld
from ..model import rwgcinstance as native

PITCHES = bytes((12, 12, 4, 8))
RESOURCE_LISTS = 92
#: `RpMesh` is `{indices, numIndices, material}`.
MESH_SIZE, MESH_MATERIAL = 12, 8


def mesh_materials(w, geometry):
    """`RpMaterial` pointer of each mesh, in display list order."""
    header = w.offset_of(_u32(w, geometry + native.MESH_HEADER))
    if header is None or header + 16 > len(w.blob):
        return []
    count, = struct.unpack_from(">H", w.blob, header + 4)
    first = header + 16 + _u32(w, header + 12)
    if first + MESH_SIZE * count > len(w.blob):
        return []
    return [_u32(w, first + MESH_SIZE * i + MESH_MATERIAL)
            for i in range(count)]


def meshes(w, geometry, label, materials):
    """`[Mesh]` of one atomic; `materials` names each mesh's, positionally."""
    blob = w.blob
    resource = w.offset_of(_u32(w, geometry + native.RESOURCE_ENTRY))
    if resource is None or resource + RESOURCE_LISTS > len(blob):
        return []
    count = _u32(w, geometry + 20)
    kind, = struct.unpack_from(">H", blob, resource + 26)
    if kind not in (2, 3) or blob[resource + 30:resource + 34] != PITCHES \
            or not 0 < count <= 1 << 16:
        return []
    starts = [w.offset_of(p)
              for p in struct.unpack_from(">4I", blob, resource + 48)]
    if any(at is None or at + pitch * count > len(blob)
           for at, pitch in zip(starts, PITCHES)):
        return []
    arrays = {
        gxworld.POSITION: _floats(blob, starts[0], count, 3),
        gxworld.NORMAL: _floats(blob, starts[1], count, 3),
        gxworld.COLOR: [tuple(blob[at:at + 4]) for at in
                        range(starts[2], starts[2] + 4 * count, 4)],
        gxworld.UV: _floats(blob, starts[3], count, 2)}
    code, size = ("B", 1) if kind == 2 else ("H", 2)
    out = []
    for i, name in enumerate(materials):
        length, pointer = struct.unpack_from(">2I", blob,
                                             resource + RESOURCE_LISTS + 8 * i)
        at = w.offset_of(pointer)
        if at is None or at + length > len(blob):
            continue
        found = gxworld.walk(blob, at, length, 4 * size)
        if not found or any(
                n and max(struct.unpack_from(">%d%s" % (4 * n, code), blob, s))
                >= count for _op, n, s in found):
            continue
        out.append(gxworld.assemble(
            blob, found, gxworld.SLOTS_LIT, arrays, "%s.%d" % (label, i),
            [name] if name else [], code=code))
    return out


def _u32(w, at):
    return struct.unpack_from(">I", w.blob, at)[0] \
        if 0 <= at <= len(w.blob) - 4 else 0


def _floats(blob, at, count, width):
    flat = struct.unpack_from(">%df" % (count * width), blob, at)
    return [flat[i:i + width] for i in range(0, count * width, width)]
