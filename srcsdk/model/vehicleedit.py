r"""
srcsdk.model.vehicleedit — the join between an edited vehicle bundle and the
Generation 2/3 vehicle writer.

    .bgv -> bgvmodel.parse -> record_of -> bundle -> Blender
                                                       |
    .bgv ← bgvwrite.emit ← apply <----- record <------'

**This is the connection the Generation 2/3 vehicle path was missing**, and it
is the same shape as `model.worldedit`: a map, not an encoder. `codecs.bgvwrite`
has re-emitted a `.bgv` byte for byte since T406 — 1,145 of 1,145 supported
files, measured again 2026-08-14 — and nothing could state what a vehicle *is*
in a form that survived leaving the SDK. `tools.assetexport` projected a picture
and six scalars; a `.bgv` cannot be rebuilt from a picture.

The measurement that motivated this module
------------------------------------------
`bgvwrite.emit` packs between 29 and 1,076 **scalars** back into a payload,
depending on version and object count. The bundle carried **two** of them
(`object_radius`, `wheel_radius`) — and carried both rounded to four decimal
places, so even those two could not reproduce their own bytes. Everything that
names the vehicle's structure — the LOD table, the twelve slot words of each
`CB4VehicleLODDataBase`, every object's mesh count, glass index and normal
shift, every mesh's two render pointers and six inline fields, the wheel and
body-part matrices, both bounding boxes, the tag-point counts — reached the
bundle **in no form at all**. Sample of one file per version word:

    v0x14   29 scalars packed, 2 carried      v0x1D  248 packed, 2 carried
    v0x15   29 scalars packed, 2 carried      v0x1F 1076 packed, 2 carried
    v0x17   29 scalars packed, 2 carried      v0x25  260 packed, 2 carried

The GLB does carry the geometry, and its identity travels only in a glTF mesh
**name** (`lod0/wheel[1]/mesh3`). `blender.sceneread`'s first rule is that
identity is a tag and never a name, for the reason it states — renaming things
is what people do in a 3D editor — so the picture could not be written back
either, and a `.bgv` bundle was a read-only projection wearing an editor.

What a record is, and why it holds everything
---------------------------------------------
`record_of()` returns **the complete writable surface**: every scalar
`bgvwrite.emit` packs, addressed by the identity of the record that holds it,
plus the source fingerprint. Not a summary and not a diff.

That is deliberate and it is what makes the identity test mean something.
`apply()` requires every field to be present and raises on a missing one, so a
record that dropped `lod.slots` fails loudly on the first file rather than
passing an identity test that the *source payload* was quietly satisfying. The
failure this design exists to prevent is the one the brief names: a writer that
re-emits an untouched source proves nothing, and neither does a representation
that survives a round trip by not being consulted.

Three classes of field, and only the first may be authored
-----------------------------------------------------------
`PROJECTION` is the whole contract, keyed by the record's own JSON path, using
`model.trackedit`'s vocabulary rather than a second one — `spans.EDITABLE`,
`spans.DERIVED`, `spans.IMMUTABLE` already mean exactly the three things this
needs, and inventing `authorable`/`structural`/`companion` beside them would be
a third spelling of a distinction the project has already settled.

* **EDITABLE** — `apply` writes it onto the model. Two entries today, each
  admitted on a corpus measurement rather than because it decodes:

  - `mesh.texture_index`, T407's field. Measured over the whole writable corpus
    -- 1,145 files, 77,470 meshes -- it takes **3 distinct values** (0, 1, 2)
    and is bounded by `bgv.VTI_NUM`. It *selects* rather than measures, so a
    change is unambiguous after a re-decode.
  - `header.wheel_matrices[k]` and `header.body_part_matrices[k]`, the placement
    arrays. Admitted because the corpus says they are authored placements and
    not runtime scratch: on a retail Revenge car the four populated wheel slots
    sit at a symmetric track (+/-0.811) and a real wheelbase (+1.313 / -1.343),
    the two positive-x slots carry a 180-degree yaw about the up axis, and **the
    number of populated
    slots equals the header's own `mn8NumWheels`** — 4 of 6 — with the same
    agreement between `body_part_matrices` and `mn8NumBodyParts` (7 of 8). Two
    independent structural agreements is what licenses calling an array a
    placement.

    *2026-09-03, superseded wording kept: this read "the two right-hand slots
    carry mirrored bases". Neither half was right. The bases are a rotation,
    not a reflection — the yaw negates `right` AND `at`, and 0 of 9,900
    Generation 3 corpus corners carry a negative determinant — and the slots
    that carry it are the POSITIVE-x ones, which `vehicleauthoring.
    LEFT_IS_POSITIVE_X` makes the car's LEFT. Nothing about the admission
    changes: a rotation is as much an authored placement as a reflection would
    have been. See `knowledge.vehicleauthoring.WHEEL_BASIS_OPPOSITE_SIDE`.*

* **DERIVED** — refused, and the table names what it derives from. The radii
  and both bounding boxes follow the geometry, and **no encoder writes vehicle
  geometry**, so a hand-set radius would describe a shape the file does not
  contain. This is the failure the first SDK-authored `.psw` had with its unit
  cache, and it is cheaper to refuse than to detect.

* **IMMUTABLE** — refused. Either it names the layout (an offset, a slot word,
  a mesh count) and changing it would move every byte after it, or it describes
  a region nobody models (`mHull`, `mpaTagPoints`, `mpcVDB`), or nothing in this
  SDK knows what it means.

Two fields worth their own sentence, because "it decodes" nearly admitted them
------------------------------------------------------------------------------
**`mesh.shininess` is 0 on every mesh of every writable version** — 77,470 of
77,470, not the 31,927 of one version T407 measured. Nothing in the shipped
data exercises it, so authoring it would author a state no file demonstrates.
Refused, and the number is why.

**`mesh.current_opacity` is a runtime mirror of `mesh.source_opacity`.** They
are equal on 77,330 of 77,470 meshes; the 140 that differ are all on 0x15 and
0x17, across 50 of 1,145 files. A caller setting one without the other would
author a divergence 99.8% of the corpus does not have, and a caller setting both
would be guessing which the engine reads. Refused, with the count.

`mesh.flags` decodes, is written, and **no bit of it is named anywhere in this
SDK**. Bits 0..9 occur on every version and bits 10..11 only on 0x15/0x17.
Copying it is not understanding it, so it is `IMMUTABLE` with that reason
rather than `EDITABLE` because the writer happens to pack it.

Stdlib-only apart from the SDK. No I/O: callers pass a parsed container and a
loaded record.
"""
import collections
import hashlib
import struct

from ..core import spans
from . import trackedit

#: Bumped when the record's shape changes in a way an older `apply` would
#: misread. `apply` refuses a record it does not recognize rather than reading
#: an unknown layout, which is the same rule `codecs.bgv` applies to a version
#: word it has never measured.
#: **2 since 2026-08-14**, when the Generation 2 placement arrays were located
#: (`bgvmodel._HEADER_GEN2`) and the record gained them. A version 1 record of a
#: Generation 2 car states no `wheel_matrices`, so this `apply` would raise
#: `VehicleRecordIncomplete` on it — true, and a worse sentence than "this
#: record's shape is one I do not write".
#:
#: **3 since 2026-08-15**, when `CB4VehicleLODDataBase`'s array boundary turned
#: out to move between the generations: Generation 2 divides its eleven object
#: words 6 + 5 and Generation 3 divides them 8 + 3. A version 2 record of a
#: Generation 2 car therefore calls two of its wheel objects `bodypart[6]` and
#: `bodypart[7]`, and applying it would address the wrong slot words. The bytes
#: are the same either way — `lods[].slots[]` is written verbatim — but a
#: record whose `role` and `slot` disagree with the reader is one nobody should
#: trust, so it is refused by version rather than silently re-labeled.
#:
#: **4 since 2026-08-15**, when the convex hull became writable and the record
#: gained a `hull` block. A version 3 record states no hull at all, so `apply`
#: would raise `VehicleRecordIncomplete` naming a field the record was never
#: supposed to have — an accusation against the representation for something
#: that is only an age. Refusing by version says the true thing.
RECORD_VERSION = 4

#: The record's own name inside a bundle, beside `world_geometry.json` and
#: `collision.json`. Restated in `model.bundle` and `blender.bundle`, which is
#: the same process boundary those two already cross.
RECORD_FILE = "vehicle.json"


class VehicleEditError(ValueError):
    """A vehicle edit that cannot be applied. Nothing has been written."""


class VehicleRecordIncomplete(VehicleEditError):
    """The record does not state a field the writer packs.

    **Its own class, because it accuses the representation rather than the
    user.** A missing field means `record_of` and `apply` disagree about what a
    vehicle is, which is a defect here; a refused field means the user asked
    for something the format cannot express, which is `VehicleEditRefused`.
    Reporting both as one made the first look like the second.
    """


class VehicleEditRefused(VehicleEditError):
    """A change the Generation 2/3 vehicle writer will not make.

    Carries `refusals`, one entry per field, each naming the path, what it was,
    what was asked for, and the `PROJECTION` row that refused it — so "no" is
    always a "no, because", exactly as `model.trackedit.Refusal` is.
    """

    def __init__(self, refusals):
        self.refusals = list(refusals)
        ValueError.__init__(self, refusal_sentence(self.refusals))


#: One refused change. `kind` is the `PROJECTION` row's kind, `note` its reason.
Refused = collections.namedtuple("Refused", "path was now kind note")

#: One applied change, in the same shape, so a report reads as one table.
Applied = collections.namedtuple("Applied", "path was now kind note")


# **The state word comes from `trackedit`, never from a second vocabulary
# here.** A vehicle's fields are classified by the same six words a track's
# are, because a user asking *"can I change this?"* is asking one question and
# a second scale would have no way to compare against the first — the same
# argument `model.experiment` makes for reusing `core.provenance`'s grades.
def _authored(kind, note):
    return trackedit.Projected(kind, spans.EDITABLE, "model", note, "",
                               trackedit.STATE_EDITABLE)


def _derived(kind, note, derives_from):
    return trackedit.Projected(kind, spans.DERIVED, "", note, derives_from,
                               trackedit.STATE_DERIVED)


def _structural(kind, note):
    return trackedit.Projected(kind, spans.IMMUTABLE, "", note, "",
                               trackedit.STATE_STRUCTURAL)


#: **The whole contract, in one table**, keyed by the record's own JSON path
#: with `[]` standing for any index. A field absent from this table is not
#: silently accepted: `classify()` raises, because a record carrying a field the
#: SDK cannot classify is a record the SDK cannot honestly import — the rule
#: `model.trackedit.PROJECTION` already sets for a track.
PROJECTION = {
    # -- the container itself ----------------------------------------------
    "container.version": _structural(
        "container", "the version word selects the header layout; changing it "
        "would reinterpret every offset in the file"),
    "container.big_endian": _structural(
        "container", "the byte order is the platform's, not a choice"),
    "container.compressed": _structural(
        "container", "no writable version is compressed, and re-deflating "
        "would have to reproduce the exporter's compressor settings"),
    "family": _structural(
        "container", "the header family follows the version word"),
    "slot_base": _structural(
        "container", "solved per file by bgvmodel._solve_slot_base from "
        "whether the object records tile; it is a reading of the file, never "
        "a setting"),
    "payload_size": _structural(
        "container", "bgvwrite is a substituting writer: the payload it emits "
        "is exactly as long as the one it read"),

    # -- header scalars ----------------------------------------------------
    "header.num_body_parts": _structural(
        "header", "how many of maBodyPartMatrices and marBodyPartRadii the "
        "engine walks; changing it without adding the records it counts would "
        "walk uninitialised slots"),
    "header.num_wheels": _structural(
        "header", "how many of maWheelMatrices and marWheelScales the engine "
        "walks; same reason as num_body_parts"),
    "header.min_lod": _structural(
        "header", "selects which mapLODData entries are live"),
    "header.max_lod": _structural(
        "header", "selects which mapLODData entries are live"),
    "header.data_size": _derived(
        "header", "Generation 2's munDataSize is the payload's own length",
        "payload_size"),
    "header.object_radius": _derived(
        "header", "the bounding sphere of the decoded geometry; no encoder "
        "writes vehicle geometry, so a hand-set radius would describe a shape "
        "the file does not contain", "geometry"),
    "header.wheel_radius": _derived(
        "header", "measured off the wheel geometry, same reason as "
        "object_radius", "geometry"),
    "header.wheel_scales[]": _derived(
        "header", "a per-wheel scale applied to the shared wheel mesh; it "
        "follows the wheel geometry and the matrix basis beside it",
        "header.wheel_matrices[]"),
    "header.body_part_radii[]": _derived(
        "header", "per-part bounding radii, measured off each part's "
        "geometry -- they differ between two cars of one chassis, which is "
        "what a measured value looks like", "geometry"),
    "header.wheel_matrices[]": _authored(
        "placement", "an authored wheel placement: the populated slots equal "
        "mn8NumWheels, the track is symmetric and one side's bases are a "
        "180-degree yaw about the up axis, which is a placement array rather "
        "than runtime scratch"),
    "header.body_part_matrices[]": _authored(
        "placement", "an authored body-part placement, admitted on the same "
        "two agreements as the wheel matrices"),
    "header.bbox": _derived(
        "header", "the axis-aligned bounds of the decoded geometry",
        "geometry"),
    "header.body_part_bboxes[]": _derived(
        "header", "per-part axis-aligned bounds", "geometry"),
    "header.hull_exists": _structural(
        "companion", "mbHullExists describes mHull -- 832 bytes at +7616 that "
        "are located and not modelled. Clearing the flag would orphan data "
        "nobody here can read, and setting it would promise a hull that has "
        "not been written"),
    "header.tag_point_counts[]": _structural(
        "companion", "the 18 counts describe mpaTagPoints, whose pointer "
        "array at +8452 is not read; a count changed without the points it "
        "counts is a lie about carried bytes"),
    "header.vdb_size": _structural(
        "companion", "mnVDBSize describes mpcVDB, which is not read"),

    # -- pointers and slots ------------------------------------------------
    "lod_offsets[]": _structural(
        "layout", "mapLODData[0] is also the header size; every entry is a "
        "payload offset and moving one moves a whole LOD block"),
    "object_pointers[]": _structural(
        "layout", "the four object pointers at +96 address records this "
        "writer does not relocate"),
    "lods[].level": _structural("layout", "which mapLODData entry this is"),
    "lods[].offset": _structural(
        "layout", "where the CB4VehicleLODDataBase sits in the payload"),
    "lods[].slots[]": _structural(
        "layout", "the twelve object slot words. They are written from the "
        "record and never re-derived from the objects, because a slot the "
        "reader rejected has no object and deriving it would silently repair "
        "the file"),
    "lods[].objects[].role": _structural(
        "layout", "which of the twelve slots holds this object"),
    "lods[].objects[].slot": _structural("layout", "the slot's index"),
    "lods[].objects[].offset": _structural(
        "layout", "where the CB4VehicleObject sits"),
    "lods[].objects[].num_meshes": _structural(
        "layout", "the records tile at 12 + 16 * meshes, so a changed count "
        "moves every object after it"),
    "lods[].objects[].glass_mesh_index": _structural(
        "layout", "selects which of this object's meshes is its glass; the "
        "engine's use of the index has not been measured, and -1 means none"),
    "lods[].objects[].normal_shift_raw": _structural(
        "shading", "read and written and not understood: it is non-zero on "
        "33,190 of the corpus's 33,316 objects and nothing here names what it "
        "shifts"),
    "lods[].objects[].meshes[].index": _structural(
        "layout", "this mesh's position in its object"),
    "lods[].objects[].meshes[].offset": _structural(
        "layout", "where the CB4VehicleMesh sits"),
    "lods[].objects[].meshes[].render_first": _structural(
        "geometry", "the first DMA chain's payload offset. model.ps2mesh "
        "decodes the chain and no encoder writes one back, so the pointer is "
        "preserved and the geometry with it"),
    "lods[].objects[].meshes[].render_rest": _structural(
        "geometry", "the continuation chain, same reason"),
    "lods[].objects[].meshes[].flags": _structural(
        "material", "sixteen bits, of which bits 0..9 occur on every version "
        "and 10..11 only on 0x15/0x17 -- and not one of them is named "
        "anywhere in this SDK. Copying a field is not understanding it"),
    "lods[].objects[].meshes[].alpha": _structural(
        "material", "two values in 77,470 meshes (100 and 68, plus 0 on "
        "0x15/0x17). What the engine does with them has not been measured, so "
        "the corpus cannot say what a third value would mean"),
    "lods[].objects[].meshes[].texture_index": _authored(
        "material", "eVTI_CarTexture 0, eVTI_UndersideTexture 1, "
        "eVTI_UnbrokenGlass 2 -- the three the corpus uses of eVTI_Num's "
        "five. It selects a register rather than measuring anything, so a "
        "change is unambiguous after a re-decode"),
    "lods[].objects[].meshes[].source_opacity": _structural(
        "material", "the authored half of a pair the engine mirrors; see "
        "current_opacity, which cannot be authored, and a pair where only one "
        "half can be set is a pair nobody should set"),
    "lods[].objects[].meshes[].current_opacity": _structural(
        "runtime", "a runtime mirror of source_opacity: the two are equal on "
        "77,330 of 77,470 meshes, and every one of the 140 exceptions is on "
        "0x15 or 0x17"),
    # -- the collision hull -----------------------------------------------
    # **The one region where a DERIVED field is regenerated rather than
    # refused.** `maPlaneData` is a cache of `maVertData` — each plane is the
    # plane through its own face's corners, with the sign taken from the stored
    # corner order on 7,798 of 7,798 faces — so moving a vertex has a defined
    # consequence and `codecs.bgvwrite.set_hull_vertex` performs it. Everywhere
    # else in this table a derived field is refused, because nothing could
    # produce it; here something can.
    "hull.vertices[]": _authored(
        "collision", "a vertex of CB4ConvexHullVehicle.maVertData, in the "
        "car's own space. The planes of the faces that use it are regenerated "
        "and every other byte of the hull is carried"),
    "hull.planes[]": _derived(
        "collision", "each plane is the plane through its own face's corners: "
        "n = normalise((b-a) x (c-a)) for the stored corner order, and "
        "w = n.a. Regenerated when a vertex moves, never authored -- a plane "
        "that disagreed with its own face is a hull that no longer bounds its "
        "own points", "hull.vertices[]"),
    "hull.edges[]": _derived(
        "collision", "the set of adjacent corner pairs of the faces, measured "
        "equal to maEdgeData on 557 of 557 files", "hull.faces[]"),
    "hull.faces[]": _structural(
        "collision", "which corners a face has is what a hull generator "
        "chooses; changing it would invalidate the edges and every plane at "
        "once"),
    "hull.bones[]": _structural(
        "collision", "which two of maMainBoneMatrices deform this hull "
        "vertex. Authored skinning, and nothing here measures what a "
        "different bone would do to the physics"),
    "hull.weights[]": _structural(
        "collision", "the share each of those two bones takes. They sum to an "
        "authored floor of 0.970001 rather than to 1.0, so a writer would "
        "also have to decide whether to preserve that; nothing measures it"),
    "hull.flags": _structural(
        "collision", "mxFlags, 2 on 557 of 557 files and named by nothing"),

    "lods[].objects[].meshes[].shininess": _structural(
        "material", "0 on 77,470 of 77,470 meshes, on every writable "
        "version. Nothing in the shipped data exercises it, so a value here "
        "would author a state no file demonstrates"),
}


def refusal_sentence(refusals):
    """One sentence a person can act on, naming at most four fields."""
    if not refusals:
        return "nothing was refused"
    shown = "; ".join("%s (%s: %s)" % (r.path, r.kind, r.note)
                      for r in refusals[:4])
    more = "" if len(refusals) <= 4 else (" and %d more"
                                          % (len(refusals) - 4))
    return ("%d field%s of this vehicle cannot be written: %s%s"
            % (len(refusals), "" if len(refusals) == 1 else "s", shown, more))


def _path_key(path):
    """A concrete record path reduced to its `PROJECTION` key.

    `lods[2].objects[wheel[1]].meshes[3].flags` becomes
    `lods[].objects[].meshes[].flags`.

    Done by dropping everything between the **outermost** brackets rather than
    by a regular expression over the whole key. Both halves of that matter: a
    field whose *name* contains a digit is never rewritten, and an object's
    identity is its `VehicleObject.label` — `wheel[1]`, which nests — so a
    reduction that counted brackets without tracking depth produced
    `objects[[]]` and made `classify` refuse every object in the corpus.
    """
    out = []
    depth = 0
    for ch in path:
        if ch == "[":
            if depth == 0:
                out.append(ch)
            depth += 1
        elif ch == "]":
            depth -= 1
            if depth == 0:
                out.append(ch)
        elif depth == 0:
            out.append(ch)
    return "".join(out)


def classify(path):
    """The `PROJECTION` row for a concrete record path.

    Raises rather than defaulting. A record path nobody classified is a hole in
    this table, and answering `IMMUTABLE` for it would hide the hole behind a
    plausible refusal — the failure `theme.colour` and `Answer.why` are both
    rules about.
    """
    key = _path_key(path)
    row = PROJECTION.get(key)
    if row is None:
        raise VehicleEditError(
            "no PROJECTION row classifies %r (looked up as %r). A record field "
            "the SDK cannot classify is one it cannot honestly import."
            % (path, key))
    return row


def fingerprint(container):
    """The source payload's identity, so an apply cannot target a stranger.

    Over the **payload** rather than the file: the container's own header is
    reproduced by `codecs.bgv` and a compressed file's stored bytes are a fact
    about a compressor. What must not have moved under the record is the buffer
    every offset in it addresses.
    """
    return hashlib.sha256(container.payload).hexdigest()


# ---------------------------------------------------------------------------
# Reading a model out
# ---------------------------------------------------------------------------
def _matrix_row(matrix):
    """A 4x3 transform as twelve floats, or None for an absent slot.

    **None is not zeros.** `bgvmodel._matrix` returns None for a zero basis --
    how an unused slot and an unprimed runtime field both look — and
    `bgvwrite._pack_matrix` writes *nothing at all* for it. A record that
    flattened None to twelve zeros would ask the writer to author sixty-four
    bytes the reader deliberately did not read.
    """
    return None if matrix is None else [float(v) for v in matrix]


def _bbox_row(pair):
    """An `SRCBBox` as its two read corners, or None when the model read none.

    **The empty slot is not the zero box.** An unused `maBodyPartBBoxes` entry
    carries `sup = -FLT_MAX` and `inf = +FLT_MAX` on every component — an
    inverted box, which is how "no bounds have been accumulated yet" is spelled
    and what a min/max pass starts from. Two of the eight slots of a six-part
    car hold exactly that. It is recorded as the numbers it is rather than
    normalized to None, because `bgvwrite` packs those numbers back and a
    reader who saw None would think eight slots were six.
    """
    sup, inf = pair
    if sup is None or inf is None:
        return None
    return {"sup": [float(v) for v in sup], "inf": [float(v) for v in inf]}


def _check_bbox(path, stated):
    """A stated box must have both corners and three components each.

    Checked as *shape* rather than compared as a value, so a record that lost
    a component raises `VehicleRecordIncomplete` — naming the representation
    -- instead of arriving at `_differs` and being reported as a user asking to
    move a derived box. The census found the difference: both refuse, and only
    one of them tells the truth about why.
    """
    if stated is None:
        return
    if not isinstance(stated, dict):
        raise VehicleRecordIncomplete(
            "%s: a bounding box is a mapping of sup and inf, not %s"
            % (path, type(stated).__name__))
    for corner in ("sup", "inf"):
        if corner not in stated:
            raise VehicleRecordIncomplete(
                "%s: the record does not state %r" % (path, corner))
        if len(stated[corner]) != 3:
            raise VehicleRecordIncomplete(
                "%s.%s: a corner is three components and the record states %d"
                % (path, corner, len(stated[corner])))


def record_of(container, source_name=""):
    """The complete writable surface of one vehicle container, as JSON data.

    Every scalar `codecs.bgvwrite.emit` packs is here, addressed by the
    identity of the record that holds it. See the module docstring for why it
    is complete rather than a diff.

    `source_name` is the file the container was read from, and it is a
    **parameter rather than `container.source`** because that attribute holds
    the container's own raw bytes — a name this module would otherwise have
    put a half-megabyte blob into. It is recorded for a person reading the
    bundle; `apply` matches on the payload digest, never on the name.
    """
    from ..codecs import bgv as bgv_mod, bgvmodel

    model = bgv_mod.VehicleContainerCodec().model_of(container)
    if model is None:
        raise VehicleEditError(
            "this payload does not decode as CB4VehicleData, so there is no "
            "surface to record")

    header = {
        "num_body_parts": int(model.num_body_parts),
        "num_wheels": int(model.num_wheels),
        "min_lod": int(model.min_lod),
        "max_lod": int(model.max_lod),
        "object_radius": float(model.object_radius),
        "wheel_radius": float(model.wheel_radius),
        "wheel_scales": [float(v) for v in model.wheel_scales],
        "body_part_radii": [float(v) for v in model.body_part_radii],
    }
    # **Stated by the family, never by presence.** A Generation 2 header has no
    # matrices at all, so writing `"wheel_matrices": []` for one would make a
    # missing layout look like an empty array — and `apply` could not then
    # tell a Generation 2 record from a Generation 3 record somebody emptied.
    # **Both families carry the placement arrays**, since the Generation 2 ones
    # were located at +2944 and +3328. Their *lengths* differ per file --
    # Generation 2 reads `mn8NumBodyParts` slots because its unused ones are
    # not zeroed — and `_apply_list` checks the length as its own field, so a
    # record cannot quietly state a different number of parts.
    header["wheel_matrices"] = [_matrix_row(m) for m in model.wheel_matrices]
    header["body_part_matrices"] = [_matrix_row(m)
                                    for m in model.body_part_matrices]
    if model.family == bgvmodel.GEN3:
        header["bbox"] = _bbox_row((model.bbox_sup, model.bbox_inf))
        header["body_part_bboxes"] = [_bbox_row(p)
                                      for p in model.body_part_bboxes]
        header["hull_exists"] = (None if model.hull_exists is None
                                 else int(model.hull_exists))
        header["tag_point_counts"] = [int(v) for v in model.tag_point_counts]
        header["vdb_size"] = (None if model.vdb_size is None
                              else int(model.vdb_size))
    else:
        header["data_size"] = (None if model.data_size is None
                               else int(model.data_size))

    lods = []
    for lod in model.populated_lods:
        objects = []
        for obj in lod.objects():
            objects.append({
                "role": obj.role,
                "slot": int(obj.slot),
                "offset": int(obj.offset),
                "num_meshes": int(obj.num_meshes),
                "glass_mesh_index": int(obj.glass_mesh_index),
                "normal_shift_raw": int(obj.normal_shift_raw),
                "meshes": [{
                    "index": int(m.index),
                    "offset": int(m.offset),
                    "render_first": int(m.render_first),
                    "render_rest": int(m.render_rest),
                    "flags": int(m.flags),
                    "alpha": int(m.alpha),
                    "texture_index": int(m.texture_index),
                    "source_opacity": int(m.source_opacity),
                    "current_opacity": int(m.current_opacity),
                    "shininess": int(m.shininess),
                } for m in obj.meshes],
            })
        lods.append({
            "level": int(lod.level),
            "offset": int(lod.offset),
            "slots": [int(w) for w in lod.slots[:12]],
            "objects": objects,
        })

    # **The hull, and only where the file states one.** `None` rather than an
    # empty block for a layout that has no `mHull`, for the same reason the
    # placement arrays are stated by family: an absent subsystem and an empty
    # one are different facts and `apply` has to be able to tell them apart.
    # **The EDITABLE hull, matching what `_apply_hull` compares.** Writing a
    # Generation 2 hull here while the reader says there is none makes a
    # freshly exported bundle refuse on an unedited round trip — and the
    # golden fixtures predate the Generation 2 decoder, so they carry
    # `hull: null` and cannot catch it.
    hull = bgvmodel.editable_hull_of(model)
    hull_block = None
    if hull is not None:
        hull_block = {
            "flags": int(hull.flags),
            "vertices": [[float(v) for v in p] for p in hull.vertices],
            "faces": [[int(i) for i in f] for f in hull.faces],
            "edges": [[int(a), int(b)] for a, b in hull.edges],
            "planes": [[float(v) for v in
                        (bgvmodel.face_plane(hull.vertices, f) or (0, 0, 0, 0))]
                       for f in hull.faces],
            "bones": [[int(a), int(b)] for a, b in hull.bones],
            "weights": [[float(a), float(b)] for a, b in hull.weights],
        }

    return {
        "record": RECORD_VERSION,
        "schema": "CB4VehicleData",
        "source": {
            "file": str(source_name or ""),
            "payload_sha256": fingerprint(container),
        },
        "container": {
            "version": int(container.version),
            "big_endian": bool(container.big_endian),
            "compressed": bool(container.compressed),
        },
        "family": model.family,
        "slot_base": model.slot_base,
        "payload_size": len(model.payload),
        "header": header,
        "lod_offsets": [int(v) for v in model.lod_offsets],
        "object_pointers": [int(v) for v in model.object_pointers],
        "lods": lods,
        "hull": hull_block,
    }


# ---------------------------------------------------------------------------
# Writing a record back
# ---------------------------------------------------------------------------
#: How far a float may drift before it counts as changed. A record's floats are
#: written and read as Python doubles and the payload holds float32, so a value
#: that made the round trip is *exactly* equal; this tolerance exists for a
#: caller that computed a new placement, not to absorb the representation.
EPSILON = 1e-9


def _differs(was, now):
    if isinstance(was, float) or isinstance(now, float):
        if was is None or now is None:
            return was is not now
        return abs(float(was) - float(now)) > EPSILON
    return was != now


def _require(record, path, *keys):
    """Walk `keys` into `record`, raising `VehicleRecordIncomplete` on a gap."""
    node = record
    for key in keys:
        if isinstance(key, int):
            if not isinstance(node, list) or not 0 <= key < len(node):
                raise VehicleRecordIncomplete(
                    "%s: the record has no entry %d" % (path, key))
            node = node[key]
        else:
            if not isinstance(node, dict) or key not in node:
                raise VehicleRecordIncomplete(
                    "%s: the record does not state %r, and this writer packs "
                    "it. A record that omits a field the writer packs cannot "
                    "reproduce its source." % (path, key))
            node = node[key]
    return node


class _Visit(object):
    """Accumulates one apply: what was set, what was refused, what was checked.

    A single object rather than three parallel lists so a new field costs one
    call and cannot be added to two of the three by accident.
    """

    def __init__(self):
        self.applied = []
        self.refused = []
        self.checked = 0

    def field(self, path, was, now, setter=None):
        """Compare one field. Sets it when the projection allows and it moved.

        `setter` is None for a field with no model attribute to write — the
        container's own version word, an offset — which is exactly the set
        `PROJECTION` refuses anyway, so the two can never disagree.
        """
        self.checked += 1
        row = classify(path)
        if not _differs(was, now):
            return
        if row.editability != spans.EDITABLE or setter is None:
            self.refused.append(Refused(path, was, now, row.kind, row.note))
            return
        setter(now)
        self.applied.append(Applied(path, was, now, row.kind, row.note))


#: What one `apply` did. `applied` and `refused` are the tables; `checked` is
#: the denominator, because "0 refusals" means nothing without it.
Report = collections.namedtuple("Report", "applied refused checked")


def apply(container, record, strict=True):
    """Write `record`'s authorable fields onto `container`'s model.

    Every field the writer packs is **visited**, whether or not it moved: the
    walk is the completeness check. A field the record omits raises
    `VehicleRecordIncomplete`; a field it changed that `PROJECTION` does not
    call `EDITABLE` is collected as a refusal, and `strict` decides whether
    that raises or is returned.

    Returns a `Report`. Call `codecs.bgvwrite.emit(container)` for bytes.

    **`strict=False` does not weaken the refusal, it relocates it.** The
    Blender return path needs the whole list to put in the bundle's loss
    ledger rather than the first one in an exception, which is the same reason
    `sceneread` reports a moved derived placement and refuses a duplicate
    identity.
    """
    from ..codecs import bgv as bgv_mod, bgvmodel

    if record.get("record") != RECORD_VERSION:
        raise VehicleEditError(
            "this record says it is format %r and this SDK writes %d; a "
            "record whose shape is unknown is not read as if it were known"
            % (record.get("record"), RECORD_VERSION))
    # **A field this module wrote and never read.** The silent-drop census
    # found it: `schema` could be deleted, or changed to anything at all, and
    # an apply still succeeded. A gate nobody checks is decoration, and
    # decoration in a record that addresses a payload by offset is worse than
    # nothing — so it is checked here or it should not be written.
    if record.get("schema") != "CB4VehicleData":
        raise VehicleEditError(
            "this record states schema %r; this module writes CB4VehicleData "
            "and reads nothing else" % (record.get("schema"),))

    model = bgv_mod.VehicleContainerCodec().model_of(container)
    if model is None:
        raise VehicleEditError(
            "this payload does not decode as CB4VehicleData, so nothing can "
            "be applied to it")

    # **The fingerprint is checked before a single field is read.** A record
    # applied to a payload it was not read from would address the right
    # offsets in the wrong file and produce a plausible, wrong vehicle — the
    # one failure mode of an offset-addressed representation, and the reason
    # `record_of` fingerprints the payload rather than the file.
    stated = _require(record, "source", "source", "payload_sha256")
    if stated != fingerprint(container):
        raise VehicleEditError(
            "this record was read from a different payload (it states "
            "sha256 %s... and this container's payload is %s...). Every "
            "offset in the record addresses the payload it came from."
            % (stated[:12], fingerprint(container)[:12]))

    # **The hull is applied first, and it is the one edit that touches the
    # payload rather than the model.** `codecs.bgvwrite.set_hull_vertex`
    # regenerates the planes a moved vertex makes stale, which it can only do
    # against bytes; and it invalidates the container's cached model, so
    # everything below has to re-read one. Doing it after the model-level edits
    # would throw them away.
    hull_report = _apply_hull(container, record)
    if hull_report[0]:
        model = bgv_mod.VehicleContainerCodec().model_of(container)

    v = _Visit()
    v.applied.extend(hull_report[0])
    v.refused.extend(hull_report[1])
    v.checked += hull_report[2]
    v.field("container.version", model.version,
            _require(record, "container.version", "container", "version"))
    v.field("container.big_endian", model.big_endian,
            _require(record, "container.big_endian", "container",
                     "big_endian"))
    v.field("container.compressed", bool(container.compressed),
            _require(record, "container.compressed", "container",
                     "compressed"))
    v.field("family", model.family, _require(record, "family", "family"))
    v.field("slot_base", model.slot_base,
            _require(record, "slot_base", "slot_base"))
    v.field("payload_size", len(model.payload),
            _require(record, "payload_size", "payload_size"))

    _apply_header(v, model, record)
    _apply_pointers(v, model, record)
    _apply_lods(v, model, record)

    if strict and v.refused:
        raise VehicleEditRefused(v.refused)
    return Report(v.applied, v.refused, v.checked)


def _apply_hull(container, record):
    """`([Applied], [Refused], checked)` for the record's `hull` block.

    **The only writer of a derived field in this module**, and the only one
    that touches the payload. `set_hull_vertex` moves the vertex and
    regenerates the planes of the faces that use it; every other member of the
    hull is compared and refused if it moved, so a record that edited the
    topology or the skin weights says so rather than being ignored.

    A record whose `hull` is `None` and a file that states no hull agree and
    contribute nothing. A disagreement between the two is a
    `VehicleRecordIncomplete`, because it means the record and the payload are
    not describing the same vehicle — which the fingerprint should already
    have caught, and this is the second net.
    """
    from ..codecs import bgv as bgv_mod, bgvmodel, bgvwrite

    applied, refused, checked = [], [], 0
    if "hull" not in record:
        raise VehicleRecordIncomplete(
            "hull: the record does not state it. A record written before the "
            "hull was writable is format 3 and is refused by version above, "
            "so reaching here means a format %d record lost the block."
            % RECORD_VERSION)
    stated = record["hull"]
    model = bgv_mod.VehicleContainerCodec().model_of(container)
    hull = bgvmodel.editable_hull_of(model)
    if hull is None and stated is None:
        return applied, refused, checked
    if hull is None or stated is None:
        # **A refusal, not a raise.** The record and the file disagree about
        # whether this vehicle has a hull at all — which is a statement the
        # user made and the file cannot accept, exactly what `Refused` is for.
        # Raising here would abort the other 1,100 fields of a record whose
        # only fault is one block, and would put a `hull` field outside the
        # applied-or-refused partition every other field obeys.
        row = classify("hull.vertices[]")
        refused.append(Refused(
            "hull", "a hull" if hull is not None else "no hull",
            "a hull" if stated is not None else "no hull",
            row.kind,
            "the record states %s and this payload has %s; a hull cannot be "
            "added to or removed from a vehicle"
            % ("a hull" if stated is not None else "none",
               "one" if hull is not None else "none")))
        return applied, refused, checked + 1

    # The read-only members, compared so an edit to one is a refusal rather
    # than a silence. `_path_key` reduces each to its `PROJECTION` row.
    for name, current in (("faces", [list(f) for f in hull.faces]),
                          ("edges", [list(e) for e in hull.edges]),
                          ("bones", [list(b) for b in hull.bones]),
                          ("weights", [list(w) for w in hull.weights])):
        got = stated.get(name)
        if got is None:
            raise VehicleRecordIncomplete("hull.%s is not in the record"
                                          % name)
        if len(got) != len(current):
            raise VehicleRecordIncomplete(
                "hull.%s: the record states %d entr%s and the file has %d"
                % (name, len(got), "y" if len(got) == 1 else "ies",
                   len(current)))
        for i, (was, now) in enumerate(zip(current, got)):
            checked += 1
            if not _differs(was, list(now)):
                continue
            row = classify("hull.%s[]" % name)
            refused.append(Refused("hull.%s[%d]" % (name, i), was, list(now),
                                   row.kind, row.note))
    checked += 1
    if _differs(int(hull.flags), stated.get("flags")):
        row = classify("hull.flags")
        refused.append(Refused("hull.flags", int(hull.flags),
                               stated.get("flags"), row.kind, row.note))

    # `planes` is derived and regenerated, so a record that changed one is
    # refused *and* the regeneration still happens from the vertices. Reported
    # rather than ignored: a user who edited a plane by hand needs to know it
    # was not the thing that moved the surface.
    planes = stated.get("planes")
    if planes is None:
        raise VehicleRecordIncomplete("hull.planes is not in the record")
    # **Compared against the record's own vertices, not the file's.** A plane
    # that differs from the *file* because the record moved the vertex under it
    # is a regeneration, and refusing that would refuse every successful
    # collision edit. What is an edit is a plane that disagrees with the
    # vertices stated beside it — a plane somebody typed.
    vertices = stated.get("vertices")
    if vertices is None:
        raise VehicleRecordIncomplete("hull.vertices is not in the record")
    if len(vertices) != len(hull.vertices):
        raise VehicleRecordIncomplete(
            "hull.vertices: the record states %d and the file has %d"
            % (len(vertices), len(hull.vertices)))
    # **A corner is three floats or it is not a corner.** A record whose
    # vertex is short or holds something unnumeric is refused here rather
    # than reaching `face_plane`, where it would raise `IndexError` and make
    # the SDK's own subject the message — a fact about our code printed over
    # a fact about the record. The planes are then derived from the *file's*
    # corners, so a malformed vertex refuses itself and nothing else.
    malformed = []
    stated_vertices = []
    for i, v in enumerate(vertices):
        try:
            row3 = [float(x) for x in v]
        except (TypeError, ValueError):
            row3 = None
        if row3 is None or len(row3) != 3:
            malformed.append(i)
            stated_vertices.append([float(x) for x in hull.vertices[i]])
        else:
            stated_vertices.append(row3)
    for i in malformed:
        checked += 1
        row = classify("hull.vertices[]")
        refused.append(Refused("hull.vertices[%d]" % i,
                               list(hull.vertices[i]), vertices[i], row.kind,
                               "a hull corner is three numbers; this one is "
                               "not, so it names no position to move to"))

    for i, face in enumerate(hull.faces):
        checked += 1
        want = bgvmodel.face_plane(stated_vertices, face)
        if want is None or i >= len(planes):
            continue
        if _differs([round(x, 5) for x in want],
                    [round(float(x), 5) for x in planes[i]]):
            row = classify("hull.planes[]")
            refused.append(Refused("hull.planes[%d]" % i, list(want),
                                   list(planes[i]), row.kind, row.note))

    row = classify("hull.vertices[]")
    for i, (was, now) in enumerate(zip(hull.vertices, stated_vertices)):
        if i in malformed:
            continue                      # already refused, and never applied
        checked += 1
        if not _differs([float(x) for x in was], now):
            continue
        bgvwrite.set_hull_vertex(container, i, now)
        applied.append(Applied("hull.vertices[%d]" % i, list(was), now,
                               row.kind, row.note))
    return applied, refused, checked


def _apply_header(v, model, record):
    from ..codecs import bgvmodel

    h = _require(record, "header", "header")
    for name in ("num_body_parts", "num_wheels", "min_lod", "max_lod",
                 "object_radius", "wheel_radius"):
        v.field("header.%s" % name, getattr(model, name),
                _require(h, "header.%s" % name, name))
    _apply_list(v, "header.wheel_scales", model.wheel_scales,
                _require(h, "header.wheel_scales", "wheel_scales"))
    _apply_list(v, "header.body_part_radii", model.body_part_radii,
                _require(h, "header.body_part_radii", "body_part_radii"))

    _apply_matrices(v, "header.wheel_matrices", model.wheel_matrices,
                    _require(h, "header.wheel_matrices", "wheel_matrices"))
    _apply_matrices(v, "header.body_part_matrices", model.body_part_matrices,
                    _require(h, "header.body_part_matrices",
                             "body_part_matrices"))

    if model.family != bgvmodel.GEN3:
        v.field("header.data_size", model.data_size,
                _require(h, "header.data_size", "data_size"))
        return
    stated_bbox = _require(h, "header.bbox", "bbox")
    _check_bbox("header.bbox", stated_bbox)
    v.field("header.bbox", _bbox_row((model.bbox_sup, model.bbox_inf)),
            stated_bbox)
    stated_boxes = _require(h, "header.body_part_bboxes", "body_part_bboxes")
    for i, box in enumerate(stated_boxes):
        _check_bbox("header.body_part_bboxes[%d]" % i, box)
    _apply_list(v, "header.body_part_bboxes",
                [_bbox_row(p) for p in model.body_part_bboxes], stated_boxes)
    v.field("header.hull_exists", model.hull_exists,
            _require(h, "header.hull_exists", "hull_exists"))
    _apply_list(v, "header.tag_point_counts", model.tag_point_counts,
                _require(h, "header.tag_point_counts", "tag_point_counts"))
    v.field("header.vdb_size", model.vdb_size,
            _require(h, "header.vdb_size", "vdb_size"))


def _apply_list(v, path, current, stated):
    """Element-wise, with the **length** checked as its own field.

    A record whose array is shorter would otherwise apply cleanly over the
    first *n* entries and leave the rest at the file's values, which is a
    silent partial write — the shape of failure this module exists to stop.
    """
    if len(stated) != len(current):
        raise VehicleRecordIncomplete(
            "%s: the record states %d entr%s and the file has %d"
            % (path, len(stated), "y" if len(stated) == 1 else "ies",
               len(current)))
    for i, (was, now) in enumerate(zip(current, stated)):
        v.field("%s[%d]" % (path, i), was, now)


def _apply_matrices(v, path, current, stated):
    """The two placement arrays — the only `EDITABLE` rows in the header.

    **Presence is structural and the values are not.** A slot that was None
    (a zero basis, which is how an unused slot and an unprimed runtime field
    both look) may not become a matrix and a matrix may not become None,
    because either would change what the header's own count describes without
    changing the count. Within a populated slot, all twelve floats may move.
    """
    if len(stated) != len(current):
        raise VehicleRecordIncomplete(
            "%s: the record states %d slot(s) and the file has %d"
            % (path, len(stated), len(current)))
    for i, (was, now) in enumerate(zip(current, stated)):
        at = "%s[%d]" % (path, i)
        if (was is None) != (now is None):
            # Refused through the ordinary channel, so it lands in the same
            # table as every other refusal rather than raising past it.
            v.checked += 1
            row = classify(at)
            v.refused.append(Refused(
                at, "absent" if was is None else "present",
                "absent" if now is None else "present", row.kind,
                "a slot's presence follows the header's own count; filling an "
                "empty slot or emptying a filled one would contradict "
                "mn8NumWheels / mn8NumBodyParts without changing it"))
            continue
        if was is None:
            v.checked += 1
            continue
        if len(now) != 12:
            raise VehicleRecordIncomplete(
                "%s: a placement is twelve floats and the record states %d"
                % (at, len(now)))
        v.field(at, list(was), list(now),
                setter=lambda value, seq=current, k=i: seq.__setitem__(
                    k, tuple(float(x) for x in value)))


def _apply_pointers(v, model, record):
    _apply_list(v, "lod_offsets", model.lod_offsets,
                _require(record, "lod_offsets", "lod_offsets"))
    _apply_list(v, "object_pointers", model.object_pointers,
                _require(record, "object_pointers", "object_pointers"))


def _apply_lods(v, model, record):
    lods = model.populated_lods
    stated = _require(record, "lods", "lods")
    if len(stated) != len(lods):
        raise VehicleRecordIncomplete(
            "lods: the record states %d populated LOD(s) and the file has %d"
            % (len(stated), len(lods)))
    for lod, row in zip(lods, stated):
        at = "lods[%d]" % lod.level
        v.field("%s.level" % at, lod.level,
                _require(row, "%s.level" % at, "level"))
        v.field("%s.offset" % at, lod.offset,
                _require(row, "%s.offset" % at, "offset"))
        _apply_list(v, "%s.slots" % at, list(lod.slots[:12]),
                    _require(row, "%s.slots" % at, "slots"))
        objects = lod.objects()
        stated_objs = _require(row, "%s.objects" % at, "objects")
        if len(stated_objs) != len(objects):
            raise VehicleRecordIncomplete(
                "%s.objects: the record states %d and the file has %d"
                % (at, len(stated_objs), len(objects)))
        for obj, orow in zip(objects, stated_objs):
            # **The path names the object by its own label, not by its
            # position in this list.** `VehicleLod.objects()` returns body,
            # then body parts, then wheels, so a list index is a presentation
            # order: a refusal naming `objects[2]` would point a reader at a
            # different record depending on which slots happened to be filled.
            _apply_object(v, "%s.objects[%s]" % (at, obj.label), obj, orow)


def _apply_object(v, at, obj, row):
    for name in ("role", "slot", "offset", "num_meshes", "glass_mesh_index",
                 "normal_shift_raw"):
        v.field("%s.%s" % (at, name), getattr(obj, name),
                _require(row, "%s.%s" % (at, name), name))
    stated = _require(row, "%s.meshes" % at, "meshes")
    if len(stated) != len(obj.meshes):
        raise VehicleRecordIncomplete(
            "%s.meshes: the record states %d and the file has %d"
            % (at, len(stated), len(obj.meshes)))
    for m, mrow in zip(obj.meshes, stated):
        mat = "%s.meshes[%d]" % (at, m.index)
        for name in ("index", "offset", "render_first", "render_rest",
                     "flags", "alpha", "source_opacity", "current_opacity",
                     "shininess"):
            v.field("%s.%s" % (mat, name), getattr(m, name),
                    _require(mrow, "%s.%s" % (mat, name), name))
        v.field("%s.texture_index" % mat, m.texture_index,
                _require(mrow, "%s.texture_index" % mat, "texture_index"),
                setter=lambda value, mesh=m: setattr(mesh, "texture_index",
                                                     int(value)))


# ---------------------------------------------------------------------------
# Reporting
# ---------------------------------------------------------------------------
def editable_paths():
    """Every `PROJECTION` key a caller may change. The authoring surface."""
    return sorted(k for k, row in PROJECTION.items()
                  if row.editability == spans.EDITABLE)


def summarise(report):
    """A row for a report: counts and the kinds involved, never opinions."""
    return {
        "checked": report.checked,
        "applied": len(report.applied),
        "refused": len(report.refused),
        "applied_kinds": sorted({a.kind for a in report.applied}),
        "refused_kinds": sorted({r.kind for r in report.refused}),
    }


# ---------------------------------------------------------------------------
# Reading back what was written
# ---------------------------------------------------------------------------
#: What a compare-only walk found. `differing` names every field the container
#: does **not** state the way the record does; `checked` is the denominator,
#: because "nothing differed" means nothing without one.
ReadbackReport = collections.namedtuple("ReadbackReport", "differing checked")


def _as_stored(value):
    """`value` as the payload can hold it: every float through float32.

    **The record holds Python doubles and a `.bgv` holds float32.** A wheel
    moved to `1.0000001509958025` re-decodes as `1.0000001192092896`, so
    comparing the doubles would report a successful edit as lost -- the
    instrument accusing the writer of the format's own precision. The same
    measurement `srcsdk/tests/test_vehiclereturn.py:_f32` records, applied on
    both sides of the comparison rather than to one.

    `bool` first, because `isinstance(True, int)` is True and a flag is not a
    number. Tuples become lists so a model's tuple and a record's array
    compare as the same shape rather than as two types.
    """
    if isinstance(value, bool):
        return value
    if isinstance(value, float):
        return struct.unpack("<f", struct.pack("<f", value))[0]
    if isinstance(value, (list, tuple)):
        return [_as_stored(item) for item in value]
    if isinstance(value, dict):
        return dict((key, _as_stored(item)) for key, item in value.items())
    return value


class _Compare(_Visit):
    """A `_Visit` that only looks. No setter is ever called, from anywhere.

    `apply` writes through `_Visit.field`'s `setter` argument and through
    `_apply_hull`, and those two are the only mutations in this module. This
    subclass drops the setter on the floor, and `readback` below never calls
    `_apply_hull`, so the walk that reads a written file back cannot change it
    -- which matters because the container handed to it was parsed from the
    file the caller is about to trust.

    A field that differs lands in `refused` so that `_apply_matrices`, which
    appends there directly for a slot whose presence changed, needs no
    knowledge of this class. `readback` reads the paths back out of it.
    """

    def field(self, path, was, now, setter=None):
        self.checked += 1
        if not _differs(_as_stored(was), _as_stored(now)):
            return
        row = classify(path)
        self.refused.append(Refused(path, was, now, row.kind, row.note))


def readback(container, record, model=None):
    """Which of `record`'s fields `container` does not state. Reads only.

    The question after a write: *the file came back off the disc -- does it
    say what was asked of it?* Answered by the **same walk** `apply` uses, so
    a field nobody re-reads cannot be reported as read back; `_Compare` is the
    whole difference.

    **Not `apply`.** The obvious spelling -- re-run `apply` on the re-parsed
    container -- cannot work and would not be read-only if it did:
    `apply` raises on the fingerprint (the written payload's sha256 is not the
    source payload's, by construction, and that gate is what makes an
    offset-addressed record safe), and `_apply_hull` mutates the payload
    through `bgvwrite.set_hull_vertex` before any comparison is reported.
    Recorded here because it is the second thing anyone tries.

    The record's `record`/`schema` words are **not** re-checked: `apply`
    already refused the record if they were wrong, and this walk is a question
    about the file rather than about the record.

    Returns a `ReadbackReport`. Raises `VehicleEditError` when the payload
    does not decode, which a caller must report as *not measured* rather than
    as agreement.
    """
    from ..codecs import bgv as bgv_mod

    if model is None:
        model = bgv_mod.VehicleContainerCodec().model_of(container)
    if model is None:
        raise VehicleEditError(
            "this payload does not decode as CB4VehicleData, so nothing in it "
            "can be compared against the record")

    v = _Compare()
    _readback_hull(v, model, record)
    v.field("container.version", model.version,
            _require(record, "container.version", "container", "version"))
    v.field("container.big_endian", model.big_endian,
            _require(record, "container.big_endian", "container",
                     "big_endian"))
    v.field("container.compressed", bool(container.compressed),
            _require(record, "container.compressed", "container",
                     "compressed"))
    v.field("family", model.family, _require(record, "family", "family"))
    v.field("slot_base", model.slot_base,
            _require(record, "slot_base", "slot_base"))
    v.field("payload_size", len(model.payload),
            _require(record, "payload_size", "payload_size"))
    _apply_header(v, model, record)
    _apply_pointers(v, model, record)
    _apply_lods(v, model, record)
    return ReadbackReport(tuple(row.path for row in v.refused), v.checked)


def _readback_hull(v, model, record):
    """The hull, compared corner by corner and never regenerated.

    `_apply_hull` is the one part of `apply` that writes bytes, so the
    readback cannot reuse it. What it can reuse is the *question*: did the
    corners the record states arrive? The planes are deliberately **not**
    compared -- they are derived from the corners by the writer, so comparing
    them would re-measure the regeneration rather than the edit, and a record
    whose planes were typed by hand was already refused by `apply`.

    A corner the record states malformed contributes nothing: `apply` refused
    it and never wrote it, so counting it here would report a field that was
    never applied as one that failed to come back.
    """
    from ..codecs import bgvmodel

    stated = record.get("hull")
    if not isinstance(stated, dict):
        return
    hull = bgvmodel.editable_hull_of(model)
    if hull is None:
        return
    corners = stated.get("vertices")
    if not isinstance(corners, (list, tuple)):
        return
    for i, (was, now) in enumerate(zip(hull.vertices, corners)):
        try:
            now3 = [float(x) for x in now]
        except (TypeError, ValueError):
            continue
        if len(now3) != 3:
            continue
        v.field("hull.vertices[%d]" % i, [float(x) for x in was], now3)
