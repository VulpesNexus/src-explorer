"""srcsdk.codecs.b1xbox — Burnout 1 Xbox track world (`.xbw`) and collision
(`.hit`).

Burnout 1 Xbox ships no `.psw`/`.pss`: its world is `<track>.xbw` and its
collision a separate `<track>.hit`, 16 of each per build on four builds (64
and 64; 320 MB and 149 MB). `B1_B2_PIPELINE_GAPS.md` §4e.2 recorded the
container as unread ("the file does not tile under any of the obvious readings
of its 48-byte header"). It tiles; the header is 72 bytes and its words are
sizes.

`.xbw` — the layout, measured
-----------------------------
Every number below was measured on all 64 corpus files (the test proves the
tiling and the counts; "observed" = read off the bytes, "decoded" = this
reader's output, which is only as good as the reader)::

    +0    u32  numUnits              == the count `.sth`, `.hit`, `.crs`
                                        and `.sri` open with (same track)
    +4    u32  sizeA                 bytes of block A (tables + indices)
    +8    u32  sizeB                 bytes of block B (vertices)
    +12   u32  numInstances          placements of the shared meshes
    +16   u32  numMeshes             all mesh records, units' and shared
    +20   u32  meshPoolOffset        A-relative
    +24   u32  numTextures           names in the table below
    +28   11-field atmosphere        the Burnout 1 `.pss` block's fields, in
                                     its order (fog colour .. minimum
                                     collision intensity) but for one pair:
                                     the light's heading comes before its
                                     pitch [observed]: 5 of 8 tracks hold
                                     PS2's two values the other way round,
                                     and over all 64 files the second stays
                                     in 0..90 while the first passes 90 on 56
    +72   char[16] x numTextures     texture names, 0xCD (MSVC) filled
    A     unit table, 300 bytes x numUnits, then instances (88 bytes each),
          then mesh records (40 bytes each) at meshPoolOffset, then u16
          index lists to the end of A
    B     vertex buffer, sizeB bytes, to EOF

``72 + 16 * numTextures + sizeA + sizeB == file size`` on 64 of 64 files
[observed].

The **unit record** (300 bytes)::

    +0    u8   numVisibleUnits (then 0xCD padding)
    +4    i32[3]  the skyline pieces drawn from this unit, -1 for none: indices
               into the pieces of `skys.dff`, then `water.dff` [inferred: the
               renderer indexes its table of pieces with them, 0x0009CADF, and
               the largest is within the pieces of both on 16 of 16 worlds]
    +16   i32  the chevron piece drawn from this unit, an index into
               `chev.dff` [observed: 0x000AEBDC; the largest is exactly the
               piece count less one on 16 of 16]
    +20   i32[17] visible unit indices (first numVisibleUnits valid)
    +88   4 x {RwV3d normal, float d}     the unit's hull (SRCFastHullTag:
                                           the 2001-09-12 DWARF type)
    +152  8 x RwV4d                        bounding prism, 4 corners at the
                                           floor then 4 at the roof
                                           (SRC3DBoxTag)
    +280  u32  numMeshes      +284 u32 numExtraMeshes (follow the first run)
    +288  u32  numInstances   +292 u32 meshOffset (A-relative)
    +296  u32  instanceOffset (A-relative)

The **mesh record** (40 bytes)::

    +0  u32 1, the vertex buffer resource's reference count
                                          +4  u32 vertexOffset (B-relative)
    +8  u32 0, its lock word              +12 u32 indexCount
    +16 u32 indexOffset (A-relative)      +20 u32 texture (name-table index)
    +24 i32 -1, filled at load with the normal map of a format 1 mesh
        (0x0009E00D)                      +28 i32 -1 x 2 [unmeasured]
    +36 u32 vertex format

The first three words are a `D3DVertexBuffer`, which the loader registers in
place (0x0009DFD8) [observed]; "primitive" is the name the reader gave the first
one before that was read, and the attribute keeps it.

The vertex format is **measured, not assumed**: format 0 meshes span exactly
24 bytes per vertex and format 1 meshes 36, where the vertex count is the
largest index + 1 and the span is the gap to the next mesh's vertex offset
(17,629 and 4,891 meshes, no exception) [observed]. A 24-byte vertex is
``float x, y, z; u32 colour; float u, v``. The 12 further bytes of a 36-byte
vertex are three packed unit vectors (11:11:10 signed, `xboxmesh.unpack_normal`):
the directions in which u and v grow, then the surface normal. All three have
length 0.998 to 1.000, zero vectors apart; the third agrees with the face normal
of its strip triangle on 96 to 100% of the triangles of each of eight worlds,
and the first two with dP/du and dP/dv on 81 to 99% [observed]. The vertex
program that draws them (0x001A7460) puts the light and half vectors in that
frame, for the normal map `shiny.dic` holds [observed]. The colour's byte order
is D3DCOLOR (B, G, R, A in memory): the PlayStation 2 vertices at the same
positions carry the same R, G, B [observed]; the alpha byte is 0xFF.

Indices are u16 **triangle strips** (14,838 of 22,520 index counts are not
multiples of three, so a list reading cannot hold) [decoded]; strips are
unrolled with alternating winding and repeated-index degenerates dropped.

The **instance record** (88 bytes): u32 mesh-record offset (A-relative; every
one names a mesh outside every unit's run — the shared lamp, tree and sign
meshes the `.sri` carries as RenderWare atomics), an `RwMatrix` basis
(right, up, at, pos with padding words), a D3DCOLOR, and a sphere (centre,
radius) whose radius is constant per mesh. The colour becomes the texture factor
the object is drawn with, in place of its vertices' colours (0x0009D99C, and the
stage's first argument set to it at 0x0009D9B2), and the sphere is what the
renderer tests against the view (0x0009E17D) [observed].

A unit's meshes come in two runs, ``numMeshes`` then ``numExtraMeshes``. The
renderer draws the first with blending off and an alpha test, and the second
with blending on, after the instances (0x0009E53C..0x0009E6F9) [observed].

Coordinates: the unit meshes, the instances, `.hit` collision, the ghost and
the `.eds` racing lines share one world space (the tests join them). `.sth`
states the same hulls in a mirrored space: its plane normals are these with x
negated, unit for unit (`b1tables`).

`.hit` — collision, per unit
----------------------------
``u32 numUnits`` then, per unit, an `SRCCollisionSector` image (48 bytes:
numVerts, ptr, vertexCustomDataSize, ptr, numPolys, ptr, polyCustomDataSize,
ptr, sectorCustomDataSize, ptr, pad[2]; pointers are zero on disc), then
``numVerts`` `SRCCollisionVertex` (x, y, z, prelit: 16 bytes), ``numPolys``
`SRCCollisionPoly` (three u32 vertex indices and a tag: 16 bytes), then
``numVerts * vertexCustomDataSize + numPolys * polyCustomDataSize +
sectorCustomDataSize`` bytes the reader carries [not decoded; the sector
block opens like a BSP tree]. The units tile the file to the byte on 64 of 64,
and every index is in range [observed]. Types: 2001-09-12 DWARF.

The title's own loader reads exactly these spans (2026-11-10, RECOMP_RUNTIME:
Heromachine's recompilation of the NTSC-U retail XBE, every read of
`tracks/usa2` logged). `.xbw`: four reads, header 72, names 16 x numTextures,
block A, block B. `.hit`: 178 reads, the count, then per unit the 48-byte
sector, then the vertex and polygon arrays *together with* their per-vertex and
per-polygon custom data, then the ``sectorCustomDataSize`` block alone, so the
sector block is a separate unit of loading, not part of one custom run
[observed; one track, one build]. ``custom_size`` below still spans both.

Read-only; no writer. Stdlib-only.
"""
import collections
import copy
import math
import os
import struct

from .base import Codec, register
from . import trackpath
from ..core import outline as outline_mod
from ..core import preview, provenance
from ..core.outline import OutlineNode
from ..model import mesh as mesh_mod
from ..model import xboxmesh
from ..model.drawstate import DrawState
from ..validate.framework import Checker

HEADER = 72
NAME = 16
UNIT = 300
INSTANCE = 88
MESH = 40
VERTEX_STRIDE = {0: 24, 1: 36}
ATMOSPHERE = ("fog_colour", "fog_start", "fog_end", "fog_end_intensity",
              "ambient_colour", "directional_colour", "directional_heading",
              "directional_pitch", "sun_radius", "sun_colour",
              "min_collision_intensity")
_ATMOS_FMT = "<4B3f4B4B2fi4Bf"
MAX_UNITS = 512

#: The world renderer turns culling off for both runs (render state 0x14 set to
#: 1 at 0x0009D910, and again at 0x0009E573 in the main view).
DRAW_EVIDENCE = "Burnout 1 Xbox world renderer, both runs"

CLAIMS = (
    provenance.Claim(
        "b1xbox.container",
        "A Burnout 1 Xbox .xbw is a 72-byte header, a texture-name table, "
        "block A (unit table, instances, mesh records, u16 indices) and "
        "block B (vertices), sized by the header.",
        provenance.SUP, ("Burnout 1 Xbox",),
        "72 + 16*numTextures + sizeA + sizeB == size on 64 of 64; unit "
        "hulls equal the .sth planes (x negated) unit for unit; every mesh's "
        "vertex span is 24 or 36 bytes x (max index + 1).",
        "python -m unittest srcsdk.tests.test_b1xbox",
        witnesses=(provenance.BURNOUT, provenance.REVERSED)),
    provenance.Claim(
        "b1xbox.unit",
        "Each 300-byte unit record holds the PVS list, the SRCFastHullTag "
        "hull, the SRC3DBoxTag prism and the unit's mesh/instance runs.",
        provenance.SUP, ("Burnout 1 Xbox",),
        "Hull/box types from the 2001-09-12 DWARF; mesh runs tile the mesh "
        "pool except the shared meshes the instances name.",
        "python -m unittest srcsdk.tests.test_b1xbox",
        witnesses=(provenance.BURNOUT, provenance.REVERSED)),
    provenance.Claim(
        "b1xbox.vertex",
        "Format 0 vertices are 24 bytes (xyz, color, uv); format 1 are 36 "
        "bytes, the last 12 a packed tangent, binormal, and normal.",
        provenance.SUP, ("Burnout 1 Xbox",),
        "Span arithmetic on 22,520 meshes; positions land in their unit's "
        "prism.",
        "python -m unittest srcsdk.tests.test_b1xbox",
        witnesses=(provenance.REVERSED,)),
    provenance.Claim(
        "b1xbox.strip",
        "Index lists are triangle strips.",
        provenance.INF, ("Burnout 1 Xbox",),
        "14,838 of 22,520 index counts are not multiples of three, so a "
        "list reading cannot hold; strip triangles stay inside their unit's "
        "footprint. No renderer was traced.",
        "", witnesses=(provenance.REVERSED, provenance.INFERENCE)),
    provenance.Claim(
        "b1xbox.hit",
        "A .hit is a unit count then, per unit, an SRCCollisionSector image, "
        "its vertices (xyz + prelit) and polygons (3 indices + tag), then "
        "custom data the sector sizes.",
        provenance.SUP, ("Burnout 1 Xbox",),
        "2001-09-12 DWARF types; units tile 64 of 64 files to the byte; all "
        "indices in range.",
        "python -m unittest srcsdk.tests.test_b1xbox",
        witnesses=(provenance.BURNOUT, provenance.REVERSED)),
)


# ---------------------------------------------------------------- .xbw ----
class Unit(object):
    __slots__ = ("index", "offset", "visible", "word4", "hull", "box",
                 "num_meshes", "num_extra", "num_instances", "mesh_offset",
                 "instance_offset", "refusal")

    def mesh_range(self, mesh_pool):
        """The unit's meshes, or none where its run is not in the pool."""
        if self.refusal:
            return range(0)
        first = (self.mesh_offset - mesh_pool) // MESH
        return range(first, first + self.num_meshes + self.num_extra)

    def footprint(self):
        """The prism's floor quad in XZ, as four (x, z)."""
        return [(c[0], c[2]) for c in self.box[:4]]

    def prism(self):
        """The unit's space as a `bounds.Prism`, from the corners. `hull` is
        the same space in four planes, and read as corners it holds nothing:
        no point of any road was in a unit until 2026-12-23."""
        from ..model import bounds
        return bounds.Prism([(x, y, z, roof[1] - y) for (x, y, z, _w), roof
                             in zip(self.box[:4], self.box[4:])])


class MeshRecord(object):
    __slots__ = ("index", "primitive", "vertex_offset", "zero",
                 "index_count", "index_offset", "texture", "reserved",
                 "fmt")


class Instance(object):
    __slots__ = ("index", "mesh_ref", "mesh", "right", "up", "at", "pos",
                 "w16", "colour", "sphere")

    def transform(self):
        return mesh_mod.from_rw_basis(self.right, self.up, self.at, self.pos)


class XboxWorld(object):
    #: See `pss.StaticWorld.scenery_is_clumps`.
    scenery_is_clumps = True

    def __init__(self):
        self.units = []
        self.meshes = []
        self.instances = []
        self.textures = []
        self.atmosphere = collections.OrderedDict()
        self.size = 0
        #: `{mesh index: why it did not decode}`, filled by `xbw_scene`.
        self.lost = {}

    def places(self):
        """Every unit; this file holds each place once."""
        return self.units

    def backdrops_of(self, unit):
        """The pieces of far scenery one unit shows, as
        `psw.StreamedWorld.backdrops_of`: the first three of its words at +4."""
        return {"sky_s": tuple(i for i in unit.word4[:3] if i >= 0)}

    def unit_meshes(self):
        """`set` of mesh indices owned by some unit's run."""
        out = set()
        for u in self.units:
            out.update(u.mesh_range(self.mesh_pool))
        return out


def _u32(b, o):
    return struct.unpack_from("<I", b, o)[0]


def parse_xbw(blob):
    blob = bytes(blob)
    if len(blob) < HEADER:
        raise ValueError("%d bytes is shorter than the 72-byte .xbw header"
                         % len(blob))
    (n, size_a, size_b, n_inst, n_mesh, mesh_pool,
     n_tex) = struct.unpack_from("<7I", blob)
    if not 0 < n <= MAX_UNITS:
        raise ValueError("numUnits %d is not a world unit count" % n)
    if n_tex > 4096 or n_mesh > 1 << 20 or n_inst > 1 << 20:
        raise ValueError("header counts (%d textures, %d meshes, %d "
                         "instances) are implausible" % (n_tex, n_mesh,
                                                         n_inst))
    a = HEADER + NAME * n_tex
    if a + size_a + size_b != len(blob):
        raise ValueError(
            "72 + 16 x %d names + block A %d + block B %d = %d bytes, and "
            "the file is %d: the header does not describe this file"
            % (n_tex, size_a, size_b, a + size_a + size_b, len(blob)))
    b = a + size_a
    w = XboxWorld()
    w.size = len(blob)
    w.block_a, w.block_b = a, b
    w.size_a, w.size_b = size_a, size_b
    w.mesh_pool = mesh_pool
    vals = struct.unpack_from(_ATMOS_FMT, blob, 28)
    w.atmosphere = collections.OrderedDict([
        ("fog_colour", vals[0:4]), ("fog_start", vals[4]),
        ("fog_end", vals[5]), ("fog_end_intensity", vals[6]),
        ("ambient_colour", vals[7:11]), ("directional_colour", vals[11:15]),
        ("directional_heading", vals[15]), ("directional_pitch", vals[16]),
        ("sun_radius", vals[17]), ("sun_colour", vals[18:22]),
        ("min_collision_intensity", vals[22])])
    for i in range(n_tex):
        raw = blob[HEADER + NAME * i:HEADER + NAME * (i + 1)]
        w.textures.append(raw.split(b"\0", 1)[0].decode("latin-1"))
    if UNIT * n + INSTANCE * n_inst > mesh_pool or \
            mesh_pool + MESH * n_mesh > size_a:
        raise ValueError("the unit table, instances and mesh pool do not fit "
                         "in block A (%d bytes)" % size_a)
    for u in range(n):
        o = a + UNIT * u
        unit = Unit()
        unit.index, unit.offset = u, o
        nvis = blob[o]
        unit.word4 = struct.unpack_from("<4i", blob, o + 4)
        lst = struct.unpack_from("<17i", blob, o + 20)
        if nvis > 17:
            raise ValueError("unit %d lists %d visible units; the table "
                             "holds 17" % (u, nvis))
        unit.visible = list(lst[:nvis])
        unit.hull = [struct.unpack_from("<4f", blob, o + 88 + 16 * k)
                     for k in range(4)]
        unit.box = [struct.unpack_from("<4f", blob, o + 152 + 16 * k)
                    for k in range(8)]
        (unit.num_meshes, unit.num_extra, unit.num_instances,
         unit.mesh_offset, unit.instance_offset) = struct.unpack_from(
            "<5I", blob, o + 280)
        w.units.append(unit)
    inst_base = UNIT * n
    for k in range(n_inst):
        o = a + inst_base + INSTANCE * k
        v = struct.unpack_from("<I3fI3fI3fI3ffI4f", blob, o)
        ins = Instance()
        ins.index = k
        ins.mesh_ref = v[0]
        ins.right, ins.up, ins.at = v[1:4], v[5:8], v[9:12]
        ins.pos = v[13:16]
        ins.w16 = v[16]
        ins.colour = struct.unpack_from("4B", blob, o + 68)
        ins.sphere = v[18:22]
        rel = ins.mesh_ref - mesh_pool
        ins.mesh = rel // MESH if rel >= 0 and rel % MESH == 0 else None
        w.instances.append(ins)
    for k in range(n_mesh):
        o = a + mesh_pool + MESH * k
        v = struct.unpack_from("<6I3iI", blob, o)
        m = MeshRecord()
        m.index = k
        (m.primitive, m.vertex_offset, m.zero, m.index_count,
         m.index_offset, m.texture) = v[:6]
        m.reserved, m.fmt = v[6:9], v[9]
        if m.fmt not in VERTEX_STRIDE:
            raise ValueError("mesh %d declares vertex format %d; only 0 "
                             "(24 bytes) and 1 (36 bytes) are measured"
                             % (k, m.fmt))
        if m.index_offset + 2 * m.index_count > size_a or \
                m.vertex_offset > size_b:
            raise ValueError("mesh %d's indices or vertices lie outside "
                             "their block" % k)
        w.meshes.append(m)
    # A run is believed only where the pool holds it, so one damaged unit costs
    # its own meshes and not the track.
    for unit in w.units:
        count, rel = unit.num_meshes + unit.num_extra, \
            unit.mesh_offset - mesh_pool
        unit.refusal = None
        if count and (rel < 0 or rel % MESH or rel // MESH + count > n_mesh):
            unit.refusal = ("unit %d names %d meshes at +0x%X, outside the "
                            "pool of %d" % (unit.index, count,
                                            unit.mesh_offset, n_mesh))
    w.blob = blob
    return w


def mesh_indices(w, m):
    o = w.block_a + m.index_offset
    return struct.unpack_from("<%dH" % m.index_count, w.blob, o)


def mesh_frames(w, m, count):
    """`(tangents, binormals, normals)` of a format 1 mesh, else three `[]`."""
    if m.fmt != 1:
        return [], [], []
    o, stride = w.block_b + m.vertex_offset, VERTEX_STRIDE[1]
    return tuple(xboxmesh.normals(w.blob, o, count, stride, base=base)
                 for base in (24, 28, 32))


def material_runs(w):
    """`{texture index: True where its meshes blend}`, from the units' runs.

    The first run of a unit is opaque or cut out and the second blends. No
    texture is in both on any of the 64 held worlds; one that were would be
    called blended. The instances are drawn between the two, in the state of
    the first (0x0009E5F2..0x0009E62B): the glass of a street lamp is solid.
    """
    out = {}
    for ins in w.instances:
        if ins.mesh is not None and ins.mesh < len(w.meshes):
            t = w.meshes[ins.mesh].texture
            if t < len(w.textures):
                out[t] = False
    for u in w.units:
        for i, k in enumerate(u.mesh_range(w.mesh_pool)):
            if k < len(w.meshes):
                t = w.meshes[k].texture
                if t < len(w.textures):
                    out[t] = out.get(t, False) or i >= u.num_meshes
    return out


def mesh_vertices(w, m, count):
    stride = VERTEX_STRIDE[m.fmt]
    o = w.block_b + m.vertex_offset
    if m.vertex_offset + stride * count > w.size_b:
        raise ValueError("mesh %d's %d vertices run past block B"
                         % (m.index, count))
    pos, col, uv = [], [], []
    for i in range(count):
        x, y, z, c, u, v = struct.unpack_from("<3fI2f", w.blob,
                                              o + stride * i)
        pos.append((x, y, z))
        # D3DCOLOR: B, G, R, A in memory (inferred) -> (r, g, b, a)
        col.append(((c >> 16) & 255, (c >> 8) & 255, c & 255, c >> 24))
        uv.append((u, v))
    return pos, col, uv


def strip_triangles(idx, material=0):
    out = []
    for i in range(2, len(idx)):
        a, b, c = idx[i - 2], idx[i - 1], idx[i]
        if a == b or b == c or a == c:
            continue
        if i % 2:
            a, b = b, a
        out.append(mesh_mod.Triangle(a, b, c, material))
    return out


def decode_mesh(w, m, name=None):
    idx = mesh_indices(w, m)
    count = (max(idx) + 1) if idx else 0
    pos, col, uv = mesh_vertices(w, m, count)
    tex = (w.textures[m.texture] if m.texture < len(w.textures)
           else "texture%d" % m.texture)
    return mesh_mod.Mesh(name=name or "mesh%d" % m.index, vertices=pos,
                         triangles=strip_triangles(idx), uvs=[uv],
                         normals=mesh_frames(w, m, count)[2],
                         colors=col, materials=[tex],
                         color_unity=xboxmesh.COLOUR_UNITY,
                         color_interpolation="perspective",
                         draw_state=DrawState(cull_backfaces=False,
                                              evidence=DRAW_EVIDENCE))


def vertex_spans(w):
    """`{mesh index: (span bytes, vertex count)}` — the measurement the
    vertex-format claim rests on."""
    order = sorted(set(m.vertex_offset for m in w.meshes))
    nxt = {v: (order[i + 1] if i + 1 < len(order) else w.size_b)
           for i, v in enumerate(order)}
    out = {}
    for m in w.meshes:
        idx = mesh_indices(w, m)
        out[m.index] = (nxt[m.vertex_offset] - m.vertex_offset,
                        (max(idx) + 1) if idx else 0)
    return out


def _readable_mesh(w, index, name):
    """`decode_mesh`, or None with the reason kept in `w.lost`."""
    try:
        return decode_mesh(w, w.meshes[index], name)
    except (ValueError, struct.error) as exc:
        w.lost[index] = str(exc)
        return None


def xbw_scene(w, name="xbw", units=None, shared=True):
    scene = mesh_mod.Scene(name=name)
    w.lost.clear()
    for u in w.units:
        if units is not None and u.index not in units:
            continue
        for k in u.mesh_range(w.mesh_pool):
            mesh = _readable_mesh(w, k, "unit%02d_mesh%d" % (u.index, k))
            if mesh is None:
                continue
            i = scene.add_mesh(mesh)
            scene.place(i, label="world[unit%02d_mesh%d]" % (u.index, k),
                        extras={"srcsdk.group": "unit %02d" % u.index})
    if shared and units is None:
        # One mesh per shared mesh **and colour**: the placement's colour is
        # the only light it gets, so two copies lit differently are two looks
        # of one shape, and only the colour list is not shared.
        cache = {}
        for ins in w.instances:
            if ins.mesh is None or ins.mesh >= len(w.meshes):
                continue
            key = ins.mesh, ins.colour
            if key not in cache:
                plain = cache.get(ins.mesh) or _readable_mesh(
                    w, ins.mesh, "shared_mesh%d" % ins.mesh)
                if plain is None:
                    continue
                mesh = copy.copy(plain)
                cache.setdefault(ins.mesh, mesh)
                b, g, r, a = ins.colour
                mesh.colors = [(r, g, b, a)] * len(mesh.vertices)
                cache[key] = scene.add_mesh(mesh)
            scene.place(cache[key], ins.transform(),
                        label="world[instance%d]" % ins.index,
                        extras={"srcsdk.group": "instances"},
                        mesh_extras={"srcsdk.object_role": "instance"})
    scene.environment = dict(w.atmosphere)
    return scene


def hull_inside(hull, x, z, sign):
    """Is (x, z) on the `sign` side of all four planes (tolerance 0.5)?"""
    for nx, _ny, nz, d in hull:
        s = nx * x + nz * z - d
        if sign * s < -0.5:
            return False
    return True


def point_in_quad(x, z, quad):
    """Convex-polygon test in XZ, either winding."""
    signs = []
    for (ax, az), (bx, bz) in zip(quad, quad[1:] + quad[:1]):
        signs.append((bx - ax) * (z - az) - (bz - az) * (x - ax))
    return all(s >= -1e-3 for s in signs) or all(s <= 1e-3 for s in signs)


# ---------------------------------------------------------------- .hit ----
class CollisionUnit(object):
    __slots__ = ("index", "offset", "header", "vertices", "prelit", "polys",
                 "custom_offset", "custom_size")


class Collision(object):
    def __init__(self, units, size):
        self.units = units
        self.size = size

    def counts(self):
        return (sum(len(u.vertices) for u in self.units),
                sum(len(u.polys) for u in self.units))


def parse_hit(blob):
    blob = bytes(blob)
    if len(blob) < 4:
        raise ValueError("%d bytes is too short for a .hit" % len(blob))
    n = _u32(blob, 0)
    if not 0 < n <= MAX_UNITS:
        raise ValueError("numUnits %d is not a world unit count" % n)
    o = 4
    units = []
    for u in range(n):
        if o + 48 > len(blob):
            raise ValueError("unit %d's 48-byte SRCCollisionSector would "
                             "start past the end (%d of %d bytes)"
                             % (u, o, len(blob)))
        h = struct.unpack_from("<12I", blob, o)
        nv, vcs, npo, pcs, scs = h[0], h[2], h[4], h[6], h[8]
        if nv > 1 << 20 or npo > 1 << 20 or vcs > 64 or pcs > 64:
            raise ValueError("unit %d declares %d vertices / %d polygons "
                             "(custom %d/%d): implausible"
                             % (u, nv, npo, vcs, pcs))
        body = 48 + 16 * nv + 16 * npo + nv * vcs + npo * pcs + scs
        if o + body > len(blob):
            raise ValueError("unit %d needs %d bytes and %d remain: "
                             "truncated" % (u, body, len(blob) - o))
        cu = CollisionUnit()
        cu.index, cu.offset, cu.header = u, o, h
        vo = o + 48
        cu.vertices, cu.prelit = [], []
        for i in range(nv):
            x, y, z, p = struct.unpack_from("<4f", blob, vo + 16 * i)
            cu.vertices.append((x, y, z))
            cu.prelit.append(p)
        po = vo + 16 * nv
        cu.polys = [struct.unpack_from("<3Ii", blob, po + 16 * i)
                    for i in range(npo)]
        for i, (a, b2, c, _t) in enumerate(cu.polys):
            if a >= nv or b2 >= nv or c >= nv:
                raise ValueError("unit %d polygon %d indexes vertex %d of %d"
                                 % (u, i, max(a, b2, c), nv))
        cu.custom_offset = po + 16 * npo
        cu.custom_size = nv * vcs + npo * pcs + scs
        units.append(cu)
        o += body
    if o != len(blob):
        raise ValueError("%d units end at %d and the file is %d bytes: the "
                         "units do not tile it" % (n, o, len(blob)))
    return Collision(units, len(blob))


def hit_scene(col, name="hit"):
    """The collision hulls, one material for each kind of surface, by the
    names every collision reader gives them (`collision.to_mesh`)."""
    scene = mesh_mod.Scene(name=name)
    for u in col.units:
        if not u.polys:
            continue
        tags = sorted({t for _a, _b, _c, t in u.polys})
        slot = {t: k for k, t in enumerate(tags)}
        tris = [mesh_mod.Triangle(a, b, c, slot[t]) for a, b, c, t in u.polys]
        m = mesh_mod.Mesh(name="collision[unit%02d]" % u.index,
                          vertices=list(u.vertices), triangles=tris,
                          materials=["collision_tag_%d" % t for t in tags])
        i = scene.add_mesh(m)
        scene.place(i, label="collision[unit%02d]" % u.index,
                    extras={"srcsdk.group": "collision"})
    return scene


# ------------------------------------------------------------- codecs -----
@register
class XboxWorldCodec(Codec):
    name = "b1xbw"
    ext = (".xbw",)
    platform = "xbox"
    title = "Track world, Burnout 1 Xbox"
    claims = CLAIMS
    needs_whole_file = True

    def sniff(self, blob):
        return False

    def parse(self, blob, ctx=None):
        return parse_xbw(blob)

    def validate(self, obj, ctx=None):
        c = Checker(self.name)
        spans = vertex_spans(obj)
        bad = [k for k, (span, cnt) in spans.items()
               if span != VERTEX_STRIDE[obj.meshes[k].fmt] * cnt]
        c.error(not bad, "VERTEX_SPAN",
                "%d meshes' vertex spans are not stride x (max index + 1)"
                % len(bad), claim="b1xbox.vertex")
        for unit in obj.units:
            if unit.refusal:
                c.error(False, "UNIT_RUN", unit.refusal,
                        claim="b1xbox.unit")
        owned = obj.unit_meshes()
        shared = set(range(len(obj.meshes))) - owned
        named = set(i.mesh for i in obj.instances)
        c.error(named <= shared, "INSTANCE_MESH",
                "an instance names a mesh inside a unit's run",
                claim="b1xbox.unit")
        c.warn(sum(u.num_meshes + u.num_extra for u in obj.units)
               + len(shared) == len(obj.meshes), "MESH_RUNS",
               "unit mesh runs and shared meshes do not partition the pool",
               claim="b1xbox.unit")
        for u in obj.units:
            for v in u.visible:
                if not 0 <= v < len(obj.units):
                    c.error(False, "PVS", "unit %d lists unit %d of %d"
                            % (u.index, v, len(obj.units)),
                            claim="b1xbox.unit")
                    break
        c.note("NOT_DECODED", "mesh words +28 and +32 are carried, not "
               "interpreted", claim="b1xbox.vertex")
        c.note("TEXTURES", "texture pixels live in the .dic beside this "
               "file; knowledge.b1xboxtrack joins them",
               claim="b1xbox.container")
        rep = c.done()
        rep.stats.update(units=len(obj.units), meshes=len(obj.meshes),
                         instances=len(obj.instances),
                         textures=len(obj.textures))
        return rep

    def outline(self, obj, ctx=None):
        root = OutlineNode(
            "Burnout 1 Xbox track world", kind=outline_mod.CONTAINER,
            offset=0, size=obj.size, grade=provenance.SUP,
            claim="b1xbox.container",
            detail="%d units, %d meshes, %d instances" % (
                len(obj.units), len(obj.meshes), len(obj.instances)),
            fields=[("units", "%d [decoded]" % len(obj.units)),
                    ("block A", "%d bytes at %d" % (obj.size_a, obj.block_a)),
                    ("block B", "%d bytes at %d (vertices)"
                     % (obj.size_b, obj.block_b)),
                    ("textures", "%d names" % len(obj.textures))]
            + [("atmosphere: " + k, str(v))
               for k, v in obj.atmosphere.items()], obj=obj)
        tex = root.add(OutlineNode(
            "texture names (%d)" % len(obj.textures),
            kind=outline_mod.CONTAINER, offset=HEADER,
            size=NAME * len(obj.textures), grade=provenance.OBS,
            claim="b1xbox.container"))
        for i, t in enumerate(obj.textures):
            tex.add(OutlineNode(t or "(empty)", offset=HEADER + NAME * i,
                                size=NAME, grade=provenance.OBS,
                                detail="index %d" % i))
        units = root.add(OutlineNode(
            "units (%d)" % len(obj.units), kind=outline_mod.CONTAINER,
            offset=obj.block_a, size=UNIT * len(obj.units),
            grade=provenance.SUP, claim="b1xbox.unit"))
        for u in obj.units:
            lo = min(c[1] for c in u.box)
            hi = max(c[1] for c in u.box)
            units.add(OutlineNode(
                "unit %02d" % u.index, offset=u.offset, size=UNIT,
                grade=provenance.SUP, claim="b1xbox.unit",
                detail="%d+%d meshes, %d instances, sees %d units"
                       % (u.num_meshes, u.num_extra, u.num_instances,
                          len(u.visible)),
                fields=[("visible", ", ".join(str(v) for v in u.visible)),
                        ("prism height", "%.2f .. %.2f" % (lo, hi)),
                        ("skyline pieces", ", ".join(
                            str(v) for v in u.word4[:3] if v != -1) or "none"),
                        ("chevron piece", str(u.word4[3]))]))
        meshes = root.add(OutlineNode(
            "mesh records (%d)" % len(obj.meshes),
            kind=outline_mod.CONTAINER,
            offset=obj.block_a + obj.mesh_pool, size=MESH * len(obj.meshes),
            grade=provenance.SUP, claim="b1xbox.vertex"))
        for m in obj.meshes[:2000]:
            meshes.add(OutlineNode(
                "mesh %d" % m.index, kind=outline_mod.MESH,
                offset=obj.block_a + obj.mesh_pool + MESH * m.index,
                size=MESH, grade=provenance.SUP, claim="b1xbox.vertex",
                detail="%d indices, format %d, %s" % (
                    m.index_count, m.fmt,
                    obj.textures[m.texture] if m.texture < len(obj.textures)
                    else "texture %d" % m.texture)))
        root.add(OutlineNode(
            "instances (%d)" % len(obj.instances),
            offset=obj.block_a + UNIT * len(obj.units),
            size=INSTANCE * len(obj.instances), grade=provenance.SUP,
            claim="b1xbox.unit",
            detail="placements of %d shared meshes"
                   % len(set(i.mesh for i in obj.instances))))
        return root

    def scene(self, obj, ctx=None):
        return xbw_scene(obj, name=os.path.basename(
            str((ctx.source if ctx else "") or "xbw")))

    def previews(self, obj, ctx=None):
        out = {preview.SCENE: self.scene(obj, ctx)}
        vols = []
        for u in obj.units:
            vols.append(preview.VolumeTrack(
                "unit %02d prism" % u.index, [c[:3] for c in u.box],
                preview.VolumeTrack.BOX_EDGES, role="stream unit",
                grade=provenance.SUP, note="SRC3DBoxTag corners"))
        out[preview.EXTENTS] = vols
        return out


@register
class XboxCollisionCodec(Codec):
    name = "b1hit"
    ext = (".hit",)
    platform = "xbox"
    title = "Collision, Burnout 1 Xbox"
    claims = CLAIMS
    needs_whole_file = True

    def sniff(self, blob):
        return False

    def parse(self, blob, ctx=None):
        return parse_hit(blob)

    def validate(self, obj, ctx=None):
        c = Checker(self.name)
        nv, npo = obj.counts()
        degenerate = 0
        for u in obj.units:
            for a, b, cc, _t in u.polys:
                if a == b or b == cc or a == cc:
                    degenerate += 1
        c.warn(degenerate == 0, "DEGENERATE",
               "%d polygons repeat a vertex index" % degenerate,
               claim="b1xbox.hit")
        custom = sum(u.custom_size for u in obj.units)
        c.unmodelled(custom, "per-unit custom data (vertex, polygon and "
                     "sector blocks; the sector block opens like a BSP tree)")
        rep = c.done()
        rep.stats.update(units=len(obj.units), vertices=nv, polygons=npo)
        return rep

    def outline(self, obj, ctx=None):
        nv, npo = obj.counts()
        tags = collections.Counter(t for u in obj.units for *_x, t in u.polys)
        root = OutlineNode(
            "Burnout 1 Xbox collision", kind=outline_mod.CONTAINER,
            offset=0, size=obj.size, grade=provenance.SUP,
            claim="b1xbox.hit",
            detail="%d units, %d polygons" % (len(obj.units), npo),
            fields=[("units", "%d" % len(obj.units)),
                    ("vertices", "%d" % nv), ("polygons", "%d" % npo),
                    ("polygon tags", ", ".join(
                        "%#x x%d" % kv for kv in tags.most_common(16))
                     + " (meaning unmeasured)")], obj=obj)
        for u in obj.units:
            root.add(OutlineNode(
                "unit %02d" % u.index, kind=outline_mod.MESH,
                offset=u.offset,
                size=48 + 16 * (len(u.vertices) + len(u.polys))
                + u.custom_size, grade=provenance.SUP, claim="b1xbox.hit",
                detail="%d vertices, %d polygons, %d custom bytes"
                       % (len(u.vertices), len(u.polys), u.custom_size)))
        return root

    def scene(self, obj, ctx=None):
        return hit_scene(obj)

    def previews(self, obj, ctx=None):
        return {preview.SCENE: self.scene(obj, ctx)}
