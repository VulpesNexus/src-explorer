"""
srcsdk.model.mesh — format-agnostic geometry (L2).

Deliberately not "a RenderWare geometry". A `.dff` clump, a `.bgd` track block
and a `.rcx` car will all eventually produce Mesh/Scene objects, and the 3D
viewport, the OBJ exporter and any future Blender bridge consume *this* type --
so each new geometry format costs one decoder, not one more viewer.

Coordinates are kept exactly as they came out of the file. No axis flipping, no
unit scaling, no triangulation cleverness. If a mesh looks wrong the fault is
locatable in the decoder rather than smeared across a transform nobody wrote
down.

Stdlib-only.
"""
import collections
import copy
import math
from ..core.counts import counted

Triangle = collections.namedtuple("Triangle", "a b c material")

#: The scale of a vehicle mesh's own opacity (`mu8SourceOpacity` and
#: `mu8CurrentOpacity`, `codecs.bgvmodel`). **A different field from
#: `mu8Alpha` and on a different scale**, and writing `carbuild.ALPHA_DRAWN`
#: into it is what made the first authored car draw see-through: 100/128 is
#: 78% opaque, over the whole vehicle.
#:
#: Measured over 67 retail Burnout 3 vehicles, 6,893 meshes: a **non-glass**
#: mesh is 128 on 6,040 of 6,077, and the 37 exceptions are 82, 77 and 72. So
#: 128 is opaque and the field is a 0..128 fraction, not a 0..100 one.
OPAQUE_OPACITY = 128

# One alternate pose of a mesh. Burnout 2 animates geometry with these rather
# than with bones — there is no RpSkin, no RpHAnim and no bone type anywhere in
# the Aug 5 DWARF's 33,118 types, so a skeleton has nothing to represent.
#: One alternate pose. `vertices` and `normals` are always absolute, so every
#: consumer reads a pose the same way whatever the file stored.
#:
#: **`deltas` and `normal_deltas` are the serialized form, and they exist
#: because the absolute pose is lossy for PS2.** A Burnout 2 car stores its
#: damaged pose as `clamp(trunc((target2 - target1) * 127.0), -127, 127)` --
#: three signed bytes per vertex, a 1/127 m quantum and a +-1 m clamp, stated
#: by `_RaceCarInstanceCode` at `0x001E1624`. Recomputing those bytes from a
#: float pose means re-deriving the engine's own truncation and hoping it
#: matches; keeping them means a writer re-emits exactly what it read.
#:
#: Empty on a platform that stores the pose absolutely — Xbox's 40-byte
#: element carries two real positions, and a `.dff` morph target is a full
#: vertex array. **Empty means "stored absolutely", never "no damage".**
MorphTarget = collections.namedtuple(
    "MorphTarget", "sphere vertices normals deltas normal_deltas")
MorphTarget.__new__.__defaults__ = ((), ())


class Mesh(object):
    """One indexed triangle mesh in its own object space."""

    __slots__ = ("name", "vertices", "triangles", "normals", "uvs", "colors",
                 "materials", "morph_targets", "segments", "color_unity", "draw_state", "color_interpolation", "draw_batches")

    def __init__(self, name="mesh", vertices=None, triangles=None,
                 normals=None, uvs=None, colors=None, materials=None,
                 morph_targets=None, segments=None, color_unity=None, draw_state=None,
                 color_interpolation=None, draw_batches=()):
        self.name = name
        self.draw_state = draw_state
        self.vertices = vertices or []      # [(x, y, z)]
        self.triangles = triangles or []    # [Triangle]
        # Optional original draw ranges. Empty means the producer did not state
        # its batch boundaries; consumers must not infer a single native draw.
        ranges=tuple(tuple(row) for row in draw_batches)
        end=0
        for row in ranges:
            if len(row)!=2 or any(type(v) is not int or v<0 for v in row) or row[0]!=end:
                raise ValueError('Source draw batches require contiguous triangle ranges')
            end+=row[1]
        if ranges and end!=len(self.triangles):
            raise ValueError('Source draw batches must cover every triangle')
        self.draw_batches=ranges
        # **A surface is not the only primitive a renderer draws.** A
        # Generation 2/3 `eTS_LineList` material is a GS line primitive, and
        # reading its vertex stream as triangles produces long thin slivers
        # fanning across the world — 61 meshes and 1,972 phantom triangles on
        # one Burnout 3 track. A mesh carrying `segments` and no `triangles` is a
        # line list, and every writer that understands lines must say so.
        self.segments = segments or []       # [(i, j)] line list
        self.normals = normals or []        # [(x, y, z)] or []
        self.uvs = uvs or []                # [[(u, v)] per set]
        self.color_unity = color_unity  # declared native RGB unity; None when unknown
        # PS2 GS Gouraud color is screen-linear; unknown producers retain the
        # viewer default. This declaration does not change texture ST/Q.
        self.color_interpolation = color_interpolation
        self.colors = colors or []          # [(r, g, b, a)] or []
        self.materials = materials or []    # [str] names, may be empty
        # [MorphTarget]; index 0 is the base pose and mirrors `vertices`.
        # Empty for decoders that do not model poses, which is not the same
        # statement as "this mesh has one pose".
        self.morph_targets = morph_targets or []

    # ---- measurements (used by the viewport to frame a model) ----
    def bounds(self):
        """((minx, miny, minz), (maxx, maxy, maxz)); zeros for an empty mesh."""
        if not self.vertices:
            return ((0.0, 0.0, 0.0), (0.0, 0.0, 0.0))
        xs, ys, zs = zip(*self.vertices)
        return ((min(xs), min(ys), min(zs)), (max(xs), max(ys), max(zs)))

    def center(self):
        lo, hi = self.bounds()
        return tuple((lo[i] + hi[i]) / 2.0 for i in range(3))

    def radius(self):
        c = self.center()
        best = 0.0
        for v in self.vertices:
            d = math.sqrt(sum((v[i] - c[i]) ** 2 for i in range(3)))
            best = max(best, d)
        return best

    def edges(self):
        """Unique undirected edges — what a wireframe viewport draws."""
        seen = set()
        for t in self.triangles:
            for a, b in ((t.a, t.b), (t.b, t.c), (t.c, t.a)):
                key = (a, b) if a < b else (b, a)
                if key not in seen:
                    seen.add(key)
                    yield key

    def is_degenerate(self):
        """True if no triangle references three distinct vertices."""
        return not any(t.a != t.b and t.b != t.c and t.a != t.c
                       for t in self.triangles)

    def summary(self):
        return "%s, %s%s%s%s" % (
            counted(len(self.vertices), "vert"),
            counted(len(self.triangles), "tri"),
            ", normals" if self.normals else "",
            ", " + counted(len(self.uvs), "uv set") if self.uvs else "",
            ", prelit" if self.colors else "")

    def __repr__(self):
        return "Mesh(%s, %s)" % (self.name, self.summary())


#: What a producer states about how one placement's surface is drawn, as keys
#: of its mesh extras. The color the draw multiplies in, as three or four
#: floats: `mMaterialColour` of a Burnout 2 render object, `RpMaterial.color`
#: of a Burnout 1 one.
MATERIAL_COLOUR = "srcsdk.material_colour"
#: Whether the draw samples a texture. Absent where the file does not say,
#: which is a different fact from `False`.
TEXTURED = "srcsdk.textured"
#: The surface takes the paint color chosen for the vehicle.
PAINTED = "srcsdk.painted"
#: The placement is drawn instead of another one here, never together with it,
#: and which way: the words a person reads ("distant model", "later frames").
#: A viewer starts with it hidden.
ALTERNATE = "srcsdk.alternate"
#: Its value for the copy a game draws from far away.
DISTANT = "distant model"


class Scene(object):
    """Meshes plus their placements. A clump, a track section, a car.

    **A mesh appears once; a placement appears per copy.** That is not a
    storage trick, it is what the engine does: a car holds one wheel mesh and
    four `RwMatrixTag`s, and a stream unit holds one instanced object and a
    `PSSInstanceInfo` naming how many times to draw it. Reconstructing the
    copies as separate meshes would lose the fact that they are the same
    object, which is exactly the fact an exporter needs.
    """

    def __init__(self, name="scene", meshes=None, instances=None):
        self.name = name
        self.meshes = meshes or []          # [Mesh]
        #: Material alpha mode/cutoff explicitly declared by source render state.
        #: Empty means unknown, not opaque. Shared by viewers and exporters.
        self.material_alpha = {}
        #: `{material name: state}` for the names that are not textures, by the
        #: words of `knowledge.resolve` (`UNTEXTURED`, `COLLISION`, `SHADOW`).
        #: A producer sets it where the file itself says nothing is sampled
        #: there, so no one goes looking for a texture of that name.
        self.material_states = {}
        # (mesh_index, 4x3 row-major transform as 12 floats, label)
        self.instances = instances or []
        #: Parallel to `instances`: the identity a producer attached to each
        #: placement, or None. Read through `extras_for`, never directly.
        self.instance_extras = [None] * len(self.instances)
        #: Parallel again: the identity of the **mesh** drawn there, as
        #: opposed to the placement's own.
        #:
        #: **Two levels, because there are two things.** A body part is one
        #: `maBodyPartMatrices` slot drawn by every mesh of its object: the
        #: slot is what a person grabs and moves, and each mesh is what
        #: carries a material. Putting both identities in `extras` made
        #: every mesh a separate placement — `model.gltf` merges
        #: placements by identity and transform, so the merge stopped and
        #: one wheel became eight objects claiming four corners. Read
        #: through `mesh_extras_for`.
        self.instance_mesh_extras = [None] * len(self.instances)
        self._bounds = None
        #: **What the frame looks like, as opposed to what is in it.** Fog,
        #: sun direction and color, specular, overall brightness — the terms
        #: a renderer applies to geometry rather than geometry itself. `None`
        #: where nothing supplied one, which is honest: a scene with no
        #: environment is one whose atmosphere is unknown, not one with clear
        #: air. Producers set it; `model.gltf` and the bundle carry it.
        self.environment = None
        #: Whether it is the room the menus show their cars in, and no road
        #: (`model.gen2scenery.is_room`).
        self.room = False
        #: `{vehicle: (dx, dy, dz)}` for a file of many vehicles that were
        #: parked side by side, and `instances` before they were
        #: (`model.lineup`).
        self.lineup = {}
        self.stored = []

    def extras_for(self, instance):
        """The identity a producer attached to placement `instance`, or None.

        Read through an accessor rather than off the list so a scene built
        before `instance_extras` existed — an unpickled one, a producer that
        appends to `instances` directly — answers None instead of raising.
        """
        got = getattr(self, "instance_extras", None)
        if not got or instance >= len(got):
            return None
        return got[instance]

    def mesh_extras_for(self, instance):
        """The identity of the mesh drawn at placement `instance`, or None."""
        got = getattr(self, "instance_mesh_extras", None)
        if not got or instance >= len(got):
            return None
        return got[instance]

    def add_mesh(self, mesh):
        self.meshes.append(mesh)
        self._bounds = None
        return len(self.meshes) - 1

    def place(self, mesh_index, transform=None, label="", extras=None,
              mesh_extras=None):
        """Record one drawn copy of a mesh. The engine's unit of placement.

        `extras` is an optional mapping the exporters carry through to the
        glTF node, and it exists so a placement can state **whose** it is
        without anybody parsing a name. `blender.sceneread`'s first rule is
        that identity is a tag rather than a name; glTF's `extras` is the only
        thing in the format that survives as one, and Blender's importer turns
        it into object custom properties. Producers that have no identity to
        state pass nothing and their nodes are unchanged.
        """
        self.instances.append((mesh_index, transform or IDENTITY, label))
        self.instance_extras.append(dict(extras) if extras else None)
        self.instance_mesh_extras.append(dict(mesh_extras)
                                         if mesh_extras else None)
        self._bounds = None
        return len(self.instances) - 1

    def placements(self):
        """Every drawn copy, whether or not the scene declared any.

        A scene with no explicit instances draws each mesh once at the
        identity, so consumers never need to special-case the two shapes.
        """
        if self.instances:
            return self.instances
        return [(i, IDENTITY, self.meshes[i].name)
                for i in range(len(self.meshes))]

    def absorb(self, other):
        """Take every mesh and every placement of `other` into this scene.

        **Both sides' implicit placements are materialized first.** A scene
        with no explicit instances draws each mesh once at the identity, and
        `placements()` says so — but that default disappears the moment
        `self.instances` becomes non-empty. Appending the other scene's
        placements without materializing this one's would therefore delete
        every mesh already here from the drawn set while leaving it in
        `meshes`, which is the most expensive shape a merge can fail in: the
        geometry is still present, still counted, and no longer drawn.

        **`instance_extras` is carried, and it was not.** This rebuilt
        `instances` and left the parallel identity list alone, so every
        placement that knew whose it was lost that the moment two scenes were
        merged — and a track is *always* two scenes, the streamed half and the
        resident half. The symptom was that 91 placed props reached Blender as
        anonymous meshes: the identity was measured, written into the scene,
        and thrown away by the merge one call later. A parallel array that is
        not maintained beside the array it parallels is a defect waiting for
        its first user.

        The lists are materialized the same way `placements()` materializes
        the instances, so a scene that never called `place()` contributes one
        `None` per implicit placement rather than a short list.

        **`instance_mesh_extras` is carried for exactly the same reason, and
        it was not** — the repair above was applied to one of the two parallel
        lists and not to the other three lines below it, which is the same
        shape of miss `codecs.base.StageResult` was written about. It cost the
        traffic fleet its identity: `codecs.tra.scene()` absorbs one scene per
        vehicle, so every `srcsdk.model` / `srcsdk.object_role` tag a vehicle
        put on its meshes was discarded by the merge, and 223 placements
        reached Blender as anonymous objects named `lod[0]` twenty-five times
        over. A parallel array that is not maintained beside the array it
        parallels is a defect waiting for its first user — twice now.

        Returns self, so a composer reads as one expression.
        """
        states = getattr(other, "material_states", None)
        if states:
            self.material_states = dict(getattr(self, "material_states", None)
                                        or {}, **states)
        mine = list(self.placements())
        theirs = list(other.placements())
        my_extras = [self.extras_for(i) for i in range(len(mine))]
        their_extras = [other.extras_for(i) for i in range(len(theirs))]
        my_mesh_extras = [self.mesh_extras_for(i) for i in range(len(mine))]
        their_mesh_extras = [other.mesh_extras_for(i) for i in range(len(theirs))]
        base = len(self.meshes)
        self.meshes.extend(other.meshes)
        self.instances = mine + [(index + base, transform, label)
                                 for index, transform, label in theirs]
        self.instance_extras = my_extras + their_extras
        self.instance_mesh_extras = my_mesh_extras + their_mesh_extras
        self._bounds = None
        return self

    def instance_transform(self, i):
        return self.instances[i][1] if self.instances else IDENTITY

    def world_vertices(self, instance):
        """Vertices of one instance, transformed into scene space."""
        idx, m, _ = instance
        mesh = self.meshes[idx]
        if m is None or m == IDENTITY:
            return mesh.vertices
        return [transform_point(m, v) for v in mesh.vertices]

    def world_normals(self, instance):
        """This instance's normals in scene space, or `[]` if it has none.

        Transformed by `inverse_transpose`, for the reason given there. They are
        **not** re-normalized: the decoder produced them by dividing signed
        bytes by 127, so their lengths carry the executable's own quantization
        (`[0.9869, 1.0000]` across the car corpus), and that spread is the
        evidence the decode is right. Normalizing here would erase it and make
        the unit-length checks vacuous.

        A scaled placement therefore exports normals whose length is not 1.
        That is correct rather than sloppy — the direction is what a normal
        means, and every consumer normalizes on load.
        """
        mesh = self.meshes[instance[0]]
        if not mesh.normals:
            return []
        m = instance[1]
        if m is None or m == IDENTITY:
            return mesh.normals
        basis = inverse_transpose(m) or m
        return [transform_direction(basis, n) for n in mesh.normals]

    def world_triangles(self, instance):
        """This instance's triangles, wound as they will actually be seen.

        A **mirrored** placement — one whose transform has a negative
        determinant — reverses the handedness of every triangle it carries, so
        emitting the mesh's own winding would turn the copy inside out.

        **No Burnout 2 asset decoded so far needs this.** A car's opposite-side
        wheels negate `right`, which looks like a mirror, but they negate `at`
        as well: they are 180-degree rotations and all 263 car placements have
        positive determinant. This is therefore a correctness guard rather than
        a decoded semantic, and it is kept for two reasons — the alternative is
        a `Scene` whose triangles are only valid for orientation-preserving
        transforms, which is a silent trap for the next format; and the
        `right.x = -1` reading is exactly the mistake that would otherwise be
        made here, so the code should be explicit about which test is the
        right one.

        Consumers go through here rather than reading `mesh.triangles`
        directly, which is why it lives on `Scene` and not in a viewer — the
        viewport, OBJ export and any future glTF export all need the same
        answer, and a face normal computed from the wrong winding points into
        the surface.
        """
        mesh = self.meshes[instance[0]]
        if not is_mirrored(instance[1]):
            return mesh.triangles
        return [Triangle(t.a, t.c, t.b, t.material) for t in mesh.triangles]

    def bounds(self):
        """World-space AABB over every placement. Cached; `place()` clears it.

        Worth caching: this walks every vertex of every instance through a
        matrix, and an interactive viewport asks for it on every frame.
        """
        if self._bounds is not None:
            return self._bounds
        lo = [float("inf")] * 3
        hi = [float("-inf")] * 3
        any_v = False
        for inst in self.placements():
            for v in self.world_vertices(inst):
                any_v = True
                for k in range(3):
                    lo[k] = min(lo[k], v[k])
                    hi[k] = max(hi[k], v[k])
        self._bounds = (((0.0, 0.0, 0.0), (0.0, 0.0, 0.0)) if not any_v
                        else (tuple(lo), tuple(hi)))
        return self._bounds

    def triangle_count(self):
        """Triangles actually drawn — a mesh placed four times counts four."""
        return sum(len(self.meshes[i].triangles) for i, _m, _l
                   in self.placements())

    def unique_triangle_count(self):
        return sum(len(m.triangles) for m in self.meshes)

    def vertex_count(self):
        return sum(len(self.meshes[i].vertices) for i, _m, _l
                   in self.placements())

    def unique_vertex_count(self):
        return sum(len(m.vertices) for m in self.meshes)

    def mirrored_count(self):
        return sum(1 for _i, m, _l in self.placements() if is_mirrored(m))

    def summary(self):
        extra = ""
        if self.unique_vertex_count() != self.vertex_count():
            extra = " (%s unique)" % format(self.unique_vertex_count(), ",")
        return "%s, %s, %s%s, %s" % (
            counted(len(self.meshes), "mesh", "meshes"),
            counted(len(self.placements()), "instance"),
            counted(self.vertex_count(), "vert"), extra,
            counted(self.triangle_count(), "tri"))

    def __repr__(self):
        return "Scene(%s, %s)" % (self.name, self.summary())


# 4x3 row-major: rows 0–2 are the rotation basis, row 3 the translation.
IDENTITY = (1.0, 0.0, 0.0,
            0.0, 1.0, 0.0,
            0.0, 0.0, 1.0,
            0.0, 0.0, 0.0)


def lit(mesh, light, unity):
    """`mesh` in the light one copy of it is drawn in, sharing all the rest.

    `light` is one color for the whole copy or a sequence of one per vertex;
    `unity` is the value that leaves the texture as it is.
    """
    out = copy.copy(mesh)
    out.colors = (list(light) if light and isinstance(light[0], (tuple, list))
                  else [tuple(light)] * len(mesh.vertices))
    out.color_unity = unity
    out.color_interpolation = "perspective"
    return out


def transform_point(m, p):
    x, y, z = p
    return (m[0] * x + m[3] * y + m[6] * z + m[9],
            m[1] * x + m[4] * y + m[7] * z + m[10],
            m[2] * x + m[5] * y + m[8] * z + m[11])


def transform_direction(m, v):
    """Rotate a direction: the same 3x3 as `transform_point`, no translation."""
    x, y, z = v
    return (m[0] * x + m[3] * y + m[6] * z,
            m[1] * x + m[4] * y + m[7] * z,
            m[2] * x + m[5] * y + m[8] * z)


def inverse_transpose(m):
    """The matrix a **normal** transforms by, which is not the one a point uses.

    A normal is not a direction between two points — it is the covector of a
    surface — so under a non-uniform scale it transforms by the inverse
    transpose of the linear part, not by the part itself. Stretching a mesh
    along x tilts its normals the *other* way.

    This is not hypothetical here. Across the 22 PS2 cars, 82 of 930 placements
    scale their basis and **36 of those scale it non-uniformly**, so using the
    placement matrix directly would point those normals wrong. It would also
    look almost right, which is worse.

    Returns `None` for an orthonormal (or absent) transform, meaning "use the
    matrix itself" — that case is exact, and routing a pure rotation through an
    adjugate would spend float error to arrive back where it started. The
    measured basis is orthogonal to 1.2e-10 across the corpus, so this branch is
    the common one by a wide margin.
    """
    if m is None or m == IDENTITY:
        return None
    rows = (m[0:3], m[3:6], m[6:9])
    if all(abs(sum(c * c for c in row) - 1.0) < 1e-6 for row in rows):
        dots = (sum(rows[0][i] * rows[1][i] for i in range(3)),
                sum(rows[0][i] * rows[2][i] for i in range(3)),
                sum(rows[1][i] * rows[2][i] for i in range(3)))
        if all(abs(d) < 1e-6 for d in dots):
            return None                     # orthonormal: its own inverse-T
    det = determinant(m)
    if abs(det) < 1e-20:
        return None                         # degenerate; nothing better to do
    # Adjugate / det, transposed — i.e. the cofactor matrix over the
    # determinant, laid out in this module's row-major 3x3 order.
    a, b, c, d, e, f, g, h, i = m[0:9]
    cof = (e * i - f * h, f * g - d * i, d * h - e * g,
           c * h - b * i, a * i - c * g, b * g - a * h,
           b * f - c * e, c * d - a * f, a * e - b * d)
    return tuple(x / det for x in cof) + (0.0, 0.0, 0.0)


def from_rw_basis(right, up, at, pos):
    """A 4x3 transform from RenderWare's `RwMatrixTag` basis vectors.

    `RwMatrixTag` is 64 bytes — `right`, `up`, `at` and `pos`, each an `RwV3d`
    followed by a padding word. Its three basis rows are this module's three
    rotation rows and `pos` is the translation, so the conversion is a
    relabeling and not a change of convention. The basis is **not** assumed
    orthonormal: Burnout 2 scales wheels through it (a rear wheel 1.2x the
    front is a 1.2-length `right`), so normalizing here would silently discard
    authored data.
    """
    return (right[0], right[1], right[2],
            up[0], up[1], up[2],
            at[0], at[1], at[2],
            pos[0], pos[1], pos[2])


def determinant(m):
    """Determinant of a 4x3 transform's rotation part."""
    if m is None:
        return 1.0
    return (m[0] * (m[4] * m[8] - m[5] * m[7])
            - m[1] * (m[3] * m[8] - m[5] * m[6])
            + m[2] * (m[3] * m[7] - m[4] * m[6]))


def is_mirrored(m):
    """True if this transform reverses handedness, so winding must flip."""
    return determinant(m) < 0.0


def multiply(a, b):
    """Compose two 4x3 transforms: apply `a` then `b`."""
    out = []
    for r in range(3):
        for c in range(3):
            out.append(a[r * 3] * b[c] + a[r * 3 + 1] * b[3 + c]
                       + a[r * 3 + 2] * b[6 + c])
    t = transform_point(b, (a[9], a[10], a[11]))
    return tuple(out) + t


def invert(m):
    """The transform that undoes `m`, or None where its basis is singular.

    A **general** affine inverse rather than the transpose shortcut, because
    this module's own `from_rw_basis` records that Burnout scales a basis
    through `RwMatrixTag` — a 1.2x rear wheel is a 1.2-length `right` — and a
    transpose is the inverse only of an orthonormal one. The same reasoning
    `inverse_transpose` already gives for normals.

    None for a singular basis rather than a best effort: a caller that gets a
    matrix back has to be able to compose with it, and a transform built from a
    near-zero determinant is noise wearing the right shape.
    """
    if m is None:
        return IDENTITY
    det = determinant(m)
    if abs(det) < 1e-20:
        return None
    a, b, c, d, e, f, g, h, i = m[0:9]
    # The adjugate, over the determinant, in this module's row-major order.
    inv = (e * i - f * h, c * h - b * i, b * f - c * e,
           f * g - d * i, a * i - c * g, c * d - a * f,
           d * h - e * g, b * g - a * h, a * e - b * d)
    inv = tuple(x / det for x in inv)
    t = (m[9], m[10], m[11])
    back = (-(t[0] * inv[0] + t[1] * inv[3] + t[2] * inv[6]),
            -(t[0] * inv[1] + t[1] * inv[4] + t[2] * inv[7]),
            -(t[0] * inv[2] + t[1] * inv[5] + t[2] * inv[8]))
    return inv + back
