"""
srcsdk.codecs.rwgeometry — semantic decoding of RenderWare geometry.

The first *semantic* layer in the SDK, and the pattern the project is betting
on: it sits on top of the already-proven `rwstream` chunk tree and interprets
the interior of specific leaves. It never re-parses the container, and it cannot
regress it — the 426-file byte-exact round-trip test stands underneath.

What that buys, concretely: this module is read-only interpretation. It has no
`build()` and it does not need one. Editing a `.dff` still goes through
`rwstream`, which preserves every byte it does not model. So a viewer can be
wrong here without ever being able to corrupt a file.

Layout is from RenderWare's own stream format, cross-checked line by line
against the vendored clean-room reference (`Community Tools/librw-master`,
`src/geometry.cpp` `Geometry::streamRead`, `src/clump.cpp` frame/atomic reads).
Independently self-checked on every real file: a decode is only accepted if it
consumes the chunk payload *exactly*, which is the same tiling discipline that
established the container format. A short or long read is an ERROR, not a shrug.

Stdlib-only.
"""
import collections
import struct

from ..bin import rwchunk
from ..bin.binio import BinaryReader, BinaryError, LE
from ..core import provenance
from ..model.mesh import (Mesh, MorphTarget, Scene, Triangle, IDENTITY,
                          MATERIAL_COLOUR, PAINTED, multiply)
from ..model.mesh import TEXTURED as TEXTURED_EXTRA
from ..validate.framework import Checker
from ..core.counts import counted

# Geometry format flags (librw rwobjects.h, Geometry::Flags).
TRISTRIP = 0x0001
POSITIONS = 0x0002
TEXTURED = 0x0004
PRELIT = 0x0008
NORMALS = 0x0010
LIGHT = 0x0020
MODULATE = 0x0040
TEXTURED2 = 0x0080
NATIVE = 0x01000000

FLAG_NAMES = collections.OrderedDict([
    (TRISTRIP, "TRISTRIP"), (POSITIONS, "POSITIONS"), (TEXTURED, "TEXTURED"),
    (PRELIT, "PRELIT"), (NORMALS, "NORMALS"), (LIGHT, "LIGHT"),
    (MODULATE, "MODULATE"), (TEXTURED2, "TEXTURED2"), (NATIVE, "NATIVE"),
])

# Below this RenderWare version the struct carries 3 surface-property floats.
SURFPROPS_BELOW = 0x34000

FRAME_SIZE = 56             # 3x3 basis + position + parent + flags

# Sizes of the on-disc chunk headers, from the Aug 5 DWARF's own names for them.
# These are not librw's reading of the format — they are Criterion's structs,
# compiled into Burnout 2, so the SDK reads the layout the game reads.
GEOMETRY_INFO_SIZE = 16     # RpGeometryChunkInfo
MORPH_TARGET_SIZE = 24      # _rpMorphTarget (NOT RpMorphTarget, which is 28)
MATERIAL_INFO_SIZE = 28     # RpMaterialChunkInfo
CLUMP_INFO_SIZE = 12        # RpClumpChunkInfo
CLUMP_INFO_SIZE_33000 = 4   # RpClumpChunkInfo33000 — numAtomics only

# The version at which a CLUMP's STRUCT grows from {numAtomics} to
# {numAtomics, numLights, numCameras}. The DWARF puts the threshold in the type
# name itself: RpClumpChunkInfo33000 is the pre-3.3 form.
CLUMP_INFO_33000 = 0x33000

# RwTextureFilterMode / RwTextureAddressMode, packed into the TEXTURE chunk's
# 4-byte STRUCT as filtering | addressingU << 8 | addressingV << 12.
FILTER_NAMES = {0: "none", 1: "nearest", 2: "linear",
                3: "mipnearest", 4: "miplinear",
                5: "linearmipnearest", 6: "linearmiplinear"}
ADDRESS_NAMES = {0: "none", 1: "wrap", 2: "mirror", 3: "clamp", 4: "border"}

# Bits 16–23 of that word: `RwTextureStreamFlags`, and **now nameable**.
#
# `babintex.c` writes `... | ((flags & 0xFF) << 16)` where `flags` is one of
# `rwNATEXTURESTREAMFLAG = 0x00` or `rwTEXTURESTREAMFLAGSUSERMIPMAPS = 0x01`.
# Every texture in the corpus carries 0x01, which used to be an argument against
# naming the bit — a value that never varies cannot discriminate between
# readings. The vendor's source removes the need to discriminate: there are only
# two values and this is the one meaning "the file supplies its own mipmaps".
#
# The reader **masks these bits off** (`filterAddressing & (FILTERMODEMASK |
# ADDRESSINGMASK)`), so they never reach the runtime texture. Written and
# ignored, exactly like a `.dic`'s count prefix.
TEX_FLAGS_SHIFT = 16
TEX_FLAG_NONE = 0x00            # rwNATEXTURESTREAMFLAG
TEX_FLAG_USER_MIPMAPS = 0x01    # rwTEXTURESTREAMFLAGSUSERMIPMAPS
TEX_FLAG_NAMES = {TEX_FLAG_NONE: "none",
                  TEX_FLAG_USER_MIPMAPS: "user mipmaps"}


def texture_flag_name(flags):
    """`RwTextureStreamFlags` as a word, or the raw value if unrecognised."""
    return TEX_FLAG_NAMES.get(flags, "0x%02X (not one of the two defined)"
                              % (flags & 0xFF))

#: `pipeline` is the engine's own number for how the material is drawn, or 0.
Material = collections.namedtuple(
    "Material", "flags color unused textured ambient specular diffuse texture "
                "pipeline")
Material.__new__.__defaults__ = (0,)

#: Criterion's material plugin: two words, the first the pipeline number that
#: `RpMaterial +28` holds at run time. An Xbox car's `.dff` and the PS2 car
#: built from the same model carry the same ones (`compact`: 12, 13, 1, 4, 2,
#: 3, 15, 14, 10; 2026-12-23).
ID_PIPELINE_PLUGIN = 0x165
#: The two that take a paint color: a player's car, and a traffic vehicle.
PIPELINE_PAINTED_CAR, PIPELINE_PAINTED_TRAFFIC = 1, 5
PAINTED_PIPELINES = (PIPELINE_PAINTED_CAR, PIPELINE_PAINTED_TRAFFIC)
#: The two that draw glass, a player's car's and a traffic vehicle's. A `.dff`
#: names `glass` there, which `CPowerPipe::Init` loads as `mpGlassCrackTexture`:
#: the engine puts `mpGlassNormalTexture` on glass until it breaks.
GLASS_PIPELINES = (4, 7)
#: The name it reads that texture by. The PS2 car files name none at all.
GLASS_TEXTURE = "carglass"
#: The tires of all traffic, eight to a picture.
TIRE_TEXTURE = "wheels"
#: What an Xbox car's glass is drawn in, whatever its file says: both loaders
#: write white at alpha 64 [decoded: Xbox NTSC-U `default.xbe` 0xA1ADE for a
#: player's car, 0x96EAF for traffic]. PS2 and GameCube use the same.
GLASS_COLOUR = (1.0, 1.0, 1.0, 64 / 255.0)
#: The pipelines of a body panel: painted, painted traffic, and traffic that
#: takes no paint. The atomic that has one is the body, and the others are
#: the wheels.
BODY_PIPELINES = PAINTED_PIPELINES + (9,)
MESH_ROLE = "srcsdk.mesh_role"
TextureRef = collections.namedtuple(
    "TextureRef", "name mask filtering addressing_u addressing_v flags")


class GeometryDecodeError(Exception):
    """The chunk did not decode cleanly. Carries how far it got."""


def flag_names(flags):
    got = [n for bit, n in FLAG_NAMES.items() if flags & bit]
    extra = flags & ~sum(FLAG_NAMES)
    if extra:
        got.append("0x%X?" % extra)
    return got


def texcoord_sets(flags):
    """librw: bits 16–23 hold the count; older files use the TEXTURED flags."""
    n = (flags & 0x00FF0000) >> 16
    if n:
        return n
    return 1 if flags & TEXTURED else 2 if flags & TEXTURED2 else 0


# --------------------------------------------------------------- geometry ----
def decode_geometry(geom_chunk, name="geometry"):
    """A GEOMETRY chunk (rwchunk.RwChunk) → Mesh.

    Raises GeometryDecodeError if the STRUCT payload is not consumed exactly.
    """
    if geom_chunk.type_id != rwchunk.ID_GEOMETRY:
        raise GeometryDecodeError("not a GEOMETRY chunk: %s" % geom_chunk.name)
    struct_chunk = geom_chunk.child(rwchunk.ID_STRUCT)
    if struct_chunk is None or struct_chunk.is_container:
        raise GeometryDecodeError("GEOMETRY has no STRUCT leaf")

    version, _ = rwchunk.unpack_version(struct_chunk.version)
    blob = struct_chunk.leaf_bytes()
    r = BinaryReader(blob, endian=LE, path="GEOMETRY/STRUCT")

    flags = r.u32()
    num_tris = r.i32()
    num_verts = r.i32()
    num_morphs = r.i32()
    if num_tris < 0 or num_verts < 0 or num_morphs < 1:
        raise GeometryDecodeError(
            "implausible counts: %d tris, %d verts, %d morph targets"
            % (num_tris, num_verts, num_morphs))

    if version < SURFPROPS_BELOW:
        r.array("f32", 3)                       # ambient, specular, diffuse

    colors = []
    uvs = []
    triangles = []
    if not (flags & NATIVE):
        if flags & PRELIT:
            raw = r.bytes(4 * num_verts)
            colors = [tuple(raw[i:i + 4]) for i in range(0, len(raw), 4)]
        for _ in range(texcoord_sets(flags)):
            uvs.append([(r.f32(), r.f32()) for _ in range(num_verts)])
        for _ in range(num_tris):
            w0 = r.u32()
            w1 = r.u32()
            # librw: v0 = w0>>16, v1 = w0 & 0xFFFF, v2 = w1>>16, mat = w1 & 0xFFFF
            triangles.append(Triangle(w0 >> 16, w0 & 0xFFFF,
                                      w1 >> 16, w1 & 0xFFFF))

    # Every morph target is read, and every one is kept. The loop always
    # consumed them all — that exact consumption is what proves the layout --
    # but it used to discard all but the first, which threw away the only part
    # of RpMorphTarget a stream actually carries. Keeping them costs nothing
    # and makes the count checkable against `numMorphTargets`.
    morphs = []
    for _ in range(num_morphs):
        sphere = tuple(r.array("f32", 4))
        has_verts = r.i32()
        has_norms = r.i32()
        vs = [(r.f32(), r.f32(), r.f32()) for _ in range(num_verts)] \
            if has_verts else []
        ns = [(r.f32(), r.f32(), r.f32()) for _ in range(num_verts)] \
            if has_norms else []
        morphs.append(MorphTarget(sphere, vs, ns))

    left = r.remaining()
    if left:
        raise GeometryDecodeError(
            "STRUCT not consumed exactly: %d of %d bytes left over"
            % (left, len(blob)))

    # Morph target 0 is the base pose — the one a mesh without animation
    # shows, and the only one every Burnout 2 asset has.
    base = morphs[0] if morphs else MorphTarget((0.0,) * 4, [], [])
    mesh = Mesh(name, base.vertices, triangles, base.normals, uvs, colors,
                _material_names(geom_chunk))
    mesh.morph_targets = morphs
    return mesh


# ------------------------------------------------------------- materials ----
def decode_texture(tex_chunk):
    """A TEXTURE chunk → TextureRef, or None if it does not decode.

    The STRUCT is **four bytes on disc**, not the twelve of the DWARF's
    `rpTextureChunkInfo`. That struct is the *unpacked runtime* form; the
    stream packs the three enums into one word. Same runtime-versus-stream
    distinction that separates `RwFrame` (176) from the 56-byte frame record --
    and the reason a DWARF `sizeof` is never taken as a file layout here.

    The two STRINGs are the texture name and the mask name, in that order.
    """
    if tex_chunk is None or not tex_chunk.is_container:
        return None
    st = tex_chunk.child(rwchunk.ID_STRUCT)
    if st is None or st.is_container or len(st.leaf_bytes()) < 4:
        return None
    word = struct.unpack_from("<I", st.leaf_bytes(), 0)[0]
    names = [c.leaf_bytes().split(b"\0")[0].decode("latin1")
             for c in tex_chunk.children
             if c.type_id == rwchunk.ID_STRING and not c.is_container]
    return TextureRef(
        name=names[0] if names else "",
        mask=names[1] if len(names) > 1 else "",
        filtering=word & 0xFF,
        addressing_u=(word >> 8) & 0xF,
        addressing_v=(word >> 12) & 0xF,
        flags=word >> TEX_FLAGS_SHIFT)


def decode_material(mat_chunk):
    """A MATERIAL chunk → Material, or None if it does not decode.

    Layout is `RpMaterialChunkInfo` straight out of the Aug 5 DWARF:
    `{i32 flags; RwRGBA color; i32 unused; i32 textured; RwSurfaceProperties
    surfaceProps}` = 28 bytes, which is exactly the size every MATERIAL STRUCT
    in the corpus declares.

    **`unused` really is unused, and the assets prove it.** Six of the eight
    corpus materials carry `0xCCCCCCCC` there — the MSVC uninitialized-stack
    fill pattern — and the other two carry what look like leaked pointers
    (`0x0030CCF4`, `0x0030B784`). The exporter wrote whatever was on its stack.
    So the field is preserved verbatim rather than recomputed: nothing could
    recompute it, and an authoring tool that zeroed it would change the file
    for no reason.
    """
    if mat_chunk is None or not mat_chunk.is_container:
        return None
    st = mat_chunk.child(rwchunk.ID_STRUCT)
    if st is None or st.is_container:
        return None
    p = st.leaf_bytes()
    if len(p) < MATERIAL_INFO_SIZE:
        return None
    flags, r, g, b, a, unused, textured = struct.unpack_from("<IBBBBii", p, 0)
    amb, spec, diff = struct.unpack_from("<3f", p, 16)
    return Material(flags=flags, color=(r, g, b, a), unused=unused,
                    textured=textured, ambient=amb, specular=spec,
                    diffuse=diff,
                    texture=decode_texture(mat_chunk.child(rwchunk.ID_TEXTURE)),
                    pipeline=_pipeline(mat_chunk))


def _pipeline(mat_chunk):
    ext = mat_chunk.child(rwchunk.ID_EXTENSION)
    if ext is None or not ext.is_container:
        return 0
    for plugin in ext.children:
        if plugin.type_id == ID_PIPELINE_PLUGIN and not plugin.is_container:
            body = plugin.leaf_bytes()
            if len(body) >= 4:
                return struct.unpack_from("<I", body, 0)[0]
    return 0


def pipelines(stream):
    """The pipeline numbers a stream's materials name."""
    return {_pipeline(chunk) for chunk in stream.find_all(rwchunk.ID_MATERIAL)}


def draw_state(material, modulated):
    """What one material says about its draw, as mesh extras.

    A material with a texture is drawn in its color only where the geometry
    says so (`MODULATE`) or one of the engine's own pipelines draws it; one
    without is nothing but its color.
    """
    if material is None:
        return {}
    out = {}
    bare = material.texture is None or not material.texture.name
    colour = tuple(c / 255.0 for c in material.color)
    if bare:
        out[TEXTURED_EXTRA] = False
    if bare or ((modulated or material.pipeline)
                and colour != (1.0, 1.0, 1.0, 1.0)):
        out[MATERIAL_COLOUR] = colour
    if material.pipeline in PAINTED_PIPELINES:
        out[PAINTED] = True
    if material.pipeline in GLASS_PIPELINES:
        out[MESH_ROLE] = "glass"
        out[MATERIAL_COLOUR] = GLASS_COLOUR
    return out


def vehicle_alpha(geometries):
    """How an Xbox car's pictures use their alpha: `{name: (mode, cutoff)}`.

    `geometries` is one list of materials each. A body picture's alpha is how
    much it shines, and only glass is see-through [decoded: `default.xbe`
    0x6F059 turns blending off for the car, 0x6F341 on for pipelines 4 and 7
    alone; the damaged car and traffic at 0x707BC and 0x70B12 do the same, and
    both loaders set the alpha of everything else to 255]. A wheel is drawn
    with the alpha test on (0x702A1), which cuts a round tire out of the
    squares that wear traffic's own tire picture. A file whose materials name
    no pipeline is not a car and gets nothing.
    """
    out = {}
    for row in geometries:
        row = [m for m in row if m is not None]
        body = any(m.pipeline in BODY_PIPELINES for m in row)
        for m in row:
            name = m.texture.name if m.texture is not None else ""
            if m.pipeline and name == TIRE_TEXTURE:
                out[name] = ("MASK", .5)
            elif body and name and m.pipeline not in GLASS_PIPELINES:
                out[name] = ("OPAQUE", .5)
    return out


def decode_materials(geom_chunk):
    """Every material of a GEOMETRY's MATLIST, in file order.

    Entries that do not decode become None rather than being dropped, so the
    list stays index-aligned with the material indices in the triangle list --
    which is what makes `Triangle.material` meaningful.
    """
    out = []
    matlist = geom_chunk.child(rwchunk.ID_MATLIST)
    if matlist is None or not matlist.is_container:
        return out
    for mat in matlist.children:
        if mat.type_id != rwchunk.ID_MATERIAL:
            continue
        out.append(decode_material(mat))
    return out


def _material_names(geom_chunk):
    """Display names for a mesh's materials — the texture name where there is
    one, a positional label where there is not."""
    out = []
    for m in decode_materials(geom_chunk):
        nm = m.texture.name if (m is not None and m.texture is not None) else ""
        out.append(nm or "material%d" % len(out))
    return out


# ------------------------------------------------------------------ clump ----
def decode_frames(framelist_chunk):
    """FRAMELIST → [(transform 4x3, parent_index)] in file order."""
    if framelist_chunk is None or not framelist_chunk.is_container:
        return []
    st = framelist_chunk.child(rwchunk.ID_STRUCT)
    if st is None or st.is_container:
        return []
    blob = st.leaf_bytes()
    r = BinaryReader(blob, endian=LE, path="FRAMELIST/STRUCT")
    n = r.i32()
    if n < 0 or 4 + n * FRAME_SIZE > len(blob):
        return []
    frames = []
    for _ in range(n):
        m = r.array("f32", 9)                   # right, up, at
        p = r.array("f32", 3)                   # position
        parent = r.i32()
        r.u32()                                 # matrix flags (unused on read)
        frames.append((tuple(m) + tuple(p), parent))
    return frames


def _world_transform(frames, index):
    """Compose a frame's transform up its parent chain to scene space."""
    m = IDENTITY
    seen = set()
    while 0 <= index < len(frames) and index not in seen:
        seen.add(index)                          # cycle guard: files are data
        local, parent = frames[index]
        m = multiply(m, local)
        index = parent
    return m


def decode_clump(clump_chunk, name="clump"):
    """CLUMP → Scene. Missing or undecodable parts are skipped, not fatal:
    a partial model on screen beats an empty window."""
    scene = Scene(name)
    frames = decode_frames(clump_chunk.child(rwchunk.ID_FRAMELIST))

    geoms = []
    states = []
    worn = []
    glist = clump_chunk.child(rwchunk.ID_GEOMETRYLIST)
    if glist is not None and glist.is_container:
        for g in glist.children:
            if g.type_id != rwchunk.ID_GEOMETRY:
                continue
            try:
                geoms.append(decode_geometry(g, "geometry%d" % len(geoms)))
            except (GeometryDecodeError, BinaryError, ValueError):
                geoms.append(None)               # keep the index alignment
                states.append([])
                continue
            info = g.child(rwchunk.ID_STRUCT).leaf_bytes()
            modulated = struct.unpack_from("<I", info, 0)[0] & MODULATE
            states.append([])
            worn.append(decode_materials(g))
            for k, material in enumerate(worn[-1]):
                states[-1].append(draw_state(material, modulated))
                if material is None or material.texture is None \
                        or not material.texture.name:
                    scene.material_states[geoms[-1].materials[k]] = "untextured"
    for g in geoms:
        scene.add_mesh(g if g is not None else Mesh("undecoded"))

    atomics = [c for c in (clump_chunk.children or ())
               if c.type_id == rwchunk.ID_ATOMIC]
    for i, atom in enumerate(atomics):
        st = atom.child(rwchunk.ID_STRUCT) if atom.is_container else None
        frame_idx = geom_idx = 0
        if st is not None and not st.is_container and len(st.leaf_bytes()) >= 8:
            ar = BinaryReader(st.leaf_bytes(), endian=LE, path="ATOMIC/STRUCT")
            frame_idx = ar.i32()
            geom_idx = ar.i32()
        if 0 <= geom_idx < len(scene.meshes):
            scene.instances.append(
                (geom_idx, _world_transform(frames, frame_idx),
                 "atomic%d" % i))

    if not scene.instances:
        # No atomics (or none resolvable): show the geometry where it sits.
        scene.instances = [(i, IDENTITY, "geometry%d" % i)
                           for i in range(len(scene.meshes))]
    scene.material_alpha.update(vehicle_alpha(worn))
    scene = _apart(scene, states)
    for k, (index, _transform, _label) in enumerate(scene.instances):
        state = scene.mesh_extras_for(k) or {}
        if state.get(MESH_ROLE) == "glass":
            scene.meshes[index].materials = [
                GLASS_TEXTURE for _name in scene.meshes[index].materials]
    return scene


def _apart(scene, states):
    """Give every placement the draw state of its materials.

    A placement states one. Where the materials of one geometry are drawn
    differently (a car body is painted panels, lamps, and glass), the
    geometry becomes one mesh per material, each with the vertices it uses.
    """
    if not any(state for row in states for state in row):
        return scene
    placed, parts = scene.instances, {}
    scene.instances = []
    scene.instance_extras, scene.instance_mesh_extras = [], []
    for index, transform, label in placed:
        rows = states[index] if index < len(states) else []
        used = sorted({t.material for t in scene.meshes[index].triangles})
        kinds = [rows[k] if isinstance(k, int) and k < len(rows) else {}
                 for k in used]
        if not kinds or all(kind == kinds[0] for kind in kinds):
            scene.place(index, transform, label,
                        mesh_extras=dict(kinds[0]) if kinds else None)
            continue
        if index not in parts:
            parts[index] = [(scene.add_mesh(_one_material(scene.meshes[index], k)),
                             kind) for k, kind in zip(used, kinds)]
        for at, (part, kind) in enumerate(parts[index]):
            scene.place(part, transform, "%s/%d" % (label, at),
                        mesh_extras=dict(kind))
    gone = set(parts)
    keep = [k for k in range(len(scene.meshes)) if k not in gone]
    new = {old: at for at, old in enumerate(keep)}
    scene.meshes = [scene.meshes[k] for k in keep]
    scene.instances = [(new[k], m, label) for k, m, label in scene.instances]
    return scene


def _one_material(mesh, slot):
    """The triangles of `mesh` drawn with material `slot`, on their own."""
    triangles = [t for t in mesh.triangles if t.material == slot]
    order = sorted({i for t in triangles for i in (t.a, t.b, t.c)})
    at = {old: new for new, old in enumerate(order)}
    pick = lambda rows: [rows[i] for i in order] if rows else []
    out = Mesh("%s/%s" % (mesh.name, mesh.materials[slot]
                          if slot < len(mesh.materials) else slot),
               pick(mesh.vertices),
               [Triangle(at[t.a], at[t.b], at[t.c], 0) for t in triangles],
               pick(mesh.normals), [pick(uv) for uv in mesh.uvs],
               pick(mesh.colors), [mesh.materials[slot]]
               if slot < len(mesh.materials) else [])
    out.morph_targets = [MorphTarget(m.sphere, pick(m.vertices), pick(m.normals))
                         for m in mesh.morph_targets]
    return out


def scene_from_stream(stream, name="scene"):
    """Every CLUMP in an RwStream, merged into one Scene. None if there is no
    geometry — callers use that to decide whether to offer a viewport."""
    clumps = stream.find_all(rwchunk.ID_CLUMP)
    if not clumps:
        return None
    scene = Scene(name)
    for ci, clump in enumerate(clumps):
        sub = decode_clump(clump, "clump%d" % ci)
        base = len(scene.meshes)
        scene.meshes.extend(sub.meshes)
        scene.material_states.update(sub.material_states)
        scene.material_alpha.update(sub.material_alpha)
        for k, (idx, m, label) in enumerate(sub.instances):
            scene.place(base + idx, m, label,
                        mesh_extras=sub.mesh_extras_for(k))
    return scene if scene.meshes else None


# ------------------------------------------------------------- validation ----
def validate_scene(scene, report_subject="rwgeometry"):
    """Structural checks on a decoded scene. Index range is the important one:
    an out-of-range triangle is how a wrong layout announces itself."""
    c = Checker(report_subject)
    c.error(bool(scene.meshes), "NO_GEOMETRY", "scene has no meshes",
            "rwgeo.struct")
    for mi, mesh in enumerate(scene.meshes):
        where = "mesh[%d]" % mi
        nv = len(mesh.vertices)
        bad = [t for t in mesh.triangles
               if max(t.a, t.b, t.c) >= nv or min(t.a, t.b, t.c) < 0]
        c.error(not bad, "TRI_INDEX_RANGE",
                "%s outside %d vertices"
                % (counted(len(bad), "triangle indexes", "triangles index"),
                   nv),
                "rwgeo.tris", where)
        if mesh.normals:
            c.error(len(mesh.normals) == nv, "NORMAL_COUNT",
                    "%d normals for %d vertices" % (len(mesh.normals), nv),
                    "rwgeo.struct", where)
        for si, uvset in enumerate(mesh.uvs):
            c.error(len(uvset) == nv, "UV_COUNT",
                    "uv set %d has %d entries for %d vertices"
                    % (si, len(uvset), nv), "rwgeo.struct", where)
        if mesh.colors:
            c.error(len(mesh.colors) == nv, "COLOR_COUNT",
                    "%d prelit colors for %d vertices"
                    % (len(mesh.colors), nv), "rwgeo.struct", where)
        c.warn(not mesh.is_degenerate() or not mesh.triangles,
               "DEGENERATE", "no triangle has three distinct vertices",
               "rwgeo.tris", where)
        for ti, mt in enumerate(mesh.morph_targets):
            # A target that declares vertices must declare all of them. The
            # count is the file's own numVertices, so a short array means the
            # per-target layout is being read wrong.
            c.error(not mt.vertices or len(mt.vertices) == nv,
                    "MORPH_VERTEX_COUNT",
                    "morph target %d has %d vertices for %d declared"
                    % (ti, len(mt.vertices), nv),
                    "rwgeo.morph", where)
            c.error(not mt.normals or len(mt.normals) == nv,
                    "MORPH_NORMAL_COUNT",
                    "morph target %d has %d normals for %d vertices"
                    % (ti, len(mt.normals), nv), "rwgeo.morph", where)
        if mesh.morph_targets:
            # The base pose is target 0 by definition; if it were not, every
            # consumer of `mesh.vertices` would be looking at the wrong pose.
            c.error(mesh.morph_targets[0].vertices == mesh.vertices,
                    "MORPH_BASE_POSE",
                    "morph target 0 is not the mesh's base pose",
                    "rwgeo.morph", where)
        c.count("vertices", nv)
        c.count("triangles", len(mesh.triangles))
        c.count("morph_targets", len(mesh.morph_targets))
    c.count("meshes", len(scene.meshes))
    c.count("instances", len(scene.instances))
    return c.done()


CLAIMS = (
    provenance.Claim(
        "rwgeo.struct",
        "A RenderWare GEOMETRY chunk's STRUCT leaf begins with "
        "RpGeometryChunkInfo {i32 format, i32 numTriangles, i32 numVertices, "
        "i32 numMorphTargets} = 16 bytes, then (below RW 3.4) 3 "
        "surface-property floats, then optional prelit RGBA, texture "
        "coordinate sets, the triangle list, and per morph target a bounding "
        "sphere plus optional vertex and normal arrays.",
        provenance.OBS,
        builds=("PS2 Aug5 Prototype", "PS2 Retail", "Xbox Retail"),
        witnesses=(provenance.OFFICIAL, provenance.BURNOUT, provenance.REVERSED),
        evidence="**Criterion's own struct, from the Aug 5 DWARF**: "
                 "RpGeometryChunkInfo is 16 bytes with members format +0, "
                 "numTriangles +4, numVertices +8, numMorphTargets +12 -- the "
                 "exact field order and offsets this decoder reads. That "
                 "upgrades the header from librw's clean-room reading [SUP] to "
                 "the layout the game itself was compiled against [OBS]. The "
                 "remainder of the payload is still librw's reading, "
                 "self-checked on every corpus .dff: the decode consumes each "
                 "STRUCT payload exactly, which a wrong layout would not.",
        reproduce="python -m srcsdk.tools.rwdump --geometry --corpus"),
    provenance.Claim(
        "rwgeo.morph",
        "Each morph target in the stream is _rpMorphTarget {RwSphere "
        "boundingSphere; i32 pointsPresent; i32 normalsPresent} = 24 bytes, "
        "followed by numVertices positions if pointsPresent and numVertices "
        "normals if normalsPresent. Target 0 is the base pose.",
        provenance.OBS,
        builds=("PS2 Aug5 Prototype", "PS2 Retail", "Xbox Retail"),
        witnesses=(provenance.OFFICIAL, provenance.BURNOUT, provenance.REVERSED),
        evidence="The Aug 5 DWARF declares _rpMorphTarget at 24 bytes with "
                 "boundingSphere +0 (RwSphere, 16), pointsPresent +16 and "
                 "normalsPresent +20 -- exactly what this loop reads. Note it "
                 "is a *different type* from the 28-byte runtime RpMorphTarget "
                 "{parentGeom, boundingSphere, verts, normals}: the runtime "
                 "struct carries pointers, the stream record carries presence "
                 "flags. Corpus measurement: every GEOMETRY chunk in all 8 "
                 "Burnout 2 .dff declares numMorphTargets == 1, so no shipped "
                 "RenderWare asset exercises a second target. Burnout 2's "
                 "actual multi-pose geometry is the car (.rcx pXYZ2ADC / "
                 "pNormal2), whose scale and origin remain open.",
        reproduce="python -m unittest srcsdk.tests.test_rwgeometry"),
    provenance.Claim(
        "rwgeo.material",
        "A MATERIAL chunk's STRUCT is RpMaterialChunkInfo {i32 flags; RwRGBA "
        "color; i32 unused; i32 textured; RwSurfaceProperties surfaceProps} = "
        "28 bytes. The `unused` field is genuinely unused and must be carried "
        "verbatim, not recomputed.",
        provenance.OBS,
        builds=("PS2 Aug5 Prototype", "PS2 Retail", "Xbox Retail"),
        witnesses=(provenance.OFFICIAL, provenance.BURNOUT, provenance.REVERSED),
        evidence="The Aug 5 DWARF declares RpMaterialChunkInfo at 28 bytes "
                 "with flags +0, color +4, unused +8, textured +12 and "
                 "surfaceProps +16, and every MATERIAL STRUCT in the corpus "
                 "declares exactly 28 bytes. The `unused` field is "
                 "self-evidencing: six of the eight corpus materials hold "
                 "0xCCCCCCCC there -- the MSVC uninitialised-stack fill -- and "
                 "the two KOJACK materials hold what read as leaked pointers "
                 "(0x0030CCF4 on PS2, 0x0030B784 on Xbox). The exporter wrote "
                 "stack garbage, so no model can regenerate the value and the "
                 "SDK preserves it.",
        reproduce="python -m unittest srcsdk.tests.test_rwgeometry"),
    provenance.Claim(
        "rwgeo.texture",
        "A TEXTURE chunk's STRUCT is four bytes: filtering in bits 0-7, "
        "addressingU in bits 8-11, addressingV in bits 12-15 and the texture "
        "stream flags in bits 16-23; the two following STRINGs are the texture "
        "name and the mask name. The flags byte is written but **masked off on "
        "read**, so it has no runtime effect.",
        provenance.OBS,
        builds=("PS2 Retail", "Xbox Retail"),
        witnesses=(provenance.OFFICIAL, provenance.BURNOUT,
                   provenance.COMMUNITY),
        tier=provenance.DECLARED,
        evidence="**Was [INF] until 2026-07-29, pending 'an asset varies or a "
                 "Burnout 2 reader is disassembled'. Neither happened; the "
                 "vendor's own writer arrived instead.** `babintex.c` builds the "
                 "word in one expression -- `(texture->filterAddressing & "
                 "(rwTEXTUREFILTERMODEMASK | rwTEXTUREADDRESSINGMASK)) | "
                 "((flags & 0xFF) << 16)` -- with `rwTEXTUREFILTERMODEMASK = "
                 "0x000000FF`, and its own comment states the V packing: "
                 "'shift up the V an extra 4 bits to pack into 8 bits with "
                 "addressing U'. The D3D8 reader spells the unpack out field by "
                 "field (`& 0xFF`, `>> 8 & 0x0F`, `>> 12 & 0x0F`). "
                 "**This also identifies the stray bit 16** that made the "
                 "corpus value 0x00011102 rather than 0x1102: bits 16-23 are "
                 "`flags`, and `rwTEXTURESTREAMFLAGSUSERMIPMAPS = 0x01` against "
                 "`rwNATEXTURESTREAMFLAG = 0x00`, so every Burnout texture "
                 "declares user-supplied mipmaps. The reader masks those bits "
                 "away, which is the same write-then-ignore pattern as the "
                 "`.dic` count prefix -- two independent places where Criterion "
                 "records something the engine does not consume. "
                 "The DWARF is still not a witness here and the reason still "
                 "holds: `rpTextureChunkInfo` is 12 bytes with three separate "
                 "enum members, the *unpacked runtime* form rather than the "
                 "stream record. librw's Texture::streamRead agrees with the "
                 "vendor on the three low fields and does not model the flags.",
        reproduce="python -m unittest srcsdk.tests.test_rwgeometry"),
    provenance.Claim(
        "rwgeo.tris",
        "Each triangle is two u32: {v0 = w0>>16, v1 = w0 & 0xFFFF} and "
        "{v2 = w1>>16, materialIndex = w1 & 0xFFFF}.",
        provenance.SUP,
        builds=("PS2 Retail", "Xbox Retail"),
        witnesses=(provenance.BURNOUT, provenance.REVERSED, provenance.COMMUNITY),
        evidence="librw Geometry::streamRead triangle loop. Corroborated "
                 "independently: every decoded triangle indexes inside the "
                 "declared vertex count, and material indices stay inside the "
                 "MATLIST -- both would fail under a wrong field order.",
        reproduce="python -m srcsdk.tools.rwdump --geometry --corpus"),
    provenance.Claim(
        "rwgeo.frames",
        "A FRAMELIST STRUCT is {i32 count} then per frame a 3x3 basis, a "
        "position, an i32 parent index and a u32 flag word (56 bytes).",
        provenance.SUP,
        builds=("PS2 Retail", "Xbox Retail"),
        witnesses=(provenance.OFFICIAL, provenance.BURNOUT, provenance.REVERSED),
        evidence="librw src/clump.cpp frame list read; the declared count times "
                 "56 plus the leading i32 equals the observed STRUCT size in "
                 "every corpus .dff.",
        reproduce="python -m srcsdk.tools.rwdump --geometry --corpus"),
)
