"""
srcsdk.model.gen2x360unit — the Xbox 360 render payload of a Generation 2
streaming unit (`STREAMED.DAT`, Burnout Revenge on Xbox 360; big-endian).

The container is the one `model.gen2track` reads on every platform. On Xbox
360 a unit carries one Xenos vertex buffer and, per mesh record, an inline
`D3DIndexBuffer` naming a 16-bit index list. This module reads that and
**builds `model.mesh.Mesh` objects only**; scene assembly stays in
`codecs.gen2streamed`.

What the unit states, measured 2026-10-23 on Revenge `AS/K1_V1` and then over
the population (`tests.test_gen2platforms`; labels per claim):

    +80   D3DVertexBuffer, inline: Common 0x00010001 (vertex buffer, one
          reference), 0, 0xFFFF, an identifier
    +96   vertex buffer size in bytes, low two bits a type tag (2)
    +100  vertex buffer, relative to +80
    +104  u16 vertex count (size / 28 on the unit measured: 3,641 x 28 =
          101,948 = +96 & ~3)
    +108  mpaMeshes, relative to +80 (the PS2 "this + 80" rule)
    +112  u16 mnNumMeshes
    +128  CB4StreamedTrackPVS on a high-detail unit (head +32 from PS2's;
          man16MaterialIndices at head+20 reads 0, 1, 2, ...) — *observed*

    CB4TrackMesh, 176 bytes:
    +0    eight box corners, float4 each (big-endian)
    +128  D3DIndexBuffer: Common 0x00020001, 0, 0xFFFF, identifier,
    +144  the index list's size in bytes, +148 the list, relative to this record,
    +152  u16 **primitive** count, +156 D3DPRIMITIVETYPE (6 = TRIANGLESTRIP),
    +160  0xFFFFFFFF

**+152 counts primitives, not indices** (corrected 2026-12-23): the two fields
agree as `size == 2 x (count + 2)` for a strip and `2 x 2 x count` for a line
list, on every record of the population `tests.test_gen2staticnative` names.
Read as an index count it dropped the last two triangles of every strip and the
second half of every line list, and left a two-triangle strip empty.
*Superseded line, kept:* "+152 u16 index count".

    vertex, 28 bytes: FLOAT3 position, DEC3N normal (10:10:10 signed),
    FLOAT2 UV, D3DCOLOR (A, R, G, B in memory) — position by the box oracle,
    normal by unit length, and all four *decoded* from the vertex declaration
    of the world's shaders (2026-12-24, `.rdata` 0x8201B75C of the prototype).

The vertex buffer begins where the mesh array ends and the index lists begin
where the vertex buffer ends, on the unit measured; neither adjacency is
assumed — every address is read from its field.
"""
import collections
import struct

from . import gen2track
from . import mesh as mesh_mod

RENDER_OBJECT = 80
VB_COMMON = 0x00010001
VB_SIZE = 96
VB_DATA = 100
VB_COUNT = 104
MESH_ARRAY = 108
MESH_COUNT = 112
PVS_SHIFT = 32

MESH_RECORD = 176
IB_COMMON = 0x00020001
MESH_IB = 128
MESH_INDEX_BYTES = 144
MESH_INDICES = 148
MESH_PRIMITIVE_COUNT = 152
MESH_PRIMITIVE = 156

VERTEX_STRIDE = 28
OFF_POSITION = 0
OFF_NORMAL = 12
OFF_UV = 16
OFF_COLOUR = 24

#: The color's unity, *decoded* 2026-12-24: each of nine vertex shaders of the world
#: writes the color, 0 to 1, added to itself, and the pixel shader multiplies
#: the picture by it, in the prototype and all six retail programs
#: (*REVENGE_X360_RETAIL_RULES.md*). The bytes are not the PS2 ones, for the
#: world was lit again for Xbox 360, but they span the same range (Revenge
#: `AS/K1_V1`, 15,995 vertices joined by position: median ratio 0.83).
COLOR_UNITY = 128.0

LINELIST = 2
TRIANGLESTRIP = 6
TRIANGLELIST = 4

#: Indices a run of `n` primitives takes, by D3DPRIMITIVETYPE.
INDICES_FOR = {TRIANGLESTRIP: lambda n: n + 2, TRIANGLELIST: lambda n: 3 * n,
               LINELIST: lambda n: 2 * n}

#: `count` is the number of indices, from the list's own byte size.
X360Mesh = collections.namedtuple(
    "X360Mesh", "index record primitive count indices box")


def _u32(blob, off):
    return struct.unpack_from(">I", blob, off)[0]


def _u16(blob, off):
    return struct.unpack_from(">H", blob, off)[0]


def unpack_normal(word):
    """DEC3N: three signed 10-bit fields, x lowest, over 511."""
    out = []
    for shift in (0, 10, 20):
        v = (word >> shift) & 0x3FF
        if v >= 0x200:
            v -= 0x400
        out.append(v / 511.0)
    return tuple(out)


def is_x360_unit(unit):
    """An inline vertex-buffer resource at +80 and index-buffer resources
    on every mesh record. False for a unit with no records."""
    b = unit.blob
    if not unit.be or len(b) < 128:
        return False
    if _u32(b, RENDER_OBJECT) != VB_COMMON:
        return False
    n = _u16(b, MESH_COUNT)
    base = RENDER_OBJECT + _u32(b, MESH_ARRAY)
    if not 0 < n < 4096 or base + MESH_RECORD * n > len(b):
        return False
    return all(_u32(b, base + MESH_RECORD * i + MESH_IB) == IB_COMMON
               for i in range(n))


def vertex_base(unit):
    return RENDER_OBJECT + _u32(unit.blob, VB_DATA)


def vertex_count(unit):
    return _u16(unit.blob, VB_COUNT)


def vertex_bytes(unit):
    return _u32(unit.blob, VB_SIZE) & ~3


def mesh_array(unit):
    return RENDER_OBJECT + _u32(unit.blob, MESH_ARRAY)


def meshes(unit):
    b = unit.blob
    base = mesh_array(unit)
    out = []
    for i in range(_u16(b, MESH_COUNT)):
        rec = base + MESH_RECORD * i
        if rec + MESH_RECORD > len(b):
            break
        corners = [struct.unpack_from(">3f", b, rec + 16 * k) for k in range(8)]
        box = (tuple(min(c[j] for c in corners) for j in range(3)),
               tuple(max(c[j] for c in corners) for j in range(3)))
        out.append(X360Mesh(i, rec, _u32(b, rec + MESH_PRIMITIVE),
                            _u32(b, rec + MESH_INDEX_BYTES) // 2,
                            rec + _u32(b, rec + MESH_INDICES), box))
    return out


def counts_agree(unit, m):
    """Does the primitive count at +152 ask for exactly the listed indices?"""
    want = INDICES_FOR.get(m.primitive)
    n = _u16(unit.blob, m.record + MESH_PRIMITIVE_COUNT)
    return want is not None and m.count == want(n)


def indices(unit, m):
    b = unit.blob
    n = min(m.count, max(0, (len(b) - m.indices) // 2))
    return struct.unpack_from(">%dH" % n, b, m.indices) if n > 0 else ()


def _strip(idx, n):
    out = []
    for i in range(len(idx) - 2):
        a, b, c = idx[i], idx[i + 1], idx[i + 2]
        if a == b or b == c or a == c or max(a, b, c) >= n:
            continue
        out.append((a, c, b) if i & 1 else (a, b, c))
    return out


def vertices(blob, base, order):
    """`(positions, normals, uvs, colors)` of the elements `order` names."""
    verts, norms, uvs, cols = [], [], [], []
    for v in order:
        at = base + VERTEX_STRIDE * v
        if at + VERTEX_STRIDE > len(blob):
            break
        verts.append(struct.unpack_from(">3f", blob, at + OFF_POSITION))
        norms.append(unpack_normal(_u32(blob, at + OFF_NORMAL)))
        uvs.append(struct.unpack_from(">2f", blob, at + OFF_UV))
        a_, r_, g_, b_ = blob[at + OFF_COLOUR:at + OFF_COLOUR + 4]
        cols.append((r_, g_, b_, a_))
    return verts, norms, uvs, cols


def build(unit, m, name=None):
    """One record as a `mesh.Mesh`, carrying only the vertices it uses."""
    b = unit.blob
    vb = vertex_base(unit)
    total = vertex_count(unit)
    idx = indices(unit, m)
    remap, order = {}, []
    for v in idx:
        if v < total and v not in remap:
            remap[v] = len(order)
            order.append(v)
    verts, norms, uvs, cols = vertices(b, vb, order)
    n = len(verts)
    local = [remap.get(v, n) for v in idx]
    tris, segs = [], []
    if m.primitive == LINELIST:
        segs = [(local[k], local[k + 1]) for k in range(0, len(local) - 1, 2)
                if max(local[k], local[k + 1]) < n]
    elif m.primitive == TRIANGLELIST:
        tris = [mesh_mod.Triangle(local[k], local[k + 1], local[k + 2], 0)
                for k in range(0, len(local) - 2, 3)
                if max(local[k:k + 3]) < n]
    else:
        tris = [mesh_mod.Triangle(a, bb, c, 0) for a, bb, c in _strip(local, n)]
    return mesh_mod.Mesh(
        name=name or "unit%d/mesh%d" % (unit.index, m.index),
        vertices=verts, triangles=tris, segments=segs, normals=norms,
        uvs=[uvs] if uvs else [], colors=cols, color_unity=COLOR_UNITY,
        materials=[])


def outside_box(unit, m, built=None):
    g = built if built is not None else build(unit, m)
    return gen2track.count_outside(g.vertices, m.box,
                                   gen2track.TrackMesh.BOX_TOLERANCE,
                                   gen2track.TrackMesh.BOX_FLOAT_STEPS)


# ---- the PVS ----------------------------------------------------------------
class _ShiftedUnit(object):
    """`gen2track`'s PVS readers, pointed 32 bytes later (big-endian)."""

    __slots__ = ("blob", "be", "index", "n_meshes", "mesh_array")

    def __init__(self, unit):
        self.blob = unit.blob[PVS_SHIFT:]
        self.be = True
        self.index = unit.index
        self.n_meshes = _u16(unit.blob, MESH_COUNT)
        self.mesh_array = mesh_array(unit) - PVS_SHIFT


#: The PVS past the +128 head is **material-major**, the Dominator shape
#: (`gen2track.PVS_LAYOUTS[4352]`: visible count at +0, `mabIsDrawn[17]`,
#: `man8UnitOffset[17]` right after it, then one 48-byte entry per visible
#: material), with the two arrays and the list further out: drawn +269,
#: offsets +286, list +304 against Dominator PS2's +195/+212/+240. Found by
#: brute force over drawn +262..+275 and every list start and stride after
#: it on 16 high-detail units of two files: (269, 286, 304, 48) and
#: (268, 286, 304, 48) cover 16 of 16 and nothing else covers more than 12;
#: 269 is taken because it keeps Dominator's `offsets == drawn + 17` and the
#: self entry (`man8UnitOffset` 0) then sits first in the offsets, drawn.
#: *Solved*, no witness; population in `tests.test_gen2platforms`.
KNOWN_LAYOUTS = {
    "material-major/drawn+269": (gen2track.MATERIAL_MAJOR,
                                 (0, 269, 286, 304, 48, 0), True),
}


PVS_SLOTS = 120


class _PVS(gen2track.UnitPVS):
    """The Xbox 360 set, whose two offsets do not mean the PS2 ones.

    PS2 orders them after-vehicles <= transparent <= visible. Here the byte
    after the count is where the alpha-tested slots start and the next one is
    where the blended slots start, so the first is the smaller on every unit
    (*observed* on Revenge `AS/K1_V1`: 56 and 63 of 75 slots; the 56 before are
    opaque, the last 12 all blend). One boundary therefore stands for both of
    the passes after the opaque one.

    **It has 120 slots, not 83** (corrected 2026-12-23): the 48-byte entries
    from +304 end 48 bytes before the mesh array at 120 of them, and the
    material indices then end before the drawn flags. With the PS2 length,
    every unit that sees more than 83 materials was refused, and two thirds of
    the retail units drew without any.
    """

    __slots__ = ()
    slots = PVS_SLOTS

    @property
    def transparent_offset(self):
        return self._blob[gen2track.PVS_AT + 2]

    @property
    def stop_to_draw_vehicles(self):
        return self._blob[gen2track.PVS_AT + 2]


def pvs(unit, layout):
    if layout is None or layout not in KNOWN_LAYOUTS:
        return None
    order, geometry, declared = KNOWN_LAYOUTS[layout]
    return _PVS(_ShiftedUnit(unit), order, geometry, declared=declared)


def covers(unit, layout):
    p = pvs(unit, layout)
    if p is None or not p.usable:
        return False
    own = [e for e, off in p.entries() if off == 0]
    if len(own) != 1:
        return False
    named = set(p.meshes(own[0]).values())
    return bool(named) and named == set(range(_u16(unit.blob, MESH_COUNT)))


def vote_pvs_layout(units, sample=gen2track.PVS_VOTE_SAMPLE):
    if not KNOWN_LAYOUTS:
        return None
    votes = dict((k, 0) for k in KNOWN_LAYOUTS)
    for u in units[:sample]:
        for k in KNOWN_LAYOUTS:
            if covers(u, k):
                votes[k] += 1
    ranked = sorted(votes.items(), key=lambda kv: -kv[1])
    if ranked[0][1] >= gen2track.votes_needed(units) and (
            len(ranked) == 1 or ranked[0][1] > ranked[1][1]):
        return ranked[0][0]
    return None


def mesh_slots(unit, layout):
    p = pvs(unit, layout)
    if p is None or not p.usable:
        return {}
    own = [e for e, off in p.entries() if off == 0]
    if not own:
        return {}
    mats = p.materials()
    out = {}
    for slot, mesh_index in p.meshes(own[0]).items():
        if slot < len(mats):
            out[mesh_index] = (mats[slot], p.pass_of(slot))
    return out
