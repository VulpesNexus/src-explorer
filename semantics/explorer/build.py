"""
semantics.explorer.build — projecting a parsed asset into the shared scene hierarchy.

One projector per codec, and each one is small because it is only a *mapping*:
the codec has already done the reading, `semantic.classify` has already decided
what the evidence supports, and this module joins the two. A projector may not
contain a fact. If one needs to know something new about a format, that
knowledge belongs in the codec; if it needs to know what something means, that
belongs in `classify`.

`build_scene(path)` is the whole public surface. It identifies, parses,
validates and projects, and it never raises on a file it cannot handle — an
unidentified file still produces a scene with one node saying so, because
"I do not know what this is" is a result the Explorer must be able to display.

Stdlib-only apart from the SDK.
"""
import os
import sys

from . import classify
from . import evidence as ev_mod
from . import roles as R
from .sgraph import Citation, SemanticNode, SemanticScene

SDK_DIR = os.path.abspath(os.path.join(os.path.dirname(__file__),
                                        "..", ".."))
if SDK_DIR not in sys.path:
    sys.path.insert(0, SDK_DIR)

from srcsdk.codecs import base as codec_base            # noqa: E402
from srcsdk.codecs import pss as pss_codec              # noqa: E402
from srcsdk.codecs import rcx as rcx_codec              # noqa: E402
from srcsdk.core import formats                         # noqa: E402
from srcsdk.core.counts import counted                  # noqa: E402
from srcsdk.model import ps2mesh                        # noqa: E402


# ---------------------------------------------------------------------------
def build_scene(path, blob=None, platform=""):
    """Identify, parse and project one asset. Never raises on bad input."""
    if blob is None:
        with open(path, "rb") as fh:
            blob = fh.read()
    codec = codec_base.identify(path, blob)
    ext = os.path.splitext(path)[1].lower()
    name = os.path.basename(path) or "asset"
    if codec is None:
        scene = SemanticScene(name, path, "", platform, ext)
        known = formats.by_ext(ext)
        scene.root.classify(
            R.UNKNOWN_ROLE, "UNK",
            "no codec claims this file" if known is None else
            "the format catalog names this a %s, and no codec implements it"
            % known.label)
        scene.root.fields["bytes"] = len(blob)
        scene.root.editability = R.BLOCKED_CODEC
        scene.root.edit_reason = R.EDITABILITY[R.BLOCKED_CODEC]
        scene.note("unidentified: no codec claimed %s" % (ext or "this file"))
        return scene

    ctx = codec_base.Context(platform=platform or codec.platform, source=path)
    try:
        obj = codec.parse(blob, ctx)
    except Exception as exc:                            # noqa: BLE001
        scene = SemanticScene(name, path, codec.name, platform, ext)
        scene.root.classify(R.UNKNOWN_ROLE, "UNK",
                            "%s refused this file: %s" % (codec.name, exc))
        # **A codec that claimed the bytes and refused them is not "no
        # codec".** The default `SemanticNode` editability is `BLOCKED_CODEC`,
        # and leaving it produced *"blocked: no codec"* for all 10 Burnout 1
        # `.TRA` files — which the `tra` codec claims by extension and refuses
        # by content, because Generation 0's traffic library is a different
        # serialization with no banner at all. The two states send a reader to
        # two different places.
        scene.root.editability = R.BLOCKED_CONTENT
        scene.root.edit_reason = "%s claimed this file and refused it: %s" % (
            codec.name, exc)
        scene.note("parse failed: %s" % exc)
        return scene

    scene = SemanticScene(name, path, codec.name, platform, ext)
    try:
        scene.report = codec.validate(obj, ctx)
    except Exception:                                   # noqa: BLE001
        scene.report = None

    projector = PROJECTORS.get(codec.name, _project_generic)
    projector(scene, obj, codec, blob, ctx)
    # **Resolve the unknowns first, then judge editability.** These ran the
    # other way round, so a node was demoted to `blocked: unknown algorithm`
    # on an id and *then* the id was dropped for being stale — leaving nodes
    # blocked by a question the knowledge graph no longer holds, with nothing
    # in the panel naming it. Measured on a Generation 0 `.tra`: 44 nodes
    # blocked and 0 unknowns listed against them.
    #
    # A node blocked by an unknown nobody can look up is blocked by nothing,
    # and that is the catch-all this ordering created.
    _attach_unknowns(scene)
    _apply_editability(scene, codec, ext)
    return scene


# ---------------------------------------------------------------------------
def _cite(claim_id):
    """A claim id, resolved against the knowledge graph."""
    rec = ev_mod.view().claim(claim_id)
    if rec is None:
        return Citation("claim:" + claim_id, "sdk", claim_id,
                        "declared by the codec; not present in the graph")
    src = rec.citations[0] if rec.citations else None
    return Citation("claim:" + claim_id,
                    src.source if src else "sdk",
                    src.locator if src else claim_id,
                    rec.summary)


def _apply(node, rule, extra_fields=None):
    """Give a node its type, role, group, gate and citations from one rule."""
    node.type = rule.node_type
    node.classify(rule.role, rule.grade, rule.reason,
                  [_cite(c) for c in rule.claims])
    node.group = R.group_name(rule.group) if rule.group else ""
    node.gate = rule.gate
    node.unknowns = list(rule.unknowns)
    if extra_fields:
        node.fields.update(extra_fields)
    return node


def _block_span(obj):
    """The byte range a render object really occupies.

    Not `data_size`: for a `.rcx` wheel that field is `munNiceUsefulNumber`,
    which holds the *vertex count* rather than the block length — the exact
    trap `rcx.wheelcount` was written to record. The decoded DMA block knows
    its own length, so it is asked first.
    """
    block = getattr(obj, "block", None)
    # **Ask the block for its span; do not assume the PS2 one's shape.**
    # A walked DMA block is one contiguous run and carries `offset`/`size`; an
    # Xbox `_IndexedBlock` is two buffers that are never adjacent, so it
    # publishes `span` and has no `offset` at all. Reading `block.offset`
    # unconditionally raised `AttributeError` on every Xbox car — and nothing
    # noticed, because the three tests that open one had been skipping since
    # the corpus was reorganized.
    span = getattr(block, "span", None)
    if span:
        return span
    if block is not None and getattr(block, "size", None):
        return (block.offset, block.size)
    if getattr(obj, "size_field_is_length", True):
        return (getattr(obj, "data_offset", 0) or
                getattr(obj, "record_offset", 0),
                getattr(obj, "data_size", 0))
    return (getattr(obj, "record_offset", 0), 0)


def _child(parent, name, rule, fields=None, span=None, mesh=None, obj=None):
    node = SemanticNode(name, platform=parent.platform)
    _apply(node, rule, fields)
    node.source_span = span
    node.mesh = mesh
    node.obj = obj
    return parent.add(node)


# ---------------------------------------------------------------------------
# .rcx / .rcf — cars
# ---------------------------------------------------------------------------
def _project_rcx(scene, car, codec, blob, ctx):
    root = scene.root
    root.name = scene.root.name
    root.platform = getattr(car, "platform", "ps2")
    root.fields.update([
        ("version", car.version), ("vertices declared", car.num_vertices),
        ("main objects", car.num_main), ("flying objects", car.num_flying),
        ("wheels", car.num_wheels), ("shadow wheels", car.num_shadow_wheels),
        ("glass opacity", round(car.glass_opacity, 4)),
        ("object radius", round(car.object_radius, 3)),
    ])
    root.cite(_cite("rcx.header"))

    groups = {}
    for obj in car.objects:
        rule = classify.for_rcx(obj.kind)
        group = groups.get(obj.kind)
        if group is None:
            group = SemanticNode(R.group_name(obj.kind), R.COLLECTION,
                                 rule.role, rule.grade, rule.reason,
                                 platform=root.platform,
                                 group=R.group_name(rule.group or obj.kind),
                                 gate=rule.gate)
            group.cite(_cite("rcx.header"))
            groups[obj.kind] = root.add(group)
        mesh = None
        if getattr(obj, "block", None) is not None:
            # **The codec owns the two rules a car mesh answers to; this
            # projector only places the result.** It used to call
            # `ps2mesh.build_mesh` itself with `[obj.pipeline_name]` as the
            # material, and so published two values `codecs/rcx.py` deletes
            # after the decode — 5,781 PS2 normals whose mean dot against
            # their own surface is +0.203, and `PRELITWORLD` as a material
            # name on 28 of 28 objects, which can never resolve to an image.
            # Measured 2026-09-06 on CLASSIC.RCX: the geometry was identical
            # object for object (7,268 positions, 4,682 triangles) and only
            # those two channels differed, which is what says this was one
            # decode stated twice rather than two decoders (RC-V14b).
            # `car_mesh` is the PS2 builder both routes now read; the console
            # branches of `rcx._build_mesh` are the codec's own and this
            # projector never reached them.
            try:
                mesh = rcx_codec.car_mesh(car.blob, obj.block, car.endian,
                                          name=obj.label(),
                                          texture=rcx_codec.object_texture(
                                              car, obj))
            except Exception:                           # noqa: BLE001
                mesh = None
        # `mePipelineID` is dead in .rcx — measured 0 on all 754 PS2 render
        # objects — so it is reported as a field and never used as a role.
        node = _child(group, "%s[%d]" % (obj.kind, obj.index), rule,
                      fields=[("data offset", obj.data_offset),
                              ("munNiceUsefulNumber", obj.data_size),
                              ("texture index", obj.tex_index),
                              ("mePipelineID", "%s (dead in .rcx: 0 on all "
                                               "754 PS2 render objects)"
                               % obj.pipeline)],
                      span=_block_span(obj), mesh=mesh, obj=obj)
        if not getattr(obj, "size_field_is_length", True):
            node.fields["munNiceUsefulNumber"] = (
                "%d -- the unique vertex count, not the block length. The "
                "DMA tag's own QWC gives the length (rcx.wheelcount)"
                % obj.data_size)
        if mesh is None:
            # **An empty slot is not a decode failure, and the file says which
            # this is.** `mpRenderData` is 0 on 22 of a build's 173 `.rcf`
            # render objects — every one of them a `wheel[0]` — and **0 of
            # 581** `.rcx` objects, which is the positive control: where the
            # record points at a chain, the chain always decodes. Calling the
            # 22 *"no DMA block resolved"* made them the last 22 blocked nodes
            # in the whole build, and it is a false statement about the file:
            # nothing failed, the low-detail car simply has no mesh in that
            # slot, exactly as three of a Generation 0 car's four wheel
            # atomics carry a null geometry pointer on disc.
            #
            # T217, in a second file kind. The record's own fields stay
            # editable, because they are — what is absent is geometry, not
            # the ability to change what is there.
            if not obj.data_offset:
                node.fields["empty slot"] = (
                    "mpRenderData is 0 -- this record declares no geometry. "
                    "Not a decode failure")
            else:
                node.fields["undecoded"] = (obj.undecoded_reason
                                            or "no DMA block resolved")
        try:
            placements = car.placements_for(obj)
        except Exception:                               # noqa: BLE001
            placements = []
        node.placements = len(placements)
        if len(placements) > 1:
            # One mesh, N matrices. Recording the count rather than duplicating
            # the geometry is what the engine does and what an exporter needs.
            node.fields["drawn"] = ("one mesh x %d placements, through its "
                                    "own matrices" % len(placements))
            node.cite(_cite("rcx.placement"))
        for i, transform in enumerate(placements):
            f = SemanticNode("placement %d" % i, R.FRAME, R.HELPER, "OBS",
                             "an RwMatrixTag placement -- the engine draws "
                             "one mesh once per matrix",
                             platform=root.platform, group="helper")
            f.transform = tuple(transform)
            f.fields["translation"] = tuple(round(x, 3)
                                            for x in transform[9:12])
            f.cite(_cite("rcx.placement"))
            node.add(f)

    if car.bbox:
        _child(root, "mBBox", classify.RCX_EXTRAS["bbox"],
               fields=[("equals", "the AABB of the placed main and flying "
                                  "objects, exactly, on 22/22 PS2 cars")])
    if car.wheel_radii:
        _child(root, "mrWheelRadii", classify.RCX_EXTRAS["wheel_radii"],
               fields=[("radii", tuple(round(r, 3)
                                       for r in car.wheel_radii))])
    _child(root, "mMainMatrix", classify.RCX_EXTRAS["main_matrix"],
           fields=[("on disc", "zero-filled"),
                   ("at runtime", "set to identity by FixupRCXFile")])


# ---------------------------------------------------------------------------
# .pc1 / .pc2 / .pcf / .ac2 / .ac3 / .ac4 — Generation 0's vehicle
# ---------------------------------------------------------------------------
def _project_pcf(scene, car, codec, blob, ctx):
    """A Generation 0 car, grouped the way its own header groups it.

    Before this there was no projector at all, so a `.pc1` fell through to
    `_project_generic` and the Objects tab showed a flat list of eleven
    `instanced mesh clump.1.0` nodes, every one `unknown`. The hierarchy was
    never lost — `RaceCarHeader` names all of it and `codecs/pcf` reads the
    names — the two halves were simply never joined. This is the join, and it
    is the same shape as `_project_rcx` because it is the same engine.
    """
    root = scene.root
    root.platform = getattr(car, "platform", "ps2")
    root.classify(R.VISIBLE, "OBS",
                  "a Generation 0 vehicle: a 136-byte RaceCarHeader over an "
                  "RpClump, with the geometry instanced persistently",
                  [_cite("pcf.header")])
    root.fields.update([
        ("base", "0x%08X" % (car.base or 0)),
        ("byte order", "little" if car.endian == "<" else "big"),
        ("atomics", car.atomics),
        ("wheel slots used", "%d of %d" % (len(car.wheels), 10)),
        ("wheel radius", round(car.wheel_radius, 4)),
        ("materials", len(car.materials)),
        ("instanced meshes", len(car.meshes)),
    ])

    drawn = {}
    try:
        for m in codec.scene(car).meshes:
            drawn[m.name] = m
    except Exception:                                   # noqa: BLE001
        drawn = {}
    by_role = {}
    for item in car.meshes:
        by_role.setdefault(item.role or item.group, []).append(item)

    groups = {}
    for role, atomic, geom in getattr(car, "atomic_roles", ()):
        rule = classify.for_pcf(role)
        group = groups.get(rule.group)
        if group is None:
            group = SemanticNode(R.group_name(rule.group), R.COLLECTION,
                                 rule.role, rule.grade, rule.reason,
                                 platform=root.platform,
                                 group=R.group_name(rule.group),
                                 gate=rule.gate)
            group.cite(_cite("pcf.header"))
            groups[rule.group] = root.add(group)
        node = _child(group, role or "atomic@%d" % atomic, rule,
                      fields=[("RaceCarHeader slot", role or "none"),
                              ("atomic offset", atomic)],
                      span=(atomic, 0))
        if geom is None:
            # **A wheel slot with no geometry of its own is the engine's
            # one-mesh-many-placements idiom, not a decode failure.** Three of
            # a car's four wheel atomics are exactly this on every corpus file
            # measured, and calling them undecoded would invent a defect out
            # of an authoring decision — the `texture == 0` correction again.
            node.fields["draws"] = (
                "no RpGeometry of its own; the engine draws pWheelAtomics[0]'s "
                "mesh through this atomic's own frame, as Generation 1 draws "
                "one wheel through mWheelMatrices")
            continue
        node.fields["geometry offset"] = geom
        for item in by_role.get(role, ()):
            mesh = drawn.get(item.label())
            leaf = _child(node, "mesh[%d]" % item.mesh_index,
                          classify.PSW_MESH,
                          fields=[("material", _pcf_material(car, item)),
                                  ("bytes", item.span)],
                          span=(item.data, item.span), mesh=mesh, obj=item)
            if mesh is None:
                # **Say which of the three states this is.** The chain can
                # fail to resolve, or resolve and carry no vertex batch at
                # all — and the second is not a decode failure. Five of
                # `BUS.PC1`'s nine body meshes are the second: the resource
                # entry is allocated, the DMA chain walks, and it holds no
                # UNPACK. Reporting that as "no DMA block resolved" would be
                # a false statement about the file.
                leaf.fields["undecoded"] = _pcf_why(car, item)
                if root.platform != "ps2":
                    leaf.editability = R.BLOCKED_PLATFORM
                    leaf.edit_reason = (
                        "GameCube instanced geometry is a GX display list; "
                        "this codec reads the PS2 DMA form only")

    for key, rule in classify.PCF_EXTRAS.items():
        value = getattr(car, key, None) if key.endswith("bbox") else \
            car.pointers.get(key)
        if not value:
            continue
        _child(root, key, rule,
               fields=[("value", " ".join("%.2f" % v for v in value))
                       if key.endswith("bbox") else ("pointer", value)])
    for key, rule in classify.PCF_MATERIALS.items():
        pointer = car.pointers.get(key)
        if not pointer:
            continue
        _child(root, key, rule,
               fields=[("pointer", "0x%08X" % pointer),
                       ("names a texture", _pcf_named(car, pointer))])


def _pcf_why(car, item):
    """Why this mesh drew nothing — and the three answers are different."""
    if item.block is None:
        return car.undecoded_reason or "the DMA chain did not resolve"
    from srcsdk.model import ps2mesh as _p
    try:
        empty = not list(_p.batches(item.block))
    except Exception:                                   # noqa: BLE001
        empty = False
    if empty:
        return ("the resource entry is allocated and its DMA chain walks, and "
                "the chain contains no vertex batch -- an empty mesh slot, "
                "not a decode failure")
    return "the chain walked and produced no vertices"


def _pcf_material(car, item):
    """This mesh's own material, said in a way that keeps the two states apart.

    `None` is *the codec could not reach it*; `""` is *it resolved and names
    no texture*, which is what `pGlassMaterial` does on every car.
    """
    if item.material is None:
        return ("not resolved through this mesh's own RpMesh; the atomic's "
                "material list is %s"
                % (car.atomic_materials.get(item.atomic_index) or "empty"))
    if item.material == "":
        return "resolved, and names no texture -- flat color or glass"
    return item.material


def _pcf_named(car, pointer):
    at = car.offset_of(pointer)
    if at is None:
        return "pointer does not resolve"
    name = car.material_names[car.materials.index(at)] \
        if at in car.materials else ""
    return name or "no -- this material carries no texture"


# ---------------------------------------------------------------------------
# .pss — the static world
# ---------------------------------------------------------------------------
def _project_pss(scene, world, codec, blob, ctx):
    root = scene.root
    root.platform = getattr(world, "platform", "ps2")
    root.fields.update([("version", world.version),
                        ("load base", world.base),
                        ("resolved", world.resolved)])
    root.cite(_cite("pss.image"))
    if not world.resolved:
        scene.note("pointers did not resolve to a single load base: %s"
                   % world.base_reason)

    # **Generation 0 keeps its scenery somewhere else** (register row RC-V27).
    # `world.objects` is Generation 1's `GsPS2RenderObject` array and a Burnout
    # 1 `.pss` has none, so this projector built a root with no children at all
    # on 16 of 16 Burnout 1 PS2 files while the codec decoded 94 meshes out of
    # the same bytes -- and `tasks_layers._role_of` reached
    # `classify.for_pss_object` for those very files through the codec's scene.
    # `pss.burnout1_objects` is the accessor the codec's own scene reads, so
    # both routes now see the same objects rather than one of them seeing none.
    if getattr(world, "generation", "") == pss_codec.BURNOUT1_GEN:
        _project_pss_gen0(scene, world)
        return

    # Built once for the whole file: a sort and a lookup per material, and the
    # loop below would otherwise rebuild it for every object.
    material_names = codec.material_names(world)

    groups = {}
    for obj in world.objects:
        rule = classify.for_pss_object(obj.kind)
        group = groups.get(obj.kind)
        if group is None:
            group = SemanticNode(R.group_name(obj.kind), R.COLLECTION,
                                 rule.role, rule.grade, rule.reason,
                                 platform=root.platform,
                                 group=R.group_name(rule.group or obj.kind),
                                 gate=rule.gate)
            group.cite(_cite("pss.renderobjects"))
            group.unknowns = list(rule.unknowns)
            groups[obj.kind] = root.add(group)
        mesh = None
        if getattr(obj, "block", None) is not None:
            # **The codec owns the rule a resident mesh answers to; this
            # projector only places the result** (register row RC-V26, and
            # RC-V14b one projector over). It used to call `ps2mesh.build_mesh`
            # itself with `[obj.pipeline_name]` as the material, publishing a
            # value `codecs/pss.py` refuses after the decode: measured
            # 2026-09-07 over the 30 Burnout 2 NTSC-U PS2 retail `.pss`, this
            # route named 1,118 materials out of 8 pipeline names while the
            # codec named the same 1,118 out of the 149 texture names the
            # files state. Identical geometry, one decode described two ways.
            try:
                mesh = pss_codec.static_mesh(
                    world.blob, obj.block, world.endian, name=obj.label(),
                    texture=codec.object_texture(world, obj, material_names),
                    float_instanced_normals=obj.kind in
                    ("lit_instance", "prop"))
            except Exception:                           # noqa: BLE001
                mesh = None
        elif getattr(obj, "decoded", False):
            texture = codec.object_texture(world, obj, material_names)
            mesh = obj.native_mesh(world.blob, obj.label(),
                                   [texture] if texture else [])
        fields = [("radius", round(obj.radius, 3))]
        # `munNiceUsefulNumber` is the material index on a non-prop object;
        # `mePipelineID` varies only on props, which is the one place the
        # field carries information (OBJECT_GROUP_TAXONOMY 5.1).
        if obj.kind == "prop":
            fields.append(("mePipelineID", obj.pipeline_name))
        else:
            fields.append(("material", obj.nice_number))
            fields.append(("mePipelineID", "%s (constant on non-prop objects)"
                           % obj.pipeline))
        node = _child(group, "%s[%d]" % (obj.kind, obj.index), rule,
                      fields=fields,
                      span=(obj.record_offset, 0), mesh=mesh, obj=obj)
        if obj.fade_end:
            # Fade is its own role in the taxonomy (2.8): it changes opacity,
            # not mesh. Recorded as a field on a visible object rather than
            # reclassifying it, which is what 2.8 says the distinction is.
            node.fields["fade range"] = "%.0f..%.0f" % (obj.fade_start,
                                                        obj.fade_end)
        if mesh is None:
            node.fields["undecoded"] = (obj.undecoded_reason
                                        or "no DMA block resolved")

    for key, rule in classify.PSS_COLLECTIONS.items():
        items = getattr(world, key, None)
        if not items:
            continue
        _child(root, "%s (%d)" % (key, len(items)), rule,
               fields=[("count", len(items))])


def _project_pss_gen0(scene, world):
    """A Burnout 1 static world's scenery, out of the codec's own accessor.

    One collection per clump word and one child per drawn object, which is one
    per atomic for the chevrons and one per mesh-cache entry for the sky and
    the water — the same objects `PssCodec.scene()` places, in the same order,
    with the same names, because both walks are `pss.burnout1_objects`.

    The role comes from `classify.for_pss_object` exactly as Generation 1's
    does: `B1_SCENE_ROLE`'s words are `PSS_OBJECTS` keys (register rows RC-V2
    and RC-V23), so nothing here classifies a name.
    """
    root = scene.root
    groups = {}
    for item in pss_codec.burnout1_objects(world):
        rule = classify.for_pss_object(item.role)
        group = groups.get(item.role)
        if group is None:
            group = SemanticNode(R.group_name(item.role), R.COLLECTION,
                                 rule.role, rule.grade, rule.reason,
                                 platform=root.platform,
                                 group=R.group_name(rule.group or item.role),
                                 gate=rule.gate)
            group.cite(_cite("pss.renderobjects"))
            group.unknowns = list(rule.unknowns)
            groups[item.role] = root.add(group)
        _child(group, item.mesh.name, rule,
               fields=[("clump", item.clump), ("atomic", item.index)],
               span=(item.offset, 0), mesh=item.mesh)


# ---------------------------------------------------------------------------
def _collision_sectors(world):
    """`{unit index: sector}` for one world, computed once per projection.

    Cached on the model rather than recomputed per unit: `collision_sectors()`
    walks every tree in the file, and calling it 78 times would turn a
    projection into a corpus sweep.
    """
    got = getattr(world, "_explorer_collision", None)
    if got is not None:
        return got
    out = {}
    try:
        for sector in world.collision_sectors():
            out[sector.unit] = sector
    except Exception:                                        # noqa: BLE001
        out = {}
    try:
        world._explorer_collision = out
    except Exception:                                        # noqa: BLE001
        pass
    return out


def _collision_sector(world, index):
    return _collision_sectors(world).get(index)


def _collision_walks(sector):
    """Whether this sector's tree walked and partitions its own polygons.

    `model.collision.verify` is RenderWare's own assertion — the leaves must
    tile `[0, num_polys)` — so a clean result is the file satisfying the
    layout rather than the SDK satisfying itself.
    """
    if getattr(sector, "tree", None) is None:
        return False
    try:
        from srcsdk.model import collision as collision_mod
        return not collision_mod.verify(sector)
    except Exception:                                        # noqa: BLE001
        return False


def _collision_problem(sector):
    """One sentence naming why a sector was refused, for the node's field."""
    if sector is None:
        return "the unit declares a collision pointer and no sector resolved"
    if getattr(sector, "tree", None) is None:
        return "the pointer resolved and no RpCollBSPTree walked out of it"
    try:
        from srcsdk.model import collision as collision_mod
        problems = collision_mod.verify(sector)
    except Exception as exc:                                 # noqa: BLE001
        return "%s: %s" % (type(exc).__name__, str(exc)[:80])
    return "; ".join(str(getattr(p, "code", p)) for p in problems)[:160]


# ---------------------------------------------------------------------------
# .psw / .p2w — the streamed world
# ---------------------------------------------------------------------------
def _project_psw(scene, world, codec, blob, ctx):
    root = scene.root
    root.platform = getattr(world, "platform", "ps2")
    # **The codec owns the triangles; this projector only places them.**
    # It used to call `ps2mesh.build_mesh` itself with `[m.pipeline_name]` as
    # the material — the exact fabrication `PswCodec.scene` documents at
    # length as having cost this project 1,213 phantom materials — and with
    # `colour_carries_adc` left at its Generation 1 default, which discards
    # over half of a Generation 0 world's triangles. Two viewports drawing one
    # asset from two decoders is how they come to disagree, and they did.
    drawn = {}
    try:
        for m in codec.scene(world).meshes:
            drawn[m.name] = m
    except Exception:                                   # noqa: BLE001
        drawn = {}
    places = world.places() if hasattr(world, "places") else world.units
    root.fields.update([("units", len(world.units)),
                        ("distinct places", len(places)),
                        ("units per lap", getattr(world, "lap_units", None)
                         or "not a ring"),
                        ("two player", world.two_player),
                        ("vertices", world.vertex_count())])
    root.cite(_cite("psw.units"))
    root.cite(_cite("psw.sameworld"))

    for unit in world.units:
        u = SemanticNode(unit.label(), R.COLLECTION, R.VISIBLE, "OBS",
                         "a PSWStreamedUnit -- one paged slice of the world; "
                         "the units tile the file by their own munDataSize",
                         platform=root.platform, group=R.group_name("unit"))
        u.source_span = (unit.offset, unit.size)
        u.fields.update([("meshes", unit.num_meshes),
                         ("hull id", unit.hull_id),
                         ("instanced", unit.instanced),
                         ("lit instanced", unit.lit_instanced)])
        # **Say that a unit is a re-stream, do not let it look undecoded.**
        # A Generation 0 `.psw` writes each place three or four times so the
        # DVD head never seeks backward across a lap boundary, and the scene
        # draws each place once. Without this the copies' meshes are absent
        # from `drawn`, and the loop below would file every one of them under
        # "undecoded" — a false statement about the file, and the exact class
        # of error this tab exists to avoid.
        repeat = getattr(unit, "repeat_of", None)
        if repeat is not None:
            u.fields["re-streams"] = "unit%d" % repeat
        u.cite(_cite("psw.units"))
        root.add(u)

        if unit.hull() is not None:
            _child(u, "mBBox", classify.PSW_HULL,
                   fields=[("base y", round(unit.base_y, 3))])
        if getattr(unit, "collision_tree", 0):
            # **Ask the codec, do not restate a claim.** The rule used to say
            # the tree layout was unrecovered and cited an unknown about a
            # different file; `model.collision` has walked these trees and
            # `codecs.pswwrite` has written them for months. So the verdict is
            # per unit and measured: a sector whose tree walked and whose
            # leaves partition its own polygons gets the ordinary rule, and
            # one that fails either gets an explicit diagnostic. Retiring a
            # stale blocker must not make malformed data look editable.
            sector = _collision_sector(world, unit.index)
            ok = sector is not None and _collision_walks(sector)
            coll = _child(u, "mpCollisionTree",
                          classify.PSW_COLLISION if ok
                          else classify.PSW_COLLISION_INVALID,
                          fields=[("pointer", unit.collision_tree)]
                                 + ([("polygons", len(sector.polys)),
                                     ("vertices", len(sector.vertices)),
                                     ("revision", getattr(sector.tree,
                                                          "revision", ""))]
                                    if ok else
                                    [("problem", _collision_problem(sector))]))
            if not ok:
                # **Set by the projector, so `_apply_editability` leaves it
                # alone.** `BLOCKED_CONTENT` is in `SETTLED_BY_PROJECTOR`;
                # without this the codec-level default applies and, because
                # `psw.round_trip_proven` is True, a sector whose tree does not
                # walk would be labeled **editable** — which is exactly the
                # failure that relabeled three refused GameCube libraries and
                # is why that set exists.
                coll.editability = R.BLOCKED_CONTENT
                coll.edit_reason = _collision_problem(sector)
        if getattr(unit, "coronas", ()):
            # **Name the arrays the engine names them.** A bare `(6, 17, 0,
            # 17)` says nothing; the index *is* the `EInGameCoronaType`
            # (proven at 0x00247280) and the executable states each one's
            # texture in `maCoronaTypeParams[5]` at 0x002B9E10, so the tuple
            # can be read out rather than counted.
            #
            # Per-array fields, not per-record nodes: `APTL` alone holds 1,879
            # tags and the corpus holds 167,148, so a node each would roughly
            # double the tree to say what `logical.coronas` already carries
            # record by record into the bundle and into Blender.
            from srcsdk.codecs import psw as psw_mod
            counts = tuple(unit.corona_counts or ())
            named = [("counts", counts)]
            for k, n in enumerate(counts):
                if n > 0 and k < len(psw_mod.CORONA_TYPES):
                    named.append((psw_mod.CORONA_TYPES[k],
                                  "%d x B2CoronaTag" % n))
            _child(u, "mpCoronas", classify.PSW_CORONAS, fields=named)

        for m in unit.meshes:
            rule = classify.PSW_MESH
            mesh = drawn.get(m.label())
            # The pipeline word is reported and never used to classify:
            # OBJECT_GROUP_TAXONOMY 5.1 measured it constant on PS2 and
            # garbage on Xbox and GameCube, so a role read from it would be
            # wrong on two platforms out of three.
            node = _child(u, "mesh[%d]" % m.index, rule,
                          fields=[("mePipelineID", _pipeline_note(m)),
                                  ("data size", m.data_size)],
                          span=(m.record_offset, m.data_size),
                          mesh=mesh, obj=m)
            if m.prism:
                _child(node, "bounding prism", classify.PSW_PRISM,
                       fields=[("corners", 4)])
            if mesh is None and repeat is not None:
                node.fields["drawn as"] = ("unit%d/mesh%d -- this unit is a "
                                           "re-stream of the same place"
                                           % (repeat, m.index))
            elif mesh is None:
                node.fields["undecoded"] = (m.undecoded_reason
                                            or "no DMA block resolved")
                if root.platform != "ps2":
                    node.editability = R.BLOCKED_PLATFORM
                    node.edit_reason = ("only the PS2 render payload is "
                                        "modeled; the unit container is "
                                        "shared across all three platforms")


def _pipeline_note(mesh_record):
    """The pipeline word, reported honestly rather than acted on.

    `OBJECT_GROUP_TAXONOMY.md` 5.1 rejected this field as a role
    discriminator: constant on PS2, garbage on Xbox and GameCube. It is still
    worth showing — an unexpected value is a fact about the record — but it
    decides nothing here.
    """
    value = mesh_record.pipeline
    if value is None:
        # Generation 0 has no such field: a Burnout 1 unit draws through stock
        # 12-byte `RpMesh` records, and `GsPS2RenderObjectPSW` — which is
        # where `mePipelineID` lives — is Criterion's Generation 1
        # replacement for RenderWare's renderer. Absent, not unread.
        return ("not in this generation -- a Burnout 1 unit uses stock RpMesh, "
                "and mePipelineID belongs to GsPS2RenderObjectPSW")
    if 0 <= value <= 7:
        return "%d (%s)" % (value, mesh_record.pipeline_name)
    return ("0x%08X -- outside the Aug 5 enum. The field is not a role "
            "discriminator, and what retail writes here is not known"
            % (value & 0xFFFFFFFF))


# ---------------------------------------------------------------------------
# .bgd — the logical track
# ---------------------------------------------------------------------------
def _project_bgd(scene, track, codec, blob, ctx):
    """Generation 1's `.bgd`, or Generation 2/3's, told apart by the model.

    **One extension, two formats, one codec** — `codecs/bgd.py` returns a
    `GameData` for the Generation 2/3 family and a `Track` for Generation 1,
    and this projector read `track.start_version` unconditionally. It therefore
    **raised `AttributeError` on every Generation 2/3 `GAMEDATA.BGD` in the
    corpus**, 1,610 files, and a stage that raises is a fact about the SDK.
    """
    from srcsdk.model import gamedata as gamedata_mod          # noqa: PLC0415
    if isinstance(track, gamedata_mod.GameData):
        return _project_gamedata(scene, track, codec, blob, ctx)
    root = scene.root
    root.fields.update([("start version", track.start_version),
                        ("gamedata version", track.gamedata_version),
                        ("blocks", len(track.blocks)),
                        ("chunk size", track.chunk_size)])
    root.classify(R.HELPER, "OBS",
                  "a .bgd holds the track's logical data -- lanes, triggers, "
                  "traffic, cameras -- and not its visual mesh",
                  [_cite("bgd.notgeometry")])
    root.cite(_cite("bgd.sizeof"))

    if track.start_positions:
        grid = SemanticNode("starting grid (%d)" % len(track.start_positions),
                            R.HELPER_NODE, R.HELPER, "OBS",
                            "world-space positions and unit direction vectors "
                            "at the head of the file",
                            platform=root.platform)
        grid.fields["positions"] = len(track.start_positions)
        grid.cite(_cite("bgd.pipeline"))
        root.add(grid)

    for block in track.blocks:
        if not block.count:
            continue
        rule = classify.for_bgd(block.name)
        _child(root, "%s (%d)" % (block.name, block.count), rule,
               fields=[("records", block.count), ("stride", block.stride),
                       ("declared by", block.kind)],
               span=(block.offset, block.size), obj=block)


# ---------------------------------------------------------------------------
# GAMEDATA.BGD — Generations 2 and 3
# ---------------------------------------------------------------------------
def _project_gamedata(scene, track, codec, blob, ctx):
    """The gameplay world: sections, and the layers each root declares.

    **The projector contributes no fact.** Which sections exist, which record
    heads each one, how many of what it holds and where — all of it is
    `model.gameplay`, which recovered it from `CB4GameData::Prepare` rather
    than from the bytes. This maps that onto the shared hierarchy.
    """
    from srcsdk.model import gameplay as gameplay_mod          # noqa: PLC0415
    from srcsdk.model import gamedata as gamedata_mod          # noqa: PLC0415

    root = scene.root
    root.classify(
        R.HELPER, "OBS",
        "a Generation 2/3 GAMEDATA.BGD holds the track's gameplay world -- "
        "the racing line, the traffic network, the start grid, the triggers "
        "and the per-slice lighting -- and none of its visual mesh")
    root.fields.update([("version", track.version),
                        ("stage slots", track.slots),
                        ("stages used", track.num_stages),
                        ("sections", len(track.sections)),
                        ("byte order", "big" if track.big_endian else "little")])
    root.cite(_cite("gamedata.root"))

    stage = track.stages[0] if track.stages else None
    read = gameplay_mod.read(track, stage)
    names = gameplay_mod.section_names(len(track.sections))
    world = codec.scene(track)
    drawn = dict((m.name, m) for m in world.meshes)

    for i, s in enumerate(track.sections):
        name = names[i] if i < len(names) else s.name
        got = read.section(name)
        loader = gamedata_mod.SECTION_LOADER.get(name, "")
        node = SemanticNode(
            name, R.COLLECTION,
            R.HELPER if got is not None else R.UNKNOWN_ROLE,
            "OBS" if got is not None else "UNK",
            ("read by %s; %s is the record at the head of the slice"
             % (loader, got.root)) if got is not None else
            (read.refusals.get(name)
             or ("%s reads this section and this project has not followed it"
                 % (loader or "no recovered routine"))),
            platform=root.platform, group=R.group_name("helper"))
        node.source_span = (s.offset, max(0, s.end - s.offset))
        if got is not None:
            node.fields.update(got.fields)
            if got.note:
                node.fields["note"] = got.note
        node.cite(_cite("gameplay.fixup-is-slice-relative"))
        root.add(node)

        for x in (got.layers if got is not None else ()):
            _child(node, "%s (%d)" % (x.name, x.count),
                   classify.for_gameplay(x.name),
                   fields=[("record", "%s (%d B)" % (x.record, x.stride)),
                           ("declared by", x.owner), ("count", x.count)]
                   + ([("note", x.note)] if x.note else []),
                   span=(x.offset, x.count * x.stride),
                   mesh=drawn.get(x.name), obj=x)


# ---------------------------------------------------------------------------
# STREAMED.DAT / STATIC.DAT — the Generation 2/3 world
# ---------------------------------------------------------------------------
def _project_gen2(scene, world, codec, blob, ctx):
    """One node per unit, one per mesh, with the role the codec already knows.

    **The roles existed and no surface asked for them.** `model.gen2track`
    derives high-detail against LOD-and-collision from the hull pairing and
    from which unit carries the high-detail PVS, grades it, and states its
    fallback's measured error rate — and the Objects tab reported *0 of 5,674
    nodes classified* because `PROJECTORS` had no entry for this codec, so a
    Generation 2/3 world fell to `_project_generic` and every unit came back
    `unknown` with no geometry at all.

    The codec owns the triangles here, exactly as in `_project_psw`: a second
    decoder in a projector is how two viewports come to disagree about one
    asset, which has already happened once in this file.
    """
    root = scene.root
    root.platform = "ps2"
    # `gen2static` has no `scene()` — the resident half holds materials,
    # rasters and prop instances, not a render payload — so ask rather than
    # assume, and let the nodes carry no mesh where there is none to carry.
    drawn = {}
    if hasattr(codec, "scene"):
        drawn = dict((m.name, m) for m in codec.scene(world).meshes)
    units = getattr(world, "offsets", None)
    count = len(units) if units is not None else 0
    roles = world.roles() if hasattr(world, "roles") else {}
    root.classify(
        R.VISIBLE, "OBS",
        "a Generation 2/3 streamed world -- units that tile the file, each "
        "a hull, a PVS and an array of drawn meshes")
    root.fields.update([("units", count),
                        ("meshes drawn", len(drawn)),
                        ("composition", ", ".join(
                            "%s %d" % (k, v) for k, v in sorted(roles.items())))])
    layout = getattr(world, "pvs_layout", None)
    if layout is not None:
        root.fields["PVS layout"] = layout
    root.cite(_cite("gen2.units"))

    for i in range(count):
        unit = world.unit(i)
        role, notes = world.classify(i)
        rule = {unit.HIGH_DETAIL: classify.GEN2_UNIT_HIGH,
                unit.LOD_COLLISION: classify.GEN2_UNIT_LOD}.get(
                    role, classify.GEN2_UNIT_UNKNOWN)
        offset, size = world.offsets[i]
        u = SemanticNode(unit.label() if hasattr(unit, "label")
                         else "unit %d" % i, platform=root.platform)
        _apply(u, rule, [("hull id", unit.hull_id),
                         ("meshes", unit.n_meshes),
                         ("data size", unit.data_size)])
        if notes:
            u.fields["notes"] = "; ".join(notes) if not isinstance(notes, str) \
                else notes
        u.source_span = (offset, size)
        u.obj = unit
        root.add(u)

        if unit.bbox is not None:
            _child(u, "bounding box", classify.GEN2_HULL,
                   fields=[("hull id", unit.hull_id)])
        if unit.pvs is not None:
            pvs = unit.pvs
            _child(u, "PVS", classify.GEN2_PVS,
                   fields=[("array base", unit.array_base),
                           ("materials", len(pvs.materials())
                            if hasattr(pvs, "materials") else 0),
                           ("transparent from", getattr(
                               pvs, "transparent_offset", None)),
                           ("vehicles from", getattr(
                               pvs, "stop_to_draw_vehicles", None))])

        for m in unit.meshes:
            label = "unit%d/mesh%d" % (i, m.index)
            _child(u, "mesh[%d]" % m.index, classify.GEN2_MESH,
                   fields=[("chunks", len(m.chunks or ())),
                           ("bytes", m.size)],
                   span=(m.offset, m.size), mesh=drawn.get(label), obj=m)


def _project_gen2static(scene, track, codec, blob, ctx):
    """The resident half: materials, the rasters they bind, and prop instances.

    A `STATIC.DAT` holds no render payload — it is what the streamed units
    point *at* — so it gets its own projector rather than being described as
    a world with no units.
    """
    root = scene.root
    root.platform = "ps2"
    root.classify(
        R.HELPER, "OBS",
        "the resident half of a Generation 2/3 track -- the materials, "
        "rasters and prop instances every streamed unit binds to. It carries "
        "no render payload of its own")
    root.fields.update([("version", track.version),
                        ("materials", track.n_materials),
                        ("textures", track.n_textures),
                        ("prop instances", track.n_instances),
                        ("hulls", track.hull_count),
                        ("byte order", "big" if track.be else "little")])

    mats = SemanticNode("materials (%d)" % track.n_materials, R.COLLECTION,
                        R.HELPER, "OBS",
                        "CB4TrackMaterial -- 40 bytes each: a packed shader "
                        "id, an ALPHA_1 pair and a record-relative table of "
                        "texture pointers", platform=root.platform,
                        group=R.group_name("helper"))
    root.add(mats)
    for m in track.materials():
        _child(mats, "material %d" % m.index, classify.GEN2_MATERIAL,
               fields=[("shader", m.shader_name),
                       ("textures", m.n_textures),
                       ("blends", m.alpha_blend)],
               span=(m.offset, 40), obj=m)

    if track.n_instances:
        props = SemanticNode("prop instances (%d)" % track.n_instances,
                             R.COLLECTION, R.HELPER, "OBS",
                             "CB4StaticTrackInstance -- a placed prop, bound "
                             "to a material by the resident half rather than "
                             "by the streamed unit", platform=root.platform,
                             group=R.group_name("helper"))
        root.add(props)


def _project_gen2props(scene, data, codec, blob, ctx):
    """Placed props: one node per prop type, one child per placement."""
    root = scene.root
    root.platform = "ps2"
    root.classify(R.HELPER, "OBS",
                  "every placed prop of a track -- a transform, a per-instance "
                  "color, a type index and a state. The prop's geometry is a "
                  "STREAMED.DAT mesh reached through a type table that lives "
                  "in the executable rather than in this file")
    root.fields.update([("version", data.version), ("props", data.n_props),
                        ("track props", data.n_track_props),
                        ("detour props", data.n_detour_props),
                        ("prop sets", data.n_sets), ("routes", data.n_routes)])
    by_type = {}
    for p in data.props():
        by_type.setdefault(p.type_index, []).append(p)
    for index in sorted(by_type):
        rows = by_type[index]
        group = SemanticNode("prop type %d (%d)" % (index, len(rows)),
                             platform=root.platform)
        _apply(group, classify.GEN2_PROP_TYPE, [("instances", len(rows))])
        root.add(group)
        for p in rows[:64]:
            _child(group, "prop %d" % p.index, classify.GEN2_PROP,
                   fields=[("state", p.state), ("matrix", p.matrix_index)],
                   obj=p)


def _project_gen2enviro(scene, env, codec, blob, ctx):
    """Fog, sun, specular, corona, weather and day/night."""
    root = scene.root
    root.platform = "ps2"
    root.classify(R.LIGHTING, "OBS",
                  "the track's environment -- what the renderer consumes for "
                  "fog, the sky's light and its specular response")
    root.fields.update([("time of day", env.time_of_day),
                        ("interpolated", env.bracketed),
                        ("corona radius", round(env.corona_radius, 4))])
    for label, info in (("minimum environment", env.minimum),
                        ("maximum environment", env.maximum)):
        node = SemanticNode(label, platform=root.platform)
        _apply(node, classify.GEN2_ENVIRONMENT,
               [("mFogColour", tuple(round(v, 3) for v in info.colour))]
               + [(f, round(getattr(info, f), 4))
                  for f in _enviro_fields()])
        root.add(node)
    sky = SemanticNode("sky", platform=root.platform)
    _apply(sky, classify.GEN2_SKY,
           [("sun color", tuple(round(v, 3) for v in env.sun[:3])),
            ("specular color", tuple(round(v, 3) for v in env.specular[:3])),
            ("direction", tuple(round(v, 4) for v in env.direction[:3])),
            ("textures", len(env.textures))])
    root.add(sky)


def _enviro_fields():
    from srcsdk.model import enviro as enviro_mod                # noqa: PLC0415
    return enviro_mod.INFO_FIELDS


# ---------------------------------------------------------------------------
# .sgd — Generation 0's logical track
# ---------------------------------------------------------------------------
def _project_sgd(scene, track, codec, blob, ctx):
    """The logical track, with each spline joined to the nodes it owns.

    **Selecting a logical object highlights its geometry, and the join is the
    file's.** `SplineData.mpNodes` holds the index of a spline's first node
    and `mNumPoints` how many follow; the ranges tile `NodePos` exactly on
    1,377 of 1,377 corpus files. So `spline12` in this tree carries the same
    33 points `codec.scene()` draws under the same name, and the 3D View can
    isolate them — no proximity test, no threshold, nothing inferred.

    Before this a `.sgd` had no projector at all: the Objects tab said *"no
    semantic projector for codec 'sgd'"* over 77 splines, 6,790 nodes, 51
    triggers and 28 traffic lights the codec had been reading correctly since
    the block walk closed.
    """
    root = scene.root
    root.classify(R.HELPER, "OBS",
                  "a .sgd holds Generation 0's logical track -- splines, "
                  "triggers, traffic, hotspots -- and not its visual mesh; "
                  "the same division .bgd makes one generation later",
                  [_cite("sgd.loader")])
    root.fields.update([("banner", track.banner),
                        ("byte order",
                         "little" if track.endian == "<" else "big"),
                        ("blocks located", len(track.blocks)),
                        ("records", track.records_declared())])
    root.cite(_cite("sgd.size_law"))

    drawn = {}
    try:
        for m in codec.scene(track).meshes:
            drawn[m.name] = m
    except Exception:                                   # noqa: BLE001
        drawn = {}

    if track.grid_positions:
        grid = SemanticNode("starting grid (%d)" % len(track.grid_positions),
                            R.HELPER_NODE, R.HELPER, "OBS",
                            "TrackData.mStartPos and mStartDir -- four "
                            "world-space slots and four unit headings",
                            platform=root.platform)
        grid.fields["positions"] = len(track.grid_positions)
        grid.cite(_cite("sgd.grid"))
        root.add(grid)

    tiles = track.spline_partitions_nodes()
    for key, count, stride, type_name, grade, at in track.blocks:
        if not count:
            continue
        rule = classify.for_sgd(key)
        node = _child(root, "%s (%d)" % (key, count), rule,
                      fields=[("records", count), ("stride", stride),
                              ("DWARF type", type_name or "not named")],
                      span=(at, count * stride))
        if key != "splines":
            continue
        # **The one place a Generation 0 logical object reaches geometry.**
        node.fields["owns"] = (
            "each spline names its own run of NodePos, and the runs tile the "
            "array exactly" if tiles else
            "this file's spline ranges do not tile its NodePos array, so no "
            "spline is joined to nodes here")
        if not tiles:
            continue
        for index, kind, lane_disc, first, points in track.splines():
            if not points:
                continue
            _child(node, "spline%d" % index, rule,
                   fields=[("mType", kind), ("mLaneDisc", lane_disc),
                           ("nodes", "%d..%d" % (first, first + points - 1)),
                           ("mNumPoints", points)],
                   span=(at + stride * index, stride),
                   mesh=drawn.get("spline%d" % index))


# ---------------------------------------------------------------------------
# RenderWare streams — .dff, .rws, and .dic through texdict
# ---------------------------------------------------------------------------
def _project_rw(scene, stream, codec, blob, ctx, base=0):
    root = scene.root
    chunks = getattr(stream, "chunks", None)
    if chunks is None:                       # texdict wraps the stream
        inner = getattr(stream, "stream", None)
        chunks = getattr(inner, "chunks", []) if inner is not None else []
        base = getattr(stream, "prefix", None)
        root.fields["texture count prefix"] = base
        root.cite(_cite("dic.prefix"))
        root.cite(_cite("dic.count"))
    root.fields["top-level chunks"] = len(chunks)
    root.cite(_cite("rw.header"))
    for chunk in chunks:
        _rw_chunk(root, chunk, root.platform)


def _rw_chunk(parent, chunk, platform):
    rule = classify.for_chunk(chunk.type_id)
    from srcsdk.bin import rwchunk
    label = "%s (0x%04X)" % (rwchunk.id_name(chunk.type_id), chunk.type_id)
    node = SemanticNode(label, platform=platform)
    _apply(node, rule, [("size", chunk.size),
                        ("vendor", rwchunk.VENDOR_NAMES.get(
                            rwchunk.vendor_of(chunk.type_id), "?"))])
    node.source_span = (chunk.offset, chunk.size + rwchunk.HEADER_SIZE)
    node.obj = chunk
    # A GEOMETRY chunk carries drawable geometry, and the filter can only
    # render what the projection attached. Without this a `.dff` classifies
    # perfectly and draws nothing — structure without a picture.
    if chunk.type_id == rwchunk.ID_GEOMETRY:
        try:
            from srcsdk.codecs import rwgeometry
            decoded = rwgeometry.decode_geometry(chunk, label)
        except Exception:                                   # noqa: BLE001
            decoded = None
        if decoded is not None and decoded.vertices:
            node.mesh = decoded
            node.fields["vertices"] = len(decoded.vertices)
            node.fields["triangles"] = len(decoded.triangles)
            morphs = len(getattr(decoded, "morph_targets", ()) or ())
            if morphs:
                node.fields["morph targets"] = morphs
    parent.add(node)
    for child in (getattr(chunk, "children", None) or ()):
        _rw_chunk(node, child, platform)
    return node


# ---------------------------------------------------------------------------
# .TRA — the traffic vehicle model library
# ---------------------------------------------------------------------------
def _project_tra(scene, lib, codec, blob, ctx):
    """26 `TrafficCarStructure` slots, placed.

    The Explorer showed **102 of 102 nodes unclassified** for this format until
    this existed, because `.TRA` fell to `_project_generic` — which projects a
    codec's outline as `unknown` nodes and says so honestly. Every fact below
    was already in `codecs.tra`; none of it is new, and none of it is invented
    here. A projector may not contain a fact.
    """
    from srcsdk.codecs import tra as tra_mod

    from srcsdk.model import assetcapability as cap_mod

    root = scene.root
    root.platform = _tra_platform(lib) or root.platform
    cap = tra_mod.capability(lib)

    if lib.generation == 0:
        # Generation 0 declares no version at all, so the Generation 1 header
        # fields would print four zeros and imply the file said something.
        models = "%d of %d slots populated" % (
            len(lib.populated_models), len(lib.models))
        if lib.family == tra_mod.FAMILY_GEN0_GC and lib.gc_native:
            from srcsdk.codecs import gctra
            measured = gctra.summary(lib.gc_native)
            counts = measured["metrics"]
            models = "%d vehicles, near and far; %d clumps, %d atomics" % (
                len(lib.models), counts["clumps"], counts["atomics"])
        root.fields.update([
            ("format", "Burnout 1 traffic library (Generation 0)"),
            ("mxVersionNumber", "none -- this format has no banner; offset 0 "
                                "is already a pointer"),
            ("byte order",
             "big-endian" if lib.endian == ">" else "little-endian"),
            ("load base", ("0x%08X, solved from the file's own pointers and "
                           "confirmed by every model slot landing on an "
                           "RwObject of type rpCLUMP" % lib.base)
                          if lib.base is not None else "[UNK] not solvable"),
            ("models", models),
        ])
        for name, ptr in (lib.gen0_textures or {}).items():
            root.fields[name] = "0x%08X" % ptr
    else:
        root.fields.update([
            ("mxVersionNumber", "0x%08X" % lib.version),
            ("revision", "0x%04X (%s family)" % (lib.revision,
                                                 lib.family or "unrecognised")),
            ("byte order",
             "big-endian" if lib.endian == ">" else "little-endian"),
            ("munDataSize", "0x%X (%s the file size)"
             % (lib.data_size,
                "matches" if lib.data_size == len(blob) else "DIFFERS FROM")),
            ("munNumVehicles", "%d -- a runtime field; the engine's bound "
                               "comes from .bgd TrackData.mnNumTrafficVehicles"
             % lib.num_vehicles),
            ("load base", ("0x%08X, solved from the file's own pointers"
                           % lib.base) if lib.base is not None
                          else "[UNK] not solvable"),
            ("models", "%d of %d slots populated"
             % (len(lib.populated_models), len(lib.models))),
        ])
        # **The textures are in this file and the panel said nothing.**
        # `mpWheelTexture` is one raster every vehicle's wheels sample; naming
        # it here is what makes the per-slot `mpTexture` row below read as one
        # of a set rather than as an isolated pointer.
        if lib.textures:
            shared = tra_mod.wheel_texture_name(lib)
            root.fields["textures"] = (
                "%d embedded RwTexture, %d decode%s"
                % (len(lib.textures),
                   sum(1 for t in lib.textures.values() if t.decodable[0]),
                   "; mpWheelTexture is `%s`, shared by every vehicle"
                   % shared if shared else ""))
    root.cite(_cite("tra.header"))
    root.cite(_cite("tra.magic"))

    # **The codec answers per file, not per format.** `round_trip_proven` is a
    # property of `tra` and a `.TRA` is five things depending on which of two
    # formats it is and which revision it declares, so a blanket flag would
    # tell a GameCube user their file is editable.
    _apply_capability(root, cap, cap_mod)

    if lib.records_refused:
        # A variant whose records this codec cannot read. Its header decodes,
        # and the reason travels to the screen rather than 26 records of noise.
        span = ((tra_mod.RECORD_BASE,
                 tra_mod.SIZEOF_HEADER - tra_mod.RECORD_BASE)
                if lib.generation == 1
                else (0, tra_mod.GEN0_SIZEOF_HEADER))
        node = _child(root, "traffic models", classify.UNCLASSIFIED,
                      fields=[("withheld", lib.records_refused)], span=span)
        # **The refusal is the reason, and the generic one was false here.**
        # `classify.UNCLASSIFIED` says *"no array in the container's declared
        # layout reaches this object, so nothing assigns it a role"* — which
        # is exactly wrong for a withheld record set: the array is declared
        # perfectly well and named, and what happened is that this codec
        # cannot read what is in it. A user reading the object panel was
        # shown a sentence describing a different problem from the one their
        # file has, which is a wrong explanation rather than a missing one.
        node.classify(R.UNKNOWN_ROLE, "OBS", lib.records_refused,
                      [_cite("tra.header")])
        node.editability = R.BLOCKED_CONTENT
        node.edit_reason = lib.records_refused
        scene.note(lib.records_refused)
        return

    if lib.generation == 0:
        for m in lib.models:
            _project_gen0_tra_model(scene, root, lib, m)
        return

    wheel_mesh = _tra_wheel_mesh(lib)
    for m in lib.models:
        _project_tra_model(scene, root, lib, m, wheel_mesh)


def _project_bgv(scene, obj, codec, blob, ctx):
    """A Generation 2/3 vehicle container: `CB4VehicleData` and its LODs.

    **This is the architecture test, not a feature.** Adding it needed one
    projector and no changes to the capability model, the editability gate, the
    export verdict or the presentation — because `codecs.bgv.capability()`
    answers in the same shape `codecs.tra` does. That is the whole of what
    "ready to absorb the BGV pipeline without another rewrite" was supposed to
    mean, and it is checkable rather than asserted.

    Nothing here claims authoring. Every version answers `EXPORT=no`, so the
    root comes out read-only with the reason, and it will keep saying that
    until a writer exists and is measured — not until somebody edits a label.
    """
    from srcsdk.codecs import bgv as bgv_mod
    from srcsdk.model import assetcapability as cap_mod

    root = scene.root
    cap = bgv_mod.capability(obj)
    root.platform = (cap.platform or "").lower().split("/")[0] or root.platform
    root.fields.update([
        ("version", "0x%02X (%s)" % (obj.version, obj.version_name)),
        ("family", cap.variant),
        ("byte order", obj.byte_order),
        ("storage", "zlib, %d -> %d bytes" % (obj.stored_size,
                                              obj.payload_size)
                    if obj.compressed else "stored, %d bytes"
                    % obj.payload_size),
    ])
    root.cite(_cite("bgv.version"))
    _apply_capability(root, cap, cap_mod)

    model = codec.model_of(obj)
    if model is None:
        node = _child(root, "CB4VehicleData", classify.UNCLASSIFIED,
                      fields=[("withheld",
                               cap.stage(cap_mod.INSPECT).why)])
        node.editability = R.BLOCKED_CONTENT
        node.edit_reason = cap.stage(cap_mod.INSPECT).why
        scene.note(cap.stage(cap_mod.INSPECT).why)
        return

    for lod in model.populated_lods:
        lod_node = SemanticNode(
            "LOD %d" % lod.level, R.COLLECTION, R.LOD, "OBS",
            "one mapLODData entry -- an alternative mesh set for the same "
            "vehicle at a different distance", platform=root.platform)
        lod_node.cite(_cite("bgv.version"))
        # `VehicleModel.populated_lods` is a property and `VehicleLod.objects`
        # is a method. Two shapes on two classes of one model, and nothing
        # opened a `.bgv` through `build_scene` until this projector existed --
        # so the mismatch raised on every Generation 2/3 vehicle and no test
        # saw it. `TestBgvReachesTheExplorer` closes that gap.
        objects = lod.objects()
        lod_node.fields["objects"] = "%d" % len(objects)
        root.children.append(lod_node)
        lod_node.parent = root
        for o in objects:
            obj_node = SemanticNode(
                o.label, R.RENDER_OBJECT, R.VISIBLE, "OBS",
                "one CB4VehicleObject: a part of the vehicle with its own "
                "meshes", platform=root.platform)
            obj_node.cite(_cite("bgv.version"))
            lod_node.children.append(obj_node)
            obj_node.parent = lod_node


def _apply_capability(root, cap, cap_mod):
    """Render one `model.assetcapability.Capability` onto the scene root.

    **Shared on purpose.** Every format that answers in this shape gets the
    same stage line, the same authoring-surface list and the same editability
    gate — so when the Generation 2/3 vehicle codec grows a `capability()`,
    the Explorer needs no new code and cannot describe it differently.
    """
    root.fields["capability"] = cap.summary()
    if cap.authorable:
        root.fields["you can change"] = ", ".join(
            c.name for c in cap.authorable)
    # **Every category that is not authored says why, in the user's words.**
    # "Unsupported" with nothing beside it is the state this replaces.
    for c in cap.categories:
        if c.kind == cap_mod.AUTHORED:
            continue
        meaning, _next_step = cap_mod.KIND_MEANING[c.kind]
        root.fields["%s (%s)" % (c.name, c.kind)] = "%s -- %s" % (meaning,
                                                                  c.detail)
    for text in cap.notes:
        root.fields.setdefault("note", text)
    if cap.ok(cap_mod.EDIT):
        # **Set it, rather than leaving the codec-level default to answer.**
        # `_apply_editability` falls back to `Codec.round_trip_proven`, which
        # grades the *codec* — so a `.bgv` v0x1F, whose 413 files re-emit byte
        # for byte, was being labeled *"read-only: round-trip not yet proven"*
        # because the codec writes one version of six. A per-file answer that
        # exists must win over a per-codec default.
        root.editability = R.EDITABLE
        root.edit_reason = R.EDITABILITY[R.EDITABLE]
    else:
        # **Which "no" this is, chosen from the capability rather than
        # guessed.** Four genuinely different situations reach here and a user
        # needs to tell them apart: the records did not read at all; the
        # records read, the format is fully handled and there is nothing in it
        # to change; the records read and no writer emits this variant; or the
        # records read and this variant's authoring is simply not built.
        # Collapsing them is the *"unsupported"* state this model replaces.
        if not cap.ok(cap_mod.INSPECT):
            root.editability = R.BLOCKED_CONTENT
        elif cap.ok(cap_mod.EXPORT) and not cap.authorable:
            # Understood end to end and genuinely holding no property — which
            # is Burnout 1's traffic library, and *not* a variant that merely
            # has no writer. Reaching EXPORT is what tells the two apart.
            root.editability = R.NOTHING_TO_EDIT
        elif not cap.ok(cap_mod.EXPORT):
            root.editability = R.READ_ONLY
        else:
            root.editability = R.BLOCKED_PLATFORM
        root.edit_reason = cap.stage(cap_mod.EDIT).why or cap.why or (
            "this variant does not reach the EDIT stage")


def _project_gen0_tra_model(scene, root, lib, m):
    """One Burnout 1 traffic slot: two clump pointers and their geometry."""
    from srcsdk.codecs import tra as tra_mod

    node = SemanticNode(
        m.short_name,
        R.COLLECTION if m.populated else R.VACANT,
        R.VISIBLE if m.populated else R.NO_ROLE, "OBS",
        ("one traffic slot: a full-detail RpClump and a low-detail one"
         if m.populated else
         "no vehicle. Burnout 1's tables have one entry for each of the 34 "
         "vehicle ids of its executable, and 18 are filled; the high and low "
         "tables agree on every corpus file"),
        platform=root.platform)
    node.source_span = (m.high_offset, 4)
    node.obj = m
    node.cite(_cite("tra.header"))
    node.fields.update([
        ("mpClumpHigh", "0x%08X" % m.high),
        ("mpClumpLow", "0x%08X" % m.low),
        ("atomics", "%d" % len(m.atomics)),
    ])
    at = m.box_offset
    if at is not None and at + 24 <= len(lib.blob):
        import struct as _struct
        f = _struct.unpack_from(lib.endian + "6f", lib.blob, at)
        if any(f):
            node.fields["declared box"] = (
                "sup (%.3f %.3f %.3f)  inf (%.3f %.3f %.3f)" % f)
    root.children.append(node)
    node.parent = root
    if not m.populated:
        return
    scene_of = tra_mod.gen0_model_scene(lib, m)
    for index, transform, _label in scene_of.placements():
        mesh = scene_of.meshes[index]
        child = SemanticNode(mesh.name.rpartition("/")[2], R.GEOMETRY,
                             R.VISIBLE, "OBS",
                             "a RenderWare geometry in the console's own form: "
                             "a DMA chain on PlayStation 2, display lists on "
                             "GameCube",
                             platform=root.platform)
        child.mesh = mesh
        if any(transform[9:12]):
            child.transform = tuple(transform)
            child.placements = 1
        child.cite(_cite("tra.header"))
        node.children.append(child)
        child.parent = node


def _tra_platform(lib):
    """The platform the *file* itself implies. Never `ctx.platform`.

    Generation 1 declares a revision and the revision names the family.
    Generation 0 declares nothing, so the platform comes from the byte order
    its structural test resolved — which is still a fact read out of the
    file, not one supplied by a caller.
    """
    return {"ps2": "ps2", "xbox": "xbox", "gc": "gc",
            "gen0-ps2": "ps2", "gen0-gc": "gc"}.get(lib.family, "")


def _tra_wheel_mesh(lib):
    """The one shared `mpWheelObject` mesh, decoded once for the whole file."""
    from srcsdk.codecs import tra as tra_mod
    from srcsdk.bin import ps2dma
    import struct as _struct
    if lib.family != tra_mod.FAMILY_PS2 or lib.base is None:
        return None
    off = lib.offset_of(lib.header_pointers[0])
    if off is None:
        return None
    try:
        ptr, size = (_struct.unpack_from(lib.endian + "I", lib.blob,
                                         off + tra_mod.TRA_OBJ_DATA_PTR)[0],
                     _struct.unpack_from(lib.endian + "I", lib.blob,
                                         off + tra_mod.TRA_OBJ_DATA_SIZE)[0])
        data = lib.offset_of(ptr)
        if data is None or not size:
            return None
        block = ps2dma.walk(lib.blob, data, size, path="tra/wheel")
        if not block.terminated:
            return None
        return ps2mesh.build_mesh(lib.blob, block, lib.endian, name="wheel")
    except Exception:                                   # noqa: BLE001
        return None


def _project_tra_model(scene, root, lib, m, wheel_mesh):
    from srcsdk.codecs import tra as tra_mod

    dx, dy, dz = m.extent()
    # **An empty slot is `VACANT`/`NO_ROLE`, not `UNKNOWN_ROLE`.** The reason
    # is measured rather than assumed — see `roles.NO_ROLE` for the whole
    # chain — and the four facts are stated here because this string is what a
    # user reads when they click the red-looking entry and find it is not red.
    slot = SemanticNode(
        "[%d] %s" % (m.index, m.short_name),
        R.COLLECTION if m.populated else R.VACANT,
        R.VISIBLE if m.populated else R.NO_ROLE,
        "OBS",
        ("one EB2VehicleType slot: %.2f m radius, %d wheels, "
         "%.1f x %.1f x %.1f m" % (m.radius, m.num_wheels, dx, dy, dz))
        if m.populated else
        ("a reserved, permanently empty slot -- not a decode failure and not "
         "something the SDK could not identify. mTrafficModels is indexed by "
         "EB2VehicleType, so index 0 has to exist for index 1 to be "
         "CAR_COMPACT; the record is present and default-initialized, with "
         "all 11 attachment-point kinds explicitly marked absent (count 0, "
         "offset -1); FixUpTRA registers a model only where "
         "mnNumLODObjects[0] > 0, so the engine's own test skips it; and it "
         "is the only empty slot of the 26 in every shipped file"),
        platform=root.platform)
    slot.source_span = (m.record_offset, tra_mod.SIZEOF_RECORD)
    slot.obj = m
    slot.cite(_cite("tra.header"))
    slot.fields.update([
        ("meVehicleID", "%d (%s)" % (m.vehicle_id, m.name)),
        ("mrVehicleRadius", round(m.radius, 4)),
        ("mnNumLODObjects", tuple(m.num_lod_objects)),
        ("mnNumFlyingObjects", tuple(m.num_flying_objects)),
        ("mnNumWheels", m.num_wheels),
        ("mnWheelID", m.wheel_id),
        ("mrGlassOpacity", round(m.glass_opacity, 3)),
        ("mbMainSurfaceChangesColour", m.changes_colour),
        ("mbMainSurfaceHasEnvMap", m.has_env_map),
        ("mbFrontAxleExists", "%d @ %.3f" % (m.front_axle,
                                             m.front_axle_offset)),
        ("mbRearAxleExists", "%d @ %.3f" % (m.rear_axle, m.rear_axle_offset)),
    ])
    # The skin this record selects, resolved rather than printed as an address.
    # A pointer nobody follows is the state this whole row replaces.
    tex = lib.textures.get(m.texture_name) if m.texture_name else None
    if tex is not None:
        ok, why = tex.decodable
        slot.fields["mpTexture"] = "%s -- %s" % (
            tex.label(), "decoded" if ok else why)
    elif m.texture:
        slot.fields["mpTexture"] = (
            "0x%08X -- does not resolve to a readable RwTexture in this file"
            % m.texture)
    root.add(slot)
    if not m.populated:
        return

    # Geometry, grouped exactly as the record's arrays are.
    groups = {}
    native = lib.family == tra_mod.FAMILY_XBOX
    if native:
        from srcsdk.codecs import traxbox
    for kind, level, index, block, transform in (
            traxbox.blocks if native else tra_mod.render_blocks)(
            lib, m, levels=(0, 1, 2), include_flying=True):
        rule = classify.for_tra(kind)
        group = groups.get(kind)
        if group is None:
            group = SemanticNode(R.group_name(kind), R.COLLECTION, rule.role,
                                 rule.grade, rule.reason,
                                 platform=root.platform,
                                 group=R.group_name(rule.group or kind),
                                 gate=rule.gate)
            group.cite(_cite(rule.claims[0]) if rule.claims else None)
            groups[kind] = slot.add(group)
        try:
            name = "%s/%s[%d]" % (m.short_name, kind, index)
            mesh = (block.mesh(lib.blob, name, []) if native else
                    ps2mesh.build_mesh(lib.blob, block, lib.endian, name=name))
        except Exception:                               # noqa: BLE001
            mesh = None
        label = ("%s[%d]" % (kind, index) if level == 0
                 else "%s%d[%d]" % (kind, level, index))
        node = _child(group, label, rule,
                      fields=[("LOD level", level),
                              ("piece" if kind == "flying" else "object",
                               index)],
                      mesh=mesh, obj=block)
        if mesh is None:
            node.fields["undecoded"] = "the DMA chain did not build a mesh"
        if transform is not None:
            node.transform = tuple(transform)
            node.placements = 1
            node.fields["placed by"] = (
                "mFlyingMatrices[%d] at +%d" % (index,
                                                tra_mod.F["mFlyingMatrices"]
                                                + 64 * index))
            node.fields["translation"] = tuple(round(x, 3)
                                               for x in transform[9:12])
            sup, inf = m.flying_bboxes[index]
            _child(node, "mFlyingBBoxes[%d]" % index,
                   classify.for_tra_extra("flying_bbox"),
                   fields=[("sup", tuple(round(x, 3) for x in sup)),
                           ("inf", tuple(round(x, 3) for x in inf))],
                   span=(m.record_offset + tra_mod.F["mFlyingBBoxes"]
                         + tra_mod.SIZEOF_BBOX * index, tra_mod.SIZEOF_BBOX))
        else:
            node.placements = 1

    # The wheel: one mesh in the file header, placed once per live matrix.
    live = [k for k in range(tra_mod.MAX_WHEELS)
            if m.wheel_matrices[k] is not None and k < m.num_wheels]
    if live:
        wr = classify.for_tra("wheel")
        wheels = slot.add(SemanticNode(
            R.group_name("wheel"), R.COLLECTION, wr.role, wr.grade, wr.reason,
            platform=root.platform, group=R.group_name("wheel"), gate=wr.gate))
        wheels.cite(_cite("tra.wheel_radius_derived"))
        wheels.fields["drawn"] = ("one mpWheelObject mesh x %d placements, "
                                  "through mWheelMatrices" % len(live))
        node = _child(wheels, "mpWheelObject", wr,
                      fields=[("shared", "the file header's single wheel "
                                         "object, not one per vehicle")],
                      mesh=wheel_mesh)
        node.placements = len(live)
        if wheel_mesh is None:
            node.fields["undecoded"] = (
                "the shared wheel object's DMA chain did not build a mesh")
        for k in live:
            t = m.wheel_matrices[k]
            f = SemanticNode("mWheelMatrices[%d]" % k, R.FRAME, R.HELPER,
                             "OBS",
                             "an RwMatrixTag placement carrying scale: "
                             "mrWheelRadii[%d] is 0.3350 x this matrix's "
                             "scale on 1080 corpus wheels" % k,
                             platform=root.platform, group="helper")
            f.transform = tuple(t)
            f.fields["translation"] = tuple(round(x, 3) for x in t[9:12])
            f.fields["mrWheelRadii[%d]" % k] = round(m.wheel_radii[k], 4)
            implied = m.wheel_radius_from_matrix(k)
            f.fields["radius implied by the matrix"] = (
                round(implied, 4) if implied is not None else "[UNK]")
            f.source_span = (m.record_offset + tra_mod.F["mWheelMatrices"]
                             + 64 * k, 64)
            f.cite(_cite("tra.wheel_radius_derived"))
            wheels.add(f)

    # The derived box, and the runtime fields that must never be authored.
    _child(slot, "mBBox", classify.for_tra_extra("bbox"),
           fields=[("sup", tuple(round(x, 3) for x in m.bbox_sup)),
                   ("inf", tuple(round(x, 3) for x in m.bbox_inf)),
                   ("includes the flying pieces",
                    lib.revision >= tra_mod.REV_BBOX_INCLUDES_FLYING)],
           span=(m.record_offset + tra_mod.F["mBBox"], tra_mod.SIZEOF_BBOX))
    if m.has_bounding_hull:
        _child(slot, "mBoundingHull", classify.for_tra_extra("hull"),
               fields=[("vertices", m.hull_vertices),
                       ("edges", m.hull_edges), ("planes", m.hull_planes)],
               span=(m.record_offset + tra_mod.F["mBoundingHull"], 784))
    pts = [p for p in m.points if p.count]
    if pts:
        _child(slot, "attachment points", classify.for_tra_extra("tags"),
               fields=[(p.kind, "%s at maTags[%d]"
                        % (counted(p.count, "point"), p.offset)) for p in pts],
               span=(m.record_offset + tra_mod.OFF_POINTS,
                     2 * len(tra_mod.POINT_KINDS)))
    _child(slot, "runtime matrices", classify.for_tra_extra("runtime"),
           fields=[("mMainMatrix", "zero -- primed by the engine"),
                   ("mFlyingCache", "zero -- primed by the engine"),
                   ("mWheelCache", "a byte-exact copy of mWheelMatrices; "
                                   "dumped warm, so it must be reproduced")],
           span=(m.record_offset + tra_mod.F["mMainMatrix"], 64))


def _project_generic(scene, obj, codec, blob, ctx):
    """A codec with no projector still gets structure, honestly labeled."""
    root = scene.root
    root.fields["bytes"] = len(blob)
    root.classify(R.UNKNOWN_ROLE, "UNK",
                  "%s parses this format, and semantics.explorer.build has no projector "
                  "for it -- structure is available through the codec's "
                  "outline()" % codec.name)
    scene.note("no semantic projector for codec %r" % codec.name)
    try:
        outline = codec.outline(obj, ctx)
    except Exception:                                   # noqa: BLE001
        return
    _from_outline(root, outline, root.platform)


def _from_outline(parent, node, platform, depth=0):
    if depth > 3:
        return
    for child in node.children:
        n = SemanticNode(child.label, R.UNKNOWN_TYPE, R.UNKNOWN_ROLE,
                         child.grade if child.grade in
                         ("OBS", "SUP", "INF", "SPEC", "UNK") else "UNK",
                         "projected from the codec's outline; no semantic "
                         "rule matches it", platform=platform)
        n.source_span = ((child.offset, child.size)
                         if child.offset is not None else None)
        n.fields.update(child.fields)
        parent.add(n)
        _from_outline(n, child, platform, depth + 1)


PROJECTORS = {
    "rcx": _project_rcx,
    "tra": _project_tra,
    "bgv": _project_bgv,
    "pcf": _project_pcf,
    "pss": _project_pss,
    "psw": _project_psw,
    "bgd": _project_bgd,
    "sgd": _project_sgd,
    "gen2streamed": _project_gen2,
    "gen2static": _project_gen2static,
    "gen2props": _project_gen2props,
    "gen2enviro": _project_gen2enviro,
    "rwstream": _project_rw,
    "texdict": _project_rw,
}


# ---------------------------------------------------------------------------
def _apply_editability(scene, codec, ext):
    """What a user could do to each node today, and what is in the way.

    The answer is the codec's, not this module's: `round_trip_proven` is the
    flag that decides whether `build()` is allowed at all, and it is only set
    by a corpus run. Nodes that carry an unresolved unknown are demoted from
    whatever the codec allows, because a byte-exact rebuild of bytes nobody
    understands is not an edit anyone can make on purpose.
    """
    if codec.round_trip_proven:
        default, reason = R.EDITABLE, R.EDITABILITY[R.EDITABLE]
    else:
        default, reason = R.READ_ONLY, R.EDITABILITY[R.READ_ONLY]
    for node, _ in scene.root.walk():
        # **Any settled answer wins, not one particular one.** This tested
        # `== R.BLOCKED_PLATFORM`, which was every value a projector set when
        # it was written; `BLOCKED_CONTENT` and `NOTHING_TO_EDIT` arrived later
        # and nothing told this function, so a projector that had *correctly*
        # refused a file had its answer replaced by the codec-level default --
        # and because `tra.round_trip_proven` is True, three refused GameCube
        # libraries were relabeled **editable**. Ask the vocabulary whether a
        # state is settled rather than naming the states here, so the next one
        # added is honored by existing.
        if node.editability in R.SETTLED_BY_PROJECTOR:
            continue
        if node.unknowns:
            node.editability = R.BLOCKED_ALGORITHM
            node.edit_reason = ("blocked by %s -- the bytes are carried but "
                                "not understood" % ", ".join(node.unknowns))
        elif node.fields.get("undecoded"):
            node.editability = R.BLOCKED_ALGORITHM
            node.edit_reason = str(node.fields["undecoded"])
        else:
            node.editability = default
            node.edit_reason = reason


def _attach_unknowns(scene):
    """Resolve each node's unknown ids against the graph, dropping stale ones."""
    view = ev_mod.view()
    for node, _ in scene.root.walk():
        live = []
        for uid in node.unknowns:
            if view.unknown(uid) is not None or not view.available:
                live.append(uid)
        node.unknowns = live
