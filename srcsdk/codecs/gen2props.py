"""
Generation 2/3 track props — `PROPINST.DAT`.

Every placed prop of a track: a transform, a per-instance color, a type index
and a state. `model.props` owns the layout, which came out of
`CB4TrackPropData::FixUp` rather than out of the bytes; this file turns it into
the answers a codec must give.

**`.dat` is a weak extension** and four Generation 2/3 containers share it, so
the claim here is structural and mutually exclusive with the other three: a
`PROPINST.DAT` leads with 2 or 3 *and states its own length in the next word*,
where a `STATIC.DAT` leads with a small version and its own header size, an
`ENVIRO.DAT` leads with a float, and a `STREAMED.DAT`'s first words are a
bounding box.
"""
from ..core import outline as outline_mod
from ..core import preview, provenance
from ..core import spans as spans_mod
from ..model import mesh as mesh_mod
from ..model import props as props_mod
from .base import Checker, Codec, OutlineNode, register

#: How many props the outline lists individually. A track has up to ~2,000 and
#: a tree nobody can scroll is not a tree — the rest are summarized by type,
#: which is the question a user actually asks of a prop list.
OUTLINE_LIMIT = 200


class Gen2PropsCodec(Codec):

    ext = ()
    weak_ext = (".dat",)
    name = "gen2props"
    #: `muDataSize` is the whole file, so a window cannot confirm it.
    needs_whole_file = True
    title = "Generation 2/3 track props"
    concept = "track-world-visual"
    #: Measured, not `validate.corpus` (no Burnout 2 build holds a
    #: `PROPINST.DAT`): every `PROPINST.DAT` in the corpus the codec sniffs
    #: rebuilds byte for byte, 1,067 of 1,067 on 2026-10-02
    #: (`tests/test_gen2_build`). The writer repacks the header only; no
    #: instance edit is written, and that test pins it.
    round_trip_proven = True
    #: **Not "replacing a payload is reachable work"** (RC21 Candidate 2,
    #: audit item 20). The proven writer repacks the header and carries every
    #: instance, so the ledger's generic sentence for a proven codec claimed
    #: an edit nothing writes.
    writer_scope = ("the header only: every prop instance is carried as it "
                    "was, and no instance edit or payload replacement is "
                    "written")
    claims = props_mod.CLAIMS

    def sniff(self, blob):
        return props_mod.sniff(blob)

    def parse(self, blob, ctx=None):
        return props_mod.solve(blob)

    def build(self, t, ctx=None):
        return props_mod.build(t)

    # -- what the file is ----------------------------------------------------
    def outline(self, t, ctx=None):
        root = OutlineNode(
            "Track props", kind=outline_mod.CONTAINER, offset=0,
            size=len(t.blob), grade=provenance.OBS, claim="props.root",
            fields=[("version", t.version),
                    ("props", t.n_props),
                    ("track props", t.n_track_props),
                    ("detour props", t.n_detour_props),
                    ("prop sets", t.n_sets),
                    ("routes", t.n_routes),
                    ("byte order", "big" if t.big_endian else "little")])
        root.children.append(OutlineNode(
            "CB4TrackPropData", kind=outline_mod.LEAF, offset=0,
            size=props_mod.HEADER_BYTES, grade=provenance.OBS,
            claim="props.root",
            fields=[("read by", "CB4TrackPropData::FixUp @0x243610"),
                    ("mpaPropInstances", t.instances_at),
                    ("mpaPropMatrices", t.matrices_at),
                    ("mpaPropSetMetaData", t.sets_at),
                    ("mpaRouteMetaData", t.routes_at)]))

        rows = t.props()
        by_type = {}
        for p in rows:
            by_type[p.type_index] = by_type.get(p.type_index, 0) + 1
        types = OutlineNode(
            "prop types in use (%d)" % len(by_type),
            kind=outline_mod.CONTAINER, grade=provenance.OBS,
            claim="props.root",
            detail="mu8PropTypeIndex indexes CB4PropManager.mpaPropTypes, "
                   "which lives in the executable's memory rather than here")
        for index in sorted(by_type):
            types.children.append(OutlineNode(
                "type %d" % index, kind=outline_mod.LEAF,
                grade=provenance.OBS, claim="props.root",
                detail="%d placed" % by_type[index],
                fields=[("instances", by_type[index])]))
        root.children.append(types)

        placed = OutlineNode(
            "placed props (%d)" % len(rows), kind=outline_mod.CONTAINER,
            offset=t.instances_at, size=t.n_props * props_mod.PROP_BYTES,
            grade=provenance.OBS, claim="props.instance-carries-colour")
        for p in rows[:OUTLINE_LIMIT]:
            placed.children.append(OutlineNode(
                "prop %d" % p.index, kind=outline_mod.LEAF,
                offset=t.instances_at + p.index * props_mod.PROP_BYTES,
                size=props_mod.PROP_BYTES, grade=provenance.OBS,
                claim="props.instance-carries-colour",
                detail="type %d" % p.type_index,
                fields=[("type", p.type_index), ("state", p.state),
                        ("matrix", p.matrix_index),
                        ("position", _round(p.position)),
                        ("colour", _round(p.colour, 3))]))
        if len(rows) > OUTLINE_LIMIT:
            placed.children.append(OutlineNode(
                "... %d more" % (len(rows) - OUTLINE_LIMIT),
                kind=outline_mod.RAW, grade=provenance.OBS,
                claim="props.root",
                detail="listed in full by tools.gameplaydump --props"))
        root.children.append(placed)

        if t.n_sets:
            sets = OutlineNode(
                "prop sets (%d)" % t.n_sets, kind=outline_mod.CONTAINER,
                offset=t.sets_at, size=t.n_sets * props_mod.PROP_SET_BYTES,
                grade=provenance.OBS, claim="props.root",
                detail="a contiguous run of the instance array, which is how "
                       "a detour swaps a group of props in and out")
            for s in t.sets():
                sets.children.append(OutlineNode(
                    "set %d" % s.index, kind=outline_mod.LEAF,
                    grade=provenance.OBS, claim="props.root",
                    fields=[("first prop", s.start), ("props", s.count)]))
            root.children.append(sets)
        return root

    # -- where the bytes went ------------------------------------------------
    def spans(self, t, blob, ctx=None):
        led = spans_mod.SpanLedger(len(blob), self.name)
        led.own(0, props_mod.HEADER_BYTES, "propinst/header",
                grade=provenance.OBS, claim="props.root",
                editability=spans_mod.IMMUTABLE,
                detail="CB4TrackPropData, %d props" % t.n_props)
        rows = [(t.instances_at, t.n_props * props_mod.PROP_BYTES,
                 "propinst/instances", "CB4PropInstance x %d" % t.n_props,
                 "props.instance-carries-colour"),
                (t.sets_at, t.n_sets * props_mod.PROP_SET_BYTES,
                 "propinst/sets", "CB4PropSetMetaData x %d" % t.n_sets,
                 "props.root")]
        # The matrix array's length is not declared — a prop names its matrix
        # by index and nothing states how many exist — so it is bounded by
        # the next array, exactly as the engine's allocation is.
        after = [x for x in (t.sets_at, t.routes_at, len(blob))
                 if x > t.matrices_at]
        if after:
            rows.append((t.matrices_at, min(after) - t.matrices_at,
                         "propinst/matrices",
                         "CB4InstanceData, bounded by the next array",
                         "props.instance-carries-colour"))
        for at, size, owner, detail, claim in sorted(rows):
            if size > 0 and 0 <= at and at + size <= len(blob):
                led.own(at, size, owner, grade=provenance.OBS, claim=claim,
                        editability=spans_mod.EDITABLE, detail=detail)
        return led.seal(reason=spans_mod.NOT_MODELLED,
                        owner="propinst/(unclaimed)")

    # -- is it self-consistent ----------------------------------------------
    def validate(self, t, ctx=None):
        c = Checker(self.name)
        c.error(t.data_size == len(t.blob), "SIZE_MISMATCH",
                "muDataSize is %d against a %d-byte file"
                % (t.data_size, len(t.blob)), claim="props.root")
        c.error(t.instances_at == props_mod.HEADER_BYTES,
                "INSTANCES_NOT_AFTER_HEADER",
                "mpaPropInstances is %d, not %d"
                % (t.instances_at, props_mod.HEADER_BYTES),
                claim="props.root")
        end = t.instances_at + t.n_props * props_mod.PROP_BYTES
        c.error(end <= len(t.blob), "INSTANCES_OVERRUN",
                "%d props of %d bytes run to %d in a %d-byte file"
                % (t.n_props, props_mod.PROP_BYTES, end, len(t.blob)),
                claim="props.root")
        c.error(t.n_track_props <= t.n_props, "TRACK_PROPS_EXCEED_TOTAL",
                "mu16NumTrackProps is %d of %d"
                % (t.n_track_props, t.n_props), claim="props.root")
        rows = t.props()
        # **Every prop must resolve a transform.** A matrix index past the end
        # of the array is the one way this reading can be wrong and still look
        # plausible, so it is an error rather than a tolerance.
        missing = [p.index for p in rows if p.position is None]
        c.error(not missing, "PROP_MATRIX_UNRESOLVED",
                "%d props name a CB4InstanceData outside the file: %s"
                % (len(missing), ", ".join(str(i) for i in missing[:6])),
                claim="props.instance-carries-colour")
        c.note("PROP_TYPES",
               "%d distinct mu8PropTypeIndex values are placed; the type "
               "table itself is CB4PropManager.mpaPropTypes and is not in "
               "this file" % len({p.type_index for p in rows}),
               claim="props.root")
        return c.report

    # -- what it looks like --------------------------------------------------
    def previews(self, t, ctx=None):
        scene = self.scene(t)
        return {preview.SCENE: scene} if scene.meshes else {}

    def scene(self, t):
        """Every prop as a point, grouped by type.

        Points and no triangles: this file holds placements, and the prop's
        geometry is a `STREAMED.DAT` mesh reached through a type index whose
        table lives in the executable. Drawing a box per prop would invent a
        shape the file does not state.
        """
        out = mesh_mod.Scene(name="props")
        by_type = {}
        for p in t.props():
            if p.position is not None:
                by_type.setdefault(p.type_index, []).append(p.position)
        for index in sorted(by_type):
            name = "prop type %d" % index
            out.add_mesh(mesh_mod.Mesh(name=name, vertices=by_type[index],
                                       triangles=[], materials=[name]))
        from .bgdstage import _logical_scene
        return _logical_scene(out)


def _round(values, places=2):
    if not values:
        return ""
    return "(" + ", ".join("%.*f" % (places, v) for v in values) + ")"


register(Gen2PropsCodec)
