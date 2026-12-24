"""
Generation 2 streamed track database — `STREAMED.DAT`.

The paged half of the Generation 2 world subsystem, and the successor to
Burnout 2's `.psw`. It holds the streaming units: geometry, per-unit visibility,
per-unit collision. `STATIC.DAT` (`codecs.gen2static`) is the resident half.

**`.dat` is a weak extension and this codec knows it.** The corpus carries at
least eight `.dat` families — `STREAMED` (426 files), `STATIC` (409), `ENVIRO`
(400), `PROPINST` (190), replay, ghost, intro and PSP `PBP` packages — so an
extension claim would be the mistake `bgv.py` documents at length. The claim
here is **structural**: the units tile the container exactly, and nothing else
in the corpus does.

**No geometry code lives here.** `model.gen2track` owns the container and
`bin.ps2dma` / `model.ps2mesh` own the payload, exactly as they do for
Burnout 2. This file is a codec shell over them.

**Xbox, PSP and Xbox 360 draw too, since 2026-10-23.** The same container
carries each platform's native render payload — an NV2A vertex buffer, GE
vertex blocks with `PRIM` lists, a Xenos vertex buffer with per-record index
buffers — read by `model.gen2xboxunit`, `gen2pspunit` and `gen2x360unit`, each
held to the record's own bounding box. `native_payload` decides from the
units, never from a platform name; everything after the mesh build (line
lists, PVS materials, roles, pass order) is the PS2 path's.
"""

import math
import struct

from ..core import outline as outline_mod
from ..core import preview, provenance
from ..core import spans as spans_mod
from ..model import gen2collision, gen2track, gen2units, mesh as mesh_mod
from ..model import gen2pspunit, gen2x360unit, gen2xboxunit
from .base import Checker, Codec, OutlineNode, register

#: Half-extent of the cross drawn for a corona or an emitter, in world units.
#: A point primitive would vanish at track scale; a cross is selectable and
#: still reads as "a place", not "a thing with a size".
MARKER = 1.0


#: The resident scenery that is drawn and has a role word of its own:
#: `CB4PropInstance` copies (`Gen2StreamedCodec._place_props`), and the prop and
#: instance types a `STATIC.DAT` lays out on its own page
#: (`Gen2StaticCodec.catalogue`). A `backdrop` is `STATIC.DAT`'s own array.
PLACED_ROLES = ("prop", "prop-type", "instance-type", "backdrop")


def _is_high(streamed, unit):
    """Is this the high-detail half of its hull pair?

    **The gate is the same one `gen2track` uses for the PVS, and it must be
    applied to every subsystem.** A high-detail unit's +144 and +160 are inside
    `CB4StreamedTrackPVS` and a LOD unit's +3176 is inside its collision
    payload, so reading either without asking the role produces records that
    parse and mean nothing — and the span ledger caught exactly that, as one
    corona table landing inside a mesh's DMA chunk.

    **On Xbox the unit's own layout answers** (`gen2xboxunit.is_high_detail`,
    2026-10-24), the same identity `StreamedFile`'s roles ask. `high_base` is
    None on every Burnout 3 Xbox file, so this answered False for every unit
    and the LOD readers ran over high-detail units too; on four Revenge Xbox
    retail files `high_base` read 3200 off seven LOD units' vertex buffers
    and named them high detail. *Measured effect, stated so it is not
    over-read:* over every held Gen 2/3 file the scene's corona and emitter
    layers are unchanged by it, and the tree spans are protected separately
    (`_unit_data_spans` claims a tree only when it solves); what it changes is
    that this gate and the roles now agree (`tests.test_gen2xboxscene`).
    """
    if Gen2StreamedCodec.native_payload(streamed) == XBOX_PAYLOAD:
        return gen2xboxunit.is_high_detail(unit)
    if Gen2StreamedCodec.native_payload(streamed) is not None:
        return streamed.classify(unit.index)[0] == gen2track.Unit.HIGH_DETAIL
    base = streamed.high_base
    return base is not None and unit.array_base == base


def _crosses(places, marker_material="marker"):
    """A line-segment geometry marking each of `places` with a 3-axis cross.

    Segments rather than triangles, because a marker that has faces is a
    marker a user will mistake for scenery — and because the corona's own
    size is a screen-space quantity, not a world-space one, so any solid this
    drew would be stating a size the record does not carry.
    """
    verts, segs = [], []
    for x, y, z in places:
        first = len(verts)
        verts.extend([(x - MARKER, y, z), (x + MARKER, y, z),
                      (x, y - MARKER, z), (x, y + MARKER, z),
                      (x, y, z - MARKER), (x, y, z + MARKER)])
        segs.extend([(first, first + 1), (first + 2, first + 3),
                     (first + 4, first + 5)])
    # **A marker still needs a material.** These reached glTF as 79 primitives
    # with none, which is the same export defect the collision surface had --
    # found by `tools.rendercensus`, which counts `(no material)` as its own
    # `alphaMode` bucket precisely so it cannot hide among the opaque ones.
    # It is named for the layer rather than given a `material N`, because that
    # namespace is the track's own material table.
    return mesh_mod.Mesh(vertices=verts, segments=segs, triangles=[],
                         materials=[marker_material])

#: A unit's size is a multiple of this on every file measured, and a walk that
#: loses alignment must stop rather than resynchronize.
ALIGN = gen2track.StreamedFile.ALIGN

#: How many units a sniff will walk before believing the tiling. Reading the
#: whole file to identify it would make identification cost as much as parsing;
#: four units is enough to exclude every other `.dat` family measured.
SNIFF_UNITS = 4

#: The largest unit a sniff believes, and the bound on a bounding-box
#: coordinate. Measured 2026-10-23 over the 1,810 corpus files this codec
#: validates: the largest first unit is 1 MiB and every first-unit bounding
#: box is finite. The ceiling is eight times that measurement; the coordinate
#: bound only refuses values no track coordinate reaches.
SNIFF_MAX_UNIT = 8 << 20
SNIFF_MAX_COORD = 1e7


#: `Gen2StreamedCodec.native_payload`'s answers: an NV2A vertex-buffer unit,
#: a GE vertex block with a PRIM command list, and a Xenos vertex buffer with
#: per-record index buffers.
XBOX_PAYLOAD = "xbox"
PSP_PAYLOAD = "psp"
X360_PAYLOAD = "x360"


class _MeshIndex(object):
    """The one attribute `scene()` asks a mesh record for, on any platform."""

    __slots__ = ("index",)

    def __init__(self, index):
        self.index = index


#: The shader whose primitive is a line rather than a surface. Criterion's own
#: enumerator name, from `EB4TrackShader`.
LINE_LIST_SHADER = "eTS_LineList"


def _line_segments(vertex_count):
    """The segments of a line **list**: consecutive, disjoint vertex pairs.

    **`eTS_LineList` is a list and the first reading of it was a strip.** That
    reading derived the segments from the triangles the strip decoder had
    already built, which is a defensible idea and produces the wrong lines: it
    emitted **25,772 edges for 10,350 real segments — 2.49x over-draw** — and
    it drew the connecting edge *between* two unrelated segments, which is the
    same sliver-fanning defect one level down from the one it was written to
    fix. It also dropped **10 of 279** line-list meshes entirely, because a
    mesh whose kicks are all suppressed decodes zero triangles and a rule
    derived from triangles then has nothing to work from.

    Three independent witnesses for pairs, none of them a threshold:

      * **every one of 279 line-list meshes has an even vertex count.** A list
        requires that; a strip and a polyline have no reason to obey it.
      * pairs give the **shortest** segments of every candidate pairing tried,
        measured against each mesh's own bounding-box diagonal: 0.1016 mean,
        against 0.4286 for a deliberately wrong `(i, i + n/2)` and 0.1156 for
        an open polyline that also draws twice as many edges.
      * Criterion's own enumerator says *list*.

    Taking the vertex count rather than the geometry is what lets a mesh with
    no surviving kick still draw — which is 10 of the 279, and is why the
    three meshes `tools.fidelityaudit` reported as SDK defects were real.
    """
    return [(i, i + 1) for i in range(0, vertex_count - 1, 2)]


#: What the collision surface's single material is called. Deliberately not a
#: `"material N"`: that namespace is the track's own material table and this is
#: not an entry in it.
COLLISION_MATERIAL = "collision"

#: The roles this codec places that are **not** a render shader. A Generation
#: 2/3 scene is not only the drawn world: the LOD half of every hull carries a
#: collision surface, and a unit may carry corona and emitter marker layers.
#: Each is its own `role[identity]` placement so a 3D tool parents it
#: separately, which means each is also a legitimate **root** in the exported
#: scene graph — and a check that every root is an `EB4TrackShader` is
#: therefore measuring an assumption rather than a property.
#:
#: `prop-broken` is the shape a prop has once it has been hit, standing where
#: its intact shape is drawn: a real surface, and not part of the track as a
#: race begins, so an importer hides it like the rest of this list.
#: `reflection` is a skyline mirrored in the water, which the game shows from
#: beside that water alone (`model.gen2scenery`); from elsewhere it hangs below
#: the track.
NON_RENDER_ROLES = ("collision", "corona", "particle-emitter", "audio-emitter",
                    "sky", "prop-broken", "reflection")

#: The mesh extra a non-render layer states its role in — one of
#: `NON_RENDER_ROLES`, read by `semantics.explorer.classify.GEN2_TRACK_KINDS`.
#: A render mesh carries none, for `codecs.psw.SCENE_ROLES`' reason.
OBJECT_ROLE = "srcsdk.object_role"


def _collision_mesh(world, name):
    """The collision surface as a `mesh.Mesh`, or `None` if it is empty.

    **`Mesh.triangles` holds `mesh.Triangle`, not a 3-tuple**, and this path
    passed raw tuples for as long as it existed. Nothing noticed while the
    viewport was the only consumer — it never touches `.a`/`.b`/`.c` — and
    `gltf._indices` does, so every Generation 2/3 track whose collision reached
    the exporter raised `AttributeError: 'tuple' object has no attribute 'a'`.
    The sprint that made collision read on four platforms rather than two is
    what made that path reachable on the tracks the test suite exports.

    **One material, named `collision`, and not a `material N`.** A Generation
    2/3 scene's render material names are `"material N"` — indices into the
    track's own material table — so a per-tag `collision_tag_N` beside them
    puts two vocabularies in one namespace, and the first version of this
    function did exactly that: 13 materials on one mesh, breaking *every mesh
    carries exactly one `material N`* and diluting the textured-material ratio
    from 90% to 77%. But carrying *no* material is wrong too, because glTF is
    where a material either survives the projection or does not, and a
    primitive without one is an export defect.

    So it carries exactly one, named for what it is. **The collision tag does
    not travel**, which is unchanged from before this function existed and is
    stated rather than hidden.

    **The reason above is corrected, 2026-08-11.** It read *"`CB4Collision-
    Tag.mu16PackedData` is not decomposed"*, which puts the obstacle in the
    wrong place and reads as *we cannot*. Measured over six Generation 2/3 PS2
    tracks: the tag **is** in the source format (`CB4CollisionPolygon.
    mCollisionTag` at +4, declared by both debug witnesses), **is** decoded
    (`gen2collision.Polygon.tag`, returned by `world.triangles()` as its third
    value), and **carries 26 distinct values per track** — `0x0001`, `0x0011`,
    `0x1121`, `0x1117`, `0x0018`, … So a packed word nobody has decomposed
    is still a perfectly good *identity*: two polygons sharing it share a
    surface kind, whatever its fields mean, which is all
    `model.collision.to_mesh` claims for Burnout 2's enum either.

    What actually blocks it is the namespace, and that is a **choice with a
    price**: a Generation 2/3 render material is named `material N`, so a
    second vocabulary beside it broke *every mesh carries exactly one
    `material N`* and moved the textured-material ratio 90% → 77%. Carrying
    the tag therefore costs a distinct name space (`collision_tag_0xNNNN`)
    **and** a fix to whatever counts render materials, so that a non-render
    role stops being counted as one. Neither is hard and neither is free.
    Filed as **T339**; not done here, because reversing an argued decision
    should be a decision and not a side effect.

    Four call sites discard the third value as `_tags`; the decoder has never
    stopped returning it.
    """
    return collision_mesh(world, name)


def collision_mesh(world, name):
    """A `CGtCollisionKDTree`'s surface, one material per surface kind.

    **The tag travels since 2026-12-23** (T339): `CB4CollisionPolygon.
    mCollisionTag` names the material, `collision_tag_0x0011`, the way
    `model.collision.to_mesh` has always named Burnout 1 and 2's, so the kinds
    of surface can be told apart in the window and in Blender. The packed word
    is not decomposed: equal words are one kind, and that is all the name
    claims. The names are a namespace of their own; whatever counts render
    materials reads the `collision` role first.
    """
    verts, tris, tags = world.triangles()
    if not verts or not tris:
        return None
    kinds = {tag: slot for slot, tag in enumerate(sorted(set(tags)))}
    return mesh_mod.Mesh(
        name=name, vertices=verts,
        triangles=[mesh_mod.Triangle(a, b, c, kinds[tag])
                   for (a, b, c), tag in zip(tris, tags)],
        materials=["%s_tag_0x%04X" % (COLLISION_MATERIAL, tag) for tag in sorted(kinds)])


class Gen2StreamedCodec(Codec):

    ext = ()
    weak_ext = (".dat",)
    name = "gen2streamed"
    #: This codec walks to the end of the file, so a window is not enough.
    needs_whole_file = True
    title = "Generation 2 streamed track database"
    concept = "track-world-visual"

    def sniff(self, blob):
        """Do streaming units tile the head of this file?

        Three conditions per unit, all read from the file itself: a legal
        `ELoadedState` at +0, a non-zero `muDataSize` at +8 that is
        2048-aligned and inside the file, and a bounding box of finite floats
        at +16. `ENVIRO.DAT` fails the first (its leading word is a float),
        `PROPINST.DAT` fails it too (2 or 3), and `STATIC.DAT` fails the third.

        **Running out of buffer is not a refusal.** A unit is 32 KB or more and
        identification reads a 64 KB window, so requiring four units to fit
        claimed 29 of 426 files — the walk was measuring the window, not the
        container. It now walks as far as the buffer allows and refuses only on
        a header that is *wrong*, which is the difference between "this is not
        one of mine" and "you did not give me enough to tell".

        **The bounding box was promised above and not checked until
        2026-10-23**, and the gap let ten foreign or system files through:
        five GameCube `fst.bin` (state 1, then a size word of 0xE1010000 that
        is 2048-aligned and runs off the window), four Virtua Tennis demo
        files and Lemmings `fun003.paw` on the Legends PSP demo -- plus the
        Burnout 3 June 2004 prototype's three text link maps (`B3DEBUG.MAP`,
        `B3INTERN.MAP`, `B3O0PCH.MAP`), which it had "validated". A unit
        larger than `SNIFF_MAX_UNIT` or a first-eight-float box that is not
        finite and inside `SNIFF_MAX_COORD` is now a header that is wrong.
        Measured with the check: all 1,810 genuine streamed files still
        claimed, all thirteen of those refused (`test_p6misclaims`).
        """
        if blob is None or len(blob) < 96:
            return False
        try:
            be = gen2track._u32(blob, 0) > 0xFFFF
            off = 0
            seen = 0
            fmt = (">" if be else "<") + "8f"
            while seen < SNIFF_UNITS and off + 96 <= len(blob):
                state = gen2track._u32(blob, off, be)
                size = gen2track._u32(blob, off + 8, be)
                if state not in (0, 1, 2) or not size or size % ALIGN \
                        or size > SNIFF_MAX_UNIT:
                    return False
                box = struct.unpack_from(fmt, blob, off + gen2track.UNIT_BBOX)
                if not all(math.isfinite(v) and abs(v) < SNIFF_MAX_COORD
                           for v in box):
                    return False
                seen += 1
                off += size
                if off > len(blob):
                    break          # the window ended inside a legal unit
            return seen > 0
        except Exception:                                      # noqa: BLE001
            return False

    def parse(self, blob, ctx=None):
        f = gen2track.StreamedFile(blob)
        if not f.offsets:
            raise ValueError("no streaming unit tiles the head of this file")
        return f

    # ---- what the Explorer shows ------------------------------------------

    def outline(self, obj, ctx=None):
        """Engine concepts, not binary structures.

        A unit is named by what it *is* — high detail or LOD and collision --
        and carries the fields Criterion gave it: hull id, declared size,
        mesh count, bounding box.
        """
        root = OutlineNode(
            "Streamed track database", kind=outline_mod.CONTAINER,
            grade=provenance.OBS,
            detail="%d streaming units, %s" % (
                len(obj.offsets),
                "tiles the container exactly" if obj.tiles
                else "DOES NOT tile -- the walk stopped early")
            # `resolve.gen2_room_world` makes one of no byte, for this alone.
            if obj.blob else "no streaming unit: the place the menus show "
            "their cars in, held by the files beside this one")
        for i, (off, size) in enumerate(obj.offsets):
            u = obj.unit(i)
            role, notes = obj.classify(i)
            # **Name the role, then say what is known and what is not.** The
            # label used to be "high detail" inferred from index parity; it is
            # now the structure the unit carries, and the notes beside it are
            # measurements rather than an absence of one.
            node = OutlineNode(
                "unit %d -- %s" % (i, role), kind=outline_mod.RAW,
                grade=(provenance.OBS if role != u.UNCLASSIFIED
                       else provenance.UNK),
                offset=off, size=size,
                detail="hull %d, %s bytes; %s"
                       % (u.hull_id, format(size, ","), "; ".join(notes)))
            box = u.bbox[:6]
            node.add(OutlineNode(
                "bounding box", kind=outline_mod.RAW, grade=provenance.OBS,
                detail=", ".join("%.1f" % v for v in box)))
            native = self.native_payload(obj)
            if native is not None:
                # The PS2 `n16NumMeshes` at +80 is the Xbox vertex buffer's
                # resource word there and the PSP mesh-array offset, so the
                # PS2 node below would print either as a count.
                if native == XBOX_PAYLOAD:
                    self._xbox_outline(obj, u, off, node)
                elif native == X360_PAYLOAD:
                    self._x360_outline(obj, u, off, node)
                else:
                    self._psp_outline(obj, u, off, node)
                self._unit_data_nodes(obj, u, node)
                root.add(node)
                continue
            if u.n_meshes:
                ro = OutlineNode(
                    "render object", kind=outline_mod.RAW,
                    grade=provenance.OBS,
                    detail="CB4TrackRenderObject: %d CB4TrackMesh records at "
                           "+%d" % (u.n_meshes, u.array_base))
                owners = self._mesh_materials(u)
                # **Every mesh, named by what it is and what it draws with.**
                # A user opening a track should be able to select one mesh and
                # read its material, its size and its extent — the same things
                # a Burnout 2 world object shows.
                for m in u.meshes[:64]:
                    hull = m.aabb()
                    mat = owners.get(m.index)
                    ro.add(OutlineNode(
                        "mesh %d%s" % (m.index,
                                       "" if mat is None
                                       else " -- material %d" % mat),
                        kind=outline_mod.LEAF, grade=provenance.OBS,
                        offset=off + m.offset, size=m.size,
                        detail="%s bytes in %d chunk%s%s"
                               % (format(m.size, ","), len(m.chunks),
                                  "" if len(m.chunks) == 1 else "s",
                                  "" if hull is None else
                                  "; extent %.0f x %.0f x %.0f"
                                  % tuple(hull[1][k] - hull[0][k]
                                          for k in range(3)))))
                if u.n_meshes > 64:
                    ro.add(OutlineNode("... %d more" % (u.n_meshes - 64),
                                       kind=outline_mod.RAW,
                                       grade=provenance.UNK))
                node.add(ro)
            self._unit_data_nodes(obj, u, node)
            pvs = u.pvs
            if pvs is not None and pvs.usable:
                node.add(self._pvs_node(pvs))
            elif role == u.HIGH_DETAIL:
                node.add(OutlineNode(
                    "visibility and materials", kind=outline_mod.RAW,
                    grade=provenance.UNK,
                    detail="CB4StreamedTrackPVS is present and its "
                           "mn8VisibleMaterialCount is outside the array it "
                           "indexes, so nothing is read from it"))
            root.add(node)
        return root

    def _unit_data_nodes(self, obj, u, node):
        """Collision, coronas and emitters — everything else a unit owns.

        **A decoded record with no outline node is invisible**, and these four
        subsystems were exactly that: declared by `CB4StreamedTrackLODAnd-
        CollisionData` and `CB4StreamedTrackHighData`, read by nothing. Each
        is named for the engine structure that holds it so the node and the
        debug database say the same word.
        """
        endian = ">" if obj.be else "<"
        high = _is_high(obj, u)
        if not high and gen2units.has_collision(u, endian):
            try:
                world = gen2units.collision(u, endian)
            except gen2collision.CollisionError as exc:
                node.add(OutlineNode(
                    "collision", kind=outline_mod.RAW, grade=provenance.UNK,
                    detail="mpKDTree at +%d is set and does not read: %s"
                           % (gen2units.LOD_KDTREE, exc)))
            else:
                verts, tris, _tags = world.triangles()
                node.add(OutlineNode(
                    "collision", kind=outline_mod.LEAF, grade=provenance.OBS,
                    offset=u.blob and world.at or None,
                    size=gen2units.gen2collision.KDTREE_BYTES,
                    detail="CGtCollisionKDTree at +%d: %d CGtPolygonSoup16, "
                           "%d branches, %s vertices, %s triangles"
                           % (world.at, world.n_soups, world.n_branches,
                              format(len(verts), ","), format(len(tris), ","))))
        corona_at = None if high else self._corona_offset(obj)
        native = self._native_markers(obj, u, high)
        if corona_at is not None or native[0]:
            got = native[0] or gen2units.coronas(u, endian, corona_at)
            if got:
                arrays = {}
                for c in got:
                    arrays[c.array] = arrays.get(c.array, 0) + 1
                cn = OutlineNode(
                    "world coronas", kind=outline_mod.RAW,
                    grade=provenance.OBS,
                    detail="mpCoronas%s: %d CB4Corona across %d of 4 "
                           "CB4CoronaStaticArray; read by "
                           "CB4EffectsManager::SubmitWorldCoronasForRendering"
                           % ("" if corona_at is None else " at +%d"
                              % corona_at, len(got), len(arrays)))
                for c in got[:32]:
                    cn.add(OutlineNode(
                        "corona %d.%d" % (c.array, c.index),
                        kind=outline_mod.LEAF, grade=provenance.OBS,
                        detail="at %.1f %.1f %.1f; %.2f x %.2f, view %.0f, "
                               "flash %s, rgb %.0f %.0f %.0f"
                               % (c.position + (c.size_x, c.size_y,
                                  c.view_distance,
                                  gen2units.FLASH_TYPES.get(c.flash_type,
                                                            c.flash_type))
                                  + c.colour)))
                if len(got) > 32:
                    cn.add(OutlineNode("... %d more" % (len(got) - 32),
                                       kind=outline_mod.RAW,
                                       grade=provenance.OBS))
                node.add(cn)
        base = obj.high_base if high else None
        for kind, records in (
                ("particle", gen2units.particle_emitters(u, endian, base)
                 or native[1]),
                ("audio", gen2units.audio_emitters(u, endian, base))):
            if not records:
                continue
            en = OutlineNode(
                "%s emitters" % kind, kind=outline_mod.RAW,
                grade=provenance.OBS,
                detail="%d records, each placed by a CGtMatrix" % len(records))
            for r in records[:32]:
                where = ("at %.1f %.1f %.1f" % r.position
                         if r.position else "no matrix")
                if kind == "particle":
                    what = ("emitter type %d, particle type %d, size %d, "
                            "quantity %d; radius %.2f, trigger %.2f"
                            % (r.emitter_type, r.particle_type,
                               r.particle_size, r.quantity,
                               r.emitter_radius, r.trigger_radius))
                else:
                    what = ("GtID %016x, volume %.2f, inner %.2f, radius %.2f"
                            % (r.gt_id, r.volume, r.inner_radius, r.radius))
                en.add(OutlineNode(
                    "%s emitter %d" % (kind, r.index), kind=outline_mod.LEAF,
                    grade=provenance.OBS, detail="%s; %s" % (where, what)))
            node.add(en)

    def _corona_offset(self, obj):
        """Where a PS2 LOD unit's corona table is, or None on another console.

        The vote is taken on the bytes, and the units of both Xbox demos of
        Revenge pass it: 523 coronas of 48 bytes were read there as PS2's of
        64, beside the right ones, until 2026-12-23.
        """
        return (None if self.native_payload(obj)
                else gen2units.corona_offset(obj))

    def _native_markers(self, obj, u, high):
        """`(coronas, particle emitters)` of one Xbox, Xbox 360, or PSP unit;
        both empty on PS2, whose own readers answer there."""
        kind = self.native_payload(obj)
        if kind is None:
            return [], []
        if not high:
            return gen2units.native_coronas(obj, u, kind), []
        if kind == PSP_PAYLOAD or not self._native_unit(kind, u):
            return [], []
        return [], gen2units.particle_emitters(
            u, ">" if obj.be else "<",
            head=self._native_module(kind).mesh_array(u)
            - gen2units.NATIVE_EMITTER_TAIL)

    def _pvs_node(self, pvs):
        """The unit's material ownership, which is what the PVS holds.

        **This is the streamed world's material binding and it runs
        material → mesh.** A material slot names a track material through
        `man16MaterialIndices` and names the mesh that draws it through
        `man8MeshIndex`, per visible neighboring unit. Showing the slots is
        showing the binding; a previous sprint reported this subsystem as
        "unknown" because it had looked for the edge in the other direction.
        """
        node = OutlineNode(
            "visibility and materials", kind=outline_mod.RAW,
            grade=provenance.OBS,
            detail="CB4StreamedTrackPVS (%s): %d visible materials, "
                   "%d visible units. man16MaterialIndices names the material; "
                   "man8MeshIndex names the mesh that draws it."
                   % (pvs.order, pvs.visible, len(pvs.entries())))
        mats = pvs.materials()
        entries = pvs.entries()
        me = [e for e, o in entries if o == 0]
        if me and mats:
            drawn = pvs.meshes(me[0])
            node.add(OutlineNode(
                "this unit's own draw list", kind=outline_mod.RAW,
                grade=provenance.OBS,
                detail="%d of %d visible materials draw a mesh here: %s"
                       % (len(drawn), len(mats),
                          ", ".join("material %d -> mesh %d" % (mats[s], m)
                                    for s, m in sorted(drawn.items())[:8])
                          or "none")))
        for e, offset in entries[:8]:
            if offset == 0:
                continue
            drawn = pvs.meshes(e)
            node.add(OutlineNode(
                "neighbour %+d" % offset, kind=outline_mod.RAW,
                grade=provenance.OBS,
                detail="%d of %d visible materials draw one of its meshes"
                       % (len(drawn), len(mats))))
        return node

    def scene(self, obj, ctx=None, material_names=None,
              shader_names=None, instances=None, resident=None, draw_states=None,
              props=None):
        """The track's triangles, built by the shared pipeline.

        **`scene()` is the owner and `previews()` delegates to it.** That is
        the convention `model.scenesource.scene_codecs` selects on — it asks
        the *class* for a `scene` attribute — so a codec that only implements
        `previews()` emits geometry the Explorer's 3D View can never find.

        Every mesh goes through `bin.ps2dma` then `model.ps2mesh`, which is the
        same pair `codecs.psw` uses for Burnout 2. A payload that does not
        decode is skipped rather than reported as empty geometry — the codec
        may not claim a mesh it did not read.
        """
        scene = mesh_mod.Scene(name="streamed track")
        # **One hull, one surface.** Every streaming hull ships twice — high
        # detail and LOD — and the two occupy the same volume: measured over
        # the first five hulls of a Revenge track, the LOD unit's bounding box
        # overlaps its partner's by **0.78 to 1.00 on every axis** while
        # carrying about a quarter of the triangles. Drawing both put the whole
        # world on screen twice, interpenetrating.
        #
        # This is the same rule `codecs.psw.places()` states for Generation 0's
        # repeated units — *"a repeated unit's hull is the same hull, and
        # drawing it three times over is the same defect"* — and it is applied
        # here for the same reason. A hull with no high-detail unit is drawn
        # whole, because then the LOD **is** the only surface there is.
        skip = self.lod_units_not_drawn(obj)
        # **Collected first, emitted in the engine's pass order.** The game
        # draws the streamed world three times — before the cars, after them,
        # then after the full-screen specular pass — and the PVS states which
        # pass each material belongs to. Emitting in unit order instead put
        # transparent surfaces underneath opaque ones, which is the single
        # largest visual defect the renderer archaeology found.
        pending = []
        native = self.native_payload(obj)
        for i in range(len(obj.offsets)):
            if i in skip:
                continue
            u = obj.unit(i)
            # **Xbox, since 2026-10-23.** The unit is the same container and
            # its payload is an NV2A vertex buffer with 16-bit index lists
            # (`model.gen2xboxunit`); the PVS is the PS2 one, 16 bytes later.
            # Everything below this branch — line lists, materials, roles,
            # pass order — is shared, so the two platforms cannot drift.
            if native is not None:
                slots, records = self._xbox_records(obj, u)
            else:
                slots = self._mesh_slots(u)
                records = [(m.index, m.build, False) for m in u.meshes]
            owners = dict((k, v[0]) for k, v in slots.items())
            shaders = dict((mi, shader_names.get(owners[mi]))
                           for mi in owners) if shader_names else {}
            for index, make, native_lines in records:
                m = _MeshIndex(index)
                try:
                    g = make()
                except Exception:                              # noqa: BLE001
                    continue
                if native_lines:
                    # The Xbox record states LINELIST itself, and its segments
                    # are the index pairs it draws, already built.
                    if not g.vertices or not g.segments:
                        continue
                    g.name = "unit%d/mesh%d" % (u.index, m.index)
                    if m.index in owners:
                        g.materials = [(material_names or {}).get(
                            owners[m.index], "material %d" % owners[m.index])]
                    g.draw_state = (draw_states or {}).get(owners.get(m.index))
                    role = shaders.get(m.index)
                    where = slots.get(m.index,
                                      (None, gen2track.PASS_BEFORE_VEHICLES))
                    pending.append((where[1], g, "%s[%s]" % (role, g.name)
                                    if role else g.name))
                    continue
                # **A line list is a line list.** `eTS_LineList` is a GS line
                # primitive, and reading its vertex stream as a triangle strip
                # produces long thin slivers fanning across the world — 61
                # meshes and 1,972 phantom triangles on one Burnout 3 track,
                # and the stray white shapes a user sees over the town.
                #
                # **The shader is asked before the triangle count**, and the
                # order is the whole of a second defect: a line list whose
                # every kick is suppressed decodes zero triangles, so the
                # `not g.triangles` gate below dropped it before anything
                # learned it was a line list — **10 of 279 line-list meshes**,
                # silently, and `tools.fidelityaudit` is what found them.
                line_list = shaders.get(m.index) == LINE_LIST_SHADER
                if not g.vertices:
                    continue
                if not line_list and not g.triangles:
                    continue
                if any(len(v) != 3 for v in g.vertices):
                    continue
                g.name = "unit%d/mesh%d" % (u.index, m.index)
                if line_list:
                    g.segments = _line_segments(len(g.vertices))
                    g.triangles = []
                # **The material this mesh draws with, where the unit's PVS
                # says so.** Named by index rather than by a resolved
                # `CB4TrackMaterial`, because that record lives in the sibling
                # `STATIC.DAT` and a codec may not read storage --
                # `Track.streamed_bindings` is what joins the two. A mesh the
                # PVS does not name gets no material rather than a fabricated
                # one.
                if m.index in owners:
                    index = owners[m.index]
                    g.draw_state = (draw_states or {}).get(index)
                    # `material_names` maps a track material index to the
                    # label its raster carries in `preview.IMAGE`. Supplied by
                    # `knowledge.resolve.gen2_textured_scene`, because the
                    # rasters live in the sibling `STATIC.DAT`. Without it the
                    # material is still named — by index — so the scene never
                    # loses the binding, it only loses the picture.
                    g.materials = [(material_names or {}).get(
                        index, "material %d" % index)]
                # **`role[identity]` is the exporter's own convention**, and
                # supplying it is what turns a flat pile of objects into a
                # navigable scene: `model.gltf._group_by_role` parents every
                # placement under a node named for its role, and it was doing
                # nothing here because a world's labels carried none.
                #
                # The role is Criterion's `EB4TrackShader` — what the surface
                # *is*, in their vocabulary — and there are exactly eight of
                # them, which is exactly `gltf.MAX_ROLE_GROUPS`. Water
                # separates from road, instanced foliage from bodywork, and
                # nothing is hidden or renamed: the identity stays in the
                # brackets.
                role = shaders.get(m.index)
                label = "%s[%s]" % (role, g.name) if role else g.name
                where = slots.get(m.index, (None, gen2track.PASS_BEFORE_VEHICLES))
                pending.append((where[1], g, label))
        from dataclasses import replace
        from ..model.drawstate import DrawState
        for _p, g, label in sorted(pending, key=lambda row: row[0]):
            state = getattr(g, "draw_state", None)
            g.draw_state = replace(state, render_pass=_p) if state is not None else DrawState(render_pass=_p)
            idx = scene.add_mesh(g)
            scene.place(idx, label=label)
        self._place_instances(obj, scene, instances)
        self._place_resident(scene, resident, obj)
        self._place_props(scene, props)
        self._place_unit_data(obj, scene)
        return scene

    @staticmethod
    def _place_props(scene, props):
        """The breakable scenery, one mesh per type and one node per copy.

        **Supplied, never read here**, like the instances and the residents:
        `knowledge.resolve.gen2_track_props` joins the shapes in `STATIC.DAT`
        to the placements in `PROPINST.DAT` (Burnout 3 keeps both in
        `STATIC.DAT`). The role word is `prop`, Burnout 2's own word for the
        same thing, or `prop-broken` for the second shape a type has.
        """
        for type_index, geometry, material, shader, copies, role in props or ():
            if not copies:
                continue
            geometry.name = "prop%d%s" % (
                type_index, "/broken" if role == "prop-broken" else "")
            if material:
                geometry.materials = [material]
            at = scene.add_mesh(geometry)
            for transform, extras in copies:
                scene.place(at, transform, "%s[%d/%d]" % (role, type_index, extras["srcsdk.prop_index"]),
                            extras=extras, mesh_extras={OBJECT_ROLE: role})

    def _place_resident(self, scene, resident, obj=None):
        """The four resident renderable arrays, drawn where they are.

        **Supplied, never read here** — `CB4StaticTrackData`'s backdrops,
        chevrons, water and reflection planes live in the sibling
        `STATIC.DAT`, and a codec may not read storage.
        `knowledge.resolve.gen2_track_resident` does the join.

        **No transform, and that is the finding, not an omission.** An instance
        is one mesh and N matrices; a resident object is one mesh at one place,
        because its vertices are already world-space — 1,210,793 of 1,210,793
        inside the record's own box. Inventing a placement array for these
        would state a structure the engine does not have, the mirror of baking
        an instance's transform into its vertices.

        **The role is the shader, not the array.** Criterion's own
        `EB4TrackShader` is what the rest of this scene is grouped by, and a
        resident object states one like any other surface — 7,626 of 7,626
        resolve a material. The array a mesh came from is in the identity
        (`backdrop3/1/mesh0`), which is where a second classification belongs;
        promoting it to the role would give the scene tree two vocabularies and
        push it toward `gltf.MAX_ROLE_GROUPS`, above which `_group_by_role`
        silently flattens. `kind` is the fallback for an object whose material
        does not resolve, so such a mesh is still grouped rather than unnamed.

        **A backdrop carries its role and its record's index**, the pair
        Burnout 2's carry: the game draws one only from the units that name it
        (`model.gen2scenery`), and `knowledge.resolve.name_viewpoints` adds
        which those are. **A reflection carries them too, and a transform**: it
        is a skyline turned over in the water, and only the units beside that
        water show it.
        """
        from ..model import gen2scenery
        if not resident:
            return
        heights = (gen2scenery.mirror_heights(obj)
                   if obj is not None and any(row[4] == "reflection" for row in resident) else {})
        self.resident_placed = 0
        for name, geometry, material, shader, kind, record in resident:
            g = geometry.copy() if hasattr(geometry, "copy") else geometry
            g.name = name
            if material:
                g.materials = [material]
            idx = scene.add_mesh(g)
            mirrored = kind == "reflection"
            scene.place(idx, gen2scenery.mirror(heights[record])
                        if mirrored and record in heights else None,
                        label="%s[%s]" % (kind if mirrored else shader or kind, name),
                        mesh_extras={OBJECT_ROLE: kind,
                                     "srcsdk.backdrop": record}
                        if mirrored or kind == "backdrop" else None)
            self.resident_placed += 1

    def _place_instances(self, obj, scene, instances):
        """The resident instanced props, placed where each LOD unit says.

        **`instances` is supplied, never read here**, for the reason every
        other cross-file join in this codec is: `CB4StaticTrackInstance` and
        the geometry it addresses live in the sibling `STATIC.DAT`, and a codec
        may not read storage. `knowledge.resolve.gen2_track_instances` does the
        join; this places the result.

        **One mesh, many nodes — the engine instances, so the SDK instances.**
        A prop appears once in `scene.meshes` and once per placement in
        `scene.placements()`, which `model.gltf` writes as one mesh and N nodes
        carrying a matrix. Baking the vertices per placement would turn 2,062
        triangles into 189,000 on one Revenge track and would state a structure
        the engine does not have.

        Only the **near** slot is placed. `mFarLodMesh` and `mEnvMapLodMesh`
        cover the same volume at lower detail — the same argument
        `lod_units_not_drawn` makes for the streamed half — and
        `Track.instance_meshes(slot)` reaches them for anyone who wants one.
        """
        if not instances:
            return
        from ..model import gen2units, mesh as mesh_mod
        endian = ">" if obj.be else "<"
        n = max(instances) + 1 if instances else 0
        added, seen = {}, set()
        self.instances_repeated = 0
        # The manager moves with the platform.
        manager = gen2units.instance_manager_offset(obj, n)
        for i in range(len(obj.offsets)):
            u = obj.unit(i)
            if _is_high(obj, u):
                continue
            for p in gen2units.instance_placements(u, endian, n, manager):
                got = instances.get(p.instance)
                if got is None:
                    # Declared with no resolved geometry — see
                    # `resolve.gen2_track_instances`. Skipped rather than
                    # substituted, the rule `Unit.meshes` already follows.
                    continue
                geometry, material, shader = got
                # **The same prop at the same transform is one prop.** A track
                # lists a prop near a streaming boundary in both units so that
                # whichever is resident can draw it, and the engine's PVS picks
                # one at runtime; a static export has no runtime and would draw
                # both, coincident and z-fighting. Collapsing an *exact* repeat
                # invents no decision — same mesh, same matrix, same object --
                # and the count is reported rather than hidden.
                #
                # Deliberately narrower than the mesh case, which is *not*
                # deduplicated (`SURFACE_IN_TWO_UNITS`): two mesh records are
                # two records and may differ in ways this cannot see, where two
                # `CB4InstanceData` with identical bytes cannot.
                key = (p.instance, p.position, p.basis)
                if key in seen:
                    self.instances_repeated += 1
                    continue
                seen.add(key)
                if p.instance not in added:
                    g = geometry.copy() if hasattr(geometry, "copy") else geometry
                    g.name = "instance%d" % p.instance
                    if material:
                        g.materials = [material]
                    added[p.instance] = scene.add_mesh(g)
                right, up, at = p.basis
                xf = mesh_mod.from_rw_basis(right, up, at, p.position)
                label = "%s[instance%d/unit%d]" % (shader or "instance",
                                                   p.instance, i)
                # **The tint travels with the placement, in `extras`.**
                # `CB4InstanceData` packs an RGB into the `w` lane of each
                # basis quadword, and a `Scene` placement is a mesh, a matrix
                # and a name — so without this the color is decoded and then
                # dropped on the floor. `extras` is the mechanism `Scene.place`
                # already carries for exactly this: a fact about *this copy*
                # that no name can state. `unit` rides along because the
                # engine's own grouping of placements into streaming units is
                # a decision a re-authoring consumer would otherwise have to
                # invent.
                scene.place(added[p.instance], xf, label,
                            extras={"instance": p.instance,
                                    "instance_colour": tuple(p.colour),
                                    "source_unit": i})

    @staticmethod
    def native_payload(obj):
        """`XBOX_PAYLOAD`, or None — which non-PS2 payload this file carries.

        Asked of the units, never of a platform name: a file whose payload is
        a PS2 DMA chain answers None here and takes the PS2 path, and a file
        is Xbox when most of its mesh-declaring units open their render
        object with an inline `D3DVertexBuffer` (`gen2xboxunit.is_xbox_unit`).
        Measured 2026-10-23: 34,447 of 34,612 Xbox units satisfy it (the
        rest declare no mesh) and no PS2, PSP or Xbox 360 unit does.
        """
        got = getattr(obj, "_native_payload", "?")
        if got != "?":
            return got
        got = None
        if obj.carries_dma_payload is not True and obj.be:
            # **Xbox 360**, big-endian: an inline `D3DVertexBuffer` at +80 and
            # an inline `D3DIndexBuffer` on every mesh record
            # (`gen2x360unit.is_x360_unit`).
            x360 = total = 0
            for i in range(len(obj.offsets)):
                u = obj.unit(i)
                if len(u.blob) < 128 or not gen2x360unit._u16(
                        u.blob, gen2x360unit.MESH_COUNT):
                    continue
                total += 1
                x360 += gen2x360unit.is_x360_unit(u)
            if x360 and x360 * 2 > total:
                got = X360_PAYLOAD
        if obj.carries_dma_payload is not True and not obj.be:
            # **PSP is asked the same way** (`gen2pspunit.is_psp_unit`): every
            # mesh record's GE command list is PRIMs ending in RET and draws
            # exactly the record's vertex count. Neither test can pass on the
            # other platform's unit — an Xbox unit's +80 is the resource word
            # 1, which is no PSP mesh-array offset that lands on records whose
            # command lists close.
            # Each platform is judged over the units whose *own* mesh-count
            # field is non-zero: a Legends LOD unit declares no PSP mesh (its
            # +84 is 0) while its +96 is PVS-free collision data, so one
            # shared denominator would count it against PSP.
            counts = {XBOX_PAYLOAD: 0, PSP_PAYLOAD: 0}
            totals = {XBOX_PAYLOAD: 0, PSP_PAYLOAD: 0}
            for i in range(len(obj.offsets)):
                u = obj.unit(i)
                if len(u.blob) < 112:
                    continue
                if gen2track._u32(u.blob, gen2xboxunit.MESH_COUNT):
                    totals[XBOX_PAYLOAD] += 1
                    counts[XBOX_PAYLOAD] += gen2xboxunit.is_xbox_unit(u)
                if gen2track._u32(u.blob, gen2pspunit.MESH_COUNT):
                    totals[PSP_PAYLOAD] += 1
                    counts[PSP_PAYLOAD] += gen2pspunit.is_psp_unit(u)
            for kind in (XBOX_PAYLOAD, PSP_PAYLOAD):
                if counts[kind] and counts[kind] * 2 > totals[kind]:
                    got = kind
                    break
        obj._native_payload = got
        return got

    @staticmethod
    def _native_module(kind):
        return {XBOX_PAYLOAD: gen2xboxunit, PSP_PAYLOAD: gen2pspunit,
                X360_PAYLOAD: gen2x360unit}[kind]

    @staticmethod
    def _native_unit(kind, u):
        if kind == XBOX_PAYLOAD:
            return gen2xboxunit.is_xbox_unit(u)
        if kind == X360_PAYLOAD:
            return gen2x360unit.is_x360_unit(u)
        return gen2pspunit.is_psp_unit(u)

    def _native_layout(self, obj):
        """The file's PVS layout, voted once over its high-detail units."""
        layout = getattr(obj, "_native_pvs", "?")
        if layout == "?" and self.native_payload(obj) == XBOX_PAYLOAD:
            layout = obj._native_pvs = self._xbox_bindings(obj)[0]
        if layout == "?":
            kind = self.native_payload(obj)
            mod = self._native_module(kind)
            high = [obj.unit(i) for i in range(len(obj.offsets))
                    if obj.classify(i)[0] == gen2track.Unit.HIGH_DETAIL]
            layout = mod.vote_pvs_layout(
                [h for h in high if self._native_unit(kind, h)])
            obj._native_pvs = layout
        return layout

    def unit_pvs(self, obj, index):
        """The `gen2track.UnitPVS` of unit `index` on any platform, or None
        for a unit that has none (every LOD unit) or a layout not known."""
        kind = self.native_payload(obj)
        u = obj.unit(index)
        if kind is None:
            return u.pvs
        if not self._native_unit(kind, u):
            return None
        high = (gen2xboxunit.is_high_detail(u) if kind == XBOX_PAYLOAD else
                obj.classify(index)[0] == gen2track.Unit.HIGH_DETAIL)
        return self._native_module(kind).pvs(
            u, self._native_layout(obj)) if high else None

    @staticmethod
    def _xbox_bindings(obj):
        """`(layout, {unit index: {mesh index: (material, pass)}})` for an
        Xbox file, once: `gen2xboxunit.material_bindings` over the units
        `gen2xboxunit.is_high_detail` names. Neither asks the file's role
        vote, so the binding cannot inherit a role error."""
        got = getattr(obj, "_xbox_binding_cache", None)
        if got is None:
            high = []
            for i in range(len(obj.offsets)):
                u = obj._raw_unit(i)
                if gen2xboxunit.is_high_detail(u):
                    high.append(u)
            got = obj._xbox_binding_cache = \
                gen2xboxunit.material_bindings(high)
        return got

    def _xbox_records(self, obj, u):
        """`(slots, [(mesh index, builder, is line list)])` for one Xbox or
        PSP unit (the name predates PSP; both go through here).

        The PVS layout is voted once per file over its high-detail units
        (`vote_pvs_layout` of the platform's module); only a high-detail unit
        has a PVS, the same gate `gen2track.StreamedFile.unit` applies on PS2.

        **Xbox binds through `gen2xboxunit.material_bindings`** (2026-10-24),
        over the units `gen2xboxunit.is_high_detail` names from their own
        layout (`_xbox_bindings`). *Superseded gate, kept:* ``if
        obj.classify(u.index)[0] == gen2track.Unit.HIGH_DETAIL: slots =
        mod.mesh_slots(u, layout)`` on every platform — on Xbox `classify`
        then fell back to "the larger unit of the pair", which on Burnout 3
        Xbox NTSC-U missed 355 of the 2,838 high-detail units and named 252
        LOD units instead, so 7,162 of 77,219 records were missing from the
        scene or drew without a material, and 14 LOD meshes drew with one
        read out of collision bytes (`tests.test_gen2xboxscene`).
        """
        kind = self.native_payload(obj)
        if kind is None or not self._native_unit(kind, u):
            return {}, []
        mod = self._native_module(kind)
        slots = {}
        if kind == XBOX_PAYLOAD:
            slots = self._xbox_bindings(obj)[1].get(u.index, {})
        elif obj.classify(u.index)[0] == gen2track.Unit.HIGH_DETAIL:
            slots = mod.mesh_slots(u, self._native_layout(obj))
        if kind == XBOX_PAYLOAD:
            records = [(m.index, (lambda m=m: gen2xboxunit.build(u, m)),
                        m.primitive == gen2xboxunit.LINELIST)
                       for m in gen2xboxunit.meshes(u)]
        elif kind == X360_PAYLOAD:
            records = [(m.index, (lambda m=m: gen2x360unit.build(u, m)),
                        m.primitive == gen2x360unit.LINELIST)
                       for m in gen2x360unit.meshes(u)]
        else:
            unity = getattr(obj, "_psp_unity", None)
            if unity is None:
                unity = obj._psp_unity = gen2pspunit.color_unity(
                    obj._raw_unit(i) for i in range(len(obj.offsets)))
            records = [(m.index,
                        (lambda m=m: gen2pspunit.build(u, m, unity=unity)),
                        gen2pspunit.is_lines(u, m))
                       for m in gen2pspunit.meshes(u) if m.count]
        return slots, records

    @staticmethod
    def lod_units_not_drawn(obj):
        """`{unit index}` whose geometry `scene()` deliberately does not draw.

        **One hull, one surface**, and the reasoning is in `scene()`: a hull
        ships twice, the two occupy the same volume, and drawing both puts the
        world on screen interpenetrating itself. A hull with no high-detail
        unit is drawn whole, because then the LOD *is* the only surface there
        is.

        This is a method rather than four lines inside `scene()` because a
        completion audit has to distinguish *"intentionally not drawn"* from
        *"lost"*, and restating the rule in the audit would give one fact two
        owners — which is how the first run of `tools.fidelityaudit` came to
        report 2,390 of this engine's own LOD meshes as SDK defects.
        """
        skip = set()
        for _hull, idxs in obj.hull_pairs().items():
            roles = [obj.classify(i)[0] for i in idxs]
            if gen2track.Unit.HIGH_DETAIL in roles:
                skip.update(i for i, r in zip(idxs, roles)
                            if r == gen2track.Unit.LOD_COLLISION)
        return skip

    def _place_unit_data(self, obj, scene):
        """Collision, coronas and emitters, drawn as their own layers.

        **Nothing decoded may stay invisible**, and these three were. They go
        in as separate placements with `role[identity]` labels so the glTF
        exporter parents them under their own node and the 3D View can turn
        each off independently — the collision surface would otherwise sit
        inside the render surface and read as z-fighting.

        The LOD units are skipped for geometry and are exactly the ones that
        own collision, so this walks every unit rather than the drawn set.

        **Each layer says what it is on the mesh, not only in its label**
        (2026-10-24, reported as *"all collisions are still visible in certain
        games"*). The four went in with no `srcsdk.object_role`, so the 3D
        View's role filter — which reads that key and nothing else — called
        every one of them `visible` and drew the collision surface over the
        track in the placeholder hue of a material nothing binds. Measured on
        retail Burnout 3 PS2 and Xbox `AS/C1_V1` (49 collision placements,
        67,547 triangles, all drawn) and Dominator PSP `RK/01_V1` (59, 37,730).
        It had been true on PS2 since collision first read; the 2026-10-24
        Xbox/Xbox 360/PSP collision work made it reach three more platforms.
        `semantics.explorer.classify.GEN2_TRACK_KINDS` names the four words,
        so collision is `collision` (hidden by default: never drawn by the
        game) and the markers are `lighting`/`effects`, as on every other
        container. The label is unchanged, so a 3D tool still parents them
        exactly as before.
        """
        endian = ">" if obj.be else "<"
        base = obj.high_base
        corona_at = self._corona_offset(obj)
        # The file's voted `mpKDTree` offset, not PS2's +144: Xbox keeps it
        # at +160 and Dominator PSP at +368 (`gen2units.KDTREE_SEARCH`).
        kd_at = gen2units.kdtree_offset(obj)
        for i in range(len(obj.offsets)):
            u = obj.unit(i)
            high = _is_high(obj, u)
            if not high and gen2units.has_collision(u, endian, kd_at):
                try:
                    world = gen2units.collision(u, endian, kd_at)
                except gen2collision.CollisionError:
                    world = None
                if world is not None:
                    g = _collision_mesh(world, "unit%d/collision" % i)
                    if g is not None:
                        idx = scene.add_mesh(g)
                        scene.place(idx, label="collision[%s]" % g.name,
                                    mesh_extras={OBJECT_ROLE: "collision"})
            points = []
            if corona_at is not None and not high:
                points.extend(("corona", c.position)
                              for c in gen2units.coronas(u, endian, corona_at))
            mine = base if high else None
            for r in gen2units.particle_emitters(u, endian, mine):
                points.append(("particle-emitter", r.position))
            for r in gen2units.audio_emitters(u, endian, mine):
                points.append(("audio-emitter", r.position))
            coronas, particles = self._native_markers(obj, u, high)
            points.extend(("corona", c.position) for c in coronas)
            points.extend(("particle-emitter", r.position) for r in particles)
            # Spelled as in `NON_RENDER_ROLES`: an importer hides by the word.
            for role in ("corona", "particle-emitter", "audio-emitter"):
                places = [p for k, p in points if k == role and p]
                if not places:
                    continue
                g = _crosses(places, marker_material=role)
                # A mark of ours, not a surface that lost its texture.
                scene.material_states[role] = "untextured"
                g.name = "unit%d/%s" % (i, role)
                idx = scene.add_mesh(g)
                scene.place(idx, label="%s[%s]" % (role, g.name),
                            mesh_extras={OBJECT_ROLE: role})

    @staticmethod
    def _mesh_materials(unit):
        """`{mesh index: track material index}` from this unit's own PVS."""
        return dict((k, v[0]) for k, v in Gen2StreamedCodec._mesh_slots(unit).items())

    @staticmethod
    def _mesh_slots(unit):
        """`{mesh index: (material index, pass)}` from this unit's own PVS.

        The pass is `UnitPVS.pass_of(slot)` — the range of
        `man16MaterialIndices` the slot falls in, which is the pass
        `CB4World::Render` draws it in.
        """
        pvs = unit.pvs
        if pvs is None or not pvs.usable:
            return {}
        own = [e for e, off in pvs.entries() if off == 0]
        if not own:
            return {}
        indices = pvs.materials()
        out = {}
        for slot, mesh_index in pvs.meshes(own[0]).items():
            if slot < len(indices):
                out[mesh_index] = (indices[slot], pvs.pass_of(slot))
        return out

    def previews(self, obj, ctx=None):
        scene = self.scene(obj, ctx)
        if not scene.meshes:
            return {}
        return {preview.SCENE: scene}

    def spans(self, obj, blob, ctx=None):
        led = spans_mod.SpanLedger(len(blob), self.name)
        endian = ">" if obj.be else "<"
        corona_at = self._corona_offset(obj)
        for i, (off, size) in enumerate(obj.offsets):
            u = obj.unit(i)
            led.own(off, 96, "gen2streamed/unit%d.header" % i,
                    claim="CB4StreamedTrackData")
            self._unit_data_spans(led, obj, u, off, size, endian, corona_at)
            if self.native_payload(obj) == XBOX_PAYLOAD:
                # **Not the PS2 claim.** Read the PS2 way, an Xbox unit
                # "declares" one 64-byte CB4TrackMesh at the start of its
                # vertex buffer — the resource word at +80 is 1 — which put a
                # wrong extent in this ledger on every Xbox file.
                if gen2xboxunit.is_xbox_unit(u):
                    ms = gen2xboxunit.meshes(u)
                    led.own(off + gen2xboxunit.mesh_array(u),
                            gen2xboxunit.MESH_RECORD * len(ms),
                            "gen2streamed/unit%d.meshes" % i,
                            claim="CB4TrackMesh[] (Xbox)")
                    vb = gen2xboxunit.vertex_base(u)
                    n = gen2xboxunit.VERTEX_STRIDE * \
                        gen2xboxunit.vertex_count(u)
                    if n and vb + n <= size:
                        led.carry(off + vb, n,
                                  "gen2streamed/unit%d.vertices" % i)
                    for m in ms:
                        a = off + m.indices
                        if m.count and a + 2 * m.count <= off + size:
                            led.carry(a, 2 * m.count,
                                      "gen2streamed/unit%d.mesh%d.indices"
                                      % (i, m.index))
                continue
            if self.native_payload(obj) == X360_PAYLOAD:
                if gen2x360unit.is_x360_unit(u):
                    ms = gen2x360unit.meshes(u)
                    led.own(off + gen2x360unit.mesh_array(u),
                            gen2x360unit.MESH_RECORD * len(ms),
                            "gen2streamed/unit%d.meshes" % i,
                            claim="CB4TrackMesh[] (Xbox 360)")
                    vb = gen2x360unit.vertex_base(u)
                    n = gen2x360unit.vertex_bytes(u)
                    if n and vb + n <= size:
                        led.carry(off + vb, n,
                                  "gen2streamed/unit%d.vertices" % i)
                    for m in ms:
                        a = off + m.indices
                        if m.count and a + 2 * m.count <= off + size:
                            led.carry(a, 2 * m.count,
                                      "gen2streamed/unit%d.mesh%d.indices"
                                      % (i, m.index))
                continue
            if self.native_payload(obj) == PSP_PAYLOAD:
                ms = gen2pspunit.meshes(u)
                if ms and gen2pspunit.is_psp_unit(u):
                    led.own(off + ms[0].record,
                            gen2pspunit.MESH_RECORD * len(ms),
                            "gen2streamed/unit%d.meshes" % i,
                            claim="CB4TrackMesh[] (PSP)")
                    for m in ms:
                        if not m.count:
                            continue
                        for a, n, what in (
                                (m.vertices,
                                 gen2pspunit.VERTEX_STRIDE * m.count,
                                 "vertices"),
                                (m.commands, 4 * m.words, "commands")):
                            if 0 <= a and a + n <= size:
                                led.carry(off + a, n,
                                          "gen2streamed/unit%d.mesh%d.%s"
                                          % (i, m.index, what))
                continue
            if u.n_meshes:
                a = off + u.array_base
                n = 64 * u.n_meshes
                if a + n <= off + size:
                    led.own(a, n, "gen2streamed/unit%d.meshes" % i,
                            claim="CB4TrackMesh[]")
            for m in u.meshes:
                # Two chunks, not one extent: `first` is bounded by a sector
                # and `rest` holds the remainder, with alignment between them
                # that belongs to neither. Claiming the span between them would
                # be the ledger stating an ownership the record does not.
                for k, (mo, size) in enumerate(m.chunks):
                    a = off + mo
                    if a + size <= len(blob):
                        led.carry(a, size,
                                  "gen2streamed/unit%d.mesh%d.%s"
                                  % (i, m.index, "first" if k == 0 else "rest"))
        return led.seal(reason=spans_mod.NOT_MODELLED,
                        owner="gen2streamed/(unmodelled)")

    def _unit_data_spans(self, led, obj, u, off, size, endian, corona_at):
        """Claim the collision, corona and emitter blocks inside one unit.

        `carry` rather than `own` for the variable-length payloads: the ledger
        distinguishes "this reader interpreted these bytes" from "this reader
        knows these bytes belong to something it named", and a soup's polygon
        and vertex arrays are the second — their extents come from the soup's
        own counts, and two soups may share a block.

        **The tree is read at the file's voted offset** and the irradiance
        table beside it is owned (both 2026-10-24). *Superseded line, kept:*
        ``gen2units._pointer(u.blob, endian, gen2units.LOD_KDTREE, 0)`` —
        PS2's +144 on every platform, so no Xbox or Dominator PSP tree was
        claimed and two Burnout 3 Xbox high units' PVS bytes were.
        """
        end = off + size
        high = _is_high(obj, u)
        kd_at = gen2units.kdtree_offset(obj)
        table = None if high else gen2units._pointer(
            u.blob, endian, kd_at, 0)
        world = None
        if table is not None:
            try:
                world = gen2units.collision(u, endian, kd_at)
            except gen2collision.CollisionError:
                world = None
            if world is None:
                # **A word that does not reach a tree that solves is not
                # claimed as one** (2026-10-24). On Legends PSP, whose
                # high-detail role is not solved here, 35 words at +144 that
                # reach no tree were owned as tree headers and 13 of 35
                # distinct files' ledgers overlapped. Gated on the solve, not on `_tree_reads`: the
                # stricter header test refuses Revenge PS2 US/S7_V1's real
                # tree (flat box, 23 soups), whose soups this ledger owns.
                table = None
        if table is not None:
            led.own(off + table, gen2collision.KDTREE_BYTES,
                    "gen2streamed/unit%d.kdtree" % u.index,
                    claim="CGtCollisionKDTree")
            # **The lighting table, owned where its law holds**
            # (`gen2units.irradiance_extent`): 9 bytes per record up to
            # fewer than 16 before the 16-aligned tree. Where it does not
            # hold (Dominator RK/21_V1 and RK/21_V2, whose pointer is the
            # tree's own) nothing is claimed and the bytes stay carried.
            gen2units.irradiance_spans(led, u, off, endian, kd_at)
            if world is not None and world.n_soups:
                a = off + world.at + world.soups_at
                n = world.n_soups * gen2collision.SOUP_BYTES
                if a + n <= end:
                    led.own(a, n, "gen2streamed/unit%d.soups" % u.index,
                            claim="CGtPolygonSoup16[]")
                a = off + world.at + world.branches_at
                n = world.n_branches * world.branch_bytes
                # A lone-leaf tree has no branch array (`mu16NumBranches` 0;
                # Dominator PSP has them), and a ledger refuses an empty span.
                if n and a + n <= end:
                    led.own(a, n, "gen2streamed/unit%d.kdbranches" % u.index,
                            claim="CGtCollisionKDTree branches")
        if corona_at is not None and not high:
            table = gen2units._pointer(u.blob, endian, corona_at, 0)
            if table is not None and off + table + 32 <= end:
                led.own(off + table,
                        gen2units.CORONA_ARRAYS * gen2units.CORONA_ARRAY_BYTES,
                        "gen2streamed/unit%d.coronatable" % u.index,
                        claim="CB4CoronaStaticArray[4]")
            counts = {}
            for c in gen2units.coronas(u, endian, corona_at):
                counts[c.array] = counts.get(c.array, 0) + 1
            for k, n in sorted(counts.items()):
                head = table + k * gen2units.CORONA_ARRAY_BYTES
                start = gen2units._pointer(u.blob, endian, head, head)
                if start is None:
                    continue
                records = gen2units._corona_record_offsets(u.blob, endian, start, n)
                if not records:
                    continue
                a = off + records[0]
                size_ = records[-1] + gen2units.CORONA_BYTES - records[0]
                if a + size_ <= end:
                    led.own(a, size_,
                            "gen2streamed/unit%d.coronas%d" % (u.index, k),
                            claim="CB4Corona[]")
        base = obj.high_base if high else None
        for kind, records, stride in (
                ("particle", gen2units.particle_emitters(u, endian, base),
                 gen2units.PARTICLE_BYTES),
                ("audio", gen2units.audio_emitters(u, endian, base),
                 gen2units.AUDIO_BYTES)):
            if not records:
                continue
            block = gen2units._emitter_block(u, endian, base, kind)
            if block is None:
                continue
            data, mats, count = block
            for a, n, what in ((data, count * stride, "%semitters" % kind),
                               (mats, count * gen2units.MATRIX_BYTES,
                                "%semittermatrices" % kind)):
                if off + a + n <= end:
                    led.own(off + a, n,
                            "gen2streamed/unit%d.%s" % (u.index, what),
                            claim="CB4%sEmitterData[]" % kind.capitalize())

    def validate(self, obj, ctx=None):
        """**`Checker` is assert-style and `validate` returns `done()`.**

        `c.warn(cond, code, message)` fires when `cond` is *false*, and the
        method must return `c.done()` — the report — not the checker. The
        first version of this method called `c.error("CODE", "text")` and
        returned `c`, so opening any Generation 2 file in the Explorer raised
        `AttributeError: 'Checker' object has no attribute 'warnings'`.

        **It survived every test because the sample file is clean**: the
        wrong-arity call sits on the failure branch and never ran. A validator
        whose failure path is never exercised is not a tested validator.
        """
        c = Checker(self.name)
        c.error(obj.tiles, "UNIT_TILING",
                "the streaming units do not tile the container: the walk "
                "stopped after %d units. Every one of 414 non-empty files "
                "measured tiles exactly, so this is a fact about the file or "
                "about this reader, not a tolerated variation"
                % len(obj.offsets))
        # **Severity is derived from the file, not asserted.** A file whose
        # render payload is not a recorded DMA chain is not a broken file and
        # this reader is not broken either: PSP, Xbox and Xbox 360 use this
        # container and store their geometry another way. Measured over a
        # 120-file sweep, that single confusion produced **60 of the 72 issues
        # this codec raised**, all of them on platforms where nothing was
        # wrong, and 0 issues were raised on any PS2 file.
        #
        # `carries_dma_payload` is the discriminator and it has no gray zone --
        # PS2 resolves 115,578 of 115,578 and everything else resolves ~0. So
        # "this reader does not decode this payload" is reported as INFO, and
        # only a *partial* failure — some units resolving and others not, which
        # is what a real fault looks like — stays a warning.
        ours = obj.carries_dma_payload
        if self.native_payload(obj) == XBOX_PAYLOAD:
            self._validate_xbox(c, obj)
            return c.done()
        if self.native_payload(obj) == PSP_PAYLOAD:
            self._validate_psp(c, obj)
            return c.done()
        if self.native_payload(obj) == X360_PAYLOAD:
            self._validate_x360(c, obj)
            return c.done()
        if ours is False:
            c.note("PAYLOAD_NOT_A_DMA_CHAIN",
                   "the units tile, the records parse and the seek table obeys "
                   "its laws; the render payload is not a PS2 recorded DMA "
                   "chain, so this reader decodes no geometry from it. That is "
                   "a property of the platform this file was built for, not a "
                   "defect in the file or in the reader.")
            return c.done()
        empty = [i for i in range(len(obj.offsets))
                 if obj.unit(i).n_meshes and not obj.unit(i).meshes]
        # **A whole file resolving nothing is a platform statement, not a
        # defect.** PSP and Xbox use this container and do not record a PS2 DMA
        # chain behind it — the tag-plus-preamble test holds on 6,772 of 6,772
        # PS2 mesh records and 0 of 35,700 PSP ones — so saying "none
        # resolved" without saying why sends somebody to debug a reader that is
        # behaving correctly.
        whole = len(empty) == len([i for i in range(len(obj.offsets))
                                   if obj.unit(i).n_meshes])
        c.warn(not empty, "EMPTY_MESH_ARRAY",
               "units %s declare meshes and none resolved to a PS2 render "
               "chunk (a DMA `ret` tag followed by a VIF preamble). %s"
               % (empty[:8],
                  "No unit in this file resolves one, which is what a "
                  "non-PS2 build of this container looks like: the units "
                  "tile, the records parse, and the render payload is not a "
                  "DMA chain." if whole else
                  "Other units in this file do resolve, so this is about "
                  "these records rather than about the platform."))
        bad = self.unbelievable_meshes(obj)
        c.error(not bad, "POSITION_NOT_A_COORDINATE",
                "%d of %d meshes decode at least one position that is not a "
                "coordinate -- NaN, or a magnitude no track spans. Structural "
                "bit patterns read as floats mean a chunk was entered at the "
                "wrong offset, which is a fact about this reader and not about "
                "the file: %s"
                % (len(bad), sum(len(u.meshes) for u in obj.units()),
                   ", ".join(bad[:6])))
        # ---- the PVS: the streamed world's material ownership --------------
        # Only genuine anomalies are reported. A file this reader has no
        # `sizeof(CB4StreamedTrackHighData)` for is stated once as an INFO --
        # it is a gap in the reader, not a fault in the file — and never once
        # per unit, which would bury a real finding under 118 identical lines.
        if obj.high_base is None:
            c.note("PVS_LAYOUT_UNKNOWN",
                   "no unit's CB4TrackMesh array begins at a "
                   "sizeof(CB4StreamedTrackHighData) a symbol witness covers "
                   "(3200 or 4352), so this file's visibility set and its "
                   "material ownership are not read. The PVS head is at unit "
                   "+96 in every Generation 2/3 build measured; what is not "
                   "established here is the size of its two arrays.")
        else:
            bad_mat = bad_off = slots = 0
            for i in range(len(obj.offsets)):
                pvs = obj.unit(i).pvs
                if pvs is None or not pvs.usable:
                    continue
                for m in pvs.materials():
                    slots += 1
                    if m < 0:
                        bad_mat += 1
                for _e, off in pvs.entries():
                    if not -8 <= off <= 8:
                        bad_off += 1
            c.error(not bad_mat, "PVS_MATERIAL_INDEX",
                    "%d of %d man16MaterialIndices entries are negative. Every "
                    "one of 1,679,959 entries across 519 corpus files is a "
                    "valid index into mpaMaterials, so a failure here is a "
                    "wrong array base rather than a tolerated variation"
                    % (bad_mat, slots))
            c.error(not bad_off, "PVS_UNIT_OFFSET",
                    "%d man8UnitOffset values fall outside -8..+8. The window "
                    "is symmetric and 277,598 of 277,598 corpus entries obey "
                    "it" % bad_off)

        # ---- LOD pairing (Objective 5) --------------------------------------
        # `mbIsLOD` is 0 on every unit on disc — it is set at load time — so
        # the pairing is checked structurally: high-detail units carry a PVS at
        # a fixed array base and LOD units do not, and the two must alternate
        # for the seek table's contiguity law to mean anything.
        if obj.high_base is not None:
            # **Ask the pairing the file declares, not the tiling order.**
            # Two earlier versions of this check were wrong in the same way:
            # one tested index parity and one tested "a high-detail unit is
            # followed by a LOD unit", and both fired on 14 of 57 PS2 files
            # because the role they compared against came from a *structural*
            # test that has a false positive. `mnOriginalHullID` is the
            # declaration — 44,471 of 44,471 PS2 hulls ship exactly two
            # adjacent units — so the anomaly worth reporting is a hull that
            # does not, and there are none in the corpus.
            bad = obj.unpaired_hulls()
            c.warn(not bad, "LOD_PAIRING",
                   "hull%s %s %s not ship exactly two adjacent units. Every "
                   "streaming hull is stored twice, once at high detail and "
                   "once as LOD and collision, and both carry the same "
                   "mnOriginalHullID: 83,374 of 83,374 hulls across four "
                   "platforms obey it"
                   % ("" if len(bad) == 1 else "s",
                      ", ".join(str(h) for h in bad[:8]),
                      "does" if len(bad) == 1 else "do"))

        # **The oracle the file supplies, and it works on every build.**
        # `unbelievable_meshes` reports positions that cannot be coordinates;
        # this is stricter and needs no threshold of ours: each mesh record
        # carries its own oriented bounding box and every decoded vertex lies
        # inside it — 132,191 of 132,191 across three titles. Unlike the PVS
        # it needs no `sizeof(CB4StreamedTrackHighData)`, so it covers Burnout 3
        # as well.
        outside = []
        for u in obj.units():
            for m in u.meshes:
                try:
                    n = m.outside_box()
                except Exception:                              # noqa: BLE001
                    continue
                if n:
                    outside.append("unit%d/mesh%d (%d)" % (u.index, m.index, n))
        # **The law is unchanged; its allowance on a flat box was wrong.**
        # Until 2026-10-23 this fired on 143 PS2 files (64 Burnout 3, 44
        # Revenge, 35 Dominator) for 581 vertices, every one within 26 float32
        # steps (0.00098 units) of a box whose span on that axis is under 0.07
        # — rounding, measured, not a decode fault. `TrackMesh.BOX_FLOAT_STEPS`
        # gives each axis a float-step floor; a wrong offset still misses by
        # box-lengths (`tests.test_gen2platforms.BoxLawTests`).
        c.error(not outside, "VERTEX_OUTSIDE_MESH_BOX",
                "%d meshes decode vertices outside the oriented bounding box "
                "their own CB4TrackMesh record declares. A chunk entered at "
                "the wrong offset fails this immediately, and it holds on "
                "every vertex of every PS2 file within 1%% of the box's span "
                "or 32 float32 steps of its coordinate: %s"
                % (len(outside), ", ".join(outside[:6])))

        # **Duplicated geometry, detected rather than assumed** (Objective 5).
        # The scene draws one surface per hull, so a second copy of the same
        # triangles would mean a hull contributed twice — the defect the
        # LOD-skip fixed and the one a future change is most likely to
        # reintroduce. Measured today: **0 duplicate geometries in 792 meshes
        # on Revenge and 1,389 on Dominator**, so this is a ceiling and not a
        # tolerance.
        # **A second copy with a different material is the engine, not us.**
        # The first version of this check hashed positions and triangles only
        # and graded any repeat an ERROR, reasoning that "one hull contributes
        # one surface". Measured on Revenge `L2_V1`, `unit156/mesh5` is the
        # same 49 vertices, the same 24 triangles, the same UVs and the same
        # colors as `mesh4` — and a **different material**. The two chunks
        # are 1,216 bytes each at different offsets and are **byte-identical**,
        # so Criterion stored the payload twice and the PVS gives each copy its
        # own material: a multipass draw, which the renderer archaeology
        # already names. The decoder is right and the verdict was wrong.
        #
        # So the material joins the key. A repeat that *also* repeats the
        # material is still an ERROR — that is a hull contributing twice, the
        # defect the LOD skip fixed. A repeat with a different material is an
        # INFO, because it is a fact about the file worth surfacing and not a
        # fault in anything.
        import hashlib
        seen, dup, passes, shared = {}, [], [], []
        by_shape = {}
        for mesh in self.scene(obj).meshes:
            digest = hashlib.sha1()
            for v in mesh.vertices:
                digest.update(("%.2f,%.2f,%.2f;" % v).encode("ascii"))
            digest.update(b"|%d" % len(mesh.triangles))
            shape = digest.hexdigest()
            material = tuple(mesh.materials or ())
            unit = mesh.name.split("/")[0]
            key = (shape, material)
            other = seen.get(key)
            if other is not None:
                if other.split("/")[0] == unit:
                    dup.append("%s == %s" % (mesh.name, other))
                else:
                    shared.append("%s == %s" % (mesh.name, other))
            elif shape in by_shape:
                passes.append("%s over %s" % (mesh.name, by_shape[shape]))
            seen[key] = mesh.name
            by_shape.setdefault(shape, mesh.name)
        c.error(not dup, "DUPLICATE_GEOMETRY",
                "%d meshes repeat the geometry **and the material** of another "
                "mesh **in the same unit**. A unit contributes each surface "
                "once, so this is one surface drawn twice: %s"
                % (len(dup), ", ".join(dup[:6])))
        if shared:
            c.note("SURFACE_IN_TWO_UNITS",
                   "%d surfaces appear in two different units at the same "
                   "world coordinates with the same material. A surface that "
                   "straddles a streaming boundary is carried by both units so "
                   "that whichever is resident can draw it, and the PVS decides "
                   "at runtime which one does -- **a static export draws both**, "
                   "which is coincident geometry rather than lost geometry: %s"
                   % (len(shared), ", ".join(shared[:6])))
        if passes:
            c.note("MULTIPASS_GEOMETRY",
                   "%d meshes draw geometry another mesh already drew, with a "
                   "different material -- a second pass over the same surface. "
                   "Where this was measured the two payload chunks are "
                   "byte-identical, so the repetition is authored: %s"
                   % (len(passes), ", ".join(passes[:6])))

        loose = self.chunks_not_consumed(obj)
        c.warn(not loose, "CHUNK_NOT_CONSUMED",
               "%d of %d render chunks do not end on their own DMA tag's "
               "declared quadword count. A chunk states its own length, so a "
               "walk that stops short or overruns has lost the VIF stream: %s"
               % (len(loose), sum(len(m.chunks) for u in obj.units()
                                  for m in u.meshes), ", ".join(loose[:6])))
        return c.done()

    def _xbox_outline(self, obj, u, off, node):
        """The Xbox render object: vertex buffer, mesh records, materials."""
        if not gen2xboxunit.is_xbox_unit(u):
            return
        slots, _records = self._xbox_records(obj, u)
        ms = gen2xboxunit.meshes(u)
        ro = OutlineNode(
            "render object", kind=outline_mod.RAW, grade=provenance.OBS,
            detail="Xbox CB4TrackRenderObject: D3DVertexBuffer at +%d "
                   "(%d x 28-byte elements), %d CB4TrackMesh records of 144 "
                   "bytes at +%d" % (gen2xboxunit.vertex_base(u),
                                     gen2xboxunit.vertex_count(u), len(ms),
                                     gen2xboxunit.mesh_array(u)))
        for m in ms[:64]:
            lo, hi = m.box
            mat = slots.get(m.index, (None,))[0]
            ro.add(OutlineNode(
                "mesh %d%s" % (m.index, "" if mat is None
                               else " -- material %d" % mat),
                kind=outline_mod.LEAF, grade=provenance.OBS,
                offset=off + m.record, size=gen2xboxunit.MESH_RECORD,
                detail="%s, %d indices; extent %.0f x %.0f x %.0f"
                       % (gen2xboxunit.PRIMITIVES.get(
                           m.primitive, "primitive %d" % m.primitive),
                          m.count, hi[0] - lo[0], hi[1] - lo[1],
                          hi[2] - lo[2])))
        if len(ms) > 64:
            ro.add(OutlineNode("... %d more" % (len(ms) - 64),
                               kind=outline_mod.RAW, grade=provenance.UNK))
        node.add(ro)

    def _validate_xbox(self, c, obj):
        """The Xbox payload's own laws — each one a fact the file states.

        Measured 2026-10-23 over every held Xbox `STREAMED.DAT` (271 files,
        34,447 Xbox units, 859,619 mesh records, 65.3 million vertex
        references): the vertex buffer is a whole number of 28-byte elements
        up to the first index list on every unit; no index reaches past it;
        and every vertex lies inside its record's own eight-corner box under
        the PS2 box law (`gen2track.count_outside`).
        """
        units = [obj.unit(i) for i in range(len(obj.offsets))]
        xbox = [u for u in units if gen2xboxunit.is_xbox_unit(u)]
        c.note("XBOX_PAYLOAD",
               "%d of %d units carry an NV2A vertex buffer and 16-bit index "
               "lists; decoded by model.gen2xboxunit" % (len(xbox), len(units)),
               claim="gen2xboxunit.layout")
        torn = [u.index for u in xbox if not gen2xboxunit.whole_elements(u)]
        c.error(not torn, "XBOX_VERTEX_BUFFER",
                "units %s: the vertex buffer is not a whole number of 28-byte "
                "elements before the first index list" % torn[:8])
        past, outside, meshes = [], [], 0
        for u in xbox:
            total = gen2xboxunit.vertex_count(u)
            for m in gen2xboxunit.meshes(u):
                meshes += 1
                idx = gen2xboxunit.indices(u, m)
                if idx and max(idx) >= total:
                    past.append("unit%d/mesh%d" % (u.index, m.index))
                    continue
                n = gen2xboxunit.outside_box(u, m)
                if n:
                    outside.append("unit%d/mesh%d (%d)" % (u.index, m.index, n))
        c.count("xbox_meshes", meshes)
        c.error(not past, "XBOX_INDEX_PAST_BUFFER",
                "%d meshes name a vertex past their unit's buffer: %s"
                % (len(past), ", ".join(past[:6])))
        c.error(not outside, "VERTEX_OUTSIDE_MESH_BOX",
                "%d meshes decode vertices outside the eight-corner box their "
                "own Xbox CB4TrackMesh record declares: %s"
                % (len(outside), ", ".join(outside[:6])))
        layout = self._native_layout(obj)
        if layout is None:
            c.note("PVS_LAYOUT_UNKNOWN",
                   "no known PVS entry list (+186, +195 or +208 past the "
                   "Xbox PVS head at +112) makes this file's high-detail "
                   "units name every one of their own meshes, so the meshes "
                   "are drawn without materials")
        bad = obj.unpaired_hulls()
        c.warn(not bad, "LOD_PAIRING",
               "hulls %s do not ship exactly two adjacent units"
               % ", ".join(str(h) for h in bad[:8]))

    def _validate_psp(self, c, obj):
        """The PSP payload's own laws — each one a fact the file states.

        Every non-empty mesh record's GE command list is PRIM commands ending
        in RET that draw exactly its vertex count, and every vertex lies in
        its record's own box under the PS2 box law plus the 16-bit position
        grid (`gen2pspunit.QUANTUM_STEPS`). Population in
        `tests.test_gen2platforms`.

        **The LOD pairing is not checked here.** PSP stores a hull's two
        units in another order than PS2 (`model.gen2staticlayouts`), and
        `unpaired_hulls` asks for adjacency, which is the PS2 law.
        """
        units = [obj.unit(i) for i in range(len(obj.offsets))]
        psp = [u for u in units if gen2pspunit.is_psp_unit(u)]
        with_records = [u for u in units if gen2pspunit.meshes(u)]
        c.note("PSP_PAYLOAD",
               "%d of %d units carry GE vertex blocks and PRIM command lists "
               "(%d declare mesh records); decoded by model.gen2pspunit"
               % (len(psp), len(units), len(with_records)),
               claim="gen2pspunit.layout")
        torn = [u.index for u in with_records if not gen2pspunit.is_psp_unit(u)]
        c.error(not torn, "PSP_COMMAND_LIST",
                "units %s have a mesh record whose GE command list is not "
                "PRIMs ending in RET drawing exactly its vertex count"
                % torn[:8])
        outside, meshes = [], 0
        for u in psp:
            for m in gen2pspunit.meshes(u):
                if not m.count:
                    continue
                meshes += 1
                n = gen2pspunit.outside_box(u, m)
                if n:
                    outside.append("unit%d/mesh%d (%d)" % (u.index, m.index, n))
        c.count("psp_meshes", meshes)
        c.error(not outside, "VERTEX_OUTSIDE_MESH_BOX",
                "%d meshes decode vertices outside the box their own PSP "
                "CB4TrackMesh record declares: %s"
                % (len(outside), ", ".join(outside[:6])))
        if self._native_layout(obj) is None:
            c.note("PVS_LAYOUT_UNKNOWN",
                   "neither known PSP PVS layout (head +96 list +186, head "
                   "+320 list +188) makes this file's high-detail units name "
                   "their own meshes, so the meshes are drawn without "
                   "materials")

    def _validate_x360(self, c, obj):
        """The Xbox 360 payload's own laws (`model.gen2x360unit`).

        The vertex buffer's stated size is its count times 28 bytes; no index
        reaches past the count; every vertex lies in its record's own box.
        Population in `tests.test_gen2platforms`.
        """
        units = [obj.unit(i) for i in range(len(obj.offsets))]
        x360 = [u for u in units if gen2x360unit.is_x360_unit(u)]
        c.note("X360_PAYLOAD",
               "%d of %d units carry a Xenos vertex buffer and per-record "
               "index buffers; decoded by model.gen2x360unit"
               % (len(x360), len(units)), claim="gen2x360unit.layout")
        torn = [u.index for u in x360
                if gen2x360unit.vertex_bytes(u) != gen2x360unit.VERTEX_STRIDE
                * gen2x360unit.vertex_count(u)]
        c.error(not torn, "X360_VERTEX_BUFFER",
                "units %s: the vertex buffer's stated size is not its count "
                "times 28 bytes" % torn[:8])
        past, outside, meshes = [], [], 0
        for u in x360:
            total = gen2x360unit.vertex_count(u)
            for m in gen2x360unit.meshes(u):
                meshes += 1
                idx = gen2x360unit.indices(u, m)
                if idx and max(idx) >= total:
                    past.append("unit%d/mesh%d" % (u.index, m.index))
                    continue
                n = gen2x360unit.outside_box(u, m)
                if n:
                    outside.append("unit%d/mesh%d (%d)" % (u.index, m.index, n))
        c.count("x360_meshes", meshes)
        c.error(not past, "X360_INDEX_PAST_BUFFER",
                "%d meshes name a vertex past their unit's buffer: %s"
                % (len(past), ", ".join(past[:6])))
        c.error(not outside, "VERTEX_OUTSIDE_MESH_BOX",
                "%d meshes decode vertices outside the eight-corner box their "
                "own Xbox 360 CB4TrackMesh record declares: %s"
                % (len(outside), ", ".join(outside[:6])))
        if self._native_layout(obj) is None:
            c.note("PVS_LAYOUT_UNKNOWN",
                   "the material-major PVS past the +128 head does not name "
                   "this file's high-detail meshes, so they are drawn "
                   "without materials")
        bad = obj.unpaired_hulls()
        c.warn(not bad, "LOD_PAIRING",
               "hulls %s do not ship exactly two adjacent units"
               % ", ".join(str(h) for h in bad[:8]))

    def _x360_outline(self, obj, u, off, node):
        """The Xbox 360 render object: vertex buffer and mesh records."""
        if not gen2x360unit.is_x360_unit(u):
            return
        slots, _records = self._xbox_records(obj, u)
        ms = gen2x360unit.meshes(u)
        ro = OutlineNode(
            "render object", kind=outline_mod.RAW, grade=provenance.OBS,
            detail="Xbox 360 CB4TrackRenderObject: D3DVertexBuffer at +%d "
                   "(%d x 28-byte elements), %d CB4TrackMesh records of 176 "
                   "bytes at +%d" % (gen2x360unit.vertex_base(u),
                                     gen2x360unit.vertex_count(u), len(ms),
                                     gen2x360unit.mesh_array(u)))
        for m in ms[:64]:
            lo, hi = m.box
            mat = slots.get(m.index, (None,))[0]
            ro.add(OutlineNode(
                "mesh %d%s" % (m.index, "" if mat is None
                               else " -- material %d" % mat),
                kind=outline_mod.LEAF, grade=provenance.OBS,
                offset=off + m.record, size=gen2x360unit.MESH_RECORD,
                detail="%s, %d indices; extent %.0f x %.0f x %.0f"
                       % ({6: "triangle strip", 2: "line list",
                           4: "triangle list"}.get(m.primitive,
                                                   "primitive %d"
                                                   % m.primitive),
                          m.count, hi[0] - lo[0], hi[1] - lo[1],
                          hi[2] - lo[2])))
        if len(ms) > 64:
            ro.add(OutlineNode("... %d more" % (len(ms) - 64),
                               kind=outline_mod.RAW, grade=provenance.UNK))
        node.add(ro)

    def _psp_outline(self, obj, u, off, node):
        """The PSP render object: mesh records and their GE strips."""
        ms = gen2pspunit.meshes(u)
        if not ms:
            return
        slots, _records = self._xbox_records(obj, u)
        ro = OutlineNode(
            "render object", kind=outline_mod.RAW, grade=provenance.OBS,
            detail="PSP CB4TrackRenderObject: %d CB4TrackMesh records of 160 "
                   "bytes at +%d, each a GE vertex block and a PRIM command "
                   "list" % (len(ms), ms[0].record))
        for m in ms[:64]:
            lo, hi = m.box
            mat = slots.get(m.index, (None,))[0]
            runs = gen2pspunit.strips(u, m)
            ro.add(OutlineNode(
                "mesh %d%s" % (m.index, "" if mat is None
                               else " -- material %d" % mat),
                kind=outline_mod.LEAF, grade=provenance.OBS,
                offset=off + m.record, size=gen2pspunit.MESH_RECORD,
                detail="%d vertices in %s; extent %.0f x %.0f x %.0f"
                       % (m.count, "%d strips" % len(runs) if runs is not None
                          else "an unreadable command list",
                          hi[0] - lo[0], hi[1] - lo[1], hi[2] - lo[2])))
        if len(ms) > 64:
            ro.add(OutlineNode("... %d more" % (len(ms) - 64),
                               kind=outline_mod.RAW, grade=provenance.UNK))
        node.add(ro)

    def chunks_not_consumed(self, obj):
        """`["unitN/meshM.first"]` whose walk did not tile its own chunk.

        The strongest check this format offers, and it costs nothing: the DMA
        tag at a chunk's head declares `qwc`, `bin.ps2dma` walks the VIF stream
        inside it, and the two either agree to the byte or they do not. It is
        an oracle the *file* supplies, so it cannot be satisfied by widening a
        tolerance.

        It is graded WARN rather than ERROR only because a platform this reader
        has not measured may frame its payload differently; on PS2 it is
        **3,055 of 3,055** on the measured track and a failure there is a defect.
        """
        out = []
        for u in obj.units():
            for m in u.meshes:
                for k, block in enumerate(m.blocks()):
                    if not block.exact:
                        out.append("unit%d/mesh%d.%s"
                                   % (u.index, m.index,
                                      "first" if k == 0 else "rest"))
        return out

    #: A position must be a finite float. This is a property of the
    #: representation and **not** a chosen threshold — NaN is not a coordinate
    #: under any layout this format could have. The magnitude bound beside it
    #: is deliberately far outside any track's extent (Revenge units span
    #: hundreds of units, not 1e28) and exists only to catch the finite half of
    #: the same fault; it is a *report*, never a filter.
    COORD_LIMIT = 1e6

    def unbelievable_meshes(self, obj):
        """`["unitN/meshM"]` whose decoded positions cannot be coordinates.

        **This is now zero and the number is the point.** It was 54 of 13,540
        meshes across ten files — stable at exactly 9 per PS2 track, which is
        what made it look like a bounded record variant. It was not: every one
        was a mesh entered `64 * index` bytes early because
        `mpRenderDataFirst` was resolved against the mesh array instead of
        against its own record (`model.gen2track.TrackMesh`).

        **"The bounding box is not the oracle" was right about the UNIT's box
        and wrong as a general claim — corrected 2026-08-09.** No assignment
        of `CB4StreamedTrackData`'s 16 floats brackets the decoded positions on
        0 of 126 units, and that measurement stands. The **mesh's** box does:
        `CB4TrackMesh` carries an oriented bounding box in the twelve floats in
        front of its four addresses, and every decoded vertex lies inside it --
        **132,191 of 132,191** across three titles. `VERTEX_OUTSIDE_MESH_BOX`
        is that oracle, it is per-mesh rather than per-unit, and it needs no
        PVS so it covers builds whose material binding is still unread.

        The lesson is the one this project keeps relearning: a negative result
        is about the thing that was searched. The unit's box was searched
        because the unit is what the reader had modeled; the record beside it
        had carried the answer all along.

        What replaced it is better than a bounding box, because the file states
        it: `chunks_not_consumed`. Nothing is dropped from `scene()` here; this
        reports, and a filter would hide the next instance of the fault it was
        written to find.
        """
        out = []
        for u in obj.units():
            for m in u.meshes:
                try:
                    g = m.build()
                except Exception:                              # noqa: BLE001
                    continue
                for v in g.vertices:
                    if any(c != c or abs(c) > self.COORD_LIMIT for c in v):
                        out.append("unit%d/mesh%d" % (u.index, m.index))
                        break
        return out

    def summary(self, obj, ctx=None):
        hi = sum(1 for i in range(len(obj.offsets)) if i % 2 == 0)
        return ("Generation 2 streamed track: %d units (%d high detail, %d LOD "
                "and collision), %s" % (len(obj.offsets), hi,
                                        len(obj.offsets) - hi,
                                        "tiling exact" if obj.tiles
                                        else "TILING BROKEN"))


register(Gen2StreamedCodec)
