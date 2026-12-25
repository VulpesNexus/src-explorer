"""
srcsdk.model.xboxmesh — Xbox render data to a `mesh.Mesh`.

The Xbox counterpart of `model.ps2mesh`, and deliberately its sibling rather
than a branch inside it: PS2 records a **DMA chain** the VU walks, Xbox stores
an ordinary **vertex buffer plus a u16 index buffer**, and those are two
representations rather than two dialects of one.

The layout, measured (`MIGRATION_DEPENDENCY_GRAPH.md` N2/N3/N6):

    car   vertex   40 bytes   position 3f | packed normal | position 3f |
                              packed normal | UV 2f

**A Burnout 2 Xbox WORLD mesh has no single element, and its layout is not
chosen by its stride** (corrected 2026-10-11, external-recompilation harvest,
lane b2xworld). The retail executable chooses it per material: the streamed
world draws each material slot's meshes through the pipeline object that the
slot's `PSSMaterial.mxProperties` selects, and that pipeline's vertex
declaration fixes the element. `WORLD_PIPELINES` is that chain and
`LAYOUTS` the elements; `world_layout_for` applies it. Superseded wording,
kept so the old search can be re-run: *"world vertex 24 bytes position 3f |
packed normal | UV 2f"* -- the 24-byte world element is position | UV |
D3DCOLOR, and one world in three also holds 28-, 20- and 16-byte elements.

**40 = 24 + 16, and the difference is a morph pair.** A car deforms when it
crashes and carries a second pose; a world does not and carries one. That single
relation is why one module serves both: `stride` selects the element and
everything else is shared.

Topology is a **triangle strip with degenerate stitching**, established three
ways: 8 of 9 index counts are not divisible by 3, so a triangle list is
arithmetically impossible; edges shared by exactly two faces run 57.2% under the
strip reading against 2.0% under the list; and the degenerate runs are short and
regular (1 and 4), which is what a stitch looks like. Triangle *edge length* does
not discriminate the two — the list reading is a subset of the strip's triangles
-- and that dead end is recorded in the graph so it is not retried.

The packed normal at +12 (and +28 on a car) is **11:11:10 signed**, Direct3D 8's
`NORMPACKED3` — see `unpack_normal`, which was settled by unit length rather
than by naming. Each pose carries its own, which is why the 40-byte element has
two packed words and not one.

Nothing in the car element is now undecoded. Vertex **colors** are absent from
it rather than unread: 40 = 12 + 4 + 12 + 4 + 8 leaves no room for one.
(Superseded 2026-10-11: this paragraph also said *"the world's 24 = 12 + 4 + 8
likewise"*. A world element does carry the prelit colour -- see `LAYOUTS`.)

Stdlib-only.
"""
import math
import struct

#: Vertex element sizes, by what the asset is rather than by which file it came
#: from. A caller passes the stride it measured; these name the two the corpus
#: contains so a reader does not have to.
#:
#: **`WORLD_STRIDE` is a car-path constant despite its name**: `solve_stride`
#: uses it for the 24-byte car WHEEL element and `codecs.bgvxbox` borrows it as
#: the Burnout 3/Revenge vehicle element. Neither is a Burnout 2 world element
#: (2026-10-11); the world path keys on `LAYOUTS` through `world_layout_for` and
#: never reads this value. Kept, with its value, so those two readers are
#: byte-for-byte unchanged.
WORLD_STRIDE = 24
CAR_STRIDE = 40

#: Where the position sits in both elements. It is the first field of every
#: Xbox vertex measured, on 269,379 car vertices and 425 world objects.
OFF_POSITION = 0

#: The second pose, present only in the 40-byte element.
OFF_MORPH_POSITION = 16

#: The packed normal follows each position.
OFF_NORMAL = 12
OFF_MORPH_NORMAL = 28


def unpack_normal(word):
    """One packed normal word → a unit float triple.

    **11:11:10 signed**, which is Xbox Direct3D 8's `NORMPACKED3`. Decided by
    unit length, not by naming: over a whole object the magnitudes come out at
    **mean 0.999, range 0.998-1.000, 100% within 0.95-1.05**, while 10:10:10
    scores 8%, and reading the word as signed bytes scores 15% and 13%. A
    normal is the one quantity whose correctness is self-evident, and that is
    what settled it.
    """
    x = word & 0x7FF
    y = (word >> 11) & 0x7FF
    z = (word >> 22) & 0x3FF
    if x >= 0x400:
        x -= 0x800
    if y >= 0x400:
        y -= 0x800
    if z >= 0x200:
        z -= 0x400
    return (x / 1023.0, y / 1023.0, z / 511.0)


def normals(blob, offset, count, stride, base=OFF_NORMAL):
    """`[(x, y, z)]` from the packed normal of each element."""
    out = []
    for i in range(count):
        at = offset + i * stride + base
        if at + 4 > len(blob):
            break
        out.append(unpack_normal(struct.unpack_from("<I", blob, at)[0]))
    return out

#: UV is the last field, so its offset follows from the stride.
def _uv_offset(stride):
    return stride - 8


def positions(blob, offset, count, stride, base=OFF_POSITION):
    """`[(x, y, z)]` read straight out of the vertex buffer.

    Never raises on a short buffer: it returns what it could read, and the
    caller decides whether a truncated mesh is worth showing. A decoder that
    raises here would take a whole car down for one bad object.
    """
    out = []
    for i in range(count):
        at = offset + i * stride + base
        if at + 12 > len(blob):
            break
        out.append(struct.unpack_from("<3f", blob, at))
    return out


def uvs(blob, offset, count, stride):
    """`[(u, v)]`, or `[]` when the buffer is short.

    **V is stored negated.** Measured range on `COUPECS` object 0 is
    u 0.25..0.98 and v -0.99..-0.51, and it is passed through unchanged: this
    module reports what the file holds, and any flip belongs to the consumer
    that knows which convention it wants.
    """
    out = []
    off = _uv_offset(stride)
    for i in range(count):
        at = offset + i * stride + off
        if at + 8 > len(blob):
            break
        out.append(struct.unpack_from("<2f", blob, at))
    return out


def indices(blob, offset, count):
    """The u16 index buffer as a tuple, clipped to the file."""
    n = min(count, max(0, (len(blob) - offset) // 2))
    if n <= 0:
        return ()
    return struct.unpack_from("<%dH" % n, blob, offset)


def strip_triangles(idx, vertex_count, material=0):
    """Triangle-strip indices → `[(a, b, c)]`, degenerates dropped.

    Winding alternates with position in the strip, which is what every strip
    renderer does and what keeps face normals consistent. A triangle naming a
    vertex the buffer does not contain is dropped rather than clamped — an
    out-of-range index is a decode defect and silently repairing it would hide
    exactly what this module exists to expose.
    """
    out = []
    for i in range(len(idx) - 2):
        a, b, c = idx[i], idx[i + 1], idx[i + 2]
        if a == b or b == c or a == c:
            continue                      # stitch: zero-area, never drawn
        if max(a, b, c) >= vertex_count:
            continue
        out.append((a, c, b) if (i & 1) else (a, b, c))
    return out


def build_mesh(blob, vertex_offset, index_offset, index_count, stride,
               name="mesh", materials=()):
    """One Xbox render object → a `mesh.Mesh`.

    `index_count` is what the record states. The vertex count is **derived from
    the indices** rather than read from a field, because `max(index) + 1` is the
    definition of how many vertices a draw uses and it needs no second witness:
    it is what established the 40-byte stride in the first place, by making
    `(next buffer - this buffer) / (max + 1)` come out at exactly 40.00.
    """
    from . import mesh as mesh_mod

    idx = indices(blob, index_offset, index_count)
    if not idx:
        return mesh_mod.Mesh(name=name, materials=list(materials))
    count = max(idx) + 1

    verts = positions(blob, vertex_offset, count, stride)
    if len(verts) < count:
        count = len(verts)
    tris = [mesh_mod.Triangle(a, b, c, 0 if materials else None)
            for (a, b, c) in strip_triangles(idx, count)]

    uv = uvs(blob, vertex_offset, count, stride)
    norm = normals(blob, vertex_offset, count, stride)
    morph = []
    if stride == CAR_STRIDE:
        second = positions(blob, vertex_offset, count, stride,
                           base=OFF_MORPH_POSITION)
        second_n = normals(blob, vertex_offset, count, stride,
                           base=OFF_MORPH_NORMAL)
        if len(second) == count:
            # Pose 0 is the base, so the file's second pose is target 1 --
            # `model.mesh.MorphTarget`'s own convention. Each pose carries its
            # own normals, which is why the element has two packed words.
            morph = [mesh_mod.MorphTarget(None, verts, norm),
                     mesh_mod.MorphTarget(None, second, second_n)]

    return mesh_mod.Mesh(name=name, vertices=verts, triangles=tris,
                         normals=norm, uvs=[uv] if uv else [],
                         materials=list(materials), morph_targets=morph)


#: The element sizes the corpus contains, widest first so a 40 that also fits
#: at 24 is reported as 40 rather than the other way round.
CANDIDATE_STRIDES = (CAR_STRIDE, WORLD_STRIDE)


def solve_stride(blob, offset, count, bounds=None, threshold=0.99, limit=None):
    """Which element size this buffer uses, or None if neither fits.

    **Solved per object, never assumed** — the same discipline
    `codecs.pss._solve_stride` already applies to instance records, and for the
    same reason: a stride taken on faith is how one platform's layout gets read
    into another's file.

    The corpus needs it. A car body is 40 bytes because it carries a morph pair
    for crash deformation; **a wheel is 24, because a wheel does not crumple**.
    Assuming 40 for everything on a car left 14 of 22 wheel objects undecoded
    and silently mis-read the other 8.

    Two tests, in order of strength.

    **1. The buffer span, where the caller knows it.** `limit` is how many bytes
    are available before the next buffer starts. `count * stride` must fit, and
    the stride that fills it is the one the file used — this is the arithmetic
    that produced `40.00` exactly and it admits no ties.

    **2. Membership of a declared volume.** Measured separation at 0.99 over the
    Xbox cars: wheels fit **only** 24 (22 of 22) and bodies fit **only** 40 (185
    of 188). Shadows fit **both** (44 of 44) — they are small and flat, so both
    readings stay in bounds, which is exactly the case test 1 exists to settle.
    """
    fits = []
    for stride in CANDIDATE_STRIDES:
        if offset + count * stride > len(blob):
            continue
        if limit is not None and count * stride > limit:
            continue
        if looks_like_vertex_buffer(blob, offset, count, stride,
                                    bounds) >= threshold:
            fits.append(stride)
    if not fits:
        return None
    if len(fits) > 1 and limit is not None:
        # Both readings are plausible: take the one that accounts for the span
        # rather than leaving most of it unexplained.
        return max(fits, key=lambda s: count * s)
    return fits[0]


def looks_like_vertex_buffer(blob, offset, count, stride, bounds=None):
    """Does this region read as positions? The oracle the layout was found with.

    `bounds` is `((inf), (sup))` — the asset's own declared extent. Where it is
    given, membership of it is the test: at the true stride the car files score
    **100.00%** and every wrong stride scores 50–66%, which is a wide enough
    separation to be a decision procedure rather than a hint.
    """
    pts = positions(blob, offset, count, stride)
    if not pts:
        return 0.0
    if bounds is None:
        ok = sum(1 for p in pts if all(-1e5 < v < 1e5 for v in p))
        return ok / float(len(pts))
    lo, hi = bounds
    pad = [(hi[i] - lo[i]) * 0.01 + 0.02 for i in range(3)]
    ok = sum(1 for p in pts
             if all(lo[i] - pad[i] <= p[i] <= hi[i] + pad[i] for i in range(3)))
    return ok / float(len(pts))


def is_morph_pair_buffer(blob, offset, count, owner_limit):
    """The complete used 40-byte prefix has two normal fields and finite poses.

    owner_limit bounds USED elements, not an inferred allocation. The caller
    supplies independent native image/index/other vertex owners. Padding after
    the used prefix remains unknown and does not participate in this proof.
    """
    end = offset + count * CAR_STRIDE
    if count <= 0 or offset < 0 or owner_limit is None or end > owner_limit or end > len(blob):
        return False
    ns = [normals(blob, offset, count, CAR_STRIDE, base) for base in (12, 28)]
    ps = [positions(blob, offset, count, CAR_STRIDE, base) for base in (0, 16)]
    uv = uvs(blob, offset, count, CAR_STRIDE)
    unit = all(len(array) == count and all(.995 <= sum(v*v for v in p)**.5 <= 1.005
               for p in array) for array in ns)
    finite = all(len(array) == count and all(math.isfinite(v) and abs(v) < 1e5
                 for p in array for v in p) for array in ps + [uv])
    return unit and finite


# ---------------------------------------------------------------------------
# Named element layouts, and the Burnout 2 world's per-material selector.
# (2026-10-11, external-recompilation harvest: lanes b2xworld and b2-media.)
# ---------------------------------------------------------------------------
#: Byte offsets of each field in an element, or None where the element has no
#: such field. `primitive` is how the executable draws the index list.
#:
#: The **world** rows are the retail executable's own vertex declarations
#: (Burnout 2 NTSC-U `default.xbe`, sha256 b5207c40..., same-build direct
#: addresses), decoded token by token and each bound to the pipeline object
#: `WORLD_PIPELINES` names:
#:
#:     world24  decl 0x2C4FA0 / 0x2C51D4   FLOAT3 v0 | FLOAT2 v9 | D3DCOLOR v3
#:     world28  decl 0x2C5258   FLOAT3 v0 | NORMPACKED3 v2 | FLOAT2 v9 | D3DCOLOR v3
#:     water28  decl 0x2C5178   FLOAT1 v12 | FLOAT3 v0 | FLOAT2 v9 | D3DCOLOR v3
#:     world20  decl 0x2C5218   FLOAT3 v0 | NORMPACKED3 v2 | D3DCOLOR v3
#:     world16  decl 0x2C5088   FLOAT3 v0 | D3DCOLOR v3        (drawn as a LINELIST)
#:     instance20  decl 0x2C5034   FLOAT3 v0 | FLOAT2 v9
#:     lit24       decl 0x2C4FE8   FLOAT3 v0 | FLOAT2 v9 | NORMPACKED3 v2
#:
#: The last two are the placed objects of the static world (2026-12-23), drawn
#: through members +0x68 and +0x4C of the same static world object; see
#: `RESIDENT_LAYOUTS`.
#: The stride is the declaration's own sum: `CXboxPipeline` stores it at
#: pipeline+8 (0x000D8410 sums the token sizes) and the draw passes it to
#: `SetStreamSource` (0x000C5550 -> 0x00215100). water28's leading FLOAT1
#: (register v12) is carried by no field here: its meaning is unmeasured.
#: D3DCOLOR is stored B, G, R, A.
#:
#: The **car40 / wheel24 / pnu24** rows are lane b2-media's measurements,
#: carried unchanged so its `codecs/rcx.py` change composes with this one; this
#: module's own car path (`build_mesh` with a stride) is untouched by them.
LAYOUTS = {
    #           position, normal, uv, color, crash-pose position, crash normal
    "car40": dict(stride=40, position=16, normal=28, uv=32, color=None, crash=0,
                  crash_normal=12, primitive="strip"),
    "wheel24": dict(stride=24, position=0, normal=20, uv=12, color=None,
                    crash=None, crash_normal=None, primitive="strip"),
    "pnu24": dict(stride=24, position=0, normal=12, uv=16, color=None,
                  crash=None, crash_normal=None, primitive="strip"),
    "world24": dict(stride=24, position=0, normal=None, uv=12, color=20,
                    crash=None, crash_normal=None, primitive="strip"),
    "world28": dict(stride=28, position=0, normal=12, uv=16, color=24,
                    crash=None, crash_normal=None, primitive="strip"),
    "water28": dict(stride=28, position=4, normal=None, uv=16, color=24,
                    crash=None, crash_normal=None, primitive="strip"),
    "world20": dict(stride=20, position=0, normal=12, uv=None, color=16,
                    crash=None, crash_normal=None, primitive="strip"),
    "world16": dict(stride=16, position=0, normal=None, uv=None, color=12,
                    crash=None, crash_normal=None, primitive="lines"),
    "instance20": dict(stride=20, position=0, normal=None, uv=12, color=None,
                       crash=None, crash_normal=None, primitive="strip"),
    "lit24": dict(stride=24, position=0, normal=20, uv=12, color=None,
                  crash=None, crash_normal=None, primitive="strip"),
}

#: The smallest world element. Only a structural lower bound for accepting an
#: indexed record before its material is known -- never a layout.
MIN_WORLD_STRIDE = min(LAYOUTS[k]["stride"] for k in
                       ("world24", "world28", "water28", "world20", "world16"))

#: **The selector.** `PSSMaterial.mxProperties` tested in the executable's own
#: order; the first mask that intersects picks the pipeline, and the pipeline
#: fixes the element. Read off the retail streamed-world draw (0x00090A50 and
#: its reverse twin 0x00090BC0): per material slot it fetches `mxProperties`
#: through 0x0008D1A0 (`&mpMaterials[slot]`, 52-byte records, +16), then hands
#: every mesh `maPVSlist` names for that slot to one pipeline object of the
#: static world (globals 0x004B86B0, 0x004B8690, 0x004B8660, 0x004B8670,
#: 0x004B8650, 0x004B8640 = members +0x100, +0xE0, +0xB0, +0xC0, +0xA0, +0x90,
#: whose initializers 0x0008BB50 calls in that order with the declarations
#: above). The 2003-03-28 RF prototype `default.xbe` (c656d81b...) has the
#: same six masks in the same order (0x000CFAF5..0x000CFBFB) and byte-identical
#: declarations (cross-build correlated). A material matching none of them is
#: **not drawn** by that loop, so its meshes have no layout to give.
WORLD_PIPELINES = (
    (0x08000200, "world24"),
    (0xFC004A00, "world24"),
    (0x03E00000, "world28"),
    (0x00100000, "water28"),
    (0x00080000, "world20"),
    (0x00008000, "world16"),
)


def world_layout_for(properties):
    """The `LAYOUTS` key a Burnout 2 Xbox world material draws with, or None.

    None means the retail draw loop selects no pipeline for this material, and
    a mesh wearing it is refused rather than read through a guessed element.
    """
    if properties is None:
        return None
    for mask, layout in WORLD_PIPELINES:
        if properties & mask:
            return layout
    return None


#: The element of an object the static world **places** rather than bakes, by
#: the array that declares it. The kind decides and the material does not: the
#: retail draw loop (0x00091030) binds member +0x68, whose initializer 0x000C3910
#: names declaration 0x2C5034, for `mpInstances`, and member +0x4C, whose
#: initializer 0x000C3090 names 0x2C4FE8, for `mpLitInstances` [observed, retail
#: NTSC-U]. `mpPropObjects` holds the 24-byte element too: on all 342 prop
#: objects of the 90 held `.pss` the span to the next buffer is 24 x (max index
#: + 1), as it is on the 126 lit objects, and it is 20 x on the 1,295 instances
#: [observed].
RESIDENT_LAYOUTS = {"instance": "instance20", "lit_instance": "lit24",
                    "prop": "lit24"}


def resident_layout_for(kind, properties):
    """The `LAYOUTS` key of one static-world object, or None.

    A placed object takes its array's element (`RESIDENT_LAYOUTS`). The sky,
    the backdrops, the water, and the chevrons are world geometry and take the
    element their material selects, exactly as a streamed mesh does.
    """
    return RESIDENT_LAYOUTS.get(kind) or world_layout_for(properties)


#: A D3DCOLOR that leaves the texture unchanged. Every world and clump pipeline
#: sets the first texture stage's color operation to MODULATE2X, so the pixel is
#: `2 * texel * color / 255`: retail Burnout 2 writes `D3DTSS_COLOROP = 5` in its
#: material setup (0x0008D1A0) and retail Burnout 1 in its world setup
#: (0x0009D80B) [observed]. The same vertices carry the same bytes on PlayStation
#: 2, where unity is 128.
COLOUR_UNITY = 127.5


def colours(blob, offset, count, stride, base):
    """`[(r, g, b, a)]` from a D3DCOLOR (stored B, G, R, A) at `base`."""
    out = []
    for i in range(count):
        at = offset + i * stride + base
        if at + 4 > len(blob):
            break
        b, g, r, a = blob[at:at + 4]
        out.append((r, g, b, a))
    return out


def line_segments(idx, vertex_count):
    """A LINELIST index buffer -> `[(a, b)]`, pairs naming absent vertices dropped."""
    out = []
    for i in range(0, len(idx) - 1, 2):
        a, b = idx[i], idx[i + 1]
        if a != b and max(a, b) < vertex_count:
            out.append((a, b))
    return out


def build_layout_mesh(blob, vertex_offset, index_offset, index_count, layout,
                      name="mesh", materials=()):
    """`build_mesh` for a named element layout (`LAYOUTS`) rather than a stride."""
    from . import mesh as mesh_mod
    spec = LAYOUTS[layout]
    stride = spec["stride"]
    idx = indices(blob, index_offset, index_count)
    if not idx:
        return mesh_mod.Mesh(name=name, materials=list(materials))
    count = max(idx) + 1
    verts = positions(blob, vertex_offset, count, stride, base=spec["position"])
    count = min(count, len(verts))
    verts = verts[:count]
    tris, segs = [], []
    if spec["primitive"] == "lines":
        segs = line_segments(idx, count)
    else:
        tris = [mesh_mod.Triangle(a, b, c, 0 if materials else None)
                for (a, b, c) in strip_triangles(idx, count)]
    uv = []
    if spec["uv"] is not None:
        for i in range(count):
            at = vertex_offset + i * stride + spec["uv"]
            if at + 8 > len(blob):
                break
            uv.append(struct.unpack_from("<2f", blob, at))
    norm = (normals(blob, vertex_offset, count, stride, base=spec["normal"])
            if spec["normal"] is not None else [])
    cols = (colours(blob, vertex_offset, count, stride, spec["color"])
            if spec["color"] is not None else [])
    morph = []
    if spec["crash"] is not None:
        crash = positions(blob, vertex_offset, count, stride, base=spec["crash"])
        crash_n = normals(blob, vertex_offset, count, stride,
                          base=spec["crash_normal"])
        if len(crash) == count:
            # Target 0 is the authored (+16) pose, target 1 the stored crash
            # pose (+0); `model.mesh.MorphTarget`'s own convention (b2-media).
            morph = [mesh_mod.MorphTarget(None, verts, norm),
                     mesh_mod.MorphTarget(None, crash, crash_n)]
    return mesh_mod.Mesh(name=name, vertices=verts, triangles=tris,
                         segments=segs, normals=norm, uvs=[uv] if uv else [],
                         colors=cols, materials=list(materials),
                         color_unity=COLOUR_UNITY if cols else None,
                         # Direct3D interpolates the diffuse register with
                         # perspective, unlike the GS [inferred, platform].
                         color_interpolation="perspective" if cols else None,
                         morph_targets=morph)
