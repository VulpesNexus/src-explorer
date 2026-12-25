"""
srcsdk.model.gltf — write a `model.mesh.Scene` as binary glTF 2.0 (`.glb`).

Why this exists beside `model.export`'s OBJ writer, in one measurement: **every
one of `APTL.PSW`'s 2,244 meshes carries per-vertex color, and OBJ cannot
represent it.** A Burnout track's only lighting is prelit vertex color --
`psw.adc` reads it out of the V4-8 array at VU address 2 — so exporting a
track to OBJ discards 100% of its lighting and the model arrives flat gray.
That is not a preference between containers; it is the reference exporter
losing decoded data.

The same survey settles the rest of the comparison, and each row is a count
from this corpus rather than a general claim about the formats:

  | what the decoder produced      | measured           | OBJ | glTF |
  |--------------------------------|--------------------|-----|------|
  | positions, UVs, triangles      | everywhere         | yes | yes  |
  | **per-vertex color**          | 2,244/2,244 world  | no  | yes  |
  | normals                        | 25/28 car meshes   | no* | yes  |
  | materials with texture maps    | 1 car, 103 world   | .mtl| yes  |
  | **instancing**                 | 34 car, 2,244 world| no  | yes  |
  | exact float32                  | always             | text| yes  |
  | one file                       | 104 for one track  | no  | yes  |

  \\* OBJ *can* carry `vn`; `model.export` deliberately writes none, and did so
  because normals were undecoded when it was written. They are decoded now.

**Instancing is the difference that shows up as a file size.** OBJ has no node
graph, so a mesh drawn N times is written N times with its vertices baked --
which is why a car with 28 meshes and 34 placements exports 942 KB of text. A
glTF node references a mesh, so the same car writes each mesh once and places
it with a matrix, exactly as the engine does.

Rules kept from the OBJ writer, because they are the reason it is trusted:

  * **Coordinates go out as the decoder produced them.** No axis flip, no unit
    scale, no recentering. glTF declares Y-up and Burnout is Y-up, so nothing
    has to be asserted; had it not been, the fix would be a documented
    transform and not a silent one here.
  * **Nothing is written that was not decoded.** A mesh with no normals gets no
    `NORMAL` accessor rather than a generated one.
  * **The exporter is a witness, not a second decoder.** It never merges, welds
    or re-winds.

`.glb` rather than `.gltf` + `.bin` + loose PNGs: one file that carries the
geometry *and* its textures is the thing a person can actually hand to someone
else, and it is what makes "exported with its textures" true rather than "next
to its textures".

Stdlib-only — `json` and `struct`.
"""
import collections
import json
import struct

MAGIC = 0x46546C67                  # 'glTF'
VERSION = 2
CHUNK_JSON = 0x4E4F534A             # 'JSON'
CHUNK_BIN = 0x004E4942              # 'BIN\0'

# glTF component types (accessor.componentType)
FLOAT = 5126
UNSIGNED_INT = 5125
UNSIGNED_SHORT = 5123
UNSIGNED_BYTE = 5121

ARRAY_BUFFER = 34962
ELEMENT_ARRAY_BUFFER = 34963

#: glTF sampler wrap enums for the modes a scene's ``material_wrap`` states
#: (``model.export.material_wrap``): REPEAT, MIRRORED_REPEAT, CLAMP_TO_EDGE.
GL_WRAP = {"repeat": 10497, "mirror": 33648, "clamp": 33071}


def _pad4(blob, fill=b"\0"):
    over = len(blob) % 4
    return blob + fill * (4 - over) if over else blob


class _Buffer(object):
    """The single binary blob, and the views and accessors into it.

    glTF requires each buffer view to start on a multiple of its component
    size; keeping every append 4-aligned satisfies that for every type used
    here and costs at most three bytes per view.
    """

    def __init__(self):
        self.data = bytearray()
        self.views = []
        self.accessors = []

    def view(self, blob, target=None):
        self.data.extend(b"\0" * ((-len(self.data)) % 4))
        view = {"buffer": 0, "byteOffset": len(self.data),
                "byteLength": len(blob)}
        if target is not None:
            view["target"] = target
        self.data.extend(blob)
        self.views.append(view)
        return len(self.views) - 1

    def accessor(self, view, component, count, kind, minimum=None,
                 maximum=None, normalized=False):
        acc = {"bufferView": view, "componentType": component,
               "count": count, "type": kind}
        if minimum is not None:
            acc["min"] = list(minimum)
            acc["max"] = list(maximum)
        if normalized:
            acc["normalized"] = True
        self.accessors.append(acc)
        return len(self.accessors) - 1


#: A glTF document is JSON, and **JSON has no Infinity or NaN**. A single
#: non-finite coordinate therefore does not merely look wrong — it makes the
#: whole file unreadable, and Blender rejects it outright with "Bad glTF: json
#: contained Infinity". So this is a hard correctness boundary, not a tidiness
#: one, and the guard belongs here rather than in any one decoder: whatever
#: produced the value, this module must never emit an invalid file.
#:
#: The substitute is 0.0 rather than a clamp to the finite range, because a
#: clamped coordinate is a plausible-looking lie about where a vertex is and a
#: zero is obviously an artifact. `sanitised_vertices` counts them so a caller
#: can report the loss instead of discovering it in a viewport.
NON_FINITE_SUBSTITUTE = 0.0


def _finite(x):
    return x if -3.4e38 <= x <= 3.4e38 and x == x else NON_FINITE_SUBSTITUTE


def _vec3(buf, values, target=ARRAY_BUFFER, bounds=False):
    clean = []
    dirty = 0
    for v in values:
        row = [_finite(float(c)) for c in v[:3]]
        if row != [float(c) for c in v[:3]]:
            dirty += 1
        clean.append(row)
    if dirty:
        buf.sanitised_vertices = getattr(buf, "sanitised_vertices", 0) + dirty
    blob = struct.pack("<%df" % (len(clean) * 3),
                       *[c for v in clean for c in v])
    view = buf.view(blob, target)
    lo = hi = None
    if bounds and clean:
        lo = [min(v[i] for v in clean) for i in range(3)]
        hi = [max(v[i] for v in clean) for i in range(3)]
    return buf.accessor(view, FLOAT, len(clean), "VEC3", lo, hi)


def _vec2(buf, values):
    # Finite for the reason `_vec3` is: glTF forbids NaN and infinity in an
    # accessor as well as in its JSON.
    blob = struct.pack("<%df" % (len(values) * 2),
                       *[_finite(float(c)) for v in values for c in v[:2]])
    return buf.accessor(buf.view(blob, ARRAY_BUFFER), FLOAT, len(values),
                        "VEC2")


#: **A PlayStation 2 vertex color is unity at 128, not at 255.** The GS's
#: MODULATE texture function computes `C = (Ct * Cf) >> 7`, so `Cf == 128`
#: leaves the texture unchanged and anything above it deliberately
#: over-brightens. This project already states the same convention for the
#: other half of the same register file: a PS2 CLUT alpha byte is stored 0..128
#: and read as `min(a * 2, 255)`.
#:
#: Measured, because a convention is worth checking against the corpus:
#:
#:     Generation 2/3   max channel **exactly 128** over 1,239,344 samples
#:     Generation 1     max channel 171
#:     Generation 0     max channel 252
#:
#: Generation 2/3 never over-brightens and the older worlds do, which is what
#: makes the cap at 128 a convention rather than an accident of the art.
PS2_COLOUR_UNITY = 128.0


#: How much brighter than 1.0 a vertex is lit, per channel, where the file says
#: so (`glb_bytes(overbright=True)`). `COLOR_0` holds the whole value, and
#: Blender keeps it in bytes that end at 1.0. A name with an underscore is the
#: application's own to a glTF reader, and Blender's keeps it as it is.
ABOVE_ONE = "_LIGHT_ABOVE_ONE"


def _above_one(values, unity=None):
    """`[(r, g, b)]` over 1.0, or `None` where no vertex is."""
    unity = float(unity or PS2_COLOUR_UNITY)
    if max((max(v[:3]) for v in values), default=0) <= unity:
        return None
    return [tuple(max(0.0, c / unity - 1.0) for c in v[:3]) for v in values]


def _colour(buf, values, unity=None):
    """`COLOR_0` as float **RGB**, scaled so that the mesh's own unity is 1.0.

    `unity` is `Mesh.color_unity`; a mesh that states none is a PlayStation 2
    one, whose unity is 128.

    **RGB, not RGBA, and that is the whole of the disappearing-decal bug.**
    glTF defines `COLOR_0`'s alpha as a *multiplier on the material's alpha*,
    so exporting the PS2 vertex color's fourth byte as one makes it gate
    every `MASK` and `BLEND` surface it touches. That byte is not a
    transparency in this engine: it is **constant within every one of 14,360
    meshes across twelve tracks and three titles, and varies within none**. A
    per-vertex transparency varies across a surface; a per-mesh constant is a
    flag.

    **The first measurement of this said "exactly three values — 0, 4 and
    128" and that was one track.** Over the wider sample the value set is
    eight — 0, 4, 44, 57, 64, 70, 83, 128 — which does not weaken the
    conclusion and does strengthen its basis: what makes the byte a flag is
    *constancy within the mesh*, measured on 14,360 of 14,360, not the size of
    its alphabet. Recorded because the narrow claim was published, and because
    a value set read off one file is the exact shape of error this project
    keeps finding.

    What it cost: 52% of vertices carry 0 and 23% carry 4, so **75% of the
    world multiplied its material alpha by 0.0 or 0.03**. Under `MASK` that
    is `LESS_THAN(alpha, 0.5) -> 1 -> Alpha = 0`, and the surface is discarded
    entirely. Road markings and signage vanished; the road they sat on stayed,
    because an `OPAQUE` material never wires alpha at all.

    It was invisible until `alpha_mode` landed. Before that every material was
    `OPAQUE`, Blender's importer left the Alpha socket unconnected, and the
    fourth byte was exported and then ignored by everything that read it.
    Deriving `alphaMode` was correct and is what made a latent export defect
    reachable — the same shape as the collision surface, which was decoded
    wrong for two sprints and only became visible once something drew it.

    The 4th byte is not dropped from the SDK, only from `COLOR_0`: `Mesh.colors`
    still carries it and `model.ps2mesh` still decodes it. What changes is that
    the glTF no longer claims it is an opacity.
    

    **This was `normalized: true` bytes divided by 255, and that halved every
    vertex color in every export the SDK has ever written.** A Generation 2/3
    surface stored at 39 came out as 39/255 = 0.15 instead of 39/128 = 0.30,
    and a prelit world — which has no other lighting — was uniformly twice as
    dark as the game draws it.

    Float rather than normalized bytes because the range is genuinely wider
    than 0..1: Generation 0 stores up to 252, which is 1.97, and a normalized
    byte cannot express it. Clamping instead would silently discard the
    over-bright pass those worlds are lit with.
    """
    out = []
    unity = float(unity or PS2_COLOUR_UNITY)
    for v in values:
        c = list(v[:3]) + [unity] * (3 - len(v[:3]))
        out.extend(max(0.0, c[i] / unity) for i in range(3))
    blob = struct.pack("<%df" % len(out), *out)
    return buf.accessor(buf.view(blob, ARRAY_BUFFER), FLOAT,
                        len(values), "VEC3")


def _by_material(mesh):
    """`[(slot, [Triangle])]` — the mesh's triangles grouped for glTF.

    **glTF binds a material to a primitive, and this writer bound one to a
    whole mesh.** A `model.mesh.Mesh` carries the slot per *triangle*, which
    is how every decoder here states a per-face property, and the emitter took
    `materials[0]` and dropped the rest — so a mesh with several slots came
    out wearing whichever name sorted first.

    Measured on Burnout 2 `APTL`'s collision shell, which is the asset where
    the slot *is* the data: **78 sectors, 19 distinct `ECollisionTag` values,
    and every sector emitted as one primitive.** Sector 0 alone holds 554
    polygons across **10** tags and arrived entirely as `collision_tag_1` --
    320 of its 554 faces wearing a surface kind that is not theirs, and nine
    kinds gone. The 19 materials were all *written into the file*; eighteen of
    them were referenced by nothing.

    `model.collision.to_mesh`'s own docstring says what this is for: *"the tag
    travels as the material name … putting it anywhere else would make it
    invisible in the tool the bundle exists to reach."* The intent was
    written; the writer did not honor it.

    **A mesh whose triangles all share one slot yields exactly one group**, so
    every asset that was already correct — every render mesh in the corpus
    takes a single material name — emits the byte-identical primitive it did
    before. Order is first-appearance, so the output is deterministic.
    """
    order, groups = [], {}
    for triangle in mesh.triangles:
        slot = triangle.material or 0
        if slot not in groups:
            groups[slot] = []
            order.append(slot)
        groups[slot].append(triangle)
    return [(slot, groups[slot]) for slot in order]


def _indices(buf, triangles, vertex_count):
    """Triangle indices, narrowed to the smallest type that holds them."""
    flat = [i for t in triangles for i in (t.a, t.b, t.c)]
    if vertex_count <= 0xFFFF:
        blob = struct.pack("<%dH" % len(flat), *flat)
        component = UNSIGNED_SHORT
    else:
        blob = struct.pack("<%dI" % len(flat), *flat)
        component = UNSIGNED_INT
    return buf.accessor(buf.view(blob, ELEMENT_ARRAY_BUFFER), component,
                        len(flat), "SCALAR")


def _matrix(m):
    """A `model.mesh` 4x3 transform as glTF's column-major 4x4.

    `model.mesh.transform_point` reads `m` as three basis columns followed by
    the translation, so the 4x4 is those columns padded with a w row — the
    same arrangement `from_rw_basis` builds from `RwMatrixTag`.
    """
    return [m[0], m[1], m[2], 0.0,
            m[3], m[4], m[5], 0.0,
            m[6], m[7], m[8], 0.0,
            m[9], m[10], m[11], 1.0]


def _is_identity(m):
    from .mesh import IDENTITY
    return m is None or tuple(m) == tuple(IDENTITY)


#: Above this many distinct roles, grouping stops helping and the scene is
#: emitted flat. A car has four (`main`, `wheel`, `shadow`, `flying`).
#:
#: **This was 8 and that was one role away from silently flattening six
#: tracks.** The number was chosen because `EB4TrackShader` has exactly eight
#: enumerators — a real fact about the *shaders* — but a Generation 2/3 scene
#: is shaders **plus** the non-render layers, so the vocabulary a track can
#: actually produce is 8 + `gen2streamed.NON_RENDER_ROLES`, i.e. **twelve**.
#: Measured after `CB4InstanceManager` landed: 6 of 65 PS2 tracks reach exactly
#: 8 roles (collision, corona, particle-emitter and five shaders), 24 reach 7,
#: and one more role on any of those six would have turned the whole role tree
#: off with nothing reporting it.
#:
#: A silent fallback that makes the output *worse* the more the SDK decodes is
#: the wrong shape for a limit, so this now covers the vocabulary and
#: `tests/test_rendercensus` pins the codec's own role set against it. The
#: fear it was written for — one group per streaming unit — cannot happen:
#: `_role` returns `""` for a label with no brackets, and an unlabelled
#: placement never creates a group.
MAX_ROLE_GROUPS = 16


def _role(label):
    """The role a decoder gave this object, from its own naming convention.

    Every geometry codec here names an object `role[index]` — `main[0]`,
    `shadow[0]`, `flying[400]`, `backdrop[22]`, `instance[3]`. That prefix is
    the codec's own statement of what the object *is*, so reading it is using
    a decoded fact rather than inventing a classifier.
    """
    head = label.split("[", 1)[0].strip()
    return head if head and "[" in label else ""


def _group_by_role(nodes, placed):
    """Parent each placement under a node named for its role, and return the
    roots. Falls back to a flat scene when grouping would not help.

    **This exists because of the shadow.** Every Burnout car ships a
    `shadow[0]` — a full car-shaped shell, 1,132 vertices on `CLASSIC`, and on
    16 of the 22 cars *wider* than the body it belongs to. It is real decoded
    game data and must not be dropped, but exported flat it sits around and
    through the bodywork, pokes out at every extreme and reads as a mesh
    crossing the whole model end to end. A 3D artist reported exactly that,
    and they were describing a shadow caster drawn as though it were bodywork.

    Grouping is the honest fix: nothing is hidden, nothing is deleted, and
    hiding the shadow becomes one click instead of a hunt through 34 objects.
    """
    roles = []
    for role, _index in placed:
        if role and role not in roles:
            roles.append(role)
    if len(roles) < 2 or len(roles) > MAX_ROLE_GROUPS:
        return [index for _role, index in placed]
    parents = {}
    roots = []
    for role in roles:
        nodes.append({"name": role, "children": []})
        parents[role] = len(nodes) - 1
        roots.append(len(nodes) - 1)
    loose = []
    for role, index in placed:
        if role in parents:
            nodes[parents[role]]["children"].append(index)
        else:
            loose.append(index)
    return roots + loose


#: **A glTF material with no `alphaMode` is OPAQUE, and its texture's alpha is
#: ignored.** That is the whole of why road markings, decals and signage
#: exported with opaque rectangular backgrounds in every generation: the
#: rasters carry their transparency correctly all the way to the PNG — the
#: decoder doubles a PS2 CLUT alpha to 0..255, `png_bytes` writes color type 6
#: -- and then the material declares nothing, so a viewer draws the rectangle.
#:
#: The mode is derived from the raster the material actually binds to, which is
#: data already in hand, rather than from a render state nobody has read:
#:
#:   * no fully transparent texel          → OPAQUE, unchanged
#:   * transparency is essentially binary  → MASK, which is a cut-out
#:   * transparency is graded              → BLEND
#:
#: An engine-declared blend always wins over both, because a material that says
#: it blends is a fact about the game and this is an inference about an image.
#:
#: `ALPHA_CUTOFF` is glTF's own default, and **for Generation 2/3 it is now
#: measured rather than assumed, and it is not this number.**
#:
#: The comment this replaces read *"it is also the PS2's usual `AREF`: alpha
#: test on this hardware is `ATE=1, ATST=GREATER, AREF=0x80`"*. That was a
#: statement about the hardware's common configuration, offered as a statement
#: about these files, and `CB4TrackMaterial.muTest1` — declared at +32 by both
#: Generation 3 debug witnesses — refutes it: across **24,622 PS2 retail
#: materials `AREF` is 0 on 24,622**, and `ATST` is `GREATER` on 29.50%. The
#: engine's cut-out rule is *"any texel whose alpha is not zero"*.
#:
#: What the wrong value cost: over the MASK materials of 85 tracks, **6,639,463
#: texels carry alpha 1..127** — drawn by the game, discarded by a 0.5 cutoff
#: -- against 42,695,779 above it. **13.46% of every cut-out texel the engine
#: draws**, and it is not spread evenly: it is the antialiased *edge* of every
#: road marking, sign and decal, so the visible effect is a hard jagged border
#: where the game has a soft one, plus the total loss of any surface painted
#: entirely below half alpha.
#:
#: This constant survives as the fallback for the asset kinds whose declaration
#: this SDK does not read, which since 2026-12-23 means vehicles: Generation 0
#: worlds and Generation 1 worlds off PS2 were on this list until their
#: renderers were read (`alpha_mode` below). Where a material states
#: its own register, `Material.alpha_cutoff` is used and this is not consulted,
#: and **that now includes Generation 1 on PS2**: `PSSMaterial.mlTest1` (+8) is
#: the same `TEST_1` register, `codecs.pss.Material.alpha_cutoff` derives
#: `AREF` from it, and `knowledge.resolve.static_world_declared_alpha` carries
#: the `(mode, cutoff)` pair into `glb_bytes`.
#:
#: This read *"the generations and asset kinds that declare nothing —
#: Generation 0 and 1 worlds, and every vehicle"* until 2026-09-03; the
#: populations and the superseded wording are in `alpha_mode` below.
#: **T271 is closed by the field, not by the default.**
ALPHA_CUTOFF = 0.5

#: Share of texels that may be neither fully opaque nor fully transparent
#: before a cut-out is treated as a graded blend instead. Edge antialiasing on
#: a decal is a few percent of its texels; a genuinely translucent surface --
#: glass, water — is most of them.
MASK_MIDTONE_LIMIT = 0.05


#: glTF primitive modes. Only the ones this project emits are named.
TRIANGLES = 4
LINES = 1
POINTS = 0


def _line_indices(buf, edges, count):
    """An index accessor over `[(i, j)]`, in the narrowest type that fits."""
    flat = []
    for a, b in edges:
        flat.append(a)
        flat.append(b)
    code, fmt = (UNSIGNED_SHORT, "H") if count <= 0xFFFF else (UNSIGNED_INT, "I")
    blob = struct.pack("<%d%s" % (len(flat), fmt), *flat)
    return buf.accessor(buf.view(blob, ELEMENT_ARRAY_BUFFER), code, len(flat),
                        "SCALAR")


def alpha_mode(track, engine_blends=False):
    """`"OPAQUE"`, `"MASK"` or `"BLEND"` **inferred from one raster's alpha**.

    **This is the fallback, not the authority.** It reads the picture and
    guesses the draw, and where the draw is stated it is wrong 39.25% of the
    time on Generation 2/3 — see `gen2track.Material.transparency`, which is
    preferred wherever a material declares its own `TEST_1` and `ALPHA_1` --
    and **41.38% of the time on Generation 1 PS2**, where
    `codecs.pss.Material.transparency` reads those same two registers out of
    `PSSMaterial` (+0 `mlAlpha1`, +8 `mlTest1`) and
    `knowledge.resolve.static_world_declared_alpha` carries them here.

    **Where this inference is still the only answer is a population, not a
    generation.** Re-measured 2026-09-03 over the 15 retail NTSC-U forward
    tracks of each build, one row per `PSSMaterial`, instrument
    `codecs.pss.Material.transparency()`:

        Generation 1  PS2   SLUS-20497   2,228 materials   2,228 declare
        Generation 1  GC    GB4E         2,225 materials   2,225 declare
        Generation 1  Xbox  AC-025       2,224 materials   2,224 declare

    This function disagrees with 641 of the GameCube declarations (28.81%) and
    864 of the Xbox ones (38.85%), re-measured 2026-12-23.

    (Xbox read 1,991 on 2026-09-03. It is 2,224 since 2026-11-12, when
    `codecs.pss._solve_base` began giving a load base to files that had none;
    `tests.test_gsstate` pins it and says what is inferred about the cause.)

    Off PS2 the +0/+8 pair is not a GS register — GameCube leaves +0 zero in
    all 4,448 materials the corpus holds for it, forward and reverse together.
    GameCube declares through `mxProperties` and a constant alpha instead
    (`codecs.gcstatic`), and Xbox through the same two (`model.xboxmaterial`);
    both rows read 0 until 2026-12-23. A
    Generation 0 `.pss` has no material table at all (`codecs.pss`,
    `B1_HEADER_SIZE`) and its `.psw` names a *texture* per slot rather than a
    material, so Burnout 1 reaches this function too. Vehicles are unmeasured:
    no vehicle projection in `tools.assetexport` passes `blended`, and nothing
    has looked for a vehicle material's render state.

        **SUPERSEDED 2026-09-03, wording kept because the search it sends a
        reader on is still worth doing for Generation 0 and for vehicles.**
        The sentence that stood here read: *"It remains correct as the only
        available answer for Generation 0 and 1 worlds and for vehicles, none
        of which serialize a render state beside the raster."* Generation 1
        on PS2 does serialize one; `codecs.pss.Material.blend()`/`test()`
        have split it since that class was written, so the claim was about
        this module's inputs and never about the format. Measured the same
        day over those 2,228 PS2 materials, the two answers disagree on
        **922 — 41.38%**, the largest class being **338 the file declares
        OPAQUE and this function calls BLEND**.

        The Generation 0 half is **answered since 2026-12-23**. Its world names
        no state, but its renderer uses one pair of registers for every draw,
        and `StreamPVS` says which draws come second. `codecs.b1blend` turns
        that and the picture's alpha into a declaration, so a Burnout 1 world
        does not reach this function either.

    `glb_bytes` does not call this at all when it is handed a `dict` of
    declarations; see its `blended` parameter.
    """
    if engine_blends:
        return "BLEND"
    rgba = getattr(track, "rgba", None)
    if not rgba:
        return "OPAQUE"
    alpha = rgba[3::4]
    if not alpha:
        return "OPAQUE"
    step = max(1, len(alpha) // 4096)
    sub = alpha[::step]
    clear = sum(1 for v in sub if v < 8)
    if not clear:
        return "OPAQUE"
    mid = sum(1 for v in sub if 8 <= v <= 247)
    return "MASK" if mid <= len(sub) * MASK_MIDTONE_LIMIT else "BLEND"


def _pack(doc, buf):
    """The document and its buffer as one `.glb`."""
    json_chunk = _pad4(json.dumps(doc, separators=(",", ":")).encode("utf-8"),
                       b" ")
    bin_chunk = _pad4(bytes(buf.data))
    total = 12 + 8 + len(json_chunk) + 8 + len(bin_chunk)
    out = bytearray()
    out += struct.pack("<III", MAGIC, VERSION, total)
    out += struct.pack("<II", len(json_chunk), CHUNK_JSON) + json_chunk
    out += struct.pack("<II", len(bin_chunk), CHUNK_BIN) + bin_chunk
    return bytes(out)


def glb_bytes(scene, textures=None, source_name="", png_for=None,
              blended=None, blend=None, overbright=False):
    """A whole `Scene` as one binary glTF file.

    `overbright` states light above 1.0 a second time, as `ABOVE_ONE`, for the
    add-on's materials (`blender.scenebuild._light_as_the_game` and
    `_light_past_one`).

    `textures` is `{material name: ImageTrack}` exactly as
    `model.export.write_bundle` takes, and `png_for(track)` encodes one — it
    is passed in rather than imported so this module keeps no opinion about
    image formats.

    `blend` is `knowledge.materialstates.split`'s table: a material's constant
    opacity becomes its base color's alpha, one drawn from one side only is not
    `doubleSided`, and the whole row becomes its extras.

    Every mesh is written once and placed by a node per placement, so what
    lands in a viewer is the arrangement the engine draws and not a bake of it.
    """
    from . import export as _export
    png_for = png_for or (lambda t: _export.png_bytes(t.width, t.height,
                                                      t.rgba))
    textures = textures or {}
    buf = _Buffer()

    # -- images and materials ------------------------------------------------
    images, samplers, gl_textures, materials = [], [], [], []
    material_of = {}
    # Sampler 0 is always REPEAT/REPEAT, so a scene that declares no wrap
    # writes exactly the one sampler it always did.
    sampler_of = {(GL_WRAP["repeat"], GL_WRAP["repeat"]): 0}
    wraps = _export.material_wrap(scene)
    used = _export.material_names(scene)
    # **`blended` is a set of material names the *engine* blends**, read from
    # the asset's own render state — a Generation 2/3 material carries the GS
    # `ALPHA_1` register it draws with. Passing the names rather than deriving
    # them here keeps the decision with the format that states it: nothing in a
    # `Scene` says whether a surface is transparent, and guessing from the
    # texture's alpha channel would blend every cut-out sign in the game.
    # **`blended` takes two shapes and the difference is what is known.** A
    # `set` of names is *"the engine blends these"* — an inference's input. A
    # `dict` mapping a name to `(alphaMode, alphaCutoff)` is the material's own
    # declaration, and where one arrives the inference is not run at all.
    declared = blended if isinstance(blended, dict) else {}
    blended = set(blended or ())
    for name in used:
        track = textures.get(name)
        # A scene may name materials the game shows from the front only
        # (`single_sided`), such as a sign that is not there from behind.
        material = {"name": name,
                    "doubleSided": name not in getattr(
                        scene, "single_sided", ()),
                    "pbrMetallicRoughness": {"metallicFactor": 0.0,
                                             "roughnessFactor": 1.0}}
        if name in declared:
            mode, cutoff = declared[name]
        else:
            mode = alpha_mode(track, engine_blends=name in blended)
            cutoff = ALPHA_CUTOFF if mode == "MASK" else None
        if mode != "OPAQUE":
            material["alphaMode"] = mode
            if mode == "MASK":
                material["alphaCutoff"] = ALPHA_CUTOFF if cutoff is None \
                    else cutoff
        row = (blend or {}).get(name)
        if row is not None:
            material["doubleSided"] = not row["one_sided"]
            if row["opacity"] != 1.0:
                material["pbrMetallicRoughness"]["baseColorFactor"] = [
                    1.0, 1.0, 1.0, row["opacity"]]
            material["extras"] = {"srcsdk.blend": dict(row)}
        if track is not None and getattr(track, "viewable", False):
            if row is not None and not row["reads_texture_alpha"]:
                rgba = bytearray(track.rgba)
                rgba[3::4] = b"\xff" * (len(rgba) // 4)
                blob = _export.png_bytes(track.width, track.height, bytes(rgba))
            elif row is not None and row.get("cutoff") is not None:
                least = row["cutoff"] * 255.0 - 0.01
                rgba = bytearray(track.rgba)
                rgba[3::4] = bytes(rgba[3::4]).translate(
                    bytes(255 if a >= least else 0 for a in range(256)))
                blob = _export.png_bytes(track.width, track.height, bytes(rgba))
            else:
                blob = png_for(track)
            view = buf.view(blob)
            # **An image is named after the TEXTURE, not after the material
            # that binds it**, and for every ordinary material those are the
            # same string — `textures` is keyed by the engine's texture name
            # and a world material is named for its texture, so this is a
            # no-op on 100% of bound materials.
            #
            # It stops being a no-op exactly where a material's name is not
            # its texture's: `psw.UNBOUND_PREFIX` marks a mesh the PVS does
            # not select (`unbound:APT_Plane_Wnds`), and that material must
            # still show the picture the engine draws. Naming the image after
            # the material would have written `unbound:APT_Plane_Wnds` into
            # the glTF, which `blender.scenebuild._bind_textures` then could
            # not join to the bundle's `APT_Plane_Wnds.png` — so the
            # airplane's windows would import as a white surface a second
            # time, one layer further along.
            images.append({"name": getattr(track, "label", "") or name,
                           "bufferView": view, "mimeType": "image/png"})
            # The material's declared wrap picks the sampler (sampler 0 is
            # repeat, the only one a scene without material_wrap gets).
            wrap = wraps.get(name, ("repeat", "repeat"))
            key = (GL_WRAP[wrap[0]], GL_WRAP[wrap[1]])
            if key not in sampler_of:
                sampler_of[key] = len(sampler_of)
            gl_textures.append({"source": len(images) - 1, "sampler": sampler_of[key]})
            material["pbrMetallicRoughness"]["baseColorTexture"] = {
                "index": len(gl_textures) - 1}
        materials.append(material)
        material_of[name] = len(materials) - 1
    if images:
        for (wrap_s, wrap_t), _index in sorted(sampler_of.items(), key=lambda kv: kv[1]):
            samplers.append({"wrapS": wrap_s, "wrapT": wrap_t})

    # -- meshes --------------------------------------------------------------
    meshes = []
    for mesh in scene.meshes:
        if not mesh.vertices or not (mesh.triangles or mesh.segments):
            # A node may not reference an empty mesh, and inventing a degenerate
            # primitive to keep the indices aligned would put geometry in the
            # file that no decoder produced. The placement loop skips these.
            meshes.append(None)
            continue
        attributes = {"POSITION": _vec3(buf, mesh.vertices, bounds=True)}
        if mesh.normals and len(mesh.normals) == len(mesh.vertices):
            attributes["NORMAL"] = _vec3(buf, mesh.normals)
        uvs = mesh.uvs[0] if mesh.uvs else []
        if uvs and len(uvs) == len(mesh.vertices):
            attributes["TEXCOORD_0"] = _vec2(buf, uvs)
        if mesh.colors and len(mesh.colors) == len(mesh.vertices):
            attributes["COLOR_0"] = _colour(buf, mesh.colors, mesh.color_unity)
            above = _above_one(mesh.colors, mesh.color_unity) if overbright else None
            if above:
                attributes[ABOVE_ONE] = _vec3(buf, above)
        if mesh.triangles:
            primitives = []
            for slot, group in _by_material(mesh):
                primitive = {"attributes": attributes,
                             "indices": _indices(buf, group,
                                                 len(mesh.vertices))}
                name = (mesh.materials[slot]
                        if 0 <= slot < len(mesh.materials) else None)
                if name in material_of:
                    primitive["material"] = material_of[name]
                primitives.append(primitive)
        else:
            # glTF mode 1 is LINES, and Blender's importer honors it, so a
            # line list arrives as an edge-only mesh rather than as slivers.
            primitive = {"attributes": attributes, "mode": LINES,
                         "indices": _line_indices(buf, mesh.segments,
                                                  len(mesh.vertices))}
            name = (mesh.materials or [None])[0]
            if name in material_of:
                primitive["material"] = material_of[name]
            primitives = [primitive]
        meshes.append({"name": mesh.name or "mesh",
                       "primitives": primitives})

    tinted = {}

    def _tinted(index, colour):
        """The mesh as one copy is painted: the same buffers and the copy's
        own `CB4InstanceData` color on every vertex.

        A Generation 2/3 instanced shape has no vertex colors. The game writes
        the copy's color, times 128, to every vertex it submits: 8 of the 9
        most common constant colors in a captured frame of the July 2005
        Revenge prototype are instance colors of `US/L2_V1` times 128,
        truncated. Without this every copy drew at full brightness in a prelit
        world.
        """
        key = (index, tuple(colour))
        if key not in tinted:
            source = meshes[index]
            worn = [tuple(c * PS2_COLOUR_UNITY for c in colour)] * len(
                scene.meshes[index].vertices)
            light = {"COLOR_0": _colour(buf, worn)}
            above = _above_one(worn) if overbright else None
            if above:
                light[ABOVE_ONE] = _vec3(buf, above)
            meshes.append({"name": source["name"], "primitives": [
                dict(p, attributes=dict(p["attributes"], **light))
                for p in source["primitives"]]})
            tinted[key] = len(meshes) - 1
        return tinted[key]

    def _mesh_node(index, name, instance):
        """The child under a placement: the mesh, and **its own** identity.

        A placement's `extras` say which record the *transform* belongs to;
        a mesh's say which `CB4VehicleMesh` draws there. Both are needed and
        they are not the same thing — putting the second on the parent
        stopped the merge below and turned one wheel into eight objects.
        """
        node = {"mesh": index, "name": name}
        reader = getattr(scene, "mesh_extras_for", None)
        got = reader(instance) if reader else None
        if got:
            node["extras"] = dict(got)
        return node

    # -- nodes: one per placement, referencing a mesh ------------------------
    nodes, placed = [], []
    placement_nodes = {}
    for instance, (index, matrix, label) in enumerate(scene.placements()):
        if index >= len(meshes) or meshes[index] is None:
            continue
        name = label or scene.meshes[index].name
        extras = scene.extras_for(instance)
        colour = (extras or {}).get("instance_colour")
        if colour and not scene.meshes[index].colors:
            index = _tinted(index, colour)
        if extras and (tuple(sorted(extras.items())), tuple(matrix)) in                 placement_nodes:
            # **One placement node, however many meshes the object draws.**
            # A body part with two meshes emitted two nodes carrying the same
            # identity, which is a duplicate identity in the scene and exactly
            # what `blender.sceneread.duplicate_identities` refuses. Keyed on
            # the identity *and* the transform, so two objects that genuinely
            # share neither can never be merged.
            parent = nodes[placement_nodes[(tuple(sorted(extras.items())),
                                            tuple(matrix))]]
            nodes.append(_mesh_node(index, name, instance))
            parent["children"].append(len(nodes) - 1)
            continue
        if extras:
            # **A placement that knows whose it is gets a node of its own.**
            # The parent carries the transform and the identity; the mesh hangs
            # off it at the identity. Blender imports that as an empty with a
            # child, so the thing a user grabs to move a wheel is the thing
            # that *is* the wheel's placement — and `extras` reaches the
            # object as custom properties, which is a tag rather than a name.
            #
            # Producers that state no identity are untouched: a track's meshes
            # still emit one node each, exactly as before.
            nodes.append(_mesh_node(index, name, instance))
            child = len(nodes) - 1
            parent = {"name": name, "extras": dict(extras),
                      "children": [child]}
            if not _is_identity(matrix):
                parent["matrix"] = _matrix(matrix)
            nodes.append(parent)
            placement_nodes[(tuple(sorted(extras.items())),
                             tuple(matrix))] = len(nodes) - 1
            placed.append((_role(name), len(nodes) - 1))
            continue
        # **A mesh keeps its own identity even where its placement has none.**
        # This branch used to build the node by hand and therefore skipped
        # `_mesh_node`, so a producer that tags meshes but not placements lost
        # every tag on exactly the objects that have no placement of their own.
        # On a vehicle that is the **body** — the car itself is its own space,
        # so `_placement_tag` correctly returns None for it — and the effect
        # was that 19 of a car's 60 imported meshes reached Blender with no
        # `srcsdk.mesh_index`, which is the identity `mu8TextureIndex` travels
        # back on. The one editable render property of a vehicle was
        # unreachable from most of its surface. A placement's identity and a
        # mesh's identity are different questions, which is what `_mesh_node`
        # says; this branch was answering only the first.
        nodes.append(_mesh_node(index, name, instance))
        if not _is_identity(matrix):
            nodes[-1]["matrix"] = _matrix(matrix)
        placed.append((_role(name), len(nodes) - 1))
    roots = _group_by_role(nodes, placed)

    # glTF forbids a null entry in `meshes`, so the empty ones are dropped and
    # every node index is remapped rather than the array being padded.
    keep = [i for i, m in enumerate(meshes) if m is not None]
    remap = dict((old, new) for new, old in enumerate(keep))
    for node in nodes:
        # A role group is a parent and draws nothing, so it has no `mesh`.
        if "mesh" in node:
            node["mesh"] = remap[node["mesh"]]

    doc = {
        "asset": {"version": "2.0",
                  "generator": "srcsdk %s" % (source_name or "export")},
        "scene": 0,
        "scenes": [{"nodes": roots, "name": source_name or "scene"}],
        "nodes": nodes,
        "meshes": [meshes[i] for i in keep],
        "accessors": buf.accessors,
        "bufferViews": buf.views,
        "buffers": [{"byteLength": len(buf.data)}],
    }
    if materials:
        doc["materials"] = materials
    if images:
        doc["images"] = images
        doc["textures"] = gl_textures
        doc["samplers"] = samplers

    return _pack(doc, buf)


def write_bundle(scene, outdir, source_path, textures=None):
    """Write a `.glb`, plus any texture the model could not bind.

    Returns `[path]`, first of which is the `.glb`.

    **A bound texture goes inside the file and an unbound one goes beside
    it.** A car's skin is named by its meshes, so it becomes a glTF material
    with a `baseColorTexture` and the whole model is one portable file. A
    streamed world states its textures per *unit* and never says which mesh
    draws with which — so there is no material to attach them to, and
    embedding them as images nothing references would invite a viewer to drop
    them silently. They are written as PNGs instead, which is visible.
    """
    import os
    from . import export as _export

    if not os.path.isdir(outdir):
        os.makedirs(outdir)
    stem = os.path.splitext(os.path.basename(source_path))[0]
    textures = textures or {}
    bound = set(_export.material_names(scene))

    out = [os.path.join(outdir, stem + ".glb")]
    with open(out[0], "wb") as fh:
        fh.write(glb_bytes(scene, textures,
                           source_name=os.path.basename(source_path)))
    for name, track in sorted(textures.items()):
        if name in bound or track is None:
            continue
        if not getattr(track, "viewable", False):
            continue
        path = os.path.join(outdir, "%s.png" % _export._name(name))
        try:
            with open(path, "wb") as fh:
                fh.write(_export.png_bytes(track.width, track.height,
                                           track.rgba))
        except (OSError, ValueError):
            continue
        out.append(path)
    return out


# ------------------------------------------------ a file nothing repairs ----
#
# `glb_bytes` writes the bundle's `geometry.glb`, and the BA2 add-on finishes
# it after import: it knows a vehicle's glass, doubles a PS2 atlas, and reads
# `COLOR_0` as the display value it is. A stock glTF reader does none of that.
# Seen on retail files in stock Blender 5.2 (2026-12-23): Burnout 3 and
# Revenge cars arrived see-through, because the atlas's alpha byte, which is
# not coverage, was inferred as BLEND; their glass arrived opaque; and a
# Burnout 2 car stood inside its shadow shell. `standalone_glb` is told how
# each drawn copy looks and writes that, in terms glTF itself defines.

#: How one material looks on one drawn copy, in glTF's own terms.
#:
#: * `name` — the material's name in the file;
#: * `texture` — a key of `images`, or None for a plain color;
#: * `factor` — `baseColorFactor`, linear RGBA;
#: * `mode`, `cutoff` — `alphaMode` and `alphaCutoff`;
#: * `unlit` — `KHR_materials_unlit`: the surface is prelit and takes no
#:   other light;
#: * `double_sided` — False where the game culls the back;
#: * `wrap` — the `(s, t)` sampler modes, keys of `GL_WRAP`.
Surface = collections.namedtuple(
    "Surface", "name texture factor mode cutoff unlit double_sided wrap")
Surface.__new__.__defaults__ = (None, (1.0, 1.0, 1.0, 1.0), "OPAQUE", None,
                                False, True, ("repeat", "repeat"))

#: One drawn copy: what it is called, where it hangs, and what it wears.
#:
#: * `group` — the parent node it is listed under, or "";
#: * `part` — the named part it belongs to, or "": copies that share a part
#:   and a transform hang from one node, so a door moves as one object;
#: * `layer` — "" for what the scene draws, else the name of a layer that
#:   starts hidden;
#: * `surfaces` — `{material name: Surface}`, "" for a mesh with no material;
#: * `shade` — `{material name: (gain, base)}` for a prelit copy, else None:
#:   how much brighter than the game's its texture was made, and the display
#:   value of the texel to be right about. See `linear_shade`;
#:   Both may be three values, one a channel.
#: * `bright` — `{material name: ((gain, base, Surface), ...)}`: how the faces
#:   are written that wear a brighter copy of the texture than `shade` says. A
#:   vertex color cannot say more than 1.0, so the rest is in the texture;
#: * `pick` — `(material name, Triangle) -> gain`, for those faces;
#: * `lift` — how far it is raised along y, for a layer that shares a plane
#:   with what it is drawn over. The node says so in its extras
#:   (`RAISED`), so that it can be undone;
#: * `stand` —  `(where the group stands, the copy's matrix within it)` for a
#:   vehicle of a file of many (`model.lineup`), else None: the vehicle moves as
#:   one, and its pieces keep the places the file gives them;
#: * `middle` — where the node of the mesh stands, for one whose vertices are
#:   already where the world has them, else None. They are written from there,
#:   so nothing is moved. Blender draws blended objects from the farthest
#:   origin to the nearest.
Look = collections.namedtuple("Look",
                              "name group part layer surfaces shade lift paint "
                              "bright pick stand middle")
Look.__new__.__defaults__ = ("", "", "", {}, None, 0.0, None, None, None, None,
                             None)


#: The node extra that states a `Look.lift`.
RAISED = "srcsdk.raised"


def to_linear(value):
    """One sRGB display value, 0..1, as the linear light glTF multiplies."""
    value = min(1.0, max(0.0, value))
    return (value / 12.92 if value <= 0.04045
            else ((value + 0.055) / 1.055) ** 2.4)


def to_display(value):
    """Linear light as the display value a screen is sent: `to_linear` back."""
    value = min(1.0, max(0.0, value))
    return (value * 12.92 if value <= 0.0031308
            else 1.055 * value ** (1 / 2.4) - 0.055)


def _three(value):
    """One value a channel, where one for all of them is allowed."""
    return tuple(value) if isinstance(value, (tuple, list)) else (value,) * 3


def linear_shade(shade, base):
    """The linear multiplier that does to a texel of display value `base`
    what the game's display-space multiply by `shade` does.

    The game multiplies stored values and glTF multiplies linear light, so
    the two agree only where `to_linear(base * shade)` is what comes out.
    The curve has a straight foot, so no one power fits every texel:
    `to_linear(shade)` alone draws a dark texel too dark (0.30 shaded by 0.30
    comes out at 0.066 of the display range where the game has 0.090), so
    the caller names the texel to be right about. A `base` of None says that
    the light already multiplies linear light, as a brightened view does.
    """
    if base is None:
        return shade
    base = min(1.0, max(1.0 / 255.0, base))
    return to_linear(base * shade) / to_linear(base)


def _float32(rows):
    """The rows as a reader will get them back, so an accessor's `min` and
    `max` are values it holds."""
    flat = [_finite(float(c)) for row in rows for c in row[:3]]
    flat = struct.unpack("<%df" % len(flat), struct.pack("<%df" % len(flat), *flat))
    return [flat[i:i + 3] for i in range(0, len(flat), 3)]


def _unit_normals(normals, count):
    """Unit normals, or None where the mesh does not state one per vertex.

    glTF requires unit length and the decoders keep the file's own (signed
    bytes over 127). A mesh with a zero or missing normal gets none at all:
    the reader then shades each face from its winding, as `model.mesh` says a
    mesh without normals is drawn.
    """
    if not normals or len(normals) != count:
        return None
    out = []
    for n in normals:
        size = sum(float(c) ** 2 for c in n[:3]) ** 0.5
        if not 1e-10 < size < 1e30:
            return None
        out.append([float(c) / size for c in n[:3]])
    return out


def standalone_glb(scene, images, look, source_name="", hidden_name=None,
                   step=None):
    """A `Scene` as a `.glb` that a stock glTF reader shows as it is drawn.

    `look(instance)` answers a `Look` for one placement, or None to leave it
    out; `images` is `{key: ImageTrack}` for the keys the surfaces name.
    Nothing is inferred here: what a surface looks like is decided by the
    caller and only stated.

    A mesh is written once however many copies are drawn, and once more for
    each different set of surfaces it wears, sharing its vertices: glTF binds
    a material to a mesh, and the game states opacity per drawn copy.

    **A layer that starts hidden is a scene of its own.** glTF has no hidden
    node (`KHR_node_visibility` is not read by Blender 5.2), but it has a
    default scene, and Blender imports every other scene as a collection it
    leaves unticked. So a shadow shell or a collision mesh is in the file and
    out of the picture. `hidden_name(layer)` names the scene.

    `step(done, total)` is called once per placement, for progress and for
    a caller that wants to stop: whatever it raises leaves through here.
    """
    from . import export as _export
    from .mesh import IDENTITY
    buf = _Buffer()
    gl_images, gl_textures, samplers, materials = [], [], [], []
    image_of, texture_of, sampler_of, material_of = {}, {}, {}, {}
    names = {}

    def texture(surface):
        wrap = tuple(GL_WRAP[mode] for mode in surface.wrap)
        key = (surface.texture, wrap)
        if key in texture_of:
            return texture_of[key]
        if surface.texture not in image_of:
            track = images[surface.texture]
            view = buf.view(_export.png_bytes(track.width, track.height,
                                              track.rgba))
            gl_images.append({"name": track.label or surface.texture,
                              "bufferView": view, "mimeType": "image/png"})
            image_of[surface.texture] = len(gl_images) - 1
        if wrap not in sampler_of:
            samplers.append({"wrapS": wrap[0], "wrapT": wrap[1]})
            sampler_of[wrap] = len(samplers) - 1
        gl_textures.append({"source": image_of[surface.texture],
                            "sampler": sampler_of[wrap]})
        texture_of[key] = len(gl_textures) - 1
        return texture_of[key]

    def material(surface):
        if surface in material_of:
            return material_of[surface]
        names[surface.name] = names.get(surface.name, 0) + 1
        name = (surface.name if names[surface.name] == 1
                else "%s (%d)" % (surface.name, names[surface.name]))
        pbr = {"metallicFactor": 0.0, "roughnessFactor": 1.0}
        if tuple(surface.factor) != (1.0, 1.0, 1.0, 1.0):
            pbr["baseColorFactor"] = [min(1.0, max(0.0, float(c)))
                                      for c in surface.factor]
        if surface.texture is not None:
            pbr["baseColorTexture"] = {"index": texture(surface)}
        out = {"name": name, "pbrMetallicRoughness": pbr}
        if surface.double_sided:
            out["doubleSided"] = True
        if surface.mode != "OPAQUE":
            out["alphaMode"] = surface.mode
            if surface.mode == "MASK":
                out["alphaCutoff"] = (ALPHA_CUTOFF if surface.cutoff is None
                                      else surface.cutoff)
        # A lit surface is matte. Left unsaid, glTF gives every material the
        # 4% sheen of a dielectric, which grays a black tire.
        out["extensions"] = ({"KHR_materials_unlit": {}} if surface.unlit else
                             {"KHR_materials_specular": {"specularFactor": 0.0}})
        materials.append(out)
        material_of[surface] = len(materials) - 1
        return material_of[surface]

    # -- meshes, one per distinct (geometry, surfaces) -----------------------
    meshes, mesh_of, shared, colors, indices = [], {}, {}, {}, {}

    def attributes(index, mesh, rise, middle):
        if (index, rise, middle) not in shared:
            count = len(mesh.vertices)
            vertices = ([(v[0], v[1] + rise, v[2]) for v in mesh.vertices]
                        if rise else mesh.vertices)
            if middle:
                # From the float that is written without it: rounded twice, a
                # corner made in a cut would be one step off.
                vertices = [tuple(c - m for c, m in zip(v, middle))
                            for v in _float32(vertices)]
            got = {"POSITION": _vec3(buf, _float32(vertices), bounds=True)}
            # A line or a point has no surface to light or to paint.
            unit = (_unit_normals(mesh.normals, count) if mesh.triangles
                    else None)
            if unit is not None:
                got["NORMAL"] = _vec3(buf, unit)
            uvs = mesh.uvs[0] if mesh.uvs and mesh.triangles else []
            if uvs and len(uvs) == count:
                got["TEXCOORD_0"] = _vec2(buf, uvs)
            shared[index, rise, middle] = got
        return shared[index, rise, middle]

    def shaded(mesh, base_attributes, shade, paint):
        """The attributes plus `COLOR_0` for this material's texel.

        A shape that is placed many times has no colors of its own: the game
        paints each copy with one, `Look.paint`, of which 1.0 is unity. Without
        the attribute it is white. With an empty one Blender's importer
        stopped, and no track of Burnout 3 or later could be imported
        (2026-12-23).
        """
        painted = len(mesh.colors) != len(mesh.vertices)
        if painted and paint is None:
            return base_attributes
        key = (id(mesh), shade, paint if painted else None)
        if key not in colors:
            unity = 1.0 if painted else float(mesh.color_unity)
            each = [(unity * gain, base) for gain, base
                    in zip(*(_three(part) for part in shade))]
            if painted:
                one = [linear_shade(min(1.0, max(0.0, c / full)), base)
                       for c, (full, base) in zip(paint, each)]
                colors[key] = _vec3(buf, [one] * len(mesh.vertices))
                return dict(base_attributes, COLOR_0=colors[key])
            values = set(c for v in mesh.colors for c in v[:3])
            r, g, b = (dict((value, linear_shade(
                min(1.0, max(0.0, value / full)), base)) for value in values)
                for full, base in each)
            colors[key] = _vec3(buf, [(r[v[0]], g[v[1]], b[v[2]])
                                      for v in mesh.colors])
        return dict(base_attributes, COLOR_0=colors[key])

    def gl_mesh(index, this, rise, middle):
        mesh = scene.meshes[index]
        count = len(mesh.vertices)
        key = (index, rise, middle, tuple(sorted(this.surfaces.items())),
               tuple(sorted((this.shade or {}).items())), this.paint,
               tuple(sorted((this.bright or {}).items())))
        if key in mesh_of:
            return mesh_of[key]
        base = attributes(index, mesh, rise, middle)
        primitives = []
        order, groups = [], {}
        for t in mesh.triangles:
            if max(t.a, t.b, t.c) >= count:
                continue                # skipped by the view as well
            slot = t.material
            name = (mesh.materials[slot] if isinstance(slot, int)
                    and 0 <= slot < len(mesh.materials) else "")
            shade = (this.shade or {}).get(name)
            worn = shade, this.surfaces[name]
            rows = (this.bright or {}).get(name, ())
            picked = this.pick(name, t) if rows else None
            for gain, texel, surface in rows:
                if picked == gain:
                    worn = (gain, texel), surface
            if (name, worn) not in groups:
                groups[name, worn] = []
                order.append((name, worn))
            groups[name, worn].append(t)
        for name, (shade, surface) in order:
            where = (index, name, shade and shade[0],
                     tuple(row[0] for row in (this.bright or {}).get(name, ())))
            if where not in indices:
                indices[where] = _indices(
                    buf, groups[name, (shade, surface)], count)
            primitives.append({
                "attributes": (shaded(mesh, base, shade, this.paint)
                               if shade else base),
                "indices": indices[where],
                "material": material(surface)})
        segments = [(a, b) for a, b in mesh.segments if max(a, b) < count]
        if segments:
            primitives.append({
                "attributes": {"POSITION": base["POSITION"]}, "mode": LINES,
                "indices": _line_indices(buf, segments, count),
                "material": material(this.surfaces[""])})
        if not primitives:
            primitives.append({"attributes": {"POSITION": base["POSITION"]},
                               "mode": POINTS,
                               "material": material(this.surfaces[""])})
        meshes.append({"name": mesh.name or "mesh", "primitives": primitives})
        mesh_of[key] = len(meshes) - 1
        return mesh_of[key]

    # -- nodes: scene > group > part > mesh ----------------------------------
    nodes, roots, group_of, part_of = [], collections.OrderedDict(), {}, {}
    roots[""] = []
    placements = scene.placements()

    def add(node, siblings):
        nodes.append(node)
        siblings.append(len(nodes) - 1)
        return node

    for instance, (index, matrix, _label) in enumerate(placements):
        if step is not None:
            step(instance, len(placements))
        this = look(instance)
        if this is None or not 0 <= index < len(scene.meshes) \
                or not scene.meshes[index].vertices:
            continue
        if this.stand is not None:
            matrix = this.stand[1]
        matrix = IDENTITY if matrix is None else tuple(matrix)
        # A copy with a place of its own is raised there. A mesh whose
        # vertices are already where the world has them is raised in them:
        # Blender draws blended objects in the order of their origins, and
        # the ones that share an origin in the order of the file, so an
        # origin moved by centimeters would send it to the front or the back.
        # `Look.middle` is for a scene that is drawn by distance.
        rise = 0.0
        if this.lift and _is_identity(matrix):
            rise = this.lift
        elif this.lift:
            matrix = (matrix[:10] + (matrix[10] + this.lift,) + matrix[11:])
        moved = not _is_identity(matrix)
        middle = None if moved else this.middle
        mesh = gl_mesh(index, this, rise, middle)
        siblings = roots.setdefault(this.layer, [])
        if this.group:
            where = (this.layer, this.group)
            if where not in group_of:
                group_of[where] = add({"name": this.group, "children": []},
                                      siblings)
                if this.stand is not None and any(this.stand[0]):
                    group_of[where]["translation"] = [
                        float(v) for v in this.stand[0]]
            siblings = group_of[where]["children"]
        node = {"mesh": mesh, "name": this.name or scene.meshes[index].name}
        if middle:
            node["translation"] = [float(c) for c in middle]
        extras = dict(scene.mesh_extras_for(instance) or {})
        if this.lift:
            extras[RAISED] = this.lift
        if this.part:
            where = (this.layer, this.group, this.part, matrix)
            if where not in part_of:
                parent = add({"name": this.part, "children": []}, siblings)
                if moved:
                    parent["matrix"] = _matrix(matrix)
                if scene.extras_for(instance):
                    parent["extras"] = dict(scene.extras_for(instance))
                part_of[where] = parent
            siblings = part_of[where]["children"]
        else:
            extras.update(scene.extras_for(instance) or {})
            if moved:
                node["matrix"] = _matrix(matrix)
        if extras:
            node["extras"] = extras
        add(node, siblings)
    if not meshes:
        raise ValueError("the scene has nothing to write")

    title = source_name or "scene"
    doc = {
        "asset": {"version": "2.0", "generator": "srcsdk"},
        "scene": 0,
        "scenes": [{"name": (hidden_name(layer) if hidden_name else layer)
                    if layer else title, "nodes": children}
                   for layer, children in roots.items() if children],
        "nodes": nodes, "meshes": meshes, "materials": materials,
        "accessors": buf.accessors, "bufferViews": buf.views,
        "buffers": [{"byteLength": len(buf.data)}],
    }
    if gl_images:
        doc.update(images=gl_images, textures=gl_textures, samplers=samplers)
    doc["extensionsUsed"] = sorted({name for row in materials
                                    for name in row["extensions"]})
    return _pack(doc, buf)


def read_glb(blob):
    """`(document, binary)` from a `.glb`, for tests and round-trip checks.

    An independent reader, deliberately: `model.export.compare_obj` exists so
    the OBJ writer is checked by something that does not share its code, and
    the same rule applies here.
    """
    if len(blob) < 12:
        raise ValueError("too short to be a glb")
    magic, version, total = struct.unpack_from("<III", blob, 0)
    if magic != MAGIC:
        raise ValueError("not a glb: magic is 0x%08X" % magic)
    if version != VERSION:
        raise ValueError("glb version %d, expected 2" % version)
    if total != len(blob):
        raise ValueError("header says %d bytes, file is %d"
                         % (total, len(blob)))
    doc = binary = None
    at = 12
    while at + 8 <= len(blob):
        length, kind = struct.unpack_from("<II", blob, at)
        payload = blob[at + 8:at + 8 + length]
        if kind == CHUNK_JSON:
            doc = json.loads(payload.decode("utf-8"))
        elif kind == CHUNK_BIN:
            binary = payload
        at += 8 + length
    if doc is None:
        raise ValueError("glb has no JSON chunk")
    return doc, binary or b""
