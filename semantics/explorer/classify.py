"""
semantics.explorer.classify — role from the array, and from nothing else.

`SCENE_SEMANTICS.md` §1 states the finding this module implements:

> **A render object's semantic role is the array it lives in.**

Burnout 2 tags nothing. There is no role field, no name string and no flag word
on any render object in any container — `OBJECT_GROUP_TAXONOMY.md` §4 records
the searches that established each of those absences. What exists instead is a
fixed set of named arrays per container, each handed to different code at a
different point in the frame.

So every row below is keyed on **which array pointer reached the object**, and
the reason text names that member. Three tempting alternatives were tested
against the corpus and refused (§5); this module honors all three refusals:

* **`mePipelineID` does not encode role.** Measured 0 on all 754 PS2 `.rcx`
  objects and on 976 of 1,090 `.pss` objects, and it reads as garbage on Xbox
  and GameCube. A constant cannot separate `main` from `shadow`, and a field
  that is garbage on two platforms would classify them wrongly. There is no
  pipeline table in this file.
* **Materials do not encode role.** A material answers *how is this drawn*;
  role answers *what is this for*. A car's body and its glass are two objects
  in the same array with different materials.
* **Stream order does not encode role across groups.** Arrays are separate
  allocations reached by separate pointers.

`unknown` is a first-class value and always carries a reason, exactly as
`EXPLORER_PRESENTATION_MODEL.md` §2 requires.

Stdlib-only.
"""
import collections

from . import roles as R

OBS, SUP, INF, UNK = "OBS", "SUP", "INF", "UNK"

Rule = collections.namedtuple(
    "Rule", "node_type role grade reason group gate claims unknowns")


def rule(node_type, role, grade, reason, group="", gate="", claims=(),
         unknowns=()):
    R.validate_type(node_type)
    R.validate_role(role)
    return Rule(node_type, role, grade, reason, group, gate, tuple(claims),
                tuple(unknowns))


# ---------------------------------------------------------------------------
# .rcx / .rcf — race cars
#
# RaceCarStreamStructure declares four counted arrays, and the two draw
# functions touch disjoint offset sets: CRaceCar::Draw @0x00236AD0 reads
# 0x28 0x2C 0x30 0x38 0x5C 0x7C 0x88 0xD00 and never 0x80/0x84;
# CRaceCar::DrawShadow @0x00237C60 reads 0x34 0x80 0x84 0xD00 and nothing else.
# ---------------------------------------------------------------------------
RCX_KINDS = {
    "main": rule(
        R.RENDER_OBJECT, R.VISIBLE, OBS,
        "reached through mpMainObjects (+0x38), counted by mnNumMainObjects "
        "(+0x28) -- drawn by CRaceCar::Draw",
        group="main", claims=("rcx.header", "rcx.renderdata")),
    "wheel": rule(
        R.RENDER_OBJECT, R.VISIBLE, OBS,
        "reached through mpWheelObject (+0x7C). One mesh, drawn mnNumWheels "
        "(+0x30) times through mWheelMatrices -- not four meshes",
        group="wheel", gate="skipped when the wheel is eWS_LOOSE",
        claims=("rcx.wheelcount", "rcx.placement")),
    "shadow": rule(
        R.RENDER_OBJECT, R.SHADOW, OBS,
        "reached through mpMainShadowObject (+0x80) or mpWheelShadowObject "
        "(+0x84) -- offsets CRaceCar::Draw never touches, drawn only by "
        "CRaceCar::DrawShadow through lpCarShadowPipeline",
        group="shadow", claims=("rcx.shadow", "rcx.placement")),
    "flying": rule(
        R.RENDER_OBJECT, R.DETACHABLE, OBS,
        "reached through mpFlyingOffObjects[8] (+0x5C). Four independent "
        "arrays agree on eight slots, and CRaceCar::Draw skips the multiply "
        "by the car matrix when mabBodyworkAttached[slot] is zero -- the part "
        "is already in world space because it is no longer attached",
        group="flying",
        gate="drawn in car space while mabBodyworkAttached[slot] is set, in "
             "world space once it is not",
        claims=("rcx.placement",)),
}

# Non-render-object groups of a car, by attribute name on the parsed model.
RCX_EXTRAS = collections.OrderedDict([
    ("bbox", rule(R.VOLUME, R.PROXY, OBS,
                  "mBBox -- the AABB of the placed main and flying objects; "
                  "it matches exactly on 22/22 PS2 cars",
                  group="proxy", claims=("rcx.placement",))),
    ("wheel_radii", rule(R.HELPER_NODE, R.HELPER, OBS,
                         "mrWheelRadii (+0x10) -- the physics radius per "
                         "wheel", group="helper", claims=("rcx.header",))),
    ("main_matrix", rule(R.HELPER_NODE, R.HELPER, OBS,
                         "mMainMatrix -- zero-filled on disc and set to "
                         "identity by FixupRCXFile; runtime scratch, never "
                         "applied", group="helper", claims=("rcx.placement",))),
])

# ---------------------------------------------------------------------------
# .pc1/.pc2/.pcf/.ac2/.ac3/.ac4 — Generation 0's vehicle.
#
# `RaceCarHeader` (Burnout 1's DWARF, 136 bytes) names every atomic in the
# car: `pBodyAtomic`, `pWheelAtomics[10]`, `pBodyLODAtomic`. The join to the
# clump's own atomic list is exact — 1,128 of 1,128 atomics across 189 corpus
# files — so a role here is *read*, never inferred from a mesh's size or its
# material. Generation 1 says the same things through
# `RaceCarStreamStructure`, which is why these rules read like `RCX_KINDS`:
# one engine, two containers.
# ---------------------------------------------------------------------------
PCF_KINDS = {
    "body": rule(
        R.RENDER_OBJECT, R.VISIBLE, OBS,
        "pBodyAtomic (+8) -- the car's shell, and one RpGeometry. Criterion "
        "authored it as a single atomic and split it by material inside: its "
        "RpMeshHeader declares one RpMesh per material and every triangle "
        "carries its own index, so nothing here is merged",
        group="main", claims=("pcf.header", "pcf.geometry")),
    "wheel": rule(
        R.RENDER_OBJECT, R.VISIBLE, OBS,
        "pWheelAtomics[10] (+12) -- ten slots, four live on a car. One mesh "
        "drawn once per slot, exactly as Generation 1's mpWheelObject is: "
        "three of the four carry a null geometry pointer on disc",
        group="wheel", claims=("pcf.header",)),
    "body_lod": rule(
        R.RENDER_OBJECT, R.LOD, OBS,
        "pBodyLODAtomic (+52), the sole atomic of pClumpLOD -- the distant "
        "form of pBodyAtomic, roughly a twentieth of its triangles",
        group="lod", claims=("pcf.header", "pcf.geometry")),
}

#: The three materials `RaceCarHeader` names by role. A material it does not
#: name is ordinary bodywork — a state, not an unidentified object.
PCF_MATERIALS = collections.OrderedDict([
    ("shiny_coloured", rule(
        R.HELPER_NODE, R.HELPER, OBS,
        "pShinyColouredMaterial (+56) -- the material the player's color "
        "choice is written into", group="helper", claims=("pcf.header",))),
    ("shiny", rule(
        R.HELPER_NODE, R.HELPER, OBS,
        "pShinyMaterial (+60) -- unpainted reflective trim; null on most "
        "cars in the corpus", group="helper", claims=("pcf.header",))),
    ("glass", rule(
        R.HELPER_NODE, R.VISIBLE, OBS,
        "pGlassMaterial (+64) -- the windows. It names no texture at all, "
        "which is why the mesh drawn with it reports no material name",
        group="helper", claims=("pcf.header",))),
])

PCF_EXTRAS = collections.OrderedDict([
    ("model_bbox", rule(R.VOLUME, R.PROXY, OBS,
                        "modelBBox (+104) -- the render extent, and the "
                        "oracle for the decode: 99.448% of decoded vertices "
                        "lie inside it",
                        group="proxy", claims=("pcf.geometry",))),
    ("physics_bbox", rule(R.VOLUME, R.COLLISION, OBS,
                          "physicsBBox (+80) -- the collision extent, stated "
                          "separately from the render one",
                          group="proxy", claims=("pcf.header",))),
    ("tags", rule(R.HELPER_NODE, R.HELPER, OBS,
                  "pTags (+68) -- PositionTag, 16 bytes each: the attachment "
                  "points the runtime hangs effects and wheels on",
                  group="helper", claims=("pcf.header",))),
    ("corona_tags", rule(R.LIGHT, R.LIGHTING, OBS,
                         "pCTags (+72) -- CoronaTag, 32 bytes each: the "
                         "car's lamps", group="helper",
                         claims=("pcf.header",))),
    ("sub_bbox", rule(R.VOLUME, R.COLLISION, OBS,
                      "pSubBBox (+76) -- BoundingBoxTag, 52 bytes each: the "
                      "per-part boxes crash deformation works against",
                      group="proxy", claims=("pcf.header",))),
])


def for_pcf(role):
    """A role name from `RaceCarHeader`, or an honest refusal."""
    if role.startswith("wheel") and role[5:].isdigit():
        return PCF_KINDS["wheel"]
    return PCF_KINDS.get(role, rule(
        R.RENDER_OBJECT, R.UNKNOWN_ROLE, UNK,
        "this atomic is in the clump's list and no RaceCarHeader slot points "
        "at it. Measured on 1,128 of 1,128 corpus atomics, that does not "
        "happen -- so it is a fact about this file, not a gap in the table",
        claims=("pcf.header",)))


# ---------------------------------------------------------------------------
# .pss — the static world. Nine named arrays; every one of them is drawn.
# ---------------------------------------------------------------------------
#: **T36 is withdrawn here, and the register said so before the measurement
#: did.** These two carried `blocked: unknown algorithm` citing T36,
#: *"cross-file scene assembly"*. T36's own 2026-08-03 audit records that the
#: assembly shipped and that what remained was narrower: *"put the instance
#: transforms into the Scene"*. That landed too.
#:
#: Measured through `knowledge.resolve.track_world_scene` — the one call the
#: exporter, the viewport and the Blender bundle all make — over **all 30
#: Burnout 2 PS2 retail worlds**:
#:
#:     instance      431 meshes → 24,992 placements, 24,992 carrying a matrix
#:     lit_instance   42 meshes →  4,284 placements,  4,284 carrying a matrix
#:
#: Not one placement is missing its transform, and the two populations are the
#: same ones the two-idiom measurement scored at worst `|dot|` 0.000000 --
#: which is what says the matrices are read correctly and not merely present.
#: An instance is one mesh drawn N times, so `meshes` and `placements` are
#: deliberately both stated: reporting 431 understates the scene and reporting
#: 24,992 overstates the geometry.
PSS_OBJECTS = {
    "instance": rule(R.RENDER_OBJECT, R.VISIBLE, OBS,
                     "reached through mpInstanced -- scenery drawn many times "
                     "from one mesh through PSSInstanceInfo.mpLTM, which the "
                     "scene carries as a placement matrix",
                     group="instance", claims=("pss.renderobjects",
                                               "pss.instancestride")),
    "lit_instance": rule(R.RENDER_OBJECT, R.VISIBLE, OBS,
                         "reached through mpLitInstanced -- a stock "
                         "RwMatrixTag per placement, where mpInstanced holds "
                         "Criterion's own 64-byte record",
                         group="lit_instance",
                         claims=("pss.renderobjects",
                                 "pss.instancestride")),
    "prop": rule(R.RENDER_OBJECT, R.ANIMATION, OBS,
                 "reached through mpPropObjects, and animated by "
                 "CStaticWorld::AnimateProps @0x00242EC0 -- visible geometry "
                 "that also moves",
                 group="prop", gate="animated per frame by AnimateProps",
                 claims=("pss.renderobjects",)),
    "sky": rule(R.RENDER_OBJECT, R.VISIBLE, OBS,
                "reached through mpSky. The sky is its own object, not part "
                "of the backdrops", group="sky",
                claims=("pss.renderobjects",)),
    #: **Generation 0's second sky clump** (register row RC-V23). Its own
    #: word, not `sky` and not `backdrop`, because the file gives it its own
    #: pointer and the corpus says it is a different thing from both.
    #:
    #: *Observed*: `pSkySClump` is a named member of Burnout 1's
    #: `PSSStaticWorld`, read from that build's own DWARF and spelled once, as
    #: `codecs.pss.B1_OFF_SKYS_CLUMP`; walking it decodes **27 atomics in 37
    #: meshes across all 16 Burnout 1 PS2 `.pss`** (measured 2026-09-06,
    #: `reconciliation/harnesses/pssclumps.py`), so the pointer is populated
    #: on every file of the population and not on one witness.
    #:
    #: *Measured*, and the reason it is not folded into either neighbour:
    #: `knowledge.resolve.RESIDENT_WORLD_SPACE` records the largest absolute
    #: vertex coordinate each resident kind reaches, and `sky_s` spans
    #: **1295.30 to 3776.46 over 16 files** — track scale, like `backdrop`
    #: (2612.48-3713.45) and `water` (1308.31-3605.73) — while `sky` is a
    #: **unit dome, 0.50 to 1.00 on all 46 files of both generations**. So it
    #: is world-space scenery and it is not the camera-relative dome.
    #: `codecs.pss.B1_SCENE_ROLE` refuses to map it onto `backdrop` for the
    #: matching reason: nothing measured says the two are the same array.
    #:
    #: **A backdrop, by its consumer (2026-12-23).** `CSky::RenderBeforeWorld`
    #: in the 2001-09-12 prototype (0x00164340) draws the sky, then up to three
    #: atomics of this clump: the pieces the current world unit names by number
    #: (`psw.StreamedWorld.backdrops_of`), as Generation 1's units name their
    #: `mpOpaqueBackdrops`. Until then this row said `visible`, SUP, because
    #: no render function had been located.
    "sky_s": rule(R.RENDER_OBJECT, R.BACKDROP, OBS,
                  "reached through pSkySClump, Generation 0's sky stream "
                  "(codecs.pss.B1_OFF_SKYS_CLUMP) -- far scenery in world "
                  "space, drawn piece by piece from the units that name it "
                  "(CSky::RenderBeforeWorld)",
                  group="sky_s",
                  claims=("pss.image", "pss.renderobjects")),
    "backdrop": rule(R.RENDER_OBJECT, R.BACKDROP, OBS,
                     "reached through mpOpaqueBackdrops", group="backdrop",
                     claims=("pss.renderobjects",)),
    "backdrop_alpha": rule(R.RENDER_OBJECT, R.BACKDROP, OBS,
                           "reached through mpTransBackdrops",
                           group="backdrop_alpha",
                           claims=("pss.renderobjects",)),
    "water": rule(R.RENDER_OBJECT, R.VISIBLE, OBS,
                  "reached through mpWater", group="water",
                  claims=("pss.renderobjects",)),
    "chevron": rule(R.RENDER_OBJECT, R.VISIBLE, OBS,
                    "reached through mpChevrons -- the corner warning markers",
                    group="chevron",
                    gate="each chevron is gated by mabChevronExists",
                    claims=("pss.renderobjects",)),
}

PSS_COLLECTIONS = collections.OrderedDict([
    ("materials", rule(R.MATERIAL, R.VISIBLE, OBS,
                       "mpMaterials -- PSSMaterial records. A material "
                       "selects a shader; it never encodes a role",
                       claims=("pss.image",))),
    #: **T32 is withdrawn, and it was closed in the register on 2026-08-03.**
    #: This cited T32 to say the pixels behind these descriptors do not
    #: decode. Measured over the Burnout 2 retail corpus, per raster rather
    #: than per file: **PS2 5,667 of 5,667** `.pss` rasters declare their
    #: pixels and decode to a viewable image, and **GameCube 8,207 of 8,207**
    #: do the same — the two populations `model.pixels` also re-encodes
    #: byte-exact. There is no platform in this title where the claim holds.
    ("rw_textures", rule(R.TEXTURE, R.VISIBLE, OBS,
                         "mpTextures -- RwTexture records, each naming an "
                         "RwRaster whose pixels are in this file",
                         claims=("pss.image",))),
    ("weather", rule(R.LIGHT, R.LIGHTING, OBS,
                     "maWeatherInfo[3] -- PSSSceneInformation for the off, "
                     "minimum and maximum weather states: ambient, "
                     "directional and specular colors, fog, sun corona",
                     claims=("pss.weather",))),
    ("sound_emitters", rule(R.AUDIO, R.HELPER, OBS,
                            "mpSoundObjects -- ambient sound emitters placed "
                            "in the world; no surface",
                            claims=("pss.image",))),
    ("prop_matrices", rule(R.HELPER_NODE, R.HELPER, OBS,
                           "the per-prop placement matrices",
                           claims=("pss.renderobjects",))),
])

# ---------------------------------------------------------------------------
# .psw — the streamed world. One array of meshes per unit, plus the unit's
# own proxy, collision and visibility data.
# ---------------------------------------------------------------------------
PSW_MESH = rule(
    R.RENDER_OBJECT, R.VISIBLE, OBS,
    "reached through the unit's mpObjects -- the visual track. The logical "
    "and visual worlds are proven to be one world: 652/652 .bgd grid slots "
    "fall inside a .psw hull",
    group="unit",
    claims=("psw.renderdata", "psw.sameworld"))

PSW_HULL = rule(
    R.VOLUME, R.PROXY, OBS,
    "mBBox -- a convex quad prism, not an axis-aligned box: four coplanar "
    "base corners with the height in the fourth component. Aug 5 stored the "
    "derived PSWFastHull beside it",
    group="proxy", claims=("psw.hull", "psw.prism"))

PSW_PRISM = rule(
    R.VOLUME, R.PROXY, OBS,
    "the 64 bytes after the render record -- the mesh's own bounding prism",
    group="proxy", claims=("psw.prism",))

#: **The tree is walked, and this rule used to say it was not.**
#:
#: Its reason read *"the pointer and its fixup are [OBS]; the serialized tree
#: layout is unrecovered"*, and it cited `G9`, whose own subject is `.bcd` --
#: which `codecs.bcd` documents at length as **replay camera data, not
#: collision**. Both halves were false, and between them they put **78 of a
#: track's 156 Open Questions** on a subsystem that reads and writes.
#:
#: Measured on `APTL.PSW` through `PswCodec` and `model.collision`, which is
#: the only authority for this:
#:
#:     78 of 78 sectors carry a walked RpCollBSPTree
#:     revision `inline` on all 78 — retail's inlined-leaf variant
#:     42,701 branch nodes, 42,779 leaves
#:     56,309 vertices, 88,347 polygons
#:     collision.verify() reports 0 problems on all 78
#:
#: and `codecs.pswwrite` writes the tag, the flags and a vertex position back,
#: repairing the branch bounds that derive from them.
#:
#: **No new blocker word and no new collision rule.** The verdict is not stated
#: here at all: `build._project_psw` asks the codec per unit and picks between
#: this rule and `PSW_COLLISION_INVALID`, so a tree that does not walk still
#: gets a diagnostic and malformed data never becomes editable.
PSW_COLLISION = rule(
    R.COLLISION_NODE, R.COLLISION, OBS,
    "mpCollisionTree -- an RpCollBSPTree, relocated by "
    "CStreamedWorld::FixUpStreamUnit at +176. The tree walks and "
    "model.collision re-emits it byte-exact; codecs.pswwrite writes the "
    "surface tag, the flags and a vertex position, repairing the derived "
    "branch bounds",
    group="collision", claims=("psw.layout",))

#: **A sector whose tree does not walk, or whose leaves do not partition its
#: own polygons.** Kept because retiring the stale premise must not turn
#: malformed collision into editable collision — `collision.verify()` is
#: RenderWare's own `RWASSERT(numTotalPolygons == data->numPolygons)`, and a
#: file that fails it is a fact about that file.
#:
#: `BLOCKED_CONTENT` rather than `BLOCKED_ALGORITHM`, and the distinction is
#: the whole point of this pass: the format is known and *these particular
#: bytes* are not a valid instance of it.
PSW_COLLISION_INVALID = rule(
    R.COLLISION_NODE, R.COLLISION, OBS,
    "mpCollisionTree -- the pointer resolves and the tree does not walk, or "
    "its leaves do not partition its own polygon array. The layout is "
    "recovered; these bytes do not satisfy it",
    group="collision", claims=("psw.layout",))

#: **The layout is recovered and the span ledger already calls it editable.**
#:
#: This cited `T34` — *"Coronas, missing layout"*, graded 2026-07-25 and
#: `blocked_by=["T32"]`, the texture decode. Every part of that is stale.
#: Measured on `APTL.PSW`: **209 corona spans covering 90,192 bytes**, every
#: one `provenance.OBS` and `spans.EDITABLE`, each claimed as
#: `N x B2CoronaTag` — 48 bytes, from the Aug 5 DWARF, the same source that
#: gave `PSSInstanceInfo` and `RwMatrixTag`. `codecs.psw` reads all four
#: counted arrays per unit and shifts them on GameCube.
#:
#: T32 itself is long solved: `model.pixels` swizzles and unswizzles, and
#: 5,786 of 5,786 PS2 rasters re-encode byte-exact.
PSW_CORONAS = rule(
    R.LIGHT, R.LIGHTING, OBS,
    "mpCoronas[4] -- per-unit light flares, relocated at +2312..+2324. Four "
    "counted arrays of 48-byte B2CoronaTag, claimed by the span ledger at OBS "
    "and editable",
    group="lighting", claims=("psw.layout",))

# ---------------------------------------------------------------------------
# .bgd — the logical track.
#
# The taxonomy is a *geometry* role taxonomy and a .bgd holds no geometry
# (`bgd.notgeometry`). Only its triggers appear in it, as §2.9. Everything else
# is navigation and traffic data, recorded as `helper` with that stated.
# ---------------------------------------------------------------------------
_TRIGGER = ("triggers", "trigger_groups", "hotspots")
_NAV_REASON = ("logical track data, not geometry -- named by "
               "CGameData::Reset's own locals and sized by the file's own "
               "header. The role taxonomy covers geometry; this is recorded "
               "as helper because it is neither drawn nor collided with")

BGD_BLOCKS = {}
for _b in _TRIGGER:
    BGD_BLOCKS[_b] = rule(
        R.VOLUME, R.TRIGGER, OBS,
        "%s -- a trigger is a plane or a sphere (ETriggerType = "
        "eTRIG_CHECKPOINT | eTRIG_PLANAR | eTRIG_CIRCULAR), never a mesh"
        % {"triggers": "TriggerData", "trigger_groups": "TriggerGroupData",
           "hotspots": "HotspotData"}[_b],
        group="trigger", claims=("bgd.sizeof",))
BGD_BLOCKS["traffic_hulls"] = rule(
    R.VOLUME, R.PROXY, SUP,
    "TrafficHullData -- the volumes traffic is kept inside. The record and "
    "its size are declared by the file; reading it as a broad-phase volume "
    "follows the name", group="proxy", claims=("bgd.sizeof",))
BGD_BLOCKS["replay_cameras"] = rule(
    R.CAMERA, R.HELPER, OBS,
    "ReplayCamera -- fixed cameras for the replay", group="helper",
    claims=("bgd.sizeof",))
for _b in ("nodes", "traffic_lights", "traffic_light_groups", "track",
           "traffic_generators", "traffic_fillers", "corners"):
    BGD_BLOCKS[_b] = rule(R.HELPER_NODE, R.HELPER, OBS, _NAV_REASON,
                          group="helper",
                          claims=("bgd.sizeof", "bgd.notgeometry"))
for _net in ("racing", "ai", "traffic"):
    for _part in ("segment_nodes", "lane_index", "segment_dimensions",
                  "segments", "lanes"):
        BGD_BLOCKS["%s.%s" % (_net, _part)] = rule(
            R.HELPER_NODE, R.HELPER, OBS, _NAV_REASON, group="helper",
            claims=("bgd.sizeof", "bgd.notgeometry"))

# ---------------------------------------------------------------------------
# STREAMED.DAT / STATIC.DAT — the Generation 2/3 world.
#
# **The role comes from the seek table's pairing, not from a field.**
# `mbIsLOD` is 0 on every unit of every file measured — it is set at load
# time, not written to disc — so `model.gen2track` derives the role from the
# hull pairing and from which unit carries the high-detail PVS. That decision
# already exists and is graded; these rules only give it a vocabulary.
# ---------------------------------------------------------------------------
GEN2_UNIT_HIGH = rule(
    R.COLLECTION, R.VISIBLE, OBS,
    "the high-detail half of a hull pair -- CB4StreamedTrackUnit, identified "
    "by carrying the high-detail PVS (CB4StreamedTrackHighData) rather than "
    "by any flag: mbIsLOD is 0 on every unit on disc",
    group="unit", claims=("gen2.units",))

GEN2_UNIT_LOD = rule(
    R.COLLECTION, R.LOD, OBS,
    "the LOD half of a hull pair, which also carries the unit's collision. "
    "The seek table pairs each high-detail unit with the LOD unit that "
    "immediately follows it, checked on 133 of 133 tracks",
    group="lod", claims=("gen2.units",))

GEN2_UNIT_UNKNOWN = rule(
    R.COLLECTION, R.UNKNOWN_ROLE, UNK,
    "this unit's hull id does not ship exactly two adjacent units, so the "
    "pairing that assigns high-detail and LOD does not resolve for it",
    group="unit", claims=("gen2.units",))

GEN2_MESH = rule(
    R.RENDER_OBJECT, R.VISIBLE, OBS,
    "CB4TrackMesh -- one drawn surface. Its material and its draw pass come "
    "from the unit's PVS, which is material-major or unit-major depending on "
    "the layout the file declares",
    group="unit", claims=("gen2.units",))

GEN2_HULL = rule(
    R.VOLUME, R.PROXY, OBS,
    "the unit's bounding box -- the oracle every decoded vertex is checked "
    "against, and the key the LOD pairing is built on",
    group="proxy", claims=("gen2.units",))

GEN2_PROP_TYPE = rule(
    R.COLLECTION, R.HELPER, OBS,
    "one mu8PropTypeIndex -- every placement sharing a prop type. The type "
    "table itself is CB4PropManager.mpaPropTypes and lives in the "
    "executable's memory, not in this file", group="helper",
    claims=("props.root",))

GEN2_PROP = rule(
    R.FRAME, R.HELPER, OBS,
    "CB4PropInstance -- a sphere, a matrix index, a type index and a state. "
    "The transform is a separate CB4InstanceData whose rows carry the "
    "per-instance color in their fourth component", group="helper",
    claims=("props.instance-carries-colour",))

GEN2_ENVIRONMENT = rule(
    R.LIGHT, R.LIGHTING, OBS,
    "CB4EnvironmentInfo -- fog color and distance, world and sky fog "
    "intensity, specular, sun corona, precipitation, stars and overall "
    "brightness. A track states a minimum and a maximum and the renderer "
    "blends between them", group="lighting", claims=("enviro.root",))

GEN2_SKY = rule(
    R.LIGHT, R.LIGHTING, OBS,
    "the sky's own light: sun or moon color and direction, the specular "
    "color it drives, the corona radius, and the four textures the file "
    "embeds", group="lighting", claims=("enviro.root",))

GEN2_MATERIAL = rule(
    R.MATERIAL, R.HELPER, OBS,
    "CB4TrackMaterial -- 40 bytes: meShaderID packed into three bits plus a "
    "flag, mu8Alpha_1ABCD/mu8Alpha_1FIX (the GS ALPHA_1 register) and a "
    "record-relative table of texture pointers with signed slots",
    group="helper", claims=("gen2.units",))

GEN2_PVS = rule(
    R.HELPER_NODE, R.VISIBILITY, OBS,
    "CB4StreamedTrackPVS -- which materials and meshes are drawn, in three "
    "passes: before vehicles, after vehicles, and transparent",
    group="visibility", claims=("gen2.units",))

# ---------------------------------------------------------------------------
# GAMEDATA.BGD, Generations 2 and 3 — the gameplay world.
#
# Every row's reason names the engine member that reaches the array, because
# `model.gameplay` recovered them from `CB4GameData::Prepare` rather than from
# the bytes. A layer with no rule here is still a row; `for_gameplay` says so.
# ---------------------------------------------------------------------------
_GP_VOLUME = ("start lines", "finish lines", "split-time checkpoints",
              "near-miss triggers", "bloom triggers", "scored zones",
              "signature takedowns")
_GP_HELPER = ("AI lanes", "track slices", "AI corners", "lane crossovers",
              "AI checkpoints", "traffic lanes", "traffic valves",
              "traffic splitters", "traffic triggers", "stop junctions",
              "traffic hulls", "crash-traffic destructors",
              "car weightings", "van weightings", "bus weightings",
              "lorry weightings", "artic-cab weightings",
              "artic-trailer weightings", "crash-mode wind",
              "signature shortcuts")

GAMEPLAY_LAYERS = {}
for _l in _GP_VOLUME:
    GAMEPLAY_LAYERS[_l] = rule(
        R.VOLUME, R.TRIGGER, OBS,
        "a CB4PlanarTriggerStruct is a sphere and a plane normal, never a "
        "mesh -- the shape the engine tests a car against",
        group="trigger", claims=("gameplay.section-record-strides",))
for _l in _GP_HELPER:
    GAMEPLAY_LAYERS[_l] = rule(
        R.HELPER_NODE, R.HELPER, OBS,
        "gameplay data, not geometry: reached by a named member of the "
        "section's root record, with its count beside the offset. The role "
        "taxonomy covers geometry, and this is neither drawn nor collided "
        "with", group="helper",
        claims=("gameplay.section-record-strides",))
GAMEPLAY_LAYERS["start positions"] = rule(
    R.FRAME, R.HELPER, OBS,
    "CB4StartPositionStruct -- a CGtMatrix3x4 per grid slot, with the stream "
    "unit and AI lane segment the car starts on", group="helper",
    claims=("gameplay.section-record-strides",))
GAMEPLAY_LAYERS["slice environment (lighting)"] = rule(
    R.LIGHT, R.LIGHTING, OBS,
    "CB4SliceEnvironmentStruct -- per-slice sky, specular and cloud color "
    "with six intensities. This is the per-track environmental lighting, and "
    "the renderer does not consume it yet", group="lighting",
    claims=("gameplay.slice-environment-is-per-track-lighting",))
GAMEPLAY_LAYERS["traffic-light coronas"] = rule(
    R.LIGHT, R.LIGHTING, OBS,
    "CB4TrafficLightCoronaStruct -- a position and a direction per flare",
    group="lighting", claims=("gameplay.section-record-strides",))
GAMEPLAY_LAYERS["crash-mode pickups"] = rule(
    R.HELPER_NODE, R.HELPER, OBS,
    "CB4CrashModePickupStruct -- a position and an ECrashModePickupType",
    group="helper", claims=("gameplay.section-record-strides",))
GAMEPLAY_LAYERS["crash-mode ramps"] = rule(
    R.FRAME, R.HELPER, OBS,
    "CB4CrashModeRampStruct -- a CGtMatrix3x4 and an ECrashModeRampType",
    group="helper", claims=("gameplay.section-record-strides",))
GAMEPLAY_LAYERS["stationary vehicles"] = rule(
    R.FRAME, R.HELPER, OBS,
    "CB4StationaryTrafficStruct -- a placed traffic vehicle and its class",
    group="helper", claims=("gameplay.section-record-strides",))
GAMEPLAY_LAYERS["traffic lights"] = rule(
    R.HELPER_NODE, R.HELPER, OBS,
    "CB4TrafficLightPositionStruct -- the lane and segment indices a light "
    "controls, and the coronas that draw it", group="helper",
    claims=("gameplay.section-record-strides",))


#: The replay camera reels, one layer per `EB4KeyFrameType`. Registered by
#: type rather than by reel number because **the trigger type is Generation
#: 2/3's camera layer**: Generation 1 shipped four `.bcd` files chosen by game
#: mode through `CReplayCameraData::Setup`'s jump table, and Generation 2/3
#: ships one `CB4CameraMovie` whose reels are chosen by
#: `GetReelFromTriggerType`. Naming them `camera CrashIntro` makes that
#: correspondence visible instead of leaving 64 numbered reels.
for _t in ("CrashIntro", "CrashOutro", "RaceIntro", "RaceOutro", "CrashReel",
           "Video", "Aftermath", "Replay", "None", "Num"):
    GAMEPLAY_LAYERS["camera " + _t] = rule(
        R.CAMERA, R.HELPER, OBS,
        "a CB4CameraReel fired by an eKeyFrame_%s trigger -- a polyline of "
        "CB4CameraKeyFrame, each a position, a packed unit quaternion and a "
        "field of view. A view, not something the player sees" % _t,
        group="camera", claims=("cameramovie.location",))


def for_gameplay(layer):
    return GAMEPLAY_LAYERS.get(layer, rule(
        R.UNKNOWN_TYPE, R.UNKNOWN_ROLE, UNK,
        "%r is reached by a named member of a section root and this module "
        "assigns it no role" % layer,
        claims=("gameplay.section-record-strides",)))


# ---------------------------------------------------------------------------
# .sgd — Generation 0's logical track, the format `.bgd` succeeds.
#
# The grade per row is the one `codecs/sgd.BLOCKS` already carries, because
# that table records whether the DWARF names a structure of that stride
# uniquely. A block the loader sizes and the DWARF does not name is `UNK` here
# for the same reason it is there: knowing a record's extent is not knowing
# what it is, and four of the thirteen are in exactly that state.
# ---------------------------------------------------------------------------
SGD_BLOCKS = {
    "splines": rule(
        R.HELPER_NODE, R.HELPER, OBS,
        "SplineData -- {mType, mLaneDisc, mNumPoints, mpNodes, mpNodesData}. "
        "Each spline owns a contiguous run of the NodePos array, and the runs "
        "tile it exactly on 1,377 of 1,377 corpus files, so the nodes a "
        "spline owns are stated by the file and not matched by proximity",
        group="helper", claims=("sgd.records", "sgd.spline_nodes")),
    "node_positions": rule(
        R.HELPER_NODE, R.HELPER, OBS,
        "NodePos -- an RwV3d and a fourth word, in world space: the vertices "
        "of the track's navigation network",
        group="helper", claims=("sgd.records",)),
    "node_data": rule(
        R.HELPER_NODE, R.HELPER, OBS,
        "NodeData -- the array parallel to NodePos, indexed by the same "
        "spline range. Its 24 bytes are not modeled",
        group="helper", claims=("sgd.records",)),
    "triggers": rule(
        R.VOLUME, R.TRIGGER, OBS,
        "TriggerData, 920 bytes -- the only structure of that size in a "
        "59,284-type table", group="trigger", claims=("sgd.records",)),
    "traffic_generators": rule(
        R.HELPER_NODE, R.HELPER, OBS,
        "TrafficGenData, 2,396 bytes -- where traffic enters the world; "
        "unique size in the DWARF", group="helper", claims=("sgd.records",)),
    "hotspots": rule(
        R.VOLUME, R.TRIGGER, OBS,
        "HotspotData, 3,136 bytes -- unique size in the DWARF",
        group="trigger", claims=("sgd.records",)),
    "traffic_lights": rule(
        R.HELPER_NODE, R.HELPER, OBS,
        "TrafficLightData, 192 bytes -- unique size in the DWARF",
        group="helper", claims=("sgd.records",)),
    "block_5": rule(
        R.UNKNOWN_TYPE, R.UNKNOWN_ROLE, UNK,
        "the loader sizes this block at 32 bytes a record; three DWARF "
        "structures are 32 bytes, so PropData is a candidate and not an "
        "identification", claims=("sgd.records",)),
    "block_9": rule(
        R.UNKNOWN_TYPE, R.UNKNOWN_ROLE, UNK,
        "112 bytes a record; TrackHull is a candidate on size and the size "
        "is not unique", claims=("sgd.records",)),
    "block_11": rule(
        R.UNKNOWN_TYPE, R.UNKNOWN_ROLE, UNK,
        "80 bytes a record; RacingLineNode is a candidate on size and the "
        "size is not unique", claims=("sgd.records",)),
}
for _b, _w in (("block_7", 44), ("block_8", 16), ("block_10", 16)):
    SGD_BLOCKS[_b] = rule(
        R.UNKNOWN_TYPE, R.UNKNOWN_ROLE, UNK,
        "located by the loader's own block walk at %d bytes a record, and no "
        "DWARF structure of that size is unique -- so the extent is known and "
        "the type is not" % _w,
        claims=("sgd.records",))


def for_sgd(block):
    return SGD_BLOCKS.get(block, rule(
        R.UNKNOWN_TYPE, R.UNKNOWN_ROLE, UNK,
        "block %r is located by LoadGameData's block walk and this table does "
        "not name it" % block, claims=("sgd.loader",)))


# ---------------------------------------------------------------------------
# RenderWare chunks — .dff, .dic and any stream.
# ---------------------------------------------------------------------------
RW_CHUNKS = {
    0x0001: rule(R.HELPER_NODE, R.HELPER, OBS,
                 "STRUCT -- the parent chunk's own fixed-size record; what it "
                 "contains is decided by the parent's id",
                 claims=("rw.header", "rw.nesting.inferred")),
    0x0002: rule(R.HELPER_NODE, R.HELPER, OBS,
                 "STRING -- a name; here, whatever the parent chunk is called",
                 claims=("rw.header",)),
    0x0003: rule(R.COLLECTION, R.HELPER, OBS,
                 "EXTENSION -- plugin data. Burnout 2 installs readers for "
                 "exactly four ids; everything else inside is discarded at "
                 "load by _rwPluginRegistrySkipDataChunks",
                 claims=("rw.registry", "rw.unregistered")),
    0x0005: rule(R.CAMERA, R.HELPER, OBS,
                 "CAMERA -- a view, not something the player sees",
                 claims=("rw.ids",)),
    0x0006: rule(R.TEXTURE, R.VISIBLE, OBS,
                 "TEXTURE -- a name with its filter and addressing modes",
                 claims=("rwgeo.texture",)),
    0x0007: rule(R.MATERIAL, R.VISIBLE, OBS,
                 "MATERIAL -- RpMaterialChunkInfo: flags, color, textured "
                 "flag and RwSurfaceProperties. Selects a shader, never a role",
                 claims=("rwgeo.material",)),
    0x0008: rule(R.COLLECTION, R.VISIBLE, OBS,
                 "MATLIST -- the material list a geometry indexes into",
                 claims=("rw.ids",)),
    0x000B: rule(R.COLLECTION, R.VISIBLE, OBS,
                 "WORLD -- a static world sectioned into RpWorldSectors",
                 claims=("rw.ids",)),
    0x000D: rule(R.FRAME, R.HELPER, OBS,
                 "MATRIX -- one transform, outside any frame hierarchy",
                 claims=("rw.ids",)),
    0x000E: rule(R.FRAME, R.HELPER, OBS,
                 "FRAMELIST -- the transform hierarchy, and the only "
                 "hierarchy in any Burnout 2 container. The on-disc frame "
                 "record is 56 bytes; the runtime RwFrame is 176",
                 claims=("rwgeo.frames",)),
    0x000F: rule(R.GEOMETRY, R.VISIBLE, OBS,
                 "GEOMETRY -- RpGeometryChunkInfo declares the format and the "
                 "triangle, vertex and morph-target counts",
                 claims=("rwgeo.struct", "rwgeo.tris")),
    0x0010: rule(R.COLLECTION, R.VISIBLE, OBS,
                 "CLUMP -- a model: frames, geometries and the atomics that "
                 "pair them", claims=("rw.ids",)),
    0x0012: rule(R.LIGHT, R.LIGHTING, OBS,
                 "LIGHT -- a light source; data, not a surface",
                 claims=("rw.ids",)),
    0x0014: rule(R.RENDER_OBJECT, R.VISIBLE, OBS,
                 "ATOMIC -- one drawn geometry at one frame",
                 claims=("rw.ids",)),
    #: **"The pixels do not [decode]" is false, and T32 closed on
    #: 2026-08-03.** Measured on `GLOBAL.DIC`, the only `.dic` this build
    #: ships: **119 of 119** TEXTURENATIVE chunks decode to a viewable raster,
    #: and the file rebuilds byte-identical through `texdict.build` (1,029,868
    #: bytes). Corpus-wide, `model.pixels` re-encodes 5,786 of 5,786 PS2
    #: rasters byte-exact, pixels and CLUT. A texture here is not merely
    #: readable — it is the one thing in this engine with a proven inverse.
    0x0015: rule(R.TEXTURE, R.VISIBLE, OBS,
                 "TEXTURENATIVE -- the platform raster: descriptor, pixels "
                 "and CLUT, all decoded and re-encodable",
                 claims=("rwtex.native", "rwtex.size")),
    0x0016: rule(R.COLLECTION, R.VISIBLE, OBS,
                 "TEXDICTIONARY -- the textures a level or the front end "
                 "loads as one unit", claims=("dic.prefix", "dic.count")),
    0x0018: rule(R.TEXTURE, R.VISIBLE, OBS,
                 "IMAGE -- a platform-independent image", claims=("rw.ids",),
                 unknowns=("T32",)),
    0x001A: rule(R.COLLECTION, R.VISIBLE, OBS,
                 "GEOMETRYLIST -- the clump's geometries, shared by its atomics",
                 claims=("rw.ids",)),
    0x001B: rule(R.ANIMATION_NODE, R.ANIMATION, OBS,
                 "ANIMANIMATION -- keyframes. Burnout 2 animates with morph "
                 "targets and matrices, so this is authoring residue",
                 claims=("rw.ids",)),
    0x001F: rule(R.HELPER_NODE, R.HELPER, OBS,
                 "RIGHTTORENDER -- one of the four ids the engine reads; "
                 "registered on RpAtomic, RpWorld and RpWorldSector",
                 claims=("rw.registry",)),
    #: **`unknown algorithm` was the wrong word for this, and T32 was the
    #: wrong citation.** It cited the texture decode, which closed on
    #: 2026-08-03; and there is no algorithm missing here — `texdict` carries
    #: this chunk through a byte-identical rebuild of the file that holds all
    #: 122 of them. What is unmeasured is what its values *mean*: it is the
    #: PS2 mip-selection plugin, and nothing in this project has measured the
    #: two words it stores.
    #:
    #: That is `uninterpreted`, and the distinction is the one this project
    #: keeps having to make: *"we do not know how to process this"* and *"we
    #: process this exactly and have not measured what it says"* have
    #: different remedies, and only the first belongs in `unknowns`. Saying
    #: `unknown` because a measurement is missing is how a solved subsystem
    #: keeps reading as a blocker.
    0x0110: rule(R.TEXTURE, R.VISIBLE, OBS,
                 "SKYMIPMAPVAL -- the PS2 mip-selection values, registered on "
                 "RwTexture in SkyRegister. Carried byte-exact; what the two "
                 "values mean is uninterpreted, not unknown",
                 claims=("rw.registry",)),
    0x0116: rule(R.HELPER_NODE, R.HELPER, OBS,
                 "SKIN -- authoring residue. Burnout 2 has no skinning: "
                 "33,118 DWARF types contain no bone or skin type",
                 claims=("rw.unregistered",)),
    0x011E: rule(R.HELPER_NODE, R.HELPER, OBS,
                 "HANIM -- authoring residue, not read by the engine",
                 claims=("rw.unregistered",)),
    0x050E: rule(R.GEOMETRY, R.VISIBLE, OBS,
                 "MESH -- read by the engine: the strip/list topology, "
                 "registered on RpGeometry and RpWorldSector",
                 claims=("rw.registry", "rwgeo.tris")),
    0x0510: rule(R.GEOMETRY, R.VISIBLE, OBS,
                 "NATIVEDATA -- read by the engine: the platform's own "
                 "instanced form", claims=("rw.registry",), unknowns=("T28",)),
    0x0802: rule(R.AUDIO, R.VISIBLE, OBS, "RWA_WAVE -- one sound",
                 claims=("rwa.record",)),
    0x0803: rule(R.AUDIO, R.HELPER, OBS,
                 "RWA_WAVERECORD -- the serialized wave descriptor. Records "
                 "carry the authoring host's endianness, not the target's",
                 claims=("rwa.record", "rwa.endian")),
    0x0804: rule(R.AUDIO, R.VISIBLE, OBS,
                 "RWA_SAMPLEDATA -- the payload in the wave's own codec",
                 claims=("rwa.samples", "rwa.datatypes")),
    0x0809: rule(R.COLLECTION, R.VISIBLE, OBS,
                 "RWA_WAVEBANK -- the .rws root, located by FinishLoadBank",
                 claims=("rwa.bank",)),
    0x080A: rule(R.COLLECTION, R.HELPER, OBS,
                 "RWA_WAVEDICT -- the bank's index; decodes to a RwaWaveDict",
                 claims=("rwa.dict",)),
    0x080C: rule(R.COLLECTION, R.HELPER, OBS,
                 "RWA_CONTENTS -- what the bank holds, as the loader reads it",
                 claims=("rwa.contents",)),
}

INERT_CHUNKS = {
    0x0108: "frame plugin data; Burnout 2 links no RwFrame plugin "
            "registration API, so this is skipped at load",
    0x0165: "material plugin data; Burnout 2 links no RpMaterial plugin "
            "registration API, so this is skipped at load",
}

UNCLASSIFIED = rule(
    R.UNKNOWN_TYPE, R.UNKNOWN_ROLE, UNK,
    "no array in the container's declared layout reaches this object, so "
    "nothing assigns it a role")


# ---------------------------------------------------------------------------
# .TRA — the traffic vehicle model library
#
# `TrafficCarStructure` declares the three arrays below and
# `CTrafficSystemDraw::RenderTrafficModel` @0x0024F180 reads them from one
# base: `record + level * 4` gives `mpLODObjects[level]` at +20 and
# `mpFlyingObjects[level]` at +44. Within a level the object index is the
# *piece*, and the piece's placement is `mFlyingMatrices[k]` at +576 --
# multiplied into the vehicle matrix at 0x0024FE28 and 0x0024FEE4.
#
# The wheel is not in the record at all: one `mpWheelObject` in the file
# header, drawn once per `mWheelMatrices` slot. Exactly the idiom `.rcx` uses
# one array over, which is why both map onto the same roles.
# ---------------------------------------------------------------------------
TRA_KINDS = {
    "lod": rule(
        R.RENDER_OBJECT, R.LOD, OBS,
        "reached through mpLODObjects[level] (+20), counted by "
        "mnNumLODObjects[level] (+8). Three tiers of the same vehicle body -- "
        "this is the whole of LOD in Burnout 2",
        group="lod", claims=("tra.header",)),
    "flying": rule(
        R.RENDER_OBJECT, R.DETACHABLE, OBS,
        "reached through mpFlyingObjects[level] (+44). The index within a "
        "level is the piece, not the tier, and the piece is authored in its "
        "own space: RenderTrafficModel multiplies mFlyingMatrices[k] (+576) "
        "into the vehicle matrix before drawing it",
        group="flying",
        gate="drawn through mFlyingMatrices while attached, and through the "
             "detached-part runtime matrix once it is knocked off",
        claims=("tra.flying_placement",)),
    "wheel": rule(
        R.RENDER_OBJECT, R.VISIBLE, OBS,
        "the one mpWheelObject in the file header, drawn mnNumWheels (+64) "
        "times through mWheelMatrices (+192) -- one mesh and N placements, "
        "never N meshes. The matrix carries scale as well as position",
        group="wheel", claims=("tra.wheel_radius_derived",)),
    "shadow": rule(
        R.RENDER_OBJECT, R.SHADOW, OBS,
        "Burnout 1's one drop shadow, a clump of its own in the file header "
        "(+16 on PlayStation 2, slot 0 on GameCube) that every vehicle "
        "shares: a flat square wearing the texture `shadow`",
        group="shadow", claims=("tra.header",)),
}

#: The record's non-render structures, by the name the projector uses.
TRA_EXTRAS = {
    "bbox": rule(
        R.VOLUME, R.PROXY, OBS,
        "mBBox (+1344) -- derived, not independent: the union of the LOD-0 "
        "body objects, and on revision 0x0008 and later of the flying pieces "
        "*after* their matrices are applied. 288 of 300 corpus models "
        "reproduce it; VAN_STANDARD's inf.y is floored by hand",
        group="proxy", claims=("tra.bbox_derived",)),
    "flying_bbox": rule(
        R.VOLUME, R.PROXY, OBS,
        "mFlyingBBoxes[k] (+1376) -- the piece's box in its *own* space, "
        "which is what proves index k means the same piece in the render "
        "array and in the matrix array: 720 of 720 LOD-0 pieces agree to "
        "0.062 m, against 24 of 720 for piece k+1",
        group="proxy", claims=("tra.flying_placement",)),
    "hull": rule(
        R.VOLUME, R.PROXY, OBS,
        "mBoundingHull (+3056) -- counts only. The vertices, planes and edges "
        "are located and not modeled",
        group="proxy", claims=("tra.header",),
        unknowns=("tra.hull-arrays",)),
    "tags": rule(
        R.HELPER_NODE, R.EFFECTS, OBS,
        "eleven TrafficPointOffset slots at +3008, each {count, offset} into "
        "maTags -- lights and effect anchors, named exactly as a race car "
        "names its own",
        group="tags", claims=("tra.header",),
        unknowns=("tra.tag-array",)),
    "runtime": rule(
        R.FRAME, R.HELPER, OBS,
        "mMainMatrix (+128) and mFlyingCache (+1152) are all-zero in every "
        "record of every corpus file: the engine primes them and the exporter "
        "never did",
        group="helper", claims=("tra.runtime_matrices",)),
}


def for_tra(kind):
    return TRA_KINDS.get(kind, UNCLASSIFIED)


def for_tra_extra(kind):
    return TRA_EXTRAS.get(kind, UNCLASSIFIED)


# ---------------------------------------------------------------------------
# .bgv/.btv — Generation 3's vehicle.
#
# `CB4VehicleLODDataBase` declares three object words per LOD and
# `codecs.bgvmodel._read_lod` reads them under those names:
#
#     +0    mpBodyObject       -> CB4VehicleObject        role "body"
#     +4    mapBodyParts[8]    -> CB4VehicleObject        role "bodypart"
#     +36   mapWheelObject[3]  -> CB4VehicleObject        role "wheel"
#
# So the three names below are the *arrays*, exactly as `RCX_KINDS`' four are,
# and `codecs.bgvmodel.scene()` attaches whichever one reached an object as
# `srcsdk.object_role` on the mesh it draws.
#
# **This table came out of the Qt shell** (register row RC-V3). It lived in
# `srcexplorer/adapter/tasks_layers.py` as `GEN3_ROLES`, which is a
# classification decision taken outside this module — and `roles.py` states
# the rule it broke: *"if a new category is needed the taxonomy is where it is
# argued for"*. Mapping a codec's array name onto an existing category is not
# a new category, but it is still a classification, so it belongs here beside
# the other seven containers. The three rows carry the grades and the evidence
# the adapter wrote, **verbatim** for the inferred one, so nothing was
# strengthened by the move.
# ---------------------------------------------------------------------------
BGV_KINDS = {
    "body": rule(
        R.RENDER_OBJECT, R.VISIBLE, OBS,
        "reached through mpBodyObject (+0) -- the car's shell. A drawn body "
        "object is what the player sees; the taxonomy states that a group is "
        "not a role",
        group="body", claims=("bgv.version",)),
    "wheel": rule(
        R.RENDER_OBJECT, R.VISIBLE, OBS,
        "reached through mapWheelObject[3] (+36), of which slot 0 is drawn at "
        "every populated maWheelMatrices slot. TRA_KINDS['wheel'] and "
        "RCX_KINDS['wheel'] both resolve the same array to VISIBLE, and say a "
        "wheel is a group rather than a role",
        group="wheel", claims=("bgv.version",)),
    "bodypart": rule(
        R.RENDER_OBJECT, R.DETACHABLE, INF,
        "reached through mapBodyParts[8] (+4) and placed by "
        "maBodyPartMatrices[k]. RCX_KINDS['flying'] and TRA_KINDS['flying'] "
        "map the parts-that-come-off array to DETACHABLE in Generation 1 and "
        "2; a Generation 3 body part is that array's successor. Inferred from "
        "two sibling generations, not read from a Generation 3 witness",
        group="flying", claims=("bgv.version",)),
}


def for_bgv(kind):
    return BGV_KINDS.get(kind, rule(
        R.RENDER_OBJECT, R.UNKNOWN_ROLE, UNK,
        "the codec reached this object through a word CB4VehicleLODDataBase "
        "does not name (%r); it declares three and this is none of them"
        % kind, claims=("bgv.version",)))


# ---------------------------------------------------------------------------
# .bgv/.btv — what the vehicle declares beside its objects.
#
# `BGV_KINDS` above names the three arrays that hold *meshes*. This table
# names what the same header holds that is **not** a mesh, and the first
# member of it is the one the Explorer had nowhere to put: `mpaTagPoints`,
# `CB4VehicleTag *[18]`, whose slots are `EB4VehicleTags`
# (`codecs.bgvmodel.TAG_KINDS`).
#
# The key is the word the codec puts on the track it publishes
# (`codecs.bgv.TAG_ARRAY_ROLE`), which is the same word `.tra` uses for the
# same concept one generation earlier, and it resolves to the same taxonomy
# role here as it does there — so the two generations' anchors are one
# category rather than two, which is what a role vocabulary is for.
# ---------------------------------------------------------------------------
BGV_EXTRAS = {
    "tags": rule(
        R.HELPER_NODE, R.EFFECTS, OBS,
        "mpaTagPoints -- CB4VehicleTag *[18] with a parallel u8 count per "
        "slot, the eighteen slots named by EB4VehicleTags: a vehicle's lamps, "
        "its exhaust, glass, steam and fire emitters and its axle centers. "
        "Points, not meshes -- the record holds a position, a direction and "
        "two bone weights and no geometry at all -- and TRA_EXTRAS['tags'] "
        "maps Generation 1/2's eleven-slot form of the same thing to the same "
        "role",
        group="tags", claims=("bgv.version",)),
}


def for_bgv_extra(kind):
    return BGV_EXTRAS.get(kind, UNCLASSIFIED)


# ---------------------------------------------------------------------------
# Which table names the roles a container's codec attaches.
#
# **The join a consumer needs, and the reason it is here.** A codec puts its
# own array name on a drawn mesh (`srcsdk.object_role`); a surface that wants
# the taxonomy role has to know which of the tables above that name is a key
# of. Two containers spell `wheel` and mean two different arrays in two
# different structures, so a consumer that searched the tables in turn would
# report `.rcx`'s `mpWheelObject` under `.tra`'s `mnNumWheels` reason -- a
# citation the cited container does not support, which is the defect class the
# masterkey doctrine names. The mapping is one line of knowledge per container
# and it belongs beside the tables, not in a shell.
#
# Only containers whose codec actually attaches a role are listed, so the
# dictionary is a claim that can fail: `srcsdk/tests/test_sceneroles.py`
# reads it in both directions -- every container here has a codec that emits
# only keys of its table, and every codec that emits a role has a row here.
#: **The one word a streamed world attaches** (register row RC-V24), and the
#: table exists so that word has an owner rather than arriving unclassified.
#:
#: **A `.psw` render mesh deliberately carries no role at all**, and
#: `codecs.psw.SCENE_ROLES` holds the measurement that decided it: the only
#: word available would be one word for every mesh in the file, it moves no
#: taxonomy answer (an unroled placement already resolves to `visible`), and
#: it costs the Objects tree its unit headings — 48 to 2 on `EU2.PSW`, 81 to
#: 4 on `APTL.PSW`, measured. `PSW_MESH` therefore stays the rule the
#: **semantic projector** applies to a unit's meshes and is not reachable by a
#: role word; that is the deliberate asymmetry, not an omission.
#:
#: What *is* attached is the distinction the file makes and that used to live
#: only inside a string: `psw._burnout1_scene` draws a unit's **collision
#: hull** where its render meshes did not decode and names it
#: `unit N collision`, so "the track's rendered surface" and "a stand-in at
#: roughly the right shape" were separated by a name a consumer had to parse.
#: Measured 2026-09-07: **0 of 3 sampled Burnout 1 PS2 worlds reach that
#: branch** (EU2 987/987, EU3 938/938, EU4 987/987 render meshes), so this row
#: exists for the branch rather than for a file, and says so.
PSW_KINDS = {
    "collision": PSW_COLLISION,
}

#: **The four words a Generation 2/3 track places beside its render meshes**
#: (2026-10-24). `codecs.gen2streamed._place_unit_data` draws a unit's
#: collision surface, coronas and emitters as their own placements, and
#: `codecs.gen2static.scene` draws the whole-track collision; the words are
#: `gen2streamed.NON_RENDER_ROLES`. They used to live **only in the
#: placement label**, so the 3D View's role filter found no role, called all
#: of them `visible` and drew the collision surface over the track — the
#: report *"all collisions are still visible in certain games"*: 49
#: placements and 67,547 triangles on retail Burnout 3 `AS/C1_V1` (PS2 and
#: Xbox alike) and 59 / 37,730 on Dominator PSP `RK/01_V1`, every one drawn.
#: A render mesh carries no word, as on a `.psw` (`PSW_KINDS`' reason).
#:
#: Coronas are lighting, as `PSW_CORONAS` says for Generation 0/1; the two
#: emitters are effect anchors, as `tags` is on a vehicle. The keys are the
#: codec's words exactly, hyphens included.
GEN2_TRACK_COLLISION = rule(
    R.COLLISION_NODE, R.COLLISION, OBS,
    "a unit's CGtCollisionKDTree (or the whole track's, in STATIC.DAT) -- "
    "model.gen2collision walks it and every tree reproduces its own mBBox. "
    "Physics reads it; nothing draws it",
    group="collision", claims=("gen2.units",))
GEN2_TRACK_KINDS = {
    "collision": GEN2_TRACK_COLLISION,
    "prop": rule(
        R.RENDER_OBJECT, R.VISIBLE, OBS,
        "CB4StaticPropGeometry placed by CB4PropInstance -- the breakable "
        "scenery, drawn intact", group="prop", claims=("gen2.units",)),
    "prop-broken": rule(
        R.RENDER_OBJECT, R.BROKEN, OBS,
        "CB4StaticPropGeometry.mpaMesh2 at the copies CB4PropInstance places "
        "-- it fills the intact shape's own box; that a hit makes the game "
        "draw it instead is inferred from CB4PropType's states",
        group="prop", claims=("gen2.units",)),
    "backdrop": rule(
        R.RENDER_OBJECT, R.BACKDROP, OBS,
        "reached through mpaBackdrops; CB4StreamedTrackPVS.man8Backdrops names "
        "the ones a unit shows (CB4StreamedTrack::RenderBeforeVehicles)",
        group="backdrop", claims=("gen2.units",)),
    "reflection": rule(
        R.RENDER_OBJECT, R.BACKDROP, OBS,
        "reached through mpaReflection; CB4StaticTrack::RenderWater draws it "
        "mirrored at mrWaterPlaneHeight, under the water, from the units whose "
        "CB4StreamedTrackPVS.mn8ReflectionBackdrop names it",
        group="backdrop", claims=("gen2.units",)),
    "prop-type": rule(
        R.RENDER_OBJECT, R.VISIBLE, OBS,
        "a prop type's shapes out of STATIC.DAT -- intact, broken, and the "
        "debris of mpa3DParticleMeshes -- laid out in a row to be looked at; "
        "the row is the Explorer's, not the track's", group="prop",
        claims=("gen2.units",)),
    "instance-type": rule(
        R.RENDER_OBJECT, R.VISIBLE, OBS,
        "an instance's near, far, and environment-map shapes out of "
        "STATIC.DAT, laid out in a row to be looked at; the row is the "
        "Explorer's, not the track's", group="instance",
        claims=("gen2.units",)),
    "sky": rule(
        R.RENDER_OBJECT, R.VISIBLE, OBS,
        "CB4SkyDomeRenderer's dome with ENVIRO.DAT's gradient and cloud "
        "textures, drawn around the camera (model.skydome)",
        group="sky", claims=("gen2.units",)),
    "corona": rule(
        R.LIGHT, R.LIGHTING, OBS,
        "CB4Corona records of the unit's corona arrays -- light flares, "
        "placed as markers",
        group="lighting", claims=("gen2.units",)),
    "particle-emitter": rule(
        R.EFFECT_NODE, R.EFFECTS, OBS,
        "CB4ParticleEmitterData -- where the effects system emits, placed as "
        "markers", group="effects", claims=("gen2.units",)),
    "audio-emitter": rule(
        R.EFFECT_NODE, R.EFFECTS, OBS,
        "CB4AudioEmitterData -- where a sound is emitted, placed as markers",
        group="effects", claims=("gen2.units",)),
}

BGD_SCENE_KINDS = {
    "logical": rule(
        R.HELPER_NODE, R.LOGICAL, SUP,
        "BGD/BGDstage inspection points and lines use authored positions; "
        "source record names remain in mesh metadata. They are logical "
        "visualizations, not game-rendered surfaces or lifted placements",
        group="logical", claims=("bgd.notgeometry",)),
}

CONTAINER_KINDS = {
    ".bgd": ("BGD_SCENE_KINDS", BGD_SCENE_KINDS),
    ".sgd": ("BGD_SCENE_KINDS", BGD_SCENE_KINDS),
    ".bcd": ("BGD_SCENE_KINDS", BGD_SCENE_KINDS),
    ".bgv": ("BGV_KINDS", BGV_KINDS),
    ".btv": ("BGV_KINDS", BGV_KINDS),
    ".rcx": ("RCX_KINDS", RCX_KINDS),
    ".rcf": ("RCX_KINDS", RCX_KINDS),
    ".pcf": ("PCF_KINDS", PCF_KINDS),
    ".pc1": ("PCF_KINDS", PCF_KINDS),
    ".pc2": ("PCF_KINDS", PCF_KINDS),
    ".ac2": ("PCF_KINDS", PCF_KINDS),
    ".ac3": ("PCF_KINDS", PCF_KINDS),
    ".ac4": ("PCF_KINDS", PCF_KINDS),
    ".pss": ("PSS_OBJECTS", PSS_OBJECTS),
    ".psw": ("PSW_KINDS", PSW_KINDS),
    ".p2w": ("PSW_KINDS", PSW_KINDS),
    ".p1w": ("PSW_KINDS", PSW_KINDS),
    ".xbw": ("PSW_KINDS", PSW_KINDS),
    ".tra": ("TRA_KINDS", TRA_KINDS),
    # `STREAMED.DAT` and `STATIC.DAT`. `.dat` is claimed weakly by four
    # Generation 2/3 codecs (`scenesource.codecs_for`); the two that place
    # roles place only `GEN2_TRACK_KINDS`' words, and the others place none.
    ".dat": ("GEN2_TRACK_KINDS", GEN2_TRACK_KINDS),
}


#: The pieces of a DS vehicle, by the bits of the word at +28 of each one's
#: head, read off the loop that draws them (`srcsdk.model.dsgeometry`).
_DS_PIECE = ("ARM9 0x020326D8..0x02032854 draws a vehicle's pieces one by one, "
             "each at the place in its own head: ")

#: **Burnout Legends DS vehicles (`.eff`)**, whose codec (`ds-container`) is
#: not a registered scene codec. It names the pieces; *shadow* is
#: attached by the Explorer's scene service
#: (`srcexplorer.adapter.tasks_scene.ds_shadow_mesh`) to a vehicle file's last
#: display list when that list has the drop-shadow shape. Observed on every
#: held vehicle file (136 `cars`, 63 `enemy`, 47 `traffic` in each of the two
#: builds): 16 vertices in four quads, no UVs, an axis-aligned box spanning
#: y -0.6104..0.1953. Inferred, not observed per file: the draw path is decoded
#: for the player car (`cars/car.eff`) and the other vehicles share its shape.
DS_VEHICLE_KINDS = {
    "body": rule(R.RENDER_OBJECT, R.VISIBLE, OBS,
                 _DS_PIECE + "bit 0x10 is the body", group="body"),
    "wheel": rule(R.RENDER_OBJECT, R.VISIBLE, OBS,
                  _DS_PIECE + "bit 2 is a wheel, which rolls, and bit 4 a "
                  "steered one", group="wheels"),
    "door": rule(R.RENDER_OBJECT, R.DETACHABLE, OBS,
                 _DS_PIECE + "bit 0x40 is a door; one with bit 8 set has come "
                 "off and is skipped", group="loose"),
    "hood": rule(R.RENDER_OBJECT, R.DETACHABLE, OBS,
                 _DS_PIECE + "bit 0x80 is the hood; one with bit 8 set has "
                 "come off and is skipped", group="loose"),
    "trunk": rule(R.RENDER_OBJECT, R.DETACHABLE, INF,
                  _DS_PIECE + "no bit at all, hinged above the rear wheels "
                  "and reaching back", group="loose"),
    "shadow": rule(
        R.RENDER_OBJECT, R.SHADOW, INF,
        "the vehicle file's last display list, an untextured box the game "
        "draws apart from the body as the car's drop shadow: ARM9 "
        "0x02032398..0x02032410 stores the matrix, scales it by "
        "MTX_SCALE(0xDF0, 0x300, 0xC00), sets TEXIMAGE_PARAM 0x40000000 and "
        "the translucent POLYGON_ATTR 0x01080081, and sends the vehicle "
        "object's list. Decoded for the player car (one quad of cars/car.eff "
        "list 8 under that path lands within one unit of the translucent, "
        "untextured polygon 52 of a native frame); every other vehicle file "
        "ends in a "
        "list of the same shape. Shown at the file's authored coordinates, "
        "not flattened or moved, because that placement is decoded for the "
        "player car only",
        group="shadow"),
}

#: **Burnout Legends DS tracks.** `knowledge.dstrack` composes one from the
#: files of its folder and attaches these words; a world cell carries none. The
#: ground and the race layouts attach the same words on their own pages.
DS_TRACK_KINDS = {
    "collision": rule(
        R.COLLISION_NODE, R.COLLISION, OBS,
        "l2.nob: the ground under each map cell, by surface kind. ARM9 "
        "0x02036680 reads the height and the kind under a car from it, and "
        "nothing draws it", group="collision",
        claims=("dscontainer.ground",)),
    "prop": rule(
        R.RENDER_OBJECT, R.VISIBLE, OBS,
        "a road object: a list of effects/objects.eff where the race layout "
        "puts it, at a quarter of its size (ARM9 0x02030EDC)", group="prop",
        claims=("dsdata.ngp",)),
    "sky": rule(
        R.RENDER_OBJECT, R.VISIBLE, OBS,
        "the two .nbg halves as one panorama around the camera, four times "
        "to a turn (ARM9 0x02013A3C); the parts above and below it close the "
        "view and are said to be additions in model.dstrack", group="sky",
        claims=("dscontainer.screen",)),
    "logical": rule(
        R.HELPER_NODE, R.LOGICAL, OBS,
        "routes, road edges, traffic paths, start positions, camera flights, "
        "pickups, and crash ends of the .ngp race layouts, as lines and "
        "points at their authored positions", group="logical",
        claims=("dsdata.ngp",)),
}

#: Containers whose scene's role words are attached by the Explorer's scene
#: service rather than by a registered scene codec. Separate from
#: `CONTAINER_KINDS`, whose every key must have a registered scene codec
#: (`srcsdk.tests.test_sceneroles`), so that invariant stays true.
SERVICE_KINDS = {
    ".eff": ("DS_VEHICLE_KINDS", DS_VEHICLE_KINDS),
    ".lst": ("DS_TRACK_KINDS", DS_TRACK_KINDS),
    ".nob": ("DS_TRACK_KINDS", DS_TRACK_KINDS),
    ".ngp": ("DS_TRACK_KINDS", DS_TRACK_KINDS),
    # Burnout 1's Xbox collision, opened by itself.
    ".hit": ("PSW_KINDS", PSW_KINDS),
}


def kinds_for_container(ext):
    """``(table name, table)`` for a container extension, or ``(\"\", None)``.

    ``ext`` is matched case-insensitively with or without its dot, because the
    corpus spells both (`CLASSIC.RCX` on PS2, `classic.rcx` on GameCube).

    This is the container's **own** table — the words its codec attaches. A
    scene joined from two files carries two codecs' words; see
    :func:`scene_kinds_for_container`.
    """
    return _container_table(CONTAINER_KINDS, ext)


#: **Which other container's words a scene arrives carrying** (register row
#: RC-V25). A Burnout 1 or Burnout 2 track is two files, and
#: `knowledge.resolve.track_world_scene` — *"the one call an exporter, a viewer
#: or the Blender bundle should make"* — merges the sibling `.pss`'s objects
#: into the `.psw` world, with the role its codec attached to each. So a `.psw`
#: placement's `srcsdk.object_role` is `collision`, the one word `codecs/psw.py`
#: emits, **or any word `codecs/pss.py` emits**, and a consumer that looked
#: only in `PSW_KINDS` called nine of `EU2.PSW`'s parts *unknown* — flagged as
#: unclassifiable while the SDK had classified them.
#:
#: The container's own table is searched first, so a word both spell keeps the
#: reason belonging to the file it was opened from — the rule
#: `CONTAINER_KINDS` already exists for, applied to a second table rather than
#: abandoned. Measured on this tree: `PSW_KINDS` and `PSS_OBJECTS` share no
#: key, so today the order decides nothing and is stated for when it does.
#:
#: Only the joins that exist are listed: `.psw`/`.p2w`/`.p1w` reach a `.pss`
#: and, in a whole track, a `.bgd`; a `.dat` world reaches a `.bgd`
#: the same way. The Generation 2/3 `STREAMED.DAT`/`STATIC.DAT` pair is a
#: different join with its own codecs and is not claimed here.
#:
#: **A whole track joins the gameplay layers too** (2026-12-11).
#: `adapter.tasks_track_scene.prepare` absorbs the track's BGD gameplay
#: layers into the streamed world's scene, and `codecs.bgdstage` tags them
#: `logical`, a word only `BGD_SCENE_KINDS` holds. Without the join those
#: placements were looked up only in the world's tables and came back
#: *unknown* -- shown and flagged -- on Revenge `K1_V1` and `K2_V1` and Burnout 2
#: `APTL`, instead of the hidden Logical role they have when the BGD is opened
#: alone.
JOINED_KINDS = {
    ".psw": (".pss", ".bgd"),
    ".p2w": (".pss", ".bgd"),
    ".p1w": (".pss", ".bgd"),
    ".xbw": (".pss", ".bgd"),
    ".dat": (".bgd",),
}


def scene_kinds_for_container(ext):
    """``((table name, table), ...)`` for a container's **scene**, its own
    table first, then every table the join brings with it.

    A caller searching these in order classifies a placement by the codec that
    produced it, whichever half of the file pair that was. A container with
    no table of its own uses its `SERVICE_KINDS` table, whose words the
    Explorer's scene service attaches.
    """
    rows = []
    name, table = kinds_for_container(ext)
    if table is None:
        name, table = _container_table(SERVICE_KINDS, ext)
    if table is not None:
        rows.append((name, table))
    for other in JOINED_KINDS.get(_norm_ext(ext), ()):
        name, table = kinds_for_container(other)
        if table is not None and not any(table is t for _n, t in rows):
            rows.append((name, table))
    return tuple(rows)


# ---------------------------------------------------------------------------
# The same join for what a container declares **beside** its meshes.
#
# Separate from `CONTAINER_KINDS` because it answers a different question and
# its keys come from a different place. A `*_KINDS` key is a name a codec puts
# on a drawn mesh as `srcsdk.object_role`; a `*_EXTRAS` key is a name a codec
# puts on a **preview track** that is not geometry -- `MARKERS` (register row
# RC-V17) and `EXTENTS`. Merging the two tables would let a mesh be classified
# by an extras row and an extras track by a mesh row, and `wheel` already
# proved what happens when one name is looked up in the wrong container's
# table.
#
# Only `.bgv`/`.btv` and `.rcx`/`.rcf` are listed, and that is a claim rather than an
# omission: they are the only containers whose codec attaches an extras name to a
# published preview today: `.bgv`'s tag points are `MARKERS` and `.rcx`'s
# `mBBox` is an `EXTENTS` track (2026-12-23). `TRA_EXTRAS`' keys are the semantic builder's names
# for header members and no `.tra` preview carries them, so a row here would
# say something no producer says.
# ---------------------------------------------------------------------------
CONTAINER_EXTRAS = {
    ".rcx": ("RCX_EXTRAS", RCX_EXTRAS),
    ".rcf": ("RCX_EXTRAS", RCX_EXTRAS),       # one codec, the menus' car
    ".bgv": ("BGV_EXTRAS", BGV_EXTRAS),
    ".btv": ("BGV_EXTRAS", BGV_EXTRAS),
}


def extras_for_container(ext):
    """``(table name, table)`` of the non-mesh names a container's codec puts
    on a preview track, or ``(\"\", None)``."""
    return _container_table(CONTAINER_EXTRAS, ext)


def _norm_ext(ext):
    key = str(ext or "").lower()
    if key and not key.startswith("."):
        key = "." + key
    return key


def _container_table(table, ext):
    got = table.get(_norm_ext(ext))
    return got if got is not None else ("", None)


# ---------------------------------------------------------------------------
def for_rcx(kind):
    return RCX_KINDS.get(kind, rule(
        R.RENDER_OBJECT, R.UNKNOWN_ROLE, UNK,
        "the codec reached this object through a pointer field it does not "
        "name (%r); RaceCarStreamStructure declares four arrays and this is "
        "none of them" % kind, claims=("rcx.header",)))


def for_pss_object(kind):
    return PSS_OBJECTS.get(kind, rule(
        R.RENDER_OBJECT, R.UNKNOWN_ROLE, UNK,
        "the codec reached this record through a pointer field it does not "
        "name (%r)" % kind, claims=("pss.renderobjects",)))


def for_pss(collection):
    return PSS_COLLECTIONS.get(collection, UNCLASSIFIED)


def for_bgd(block):
    return BGD_BLOCKS.get(block, rule(
        R.UNKNOWN_TYPE, R.UNKNOWN_ROLE, UNK,
        "block %r is declared and sized by the file's own header, and "
        "CGameData::Reset's locals do not name it" % block,
        claims=("bgd.sizeof",)))


def for_chunk(type_id):
    known = RW_CHUNKS.get(type_id)
    if known is not None:
        return known
    inert = INERT_CHUNKS.get(type_id)
    if inert is not None:
        return rule(R.HELPER_NODE, R.HELPER, OBS,
                    "%s. The bytes are carried verbatim, which is correct "
                    "rather than merely safe" % inert,
                    claims=("rw.unregistered", "rw.registry"))
    return rule(R.UNKNOWN_TYPE, R.UNKNOWN_ROLE, UNK,
                "chunk 0x%04X is structurally valid and no rule assigns it a "
                "role" % type_id, claims=("rw.ids",))
