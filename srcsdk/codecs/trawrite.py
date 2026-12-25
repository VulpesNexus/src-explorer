r"""
srcsdk.codecs.trawrite — the substituting `.TRA` traffic-model writer.

**One subsystem, named exactly.** This is not "a `.TRA` writer". It re-emits a
traffic vehicle library with the **fields of `TrafficCarStructure` that
`codecs.tra` reads** written back from the model, and every other byte carried
from the source. Render data, the DMA chains, the tag array, the bounding hull
and the shared wheel object are untouched and unreachable from here.

What it is for
--------------
::

    decode .TRA -> move a flying piece -> write -> decode again
                -> the piece moved, mBBox followed it, nothing else changed

The placement matrices are the point. `mFlyingMatrices[k]` is what puts a
bonnet on a bonnet and a door on a door, and until 2026-08-13 the codec did not
read it at all; a decoder that has just learned to read a field and cannot
write it has closed half a loop.

Why this is a round-trip proof and not bookkeeping
---------------------------------------------------
`build()` does **not** return its input. It re-packs every modeled field out
of the `TrafficLibrary` object into a copy of the source bytes, so a field the
reader mis-read is a field the writer writes back differently and the corpus
identity test fails. That is the same property `codecs.sgd` earns and the
reason `RECORD_SCHEMA` below is the reader's own offset table turned round
rather than a second one: **a schema read in one direction is half a
contract**, and a second copy would drift from the reader that validated it.

Measured: **12 of 12 PS2 and 3 of 3 Xbox `.TRA` files re-emit byte for byte**
with no edit. GameCube is refused: its records decode and no writer has been
checked against its byte order.

The authoring surface, and why it stops where it does
------------------------------------------------------
`EDITABLE_FIELDS` means *the writer will place it*. Everything else is a
refusal with a reason, and the refusals are of three different kinds which
`REFUSALS` keeps apart, because they have three different prices:

* **structural** — a count or a pointer. Changing one moves bytes the ledger
  does not own and would need a relayout (the same T120 shape every other
  substituting writer in this SDK stops at). `mnNumLODObjects`,
  `mpLODObjects`, `mnNumFlyingObjects`, `mpFlyingObjects`, `mnNumWheels`,
  `mpTexture`, `meVehicleID`.
* **runtime** — a field the engine writes and the exporter never primed.
  `mMainMatrix` and `mFlyingCache` are all-zero in every corpus record;
  authoring them would put made-up state into a file the engine overwrites.
* **unread** — `maTags`, the eleven `TrafficPointOffset` slots, the bounding
  hull and `mnGlassMaterialIndices`. The model does not hold them, so they are
  carried verbatim and the writer will not author what it cannot restore.

`mFlyingBBoxes` is a fourth case and is refused for a fourth reason: it is the
*local* box of geometry this module cannot rewrite, so authoring it would make
the record disagree with its own DMA chain. `mBBox` is different — it is
derived from geometry **and placement**, and placement is editable, so moving a
piece must move the box. `repair_bbox` does that, and it uses
`tra.derived_bbox`, which already applies the revision-aware rule (0x0007
excludes the flying pieces, 0x0008 includes them).

Stdlib-only.
"""
import struct

from ..bin.binio import BinaryError
from ..model import mesh as mesh_mod
from . import tra


class TrafficNotWritable(BinaryError):
    """A `.TRA` edit the writer refuses, carrying the reason."""


#: What may be written, mapped to the reader's own offset and format. The key
#: is the name a caller uses; `(offset, struct format, count)` is exactly what
#: `codecs.tra._record` unpacks, so the two cannot drift.
#:
#: `count > 1` means an array and the value must be a sequence of that length.
#: A matrix is `count = 16` floats laid out as `RwMatrixTag`; the writer does
#: not reinterpret it, so a caller that read one gets back what it read.
EDITABLE_FIELDS = {
    "radius":             (tra.F["mrVehicleRadius"], "f", 1),
    "wheel_radii":        (tra.F["mrWheelRadii"], "f", tra.MAX_WHEELS),
    "wheel_id":           (tra.F["mnWheelID"], "i", 1),
    "front_axle":         (tra.F["mbFrontAxleExists"], "i", 1),
    "front_axle_offset":  (tra.F["mrFrontAxleOffset"], "f", 1),
    "rear_axle":          (tra.F["mbRearAxleExists"], "i", 1),
    "rear_axle_offset":   (tra.F["mrRearAxleOffset"], "f", 1),
    "glass_opacity":      (tra.F["mrGlassOpacity"], "f", 1),
    "changes_colour":     (tra.F["mbMainSurfaceChangesColour"], "i", 1),
    "has_env_map":        (tra.F["mbMainSurfaceHasEnvMap"], "i", 1),
}

#: Placement matrices, written as whole `RwMatrixTag`s. Separate from the
#: scalar table because the index selects a piece or a wheel, and because
#: writing one is what obliges `mBBox` to be repaired.
EDITABLE_MATRICES = {
    "flying_matrix": (tra.F["mFlyingMatrices"], tra.MAX_FLYING),
    "wheel_matrix":  (tra.F["mWheelMatrices"], tra.MAX_WHEELS),
}

#: Fields that are refused, with the reason and the kind. The kind is what
#: separates *"this needs a relayout"* from *"nobody has read this"* — the
#: first is a task with a price and the second is a task with a method.
STRUCTURAL, RUNTIME, UNREAD, DERIVED = (
    "structural", "runtime", "unread", "derived")

REFUSALS = {
    "meVehicleID": (STRUCTURAL,
                    "the array is indexed by EB2VehicleType and every record's "
                    "id equals its own slot; changing one would make the "
                    "record unreachable"),
    "num_lod_objects": (STRUCTURAL,
                        "a count over an array of GsPS2RenderObjectCar this "
                        "writer does not emit"),
    "lod_objects": (STRUCTURAL,
                    "a pointer into the render arena; retargeting it needs a "
                    "relayout of bytes the ledger does not own"),
    "num_flying_objects": (STRUCTURAL, "as mnNumLODObjects"),
    "flying_objects": (STRUCTURAL, "as mpLODObjects"),
    "num_wheels": (STRUCTURAL,
                   "sizes the live prefix of mWheelMatrices and mrWheelRadii; "
                   "changing it would orphan or invent a wheel"),
    "texture": (STRUCTURAL, "a pointer to an RwTexture outside the record"),
    "main_matrix": (RUNTIME,
                    "all-zero in every record of every corpus file: the engine "
                    "primes it, and authoring it would ship invented state"),
    "flying_cache": (RUNTIME, "as mMainMatrix"),
    "hull": (UNREAD,
             "BoundingHull's vertices, planes and edges are located and not "
             "modeled; only its three counts are read"),
    "tags": (UNREAD,
             "maTags is 32 TrafficPoints the model does not hold, and the "
             "eleven TrafficPointOffset slots index into it"),
    "glass_material_indices": (UNREAD, "mnGlassMaterialIndices is not read"),
    "flying_bboxes": (DERIVED,
                      "the *local* box of a flying piece's geometry, and this "
                      "writer cannot rewrite that geometry -- authoring it "
                      "would make the record disagree with its own DMA chain"),
    "wheel_cache": (DERIVED,
                    "a byte-exact copy of mWheelMatrices in every corpus file; "
                    "it is written as a mirror when a wheel matrix moves, "
                    "never independently"),
}


#: What a Generation 0 library's writer owns, and why the list is so short.
#:
#: Burnout 1's traffic library has **no authored property**: a slot is an
#: `RpClump` pointer, and the scalars Generation 1 keeps per record — wheel
#: radii, glass opacity, axles — are not in this file at all. So the writer's
#: whole job here is *preservation*: it re-packs the four texture pointers, both
#: 34-entry clump tables, and the shadow clump, and carries everything else, the
#: per-vehicle bounding boxes included.
#:
#: That is still worth having. The identity property is what makes the reader
#: trustworthy — a field read wrong comes back different. `repair_bbox` only
#: computes the Generation 0 box today; nothing writes it until something
#: downstream can move Generation 0 geometry.
GEN0_REFUSALS = {
    "textures": (STRUCTURAL,
                 "the four header slots point at an RwRaster or RwTexture "
                 "outside the header"),
    "roster": (STRUCTURAL,
               "which slot holds which vehicle is the two 34-entry clump "
               "tables; moving one would need a relayout"),
    "clumps": (UNREAD,
               "a slot's RenderWare clump, atomics and geometry are read for "
               "display and no encoder writes them back"),
}


def writable(lib):
    """`(ok, reason)` — may this library be written at all?

    Refuses a family whose records are not decoded, because a writer that
    cannot see a record cannot promise to have preserved it. This is the same
    refusal `tra.parse` already makes, restated where a caller of `build()`
    will meet it.
    """
    if lib.family == tra.FAMILY_GEN0_GC:
        return False, ("GameCube traffic is read-only: local geometry does not "
                       "establish a native writer or assembled-vehicle round trip")
    if lib.family == tra.FAMILY_GC:
        return False, ("a GameCube traffic library is read-only: its records "
                       "are 64 bytes longer than the ones this writer packs")
    if lib.records_refused:
        return False, ("this revision's records are not decoded, so nothing "
                       "can be written back: %s" % lib.records_refused)
    if lib.damaged:
        return False, tra.DAMAGED
    if lib.base is None:
        return False, ("this file's relocation could not be solved, so its "
                       "record offsets are not trustworthy")
    if not lib.models:
        return False, ("no traffic model records were decoded"
                       if lib.generation == 0 else
                       "no TrafficCarStructure records were decoded")
    return True, ""


def _endian(lib):
    return lib.endian or "<"


def _refuse_gen0(lib, field):
    """Refuse a Generation 1 field name on a Generation 0 library.

    **A refusal, not an `AttributeError`.** Without this, `set_field(lib, 0,
    "glass_opacity", ...)` on a Burnout 1 library reached `setattr` and raised
    `AttributeError: 'Gen0TrafficModel' object has no attribute
    'glass_opacity'` — a fact about this SDK's internals presented to a user
    as though it were a fact about their file. The two model classes are
    deliberately separate (see `tra.Gen0TrafficModel`) and this is the boundary
    that has to say so.

    The message names the real reason: the field is not unread or unsupported,
    it is **not in this format**. Burnout 1 keeps those values in plain-text
    configuration files beside the game's assets, not in the traffic library.
    """
    if lib.generation != 0:
        return
    raise TrafficNotWritable(
        "%s is a Burnout 2 field and this is a Burnout 1 traffic library, "
        "which does not have it: a Generation 0 slot is an RpClump pointer "
        "and carries no authored property at all. Nothing is missing from "
        "the SDK -- there is nothing there to write." % field,
        offset=0, path="tra/gen0/%s" % field)


def _pack_matrix(out, at, values, e):
    """Write one `RwMatrixTag` as sixteen floats, in place."""
    struct.pack_into(e + "16f", out, at, *values)


def emit(lib):
    """The library's bytes with every modeled field packed from the model.

    A copy of the source with the model written over it — **not** the source
    returned unchanged. That distinction is the whole value of the identity
    test below: a field the reader got wrong comes back different here.
    """
    ok, why = writable(lib)
    if not ok:
        raise TrafficNotWritable(why, offset=0, path="tra/build")
    e = _endian(lib)
    out = bytearray(lib.blob)
    if lib.generation == 0:
        return _emit_gen0(out, lib, e)

    # The header's four scalars. The eight pointer slots at +16 are carried:
    # two are named and six are `mnPaddingData` the ports spend, and none is
    # modeled well enough to author.
    struct.pack_into(e + "I", out, tra.OFF_VERSION, lib.version)
    struct.pack_into(e + "i", out, tra.OFF_LOADED, lib.loaded_state)
    struct.pack_into(e + "I", out, tra.OFF_DATASIZE, lib.data_size)
    struct.pack_into(e + "I", out, tra.OFF_NUMVEH, lib.num_vehicles)

    for m in lib.models:
        _emit_record(out, lib, m, e)
    return bytes(out)


def _emit_gen0(out, lib, e):
    """A Generation 0 library, re-packed from the model.

    Same property as the Generation 1 path and for the same reason: this does
    not return its input. Every word it owns is written back **out of the
    parsed model**, so a pointer the reader mis-read comes back different and
    the corpus identity test fails. That is the only thing standing behind the
    claim that `_gen0_base` and the two clump tables were read correctly.

    `mFlyingBBoxes`' Generation 0 counterpart — the `{sup, inf}` array at
    +292, right after the header — is *carried* here rather than repacked, because the model does not
    hold it: `repair_bbox` computes it and returns it, and no caller writes it
    yet.
    """
    struct.pack_into(e + "I", out, tra.GEN0_OFF_NORMAL_GLOSS,
                     lib.gen0_textures["mpNormalGlossRaster"])
    struct.pack_into(e + "I", out, tra.GEN0_OFF_PRE_GLOSS,
                     lib.gen0_textures["mpPreGlossRaster"])
    struct.pack_into(e + "I", out, tra.GEN0_OFF_WHEELS_TEXTURE,
                     lib.gen0_textures["mpWheelsTexture"])
    struct.pack_into(e + "I", out, tra.GEN0_OFF_UNDERSIDE_TEXTURE,
                     lib.gen0_textures["mpUndersideTexture"])
    for m in lib.models:
        struct.pack_into(e + "I", out, m.high_offset, m.high)
        struct.pack_into(e + "I", out, m.low_offset, m.low)
    struct.pack_into(e + "I", out, tra.GEN0_OFF_SHADOW, lib.gen0_shadow)
    return bytes(out)


def _emit_record(out, lib, m, e):
    o = m.record_offset
    struct.pack_into(e + "i", out, o + tra.F["meVehicleID"], m.vehicle_id)
    struct.pack_into(e + "f", out, o + tra.F["mrVehicleRadius"], m.radius)
    for k in range(tra.NUM_LOD_LEVELS):
        struct.pack_into(e + "i", out, o + tra.F["mnNumLODObjects"] + 4 * k,
                         m.num_lod_objects[k])
        struct.pack_into(e + "I", out, o + tra.F["mpLODObjects"] + 4 * k,
                         m.lod_objects[k])
        struct.pack_into(e + "i", out, o + tra.F["mnNumFlyingObjects"] + 4 * k,
                         m.num_flying_objects[k])
        struct.pack_into(e + "I", out, o + tra.F["mpFlyingObjects"] + 4 * k,
                         m.flying_objects[k])
    struct.pack_into(e + "i", out, o + tra.F["mnNumWheels"], m.num_wheels)
    for k in range(tra.MAX_WHEELS):
        struct.pack_into(e + "f", out, o + tra.F["mrWheelRadii"] + 4 * k,
                         m.wheel_radii[k])
    struct.pack_into(e + "i", out, o + tra.F["mnWheelID"], m.wheel_id)
    struct.pack_into(e + "I", out, o + tra.F["mpTexture"], m.texture)
    struct.pack_into(e + "i", out, o + tra.F["mbFrontAxleExists"], m.front_axle)
    struct.pack_into(e + "f", out, o + tra.F["mrFrontAxleOffset"],
                     m.front_axle_offset)
    struct.pack_into(e + "i", out, o + tra.F["mbRearAxleExists"], m.rear_axle)
    struct.pack_into(e + "f", out, o + tra.F["mrRearAxleOffset"],
                     m.rear_axle_offset)
    struct.pack_into(e + "f", out, o + tra.F["mrGlassOpacity"], m.glass_opacity)
    struct.pack_into(e + "i", out, o + tra.F["mbMainSurfaceChangesColour"],
                     m.changes_colour)
    struct.pack_into(e + "i", out, o + tra.F["mbMainSurfaceHasEnvMap"],
                     m.has_env_map)

    # The matrices. `_matrix` returns None for an all-zero basis, and None must
    # write back as all zeros rather than as an identity — keeping "absent"
    # distinguishable from "identity" is the same rule on the way out as on the
    # way in, and a writer that turned one into the other would silently start
    # drawing an unused slot at the origin.
    _emit_matrix(out, o + tra.F["mMainMatrix"], m.main_matrix, e)
    for k in range(tra.MAX_WHEELS):
        _emit_matrix(out, o + tra.F["mWheelMatrices"] + tra.SIZEOF_MATRIX * k,
                     m.wheel_matrices[k], e)
        _emit_matrix(out, o + tra.F["mWheelCache"] + tra.SIZEOF_MATRIX * k,
                     m.wheel_cache[k], e)
    for k in range(tra.MAX_FLYING):
        _emit_matrix(out, o + tra.F["mFlyingMatrices"] + tra.SIZEOF_MATRIX * k,
                     m.flying_matrices[k], e)
        _emit_matrix(out, o + tra.F["mFlyingCache"] + tra.SIZEOF_MATRIX * k,
                     m.flying_cache[k], e)

    # SRCBBox is {sup, tag, inf, pad} — sup first, and the two i32s between
    # and after are carried because the model does not read them.
    struct.pack_into(e + "3f", out, o + tra.F["mBBox"], *m.bbox_sup)
    struct.pack_into(e + "3f", out, o + tra.F["mBBox"] + 16, *m.bbox_inf)
    for k in range(tra.MAX_FLYING):
        sup, inf = m.flying_bboxes[k]
        at = o + tra.F["mFlyingBBoxes"] + tra.SIZEOF_BBOX * k
        struct.pack_into(e + "3f", out, at, *sup)
        struct.pack_into(e + "3f", out, at + 16, *inf)

    struct.pack_into(e + "i", out, o + tra.F["mbBoundingHull"],
                     m.has_bounding_hull)
    h = o + tra.F["mBoundingHull"]
    struct.pack_into(e + "i", out, h + 768, m.hull_vertices)
    struct.pack_into(e + "i", out, h + 772, m.hull_edges)
    struct.pack_into(e + "i", out, h + 776, m.hull_planes)
    for j, p in enumerate(m.points):
        struct.pack_into("b", out, o + tra.OFF_POINTS + 2 * j, p.count)
        struct.pack_into("b", out, o + tra.OFF_POINTS + 2 * j + 1, p.offset)


def _emit_matrix(out, at, matrix, e):
    """Write a 4x3 transform back as an `RwMatrixTag`, or leave the slot alone.

    **`None` leaves the source bytes untouched rather than zeroing them.** An
    unused slot is already zero in the source, and a *runtime* field the codec
    read as None — `mMainMatrix`, `mFlyingCache` — has whatever the exporter
    left there. Writing zeros would be authoring, which is exactly what
    `REFUSALS` says this writer must not do for those two.
    """
    if matrix is None:
        return
    struct.pack_into(e + "3f", out, at, *matrix[0:3])
    struct.pack_into(e + "3f", out, at + 16, *matrix[3:6])
    struct.pack_into(e + "3f", out, at + 32, *matrix[6:9])
    struct.pack_into(e + "3f", out, at + 48, *matrix[9:12])


def set_field(lib, index, field, value):
    """Set one scalar or array field on one model. Refuses anything else.

    Mutates the model; call `emit()` to get bytes. Refusing by **name** rather
    than accepting a caller's offset is deliberate: an offset arriving from
    outside the codec would be a second source of truth for the layout.
    """
    _refuse_gen0(lib, field)
    if field not in EDITABLE_FIELDS:
        kind, why = REFUSALS.get(field, ("unknown", "no such field"))
        raise TrafficNotWritable(
            "%s is not writable (%s): %s" % (field, kind, why),
            offset=0, path="tra/%s" % field)
    m = _model(lib, index)
    _off, _fmt, count = EDITABLE_FIELDS[field]
    attr = _ATTR[field]
    if count == 1:
        setattr(m, attr, value)
    else:
        seq = list(value)
        if len(seq) != count:
            raise TrafficNotWritable(
                "%s takes %d values, got %d" % (field, count, len(seq)),
                offset=0, path="tra/%s" % field)
        setattr(m, attr, seq)
    return m


#: `EDITABLE_FIELDS` keys to the `TrafficModel` attribute the reader stored
#: them in. A separate table only because the two vocabularies differ; a test
#: asserts every editable field has one and that the attribute exists.
_ATTR = {
    "radius": "radius", "wheel_radii": "wheel_radii", "wheel_id": "wheel_id",
    "front_axle": "front_axle", "front_axle_offset": "front_axle_offset",
    "rear_axle": "rear_axle", "rear_axle_offset": "rear_axle_offset",
    "glass_opacity": "glass_opacity", "changes_colour": "changes_colour",
    "has_env_map": "has_env_map",
}


def set_matrix(lib, index, kind, slot, matrix, repair=True):
    """Move a flying piece or a wheel, and repair what that derives.

    `matrix` is a 4x3 transform in `model.mesh`'s layout, the shape
    `mesh.from_rw_basis` produces and `tra.TrafficModel.flying_placement`
    returns — so a caller round-trips what it read.

    **`repair` is on by default and that is the load-bearing part.** `mBBox` is
    derived from the LOD-0 geometry and, on revision 0x0008 and later, from the
    *transformed* flying pieces. Moving a piece without repairing the box
    produces a record whose own oracle refutes it — the same failure the first
    SDK-authored `.psw` had, where the geometry was right and the cached unit
    box still described the geometry that used to be there.
    """
    _refuse_gen0(lib, kind)
    if kind not in EDITABLE_MATRICES:
        kd, why = REFUSALS.get(kind, ("unknown", "no such matrix array"))
        raise TrafficNotWritable("%s is not writable (%s): %s"
                                 % (kind, kd, why), offset=0, path="tra/" + kind)
    _off, count = EDITABLE_MATRICES[kind]
    if not 0 <= slot < count:
        raise TrafficNotWritable(
            "%s slot %d is outside 0..%d" % (kind, slot, count - 1),
            offset=0, path="tra/" + kind)
    m = _model(lib, index)
    if kind == "flying_matrix":
        if slot >= m.num_flying_objects[0]:
            raise TrafficNotWritable(
                "%s has %d flying piece(s) at LOD 0, so slot %d is not a piece"
                % (m.short_name, m.num_flying_objects[0], slot),
                offset=0, path="tra/flying_matrix")
        m.flying_matrices[slot] = tuple(matrix)
    else:
        if slot >= m.num_wheels:
            raise TrafficNotWritable(
                "%s has %d wheel(s), so slot %d is not a wheel"
                % (m.short_name, m.num_wheels, slot),
                offset=0, path="tra/wheel_matrix")
        m.wheel_matrices[slot] = tuple(matrix)
        # `mWheelCache` is a byte-exact copy of `mWheelMatrices` in every
        # corpus record. It is runtime state that was dumped warm, so the
        # writer mirrors it rather than leaving the two disagreeing.
        m.wheel_cache[slot] = tuple(matrix)
    if repair and kind == "flying_matrix":
        repair_bbox(lib, m)
    return m


def repair_bbox(lib, model):
    """Recompute the declared bounding box from the geometry the file describes.

    Delegates to `tra.derived_bbox`, which owns the rule *and its revision
    boundary*: 0x0007 unions the LOD-0 body objects alone, 0x0008 and later
    union the body and the placed flying pieces. Restating that rule here would
    give one fact two owners and they would drift at the next revision.

    Returns `(sup, inf)` if it could recompute, else None — a model whose
    geometry does not decode keeps the box the file shipped, because replacing
    a real box with a box derived from nothing is worse than leaving it.

    The box is stored in the model for Generation 1 and later. For Generation 0
    it is only returned: that model holds no box, and `_emit_gen0` carries the
    file's own.
    """
    if lib.generation == 0:
        return _repair_gen0_bbox(lib, model)
    got = tra.derived_bbox(lib, model)
    if got is None:
        return None
    model.bbox_sup, model.bbox_inf = got
    return got


def _repair_gen0_bbox(lib, model):
    """The Generation 0 box, which is a *different* derivation, deliberately.

    Generation 1 unions render objects the record names. Generation 0 has no
    such list — its geometry is whatever its clump's atomics instanced — so
    the union is over the decoded scene, wheels included.

    The y floor used to be left alone, because every declared `inf.y` sits at
    about zero while the decoded geometry reached -0.3. That gap was this
    SDK's: the wheels were drawn at the vehicle's origin and not under it.
    With their frames applied they stand on the ground where the box does.
    """
    scene = tra.gen0_model_scene(lib, model)
    verts = [mesh_mod.transform_point(transform, v)
             for index, transform, _label in scene.placements()
             for v in scene.meshes[index].vertices]
    if not verts:
        return None
    at = tra.gen0_bbox_offset(model.index)
    if at is None or at + 24 > len(lib.blob):
        return None
    return (tuple(max(v[i] for v in verts) for i in range(3)),
            tuple(min(v[i] for v in verts) for i in range(3)))


def _model(lib, index):
    for m in lib.models:
        if m.index == index:
            return m
    raise TrafficNotWritable("no model at slot %d" % index, offset=0,
                             path="tra/model")


def verify(lib, out):
    """Check an emitted buffer before anybody keeps it.

    Three properties, each of which a wrong writer fails and a correct one
    cannot:

    1. the length is unchanged — this writer substitutes and never relayouts;
    2. every byte outside the header and the 26 records is identical to the
       source, which is the ownership claim `spans()` makes, tested;
    3. it re-parses, and its declared size still matches its own length.
    """
    problems = []
    if len(out) != len(lib.blob):
        problems.append("length changed: %d -> %d" % (len(lib.blob), len(out)))
        return problems
    # **The owned extent is per generation, because the two formats put their
    # records in different places.** Generation 1 owns `TrafficStreamStructure`
    # and nothing after it; Generation 0 owns its 292-byte header and the
    # bounding-box array that follows, and its clumps live in the body of the
    # file where this writer must not reach.
    owned = (tra.gen0_owned_extent(lib) if lib.generation == 0
             else tra.SIZEOF_HEADER)
    if out[owned:] != lib.blob[owned:]:
        problems.append(
            "bytes past the %d-byte region this writer owns moved; it owns the "
            "header and the records and nothing else" % owned)
    try:
        again = tra.TraCodec().parse(out)
    except Exception as exc:                            # noqa: BLE001
        problems.append("the emitted file does not re-parse: %s" % exc)
        return problems
    if lib.generation == 0:
        # Generation 0 declares no size, so the Generation 1 check does not
        # transfer. What it can check is that the family did not change --
        # a wrong write breaks `_gen0_base`, which is the structural test that
        # identified the file in the first place.
        if again.family != lib.family:
            problems.append("the emitted file no longer identifies as %s"
                            % lib.family)
        return problems
    if again.data_size != len(out):
        problems.append("munDataSize %d does not match the emitted length %d"
                        % (again.data_size, len(out)))
    return problems


def build(codec, lib, ctx=None):
    """`TraCodec.build()`'s implementation. Verifies before it returns."""
    out = emit(lib)
    problems = verify(lib, out)
    if problems:
        raise TrafficNotWritable("; ".join(problems), offset=0,
                                 path="tra/build")
    return out
