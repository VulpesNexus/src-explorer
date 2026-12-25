"""srcsdk.model.gen2staticnative — what `STATIC.DAT` draws on Xbox, PSP, and
Xbox 360: instances, backdrops, chevrons, water, reflection planes, and props.

`model.gen2track` reads those records on PlayStation 2, where every mesh is a
recorded DMA chain. The other platforms keep the same records and the same
lists, with their own mesh reference inside; nothing read them, so a track there
had no horizon, no trees, and no signs. This module supplies the record layouts
and the mesh readers, and `gen2track.Track` asks it whenever `Track.platform` is
not PS2. It owns *where*; the vertex readers for a resident object's meshes are
the streaming unit's own (`gen2xboxunit`, `gen2x360unit`, `gen2pspunit`), because
a resident object's render object is the same structure as a unit's.

**The records** (labels per claim; counts in `POPULATION`):

*A resident object* (`CB4StaticTrackObject`) keeps its 64-byte box at +0 and its
render object at +64 on every platform. *Observed*: that render object is, byte
for byte, what the platform's streaming unit carries at +80 — so a reader of the
unit reads it when the blob is handed over from 16 bytes before the object
(`_ObjectUnit`). What follows it differs in size:

    platform   object   mesh array   mesh count   materials   collision
    PS2        80       +68          u32 +64      +72         +76
    Xbox       96       +76          u32 +80      +84         +88
    Xbox 360   112      +92          u16 +96      +100        +104
    PSP        80       +64          u32 +68      +72         +76

The mesh array is relative to +64. The material array ends where the mesh array
begins, rounded up to a 16-byte file address: the PS2 law
(`StaticTrackObject.material_array`), except that these arrays start wherever the
previous payload stopped instead of on a boundary of their own.

*An instance* (`CB4StaticTrackInstance`) is the PS2 record with a larger mesh
reference in each of its three slots (near, far, environment map):

    platform   record   slot   materials   flags      distances
    PS2        80       8      +56 3 x s16 +62 s16    +64 3 x f32
    Xbox       112      20     +92 3 x s16 +98 s16    +100 3 x f32
    Xbox 360   224      52     +188 3 x s16 +194 u8   +196 3 x f32, squared
    PSP        304      80     +272 3 x s16 +278 s16  +280 3 x f32

Flag bits 0 and 1 say whether the far and environment slots exist, as on PS2.
On Xbox 360 the two distances are stored squared (40,000 and 1,000,000 where PS2
stores 200 and 1,000; *observed*).

*A mesh reference* (`CB4InstanceMesh`), every address relative to its own first
byte:

    Xbox, 20 bytes:     D3DVertexBuffer {1, data, 0}; u32 index count; indices
    Xbox 360, 52 bytes: D3DVertexBuffer {0x10001, 0, 0xFFFF, id, size | 2,
                        data}, a second one for the indices, u16 vertex count,
                        u16 triangle count
    PSP, 80 bytes:      the last 80 bytes of the PSP `CB4TrackMesh`: primitive,
                        vertex count, vertices; offset and scale; command list
                        at +68, its length in words at +72

* Xbox vertices are **20 bytes**, position and UV, or **24** with a
  NORMPACKED3 normal between them. *Observed*: 20 under every
  `eTS_InstancedPrelit` material and 24 under every `eTS_InstancedLit` one. The
  PS2 instance chunk holds no color either: the tint is per placement
  (`CB4InstanceData`). The indices are a 16-bit triangle strip. The vertices
  end where the indices begin, and the highest index names the last vertex on
  all but a few references, which carry unused vertices after it.
* Xbox 360 vertices are the unit's 28 bytes, with a normal and a color word
  that is not light (`build_submesh`). The
  index list is **32-bit**, a strip of (triangle count + 2) indices, and the
  resource that names it states exactly 4 x that many bytes.
* PSP vertices are 12 bytes on Legends and **10 on Dominator** (no color). The
  executables build both: vertex type 0x12000116 (16-bit UV, 5551 color, 16-bit
  position) and, on Dominator only, 0x12000102 (no color), at one site.

*A prop type* is an instance record on Burnout 3 and Legends, and the 80-byte
`CB4StaticPropGeometry` on Revenge and Dominator, whose two mesh pointers each
address **two** mesh references, near then far. That also settles the PS2
question `gen2track.PropGeometry` left open: what lies 16 bytes after
`mpaMesh2` is `mpa3DParticleMeshes`, not a later entry of it. `mpaMesh2` is the
broken shape, in the intact one's place, and the particle meshes are the debris:
as many references as the count byte says, on every type. PSP keeps the box
first (+0), then the four pointers at +32 to +44, the material at +52, and the
two count bytes at +62.

**The material record's tail is not the PS2 one** (*decoded* by joining each
Xbox material to the PS2 material with the same index on the retail NTSC-U
builds, 14,516 pairs over 74 tracks; `NativeMaterialState`). Where PS2 stores
its GS registers, the other platforms store an opacity and property bits, and
their shader numbers are another enumeration.

Stdlib-only.
"""
import collections
import math
import struct

from . import gen2pspunit
from . import gen2track
from . import gen2x360unit
from . import gen2xboxunit
from . import mesh as mesh_mod

PS2, XBOX, X360, PSP = "ps2", "xbox", "x360", "psp"

#: How each platform sizes and lays out the shared records. Offsets are from
#: the record; `count` is the struct code of `mn16NumMeshes`.
Layout = collections.namedtuple(
    "Layout", "platform object_record mesh_ptr mesh_count count materials_ptr "
              "collision_ptr instance_record slot instance_materials "
              "instance_flags flags_code instance_distances squared "
              "mesh_record")

LAYOUTS = {
    XBOX: Layout(XBOX, 96, 76, 80, "I", 84, 88,
                 112, 20, 92, 98, "h", 100, False, gen2xboxunit.MESH_RECORD),
    X360: Layout(X360, 112, 92, 96, "H", 100, 104,
                 224, 52, 188, 194, "B", 196, True, gen2x360unit.MESH_RECORD),
    PSP: Layout(PSP, 80, 64, 68, "I", 72, 76,
                304, 80, 272, 278, "h", 280, False, gen2pspunit.MESH_RECORD),
}

UNIT_MODULES = {XBOX: gen2xboxunit, X360: gen2x360unit, PSP: gen2pspunit}

#: `CB4StaticTrackData` words behind the prop types, per layout:
#: `(type count offset, its struct code, type array offset)`. Burnout 3's and
#: Legends' types are instance records; the others are `CB4StaticPropGeometry`.
PROP_FIELDS = {
    # Revenge and Dominator: mpaPropGeometry +60, mnNumPropTypes +64.
    (XBOX, "geometry"): (64, "I", 60),
    (X360, "geometry"): (64, "I", 60),
    (PSP, "geometry"): (176, "I", 172),
    # Burnout 3 and Legends: the i16 beside mn16NumInstances.
    (XBOX, "instance"): (54, "h", 60),
    (PSP, "instance"): (166, "h", 172),
}

#: Where Legends' header keeps the words `model.gen2b3props` reads on Burnout
#: 3: placement count, class bytes, matrices, per-unit counts, per-unit lists.
LEGENDS_PROP_WORDS = (176, 180, 184, 188, 192)

#: `CB4StaticPropGeometry`, PS2 order and PSP order: `(box, first mesh
#: pointer, second mesh pointer, materials, pieces, pivots, piece count)`.
PROP_GEOMETRY = {XBOX: (16, 48, 52, 68, 56, 60, 78),
                 X360: (16, 48, 52, 68, 56, 60, 78),
                 PSP: (0, 32, 36, 52, 40, 44, 62)}
PROP_GEOMETRY_RECORD = 80
#: `mpaMesh1` and `mpaMesh2` each address this many mesh references.
PROP_MESH_SLOTS = 2

#: `gen2pspunit.color_unity`'s answer, by header size: Legends, Dominator.
PSP_UNITY = {208: gen2pspunit.PLAIN_UNITY, 224: gen2pspunit.DOUBLED_UNITY}

XBOX_PLAIN_STRIDE = 20       # position, UV
XBOX_LIT_STRIDE = 24         # position, NORMPACKED3 normal, UV
PSP_PLAIN_STRIDE = 10        # Dominator's instances and props: no color


class NativeStaticError(gen2track.Gen2Error):
    """A mesh reference that does not satisfy its platform's own law."""


# ---------------------------------------------------------------- materials --
#: The native shader number -> `EB4TrackShader`. *Decoded*: over the 14,516
#: Xbox/PS2 pairs each native number meets exactly one PS2 shader, with no
#: exception; the same table fits every streamed mesh matched by its box on
#: Revenge Xbox 360 (1,594) and Dominator PSP (605). 11 occurs on Xbox 360
#: only. The numbers split `eTS_Prelit` and `eTS_Specular` by how they blend.
NATIVE_SHADERS = {0: 0, 1: 1, 2: 2, 3: 0, 4: 3, 5: 6, 6: 0, 7: 1, 8: 4, 9: 5,
                  10: 0, 11: 0}
NATIVE_WATER = 5
NATIVE_LINE_LIST = 4

#: Property bits. *Decoded* on the same pairs, no exception: bit 0 is set on
#: exactly the materials whose PS2 `ALPHA_1` blends (water apart), bit 1 on
#: exactly those whose PS2 `TEST_1` rejects a zero alpha. And *decoded* from
#: the code that reads them, `CB4TrackRenderer::SetMaterial` of the Xbox 360
#: prototype (2006-02-07, whose .pdb names it; image offset 0x164700; the same
#: in the six retail programs, `tools.x360rules`) and its
#: Burnout 3 Xbox twin (default.xbe file offset 0x29BD4): bit 0 turns blending
#: on (bit 12 source alpha, bit 13 additive), bit 1 rejects a zero alpha, bit 5
#: turns culling off, bit 9 scrolls the texture, bit 10 masks depth writes.
PROPERTY_BLEND = 0x1
PROPERTY_ALPHA_TEST = 0x2
#: **Bit 4 is the cut-out's alpha test, and its reference is not PS2's.** Xbox
#: 360 sets reference 0x40 for it and 0 for bit 1 alone. Xbox enables the test
#: for it and leaves the reference at the 0x40 its renderer restores (0x28F7F);
#: bit 1 is its texture unit's alpha kill. Every unblended cut-out of both sets
#: it, and so do a few blended ones; neither executable asks which. PS2 reaches
#: the same 0x40 another way, by the vertices' alpha
#: (`gen2track.Material.alpha_cutoff`). PSP's track state holds one constant for every tested material, greater
#: than 0x10 (GE command 0xDBFF1006, Legends prototype BOOT.BIN 0x5E298).
#: At a reference of 0 a filtered chain-link fence drew as a black sheet.
PROPERTY_CUTOUT = 0x10
CUTOUT_REFERENCE = {XBOX: 0x40, X360: 0x40}
PSP_REFERENCE = 0x10
PROPERTY_TWO_SIDED = 0x20
#: Set when the blend factor is the texture's alpha and clear when it is the
#: constant opacity (PS2 `ALPHA_1` C = As against C = FIX): 1,000 of 1,000
#: blended pairs outside water, line lists, and shader 7.
PROPERTY_TEXTURE_ALPHA = 0x8
#: The depth-write mask keeps its PS2 bit.
PROPERTY_MASK_Z = 0x400
#: Additive blending (PS2 `ALPHA_1` 0x48) on 8 of the 8 pairs that set it. Six
#: more PS2 materials add (0x48 or 0x68), two god-light cards and four animated
#: waters of Burnout 3, with no bit here that says so: those six blend.
PROPERTY_ADD = 0x2000

#: `alpha1` and `test1` are the GS words the native fields amount to, in the
#: vocabulary every consumer of a track material already reads. They are an
#: equivalence, not bytes of the file.
NativeMaterialState = collections.namedtuple(
    "NativeMaterialState",
    "shader transparency cutoff opacity mask_z_write alpha1 test1 platform")

GS_REPLACE = 0x64             # (Cs - Cd) * FIX + Cd
GS_BLEND_TEXTURE = 0x44       # (Cs - Cd) * As + Cd
GS_ADD_TEXTURE = 0x48         # Cs * As + Cd
GS_SUBTRACT_TEXTURE = 0x42    # Cd - Cs * As
GS_TEST_ALWAYS = 0x50003
GS_TEST_ALPHA = 0x5000D       # GREATER; the reference goes in from bit 4
GS_TEST_LINES = 0x5100A       # no alpha test, as on all 74 PS2 line lists


def material_state(shader, properties, opacity, platform=XBOX):
    """`NativeMaterialState` from a native record's own three fields.

    `opacity` is the f32 PS2 stores as `mu8Alpha_1FIX` / 128: equal on every
    blended pair but line lists, whose field is 0 on every platform. Water
    states no blend bit: its 60 blended PS2 counterparts all have a non-zero
    opacity and its 2 opaque ones have zero, so zero means opaque here
    (*inferred* from that split).
    """
    kind = NATIVE_SHADERS.get(shader, shader & gen2track.SHADER_MASK)
    # Bit 3 alone blends too, by the Xbox 360 code; only PSP sets it so.
    if properties & (PROPERTY_BLEND | PROPERTY_TEXTURE_ALPHA):
        mode = "BLEND"
    elif shader == NATIVE_WATER and opacity > 0.0:
        mode = "BLEND"
    elif properties & PROPERTY_ALPHA_TEST:
        mode = "MASK"
    else:
        mode = "OPAQUE"
    tested = bool(properties & PROPERTY_ALPHA_TEST)
    reference = PSP_REFERENCE if platform == PSP else (
        CUTOUT_REFERENCE[platform]
        if properties & PROPERTY_CUTOUT else 0)
    equation, fix = GS_REPLACE, 128
    if shader == NATIVE_LINE_LIST:
        equation = GS_SUBTRACT_TEXTURE
    elif mode == "BLEND":
        fix = max(0, min(255, int(opacity * 128.0)))
        if properties & PROPERTY_ADD:
            equation = GS_ADD_TEXTURE
        elif properties & PROPERTY_TEXTURE_ALPHA or shader == NATIVE_WATER:
            equation = GS_BLEND_TEXTURE
    return NativeMaterialState(
        kind, mode, (reference + 1) / 255.0 if tested else None, opacity,
        bool(properties & PROPERTY_MASK_Z), equation | fix << 32,
        GS_TEST_LINES if shader == NATIVE_LINE_LIST else
        GS_TEST_ALPHA | reference << 4 if tested else GS_TEST_ALWAYS, platform)


# ------------------------------------------------------------ mesh reference --
#: One resolved `CB4InstanceMesh`. `stride` is bytes a vertex; `extra` is the
#: PSP record's `gen2pspunit.PspMesh`.
SubMesh = collections.namedtuple(
    "SubMesh", "platform record vertices count stride indices n_indices extra")


def _u(blob, at, be):
    return struct.unpack_from(">I" if be else "<I", blob, at)[0]


def slot_present(blob, at, platform):
    """Is there a mesh reference at `at`? An empty slot is all zero."""
    size = LAYOUTS[platform].slot
    if at < 0 or at + size > len(blob):
        return False
    return any(blob[at:at + size])


def submesh(blob, at, platform):
    """The `CB4InstanceMesh` at `at`, or raise `NativeStaticError`.

    Each platform's reference states its extents twice, and both have to agree:
    Xbox's vertices end where its indices begin, Xbox 360 states byte sizes
    beside its counts, and a PSP command list draws exactly the vertex count.
    """
    n = len(blob)
    if platform == XBOX:
        common, data, lock, count, rel = struct.unpack_from("<5I", blob, at)
        if common != gen2xboxunit.VB_COMMON or lock:
            raise NativeStaticError("mesh reference opens 0x%08x, not a "
                                    "D3DVertexBuffer" % common, at)
        vb, ib = at + data, at + rel
        if not vb < ib or ib + 2 * count > n:
            raise NativeStaticError("vertices +%d and indices +%d do not "
                                    "follow each other inside the file"
                                    % (data, rel), at)
        used = 1 + max(struct.unpack_from("<%dH" % count, blob, ib) or (-1,))
        fits = [s for s in (XBOX_PLAIN_STRIDE, XBOX_LIT_STRIDE)
                if not (ib - vb) % s and s * used <= ib - vb]
        # An exact fit wins: a buffer of 120 bytes is whole at both sizes.
        fits.sort(key=lambda s: s * used != ib - vb)
        if not fits:
            raise NativeStaticError("%d vertex bytes hold %d indexed vertices "
                                    "at neither 20 nor 24 bytes each"
                                    % (ib - vb, used), at)
        return SubMesh(XBOX, at, vb, (ib - vb) // fits[0], fits[0], ib, count,
                       None)
    if platform == X360:
        w = struct.unpack_from(">12I2H", blob, at)
        common, size, data, icommon, isize, irel, count, tris = (
            w[0], w[4], w[5], w[6], w[10], w[11], w[12], w[13])
        if common != gen2x360unit.VB_COMMON or icommon != common:
            raise NativeStaticError("mesh reference opens 0x%08x and 0x%08x, "
                                    "not two D3DVertexBuffers"
                                    % (common, icommon), at)
        if size & ~3 != count * gen2x360unit.VERTEX_STRIDE:
            raise NativeStaticError("%d vertices against %d stated bytes"
                                    % (count, size & ~3), at)
        if isize & ~3 != 4 * (tris + 2):
            raise NativeStaticError("%d strip triangles against %d stated "
                                    "index bytes" % (tris, isize & ~3), at)
        vb, ib = at + data, at + irel
        if vb + (size & ~3) > n or ib + (isize & ~3) > n:
            raise NativeStaticError("a buffer runs past the file", at)
        return SubMesh(X360, at, vb, count, gen2x360unit.VERTEX_STRIDE, ib,
                       tris + 2, None)
    prim, count, vrel = struct.unpack_from("<3I", blob, at)
    offset = struct.unpack_from("<3f", blob, at + 16)
    scale = struct.unpack_from("<3f", blob, at + 32)
    crel, words = struct.unpack_from("<2I", blob, at + 68)
    vb, cl = at + vrel, at + crel
    stride = None
    for s in (gen2pspunit.VERTEX_STRIDE, PSP_PLAIN_STRIDE):
        if vb + (s * count + 3 & ~3) == cl:
            stride = s
            break
    if stride is None or not 0 < words < 4096 or cl + 4 * words > n:
        raise NativeStaticError("%d vertices at +%d do not end at the command "
                                "list, +%d, at 12 or 10 bytes each"
                                % (count, vrel, crel), at)
    m = gen2pspunit.PspMesh(0, at, prim, count, vb, cl, words, offset, scale,
                            None)
    host = _Host(blob, False, 0)
    if gen2pspunit.strips(host, m) is None:
        raise NativeStaticError("the command list does not draw exactly the "
                                "%d vertices" % count, at)
    return SubMesh(PSP, at, vb, count, stride, cl, words, m)


def build_submesh(blob, sub, name="mesh"):
    """A `SubMesh` as a `mesh.Mesh`, in the record's own object space.

    **No vertex colors, although Legends and Xbox 360 store a color word.** It
    is not the shape's light: each placement carries that (`CB4InstanceData`,
    whose tints agree with PS2's copy by copy). The word is one value over the
    whole mesh on 306 of 306 Legends references sampled, and on Xbox 360 a
    placeholder gray (64 or 77) or one copy's own tint, with a stray triangle
    of another value on some. Attaching it would paint every copy alike.
    """
    if sub.platform == PSP:
        g = gen2pspunit.build(
            _Host(blob, False, 0), sub.extra, name, stride=sub.stride,
            unity=PSP_UNITY.get(_u(blob, 24, False),
                                gen2pspunit.DOUBLED_UNITY))
        g.colors = []
        return g
    if sub.platform == X360:
        idx = struct.unpack_from(">%dI" % sub.n_indices, blob, sub.indices)
        verts, norms, uvs, _colors = gen2x360unit.vertices(
            blob, sub.vertices, range(sub.count))
        tris = gen2x360unit._strip(idx, sub.count)
        return mesh_mod.Mesh(
            name=name, vertices=verts,
            triangles=[mesh_mod.Triangle(a, b, c, 0) for a, b, c in tris],
            normals=norms, uvs=[uvs], color_unity=gen2x360unit.COLOR_UNITY)
    idx = struct.unpack_from("<%dH" % sub.n_indices, blob, sub.indices)
    from . import xboxmesh
    verts, norms, uvs = [], [], []
    for k in range(sub.count):
        at = sub.vertices + sub.stride * k
        verts.append(struct.unpack_from("<3f", blob, at))
        uvs.append(struct.unpack_from("<2f", blob, at + sub.stride - 8))
        if sub.stride == XBOX_LIT_STRIDE:
            norms.append(xboxmesh.unpack_normal(_u(blob, at + 12, False)))
    tris = xboxmesh.strip_triangles(idx, sub.count)
    return mesh_mod.Mesh(
        name=name, vertices=verts,
        triangles=[mesh_mod.Triangle(a, b, c, 0) for a, b, c in tris],
        normals=norms, uvs=[uvs], color_unity=gen2xboxunit.COLOR_UNITY)


class _Host(object):
    """The `blob`, `be`, `index` a unit reader asks for."""

    __slots__ = ("blob", "be", "index")

    def __init__(self, blob, be, index):
        self.blob = blob
        self.be = be
        self.index = index


class NativeInstanceMesh(object):
    """What `gen2track.Track.instance_meshes` returns for one slot here: the
    part of `TrackMesh` a consumer uses (`build`, `chunks`, `index`)."""

    __slots__ = ("index", "sub", "box", "_blob")

    def __init__(self, index, blob, sub, box=None):
        self.index = index
        self.sub = sub
        self.box = box              # the owner's (low, high)
        self._blob = blob

    @property
    def chunks(self):
        """`((offset, size), ...)`: the vertices, then the indices or the
        command list."""
        s = self.sub
        size = {XBOX: 2, X360: 4, PSP: 4}[s.platform] * s.n_indices
        return ((s.vertices, s.count * s.stride), (s.indices, size))

    @property
    def offset(self):
        return self.sub.vertices

    @property
    def size(self):
        return sum(n for _o, n in self.chunks)

    def build(self, endian="<"):
        return build_submesh(self._blob, self.sub, "mesh%d" % self.index)

    def outside_box(self, mesh=None):
        """Vertices outside the owner's box, by the shared box law."""
        if self.box is None:
            return 0
        g = mesh if mesh is not None else self.build()
        return gen2track.count_outside(
            g.vertices, self.box, gen2track.TrackMesh.BOX_TOLERANCE,
            gen2track.TrackMesh.BOX_FLOAT_STEPS, self._quantum())

    def _quantum(self):
        if self.sub.platform != PSP:
            return None
        return [gen2pspunit.QUANTUM_STEPS * abs(s) / gen2pspunit.POSITION_ONE
                for s in self.sub.extra.scale]


# ------------------------------------------------------------------ records --
class NativeInstance(gen2track.StaticInstance):
    """One `CB4StaticTrackInstance` of another platform.

    The attributes and the `binds` law are the PS2 class's; `mesh_slot`
    returns the slot's own address, since the reference sits there.
    """

    __slots__ = ("layout", "slots", "record_size")

    def __init__(self, index, offset, blob, layout):
        e = ">" if layout.platform == X360 else "<"
        self.index = index
        self.offset = offset
        self.layout = layout
        self.record_size = layout.instance_record
        self.box = struct.unpack_from(e + "8f", blob, offset)
        base = offset + gen2track.INSTANCE_MESH
        self.slots = tuple(base + layout.slot * k for k in range(3))
        present = [slot_present(blob, a, layout.platform) for a in self.slots]
        self.mesh, self.far_lod_mesh, self.env_map_lod_mesh = [
            (a if p else 0, 0) for a, p in zip(self.slots, present)]
        self.material, self.far_material, self.env_material = \
            struct.unpack_from(e + "3h", blob,
                               offset + layout.instance_materials)
        self.flags = struct.unpack_from(e + layout.flags_code, blob,
                                        offset + layout.instance_flags)[0]
        lod, stop, self.rotate_speed = struct.unpack_from(
            e + "3f", blob, offset + layout.instance_distances)
        if layout.squared:
            lod, stop = [math.sqrt(v) if v >= 0 else v for v in (lod, stop)]
        self.lod_switch, self.stop_draw = lod, stop

    def aabb(self):
        """`(low, high)`; the record stores max, then min."""
        return (self.box[4:7], self.box[0:3])

    def mesh_slot(self, slot):
        pair = (self.mesh, self.far_lod_mesh, self.env_map_lod_mesh)[slot]
        return (0, 0, pair[0]) if pair[0] else None


class NativeTrackObject(gen2track.StaticTrackObject):
    """One `CB4StaticTrackObject` of another platform, under the PS2 class's
    laws (`reads`, `material_array`) and with the PS2 class's attributes."""

    __slots__ = ("layout",)

    def __init__(self, kind, backdrop, index, offset, owner, blob, layout):
        be = layout.platform == X360
        e = ">" if be else "<"
        self.kind = kind
        self.backdrop = backdrop
        self.index = index
        self.offset = offset
        self.owner = owner
        self.layout = layout
        self.box_floats = struct.unpack_from(e + "16f", blob, offset)
        self.n_meshes = struct.unpack_from(e + layout.count, blob,
                                           offset + layout.mesh_count)[0]
        self.mesh_ptr = _u(blob, offset + layout.mesh_ptr, be)
        self.material_ptr = _u(blob, offset + layout.materials_ptr, be)
        self.collision_ptr = _u(blob, offset + layout.collision_ptr, be)

    def material_array(self, blob):
        """Absolute offset of `mpan16MaterialsUsed`, or None: the anchor
        whose array ends at the mesh array, rounded up to 16."""
        want, pad = self.mesh_array, self.MATERIAL_ALIGN
        for anchor in (self.owner, self.offset):
            a = anchor + self.material_ptr
            end = a + 2 * self.n_meshes
            if a >= 0 and (end + pad - 1) // pad * pad == want <= len(blob):
                return a
        return None


class _ObjectUnit(object):
    """A resident object, seen as the streaming unit its render object is.

    `blob` starts 16 bytes before the object, so the render object is at +80
    where the platform's unit reader looks; the view is not a copy.
    """

    __slots__ = ("blob", "be", "index", "base", "unity")

    def __init__(self, static, obj, be):
        self.unity = PSP_UNITY.get(_u(static, 24, be))
        self.base = obj.offset + gen2track.OBJECT_RENDER \
            - gen2track.UNIT_RENDER_OBJECT
        self.blob = memoryview(static)[self.base:]
        self.be = be
        self.index = obj.index


class NativeResidentMesh(object):
    """One `CB4TrackMesh` of a resident object, as `TrackMesh` is used."""

    __slots__ = ("index", "unit", "record", "_module")

    def __init__(self, unit, record, module):
        self.index = record.index
        self.unit = unit
        self.record = record
        self._module = module

    @property
    def chunks(self):
        """`((offset, size),)` of what this record alone addresses: its index
        list, or on PSP its vertices and its command list. The Xbox vertex
        buffer is the object's, not the mesh's."""
        r, base = self.record, self.unit.base
        if self._module is gen2pspunit:
            return ((base + r.vertices, gen2pspunit.VERTEX_STRIDE * r.count),
                    (base + r.commands, 4 * r.words))
        return ((base + r.indices, 2 * r.count),)

    @property
    def offset(self):
        return self.chunks[0][0]

    @property
    def size(self):
        return sum(n for _o, n in self.chunks)

    def aabb(self):
        return self.record.box

    def build(self, endian="<"):
        g = self._module.build(self.unit, self.record, "mesh%d" % self.index)
        if self._module is gen2pspunit:
            g.color_unity = self.unit.unity
        return g

    def outside_box(self, mesh=None):
        return self._module.outside_box(self.unit, self.record, mesh)


class NativePropGeometry(object):
    """One prop type: its box, its material, and its mesh references."""

    __slots__ = ("index", "offset", "box", "material", "far_material",
                 "env_material", "mesh1", "mesh2", "record_size", "pieces",
                 "pivots")

    def __init__(self, index, offset, box, materials, mesh1, mesh2, size,
                 pieces=(), pivots=()):
        self.index = index
        self.offset = offset
        self.box = box
        self.material, self.far_material, self.env_material = materials
        self.mesh1 = mesh1          # absolute addresses, near then far
        self.mesh2 = mesh2
        self.record_size = size
        self.pieces = pieces        # absolute addresses of the debris
        self.pivots = pivots        # (x, y, z) per piece

    def aabb(self):
        return (self.box[4:7], self.box[0:3])

    def __repr__(self):
        return "NativePropGeometry(%d, material %d)" % (self.index,
                                                        self.material)


# ----------------------------------------------------------------- platform --
#: A PS2 material states its depth test: `ZTE` 1 and `ZTST` GEQUAL in bits
#: 16-18 of `muTest1`, on 24,622 of 24,622 (`Material.depth_test`). The Xbox
#: record holds the opacity there, 0.0 to 1.0, whose bits 16-18 are never the
#: whole answer over a table, so the table decides rather than a record.
PS2_DEPTH_BITS = 5


def platform_of(track):
    """`"ps2"`, `"xbox"`, `"x360"`, or `"psp"`, read off the file.

    PSP and Xbox 360 have their own header (`gen2staticlayouts`). Burnout 3 and
    Revenge share theirs between PS2 and Xbox, so the material table is asked:
    a PS2 table states the GS depth test on every record, and an Xbox track's
    first texture opens with a D3D texture resource. A file that answers
    neither stays PS2, whose own laws then refuse what is not theirs.
    """
    named = (track.layout or {}).get("platform")
    if named:
        return named
    if track.be:
        return PS2
    base = _u(track.static, 8, False)
    n = max(track.n_materials, 0)
    if not n or base + 40 * n > len(track.static):
        return PS2
    for i in range(n):
        if (_u(track.static, base + 40 * i + 32, False) >> 16) & 7 \
                != PS2_DEPTH_BITS:
            break
    else:
        return PS2
    from . import gen23raster
    at = _u(track.static, 24, False)
    for i in range(max(track.n_textures, 0)):
        if at + 4 * i + 4 > len(track.static):
            break
        p = _u(track.static, at + 4 * i, False)
        if p:
            fam = gen23raster.family(track.static, p, False)
            return XBOX if fam == gen23raster.XBOX else PS2
    return PS2


# ------------------------------------------------------------------- reader --
class NativeStatic(object):
    """The resident records of one Xbox, PSP, or Xbox 360 `STATIC.DAT`."""

    def __init__(self, track, platform):
        self.track = track
        self.platform = platform
        self.layout = LAYOUTS[platform]
        self.blob = track.static
        self.be = track.be
        self.endian = ">" if track.be else "<"
        #: `[(what, index, reason)]`: every reference that was refused.
        self.refused = []

    # -- instances
    def instances(self):
        t = self.track
        base = _u(self.blob, t.instance_fields[1], self.be)
        out = []
        for i in range(max(t.n_instances, 0)):
            o = base + self.layout.instance_record * i
            if o + self.layout.instance_record > len(self.blob):
                break
            out.append(NativeInstance(i, o, self.blob, self.layout))
        return out

    def _reference(self, what, index, at, box):
        """`NativeInstanceMesh` at `at`, or None with the reason recorded."""
        try:
            sub = submesh(self.blob, at, self.platform)
        except (NativeStaticError, struct.error) as error:
            self.refused.append((what, index, str(error)))
            return None
        return NativeInstanceMesh(index, self.blob, sub, box)

    def instance_meshes(self, slot=0):
        out = {}
        for ins in self.instances():
            got = ins.mesh_slot(slot)
            if got is None:
                continue
            m = self._reference("instance", ins.index, got[2], ins.aabb())
            if m is not None:
                out[ins.index] = m
        return out

    # -- residents
    def resident_all(self, kind=None):
        blob, lay = self.blob, self.layout
        out = []
        for name, coff, poff in gen2track.RESIDENT_ARRAYS:
            if kind is not None and name != kind:
                continue
            n = max(gen2track._i16(blob, coff, self.be), 0)
            base = _u(blob, poff, self.be)
            for i in range(n):
                rec = base + gen2track.BACKDROP_RECORD * i
                if rec + gen2track.BACKDROP_RECORD > len(blob):
                    break
                ns = gen2track._i16(blob, rec, self.be)
                objs = rec + _u(blob, rec + 4, self.be)
                for j in range(max(ns, 0)):
                    o = objs + lay.object_record * j
                    if o + lay.object_record > len(blob):
                        break
                    out.append(NativeTrackObject(name, i, j, o, rec, blob,
                                                 lay))
        return out

    def resident_meshes(self, obj):
        """`[(NativeResidentMesh, material index or None)]`."""
        module = UNIT_MODULES[self.platform]
        unit = _ObjectUnit(self.blob, obj, self.be)
        mats = obj.material_array(self.blob)
        out = []
        for record in module.meshes(unit):
            if self.platform == PSP and gen2pspunit.strips(unit,
                                                           record) is None:
                self.refused.append((obj.label, record.index,
                                     "the command list does not draw exactly "
                                     "the record's vertices"))
                continue
            index = None
            if mats is not None:
                index = struct.unpack_from(self.endian + "H", self.blob,
                                           mats + 2 * record.index)[0]
                if not 0 <= index < self.track.n_materials:
                    index = None
            out.append((NativeResidentMesh(unit, record, module), index))
        return out

    # -- props
    def prop_kind(self):
        """`"instance"` where a type is an instance record (Burnout 3 and
        Legends), `"geometry"` where it is a `CB4StaticPropGeometry`."""
        return ("instance" if types_are_instances(self.track)
                else "geometry")

    def prop_types(self):
        """Every prop type, as `NativePropGeometry`, in type-index order."""
        kind = self.prop_kind()
        fields = PROP_FIELDS.get((self.platform, kind))
        if fields is None:
            return []
        coff, code, poff = fields
        n = struct.unpack_from(self.endian + code, self.blob, coff)[0]
        base = _u(self.blob, poff, self.be)
        if not base or not 0 < n < 4096:
            return []
        out = []
        for i in range(n):
            if kind == "instance":
                size = self.layout.instance_record
                o = base + size * i
                if o + size > len(self.blob):
                    break
                r = NativeInstance(i, o, self.blob, self.layout)
                near = [a if p[0] else 0 for a, p in zip(
                    r.slots, (r.mesh, r.far_lod_mesh))]
                out.append(NativePropGeometry(
                    i, o, r.box, (r.material, r.far_material, r.env_material),
                    near, [], size))
                continue
            o = base + PROP_GEOMETRY_RECORD * i
            if o + PROP_GEOMETRY_RECORD > len(self.blob):
                break
            box, m1, m2, mat, pc, pv, pn = PROP_GEOMETRY[self.platform]
            slots = []
            for at in (m1, m2):
                rel, = struct.unpack_from(self.endian + "i", self.blob, o + at)
                here = []
                for k in range(PROP_MESH_SLOTS):
                    a = o + rel + self.layout.slot * k
                    here.append(a if rel > 0 and slot_present(
                        self.blob, a, self.platform) else 0)
                slots.append(here)
            count = self.blob[o + pn]
            first, pivots = struct.unpack_from(self.endian + "i", self.blob,
                                               o + pc) + struct.unpack_from(
                self.endian + "i", self.blob, o + pv) if count else (0, 0)
            if count and not 0 < o + pivots <= len(self.blob) - 16 * count:
                self.refused.append(("prop pieces", i, "%d pivots at %d run "
                                     "past the file" % (count, o + pivots)))
                count = 0
            out.append(NativePropGeometry(
                i, o, struct.unpack_from(self.endian + "8f", self.blob,
                                         o + box),
                struct.unpack_from(self.endian + "3h", self.blob, o + mat),
                slots[0], slots[1], PROP_GEOMETRY_RECORD,
                [o + first + self.layout.slot * k for k in range(count)],
                [struct.unpack_from(self.endian + "3f", self.blob,
                                    o + pivots + 16 * k)
                 for k in range(count)]))
        return out

    def prop_pieces(self, prop):
        """`[(NativeInstanceMesh, pivot)]`: the debris a prop type throws."""
        out = []
        for at, pivot in zip(prop.pieces, prop.pivots):
            m = self._reference("prop piece", prop.index, at, None)
            if m is not None:
                out.append((m, pivot))
        return out

    def prop_mesh(self, prop, slot=0, second=False):
        """The mesh a prop type draws (`mpaMesh1`'s near entry), or None."""
        at = (prop.mesh2 if second else prop.mesh1)
        if slot >= len(at) or not at[slot]:
            return None
        return self._reference("prop", prop.index, at[slot], prop.aabb())


# -------------------------------------------------------------------- props --
#: One placed prop. `matrix` is the 16 floats of its `CB4InstanceData`, whose
#: fourth lanes are the tint (`colour`), not part of the transform. `unit` is
#: the streaming hull that lists it where the file says so (Burnout 3 and
#: Legends), else None. `state` is `CB4PropInstance.mu8PropState`, else 0, and
#: `detour` marks a prop past `mu16NumTrackProps`, which a route swaps in.
PropPlacement = collections.namedtuple(
    "PropPlacement", "index type_index matrix colour unit state detour")


def types_are_instances(track):
    """Are prop types instance records (Burnout 3, Legends), with the copies
    in the same file, rather than `CB4StaticPropGeometry`?"""
    return (track.version <= gen2track.B3_MAX_STATIC_VERSION
            and track.header_size != 224)


def intact_props(track):
    """`{type index: [(Mesh, material index)]}` for the undamaged state.

    A type whose reference is empty or refused maps to `[]`, so a caller can
    tell a declared type from an absent one.
    """
    native = track.native
    if native is None:
        return {}
    out = {}
    for prop in native.prop_types():
        out[prop.index] = []
        m = native.prop_mesh(prop)
        if m is None:
            continue
        g = m.build()
        g.name = "prop%d" % prop.index
        if g.vertices and g.triangles:
            out[prop.index].append((g, prop.material))
    return out


#: Everything one prop type can look like: `intact` and `broken` are
#: `(Mesh, material index)` or None, `pieces` is `[(Mesh, material index,
#: pivot)]`.
PropShapes = collections.namedtuple("PropShapes", "intact broken pieces")


def prop_shapes(track):
    """`{type index: PropShapes}` on every platform, PS2 included.

    Burnout 3's and Legends' types are instance records, which have neither a
    broken shape nor debris. The debris draws with the third material slot,
    which is the type's own material wherever there is debris.
    """
    endian = ">" if track.be else "<"
    out = {}

    def shape(mesh, material, name):
        if mesh is None:
            return None
        g = mesh.build(endian)
        g.name = name
        return (g, material) if g.vertices and g.triangles else None

    if track.native is None and types_are_instances(track):
        from . import gen2b3props
        for r in gen2b3props.solve(track.static).type_records():
            out[r.index] = PropShapes(shape(
                track.instance_mesh(r), r.material, "prop%d" % r.index),
                None, [])
        return out
    for prop in track.prop_geometry():
        n = prop.index
        pieces = []
        for k, (mesh, pivot) in enumerate(track.prop_pieces(prop)):
            got = shape(mesh, prop.env_material, "prop%d/piece%d" % (n, k))
            if got is not None:
                pieces.append(got + (pivot,))
        out[n] = PropShapes(
            shape(track.prop_mesh(prop), prop.material, "prop%d" % n),
            shape(track.prop_mesh(prop, broken=True), prop.material,
                  "prop%d/broken" % n), pieces)
    return out


def prop_placements(track, propinst=None):
    """`[PropPlacement]` of every prop the track places, on every platform.

    `propinst` is the sibling `PROPINST.DAT` (Revenge and Dominator); Burnout 3
    and Legends list theirs in `STATIC.DAT` and ignore it.
    """
    if types_are_instances(track):
        from . import gen2b3props
        table = gen2b3props.solve(track.static)
        return [PropPlacement(p.index, p.type_index, p.matrix, p.tint, p.unit,
                              0, False) for p in table.placements()]
    if not propinst:
        return []
    from . import props as props_mod
    data = props_mod.solve(propinst)
    out = []
    for p in data.props():
        m = data.matrix(p.matrix_index)
        if m is None:
            continue
        out.append(PropPlacement(p.index, p.type_index, m, (m[3], m[7], m[11]),
                                 None, p.state, p.index >= data.n_track_props))
    return out
