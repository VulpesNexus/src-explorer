"""
srcsdk.model.gcmesh — GameCube render data to a `mesh.Mesh`.

The third sibling of `ps2mesh` and `xboxmesh`, and the clearest illustration of
why they are siblings rather than branches. One concept — *a drawable surface*
-- serialized three ways by three consoles:

    PS2       a recorded DMA chain the VU walks, positions inline
    Xbox      a vertex buffer plus a u16 index buffer, attributes interleaved
    GameCube  a GX display list plus separate indexed attribute arrays

Nothing above the codec layer should know which of those a file used. That is
the whole point of building three modules with one output type.

The GameCube layout, measured
-----------------------------
A render object names a display list, and the car names the attribute arrays the
list indexes into:

    display list   opcode 0x98 = GX_DRAW_TRIANGLE_STRIP, then a big-endian u16
                   vertex count, then `count` vertices of **6 bytes**:
                   three u16 indices — position, normal, texcoord

    positions      s16 triples, **1/4096** — the same 12.4 fixed point the PS2
                   cars use for their texture coordinates, which is an engine
                   convention rather than a console one
    normals        s8 triples (3 bytes per entry, measured)
    texcoords      the third array

Three independent oracles agree on all 44 GameCube car files:

    the display list consumes the record's declared `size` exactly       44/44
    the walked vertex count equals the record's own count field          44/44
    s16/4096 positions land inside the car's declared bounding box       44/44

Totaling 24,332 strips and 207,361 vertices.

What is not decoded
-------------------
The normal and texcoord arrays are located and their strides measured; their
*encoding* is not established, so they are not emitted. A normal the SDK
invented would be exported, measured and believed.

Stdlib-only.
"""
import struct

#: `GX_DRAW_TRIANGLE_STRIP`. The only primitive opcode Burnout 2's GameCube car
#: lists use — 24,332 strips across 44 files and no other draw opcode appears.
GX_DRAW_TRIANGLE_STRIP = 0x98

#: A NOP, used to pad a list to its declared length. Skipped, not walked.
GX_NOP = 0x00

#: Bytes per vertex in the display list: three u16 attribute indices.
#: Established by exact consumption — at 6 the list ends precisely on the
#: record's declared size on every object of every file, and at no other width.
INDEX_STRIDE = 6
#: Bytes of each index, position, normal, texcoord. Every `.rcx` list uses two
#: bytes for each; a `.TRA` table says otherwise where an array is short
#: enough for one (`index_widths`).
INDEX_WIDTHS = (2, 2, 2)


def index_widths(descriptor):
    """The three index widths out of a table's vertex descriptor (+60).

    Bits 8, 9, and 12 say that the position, normal, and texcoord index is one
    byte. **Decoded 2026-12-23** from the 393 lists of a Burnout 2 GameCube
    `.TRA`: under this rule every one ends on its declared size with its
    declared vertex count, and under any fixed width 267 do not.
    """
    return tuple(1 if descriptor >> bit & 1 else 2 for bit in (8, 9, 12))


def fraction_scales(descriptor):
    """`(position, texcoord)` divisors: the descriptor's top two bytes are the
    fraction bits of each. A `.TRA` stores its positions in 7.9 where every
    `.rcx` uses 4.12, and read at 1/4096 its vehicles are an eighth of the
    size of their own bounding boxes."""
    return float(1 << (descriptor >> 24)), float(1 << (descriptor >> 16 & 0xFF))

#: Position entries are s16 triples in 12.4 fixed point. `4096.0` is the same
#: divisor `ps2mesh` applies to the car's texture coordinates: a shared engine
#: convention, not a GameCube one.
POSITION_SCALE = 4096.0
POSITION_STRIDE = 6

#: Normals are s8 triples. `1/64` is measured, not assumed: over 300 entries the
#: magnitudes cluster at **63.3, range 62.5-64.0**, which is what a normalized
#: s8 vector looks like at that divisor and at no other.
NORMAL_STRIDE = 3
NORMAL_SCALE = 64.0

#: Texture coordinates are s16 pairs. `1/1024` established by **cross-platform
#: agreement**: at that divisor GameCube's `COUPECS` spans `u 0.000..1.000,
#: v -1.000..0.002` against Xbox's `u 0.000..1.000, v -1.000..-0.000` for the
#: same car — a span mismatch of 0.000 and 0.002, where every neighboring
#: power of two is out by 0.5 or more.
TEXCOORD_STRIDE = 4
TEXCOORD_SCALE = 1024.0

#: Index slots within a display-list vertex, in order. Each slot's global
#: maximum is **exactly its array's count minus one** — 1204/1205, 1903/1904,
#: 818/819 — so the mapping is one-to-one and every array entry is referenced.
SLOT_POSITION = 0
SLOT_NORMAL = 1
SLOT_TEXCOORD = 2


def positions(blob, offset, count, endian=">", scale=POSITION_SCALE):
    """The position array as floats. Never raises on a short buffer."""
    out = []
    for i in range(count):
        at = offset + i * POSITION_STRIDE
        if at + POSITION_STRIDE > len(blob):
            break
        x, y, z = struct.unpack_from(endian + "3h", blob, at)
        out.append((x / scale, y / scale, z / scale))
    return out


def normals(blob, offset, count, endian=">"):
    """The normal array as unit-ish float triples."""
    out = []
    for i in range(count):
        at = offset + i * NORMAL_STRIDE
        if at + NORMAL_STRIDE > len(blob):
            break
        x, y, z = struct.unpack_from(endian + "3b", blob, at)
        out.append((x / NORMAL_SCALE, y / NORMAL_SCALE, z / NORMAL_SCALE))
    return out


def texcoords(blob, offset, count, endian=">", scale=TEXCOORD_SCALE):
    """The texture-coordinate array.

    Passed through exactly as stored, **including the negated V** — Xbox spans
    `v -1.000..0.000` for the same car, so the sign is the engine's convention
    and not a GameCube artifact. Any flip belongs to the consumer that knows
    which convention it wants.
    """
    out = []
    for i in range(count):
        at = offset + i * TEXCOORD_STRIDE
        if at + TEXCOORD_STRIDE > len(blob):
            break
        u, v = struct.unpack_from(endian + "2h", blob, at)
        out.append((u / scale, v / scale))
    return out


def walk(blob, offset, size, endian=">", widths=INDEX_WIDTHS):
    """A display list → `[[(position, normal, texcoord) index]]` per strip.

    Returns `(strips, consumed)`. `consumed` is what a caller checks against the
    record's declared size: the list is self-delimiting and must end exactly, so
    a mismatch means the walk is wrong rather than the data being odd. That
    equality is one of the three oracles this layout rests on.
    """
    vertex = struct.Struct(endian + "".join("B" if w == 1 else "H"
                                            for w in widths))
    strips = []
    p, end = offset, min(offset + size, len(blob))
    while p < end:
        op = blob[p]
        if op == GX_NOP:
            p += 1
            continue
        if op != GX_DRAW_TRIANGLE_STRIP:
            break
        if p + 3 > end:
            break
        n, = struct.unpack_from(endian + "H", blob, p + 1)
        p += 3
        if p + n * vertex.size > end:
            break
        strips.append([vertex.unpack_from(blob, p + i * vertex.size)
                       for i in range(n)])
        p += n * vertex.size
    return strips, p - offset


def strip_triangles(strip):
    """One strip → `[(i, j, k)]` of *positions within the strip*, winding
    alternating, degenerates dropped.

    Works on strip positions rather than file indices because a GameCube vertex
    has three independent indices; "the same vertex" means the same *triple*,
    which only the caller can resolve.
    """
    out = []
    for i in range(len(strip) - 2):
        a, b, c = strip[i], strip[i + 1], strip[i + 2]
        if a == b or b == c or a == c:
            continue
        out.append((i, i + 2, i + 1) if (i & 1) else (i, i + 1, i + 2))
    return out


def build_mesh(blob, list_offset, list_size, arrays, endian=">", name="mesh",
               materials=(), widths=INDEX_WIDTHS,
               scales=(POSITION_SCALE, TEXCOORD_SCALE)):
    """One GameCube render object → a `mesh.Mesh`.

    `arrays` is `{slot: (offset, count)}` for `SLOT_POSITION`, `SLOT_NORMAL` and
    `SLOT_TEXCOORD`; a slot the caller did not supply is simply not emitted.

    **The vertex list is de-indexed, and that is a reversal worth stating.** An
    earlier version carried the whole position array verbatim so that file
    indices stayed meaningful. That cannot express normals or texture
    coordinates: GameCube gives each vertex *three independent* indices, so a
    position may appear with several different normals, and a parallel-array
    `Mesh` has one slot per vertex. Each distinct `(position, normal,
    texcoord)` triple therefore becomes one semantic vertex.

    The file's index space is a **serialization** detail; `Mesh` is the semantic
    view, and the raw bytes are still carried by the codec's span ledger for
    anything that needs to rebuild them. Renumbering here loses nothing that was
    not recoverable, and refusing to renumber would have cost every normal and
    every UV on the platform.
    """
    from . import mesh as mesh_mod

    strips, _consumed = walk(blob, list_offset, list_size, endian, widths)
    pos = normal = uv = ()
    if SLOT_POSITION in arrays:
        pos = positions(blob, *arrays[SLOT_POSITION], endian=endian,
                        scale=scales[0])
    if SLOT_NORMAL in arrays:
        normal = normals(blob, *arrays[SLOT_NORMAL], endian=endian)
    if SLOT_TEXCOORD in arrays:
        uv = texcoords(blob, *arrays[SLOT_TEXCOORD], endian=endian,
                       scale=scales[1])

    keys, faces = _keys_and_faces(strips, len(pos))
    verts = [pos[pi] for pi, _ni, _ti in keys]
    norms = [normal[ni] if ni < len(normal) else (0.0,) * 3 for _pi, ni, _ti in keys]
    uvs = [uv[ti] if ti < len(uv) else (0.0, 0.0) for _pi, _ni, ti in keys]
    tris = [mesh_mod.Triangle(a, b, c, 0 if materials else None) for a, b, c in faces]
    return mesh_mod.Mesh(name=name, vertices=verts, triangles=tris,
                         normals=norms if normal else [],
                         uvs=[uvs] if uv else [],
                         materials=list(materials))


def _keys_and_faces(strips, position_count):
    """`(keys, faces)`: each semantic vertex's `(position, normal, texcoord)`
    index triple in first-use order, and each triangle as three positions into
    `keys`. A corner whose position index is past the array ends its triangle
    (the corners before it in that triangle still became vertices); that is
    `build_mesh`'s historical order and writers address arrays through it."""
    keys, faces, seen = [], [], {}
    for strip in strips:
        for (i, j, k) in strip_triangles(strip):
            corner = []
            for s in (i, j, k):
                key = strip[s]
                at = seen.get(key)
                if at is None:
                    if key[0] >= position_count:
                        break
                    at = len(keys)
                    seen[key] = at
                    keys.append(key)
                corner.append(at)
            if len(corner) == 3:
                faces.append(tuple(corner))
    return keys, faces


def vertex_keys(blob, list_offset, list_size, arrays, endian=">"):
    """The index triple behind every vertex `build_mesh` returns, in its order."""
    strips, _consumed = walk(blob, list_offset, list_size, endian)
    count = len(positions(blob, *arrays[SLOT_POSITION], endian=endian)) if SLOT_POSITION in arrays else 0
    return _keys_and_faces(strips, count)


def list_is_exact(blob, offset, size, endian=">"):
    """Does the display list end precisely on its declared size?

    The primary oracle for this layout, and the check `codecs.rcx` applies
    before it believes a decode: a list that over- or under-runs has been walked
    with the wrong vertex stride, and drawing it would produce confident
    nonsense.
    """
    if not size or offset + size > len(blob):
        return False
    _strips, consumed = walk(blob, offset, size, endian)
    return consumed == size


def walked_vertex_count(blob, offset, size, endian=">"):
    """Total vertices across the list's strips — the second oracle, checked
    against the record's own count field."""
    strips, _consumed = walk(blob, offset, size, endian)
    return sum(len(s) for s in strips)
