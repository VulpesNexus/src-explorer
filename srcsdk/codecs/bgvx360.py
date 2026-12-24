"""Read-only Revenge Xbox 360 vehicle object table; GPU payload stays opaque.

Independent raw census: 938 compressed files / 32368 objects / 113442
meshes, all tiling as 112-byte object + 124-byte mesh. Count and glass
index are bytes +102/+103; the mesh-array pointer at +0 is object-relative.
This exposes semantic slots without passing Xbox 360 descriptors through PS2.
"""
import struct

OBJECT_SIZE = 112
MESH_SIZE = 124


def object_records(model):
    """Return records for every occupied LOD slot, or None on any boundary failure.

    Render declarations, flags and shader streams remain raw. This function
    claims object roles/counts/glass identity, not decoded geometry or writing.
    """
    if model.endian != '>' or model.version != 0x25:
        return None
    b = model.payload
    result = []
    try:
        for level, base in enumerate(model.lod_offsets):
            if not base:
                continue
            if base + 48 > len(b):
                return None
            slots = struct.unpack_from('>12I', b, base)
            occupied = sorted(set(base + s for s in slots if s))
            if not occupied or occupied[0] != base + 48:
                return None
            counts = {}
            for offset in occupied:
                if offset + OBJECT_SIZE > len(b):
                    return None
                pointer = struct.unpack_from('>I', b, offset)[0]
                count, glass = struct.unpack_from('>Bb', b, offset + 102)
                if pointer != OBJECT_SIZE or not 1 <= count <= 64 or not -1 <= glass < count:
                    return None
                if offset + pointer + MESH_SIZE * count > len(b):
                    return None
                counts[offset] = count
            if any(a + OBJECT_SIZE + MESH_SIZE * counts[a] != c
                   for a, c in zip(occupied, occupied[1:])):
                return None
            for ordinal, relative in enumerate(slots):
                if not relative:
                    continue
                offset = base + relative
                role = 'body' if ordinal == 0 else ('bodypart' if ordinal <= 8 else 'wheel')
                slot = 0 if ordinal == 0 else (ordinal - 1 if ordinal <= 8 else ordinal - 9)
                count, glass = struct.unpack_from('>Bb', b, offset + 102)
                result.append({'lod': level, 'slot_ordinal': ordinal,
                               'role': role, 'slot': slot, 'offset': offset,
                               'mesh_count': count, 'glass_mesh_index': glass,
                               'mesh_array_offset': offset + OBJECT_SIZE,
                               'object_size': OBJECT_SIZE, 'mesh_size': MESH_SIZE,
                               'render_encoding': 'x360-opaque',
                               'source': 'record-relative slots; exact object/mesh tiling'})
    except struct.error:
        return None
    return result or None
