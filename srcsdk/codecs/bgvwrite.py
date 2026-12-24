r"""
srcsdk.codecs.bgvwrite — the substituting `.bgv` writer, both families.

    decode a .bgv -> re-encode -> the same bytes

**Scoped by measurement, not by family.** `bgvmodel` reads six version words
and this writes five of them, and each was added only once its whole corpus
decoded and re-encoded byte for byte — see `WRITABLE_VERSIONS` for the table.
A version is never admitted because the family it belongs to is already
written: 0x14 and 0x15 share a header layout and 0x14 still had to wait for its
slot base to be solved, because until then its records did not tile and there
was no oracle to admit it on.

The one version left out is left out for a stated reason rather than an
untested one: every 0x25 file is zlib-compressed, and byte-exactness there is a
claim about a compressor rather than about this format.

Why a substituting writer, and what that does and does not prove
----------------------------------------------------------------
This is `codecs/psswrite.py`'s shape and `codecs/trawrite.py`'s: the span
ledger run backward, every modeled field packed out of the model, every other
byte carried from the source. `bgvmodel.own_spans` interprets **4,190 of
466,944 bytes** of a Generation 3 file, so ~99.1% is carried — which sounds
like the identity test proves nothing, and it is worth being precise about what
it does prove.

**It proves the reader.** `emit()` does not return its input; it writes every
field the model holds back out of the model. A field the decoder mis-read comes
back different, so a wrong offset, a wrong width, a wrong byte order or a
wrong sign fails the corpus immediately. That is exactly the property
`codecs.sgd` and `codecs.trawrite` earn, and it is the whole of T406.

**It does not prove a writer.** Carrying every byte passes an identity test; a
`build()` that returned `container.source` would pass it too. What proves a
writer is **edit locality** — a semantic change that survives a re-parse and
touches only its own record — and that is T407, deliberately not here.

The two inverses that are not the obvious ones
-----------------------------------------------
Most fields pack straight back. Two do not, and both are places where the
reader made a decision the writer has to undo exactly:

* **A mesh's render pointers are stored absolute in the model and relative in
  the file.** `_read_mesh` computes `off + first`, and it stores **0** when
  `first` is 0, because 0 means *absent* rather than *at offset 0*. So the
  inverse is `(absolute - mesh.offset) if absolute else 0` and never a bare
  subtraction — which would turn "absent" into a large negative displacement.
* **`_matrix` returns `None` for a zero basis**, because a zero matrix is how
  both an unused slot and an unprimed runtime field look. `None` therefore
  writes **nothing at all**: the source bytes stay. Writing zeros instead
  would be authoring, and writing an identity would turn an unused slot into a
  part drawn at the origin.

And one thing the model does not hold: `RwMatrixTag` is 64 bytes of which the
model reads **48** — `right`, `up`, `at`, `pos` are `RwV3d`s each followed by a
padding word at +12, +28, +44 and +60. Those four words are carried, never
written, because `mesh.from_rw_basis` never saw them.

What is deliberately not written
---------------------------------
`REFUSALS` names it, with the reason and the kind, so the boundary is data
rather than prose. The large ones: `mpaTagPoints`, `mpcVDB`, and every
render-data block — the DMA chains this codec locates through
`model.ps2mesh` and no encoder writes back.

**`mHull` is the one region that grew a writer**, and it is worth saying why
that was allowed. Its `maPlaneData` is a *cache* of `maVertData` — each plane
is the plane through its own face's corners, with the sign taken from the
stored corner order on 7,798 of 7,798 faces — so the derivation is decided by
the file rather than chosen, and `set_hull_vertex` regenerates it. Only the
faces that use the moved vertex are rewritten, because a regenerated plane is
not bit-identical to Criterion's (median residual 1.18e-08) and recomputing an
untouched face would change bytes nobody asked to change.

Stdlib-only.
"""
import struct
import zlib

from ..bin.binio import BinaryError
from . import bgv, bgvmodel


class VehicleNotWritable(BinaryError):
    """A `.bgv` this writer refuses, carrying the reason."""


#: The versions this writer will emit, and each was measured before it was
#: added rather than inferred from the family it belongs to.
#:
#: **Widening this is a measurement, and here is the measurement.** Every file
#: of every version below decodes, re-encodes and compares byte for byte, with
#: nothing raised and nothing differing:
#:
#:     0x14  214/214      0x15  122/122      0x17  252/252
#:     0x1D  144/144      0x1F  413/413
#:
#: **Two of these were the wrong column, and the capability matrix says
#: which.** This table read 0x15 **110** and 0x17 **214**, and those are
#: exactly `bgvcensus --capability`'s **PROJECT** counts — files that yield
#: *geometry*, which only PS2 does — where every other figure here is the
#: EXPORT column, files this writer emits. The five still summed to 1,145
#: only because the total was taken from a different run. Corrected
#: 2026-08-14 to 122 and 252.
#:
#: The two columns answer different questions and are close enough to be
#: mistaken for each other on four of six versions: **quote the census, and
#: name which column.**
#:
#: 0x14 joined only once its slot base was solved (`bgvmodel.SLOT_BASE_RECORD`);
#: before that its records did not tile and `writable()` refused all 214 for the
#: right reason. 0x25 is **not** here and is refused by name: every one of its
#: 268 files is zlib-compressed, so re-emitting one byte-exactly would mean
#: reproducing the exporter's deflate settings, which is a different claim.
#:
#: Reach per version — the share of a file this writer packs from the model
#: rather than carrying — is 0.295% / 0.580% / 0.564% / 0.788% / 0.669%. The
#: identity test is a test of the **reader**, and the docstring above says why
#: that is worth having and what it does not prove.
WRITABLE_VERSIONS = (0x14, 0x15, 0x17, 0x1D, 0x1F)

#: Why each unwritten region is unwritten. Kinds are
#: `model.assetcapability`'s, so a reader meets one vocabulary.
STRUCTURAL, DERIVED, UNREAD, RUNTIME_ONLY = (
    "structural", "derived", "unread", "runtime-only")

REFUSALS = {
    "mxLoadedState": (RUNTIME_ONLY,
                      "the engine sets it when the vehicle is resident; the "
                      "decoder does not read it and the file's value is "
                      "carried"),
    # **The hull is partly writable now, and the boundary is per member.**
    # This entry has been wrong twice: first "832 bytes located and not
    # modeled", which stopped being true when `bgvmodel.hull_of` read every
    # field; then "maPlaneData is a cache and no encoder regenerates it", which
    # stopped being true when one did. `set_hull_vertex` moves a vertex and
    # regenerates the planes of exactly the faces that use it — the derivation
    # is decided by the file (see `bgvmodel.HULL_DERIVED`), so nothing is
    # chosen. What is still refused is below, per member.
    "mHull.maPlaneVertData": (
        STRUCTURAL,
        "the hull's topology. Which corners a face has is what a hull "
        "generator chooses, not what an editor sets, and changing it would "
        "invalidate maEdgeData and every plane at once"),
    "mHull.counts": (
        STRUCTURAL,
        "mu8NumVerts, mu8NumPlanes and mu8NumEdges size four inline arrays; "
        "growing one would relayout a fixed-size record"),
    "mHull.maVertWeightData": (
        UNREAD,
        "the two bone weights per hull vertex are authored -- they sum to a "
        "floor of 0.970001 rather than to 1.0 -- and nothing in this project "
        "measures what changing one does to the physics, so a value here "
        "would author a state no file demonstrates and no test could check"),
    "mHull.mxFlags": (
        UNREAD, "2 on 557 of 557 files, and nothing names what the bit means"),
    "mpaTagPoints": (UNREAD,
                     "the 18 tag-point *counts* are read and the pointer array "
                     "at +8452 is not, so the points themselves are carried"),
    "mpcVDB": (UNREAD,
               "mnVDBSize is read and the pointer beside it is not"),
    "render data": (UNREAD,
                    "a mesh's DMA chains decode to geometry through "
                    "model.ps2mesh and no encoder writes them back"),
    "matrix padding": (UNREAD,
                       "an RwMatrixTag is 64 bytes and the model holds 48 of "
                       "them; the four padding words are carried"),
    "a zero-basis matrix": (UNREAD,
                            "`bgvmodel._matrix` returns None for a zero "
                            "basis, because that is how an unused slot and an "
                            "unprimed runtime field both look; None writes "
                            "nothing, so all 64 bytes are carried"),
    "SRCBBox interior": (UNREAD,
                         "an SRCBBox is 32 bytes -- sup at +0, inf at +16 -- "
                         "and the two words between and after them are not "
                         "read, so 8 bytes of every box are carried"),
    "object +2..+3": (UNREAD,
                      "two bytes of CB4VehicleObject after the mesh count and "
                      "the glass index are not read"),
    "mesh +15": (UNREAD,
                 "the sixteenth byte of CB4VehicleMesh is not read"),
    "header size": (DERIVED,
                    "mapLODData[0] *is* the header size; it is written as the "
                    "LOD table entry it is, never as a second field"),
}


#: The authoring surface: what a caller may change, and where it lives.
#:
#: **One field, on purpose.** T407 asks for one well-understood writable field
#: demonstrated completely, rather than a surface nobody has exercised. The
#: table exists so the second is a row and not a redesign, and every other
#: field is a `REFUSALS` entry with a reason rather than an omission.
#:
#: `mu8TextureIndex` was chosen over the other candidates for three reasons:
#:
#: * it is **authored, not derived** — nothing in this SDK computes it, unlike
#:   `mBBox` and `mrObjectRadius`, which follow the geometry and would need
#:   regenerating after a vertex edit (the failure the first SDK-authored
#:   `.psw` had with its unit cache);
#: * it is **one byte**, so byte locality is an exact number rather than a
#:   float's worth of bits;
#: * it **selects** rather than measures, so the semantic change after a
#:   re-decode is unambiguous: this mesh now draws with a different texture.
#:
#: Measured over the whole v0x1F corpus — 413 files, 31,927 meshes — which is
#: what makes "well-understood" a statement rather than a hope:
#:
#:     mu8TextureIndex   3 distinct   {0: 25057, 1: 1383, 2: 5487}
#:     mu8Shininess      1 distinct   {0: 31927}
#:     alpha             2 distinct   {68: 3430, 100: 28497}
#:
#: `mu8Shininess` is **constant zero on every mesh in the corpus**, so it was
#: rejected as the first mutation: nothing in the shipped data exercises it, and
#: changing it would author a state no file demonstrates.
#:
#: **AMENDED 2026-09-03, and the amendment is about the CONSUMER rather than
#: the count.** This paragraph used to end *"That is a fact about the corpus
#: worth keeping, not a defect"*, which reads as though a non-zero byte here
#: would make a mesh shinier and Criterion simply never wrote one. It would
#: not. The shininess the renderer uses is a **per-frame, per-vehicle float**:
#: `CB4RaceCar::GetCurrentLOD(CGtV3d, float *lpOutputShininess)` produces it
#: from a distance fade, `CB4VehicleRenderer::RenderVehicle` takes it as the
#: argument named `lrHowShiny`, and `BeginRenderingSingleVehicle` scales it by
#: `lrShininessScale` (Revenge and Dominator PS2 `.mdebug` stabs, with the
#: identical signatures in the Xbox 360 PDB). The per-vehicle scale comes from
#: a ValueDB group -- `Material Properties` {`Reflectivity`, `Glossiness`,
#: `Specularity`, `GlossinessGlass`, `SpecularityGlass`}, read from
#: `../export/ValueDB/VehicleMaterial/<name>.cfg` -- and not from this record.
#: The per-mesh VU routine that classifies a mesh as `isShiny` reads
#: `mx16MeshFlags`, `mu8TextureIndex`, `mu8Alpha1` and `mu8CurrentOpacity`,
#: and **never reads +14**.
#:
#: So 0 on 31,927 of 31,927 is not a corpus that happened never to vary the
#: field. It is **a field whose consumer never sees it vary**, and the
#: distinction matters to anyone deciding what to write next: a writer for
#: `mu8Shininess` would be authoring a byte nothing has been shown to read,
#: while the parameter that does reach the renderer is not in this file at
#: all. `tools.carauthor.DOMAINS["material_properties"]` is where that gap is
#: reported to a user.
#:
#: `(attribute, struct format, offset within CB4VehicleMesh, bounds)`.
#:
#: **The bound is the engine's register count, not the byte's range.** The
#: field is one byte and could hold 255; `CB4VehicleRenderer.mauTex0Registers`
#: has `eVTI_Num` entries and a mesh naming anything else is not selecting a
#: texture. An earlier version of this table said `(0, 255)`, so `set_mesh_field`
#: accepted a value `emit()` then refused through the five-slot gate — an
#: enabled operation that fails at apply time, which is the exact defect
#: *enabled implies appliable* exists to prevent. Caught by the gate refusing a
#: mutation test that had been authoring register 7 since it was written.
EDITABLE_MESH_FIELDS = {
    "texture_index": ("texture_index", "B", 11, (0, bgv.VTI_NUM - 1)),
}


#: How far a regenerated plane may differ from the stored one on a face nobody
#: touched, before the writer treats the derivation as unproven for this file.
#:
#: **Measured, not chosen**: over all 7,798 faces of the writable Generation 3
#: corpus the residual between `bgvmodel.face_plane` and `maPlaneData` is a
#: median of 1.18e-08 and a **worst of 0.0118**. The bound is that worst case
#: rounded up, so it is the corpus's own number rather than a tolerance picked
#: to pass — and a file whose planes are not this derivation refuses rather
#: than being silently rewritten under it.
HULL_PLANE_TOLERANCE = 0.02


def set_hull_vertex(container, index, position):
    """Move one vertex of `mHull`, regenerating what that makes stale.

    **This is the only place a derived collision field is written**, and it is
    written rather than preserved because `maPlaneData` is a cache of
    `maVertData`: each plane is the plane through its own face's corners, and
    the sign comes from the stored corner order on 7,798 of 7,798 faces (see
    `bgvmodel.HULL_DERIVED`). Preserving a stale plane would leave a hull whose
    own faces no longer bound its own points — the failure the first
    SDK-authored `.psw` had with its unit cache, where *regenerate a cache or it
    lies* was learned.

    **Only the faces that use this vertex are rewritten.** A regenerated plane
    is not bit-identical to Criterion's — median residual 1.18e-08 — so
    recomputing an untouched face would change bytes nobody asked to change and
    break the identity property this writer rests on. An unedited file
    recomputes nothing at all.

    Refused, each with its reason rather than a silent no-op:

    * a file whose stored planes are **not** this derivation to
      `HULL_PLANE_TOLERANCE`. Rewriting under a derivation the file does not
      use would corrupt every face this edit touches, and the corpus says no
      such file exists — so this is a guard against a build outside it;
    * a hull the model does not state (`mbHullExists` false, or Generation 2,
      which has no `mHull` this SDK has located);
    * an index outside `mu8NumVerts`, and a non-finite coordinate.

    Mutates the payload in place and returns `(faces rewritten, edges)`. Call
    `emit()` for bytes.
    """
    import math

    ok, why = writable(container)
    if not ok:
        raise VehicleNotWritable(why, offset=0, path="bgv/hull")
    model = bgv.VehicleContainerCodec().model_of(container)
    # **Editable, not merely present.** Burnout 3's `CB3ConvexHull` has been
    # decoded since 2026-08-29 and is still not something this writer may
    # move a vertex of: its 12-byte-per-vertex array at +1272 is unresolved
    # and the engine reads it verbatim, so a moved vertex leaves a field
    # nobody can recompute describing a shape that has changed.
    hull = bgvmodel.editable_hull_of(model)
    if hull is None:
        raise VehicleNotWritable(
            "this vehicle has no hull this writer may edit: %s"
            % ("mbHullExists is %r" % model.hull_exists
               if model.family == bgvmodel.GEN3
               else "its CB3ConvexHull is decoded and READ-ONLY -- the "
                    "12-byte-per-vertex array at +1272 is unresolved and the "
                    "engine reads it, so moving a vertex would leave it "
                    "describing a shape that had changed. Choose a whole hull "
                    "with model.vehiclehull instead"),
            offset=0, path="bgv/hull")
    if not isinstance(index, int) or not 0 <= index < len(hull.vertices):
        raise VehicleNotWritable(
            "hull vertex %r is outside mu8NumVerts (%d)"
            % (index, len(hull.vertices)), offset=0, path="bgv/hull")
    position = tuple(float(v) for v in position)
    if len(position) != 3 or not all(math.isfinite(v) for v in position):
        raise VehicleNotWritable(
            "a hull vertex is three finite floats, got %r" % (position,),
            offset=0, path="bgv/hull")

    e = model.endian
    base = bgvmodel.GEN3_HULL
    # **Check the derivation before trusting it.** Every stored plane must be
    # the one `face_plane` computes, or this file does not use the convention
    # the regeneration below assumes.
    for k, face in enumerate(hull.faces):
        want = bgvmodel.face_plane(hull.vertices, face)
        if want is None:
            continue
        got = struct.unpack_from(e + "4f", container.payload,
                                 base + bgvmodel.HULL_PLANES + 16 * k)
        if max(abs(a - b) for a, b in zip(got, want)) > HULL_PLANE_TOLERANCE:
            raise VehicleNotWritable(
                "face %d's stored plane is not the plane through its own "
                "corners (worst %.6f against a measured bound of %.2f), so "
                "this file does not use the derivation a vertex edit would "
                "regenerate under"
                % (k, max(abs(a - b) for a, b in zip(got, want)),
                   HULL_PLANE_TOLERANCE),
                offset=base + bgvmodel.HULL_PLANES + 16 * k, path="bgv/hull")

    out = bytearray(container.payload)
    struct.pack_into(e + "3f", out, base + bgvmodel.HULL_VERTS + 16 * index,
                     *position)
    moved = list(hull.vertices)
    moved[index] = position
    rewritten = []
    for k, face in enumerate(hull.faces):
        if index not in face:
            continue
        plane = bgvmodel.face_plane(moved, face)
        if plane is None:
            raise VehicleNotWritable(
                "moving vertex %d makes face %d degenerate, so it has no "
                "plane" % (index, k),
                offset=base + bgvmodel.HULL_PLANES + 16 * k, path="bgv/hull")
        struct.pack_into(e + "4f", out,
                         base + bgvmodel.HULL_PLANES + 16 * k, *plane)
        rewritten.append(k)
    # `maEdgeData` is derived from the *faces*, which a vertex move does not
    # change — so it is verified rather than rewritten. Writing it would be
    # touching bytes nobody asked to touch.
    container.payload = bytes(out)
    # **The cached model has to go, or the next reader gets the old hull.**
    # `codecs.bgv` memoises `model_of` on the container, and `emit()` packs
    # from that model — so a stale cache would write the pre-edit header back
    # over the payload this function just changed. The one place the payload is
    # mutated is the one place that has to say so.
    container._model = None
    return rewritten, bgvmodel.hull_edges(hull.faces)


def set_mesh_field(container, mesh, field, value):
    """Change one field of one `CB4VehicleMesh`. Refuses anything else.

    Mutates the model; call `emit()` for bytes. `mesh` is a `VehicleMesh` this
    codec produced, so its offset came from the decoder rather than from a
    caller — an offset arriving from outside would be a second source of truth
    for the layout, which is the rule `codecs.bgd.write_record` established.
    """
    ok, why = writable(container)
    if not ok:
        raise VehicleNotWritable(why, offset=0, path="bgv/edit")
    if field not in EDITABLE_MESH_FIELDS:
        kind, reason = REFUSALS.get(field, (
            "unknown", "no such editable field; the surface is %s"
            % ", ".join(sorted(EDITABLE_MESH_FIELDS))))
        raise VehicleNotWritable("%s is not writable (%s): %s"
                                 % (field, kind, reason),
                                 offset=0, path="bgv/%s" % field)
    attr, _fmt, _at, (lo, hi) = EDITABLE_MESH_FIELDS[field]
    if not isinstance(value, int) or not lo <= value <= hi:
        raise VehicleNotWritable(
            "%s takes an integer in %d..%d, got %r" % (field, lo, hi, value),
            offset=0, path="bgv/%s" % field)
    model = bgv.VehicleContainerCodec().model_of(container)
    if not any(m is mesh for _lod, obj in model.objects() for m in obj.meshes):
        raise VehicleNotWritable(
            "that mesh does not belong to this container's model",
            offset=0, path="bgv/edit")
    setattr(mesh, attr, value)
    return mesh


def writable(container):
    """`(ok, reason)` — may this container be written at all?

    Every refusal names what would have to change, because a refusal a caller
    cannot act on is indistinguishable from a defect.
    """
    if container.version not in WRITABLE_VERSIONS:
        return False, (
            "version 0x%02X is not one this writer emits. It writes %s -- each "
            "one measured byte-exact over its whole corpus before it was "
            "added, which is the only evidence that licenses emitting a "
            "version at all"
            % (container.version,
               ", ".join("0x%02X" % v for v in WRITABLE_VERSIONS)))
    if container.compressed:
        return False, (
            "this file is zlib-compressed, and re-deflating would have to "
            "reproduce the exporter's compressor settings to be byte-exact; "
            "no corpus file of a writable version is compressed")
    model = bgv.VehicleContainerCodec().model_of(container)
    if model is None:
        return False, ("the payload does not decode as CB4VehicleData, so "
                       "nothing can be written back")
    if model.render_encoding != "ps2-dma":
        platform = bgvmodel.payload_platform(model)
        return False, ("native writing is not implemented for %s (%s) render records; "
                       "semantic decode does not authorize the PS2 writer"
                       % (platform.label, model.render_encoding))
    if model.family is None:
        return False, ("version 0x%02X belongs to no known header family, so "
                       "there is no layout to pack fields back into"
                       % container.version)
    if model.objects_refused:
        # **No prefix.** This read "this file's object records do not tile: "
        # in front of a sentence that already opens "the object records do not
        # tile at 12 + 16 * meshes on 4 of 4 LODs", so the reason said it
        # twice and still named no platform. `bgvmodel` now owns the whole
        # sentence, platform included, and the five other consumers of
        # `objects_refused` inherit the same words. `test_bgvwrite` pins the
        # substring "tile" over 732 refused v0x1F files -- MEASURED
        # 2026-09-12, every one of them refused by the tiling branch, which is
        # where that word now comes from.
        return False, model.objects_refused
    if not model.populated_lods:
        return False, ("no LOD block yields a CB4VehicleObject, so there is "
                       "no object chain to write back")
    high = _meshes_above_vti_num(model)
    if high:
        at, index = high[0]
        return False, (
            "%d mesh(es) name a texture register at or above eVTI_Num (%d) -- "
            "the first is index %d at payload offset %d. "
            "CB4VehicleRenderer.mauTex0Registers has exactly %d entries, so "
            "this payload is not addressing it and is not CB4VehicleMesh; "
            "writing it back would preserve a reading that is already wrong"
            % (len(high), bgv.VTI_NUM, index, at, bgv.VTI_NUM))
    return True, ""


def _meshes_above_vti_num(model):
    """`[(offset, index)]` for every mesh naming a register the engine lacks.

    **The bound is declared, not observed** — `EB4VehicleMeshTextureIndex`
    terminates in `eVTI_Num`, so this is the enum's own count and not a
    threshold chosen to fit the corpus. It is the cheapest structural falsifier
    the format offers: on a correctly-based read `mu8TextureIndex` takes three
    values, and on a wrong one it takes whatever byte happens to sit there.
    """
    return [(mesh.offset, mesh.texture_index)
            for _lod, obj in model.objects() for mesh in obj.meshes
            if mesh.texture_index >= bgv.VTI_NUM]


def emit(container):
    """The payload with every modeled field packed back out of the model.

    **Not the source returned unchanged.** Every field `bgvmodel.parse` read is
    written here from the parsed model, which is what makes the corpus identity
    test a test of the reader.
    """
    ok, why = writable(container)
    if not ok:
        raise VehicleNotWritable(why, offset=0, path="bgv/build")
    model = bgv.VehicleContainerCodec().model_of(container)
    out = bytearray(container.payload)
    e = model.endian

    struct.pack_into(e + "I", out, 0, model.version)
    if model.family == bgvmodel.GEN3:
        _pack_header_gen3(out, model, e)
    else:
        _pack_header_gen2(out, model, e)

    # Shared by both families: `mapLODData` at +76 and the four object pointers
    # at +96 sit at the same offsets in each. `mapLODData[0]` is also the header
    # size, and it is written *here* rather than from `header_size` — one
    # datum, one writer.
    for i, value in enumerate(model.lod_offsets):
        struct.pack_into(e + "I", out, bgvmodel.OFF_LOD_TABLE + 4 * i, value)
    for i, value in enumerate(model.object_pointers):
        struct.pack_into(e + "I", out,
                         bgvmodel.OFF_OBJECT_POINTERS + 4 * i, value)

    for lod in model.populated_lods:
        _pack_lod(out, model, lod, e)
    return bytes(out)


def _pack_header_gen3(out, model, e):
    """`CB4VehicleData` as the Revenge/Dominator `.mdebug` declare it."""
    F = bgvmodel._HEADER_GEN3
    struct.pack_into("b", out, F["mn8NumBodyParts"], model.num_body_parts)
    struct.pack_into("b", out, F["mn8NumWheels"], model.num_wheels)
    struct.pack_into("b", out, F["mn8MinLOD"], model.min_lod)
    struct.pack_into("b", out, F["mn8MaxLOD"], model.max_lod)
    _pack_common_scalars(out, model, e, F)

    for k, matrix in enumerate(model.wheel_matrices):
        _pack_matrix(out, F["maWheelMatrices"] + 64 * k, matrix, e)
    for k, matrix in enumerate(model.body_part_matrices):
        _pack_matrix(out, F["maBodyPartMatrices"] + 64 * k, matrix, e)

    if model.bbox_sup is not None:
        _pack_bbox(out, F["mBBox"], model.bbox_sup, model.bbox_inf, e)
    for k, (sup, inf) in enumerate(model.body_part_bboxes):
        _pack_bbox(out, F["maBodyPartBBoxes"] + 32 * k, sup, inf, e)

    if model.hull_exists is not None:
        struct.pack_into(e + "i", out, F["mbHullExists"], model.hull_exists)
    if model.tag_point_counts:
        struct.pack_into("18B", out, F["mauTagPointCounts"],
                         *model.tag_point_counts)
    if model.vdb_size is not None:
        struct.pack_into(e + "I", out, F["mnVDBSize"], model.vdb_size)


def _pack_header_gen2(out, model, e):
    """The Generation 2 header — four differences, and nothing after +44.

    **This is not Generation 3 with fields omitted.** Generation 2 declares a
    file size where Generation 3 packs its counts, pushes the counts to +12,
    keeps `mnMaxLOD` as its own 32-bit word at +16 rather than a byte at +11,
    and holds four wheel scales where Generation 3 holds six.

    **It does hold both placement arrays**, and this docstring used to say the
    opposite — *"the matrices, the boxes, the hull, the tag points, the VDB --
    is simply not in this layout"*. The boxes, the hull, the tag points and the
    VDB are still absent; `maWheelMatrices` is at +2944 and
    `maBodyPartMatrices` at +3328, measured 2026-08-14, and both are written
    here. The claim was true of what this module had read, which is not the
    same as true of the format.
    """
    F = bgvmodel._HEADER_GEN2
    if model.data_size is not None:
        struct.pack_into(e + "I", out, F["munDataSize"], model.data_size)
    struct.pack_into("b", out, F["mn8NumBodyParts"], model.num_body_parts)
    struct.pack_into("b", out, F["mn8NumWheels"], model.num_wheels)
    struct.pack_into("b", out, F["mn8MinLOD"], model.min_lod)
    struct.pack_into(e + "I", out, F["mnMaxLOD"], model.max_lod)
    _pack_common_scalars(out, model, e, F)
    # **Added the moment the reader gained the field.** A field the reader
    # reads and the writer carries is a field an edit cannot reach: it would
    # survive an identity test untouched and silently discard a moved wheel.
    # Generation 2's parts are part-local exactly as Generation 3's are — an
    # earlier version of this comment said they were in car space, which their
    # *centers* suggest and their matrices refute.
    for k, matrix in enumerate(model.wheel_matrices):
        _pack_matrix(out, F["maWheelMatrices"] + 64 * k, matrix, e)
    for k, matrix in enumerate(model.body_part_matrices):
        _pack_matrix(out, F["maBodyPartMatrices"] + 64 * k, matrix, e)


def _pack_common_scalars(out, model, e, F):
    """The radii and the two scale arrays — same members, different offsets.

    The arrays are written from the model's own lengths rather than from the
    family's declared count, so a Generation 2 file writes its four wheel
    scales and a Generation 3 one its six without either number appearing here.
    """
    struct.pack_into(e + "f", out, F["mrObjectRadius"], model.object_radius)
    struct.pack_into(e + "f", out, F["mrWheelRadius"], model.wheel_radius)
    for i, value in enumerate(model.wheel_scales):
        struct.pack_into(e + "f", out, F["marWheelScales"] + 4 * i, value)
    for i, value in enumerate(model.body_part_radii):
        struct.pack_into(e + "f", out, F["marBodyPartRadii"] + 4 * i, value)


def _pack_matrix(out, at, matrix, e):
    """A 4x3 transform back into an `RwMatrixTag`, or leave the slot alone.

    `None` writes **nothing**: `bgvmodel._matrix` returns it for a zero basis,
    which is how an unused slot and an unprimed runtime field both look, and
    zeroing or identity-ing it would be authoring rather than preserving.

    The four padding words at +12, +28, +44 and +60 are never touched — the
    model never read them.
    """
    if matrix is None:
        return
    struct.pack_into(e + "3f", out, at, *matrix[0:3])
    struct.pack_into(e + "3f", out, at + 16, *matrix[3:6])
    struct.pack_into(e + "3f", out, at + 32, *matrix[6:9])
    struct.pack_into(e + "3f", out, at + 48, *matrix[9:12])


def _pack_bbox(out, at, sup, inf, e):
    """`SRCBBox` — sup at +0, inf at +16, and the two words between carried."""
    if sup is None or inf is None:
        return
    struct.pack_into(e + "3f", out, at, *sup)
    struct.pack_into(e + "3f", out, at + 16, *inf)


def _pack_lod(out, model, lod, e):
    """One `CB4VehicleLODDataBase`'s twelve object slots and their records.

    **The slots are written from `lod.slots`, not re-derived from the objects.**
    Both would reproduce a healthy file, and they differ on an unhealthy one:
    a slot the reader rejected — out of range, an implausible mesh count --
    has no object, so deriving `offset - lod.offset` would silently write a
    zero and *repair* the file. Preservation is not repair, and a writer that
    quietly fixed its input would make the identity test unable to see the
    difference.

    This is also the field the earlier version of this writer carried, which is
    how 192 bytes of pointers came to be claimed `INTERPRETED` by the span
    ledger with nothing able to reproduce them.
    """
    for i, word in enumerate(lod.slots[:bgvmodel.lod_object_slots(model.family)]):
        struct.pack_into(e + "I", out, lod.offset + 4 * i, word)
    for obj in lod.objects():
        _pack_object(out, obj, e)


def _pack_object(out, obj, e):
    at = obj.offset
    struct.pack_into("b", out, at, obj.num_meshes)
    struct.pack_into("b", out, at + 1, obj.glass_mesh_index)
    struct.pack_into(e + "I", out, at + 8, obj.normal_shift_raw)
    # `+4` is the meshes' relative offset. The model holds each mesh's absolute
    # offset instead, so the word is recovered from the first mesh rather than
    # carried — which is what makes a mis-read mesh base fail identity.
    if obj.meshes:
        struct.pack_into(e + "I", out, at + 4, obj.meshes[0].offset - at)
    for mesh in obj.meshes:
        _pack_mesh(out, mesh, e)


def _pack_mesh(out, mesh, e):
    at = mesh.offset
    # **Absolute in the model, relative in the file, and 0 means absent.**
    # A bare `mesh.render_first - at` would write a large negative displacement
    # for an absent block, because the reader stores 0 rather than `at`.
    struct.pack_into(e + "I", out, at,
                     (mesh.render_first - at) if mesh.render_first else 0)
    struct.pack_into(e + "I", out, at + 4,
                     (mesh.render_rest - at) if mesh.render_rest else 0)
    struct.pack_into(e + "H", out, at + 8, mesh.flags)
    struct.pack_into("5B", out, at + 10, mesh.alpha, mesh.texture_index,
                     mesh.source_opacity, mesh.current_opacity, mesh.shininess)


def verify(container, out):
    """Check an emitted payload before anybody keeps it.

    Three properties a wrong writer fails and a correct one cannot: the length
    is unchanged (this writer substitutes and never relayouts); it re-parses;
    and the re-parsed model declares the same version and the same header size,
    so the file still identifies as what it was.
    """
    problems = []
    if len(out) != len(container.payload):
        problems.append("length changed: %d -> %d"
                        % (len(container.payload), len(out)))
        return problems
    try:
        again = bgvmodel.parse(out, container.endian_of()
                               if hasattr(container, "endian_of")
                               else (">" if container.big_endian else "<"))
    except Exception as exc:                                # noqa: BLE001
        problems.append("the emitted payload does not re-parse: %s" % exc)
        return problems
    if again.version != container.version:
        problems.append("version changed: 0x%02X -> 0x%02X"
                        % (container.version, again.version))
    model = bgv.VehicleContainerCodec().model_of(container)
    if again.header_size != model.header_size:
        problems.append("mapLODData[0] changed: %d -> %d"
                        % (model.header_size, again.header_size))
    if len(again.populated_lods) != len(model.populated_lods):
        problems.append("LOD count changed: %d -> %d"
                        % (len(model.populated_lods),
                           len(again.populated_lods)))
    return problems


def build(codec, container, ctx=None):
    """`VehicleContainerCodec.build()`'s implementation.

    Returns the **file**, not the payload: a compressed version would have to
    re-deflate here, and `writable()` refuses those rather than guessing a
    compressor's settings.
    """
    out = emit(container)
    problems = verify(container, out)
    if problems:
        raise VehicleNotWritable("; ".join(problems), offset=0,
                                 path="bgv/build")
    if container.compressed:                                # pragma: no cover
        raise VehicleNotWritable(
            "a compressed .bgv cannot be re-emitted byte-exactly without the "
            "exporter's deflate settings", offset=0, path="bgv/zlib")
    return out
