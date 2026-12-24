"""
srcsdk.model.gen2xboxunit — the Xbox render payload of a Generation 2
streaming unit (`STREAMED.DAT`, Burnout 3 and Revenge on Xbox).

`model.gen2track` reads the container on every platform — the units tile, the
seek table pairs them, `mnOriginalHullID` names the hull — and decodes the PS2
render payload, which is a recorded DMA chain behind each `CB4TrackMesh`. On
Xbox the same unit carries an NV2A vertex buffer and a 16-bit index list
instead, and nothing in `gen2track` decodes it (0 of every Xbox mesh record
resolves to a DMA chunk; `StreamedFile.carries_dma_payload` is False). This
module reads it and **builds `model.mesh.Mesh` objects only**; placement,
materials and scene assembly stay in `codecs.gen2streamed`.

What the unit states, measured 2026-10-23 (labels per claim):

    +80   D3DVertexBuffer, inline     Common 0x00000001 (one reference, type
                                      0 = vertex buffer), Data, Lock 0
          +84  Data     the vertex buffer, relative to +80   *observed*
    +92   mpaMeshes     relative to +80 — the PS2 "this + 80" fix-up rule
                        (`gen2track.MESH_ARRAY_PREFIX`), one field later
    +96   mnNumMeshes   u32
    +112  CB4StreamedTrackPVS on a high-detail unit: the PS2 PVS, **16 bytes
          later** because the Xbox unit header is 16 bytes longer (the PS2
          `+96` PVS head, man16MaterialIndices at PVS+20, and the 169-byte
          entries all reappear, shifted; *observed* on Burnout 3)

    CB4TrackMesh, 144 bytes:
    +0    eight box corners, float4 each (the mesh's own bounding volume)
    +128  D3DPRIMITIVETYPE    6 = TRIANGLESTRIP, 2 = LINELIST (Xbox numbering)
    +132  index count
    +136  index list, relative to this record (the same record-relative rule
          as the PS2 `mpRenderDataFirst`)
    +140  s8 chain index (-1: no chained mesh), then FF FF FF at +141..+143

**+140 is a chain index, not a sentinel word** (2026-10-24). HeartWorthBreaking's
format digest (register S56, A 5.3) reads it as an `s8` chain index, the Xbox
form of the PS2 `CB4TrackMesh.mnChainedMesh`, followed by three FF bytes; its
host-chain insertion recipe writes a record index there. *Observed* on every
held Xbox `STREAMED.DAT` (a read-only census of every record; one file's
records re-checked by `tests.test_xboxstreamed`): +140 = -1 and
+141..+143 = FF FF FF on **all 402,411** Burnout 3 retail records (high and LOD
units; 77,219 of them the NTSC-U high-detail records), all 268,623 Revenge
retail records, and every prototype and demo record. So `is_xbox_unit` tests
the three FF bytes only, and a unit edited by that recipe is still recognized;
`chain_index` reads the byte. *Superseded line, kept:* ``+140  0xFFFFFFFF``,
and `is_xbox_unit` compared the whole word with 0xFFFFFFFF.

The vertex element is 28 bytes — FLOAT3 position, NORMPACKED3 normal, D3DCOLOR,
FLOAT2 UV (the order is measured below, not taken from Burnout 2's `world28`,
whose UV comes before the color). Each mesh's indices address the unit's one
vertex buffer directly.

**The oracle is the record's own box, as on PS2.** Every vertex a mesh's
indices reach must lie inside the eight corners its record states;
`outside_box` counts the ones that do not, and the population result is in
`tests.test_gen2platforms`. Community witness, read and not copied:
`burnout3-main/docs/formats/streamed-dat.md` (S22b) documents the 0x90-byte
object, the 28-byte vertex and "vertex buffer = waypoint offset + 0x50"; this
reader reaches the same numbers from the fix-up rule and the box.
"""
import collections
import struct

from . import gen2track
from . import mesh as mesh_mod
from . import xboxmesh

RENDER_OBJECT = 80
VB_COMMON = 0x00000001
VB_DATA = 84
VB_LOCK = 88
MESH_ARRAY = 92
MESH_COUNT = 96
PVS_SHIFT = 16

MESH_RECORD = 144
MESH_BOX = 0
MESH_PRIMITIVE = 128
MESH_INDEX_COUNT = 132
MESH_INDICES = 136
#: `s8` chain index (`mnChainedMesh`'s Xbox form; -1 = none), then the three
#: FF bytes that are the record's real sentinel. See the module docstring.
MESH_CHAIN = 140
MESH_SENTINEL = 141
MESH_SENTINEL_BYTES = b"\xff\xff\xff"
NO_CHAIN = -1

#: **Burnout 3 Xbox's high-detail unit, by its own layout**: the mesh array
#: begins at +0xC90 (`RENDER_OBJECT` + 0xC40, the 0xC40-byte
#: `CB4StreamedTrackHighData` the Xbox header carries) and the vertex buffer
#: begins where the records end. Carried over from `model.xboxstreamed`
#: (lane b3, 2026-10-11), which identified the high units this way. *Observed*
#: on Burnout 3 Xbox NTSC-U: 2,838 units over 36 non-empty tracks, every one
#: covered by its own PVS self entry (`covers`), 77,219 records.
#:
#: **Not Burnout 3's alone** (2026-10-24): the five held Revenge Xbox demos
#: (v50, the +195 PVS) put their high-detail array here too, 480 units, every
#: one covered by its own self entry. *Superseded line, kept:* "Revenge Xbox
#: has another high-data size, so this answers False there" — true of the
#: Revenge retail builds only (`HIGH_MESH_ARRAYS`).
B3_HIGH_MESH_ARRAY = 0xC90

#: **Every held Xbox high-detail mesh-array offset**: `RENDER_OBJECT` +
#: `sizeof(CB4StreamedTrackHighData)` on Xbox, with the vertex buffer
#: beginning where the records end. *Observed* 2026-10-24 over every held
#: Burnout 3 and Revenge Xbox `STREAMED.DAT` (15 builds; retail, prototype,
#: demo): exactly one unit of every hull pair satisfies it, and every unit
#: that does is covered by its own PVS self entry under its file's layout —
#:
#:     0xC90   Burnout 3 (7 builds) and the Revenge demos (5)   +186 / +195
#:     0xCA0   Revenge retail (3 builds), 1,648 units           +208
#:
#: A LOD unit's array follows its variable collision payload; no LOD unit of
#: the 15 builds lands on either value with its vertex buffer right after
#: its records. This is the high-detail identity on Xbox, and
#: `model.gen2track.StreamedFile` asks it, because the PS2 identity
#: (`high_base`) does not exist here and the size fallback it otherwise uses
#: chose the wrong unit of 355 of 2,838 Burnout 3 Xbox NTSC-U hulls.
HIGH_MESH_ARRAYS = (B3_HIGH_MESH_ARRAY, 0xCA0)

VERTEX_STRIDE = 28
OFF_POSITION = 0
OFF_NORMAL = 12
OFF_COLOR = 16
OFF_UV = 20

#: **The vertex color's unity is 128, as on PS2.** *Observed* 2026-12-23 by
#: joining both platforms' vertices by position on two tracks: the RGB bytes
#: are the same bytes (Burnout 3 `AS/C1_V1` 31,833 joined vertices, Revenge
#: `AS/K1_V1` 17,031; median ratio 1.0 on every channel). The alpha byte is
#: not the PS2 one and is not an opacity on either platform.
COLOR_UNITY = 128.0

TRIANGLESTRIP = 6
LINELIST = 2
PRIMITIVES = {TRIANGLESTRIP: "triangle strip", LINELIST: "line list"}

#: How far outside its box a vertex may sit before it counts — the PS2
#: reader's measured tolerance (`gen2track.TrackMesh.BOX_TOLERANCE`), reused
#: rather than restated.
BOX_TOLERANCE = gen2track.TrackMesh.BOX_TOLERANCE

XboxMesh = collections.namedtuple(
    "XboxMesh", "index record primitive count indices box")


def _u32(blob, off):
    return struct.unpack_from("<I", blob, off)[0]


def is_xbox_unit(unit):
    """Does this unit open its render object with an inline vertex buffer?

    The D3D resource word, a zero lock, and a mesh array whose every record
    ends in the FF FF FF sentinel at +141..+143. A PS2 unit has
    `n16NumMeshes` and a pointer at +80/+84 and fails the first test; a unit
    declaring no meshes is not evidence either way and answers False.

    **+140 is not tested**: it is the chain index (`chain_index`), -1 on
    every retail record and a record index after the digest's host-chain
    insertion. *Superseded test, kept:* ``_u32(b, base + MESH_RECORD * i +
    MESH_SENTINEL) == 0xFFFFFFFF`` with ``MESH_SENTINEL = 140``, which refused
    such a unit.
    """
    b = unit.blob
    if unit.be or len(b) < 112:
        return False
    if _u32(b, RENDER_OBJECT) != VB_COMMON or _u32(b, VB_LOCK) != 0:
        return False
    n = _u32(b, MESH_COUNT)
    base = RENDER_OBJECT + _u32(b, MESH_ARRAY)
    if not 0 < n < 4096 or base + MESH_RECORD * n > len(b):
        return False
    return all(b[base + MESH_RECORD * i + MESH_SENTINEL:
                 base + MESH_RECORD * i + MESH_RECORD] == MESH_SENTINEL_BYTES
               for i in range(n))


def chain_index(unit, m):
    """The record's `s8` chain index at +140: -1 (`NO_CHAIN`) or a record."""
    return struct.unpack_from("<b", unit.blob, m.record + MESH_CHAIN)[0]


def is_b3_high_detail(unit):
    """Is this a high-detail unit with the 0xC90 array, by its own layout?

    `B3_HIGH_MESH_ARRAY` states the rule and its population (Burnout 3 and
    the Revenge Xbox demos). Decided from the unit's bytes alone, so a caller
    binding materials does not depend on the file-level role vote. A caller
    that is not Burnout 3 specific asks `is_high_detail`.
    """
    return _high_at(unit, (B3_HIGH_MESH_ARRAY,))


def is_high_detail(unit):
    """Is this an Xbox high-detail unit, by its own layout?

    The mesh array at one of `HIGH_MESH_ARRAYS` and the vertex buffer right
    after its records. Decided from the unit's bytes alone.
    """
    return _high_at(unit, HIGH_MESH_ARRAYS)


def _high_at(unit, arrays):
    if not is_xbox_unit(unit):
        return False
    n = _u32(unit.blob, MESH_COUNT)
    at = mesh_array(unit)
    return at in arrays and vertex_base(unit) == at + MESH_RECORD * n


def vertex_base(unit):
    return RENDER_OBJECT + _u32(unit.blob, VB_DATA)


def mesh_array(unit):
    return RENDER_OBJECT + _u32(unit.blob, MESH_ARRAY)


def meshes(unit):
    """Every `CB4TrackMesh` record of an Xbox unit, in array order.

    Kept on the unit: `vertex_count` asks for the whole list, and `build` asks
    `vertex_count` once per mesh.
    """
    known = getattr(unit, "_xbox_meshes", None)
    if known is None or known[0] is not unit.blob:
        known = (unit.blob, _read_meshes(unit))
        try:
            unit._xbox_meshes = known
        except AttributeError:
            pass
    return known[1]


def _read_meshes(unit):
    b = unit.blob
    base = mesh_array(unit)
    n = _u32(b, MESH_COUNT)
    out = []
    for i in range(n):
        rec = base + MESH_RECORD * i
        if rec + MESH_RECORD > len(b):
            break
        prim, count, rel = struct.unpack_from("<3I", b, rec + MESH_PRIMITIVE)
        corners = [struct.unpack_from("<3f", b, rec + MESH_BOX + 16 * k)
                   for k in range(8)]
        lo = tuple(min(c[j] for c in corners) for j in range(3))
        hi = tuple(max(c[j] for c in corners) for j in range(3))
        out.append(XboxMesh(i, rec, prim, count, rec + rel, (lo, hi)))
    return out


def vertex_count(unit):
    """Elements in the vertex buffer: from its start to the first index list.

    *Derived*, not declared — no field states it. The index lists follow the
    buffer, so the lowest list start bounds it; the result must be a whole
    number of elements, which `whole_elements` reports.
    """
    ms = meshes(unit)
    if not ms:
        return 0
    first = min(m.indices for m in ms)
    return max(0, (first - vertex_base(unit)) // VERTEX_STRIDE)


def whole_elements(unit):
    ms = meshes(unit)
    if not ms:
        return True
    return (min(m.indices for m in ms) - vertex_base(unit)) % VERTEX_STRIDE == 0


def indices(unit, m):
    b = unit.blob
    n = min(m.count, max(0, (len(b) - m.indices) // 2))
    return struct.unpack_from("<%dH" % n, b, m.indices) if n > 0 else ()


def build(unit, m, name=None):
    """One record as a `mesh.Mesh`, carrying only the vertices it uses.

    The unit's buffer is shared by every mesh, so the referenced vertices are
    compacted (first-use order) and the indices renumbered — a scene of one
    mesh per record would otherwise repeat the whole buffer per record.
    """
    b = unit.blob
    vb = vertex_base(unit)
    total = vertex_count(unit)
    idx = indices(unit, m)
    remap, order = {}, []
    for v in idx:
        if v < total and v not in remap:
            remap[v] = len(order)
            order.append(v)
    verts, norms, uvs, cols = [], [], [], []
    for v in order:
        at = vb + VERTEX_STRIDE * v
        verts.append(struct.unpack_from("<3f", b, at + OFF_POSITION))
        norms.append(xboxmesh.unpack_normal(_u32(b, at + OFF_NORMAL)))
        cb, cg, cr, ca = b[at + OFF_COLOR:at + OFF_COLOR + 4]
        cols.append((cr, cg, cb, ca))
        uvs.append(struct.unpack_from("<2f", b, at + OFF_UV))
    local = [remap.get(v, len(order)) for v in idx]
    tris, segs = [], []
    if m.primitive == LINELIST:
        segs = xboxmesh.line_segments(local, len(order))
    else:
        tris = [mesh_mod.Triangle(a, b_, c, 0)
                for (a, b_, c) in xboxmesh.strip_triangles(local, len(order))]
    return mesh_mod.Mesh(
        name=name or "unit%d/mesh%d" % (unit.index, m.index),
        vertices=verts, triangles=tris, segments=segs, normals=norms,
        uvs=[uvs] if uvs else [], colors=cols, color_unity=COLOR_UNITY,
        materials=[])


def outside_box(unit, m, built=None):
    """How many of a mesh's vertices fall outside its record's own box."""
    g = built if built is not None else build(unit, m)
    return gen2track.count_outside(g.vertices, m.box, BOX_TOLERANCE,
                                   gen2track.TrackMesh.BOX_FLOAT_STEPS)


class _ShiftedUnit(object):
    """The PS2 PVS readers, pointed 16 bytes later.

    `gen2track.solve_pvs` and `gen2track.UnitPVS` index `unit.blob` from the
    module constant `PVS_AT`; handing them the blob from +16 makes that +112,
    which is where the Xbox unit keeps the same structure. No PVS logic is
    copied — the duck type is the whole adaptation.
    """

    __slots__ = ("blob", "be", "index", "n_meshes", "mesh_array")

    def __init__(self, unit):
        self.blob = unit.blob[PVS_SHIFT:]
        self.be = False
        self.index = unit.index
        self.n_meshes = _u32(unit.blob, MESH_COUNT)
        self.mesh_array = mesh_array(unit) - PVS_SHIFT


def solve_pvs(unit):
    """`(list offset, stride)` for this unit's PVS, or None (see gen2track)."""
    return gen2track.solve_pvs(_ShiftedUnit(unit))


#: The three PVS shapes the PS2 builds use, by name: Burnout 3's unit-major
#: list at +186 (`gen2track.solve_pvs`, solved), Revenge v50's unit-major list
#: at +195 (`gen2track.PVS_LAYOUTS[3200]`, declared by the symbols), and the
#: material-major core Dominator declares and Revenge v52 shares
#: (`gen2track.PVS_LAYOUTS[4352]`). Each is `(order, geometry, declared)`.
KNOWN_LAYOUTS = {
    "unit-major+186": (gen2track.UNIT_MAJOR, (1, None, None, 186, 169, 3),
                       False),
    "unit-major+195": (gen2track.UNIT_MAJOR,
                       gen2track.PVS_LAYOUTS[3200][1:], True),
    "material-major": (gen2track.MATERIAL_MAJOR,
                       gen2track.PVS_LAYOUTS[4352][1:], True),
    #: **Revenge v52 on Xbox is not its PS2 sibling.** PS2 v52 went
    #: material-major; the Xbox v52 units keep the unit-major entry and move
    #: its list 13 bytes later, to +208. Found by brute force over shifts
    #: 0..44 and list offsets 150..259 on the first three v52 files: (16, 208)
    #: covers 24 of 24 sampled units, the next best 1. *Solved*, no witness.
    #:
    #: Its head keeps the v52 order: visible count first, then the transparent
    #: and after-vehicles offsets (corrected 2026-12-23). Read one byte late,
    #: as before, the count still looked right because the transparent offset
    #: equals it, and every slot after the first fell in the second pass.
    "unit-major+208": (gen2track.UNIT_MAJOR, (0, None, None, 208, 169, 3),
                       False),
}
KNOWN_UNIT_MAJOR = tuple(sorted(KNOWN_LAYOUTS))


def pvs(unit, layout):
    """A `gen2track.UnitPVS` over the shifted head, for a voted `layout`."""
    if layout is None:
        return None
    order, geometry, declared = KNOWN_LAYOUTS[layout]
    return gen2track.UnitPVS(_ShiftedUnit(unit), order, geometry,
                             declared=declared)


def covers(unit, layout):
    """Does this unit's own PVS entry draw every one of its meshes, once?

    The test that decides a layout here, and it is stronger than the solver's:
    a high-detail unit's self entry (`man8UnitOffset == 0`) names, per
    visible material, the mesh that draws it, so at the right list offset the
    named meshes are exactly `0 .. mnNumMeshes - 1`. Measured 2026-10-23 over
    every held Xbox `STREAMED.DAT` (*observed*):

        Burnout 3   154 files  11,456 high-detail units  +186 covers 10,408
        Revenge     117 files   5,391 high-detail units  +208 covers  4,890
                                                         +195 covers    474

    and no unit is covered by two layouts. Per file the vote picks +186 on
    154 of 154 Burnout 3 files, and +208 on 108 / +195 on 6 / nothing on 3 of
    117 Revenge files (six, as many as the corpus has v50 Xbox tracks —
    *correlated*; a file with no winner draws its meshes without materials). The PS2 layouts, shifted 16
    bytes — except Revenge v52, see `KNOWN_LAYOUTS`.

    Those unit counts were taken over the units `classify` then called high
    detail, by size. Over the units `is_high_detail` names (2026-10-24):
    Burnout 3 11,882 (+186 covers all), Revenge 5,424 — +208 covers all
    4,944 retail units, +195 all 480 demo units. The three Revenge files
    with no winner were US/S7_V1 on each retail build: one high unit, which
    could not reach the vote's two-unit plurality (`gen2track.votes_needed`
    asks one of it now).
    """
    p = pvs(unit, layout)
    if p is None or not p.usable:
        return False
    own = [e for e, off in p.entries() if off == 0]
    if len(own) != 1:
        return False
    named = list(p.meshes(own[0]).values())
    n = _u32(unit.blob, MESH_COUNT)
    return bool(named) and max(named) < n and len(set(named)) == n


def vote_pvs_layout(units, sample=gen2track.PVS_VOTE_SAMPLE):
    """The file's PVS layout: the known list offset whose self entries cover
    their units' meshes, by a clear plurality over a sample of high-detail
    units — or None, and the meshes then carry no material."""
    votes = dict((k, 0) for k in KNOWN_UNIT_MAJOR)
    for u in units[:sample]:
        for k in KNOWN_UNIT_MAJOR:
            if covers(u, k):
                votes[k] += 1
    ranked = sorted(votes.items(), key=lambda kv: -kv[1])
    if ranked[0][1] >= gen2track.votes_needed(units) \
            and ranked[0][1] > ranked[1][1]:
        return ranked[0][0]
    return None


def mesh_slots(unit, layout):
    """`{mesh index: (material index, pass)}` from this unit's own PVS."""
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


def material_bindings(units, layout=None):
    """`(layout, {unit index: {mesh index: (material, pass)}})` for a set of
    high-detail units, **bound through their PVS rows**.

    The one route a caller outside `codecs.gen2streamed` should use: the
    layout is voted over `units` (unless given) and each unit's own self
    entry names the mesh that draws each visible material. *Observed* on
    Burnout 3 Xbox NTSC-U (`is_b3_high_detail`, 2,838 units, 36 tracks):
    **77,219 of 77,219 records bound**; the per-record reading of unit +0x84
    that `model.xboxstreamed` used agrees on 28,931 of them (37%), which is
    why that reading is retired (HeartWorthBreaking's format digest, register
    S56, A 5.2; our reply §1.1).
    """
    units = list(units)
    if layout is None:
        layout = vote_pvs_layout(units)
    return layout, dict((u.index, mesh_slots(u, layout)) for u in units)
