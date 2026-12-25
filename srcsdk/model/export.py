"""srcsdk.model.export — write a `model.mesh.Scene` out to an interchange format.

Deliberately a consumer of the L2 Scene and nothing else. Every codec that emits
one — cars, the streamed world, the static world, and whatever comes next --
gets export for free, and adding a format here costs no codec any work. That is
the same bargain `tools.viewport` and `core.preview` make, and it is why this
lives in `model/` rather than inside a dump tool: a tool is a caller, not a
place to keep knowledge.

**The exporter's job is to be a second witness, not a second decoder.** It
serializes the Scene exactly as reconstructed: it does not merge meshes, weld
or reorder vertices, drop degenerate faces, re-wind triangles, bake a
correction into a transform, or skip anything that looks wrong. If the export
looks wrong then the Scene is wrong, and that is the point — a defect that
appears identically in the viewport and in Blender is a reconstruction defect,
while one that appears in only one of them is a presentation defect. An
exporter that quietly improved its output would destroy the only cheap way to
tell those apart.

Two interchange formats live here: **Wavefront OBJ** for a `Scene`, and **PNG**
for a `preview.ImageTrack`. They are unrelated payloads that share one rule --
serialize what was decoded, change nothing — so they share a module rather
than each acquiring a home of its own.

Scope is Wavefront OBJ, and only geometry the SDK can stand behind:

  * `v`  -- positions, exactly as the decoder produced them
  * `vt` — texture coordinates, where a decoder recovered them. Kept because
            they are decoded and checked (the car's 12.4 fixed point is the
            4096.0 the instancing code divides by), and dropping them would
            lose information a faithful exporter will need.
  * `f`  -- triangles, wound as `Scene.world_triangles` says
  * `o`  -- one object per **placement**, so a car exports as four wheels at a
            real wheelbase rather than one wheel at the origin

Normals are **not** written here even where a decoder produced some, and that
choice has outlived its reason: it was made when the car's normals were three
undecoded signed bytes per vertex, and they decode now (25 of 28 meshes on
`CLASSIC.RCX`). It stands only because this file is the *stable* reference the
Blender round-trip reads back, and changing what it emits would change what
`compare_obj` is comparing. **`model.gltf` is where the fuller export lives**:
it writes normals, materials, embedded textures and real instancing, and it is
the Explorer's default.

That module also states the measurement that settled the container question:
all 2,244 meshes of one track carry prelit vertex color — the only lighting a
Burnout track has — and OBJ has no channel for it, so an OBJ export of a world
loses all of it. This writer is kept as the witness, not as the best format.

OBJ has no instancing, so a mesh placed N times is written N times with its
vertices transformed. That is the standards-compliant answer and it is also the
useful one: the file arrives arranged, in any tool, with no plugin.

Coordinates go out exactly as the decoder produced them, per `model.mesh`'s
rule: no axis flip, no unit scale. A model that looks rotated in Blender is a
fact about Burnout 2's axes, and the place to fix that is a documented
transform, not a silent one here.
"""
import os

from ..core import atomicwrite
from . import lineup


def _put(path, blob):
    """One file of an export: whole under its name, or not there."""
    atomicwrite.write_bytes(path, blob, sync=False)


# Enough digits that a float32 coordinate survives the text round trip. At 6
# decimal places a world coordinate of ~3000 loses the low bits, which turns a
# byte-exact comparison into a tolerance argument for no reason.
COORD = "%.9g"


#: Blender's default 3D viewport far clip, in scene units. The single number
#: that decides whether an exported world is visible when it lands.
#: Measured from `blender --factory-startup`, not remembered.
VIEWPORT_CLIP_END = 1000.0


def placement_notes(scene):
    """`[str]` — where this scene sits and what that means for a viewer.

    Facts, in the units the file uses, plus the one consequence a user cannot
    be expected to work out: geometry beyond the default clip distance imports
    correctly and shows nothing.
    """
    lo, hi = scene.bounds()
    extent = [hi[k] - lo[k] for k in range(3)]
    centre = [(hi[k] + lo[k]) / 2.0 for k in range(3)]
    distance = sum(c * c for c in centre) ** 0.5
    out = ["extent %.1f x %.1f x %.1f units" % tuple(extent),
           "centre %.1f, %.1f, %.1f  (%.0f units from the origin)"
           % (centre[0], centre[1], centre[2], distance)]
    if distance + max(extent) / 2.0 > VIEWPORT_CLIP_END:
        out.append("NOTE: this is beyond Blender's default %.0f-unit view "
                   "clip, so the import will look like it did nothing. Two "
                   "steps fix it: press Home to frame the scene, then press "
                   "N to open the sidebar and raise View > Clip End there. "
                   "Clip End is only in that sidebar -- it is not in any "
                   "menu, which is why Home alone is not enough."
                   % VIEWPORT_CLIP_END)
    return out


def material_names(scene):
    """Every material name the scene's meshes carry, in first-use order.

    `Mesh.materials` has always been decoded — for a RenderWare stream each
    entry is the **texture name** its material references — and the OBJ writer
    discarded it. That is the largest thing this exporter was losing: a model
    arrived in Blender as untextured geometry while the SDK held, in the same
    object, the name of every texture it uses and (through
    `knowledge.relations`) the dictionary each one lives in.
    """
    seen, out = set(), []
    for mesh in scene.meshes:
        for name in (mesh.materials or ()):
            if name and name not in seen:
                seen.add(name)
                out.append(name)
    return out


def material_wrap(scene):
    """``{material: (s_mode, t_mode)}`` the scene declares; ``{}`` when none.

    The attribute is ``model.dslistgeometry.WRAP_ATTRIBUTE`` (the DS readers
    set it): modes ``repeat``, ``mirror`` or ``clamp`` per axis. Absent means
    repeat, which is what OBJ/MTL and glTF assume. An entry that is not a
    pair of those modes is dropped, never guessed. The one validator: the
    Explorer's scene service and both exporters read it.
    """
    from .dslistgeometry import WRAP_ATTRIBUTE
    out = {}
    for name, modes in (getattr(scene, WRAP_ATTRIBUTE, None) or {}).items():
        try:
            s, t = modes
        except (TypeError, ValueError):
            continue
        if s in ("repeat", "mirror", "clamp") and t in ("repeat", "mirror", "clamp"):
            out[name] = (s, t)
    return out


def wrap_notes(scene):
    """One line per material whose declared wrap MTL cannot state.

    MTL's ``-clamp on`` clamps both axes at once and MTL has no mirror, so
    clamp on both axes is written on the ``map_Kd`` line and everything else
    that is not plain repeat is named here, in the export's notes, rather
    than lost.
    """
    return ["texture wrap of %s is s=%s, t=%s; MTL cannot state it, so "
            "map_Kd repeats" % (_name(name), s, t)
            for name, (s, t) in material_wrap(scene).items()
            if (s, t) not in (("repeat", "repeat"), ("clamp", "clamp"))]


def mtl_bytes(scene, textures=None, source_name="scene", colours=None,
              cut=()):
    """A Wavefront MTL library for `scene`.

    `textures` is `{material name: image filename}`, `None` for one that was
    looked for and not found — supplied by the caller,
    because *finding* the file that holds a texture is a relationship question
    and this module does not answer those. Where a material has no image the
    entry is still written, with a comment saying so: a material the SDK knows
    about and cannot resolve is information, and omitting it would make the
    file claim the model has fewer materials than it does.

    Only `Kd`, `d` and `map_Kd` are emitted. The decoders recover a material
    color and surface properties for some formats and not others, and writing a
    default where nothing was decoded would put invented numbers in the file
    that is meant to be the reference. `colours` is `{material: (r, g, b, a)}`
    for the ones the source states, and `cut` the materials whose image has
    holes: its own alpha is named as their `map_d`.
    """
    textures = textures or {}
    colours = colours or {}
    wraps = material_wrap(scene)
    out = ["# %s -- material library exported by srcsdk from %s"
           % (scene.name, source_name),
           "# names are the RwTexture each material references"]
    for name in material_names(scene):
        out.append("")
        out.append("newmtl %s" % _name(name))
        image = textures.get(name)
        if name in colours:
            r, g, b, a = colours[name]
            out.append("Kd %.6g %.6g %.6g" % (r, g, b))
            if a < 1.0:
                out.append("d %.6g" % a)
        wrap = wraps.get(name, ("repeat", "repeat"))
        if wrap not in (("repeat", "repeat"), ("clamp", "clamp")):
            out.append("# texture wrap s=%s, t=%s; MTL cannot state it, so "
                       "map_Kd repeats" % wrap)
        if image:
            out.append("map_Kd %s%s" % ("-clamp on " if wrap == ("clamp", "clamp")
                                        else "", image))
            if name in cut:
                out.append("map_d %s" % image)
        elif name in colours and name not in textures:
            out.append("# drawn in one color, with no texture")
        else:
            out.append("# no image exported for this texture; the SDK knows "
                       "the name and not the pixels")
    if not material_names(scene):
        out.append("# this scene's meshes carry no material names")
    return ("\n".join(out) + "\n").encode("utf-8")


def obj_bytes(scene, source_name="scene", mtl_name=None, step=None):
    """Serialize a Scene as Wavefront OBJ text.

    Instances are expanded: each placement becomes its own OBJ object with its
    vertices transformed into scene space.

    Winding comes from `Scene.world_triangles`, so a **mirrored** placement is
    written with its faces reversed. OBJ has no notion of a transform, so
    emitting the mesh's own winding would turn such a copy inside out and every
    tool reading the file would compute its normals backward. This is the
    reason winding lives on the Scene: the exporter and the viewport must not
    each invent their own answer.

    `mtl_name` adds an `mtllib` line and a `usemtl` before each face run whose
    material differs from the last. Faces are emitted in triangle order rather
    than sorted into material groups, because reordering them would break the
    correspondence with `Scene.world_triangles` that `compare_obj` checks.

    In a file of many vehicles (`model.lineup`) each vehicle is one object under
    its name, and its placements are groups in it: 25 vehicles, and not 223
    pieces of them.

    A mesh of lines (`Mesh.segments`: overhead wires, lanes) is written as `l`
    elements, which Blender opens as edges, and one of points alone as a `p`
    element, which it skips. Until 2026-12-24 the vertices were written and
    nothing said what they make. `step(done, total)` is called
    before every placement, and may raise to stop.
    """
    out = ["# %s -- exported by srcsdk from %s" % (scene.name, source_name),
           "# %s" % scene.summary()]
    if mtl_name:
        out.append("mtllib %s" % mtl_name)
    # Where this geometry sits, in the file itself.
    #
    # A Burnout track is ~1,900 units across and its center is ~2.2 km from the
    # world origin, while Blender's default viewport far clip is 1,000 units.
    # The import is exact and the viewport is empty, which is indistinguishable
    # from a broken exporter unless something says otherwise. The exporter must
    # not recentre — coordinates are Burnout's own — so it states the fact
    # instead, and states it *in the file*, where it survives being emailed to
    # somebody.
    out.extend("# " + line for line in placement_notes(scene))
    # A declared wrap MTL cannot state is said here, beside the placement
    # notes; scenes that declare none gain no line (byte-identical output).
    out.extend("# NOTE: " + line for line in wrap_notes(scene))
    base = 1
    uv_base = 1
    n_base = 1
    used = {}
    placements = scene.placements()
    whole = None
    for done, inst in enumerate(placements):
        if step is not None:
            step(done, len(placements))
        index, _transform, label = inst
        if not (0 <= index < len(scene.meshes)):
            continue
        mesh = scene.meshes[index]
        if not mesh.vertices:
            continue
        name = _name(label or mesh.name or "mesh_%d" % index)
        if getattr(scene, "lineup", None):
            if lineup.vehicle_of(scene, done) != whole:
                whole = lineup.vehicle_of(scene, done)
                out.append("o %s" % _unique(_name(whole), used))
            out.append("g %s" % _unique(name, used))
        else:
            out.append("o %s" % _unique(name, used))
        for v in scene.world_vertices(inst):
            out.append("v " + " ".join(COORD % c for c in v))
        uvs = _picture_coordinates(mesh)
        for u in uvs:
            out.append("vt " + " ".join(COORD % c for c in u))
        normals = scene.world_normals(inst)
        for n in normals:
            out.append("vn " + " ".join(COORD % c for c in n[:3]))
        have_uv = len(uvs) >= len(mesh.vertices)
        nv = len(mesh.vertices)
        have_n = len(normals) >= nv
        current = None
        for t in scene.world_triangles(inst):
            if mtl_name:
                mat = _material_of(mesh, t)
                if mat is not None and mat != current:
                    out.append("usemtl %s" % _name(mat))
                    current = mat
            if max(t.a, t.b, t.c) >= nv or min(t.a, t.b, t.c) < 0:
                # Out of range for its own mesh: a Scene defect, and skipping
                # it silently would hide exactly what this file is for.
                out.append("# dropped out-of-range face %d/%d/%d"
                           % (t.a, t.b, t.c))
                continue
            out.append("f " + " ".join(
                _face_ref(i, base, uv_base, n_base, have_uv, have_n)
                for i in (t.a, t.b, t.c)))
        out.extend("l %d %d" % (a + base, b + base) for a, b in mesh.segments
                   if 0 <= a < nv and 0 <= b < nv)
        if not mesh.triangles and not mesh.segments:
            out.append("p " + " ".join(str(i + base) for i in range(nv)))
        base += nv
        uv_base += len(uvs)
        n_base += len(normals)
    return ("\n".join(out) + "\n").encode("utf-8")


def _picture_coordinates(mesh):
    """UV set 0 as OBJ counts it: up from the bottom of the picture. The games
    count down from the top, as glTF does. Until 2026-12-23 the numbers were
    written as they are stored, and every OBJ opened with its pictures upside
    down."""
    return [(u[0], 1.0 - u[1]) for u in mesh.uvs[0]] if mesh.uvs else []


def _material_of(mesh, triangle):
    """The material name for one triangle, or None.

    `Triangle.material` is an index into `Mesh.materials`, which
    `rwgeometry.decode_materials` keeps index-aligned by inserting None for
    entries that did not decode. An out-of-range index is a decoder defect and
    is reported as no material rather than as the wrong one.
    """
    idx = getattr(triangle, "material", None)
    if idx is None or not mesh.materials:
        return None
    if not isinstance(idx, int) or not (0 <= idx < len(mesh.materials)):
        return None
    return mesh.materials[idx] or None


def _name(raw):
    """An OBJ object name: one token, no whitespace, no comment character."""
    return "".join("_" if ch.isspace() or ch == "#" else ch for ch in raw) \
        or "object"


def _unique(name, used):
    n = used.get(name, 0)
    used[name] = n + 1
    return name if not n else "%s.%03d" % (name, n)


def _face_ref(i, base, uv_base, n_base, have_uv, have_n):
    """One `f` corner, in whichever of OBJ's four reference forms applies."""
    if have_uv and have_n:
        return "%d/%d/%d" % (i + base, i + uv_base, i + n_base)
    if have_n:
        return "%d//%d" % (i + base, i + n_base)
    if have_uv:
        return "%d/%d" % (i + base, i + uv_base)
    return "%d" % (i + base)


def write_obj(scene, outdir, source_path, textures=None):
    """Write the OBJ (plus its companions) and return **the OBJ path**.

    Signature preserved deliberately: four callers — `blendercheck`,
    `rcxdump`, `worlddump` and the Blender round-trip test — treat the return
    value as a single path, and a bundle-shaped return would have broken all of
    them for no benefit. `write_bundle` is the call that wants the full list.
    """
    return write_bundle(scene, outdir, source_path, textures)[0]


def write_bundle(scene, outdir, source_path, textures=None, colours=None,
                 cut=(), step=None):
    """Write an OBJ, and everything the SDK knows that OBJ alone would lose.

    Returns `[path]`, the files written, first of which is the `.obj`.

    Three payloads, and each exists because something measurable was being
    thrown away:

      * **`.obj`** — geometry, as before, byte-identical when no materials are
        present so every existing round-trip check still holds.
      * **`.mtl`** — the material names `Mesh.materials` has always carried.
        Written only when there are some; an empty library is noise.
      * **`.png` per texture** — the pixels, where the caller resolved them.

    `textures` is `{material name: ImageTrack}`. Resolving a texture name to
    the dictionary that holds it is a *relationship* question, answered by
    `knowledge.relations` and passed in here, so this module keeps its single
    rule: serialize what was decoded, change nothing, and never go looking.
    """
    if not os.path.isdir(outdir):
        os.makedirs(outdir)
    stem = os.path.splitext(os.path.basename(source_path))[0]
    source_name = os.path.basename(source_path)

    written_images = {}
    for name, track in sorted((textures or {}).items()):
        if track is None or not getattr(track, "viewable", False):
            continue
        image_name = "%s.png" % _name(name)
        path = os.path.join(outdir, image_name)
        try:
            _put(path, png_bytes(track.width, track.height, track.rgba))
        except (OSError, ValueError):
            continue
        written_images[name] = image_name

    missing = {name: None for name in textures or {}
               if name not in written_images}
    names = material_names(scene)
    mtl_name = "%s.mtl" % stem if names else None
    out = [os.path.join(outdir, stem + ".obj")]
    _put(out[0], obj_bytes(scene, source_name, mtl_name, step))
    if mtl_name:
        mtl_path = os.path.join(outdir, mtl_name)
        _put(mtl_path,
             mtl_bytes(scene, {**missing, **written_images}, source_name,
                       colours, cut))
        out.append(mtl_path)
    out.extend(os.path.join(outdir, n) for n in sorted(written_images.values()))
    return out


# ---- reading back ----------------------------------------------------------
class ObjObject(object):
    """One `o` or `g` as an OBJ *reader* sees it: positions and triangles."""

    __slots__ = ("name", "vertices", "faces", "normals", "face_normals", "uvs",
                 "face_uvs", "whole")

    def __init__(self, name, whole=None):
        self.name = name
        #: The `o` a `g` is part of; its own name for an object without groups.
        self.whole = whole or name
        self.vertices = []      # [(x, y, z)] in the order the file lists them
        self.faces = []         # [(a, b, c)] indices into self.vertices
        self.normals = []       # [(x, y, z)] every `vn` this object declared
        # Per face, the normal each corner referenced, resolved to this
        # object's `normals` list. Kept separately from `faces` because a
        # corner's normal index is not required to equal its vertex index --
        # the SDK writes them equal, and this is what proves it rather than
        # assuming it.
        self.face_normals = []
        self.uvs = []           # [(u, v)] every `vt` this object declared
        self.face_uvs = []      # per face, the `vt` each corner referenced

    def __repr__(self):
        return "ObjObject(%s, %d verts, %d faces%s)" % (
            self.name, len(self.vertices), len(self.faces),
            ", %d normals" % len(self.normals) if self.normals else "")


def parse_obj(data):
    """Read OBJ text back the way any other tool would. Returns [ObjObject].

    Written from the format's rules rather than from `obj_bytes` — it resolves
    the shared 1-based vertex numbering across objects and accepts negative
    (relative) indices, `v/vt`, `v//vn` and `v/vt/vn` references, and polygons
    of more than three vertices. That independence is the whole point: a reader
    that assumed the writer's conventions could only ever confirm them.

    Indices come back **local to each object**, because that is the comparison
    that matters — whether the geometry survived, not whether the numbering
    scheme did.
    """
    if isinstance(data, bytes):
        data = data.decode("utf-8")
    positions = []              # every `v` in the file, 0-based
    owner = []                  # which object each position belongs to
    all_normals = []            # every `vn` in the file, 0-based
    n_owner = []
    uv_total = 0                # how many `vt` the file has had so far
    objects = []
    current = None
    for line in data.splitlines():
        line = line.strip()
        if not line or line.startswith("#"):
            continue
        parts = line.split()
        tag = parts[0]
        if tag == "o" or tag == "g":
            name = " ".join(parts[1:]) or "object"
            if tag == "g" and current is not None and not current.vertices:
                objects.pop()           # an object that holds only groups
            current = ObjObject(name, current.whole if tag == "g" and
                                current is not None else None)
            objects.append(current)
        elif tag == "v":
            if current is None:
                current = ObjObject("object")
                objects.append(current)
            positions.append(tuple(float(x) for x in parts[1:4]))
            owner.append(current)
            current.vertices.append(positions[-1])
        elif tag == "vt":
            if current is None:
                current = ObjObject("object")
                objects.append(current)
            current.uvs.append(tuple(float(x) for x in parts[1:3]))
            uv_total += 1
        elif tag == "vn":
            if current is None:
                current = ObjObject("object")
                objects.append(current)
            all_normals.append(tuple(float(x) for x in parts[1:4]))
            n_owner.append(current)
            current.normals.append(all_normals[-1])
        elif tag == "f":
            if current is None:
                continue
            idx = [_vertex_index(p, len(positions)) for p in parts[1:]]
            if any(i is None for i in idx) or len(idx) < 3:
                continue
            nidx = [_ref_field(p, 2, len(all_normals)) for p in parts[1:]]
            uv_first = uv_total - len(current.uvs)
            local_uv = [None if i is None else i - uv_first for i in
                        (_ref_field(p, 1, uv_total) for p in parts[1:])]
            local = []
            first = len(positions) - len(current.vertices)
            for i in idx:
                if owner[i] is not current:
                    return _fail(objects, "face crosses object boundary")
                local.append(i - first)
            n_first = len(all_normals) - len(current.normals)
            local_n = []
            for i in nidx:
                if i is None:
                    local_n.append(None)
                elif n_owner[i] is not current:
                    return _fail(objects, "face normal crosses object boundary")
                else:
                    local_n.append(i - n_first)
            # Fan-triangulate, which is what OBJ readers do; the SDK only ever
            # writes triangles, so this never fires on its own output.
            for k in range(1, len(local) - 1):
                current.faces.append((local[0], local[k], local[k + 1]))
                current.face_normals.append(
                    (local_n[0], local_n[k], local_n[k + 1]))
                current.face_uvs.append(
                    (local_uv[0], local_uv[k], local_uv[k + 1]))
    return objects


def _fail(objects, why):
    raise ValueError("malformed OBJ: %s" % why)


def _vertex_index(ref, count):
    """Resolve one `f` reference to a 0-based position index."""
    return _ref_field(ref, 0, count)


def _ref_field(ref, field, count):
    """Resolve field `field` of a `v/vt/vn` reference, 0-based. `None` if absent.

    Field 2 is the normal, and OBJ makes it optional twice over: a corner may
    be `v`, `v/vt`, `v//vn` or `v/vt/vn`, so both "no slash at all" and "empty
    between two slashes" mean the same thing here.
    """
    bits = ref.split("/")
    if field >= len(bits):
        return None
    head = bits[field]
    if not head:
        return None
    n = int(head)
    if n > 0:
        n -= 1
    elif n < 0:
        n += count
    else:
        return None
    return n if 0 <= n < count else None


def compare_obj(scene, data):
    """Differences between a Scene and OBJ text claiming to hold it.

    Returns a list of human-readable discrepancies; empty means the file says
    exactly what the Scene says. Compares placement by placement — counts,
    world-space positions, texture coordinates and triangle corners — so it
    catches a lost instance, a dropped transform, a flipped triangle and a
    picture put on upside down alike.

    This is the SDK's answer to "is the exporter honest?", and by extension to
    "is a defect in the reconstruction or in the viewer?": the viewport reads
    the same three Scene methods this does, so a Scene that survives export
    unchanged is a Scene both of them agree about.
    """
    out = []
    placements = [p for p in scene.placements()
                  if 0 <= p[0] < len(scene.meshes)
                  and scene.meshes[p[0]].vertices]
    objects = parse_obj(data)
    if len(objects) != len(placements):
        out.append("scene places %d meshes, OBJ holds %d objects"
                   % (len(placements), len(objects)))
    for inst, obj in zip(placements, objects):
        mesh = scene.meshes[inst[0]]
        want_v = scene.world_vertices(inst)
        if len(obj.vertices) != len(want_v):
            out.append("%s: %d vertices, scene has %d"
                       % (obj.name, len(obj.vertices), len(want_v)))
            continue
        bad = _first_mismatch(obj.vertices, want_v)
        if bad is not None:
            out.append("%s: vertex %d is %s, scene says %s"
                       % (obj.name, bad, obj.vertices[bad], want_v[bad]))
        want_n = scene.world_normals(inst)
        if len(obj.normals) != len(want_n):
            out.append("%s: %d normals, scene has %d"
                       % (obj.name, len(obj.normals), len(want_n)))
        else:
            bad = _first_mismatch(obj.normals, want_n)
            if bad is not None:
                out.append("%s: normal %d is %s, scene says %s"
                           % (obj.name, bad, obj.normals[bad], want_n[bad]))
        want_uv = _picture_coordinates(mesh)
        bad = (_first_mismatch(obj.uvs, want_uv)
               if len(obj.uvs) == len(want_uv) else -1)
        if bad == -1:
            out.append("%s: %d texture coordinates, scene has %d"
                       % (obj.name, len(obj.uvs), len(want_uv)))
        elif bad is not None:
            out.append("%s: texture coordinate %d is %s, scene says %s"
                       % (obj.name, bad, obj.uvs[bad], want_uv[bad]))
        elif len(want_uv) >= len(mesh.vertices):
            for k, (face, uvs) in enumerate(zip(obj.faces, obj.face_uvs)):
                if tuple(uvs) != tuple(face):
                    out.append("%s: face %d references texture coordinates %s "
                               "for vertices %s" % (obj.name, k, uvs, face))
                    break
        want_f = [(t.a, t.b, t.c) for t in scene.world_triangles(inst)
                  if max(t.a, t.b, t.c) < len(mesh.vertices)
                  and min(t.a, t.b, t.c) >= 0]
        # A corner's normal index is not required by OBJ to equal its vertex
        # index. The SDK writes them equal; this is what proves it, and it is
        # the check that would catch normals emitted in the wrong order — a
        # defect the per-object list comparison above cannot see, because the
        # list would still hold exactly the right normals.
        if want_n and obj.face_normals and len(obj.faces) == len(want_f):
            for k, (face, nface) in enumerate(zip(obj.faces,
                                                  obj.face_normals)):
                if tuple(nface) != tuple(face):
                    out.append("%s: face %d references normals %s for vertices "
                               "%s" % (obj.name, k, nface, face))
                    break
        if obj.faces != want_f:
            out.append("%s: %d faces, scene has %d%s"
                       % (obj.name, len(obj.faces), len(want_f),
                          "" if len(obj.faces) != len(want_f)
                          else " (same count, different corners)"))
    return out


def _first_mismatch(got, want, tol=1e-6):
    for i, (a, b) in enumerate(zip(got, want)):
        for k in range(min(3, len(b))):
            if abs(a[k] - b[k]) > tol * max(1.0, abs(b[k])):
                return i
    return None


# ---- rasters ---------------------------------------------------------------
# PNG, because the SDK already *reads* it (`codecs.png`), which makes the
# writer checkable against a decoder that was built independently of it: write
# a track, parse it back, compare pixels. An exporter validated by its own
# reader proves nothing; one validated by a reader written months earlier for
# an unrelated reason is a genuine second witness.
#
# Written as 8-bit RGBA (color type 6), filter 0 on every row. No palette
# reduction, no bit-depth search, no filter heuristic: this is the same rule
# the OBJ writer follows. A PNG that is larger than it needs to be is a
# non-problem; one that quietly re-quantized a game texture is a lie about
# what was decoded.

def png_bytes(width, height, rgba):
    """RGBA8888 rows as a PNG file. `rgba` is `width * height * 4` bytes."""
    import struct
    import zlib
    if width <= 0 or height <= 0:
        raise ValueError("PNG needs a positive extent, got %dx%d"
                         % (width, height))
    need = width * height * 4
    if len(rgba) < need:
        raise ValueError("raster is %d bytes, %dx%d RGBA needs %d"
                         % (len(rgba), width, height, need))

    def chunk(tag, payload):
        return (struct.pack(">I", len(payload)) + tag + payload
                + struct.pack(">I", zlib.crc32(tag + payload) & 0xFFFFFFFF))

    raw = bytearray()
    stride = width * 4
    for y in range(height):
        raw.append(0)                       # filter type 0 (None)
        raw += rgba[y * stride:(y + 1) * stride]
    return (b"\x89PNG\r\n\x1a\n"
            + chunk(b"IHDR", struct.pack(">IIBBBBB", width, height,
                                         8, 6, 0, 0, 0))
            + chunk(b"IDAT", zlib.compress(bytes(raw), 6))
            + chunk(b"IEND", b""))


def indexed_png_bytes(width, height, indices, palette, text=(), bit_depth=8):
    """A palettised image as an **indexed** PNG — color type 3.

    The lossless carrier for a PS2 raster, and the reason the SDK does not use
    DDS for one: a PS2 texture is palettised at 4 or 8 bpp and DDS has no
    indexed format, so a DDS round trip would have to expand to true color and
    then re-quantize. PNG's `PLTE` plus `tRNS` carry the palette *and* its
    per-entry alpha exactly, and the index array survives byte for byte.

    `text` is `[(key, value)]` written as standard `tEXt` chunks. It exists for
    the residue no image format represents — the RenderWare scalars
    (`filtering`, `addressing_u/v`, `raster_type`, `format_code`,
    `raster_version`, `mask`). Putting them in `tEXt` rather than in a sidecar
    keeps one file to hand a modder, and any image editor preserves or ignores
    them without corrupting the pixels.

    `bit_depth` is 4 or 8, matching the raster: a 4 bpp texture stays 4 bpp so
    the file a user edits has the same index space the engine does. Rows are
    packed high nibble first, which is PNG's order and the opposite of the GS's
    -- `model.pixels.swizzle4` owns that difference and this function must not
    restate it.
    """
    import struct
    import zlib
    if width <= 0 or height <= 0:
        raise ValueError("PNG needs a positive extent, got %dx%d"
                         % (width, height))
    if bit_depth not in (4, 8):
        raise ValueError("indexed PNG here is 4 or 8 bpp, not %d" % bit_depth)
    need = width * height
    if len(indices) < need:
        raise ValueError("index array is %d bytes, %dx%d needs %d"
                         % (len(indices), width, height, need))
    if len(palette) > (1 << bit_depth):
        raise ValueError("%d palette entries will not fit %d bpp"
                         % (len(palette), bit_depth))

    def chunk(tag, payload):
        return (struct.pack(">I", len(payload)) + tag + payload
                + struct.pack(">I", zlib.crc32(tag + payload) & 0xFFFFFFFF))

    raw = bytearray()
    for y in range(height):
        raw.append(0)                           # filter type 0 (None)
        row = indices[y * width:(y + 1) * width]
        if bit_depth == 8:
            raw += row
        else:
            for x in range(0, width, 2):
                hi = row[x] & 0x0F
                lo = row[x + 1] & 0x0F if x + 1 < width else 0
                raw.append((hi << 4) | lo)

    plte = bytearray()
    trns = bytearray()
    for entry in palette:
        plte += bytes(entry[:3])
        trns.append(entry[3] if len(entry) > 3 else 255)

    out = [b"\x89PNG\r\n\x1a\n",
           chunk(b"IHDR", struct.pack(">IIBBBBB", width, height,
                                      bit_depth, 3, 0, 0, 0)),
           chunk(b"PLTE", bytes(plte))]
    # Only when something is actually transparent: an all-opaque `tRNS` is 256
    # wasted bytes that says nothing, and its absence already means "opaque".
    if any(v != 255 for v in trns):
        out.append(chunk(b"tRNS", bytes(trns)))
    for key, value in text:
        out.append(chunk(b"tEXt", key.encode("latin-1") + b"\x00"
                         + str(value).encode("latin-1")))
    out.append(chunk(b"IDAT", zlib.compress(bytes(raw), 6)))
    out.append(chunk(b"IEND", b""))
    return b"".join(out)


def track_png(track):
    """A `core.preview.ImageTrack` as PNG bytes.

    Raises `ValueError` for a track with no decoded raster, rather than
    inventing one — `ImageTrack.viewable` is false precisely so that a caller
    can tell the difference between "no image" and "an empty image".
    """
    if not track.viewable:
        raise ValueError("%s has no decoded raster%s"
                         % (track.label or "image",
                            ": " + track.note if track.note else ""))
    return png_bytes(track.width, track.height, track.rgba)


def write_png(track, outdir, name=None):
    """Write one track into `outdir`; returns the path written."""
    if not os.path.isdir(outdir):
        os.makedirs(outdir)
    out = os.path.join(outdir, safe_name(name or track.label or "image")
                       + ".png")
    _put(out, track_png(track))
    return out


def safe_name(name):
    """A label reduced to something a filesystem accepts, non-empty.

    Shared rather than re-derived: `tools.audiopanel` had its own copy, and a
    second one in the image panel would be the ninth private helper doing the
    same job in this project.
    """
    keep = "-_.() "
    out = "".join(c if c.isalnum() or c in keep else "_" for c in name).strip()
    return out or "asset"
