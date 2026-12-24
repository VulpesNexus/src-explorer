"""srcsdk.codecs.psw — Burnout 2's streamed visual world (`.psw`, `.p2w`).

This is the track you actually drive through. `.bgd` is the track's *logical*
data and `.pss` is its static furniture; the road, buildings and scenery are
here, cut into **stream units** that the engine pages in and out as the car
moves.

Found by following the executable, not the bytes:

  * `CStreamedWorld::Setup` (Aug 5, `0x00247AB0`) appends `".p2w"` when
    `mb2Player` is set and `".psw"` otherwise, so the two extensions are the
    one-player and two-player cuts of the same world — not a format
    difference. It points `mpStream` at `gB2PSWBuffer` (`0x01100000`) and
    clears **18** unit slots of `1 << 18` bytes each in one-player mode, 12 in
    two-player. 18 x 262144 = 4,718,592 = `sizeof(PSWStreamedWorldStructure)`
    in the DWARF, exactly.
  * `CStreamedWorld::FixUpStreamUnit` (retail `0x002591A0`) is the
    serialization contract. It adds the slot's base address to every pointer
    the unit holds and skips the zero ones — the same `field += base` shape as
    `CRaceCar::FixupRCXFile`. Every offset below is read off that function:

        +0     PSW3DBox            mBBox            four base corners
        +128   SRCCollisionSector  mCollisionUnit   5 pointers, all fixed up
        +176   RpCollBSPTree *     mpCollisionTree  and its own +4
        +180   int                 mxLoadedState    1 on disc; the pump
                                                    at 0x00258EA0 tests
                                                    for 1 and only then
                                                    fixes up and sets 2
        +184   int                 mnOriginalHullID
        +188   int                 mnNumMeshes      the fixup loop's bound
        +192   unsigned            munDataSize      == the record's length
        +196   void *              mpObjects[80]    each, and its +4 and +8
        +516   PSWStreamPVS        mPVS
        +2288  PSSInstanceInfo *   mpInstanced      then mpLTM per instance
        +2292  PSSInstanceInfo *   mpLitInstanced
        +2296  int                 mnNumCoronas[4]
        +2312  void *              mpCoronas[4]     all four fixed up

    Retail's slot stride is `29 * 8192` = 237,568 rather than Aug 5's 262,144,
    and retail's unit is the Aug 5 struct minus the 64-byte `mTrackHull`. The
    file matches **retail** field for field, which is why the offsets above are
    retail's and not the debug build's.

**The oracle is the file itself.** `munDataSize` at +192 is the unit's own
length, so the units tile the file with no external index: unit 0 at 0, unit 1
at its size, and the last one ending exactly at EOF. That holds on all 90
`.psw` and 90 `.p2w` across PS2, Xbox and GameCube, and it is also how byte
order is decided — GameCube writes the identical structure big-endian, and the
tiling only closes for the right one.

Two further checks tie the decode to the data rather than to itself:

  * `.pss` states the same table independently. `mnNumOriginalHulls` and
    `mapStreamSeekOffsets1P` in the sibling static world give every unit's seek
    offset and size, and they agree with the tiling exactly.
  * Each mesh carries a bounding prism — four base corners with the prism's
    height in the first corner's `w`. The decoded vertices of that mesh fall
    inside it, and `height` equals their exact y-extent. A wrong vertex format
    could not satisfy that.

Geometry is a recorded PS2 DMA chain per mesh, decoded through `bin.ps2dma` and
`model.ps2mesh` — the same path the cars take. The container is shared and the
render data is not: an Xbox mesh is a vertex and an index buffer
(`model.xboxmesh`), a GameCube one a GX display list (`model.gxworld`).
"""
import collections
import math
import struct

from .base import Codec, register
from ..bin import ps2dma
from ..bin.binio import BinaryError, OutOfBounds
from ..core import outline as outline_mod
from ..core import preview, provenance
from ..core import spans as spans_mod
from ..core.outline import OutlineNode
from ..model import bounds
from ..model import gxworld
from ..model import mesh as mesh_mod
from ..model import ps2mesh
from ..model import rwinstance
from ..model import xboxmesh
from ..validate.framework import Checker

# PSWStreamedUnit. Named from the Aug 5 DWARF, retail's offsets read off
# CStreamedWorld::FixUpStreamUnit in the retail image.
OFF_BBOX = 0
BBOX_CORNERS = 4                 # PSW3DBox stores 8 RwV4d; four are used
MAX_MESHES = 80                  # sizeof(mpObjects) / sizeof(void *)

#: Which engine generation wrote a unit layout. **A generation is a property of
#: the file, never of the title in the folder name** — `generation()` reads it
#: out of the magic word, and every branch below tests this rather than a build
#: label or `ctx.platform`.
#:
#: There are two, and the SDK now reads both:
#:
#:   GEN0  Burnout 1 — `SRCWorldUnitTag`, units located by the spool chain,
#:         pointers absolute EE addresses, render objects stock `RpMesh`
#:   GEN1  Burnout 2 — `PSWStreamedUnit`, units tiling on `munDataSize`,
#:         pointers unit-relative, render objects `GsPS2RenderObjectPSW`
BURNOUT1_GEN = "gen0"
BURNOUT2_GEN = "gen1"

#: What a mesh's material is called when the PVS names none for it and the
#: codec declines to bind the one its own `mpNiceUsefulPointer` names. See
#: `PswWorld.material_residue` for why that binding is withheld.
#:
#: **The name is the deliverable.** These meshes previously reached Blender
#: with no material at all, which renders as `DefaultMaterial` white and is
#: indistinguishable from an import that failed — and was duly reported as
#: one. A name that says `unbound` distinguishes *"the engine resolves this by
#: another path"* from *"this did not load"*, without claiming the surface
#: draws any particular way.
UNBOUND_PREFIX = "unbound:"

#: **A streamed world's render meshes carry no `srcsdk.object_role`, and this
#: is the measurement that decided it** (register row RC-V24). RC-V2 gave
#: `.rcx`, `.rcf`, `.pss`, `.bgv` and `.tra` their roles; this codec is the
#: one that did not get one, and the row asked for either the remedy or its
#: stated limit. This is the limit, and it is stated here rather than in a
#: report because a reader of this codec is who needs it.
#:
#: **In `.rcx` and `.pss` the role *is* the named array a record was reached
#: through** — `mpMainObjects`, `mpChevrons` — so it separates objects inside
#: one file. A `.psw` has no such arrays. Its meshes hang off units, and a
#: **unit is an address, not a role**: it says which paged slice of the track
#: a surface sits in. So the only role word available for a render mesh is one
#: word for every mesh in the file.
#:
#: Attaching it was written, measured and reverted, and the numbers are why.
#: `view3d/viewport._group_key` takes the SDK's group, then the role, then the
#: address — role before address deliberately, so a car's shell meshes group
#: under `body` rather than under `lod3`. With one constant role attached, the
#: Objects tree collapses (measured 2026-09-07 through the adapter):
#:
#:     TRACKS/EU2/EU2.PSW            48 headings -> 2   (mesh 973, geometry 9)
#:     TRACKS/FORWARD/APTL/APTL.PSW  81 headings -> 4   (mesh 2244, instance
#:                                                       882, prop 91,
#:                                                       geometry 26)
#:
#: — 47 and 78 unit headings gone. And **nothing is gained in exchange**:
#: `tasks_layers._role_of` already answers `visible` for an unroled placement,
#: so the taxonomy's answer would not change, only the sentence beside it. A
#: role that costs the one useful axis and moves no answer is an address
#: dressed as a taxonomy, which is the fabrication `mePipelineID` cost this
#: project once already.
#:
#: **The one distinction the file does make is the exception, and it existed
#: only inside a string.** `_burnout1_scene` draws a unit's *collision hull*
#: where its render meshes did not decode, and named the result
#: `unit N collision` — so "this is the track's rendered surface" and "this is
#: a stand-in at roughly the right shape" were separated by a name a consumer
#: had to parse, which is exactly what RC-V2 exists to end. That one gets a
#: role. Measured 2026-09-07: **0 of 3 sampled Burnout 1 PS2 worlds reach that
#: branch** (EU2 987/987, EU3 938/938, EU4 987/987 render meshes), so the word
#: exists for the branch and not yet for a file, and the exports of all eight
#: tracks measured are unchanged.
#:
#: `semantics.explorer.classify.PSW_KINDS` is where this word means something;
#: nothing here decides what a `collision` surface *is*.
SCENE_ROLE_COLLISION = "collision"
SCENE_ROLES = (SCENE_ROLE_COLLISION,)


def unbound_material_name(material_index, materials=None):
    """The stated-refusal name for a PVS-unbound mesh.

    Carries the texture the unusable pointer named where that is knowable,
    because *which* surface it is is the useful half — on the NTSC-U disc the
    whole residue is `APT_Neon`, `CST_neon` and `APT_Plane_Wnds`. Naming the
    texture is not binding the material: the prefix is what the consumer reads.
    """
    if (materials and material_index is not None
            and 0 <= material_index < len(materials)):
        return "%s%s" % (UNBOUND_PREFIX, materials[material_index])
    return "%sno resolvable material" % UNBOUND_PREFIX

#: An upper bound on one indexed record's index count, used only to reject a
#: record that is not the indexed form before reading megabytes from it. The
#: largest in the corpus is far below this; the check exists so a misread word
#: cannot turn into an allocation.
MAX_INDICES = 1 << 16

#: Bounds on the instance walk in `spans()`. Neither is a format statement --
#: they exist so a misread word cannot turn into a megabyte claim. The corpus
#: maximum for `mnNumLTMs` is far below `MAX_LTMS`.
MAX_INSTANCES = 4096
MAX_LTMS = 4096

# `PSWStreamPVS`, 1772 bytes, at `UnitLayout.pvs`. Offsets are the Aug 5
# DWARF's own; they are *inside* a member this codec already located, so no new
# layout evidence is needed to read them. The struct's size closes the unit
# header arithmetic independently: 516 + 1772 == 2288 == `mpInstanced` in the
# retail layout, and 580 + 1772 == 2352 in the prototype one.
OFF_PVS_NUM_VISIBLE = 0          # mnNumVisibleUnits
OFF_PVS_WETROAD = 16             # mcWetRoadOffset (signed_char)
OFF_PVS_NUM_BLOOM = 14           # mnNumBloom2Materials (signed_short)
OFF_PVS_LIST = 20                # maPVSlist — PSWStreamPVSMesh[]

#: **Six signed-byte indices into the sibling `.pss`'s own arrays**, at PVS +8
#: through +13. The DWARF does not name them and this project did not read them
#: until 2026-08-24, when a fresh track wrote zeros here and the console faulted.
#:
#: `0x002573B4` loads five of them and passes them straight to the packet
#: builder at `0x00253980`, which turns each non-negative one into a record::
#:
#:     lb   a1, 524(v0) .. lb t1, 528(v0)     # PVS +8 .. +12
#:     jal  0x00253980
#:     …
#:     bltz sN, skip                          # -1 == none
#:     lw   a0, 8(s4)                         # → PSSStaticWorld
#:     lw   a0, 72(a0)                        # mpTransBackdrops   (+8..+11)
#:     lw   a0, 80(a0)                        # mpWater            (+12)
#:     addu a0, a0, index*16
#:
#: and the sixth (`+13`, read at `0x00256698`) indexes a 40-byte record array at
#: `PSSStaticWorld + 88`. **`-1` is the only "none"**; a 0 against an array the
#: `.pss` sized at zero is address 0, and the builder then reads `+4` and `+12`
#: off it. Measured across retail: `+9`, `+10` and `+11` are -1 on every unit of
#: every track; `+12` is -1 except where the track has water; `+8` is -1 or a
#: real backdrop index; `+13` is never -1.
OFF_PVS_BACKDROPS = 8            # 4 x signed char, index into mpTransBackdrops
NUM_PVS_BACKDROPS = 4
OFF_PVS_WATER = 12               # signed char, index into mpWater
OFF_PVS_PROP = 13                # signed char, into the +88 array; never -1

#: What "none" is for the five arrays above. Not a convention this project
#: chose — `bltz` is the engine's own test.
PVS_INDEX_NONE = -1
OFF_PVS_NUM_MATERIALS = 1448     # mnNumMaterials
OFF_PVS_MAT_INDICES = 1452       # manMatIndices

#: `PSWStreamPVSMesh`, 84 bytes: `mnUnitOffset` then `macMeshIndex[80]`.
#:
#: **This is the mesh-to-material assignment**, and it is stated by *position*
#: rather than by a field on the mesh. `CStreamedWorld::RenderWorld` (Aug 5
#: prototype, `0x00244AE0`) iterates material slots in the **outer** loop and
#: visible units in the inner one:
#:
#:     for slot in range(mPVS.mnNumMaterials):
#:         for i in range(mPVS.mnNumVisibleUnits):
#:             c = mPVS.maPVSlist[i].macMeshIndex[slot]        # signed char
#:             if c == -1: continue                            # nothing here
#:             unit = units[(current + maPVSlist[i].mnUnitOffset) % slots]
#:             obj  = unit->mpObjects[c]                       # cull, batch
#:         SetCurrentMaterial(CStaticWorld, mPVS.manMatIndices[slot], ...)
#:
#: So slot `s` names both the material (`manMatIndices[s]`, an index into the
#: sibling `.pss`) and, per visible unit, the single mesh that wears it. A unit
#: contributes at most **one** mesh per material — which is what an offline
#: world compiler that merges surfaces by material would emit.
#:
#: Measured over all 30 PS2 retail worlds: **519,736 of 519,736 entries are a
#: valid index into the referenced unit's `mpObjects`, 100.0000%, none out of
#: range.** Every unit has exactly one self row (`mnUnitOffset == 0`), and in
#: **1,533 of 1,595 (96.1%)** the distinct meshes that row names are exactly
#: the unit's whole mesh set; across the corpus it names 42,599 of 42,663
#: meshes (99.85%). The 64 it does not are recorded, not smoothed over.
#:
#: The bound belongs to the **referenced** unit, not the owner. Checking it
#: against the owner instead reported 12.7% out of range — a real reading of
#: the wrong structure, and the same `PSW pointers are unit-relative` trap this
#: format has sprung before.
PVSMESH_SIZE = 84
OFF_PVSMESH_UNIT = 0             # mnUnitOffset
OFF_PVSMESH_INDEX = 4            # macMeshIndex[80]
NO_MESH = -1                     # macMeshIndex sentinel
#: `(1772 - 1452) / sizeof(int)`. The same 80 as `MAX_MESHES`, and the same
#: reason: both arrays are sized by the unit's compiled ceiling.
MAX_UNIT_MATERIALS = 80

#: One `PSWStreamedUnit` header, as a build lays it out.
#:
#: **Two of them exist, and they differ by one field.** The Aug 5 DWARF sizes
#: `PSWStreamedUnit` with a 64-byte `PSWFastHull mTrackHull` at +128, sitting
#: between `mBBox` and `mCollisionUnit`; retail dropped it and every field from
#: `mCollisionUnit` onward moved down 64 bytes. Nothing else changed — not the
#: order, not a type, not the 80 mesh slots — so this is one structure with a
#: field inserted, never two formats.
UnitLayout = collections.namedtuple(
    "UnitLayout", "name track_hull collision collision_tree loaded_state "
                  "hull_id num_meshes data_size objects pvs instanced "
                  "lit_instanced num_coronas coronas header_size bbox "
                  "generation")
UnitLayout.__new__.__defaults__ = (OFF_BBOX, BURNOUT2_GEN)

#: The layout the Aug 5 DWARF states, member for member. Every PS2 prototype
#: and the Aug 6 demo write it.
LAYOUT_TRACK_HULL = UnitLayout(
    "with mTrackHull", track_hull=128, collision=192, collision_tree=240,
    loaded_state=244, hull_id=248, num_meshes=252, data_size=256, objects=260,
    pvs=580, instanced=2352, lit_instanced=2356, num_coronas=2360,
    coronas=2376, header_size=2392)

#: The same structure with `mTrackHull` removed. Every retail build, on all
#: three platforms, and the Mar 2003 Xbox prototype.
LAYOUT_RETAIL = UnitLayout(
    "without mTrackHull", track_hull=None, collision=128, collision_tree=176,
    loaded_state=180, hull_id=184, num_meshes=188, data_size=192, objects=196,
    pvs=516, instanced=2288, lit_instanced=2292, num_coronas=2296,
    coronas=2312, header_size=2328)

#: **`SRCWorldUnitTag` — the same object, one generation earlier**, member for
#: member out of the Sep 12 2001 PAL prototype's own DWARF-1.
#:
#: This is a *third* `UnitLayout` and not a second format, and the comparison is
#: the point. Set the two side by side:
#:
#: | member | Burnout 1 | Burnout 2 (Aug 5) | Burnout 2 (retail) |
#: |---|---:|---:|---:|
#: | collision sector | **+0** | +192 | +128 |
#: | BSP tree pointer | +48 | +240 | +176 |
#: | mesh count | +52 | +252 | +188 |
#: | `dataSize` | +56 | +256 | +192 |
#: | atomic / hull id | +60 `pAtomic` | +248 `mnHullID` | +184 |
#: | `loadedState` | +64 | +244 | +180 |
#: | track hull | +128 | +128 | *(removed)* |
#: | bounding box | **+192** | +0 | +0 |
#: | render objects | +320 `pMeshes` | +260 `mpObjects` | +196 |
#: | PVS | +704 | +580 | +516 |
#: | instanced | +2904 | +2352 | +2288 |
#: | corona data | +3084 | +2360 | +2296 |
#:
#: **Nothing was invented between the two and nothing was dropped.** The
#: bounding box and the collision sector swapped ends, `pAtomic` became
#: `mnHullID`, and the arrays grew or shrank. `SRCCollisionSector`,
#: `SRCCollisionVertex`, `SRCCollisionPoly`, `RpCollBSPTree`,
#: `RpCollBSPBranchNode` and `RpCollBSPLeafNode` are **byte-identical in both
#: builds' DWARF** — which is why `model.collision` reads Generation 0 with no
#: change beyond a relocation base.
#:
#: `header_size` is 3096: `padData` begins there and everything before it is a
#: field the DWARF names.
LAYOUT_BURNOUT1 = UnitLayout(
    "SRCWorldUnitTag", track_hull=128, collision=0, collision_tree=48,
    loaded_state=64, hull_id=60, num_meshes=52, data_size=56, objects=320,
    pvs=704, instanced=2904, lit_instanced=2908, num_coronas=3092,
    coronas=3084, header_size=3096, bbox=192, generation=BURNOUT1_GEN)

#: `sizeof(SRCWorldUnitTag)`, and the stride `CSpoolBuffer::GetWorldUnit`
#: multiplies by. Re-exported from `bin.spoolchain` so a reader of this file
#: does not have to go and find it.
BURNOUT1_UNIT_SIZE = 307200

#: `sizeof(RpMesh)` — `{RxVertexIndex *indices; RwUInt32 numIndices;
#: RpMaterial *material;}`, straight out of RenderWare. **Generation 0's render
#: object is stock RenderWare's**; Criterion replaced it with their own
#: `GsPS2RenderObjectPSW` for Burnout 2. That single fact is the largest
#: architectural difference between the two world formats.
RPMESH_SIZE = 12
RPMESH_INDICES = 0
RPMESH_NUM_INDICES = 4
RPMESH_MATERIAL = 8

#: `RpAtomic`, Burnout 1's DWARF — 112 bytes. Only the two fields the render
#: walk needs: the resource entry the runtime fills in (**null on disc**, which
#: is what sent an earlier reading looking in the wrong place) and the geometry.
RPATOMIC_SIZE = 112
RPATOMIC_REP_ENTRY = 20
RPATOMIC_GEOMETRY = 24

#: `sizeof(RpMaterial)` is 28 in the DWARF; the array in a `.psw` steps **48**,
#: so 20 bytes of RenderWare plugin data follow each one. Measured from the
#: pointers the mesh records hold, not assumed: consecutive `RpMesh.material`
#: values differ by exactly this.
RPMATERIAL_STRIDE = 48
RPMATERIAL_TEXTURE = 0
RPMATERIAL_COLOR = 4
RPMATERIAL_SURFACE = 12          # RwSurfaceProperties: ambient, specular, diffuse

#: `StreamPVS`, Generation 0 — and the interesting half of the comparison.
#:
#:     +0     numVisibleUnits             u8
#:     +1     numVisibleMaterialsOpaque   u8
#:     +2     numVisibleMaterialsAlpha    u8
#:     +3     alphaMaterialOffset         u8
#:     +20    PVSlist[17]                 StreamPVSMesh, 100 B each
#:     +1720  pTextureList[96]            RwTexture *
#:     +2104  nDrawnMeshes[24]
#:
#: against Burnout 2's `PSWStreamPVS`, which holds `manMatIndices[80]` where
#: this holds `pTextureList[96]`. **The mechanism is identical and the
#: indirection moved.** Generation 0 puts a *pointer to the texture* in the
#: unit; Generation 1 puts an *index into the sibling `.pss`'s material table*.
#: That is what makes Burnout 2's `.psw` depend on its `.pss` and Burnout 1's
#: not — an evolution with a measurable consequence, not a cosmetic rename.
#:
#: `alphaMaterialOffset` is `mcWetRoadOffset` under an earlier name: the slot
#: at which the second render pass begins. Measured on EU2 unit 0 --
#: `numVisibleMaterialsOpaque` 32, `numVisibleMaterialsAlpha` 5,
#: `alphaMaterialOffset` 32, and **exactly 37 non-null texture pointers**.
B1_PVS_NUM_VISIBLE = 0
B1_PVS_NUM_OPAQUE = 1
B1_PVS_NUM_ALPHA = 2
B1_PVS_ALPHA_OFFSET = 3
B1_PVS_LIST = 20
B1_PVS_TEXTURE_LIST = 1720
B1_PVSMESH_SIZE = 100            # StreamPVSMesh: unitIndex + meshIndex[96]
B1_PVSMESH_UNIT = 0
B1_PVSMESH_INDEX = 4
B1_MAX_UNIT_MATERIALS = 96       # (2104 - 1720) / sizeof(void *)
B1_MAX_VISIBLE_UNITS = 17        # (1720 - 20) / sizeof(StreamPVSMesh)

#: `mNumStreamUnits`, the two values `CSpoolBuffer::Init` compiles in. Quoted
#: by the validator so a reader can compare the ring a file actually fills
#: against the ring the engine allocates; see `bin.spoolchain`.
_SPOOL_RING_1P = 18
_SPOOL_RING_2P = 11

#: Retail first: it is the overwhelming majority of the corpus, and the two
#: are mutually exclusive anyway (see `_tiling`).
LAYOUTS = (LAYOUT_RETAIL, LAYOUT_TRACK_HULL)

# `GsPS2RenderObjectPSW`. The first 16 bytes are the render object itself and
# never changed; what follows it is the mesh's bounding volume, and that grew
# twice. The Aug 5 DWARF sizes the class at 32 with `RwV4d mBoundingSphere` at
# +16; Jul 27 has no bounding volume at all and retail replaced the sphere with
# the same four-corner prism the units use.
BOUND_NONE = "none"
BOUND_SPHERE = "sphere"
BOUND_PRISM = "prism"
BOUND_BOX = "box"                # GameCube: an oriented box (`model.gxworld`)

RecordLayout = collections.namedtuple("RecordLayout", "size bound")
RECORD_BARE = RecordLayout(16, BOUND_NONE)
RECORD_SPHERE = RecordLayout(32, BOUND_SPHERE)
RECORD_PRISM = RecordLayout(80, BOUND_PRISM)
#: The GameCube draw record, whose bound is a separate 64-byte box.
RECORD_GX = RecordLayout(gxworld.RECORD_SIZE, BOUND_BOX)
#: Keyed by the size the file states, which is how a record layout is chosen.
RECORD_LAYOUTS = {r.size: r for r in (RECORD_BARE, RECORD_SPHERE,
                                      RECORD_PRISM)}
#: Used when the file states nothing this recognizes — Xbox and GameCube put
#: their own native geometry behind `mpRenderData`, so the distance to it is
#: not a statement about the record. Retail's prism is the safe assumption
#: there because those are the builds that write it.
RECORD_DEFAULT = {LAYOUT_RETAIL.name: RECORD_PRISM,
                  LAYOUT_TRACK_HULL.name: RECORD_SPHERE}

# Collision record sizes. `model.collision` owns these; they are bound here at
# import so `spans()` does not reach into another module per unit, and so a
# change there is a change here.
#: `PSSInstanceInfo` (8 B: `mnNumLTMs`, `mpLTM`) and `RwMatrixTag` (64 B), both
#: from the Aug 5 DWARF. `B2CoronaTag` is 48 B, likewise.
INSTANCE_INFO_SIZE = 8
MATRIX_SIZE = 64
CORONA_TAG_SIZE = 48

#: **The two instance arrays do not hold the same record, and the file says
#: so.** `mpLitInstanced` resolves to a stock `RwMatrixTag` — `RwV3d` plus a
#: pad word, four times over — and `mpInstanced` resolves to a 64-byte
#: Criterion record whose axes sit in slots 0, 1 and **3** of each quadword
#: with a color byte in slot 2. Same information, one extra field, and reading
#: either through the other's layout puts two axes on top of each other.
#:
#: Measured over the 30 Burnout 2 NTSC-U PS2 retail worlds, and each reading is
#: settled by an oracle the wrong one cannot satisfy:
#:
#: * **orthogonality.** The three axes are mutually perpendicular on
#:   **24,992 of 24,992** instanced records under `INSTANCE_AXES` (worst
#:   `|dot|` **0.000000**) and on 6,820 under the lit layout; on **4,284 of
#:   4,284** lit records under `LIT_AXES` and on 0 under the instanced one.
#:   They are *not* orthonormal — an instance carries scale — which is why
#:   the test is perpendicularity and not unit length.
#: * **the fixed slot.** The lit record's first pad word is `0x00020003` --
#:   `rwMATRIXINTERNALIDENTITY | rwMATRIXTYPEORTHONORMAL`, RenderWare's own
#:   flags — on 4,284 of 4,284. The instanced record's fourth color slot is
#:   **128** on 24,992 of 24,992, which is PS2 full alpha (stored 0..128), and
#:   the other three never exceed 0xFF.
#: * **placement.** Every position lands inside the track's own decoded
#:   geometry extent: 10,202 of 10,202 over the ten worlds sampled.
#:
#: The color is the same idea Generation 2/3 uses — `CB4InstanceData` is a
#: matrix with the per-instance color packed into a spare component of each
#: row — so this is an engine convention seen one generation earlier, not a
#: Burnout 2 quirk.
INSTANCE_AXES = ((0, 1, 3), (4, 5, 7), (8, 9, 11), (12, 13, 15))
LIT_AXES = ((0, 1, 2), (4, 5, 6), (8, 9, 10), (12, 13, 14))
#: Where the instanced record keeps its RGBA, one byte per quadword.
INSTANCE_COLOUR_SLOTS = (2, 6, 10, 14)
#: GameCube keeps the same three bytes elsewhere: its instanced record is a
#: plain `RwMatrix` like the lit one, flags word included, with red, green, and
#: blue in the padding of the last three rows and no alpha. Read that way, the
#: 30 NTSC-U tracks place 29,276 instances on each console, 29,177 of them
#: with one transform record for record (the rest are ordered differently
#: inside their unit), and 24,968 of 24,982 colors are PS2's exactly.
GC_INSTANCE_COLOUR_SLOTS = (7, 11, 15)
#: What that alpha reads on every record measured. PS2 stores alpha 0..128.
INSTANCE_ALPHA = 128
#: `rwMATRIXINTERNALIDENTITY | rwMATRIXTYPEORTHONORMAL`, the lit record's flags.
LIT_MATRIX_FLAGS = 0x00020003

#: One drawn copy of a `.pss` instanced object: which array declared it, which
#: slot of that array (i.e. which object), the unit that placed it, the 4x3
#: row-major transform, and the per-instance color where the record carries
#: one. `colour` is None for a lit instance, whose record has no color field.
#: **`index` and `offset` are what make a placement addressable.** A slot can
#: place the same object many times — `mnNumLTMs` is exactly that count — so
#: `(kind, unit, slot)` names a *run* of matrices and not one of them. Without
#: `index` two copies of one building are indistinguishable, which is the
#: identity defect coronas had: their `index` is per-array and a track has
#: three arrays each starting at 0.
#:
#: `offset` is the matrix's absolute position in the file. A return path
#: splices there, and it is the only field that lets a reader check a row
#: against a hex dump.
InstancePlacement = collections.namedtuple(
    "InstancePlacement", "kind slot unit index offset transform colour")

#: Where each axis of a placement's 4x3 transform sits inside its 64-byte
#: matrix, **as float indices**, and the only statement of it.
#: `instance_placements` reads through these and
#: `codecs.pswwrite.apply_instance` writes through them, so the writer cannot
#: drift from the reader that validated it — the rule `codecs.bgd`,
#: `codecs.sgd` and `psw.CORONA_SCHEMA` all state.
#:
#: **The two arrays do not share a layout and that is measured, not assumed.**
#: `mpInstanced` is a Criterion record whose axes sit in slots 0, 1 and **3**
#: of each quadword with a color byte in slot 2; `mpLitInstanced` is a stock
#: `RwMatrixTag` with axes in 0, 1, 2 and a pad word. Reading either through
#: the other's layout puts two axes on top of each other.
INSTANCE_SCHEMA = {"instance": INSTANCE_AXES, "lit_instance": LIT_AXES}

#: **The lit record's three remaining slots, and only one of them is a pad.**
#: Measured over all 4,284 lit placements in the 30 PS2 retail worlds:
#:
#: * slot 3 is `0x00020003` on 4,284 of 4,284 — the RenderWare flags above;
#: * **slot 7 is a float and it varies** — 201 distinct values, 1.0 on 1,262
#:   records and as low as 0.091 — which is the same slot `B2PropObject` calls
#:   `mnIntensity` at `+28`. The two records are the same shape wearing
#:   different names, and that is why a lit instance is authored with an
#:   intensity rather than a pad;
#: * slot 11 is `0x004684DA` on 4,284 of 4,284, identical across every track,
#:   so it is a constant the exporter emits and not a per-record field. It is
#:   written verbatim because a record that decodes correctly and does not
#:   match the corpus byte for byte is not the same record;
#: * slot 15 is zero on 4,284 of 4,284.
LIT_INTENSITY_SLOT = 7
LIT_CONSTANT_SLOT = 11
LIT_CONSTANT = 0x004684DA

#: What the RGB slots of an instanced record read when nothing tints it. The
#: alpha slot is `INSTANCE_ALPHA` and is not a caller's to choose: it is 128 on
#: 24,992 of 24,992 shipped records.
INSTANCE_WHITE = (0x80, 0x80, 0x80)


def pack_instance_matrix(kind, transform, colour=None, intensity=1.0,
                         endian="<"):
    """One 64-byte placement record, written through `INSTANCE_SCHEMA`.

    `transform` is the twelve floats `InstancePlacement.transform` carries --
    three basis rows then the position — so this function and
    `instance_placements` are exact inverses and neither can drift from the
    other's idea of where an axis lives. That is the rule `codecs.bgd`,
    `codecs.sgd` and `CORONA_SCHEMA` all state, applied to the one record on
    this side that had a reader and no writer.

    **This is a synthesizer, not a template copy.** It is allowed to be,
    because every one of the sixteen slots is accounted for above: the twelve
    the axes claim, the three constants and the one field that varies. A
    `B2CoronaTag` is *not* synthesizable on the same terms — it has a
    four-byte member this project has never named — which is why
    `model.unitbuild` still carries corona runs as bytes.
    """
    if kind not in INSTANCE_SCHEMA:
        raise ValueError("%r is not an instance array; the unit header "
                         "declares %s" % (kind, sorted(INSTANCE_SCHEMA)))
    if len(transform) != 12:
        raise ValueError("a placement is three basis rows and a position, so "
                         "twelve floats and not %d" % len(transform))
    axes = INSTANCE_SCHEMA[kind]
    buf = bytearray(MATRIX_SIZE)
    for row, slots in enumerate(axes):
        for j, slot in enumerate(slots):
            struct.pack_into(endian + "f", buf, slot * 4,
                             float(transform[row * 3 + j]))
    if kind == "instance":
        rgb = tuple(colour) if colour else INSTANCE_WHITE
        if len(rgb) == 4:
            rgb = rgb[:3]
        for slot, v in zip(INSTANCE_COLOUR_SLOTS,
                           tuple(rgb) + (INSTANCE_ALPHA,)):
            struct.pack_into(endian + "I", buf, slot * 4, int(v) & 0xFF)
    else:
        struct.pack_into(endian + "I", buf, 3 * 4, LIT_MATRIX_FLAGS)
        struct.pack_into(endian + "f", buf, LIT_INTENSITY_SLOT * 4,
                         float(intensity))
        struct.pack_into(endian + "I", buf, LIT_CONSTANT_SLOT * 4,
                         LIT_CONSTANT)
    return bytes(buf)


def pack_instance_run(kind, placements, endian="<"):
    """A whole `mpLTM` run for one `PSSInstanceInfo` slot.

    `placements` is an iterable of `(transform,)`, `(transform, colour)` or
    `(transform, colour, intensity)` — always a sequence whose first element
    is the twelve floats, so there is nothing to guess about. `unitbuild` takes
    the result as the slot's record bytes, so a fresh unit places instanced
    scenery without copying a matrix out of a retail track.
    """
    out = bytearray()
    for p in placements:
        transform = p[0]
        colour = p[1] if len(p) > 1 else None
        intensity = p[2] if len(p) > 2 else 1.0
        out += pack_instance_matrix(kind, transform, colour, intensity, endian)
    return bytes(out)


from ..model import collision as _collision_mod
from ..model.collision import (VERTEX_SIZE as _COLL_VERTEX,
                               POLY_SIZE as _COLL_POLY)
from ..core.counts import counted, plural

MESH_RECORD_SIZE = RECORD_PRISM.size     # retail, kept for readability below
OFF_MESH_PIPELINE = 0
OFF_MESH_DATA = 4
OFF_MESH_NICE = 8
OFF_MESH_SIZE = 12

#: `sizeof(PSSMaterial)` from the Aug 5 DWARF — and the measured stride of
#: whatever `mpNiceUsefulPointer` points at. See `RenderMesh.material_index`.
PSS_MATERIAL_SIZE = 64

#: `pss.PIPELINE_NAMES`' word for the pipeline that draws GS lines.
LINE_PIPELINE = "LINELIST"

#: How many unit slots the ring holds, by cut. A unit is loaded into slot
#: `index % SLOT_COUNT[cut]`, and that is what makes `mpNiceUsefulPointer`
#: resolvable at all.
#:
#: **18 for one-player is the engine's own number** — `CStreamedWorld::Setup`
#: clears 18 slots of `1 << 18` bytes and 18 x 262144 is
#: `sizeof(PSWStreamedWorldStructure)` exactly.
#:
#: **14 for two-player is measured, and it is not what Setup clears.** Setup
#: reserves 12 there, but the ring the *exporter* wrote these pointers against
#: is 14: swept over 2..40 on all 30 `.p2w`, 14 wins on every one, scoring
#: 99.85% against `manMatIndices` where the next best manages 56%. Twelve
#: scores 2.9%. So the count that matters for reading a file is the one the
#: writer used, and the two are not the same number — which is exactly the
#: kind of thing a measurement catches and an assumption does not.
SLOT_COUNT = {False: 18, True: 14}

#: Retail's slot stride, `29 * 8192`. Independently confirmed by the material
#: pointers: of every stride tried at 1 KB steps, this one collapses APTL's
#: 2,244 pointers to 342 distinct targets and the next best gives 1,200.
SLOT_STRIDE = 29 * 8192

#: How far the material array's origin may sit above the lowest address any
#: mesh references. Measured: the answer is 0 on 26 of the 30 PS2 tracks and 2
#: on the other four, so the window only has to be wide enough to contain a
#: handful of unreferenced leading materials.
MAX_MATERIAL_SHIFT = 8
OFF_MESH_BOUND = 16
OFF_MESH_PRISM = OFF_MESH_BOUND
# Render data is aligned to a DMA cache line after the record.
RENDER_ALIGN = 128

PIPELINES = {
    0: "PRELITWORLD", 1: "PRELITWORLD_BFC", 2: "PRELITWORLD_SPECULAR",
    3: "PRELITWORLD_BFC_SPECULAR", 4: "PRELITWORLD_WATER",
    5: "PRELITWORLD_GLASS", 6: "PRELITWORLD_BFC_GLASS", 7: "PRELITINSTANCES",
}

CLAIMS = (
    provenance.Claim(
        "psw.units",
        "A .psw is a sequence of PSWStreamedUnit memory images; each states "
        "its own length in munDataSize at +192, so the units tile the file.",
        provenance.OBS, ("PS2 Retail", "Xbox Retail", "GC Retail"),
        "The tiling closes exactly on all 180 .psw/.p2w files across three "
        "platforms, and the unit counts per track are identical on all three.",
        "python -m srcsdk.tools.worlddump --corpus",
        witnesses=(provenance.BURNOUT, provenance.REVERSED)),
    provenance.Claim(
        "psw.layout",
        "Unit field offsets come from CStreamedWorld::FixUpStreamUnit, which "
        "relocates every pointer the unit holds by adding the slot base.",
        provenance.OBS, ("PS2 Retail", "PS2 Aug5 Prototype"),
        "Retail 0x002591A0 fixes up +2288/+2292 (instance arrays and their "
        "mpLTM), +2312..+2324 (coronas), +176 (collision tree and its +4), "
        "+132/+140/+148/+156/+164 (SRCCollisionSector's five pointers) and, "
        "for i < [+188], mpObjects[i] at +196 plus that object's +4 and +8. "
        "Names and types are the Aug 5 DWARF's PSWStreamedUnit.",
        "python -m srcsdk.tools.worlddump --claims",
        witnesses=(provenance.BURNOUT, provenance.REVERSED)),
    provenance.Claim(
        "psw.twoplayer",
        ".psw and .p2w are the one-player and two-player cuts of one world, "
        "not two formats.",
        provenance.OBS, ("PS2 Aug5 Prototype",),
        "CStreamedWorld::Setup @0x00247AB0 appends '.p2w' when mb2Player is "
        "set and '.psw' otherwise, then reserves 12 unit slots instead of 18.",
        "python -m srcsdk.tools.worlddump --claims",
        witnesses=(provenance.BURNOUT, provenance.REVERSED)),
    provenance.Claim(
        "psw.renderdata",
        "mpObjects[i] points at an 80-byte render record; its mpRenderData is "
        "a recorded PS2 DMA chain and munNiceUsefulNumber is that chain's "
        "length in bytes.",
        provenance.OBS, ("PS2 Retail",),
        "16 + QWC*16 equals munNiceUsefulNumber and the VIF walk consumes "
        "every block exactly: 2,244/2,244 on APTL.PSW and corpus-wide.",
        "python -m srcsdk.tools.worlddump --corpus",
        witnesses=(provenance.BURNOUT, provenance.REVERSED)),
    provenance.Claim(
        "psw.adc",
        "A world mesh's V4-8 (or V3-8) array at VU address 2 is prelit RGB, "
        "and the LOW BIT OF BLUE is the ADC kick-suppression flag, not "
        "lighting. The V3-8 form is the same array with alpha left unwritten.",
        provenance.OBS, ("PS2 Retail", "PS2 Aug5 Prototype"),
        "_PW2InstanceCode (PrelitWorld2.cpp) at 0x001C905C loads blue, clears "
        "bit 0 (`and $t1,$t1,-2`), then ors 1 in when pADC[i] is set, and its "
        "untextured path writes RGB (0,0,adc) with alpha 0x80. Honouring the "
        "flag drops spanning triangles across six tracks from 8,190 to 2,054 "
        "and the worst edge ratio from 318x to 122x.",
        "python -m srcsdk.tools.geomcheck --corpus --ext .psw",
        witnesses=(provenance.BURNOUT, provenance.REVERSED)),
    provenance.Claim(
        "psw.prism",
        "The 64 bytes after the render object are the mesh's bounding prism: "
        "four base corners at the mesh's minimum y, with the prism's height in "
        "the first corner's w.",
        provenance.OBS, ("PS2 Retail",),
        "For every decoded mesh, w equals max(y) - min(y) of that mesh's own "
        "vertices and corner 0's y equals their minimum -- exactly, on all "
        "42,663 PS2 meshes. A wrong vertex format could not satisfy a "
        "relation to a field it never reads. The x/z containment is a "
        "separate and weaker fact: it holds within float32 tolerance on all "
        "but one mesh (FWYS unit15/mesh4, 0.033 world units out), so it is "
        "graded WARN and does not carry this claim.",
        "python -m srcsdk.tools.worlddump --corpus",
        witnesses=(provenance.BURNOUT, provenance.REVERSED)),
    provenance.Claim(
        "psw.hull",
        "A unit's mBBox is a convex quad prism -- four coplanar base corners "
        "with the height in corner 0's w -- and the engine selects units by "
        "testing a world position against it.",
        provenance.OBS, ("PS2 Retail", "PS2 Aug5 Prototype"),
        "The DWARF sizes PSWFastHull at 64 bytes with one member, maPlanes, "
        "which is four RwV4d planes; Aug 5's PSWStreamedUnit carries it as "
        "mTrackHull beside mBBox. CStreamedWorld::TestPosition @0x00246F60 is "
        "the consumer. All 1,595 PS2 hulls are convex quads, none axis-"
        "aligned.",
        "python -m srcsdk.tools.worlddump --track <track dir>",
        witnesses=(provenance.BURNOUT, provenance.REVERSED)),
    provenance.Claim(
        "psw.sameworld",
        "The .bgd logical track and the .psw visual world are in one "
        "coordinate frame and describe the same track.",
        provenance.OBS, ("PS2 Retail",),
        "Across all 30 PS2 track directories: 652 of 652 starting-grid slots "
        "lie inside a stream-unit hull in full 3D with zero tolerance, and "
        "1,595 of 1,595 hulls contain at least one road node. The two files "
        "are written by different exporters and read by different codecs here "
        "with no shared constant.",
        "python -m srcsdk.tools.worlddump --corpus --track",
        witnesses=(provenance.BURNOUT, provenance.REVERSED)),
    provenance.Claim(
        "psw.unitlayout",
        "PSWStreamedUnit has two layouts and they differ by one field: the "
        "64-byte PSWFastHull mTrackHull at +128, which retail removed. Every "
        "field from mCollisionUnit onward is 64 bytes lower in retail.",
        provenance.OBS, ("PS2 Jul27 Prototype", "PS2 Aug5 Prototype",
                         "PS2 Aug6 Demo", "PS2 Retail", "Xbox Retail",
                         "GC Retail"),
        "The Aug 5 DWARF states the whole table -- mBBox +0, mTrackHull +128, "
        "mCollisionUnit +192 ... munDataSize +256, macPadData +2392 -- and "
        "the corpus confirms it independently: munDataSize tiles the file at "
        "+256 on all 124 PS2 prototype and demo .psw/.p2w, at +192 on the "
        "other 292, and never at both -- 416 files in all. Under the +64 "
        "reading every one of the prototypes' 172,364 render blocks is a valid "
        "recorded DMA chain (16 + QWC*16 == munNiceUsefulNumber), against zero "
        "before it.",
        "python -m srcsdk.tools.worlddump --corpus",
        witnesses=(provenance.BURNOUT, provenance.REVERSED)),
    provenance.Claim(
        "psw.boundvolume",
        "The 16-byte render object never changed; the bounding volume after "
        "it grew twice -- absent (Jul 27), a sphere (Aug 5, Aug 6 demo), then "
        "the four-corner prism (retail). The file states which: the distance "
        "from a record to its own mpRenderData is that build's record size.",
        provenance.OBS, ("PS2 Jul27 Prototype", "PS2 Aug5 Prototype",
                         "PS2 Aug6 Demo", "PS2 Retail"),
        "The smallest record-to-data distance is 16 on all 64 Jul 27 files, "
        "32 on all 56 Aug 5 and all 4 demo files, and 80 on all 112 PS2 "
        "retail files -- per file, no exceptions, and the Aug 5 DWARF sizes "
        "GsPS2RenderObjectPSW at 32 with mBoundingSphere at +16. The sphere "
        "is corroborated by geometry it never touches: on all 39,651 Aug 5 "
        "meshes the greatest distance from the stated center to a decoded "
        "vertex divided by the stated radius is 1.000000 -- so the radius is "
        "the exact minimal enclosing radius, not merely a bound.",
        "python -m srcsdk.tools.worlddump --corpus",
        witnesses=(provenance.BURNOUT, provenance.REVERSED)),
    provenance.Claim(
        "psw.materials",
        "A streamed unit names its material set in PSWStreamPVS.manMatIndices, "
        "and those index the sibling .pss's PSSStaticWorld.mpMaterials. The "
        "render record names no material and no texture at all.",
        provenance.OBS, ("PS2 Retail", "PS2 Aug5 Prototype"),
        "The Aug 5 DWARF sizes PSWStreamPVS at 1772 with mnNumMaterials at "
        "+1448 and manMatIndices at +1452, and the unit header arithmetic "
        "closes on it independently (pvs 516 + 1772 == mpInstanced 2288 in "
        "retail, 580 + 1772 == 2352 in the prototype layout). On APTL every "
        "one of the 107 distinct indices is inside the .pss's 149 materials, "
        "105 of them name an RwTexture, and all 103 distinct textures those "
        "name decode to pixels. GsPS2RenderObjectPSW is four words -- "
        "mePipelineID, mpRenderData, mpNiceUsefulPointer, munNiceUsefulNumber "
        "-- with no material or texture member, unlike GsPS2RenderObjectCar, "
        "which has munTex0Index at +46.",
        "python -m srcsdk.tools.worlddump --textures <track dir>",
        witnesses=(provenance.BURNOUT, provenance.REVERSED)),
    provenance.Claim(
        "psw.pipeline_unset",
        "mePipelineID is NOT serialized in a PS2 .psw, so on PS2 it must "
        "never be used to name anything. On Xbox the word at the same place "
        "is 1 on every world record, but the retail executable treats the "
        "record as a D3DVertexBuffer, so that 1 is not shown to be a "
        "pipeline id. GameCube has no such field: its draw record opens "
        "with the material index (psw.gx). Branch on whether the value is in "
        "the enum, never on the platform.",
        provenance.OBS, ("PS2 Retail", "PS2 Jul27 Prototype",
                         "PS2 Aug5 Prototype", "PS2 Aug6 Demo", "Xbox Retail",
                         "Xbox Mar2003 Prototype"),
        "Corpus-wide census of 248,000 read render objects: PS2 holds a value "
        "in 1-7 on 56 of 162,698 (0.03%) -- 57,087 zero, 105,555 outside the "
        "enum -- and the rate is 0.02-0.06% in every build and every record "
        "size (Jul 27 16 B, Aug 5 and demo 32 B, retail 80 B). **Xbox holds "
        "one on 85,292 of 85,292 -- 100.00%, none zero and none outside**, in "
        "both the Mar 2003 prototype and retail. So the field is real and the "
        "PS2 exporter does not write it. GameCube contributes no evidence: "
        "what mpObjects[] addresses there, 64 bytes apart, are bounding "
        "boxes, and the draw records beside them hold no pipeline word. On "
        "PS2 the unwritten values "
        "are "
        "near-unique with float bit patterns (0x3F800000 = 1.0f, 0xC0000000 = "
        "-2.0f). Between NTSC-U and NTSC-J APTL.PSW -- geometry "
        "byte-identical, data_size differing on 0 of 2,244 and "
        "mpNiceUsefulPointer on 0 -- mePipelineID differs on 390. The record "
        "base is not in doubt: the bounding prism at +16 reproduces each "
        "mesh's own decoded min/max y on 100% of both the valid-pipeline and "
        "invalid-pipeline meshes. **A second control is the sibling file**: "
        "the same field in the .pss's GsPS2RenderObject is valid on 1,090 of "
        "1,090 PS2 retail objects, spread over all eight values (0:976 1:26 "
        "2:14 3:10 4:2 5:14 6:40 7:8). A reader mis-locating the field could "
        "not be right in two places and wrong in one. Corrected 2026-11-12 "
        "(inferred from same-build disassembly): "
        "the statement read 'mePipelineID is serialised in a .psw on XBOX "
        "and NOT on PS2'. Retail default.xbe 0x000C5550 passes the Xbox "
        "record pointer to 0x00215100 as SetStreamSource's stream data, and "
        "0x00215100 adds 0x80000 to its first dword, the D3D resource "
        "reference count; so +0/+4/+8 are D3DVertexBuffer Common/Data/Lock. "
        "The value 1 on 85,292 of 85,292 Xbox records is consistent with a "
        "reference count of 1 and the vertex-buffer type, and was never shown "
        "to be a pipeline id. Consistent, not proven exclusive. The PS2 half "
        "is unaffected.",
        "python -m srcsdk.tools.worlddump --corpus --materials",
        witnesses=(provenance.BURNOUT, provenance.REVERSED)),
    provenance.Claim(
        "psw.materialpointer",
        "GsPS2RenderObjectPSW.mpNiceUsefulPointer is the mesh's PSSMaterial *. "
        "Relocated through the slot ring it names the same material the PVS "
        "table does, on every mesh both describe.",
        provenance.OBS, ("PS2 Retail",),
        "FixUpStreamUnit relocates the field by the slot base, so the file "
        "stores material_address - slot_base. Adding (unit index % ring) * "
        "237,568 back resolves APTL's 2,244 pointers to 109 distinct targets, "
        "every one 64-byte aligned -- and sizeof(PSSMaterial) is 64 in the "
        "Aug 5 DWARF. The ring is 18 one-player and 14 two-player, each swept "
        "over 2..40 and each winning on every file (99.85% against 56% for "
        "the runner-up). The stride was swept at 1 KB steps and 237,568 gives "
        "342 distinct targets against 1,200 for the next best. **Cross-check: "
        "over all 60 PS2 world files this and maPVSlist name the same "
        "material for 85,198 of 85,198 meshes, zero disagreements, sharing no "
        "field or constant.** It also names 128 meshes no PVS slot reaches, "
        "and those are NOT merged into mesh_materials(): they are the only "
        "ones the cross-check cannot speak for, and three of the materials "
        "they name are outside the union of every unit's manMatIndices.",
        "python -m srcsdk.tools.worlddump --textures <track dir>",
        witnesses=(provenance.BURNOUT, provenance.REVERSED)),
    provenance.Claim(
        "psw.gx",
        "A GameCube world keeps its surfaces as GX display lists over "
        "position, normal, color, and UV arrays the unit's meshes share, and "
        "each draw record names its material.",
        provenance.SUP, ("Burnout 1 GameCube", "Burnout 2 GameCube"),
        "Burnout 2: 170,584 of 170,584 records in 120 files walk exactly, "
        "submit their declared vertex count, name the material maPVSlist "
        "gives the mesh, and lie within 0.9 units of the mesh's own bounding "
        "box. Burnout 1: 7,786 unit loads in 34 distinct files. Positions, "
        "UVs, colors, and winding agree with the PS2 build of the same track. "
        "Layouts: model.gxworld and codecs.b1gcworld.",
        "python -m unittest srcsdk.tests.test_gxworld "
        "srcsdk.tests.test_b1gcworld",
        witnesses=(provenance.BURNOUT, provenance.REVERSED)),
    provenance.Claim(
        "psw.platform",
        "The unit container is shared across PS2, Xbox and GameCube; each "
        "keeps its render payload in its own console's form.",
        provenance.OBS, ("PS2 Retail", "Xbox Retail", "GC Retail"),
        "All three tile identically and agree on unit counts per track "
        "(APTL 78, APTS 36, CSTL 50); GameCube writes the same structure "
        "big-endian. PS2 stores a DMA chain, Xbox a vertex and an index "
        "buffer, GameCube a GX display list over shared arrays (psw.gx).",
        "python -m srcsdk.tools.worlddump --corpus",
        witnesses=(provenance.BURNOUT, provenance.REVERSED)),
)


# ---- model -----------------------------------------------------------------
class RenderMesh(object):
    """One `GsPS2RenderObjectPSW` and the DMA block it points at."""

    __slots__ = ("index", "unit", "record_offset", "pipeline", "data_offset",
                 "nice_pointer", "data_size", "prism", "sphere", "bound",
                 "block", "record_span", "undecoded_reason", "material_index",
                 "material_name",
                 "vertex_buffer", "index_buffer", "index_count", "stride",
                 "layout", "layout_refusal", "record_material", "gx")

    def __init__(self, index, unit, record_offset):
        self.index = index
        self.unit = unit
        self.record_offset = record_offset      # absolute, in the file
        # None until the record is actually read. A default of 0 meant an
        # unread record reported `PRELITWORLD`, which is a real pipeline name
        # invented for bytes nobody looked at — every GameCube mesh claimed it.
        self.pipeline = None
        self.data_offset = 0                    # absolute, in the file
        self.nice_pointer = 0
        self.data_size = 0
        #: The mesh's bounding volume, in whichever form this build wrote.
        #: Exactly one of these is populated; `bound` says which, so a reader
        #: never has to infer "empty prism" from an empty list.
        self.bound = BOUND_NONE
        self.prism = []                         # [(x, y, z, w)] x 4
        self.sphere = None                      # (x, y, z, radius)
        #: Set instead of `block` when the record is the **indexed** form --
        #: a vertex buffer plus a u16 index buffer rather than a recorded DMA
        #: chain. Absolute file offsets, resolved from the unit.
        self.vertex_buffer = 0
        self.index_buffer = 0
        self.index_count = 0
        self.stride = 0
        #: The indexed form's element, a `xboxmesh.LAYOUTS` key, once the
        #: sibling `.pss` materials are bound (`bind_material_properties`).
        #: None until then: the file alone does not say which element a
        #: vertex buffer holds -- its material's pipeline does.
        self.layout = None
        #: Why `layout` stayed None after a bind, or None.
        self.layout_refusal = None
        #: The indexed record's word at +20, which names the same `PSSMaterial`
        #: slot as `maPVSlist` (see `_read_indexed_mesh`). Kept as read; the
        #: layout binding uses the PVS route, the engine's own.
        self.record_material = None
        #: Which `PSSMaterial` in the sibling `.pss` paints this mesh, or None.
        #: **This is the answer to which mesh draws with which texture** — see
        #: `StreamedWorld.solve_material_indices`. Resolving the *name* needs
        #: the other file and is the relationship layer's job, not this one's.
        self.material_index = None
        #: The texture this mesh's material names, on Generation 0.
        #: `''` until the spool chain has been consulted.
        self.material_name = ""
        self.block = None
        #: `model.gxworld.Draw` on GameCube, whose geometry is the unit's.
        self.gx = None
        self.undecoded_reason = None
        #: Bytes this record was given by `mpObjects[]`, when the unit says.
        self.record_span = None

    @property
    def pipeline_name(self):
        """The pipeline this record names, or `""` when it names none.

        **An unrecognised id is not given a name** — the standing rule, and
        `"pipeline%d" % self.pipeline` was breaking it here on 64% of every
        world's records. `mePipelineID` is not serialized in a `.psw` (claim
        `psw.pipeline_unset`), so those numbers are uninitialized memory and
        `pipeline3212836864` is a number wearing a name.
        """
        if self.gx is not None:
            return ""                   # a GameCube record has no such field
        if self.pipeline is None:
            return "(record not read)"
        return PIPELINES.get(self.pipeline, "")

    @property
    def height(self):
        return self.prism[0][3] if self.prism else 0.0

    def vertex_count(self):
        if self.gx is not None:
            return self.gx.vertices or 0
        return ps2mesh.vertex_count(self.block) if self.block else 0

    def label(self):
        """`unit10/mesh1` — the mesh's position in the file, and nothing else.

        This is the name that reaches every OBJ `o` line, so anything appended
        to it is published. It used to append `pipeline_name`, which put
        `pipeline526088` into exported geometry.
        """
        return "unit%d/mesh%d" % (self.unit, self.index)


#: The five corona types, **named by the executable rather than by us**.
#: `CCoronaManager::Setup` (Aug 5 `0x002053A0`) loops `slti $s0, 5` over
#: `B2CoronaTypeParamsTag maCoronaTypeParams[5]` at `0x002B9E10`, stride 12,
#: and hands `mpcTextureName` (+8) to `RwTexDictionaryFindNamedTexture`. Read
#: out of that table:
#:
#:     idx  static  dynamic  mpcTextureName
#:       0     496      124  coronaspotglow
#:       1     248      124  coronareflected
#:       2     248        0  coronaglow
#:       3     248        0  coronastar
#:       4       0       62  coronaheadlight
#:
#: **This is why a unit carries four arrays against a five-valued enum**:
#: type 4's *static* budget is 0, so a world file can never hold one --
#: headlights are attached to cars at run time by
#: `AddRaceCarCoronas`/`AddTrafficVehicleCoronas`. Nothing here is inferred
#: from the array length.
CORONA_TYPES = ("coronaspotglow", "coronareflected", "coronaglow",
                "coronastar", "coronaheadlight")

#: `B2CoronaTag`, 48 bytes, from the Aug 5 DWARF — **78 copies, one distinct
#: layout**, so this is a declaration and not a reconstruction.
#:
#:     +0   mPos              RwV3d (3 x float; +12 is the next member,
#:                                   so it is 12 bytes here and not 16)
#:     +12  mrViewDistance    float
#:     +16  mrSizeX           float
#:     +20  u1                class @class   <-- see below
#:     +24  mrFlashFrequency  float
#:     +28  mrFlashPhase      float
#:     +32  mrRed             float
#:     +36  mrGreen           float
#:     +40  mrBlue            float
#:     +44  mnFlashType       unsigned int
#:
#: **`u1` is an anonymous union, and that is the answer rather than the
#: obstacle.** `class @class` is how this DWARF renders an anonymous aggregate
#: -- the same rendering it gives `CMenuCarouselEntry.uData`, `RwaUniqueID.uuid`
#: and `RwaParamTypeHandle.u` — and `u1` is Criterion's own member name, not a
#: placeholder this project invented. **A union has no single meaning by
#: construction**, so looking for one name for these four bytes was looking for
#: something the declaration says is not there. What can be established is its
#: *domain*, and that is what `CORONA_U1_ATTESTED` holds.
#:
#: Two readings are **refuted**, and they are recorded so nobody re-derives
#: them from the fact that `mrSizeX` sits four bytes below:
#:
#: *Correction, 2026-11-12; the two refutations below are kept as written.*
#: The same DWARF **does** name the union's arms: the store holds 78 anonymous
#: 4-byte classes, one per `B2CoronaTag` copy, each declaring exactly
#: `mrSizeY` (float, +0) and `mrZShift` (float, +0), so `u1` is
#: `union { float mrSizeY; float mrZShift; }` (decoded for the members;
#: **inferred** for the link to `u1`, because the store keeps `class @class`
#: and no type reference — the argument is the equal count, the equal size,
#: and that no other aggregate declares either name except
#: `B2CoronaDescriptionTag.mrZShift`). So "not `mrSizeY`" below is too
#: strong: the measurement shows the word is *not equal to `mrSizeX`*, which a
#: Y size, or a Z shift sharing its storage, need not be. Which arm a given
#: corona type uses is unmeasured.
#:
#: * *`mrSizeY`* — it equals `mrSizeX` on **36 of 167,148** tags.
#: * *derived from position* — it equals `mPos.y` on **0 of 14,120**
#:   `coronareflected` tags, with no dominant ratio or difference.
#:
#: What replaced "carried verbatim" is a measurement: across **74,306 tags in
#: five PS2 builds every value is a finite float**, and the population is
#: conditioned on corona type — a seven-value palette on `coronaspotglow`, a
#: three-value one on `coronastar`, and a continuous 1.56..12.05 on
#: `coronareflected`. That is enough to write the field and to say when a
#: written value is unlike anything Criterion shipped, which is what a bounded
#: unknown means; it is not enough to give the union a name, and this does not.
#: `CoronaTag.u1` stays `bytes` on the *read* side so a caller who wants the
#: raw union still has it.
#: `(offset, struct format)` per writable member of a `B2CoronaTag`, and the
#: **only** statement of where a corona field lives. `corona_tags` unpacks
#: through these offsets and `codecs.pswwrite.apply_corona` splices through
#: them, so the writer cannot drift from the reader that validated it — the
#: same rule `codecs.bgd.RECORD_SCHEMA` and `codecs.sgd.RECORD_SCHEMA` state,
#: and the reason neither accepts an offset from a caller.
#:
#: **`mnFlashType` (+44) is deliberately absent.** A member with no row here
#: cannot be written by name, which is how an uninterpreted field stays
#: uninterpreted rather than becoming a hole somebody pokes a float through --
#: and the absence is the *mechanism*, not a convention that a second table has
#: to remember. An earlier revision listed `flash_type` here while
#: `pswwrite.CORONA_REFUSALS` and `trackedit.PROJECTION` both refused it, so the
#: two registers contradicted each other and the writer would have taken the
#: edit; `test_coronas` caught it on its first run.
#:
#: **`u1` (+20) was absent for the same reason and no longer is**, because the
#: reason stopped applying: its domain is measured per corona type over 74,306
#: tags, so a write can be checked against something. That is the bar for
#: adding a row here — a measurement a writer can be held to — and not
#: whether the field has a name.
#:
#: Both rows return the moment somebody measures what the values mean. Neither
#: needs an encoder written first: they are four bytes in a known slot that
#: invalidate nothing, which is an interpretation gap and not a writer gap.
#: What `u1` actually holds, per corona type, over **74,306 tags** in five PS2
#: builds. A union has no single meaning by declaration, so this is not a name
#: for the field — it is its measured domain, which is what a writer can be
#: held to instead.
#:
#: **Every one of the 74,306 values is a finite float**, and that is the reason
#: `u1` is writable as one: read as `u32` the same bytes are arbitrary large
#: integers on 70,722 of them. So the arm shipped content uses is the float
#: arm, whatever else the union declares.
#:
#: `None` means the type's population is continuous rather than a palette and
#: no set membership can be checked — only the range.
CORONA_U1_ATTESTED = {
    0: (0.0, 0.4, 0.5, 1.0, 1.5, 3.0, 5.0),      # coronaspotglow, 32,734 tags
    1: None,                                      # coronareflected, 106 values
    3: (0.5, 1.0, 2.0),                           # coronastar, 30,022 tags
}
#: `(low, high)` per type, over the same census. Types 2 and 4 never appear in
#: a world tag at all, so they have neither a palette nor a range.
CORONA_U1_RANGE = {0: (0.0, 5.0), 1: (1.56483, 12.0517), 3: (0.5, 2.0)}

#: `mnFlashType`'s domain, measured over the same 74,306 tags: **exactly
#: {0, 1, 2, 3, 4}, with no value outside it anywhere in five PS2 builds.**
#:
#: No enumeration is declared for it in any build's DWARF, so this is a domain
#: and not a set of names — what each value *does* is unmeasured, and a caller
#: picks one by copying a corona whose behavior they want. But the domain is
#: closed and integral, which is a stronger statement than `u1`'s float range:
#: a value outside it is **refused** rather than noted, because writing 7 into
#: a field whose every shipped value is 0..4 is writing something the engine
#: has never been given.
#:
#: The per-type populations are recorded because they are uneven and that is
#: itself a finding: `coronastar` is 0 on all 30,022 of its tags.
CORONA_FLASH_TYPES = (0, 1, 2, 3, 4)
CORONA_FLASH_BY_TYPE = {
    0: (0, 1, 2, 3, 4),      # coronaspotglow, 32,734 tags
    1: (0, 1, 2, 4),         # coronareflected, 11,550 tags — never 3
    3: (0,),                 # coronastar, 30,022 tags — always 0
}

CORONA_SCHEMA = {
    "position": (0, "3f"),
    "view_distance": (12, "f"),
    "size_x": (16, "f"),
    #: The union's float arm. Bounded rather than named: see
    #: `CORONA_U1_ATTESTED`. A value outside the type's attested population is
    #: **noted, not refused**, for the reason `pssauthor` gives about fade
    #: pairs — these are floats something compares, not an enumeration.
    "u1": (20, "f"),
    "flash_frequency": (24, "f"),
    "flash_phase": (28, "f"),
    "colour": (32, "3f"),
    #: `mnFlashType`. Bounded by `CORONA_FLASH_TYPES`, which is closed and
    #: integral, so an out-of-domain value is refused — see there.
    "flash_type": (44, "I"),
}


class CoronaTag(object):
    """One `B2CoronaTag`: a light bloom the world places.

    A *placement*, not geometry — there is no mesh anywhere behind this
    record. The engine draws a camera-facing sprite of `CORONA_TYPES[type]`
    at `pos`, so anything that represents one should represent a point.
    """

    __slots__ = ("unit", "type", "index", "offset", "pos", "view_distance",
                 "size_x", "u1", "flash_frequency", "flash_phase",
                 "red", "green", "blue", "flash_type")

    def __init__(self, unit, type_index, index, offset):
        self.unit = unit
        #: The `EInGameCoronaType` this tag was reached through. **Proven, not
        #: assumed**: `0x00247280`'s caller loops `k` over 0..3 and passes it
        #: as `AddWorldCoronas`' second argument (`daddu $a1, $s2, $zero`)
        #: beside `mnNumCoronas[k]` and `mpCoronas[k]`.
        self.type = type_index
        self.index = index
        #: Absolute file offset. The identity a return path splices at.
        self.offset = offset
        self.pos = (0.0, 0.0, 0.0)
        self.view_distance = 0.0
        self.size_x = 0.0
        self.u1 = b"\0\0\0\0"
        self.flash_frequency = 0.0
        self.flash_phase = 0.0
        #: **0..128, not 0..255** — the PS2 GS convention where 128 is 1.0.
        #: Measured min 3.01 / max 128.00 over 167,148 tags; no tag exceeds
        #: 128 on any channel, so a consumer must not assume a byte scale.
        self.red = self.green = self.blue = 0.0
        self.flash_type = 0

    @property
    def type_name(self):
        """`coronastar` — the engine's own name for this array."""
        if 0 <= self.type < len(CORONA_TYPES):
            return CORONA_TYPES[self.type]
        return ""

    def label(self):
        return "unit%d/corona/%s/%d" % (self.unit, self.type_name or
                                        ("type%d" % self.type), self.index)


class StreamUnit(object):
    """One `PSWStreamedUnit`: a paged slice of the world."""

    __slots__ = ("index", "offset", "size", "bbox", "collision",
                 "collision_tree", "loaded_state", "hull_id", "num_meshes",
                 "meshes", "instanced", "lit_instanced", "corona_counts",
                 "coronas", "record_span", "num_visible_units",
                 "num_bloom_materials", "material_indices",
                 "wet_road_offset", "pvs_rows", "post_material_indices",
                 "post_pvs_rows", "pointer_base",
                 "texture_pointers", "repeat_of", "gx")

    def __init__(self, index, offset, size, pointer_base=0):
        self.index = index
        self.offset = offset
        self.size = size
        #: **The address this unit's bytes will occupy at run time**, and the
        #: only thing that separates Generation 0's pointers from Generation
        #: 1's. Burnout 2 stores unit-relative offsets and `FixUpStreamUnit`
        #: adds the slot base, so this is 0 and `rel()` is the identity.
        #: Burnout 1 stores the final EE address because `CSpoolBuffer` reads
        #: each chunk to a fixed destination and fixes nothing up; this is that
        #: destination. One subtraction is the whole of the difference.
        self.pointer_base = pointer_base
        #: `StreamPVS.pTextureList` — Generation 0 only. Where Burnout 2 holds
        #: `manMatIndices`, indices into the sibling `.pss`, Burnout 1 holds
        #: pointers straight to `RwTexture`s in its own texture buffer.
        self.texture_pointers = ()
        self.bbox = []
        self.collision = {}
        self.collision_tree = 0
        self.loaded_state = 0
        self.hull_id = 0
        self.num_meshes = 0
        self.meshes = []
        self.instanced = 0
        self.lit_instanced = 0
        self.corona_counts = ()
        self.coronas = ()
        #: Smallest gap between this unit's `mpObjects[]` entries: how much
        #: room each render record actually has. None when the unit has fewer
        #: than two records and states nothing.
        self.record_span = None
        #: `PSWStreamPVS.mnNumVisibleUnits` — how many units this one can see.
        self.num_visible_units = 0
        #: `PSWStreamPVS.mnNumBloom2Materials`.
        self.num_bloom_materials = 0
        #: **`PSWStreamPVS.manMatIndices` — the unit's material set.**
        #:
        #: The only statement a `.psw` makes about its own surfaces' appearance,
        #: and the SDK discarded it until 2026-08-02. Each entry indexes the
        #: sibling `.pss`'s `PSSStaticWorld.mpMaterials`, and a `PSSMaterial`
        #: carries `mpTexture` — so this is the first link of the only
        #: material-to-texture chain a streamed world has.
        #:
        #: It is indexed by **material slot**, and the slot is what carries the
        #: per-mesh assignment — see `PVSMESH_SIZE` and `mesh_materials`.
        self.material_indices = ()
        #: Declared post-specular slots after mnNumMaterials. Kept separate
        #: so the main-pass count and editing contracts retain their meaning.
        self.post_material_indices = ()
        self.post_pvs_rows = ()
        #: `PSWStreamPVS.mcWetRoadOffset` — the slot at which `RenderWorld`'s
        #: second pass begins. Pass 0 draws slots `[0, wet_road_offset)` plus
        #: the opaque backdrops; pass 1 draws `[wet_road_offset,
        #: mnNumMaterials)`. So it is a boundary within one material list, not
        #: a second list.
        self.wet_road_offset = 0
        #: `[(unit_offset, {slot: mesh index})]`, one row per visible unit, in
        #: `maPVSlist` order. Row `i` describes the unit at
        #: `(this unit + unit_offset) % len(units)`, **not this one** — and
        #: `mesh index` indexes *that* unit's `mpObjects`.
        self.pvs_rows = ()
        #: Index of the first unit holding this same place, or None when this
        #: unit *is* the first. Set by `StreamedWorld._mark_repeats`; see there
        #: for why a `.psw` contains the same unit three or four times.
        self.repeat_of = None
        #: `model.gxworld.Geometry` on GameCube, or None.
        self.gx = None

    def rel(self, pointer):
        """One of this unit's stored pointers, as an offset from its own start.

        The single place the two generations' pointer conventions meet. Zero in
        means zero out — a null pointer is not an offset of `-pointer_base`.
        """
        return (pointer - self.pointer_base) if pointer else 0

    @property
    def base_y(self):
        return self.bbox[0][1] if self.bbox else 0.0

    @property
    def height(self):
        """How far the prism rises above its base plane.

        The four corners carry one `w` each and exactly one of them is non-zero
        -- measured over all 1,595 units in the 30 PS2 and 30 GameCube worlds,
        with no exceptions — so the height is that value wherever it sits. The
        slot is **not** the same on both platforms: PS2 puts it in corner 0 and
        GameCube in corner 1, on 1,595 units each, so `bbox[0][3]` reads zero on
        every GameCube unit and would draw the whole track flat. Taking the
        non-zero one needs no platform test and cannot be wrong in either.
        """
        return max((abs(c[3]) for c in self.bbox), default=0.0)

    def hull(self):
        """Corner prism of `mBBox`, separate from its stored runtime planes.

        Retail `TestPosition` reads the four equations after these corners.
        A writer must widen both; `tools.trackhull` validates the pair.
        """
        return bounds.Prism(self.bbox) if len(self.bbox) == 4 else None

    def vertex_count(self):
        return sum(m.vertex_count() for m in self.meshes)

    def collision_sector(self, world):
        """This unit's collision as a `model.collision.CollisionSector`.

        Returns None when the unit declares no sector, and **raises nothing on
        a malformed one** — a world with one bad sector should still open, and
        `model.collision.verify` is where a caller asks whether it is sound.

        The decode lives in `model.collision` rather than here because a
        collision sector is a semantic object with two serializations, and this
        codec owns only the pointers that find it.
        """
        if not self.collision_tree or not self.collision:
            return None
        from ..model import collision as collision_mod
        try:
            return collision_mod.read_sector(
                world.blob, world.endian, self.offset, self.size,
                self.collision, self.collision_tree, self.index,
                pointer_base=self.pointer_base)
        except collision_mod.CollisionError:
            return None

    def label(self):
        return "unit %d (hull %d)" % (self.index, self.hull_id)


class StreamedWorld(object):
    """A parsed `.psw` / `.p2w`. Keeps the source bytes; editing is re-encoding."""

    def __init__(self, blob, endian="<", platform="ps2", two_player=False,
                 layout=LAYOUT_RETAIL, record=RECORD_PRISM):
        self.blob = blob
        self.endian = endian
        self.platform = platform
        self.two_player = two_player
        #: Which `PSWStreamedUnit` and `GsPS2RenderObjectPSW` this file wrote.
        #: Read from the file, never from `ctx.platform` or a build name.
        self.layout = layout
        self.record = record
        #: Where `PSWStreamPVS` actually begins, measured (`_pvs_offset`).
        #: `layout.pvs` on PS2 and Xbox; four bytes later on GameCube.
        self.pvs_offset = layout.pvs
        self.units = []
        self.consumed = 0
        #: `{"instances": n, "lit_instances": n}` from the sibling `.pss`, or
        #: None. **`.psw`'s one cross-file dependency.** The instance arrays
        #: are `PSSInstanceInfo[n]` and this file never states `n`; the sibling
        #: static world does, and it agreed on 522 of 522 unit arrays. `spans()`
        #: claims those arrays only when a caller has supplied this, because a
        #: walk that guesses the length is measurably unsound.
        self.instance_counts = None
        #: `rwPip2GeometryOffset` once solved — a build constant, so it is
        #: solved on the first unit and reused. `None` until then.
        self.instance_offset = None
        #: Generation 0 only. `[Chunk]` from `bin.spoolchain` — the whole
        #: file, units *and* textures. The texture arena is streamed by the
        #: same chain and nothing consumed it until 2026-08-05.
        self.chunks = []
        #: `{texture name: preview.ImageTrack}` for the world's own rasters.
        self.world_textures = collections.OrderedDict()

    @property
    def scenery_is_clumps(self):
        """Whether the game draws this file's sky, water, and chevrons as
        RenderWare clumps, blended by their picture's alpha
        (`codecs.b1blend.scenery_alpha`)."""
        return getattr(self.layout, "generation", None) == BURNOUT1_GEN

    @property
    def colour_carries_adc(self):
        """Whether this world's kick suppression rides in the color array.

        **One owner for a fact two subsystems decode against.** `ps2mesh`
        takes it as a parameter and `model.worldedit` has to pass the *same*
        value the scene was built with, or the two disagree about how many
        triangles a mesh has and every index into that triangle list is wrong.
        Stating it here — beside the layout the file itself declares — is
        what stops the encoder re-deriving it and drifting.

        Burnout 2's DWARF declares five `_PW2InstanceCode*` functions and
        Burnout 1's declares none, so Generation 0 carries stock RenderWare's
        convention and Generation 1 carries Criterion's. **Asked of the
        generation the file declares about itself, never of a title.**
        """
        return self.layout.generation != BURNOUT1_GEN

    # ---- the streaming ring ------------------------------------------------
    def _mark_repeats(self):
        """Tag every unit that re-streams a place an earlier unit already holds.

        **A `.psw` is a recording of the streaming sequence, not a set of
        distinct places.** A Generation 0 world writes each unit into the file
        three or four times so the DVD head never has to seek backward across
        a lap boundary: `EU2` holds **166 units over 48 places**, `EUM` 322 over
        100, `USAM` 520 over 166, and every world has exactly **one** stride --
        its lap length in units.

        Until 2026-08-05 the scene drew all of them, so every Burnout 1 track
        was exported roughly three and a half times on top of itself.

        The copies are **byte-different and content-identical**: each is
        relocated for the ring slot it will occupy, which is why a byte hash
        finds 166 distinct images and `(hull, mesh count, size)` finds 48. Two
        independent keys agree — the decoded vertex arrays hash the same way --
        and a third check corroborates the temporal texture rule for free:
        across **656 copy-pairs on three worlds, every copy resolves the same
        texture names**, though each resolves through a different point in the
        ring.

        **Measured, not branched.** The same test finds **0 repeats in 4,785
        Burnout 2 units across 90 worlds and three platforms**, so this is a
        property of the data and never a question about which title wrote it.
        """
        seen = {}
        for unit in self.units:
            # **A unit with no hull has no place, so it can never be judged a
            # repeat of one.** Without this, every bbox-less unit on a platform
            # whose hull the SDK cannot read would collide on `((), meshes,
            # size)` and silently delete real geometry — a decode limitation
            # turning into data loss, which is the worst direction for one.
            if not unit.bbox:
                continue
            key = (tuple(tuple(v) for v in unit.bbox), unit.num_meshes,
                   unit.size)
            first = seen.get(key)
            if first is None:
                seen[key] = unit.index
            else:
                unit.repeat_of = first

    def places(self):
        """Each distinct streamed place, once — the world as authored."""
        return [u for u in self.units if u.repeat_of is None]

    def backdrops_of(self, unit):
        """`{role: (piece, ...)}`: the far scenery the game draws from one unit.

        A track holds more far scenery than is ever drawn at once, and much of
        it is a plain copy of a part of the track that is not loaded there. A
        unit names the pieces it shows and -1 for none, in the block its
        visibility list opens: four opaque and four transparent backdrops in
        Generation 1 (`CStaticWorld::RenderOpaqueBackdrops`), three pieces of
        the sky stream in Generation 0 (`CSky::RenderBeforeWorld`, which reads
        them at unit +708 in the 2001-09-12 prototype). GameCube Generation 0
        packs the three into 16 bits each. The three consoles say the same on
        48 of 48 places of EU2 and 78 of 78 units of APTL.
        """
        base = unit.offset + self.pvs_offset
        if self.layout.generation == BURNOUT1_GEN:
            form, start = ("3h", 10) if self.platform == "gc" else ("3i", 4)
            fields = (("sky_s", form, start),)
        else:
            fields = (("backdrop", "4b", 4),
                      ("backdrop_alpha", "4b", OFF_PVS_BACKDROPS))
        out = {}
        for role, form, start in fields:
            if base + start + struct.calcsize(form) > len(self.blob):
                return {}
            named = struct.unpack_from(self.endian + form, self.blob, base + start)
            out[role] = tuple(i for i in named if i >= 0)
        return out

    @property
    def lap_units(self):
        """Units per lap, or None where the file is not a ring.

        The stride between a place's copies. `None` on Generation 1, whose
        worlds hold each unit once.
        """
        strides = {u.index - u.repeat_of for u in self.units
                   if u.repeat_of is not None}
        return min(strides) if strides else None

    def collision_sectors(self):
        """Every unit's collision sector, in unit order. Skips units with none.

        **This is the world's collision surface**, and until 2026-08-04 the SDK
        could not produce it — not because the records were unknown but because
        `RpCollBSPTree.leafNodes` reads 0 in every tree and that was taken for a
        missing array. RenderWare 3.1's own `_rpCollBSPTreeInit` says the field
        is derived rather than stored; see `model.collision`.

        **One sector per place.** A Generation 0 file re-streams each unit
        three or four times (`_mark_repeats`), so walking `units` counted the
        same collision hull that many times over — `EU2` reported 163 sectors
        and 133,262 polygons for a track that has 48 and ~38,000. Generation 1
        is unaffected: 0 of its 4,785 units repeat.
        """
        out = []
        for unit in self.places():
            sector = unit.collision_sector(self)
            if sector is not None:
                out.append(sector)
        return out

    @property
    def declares_coronas(self):
        """Whether this world's layout has the four counted corona arrays.

        **A separate question from whether it places any.** A Generation 1
        world that places none is a track with no street lamps; a Generation 0
        world has no such array at all, and a consumer must be able to tell
        those apart — otherwise an empty list claims a subsystem that cannot
        exist here would round-trip if it did.
        """
        return self.layout.generation == BURNOUT2_GEN

    def corona_tags(self):
        """Every `B2CoronaTag` this world places, in file order.

        Decoded on demand rather than at parse time: `parse` already reads
        both halves of the declaration (`corona_counts`, `coronas`), and a
        corpus sweep of 167,148 tags does not belong in every `.psw` open.

        **Walks `places()`, not `units`.** A Generation 0 world writes each
        unit three or four times so the DVD head never seeks backward, and
        walking the ring would report a track's coronas three and a half times
        over — the same defect that once had `EU2.PSW` reporting 355,531
        triangles for a track with 103,183. Generation 1 holds each unit once
        and is unaffected.

        **Generation 0 is declined on the declared layout, deliberately, and
        the refusal is not currently load-bearing.** Burnout 1 carries one
        12-byte `CoronaData` (`{positions, colours, numCoronas}`) where
        Burnout 2 carries four counted arrays, and `_read_burnout1_unit` is a
        separate reader that never fills `corona_counts` or `coronas` — so
        this would return `[]` there with no test at all. It is stated anyway
        because that emptiness is a property of *another function's* structure
        rather than of this one's contract: the moment anything fills those
        two fields on a Generation 0 unit, an unguarded walk here reads
        `padData` through the wrong layout and produces records that look
        exactly like real ones. `spans()` declines from the same test
        (`range(4 if ... else 0)`), and a decoder must not be more permissive
        than the ledger that accounts for the same bytes.
        """
        if self.layout.generation != BURNOUT2_GEN:
            return []
        blob, e = self.blob, self.endian
        out = []
        for unit in self.places():
            counts = getattr(unit, "corona_counts", None) or ()
            ptrs = getattr(unit, "coronas", None) or ()
            for kind, (n, ptr) in enumerate(zip(counts, ptrs)):
                # A zero count with a non-null pointer is a stale end-marker,
                # the same shape `.pss` shows on `sound_objects`, and the
                # engine skips it too (`blez $a3` at 0x00247254).
                if n <= 0 or not ptr:
                    continue
                base = unit.offset + ptr
                if base < 0 or base + n * CORONA_TAG_SIZE > len(blob):
                    continue
                for i in range(n):
                    off = base + i * CORONA_TAG_SIZE
                    tag = CoronaTag(unit.index, kind, i, off)
                    try:
                        (x, y, z, tag.view_distance, tag.size_x) = \
                            struct.unpack_from(e + "5f", blob, off)
                        tag.u1 = blob[off + 20:off + 24]
                        (tag.flash_frequency, tag.flash_phase, tag.red,
                         tag.green, tag.blue, tag.flash_type) = \
                            struct.unpack_from(e + "5fI", blob, off + 24)
                    except struct.error:
                        continue
                    tag.pos = (x, y, z)
                    out.append(tag)
        return out

    def solve_material_indices(self):
        """Give every mesh its `PSSMaterial` index. Returns how many got one.

        **This is what states which mesh draws with which texture**, and the
        project had it recorded as unanswerable (`OPEN_QUESTIONS` Q12). The
        field was in the record the whole time, under a placeholder name.

        `GsPS2RenderObjectPSW.mpNiceUsefulPointer` is a *pointer*, and
        `CStreamedWorld::FixUpStreamUnit` relocates it by the slot base along
        with `mpRenderData` — so what the file stores is
        `material_address - slot_base`. Undo that and the pointers collapse:

          * The engine loads unit `k` into slot `k % 18` of an 18-slot ring
            (`CStreamedWorld::Setup` clears 18 slots, and 18 x 262144 is
            `sizeof(PSWStreamedWorldStructure)` exactly).
          * Adding `(k % 18) * 237,568` back makes APTL's 2,244 pointers
            resolve to **109 distinct targets**, every one 64-byte aligned,
            inside a 9,216-byte window.
          * `sizeof(PSSMaterial)` is **64** in the Aug 5 DWARF, and the
            sibling `.pss` holds 149 of them.

        **The oracle is a field this never reads.** A unit separately names its
        own material set in `PSWStreamPVS.manMatIndices`, and the index derived
        here lands inside that set on **2,226 of 2,244 meshes (99.2%)**. Two
        independent fields, one answer. Shifting the index base by one in
        either direction drops the agreement to about 1,960, so the origin is
        determined rather than fitted.

        The stride is not assumed either: swept at 1 KB steps, 237,568 gives
        342 distinct targets and the next best gives 1,200.
        """
        ring = SLOT_COUNT[bool(self.two_player)]
        pointers = []
        for unit in self.units:
            slot = (unit.index % ring) * SLOT_STRIDE
            for mesh in unit.meshes:
                if mesh.nice_pointer:
                    pointers.append((mesh, _signed32(mesh.nice_pointer) + slot))
        if not pointers:
            return 0
        # **The origin is solved, not assumed.** The lowest address any mesh
        # references is material 0 only when some mesh actually uses material
        # 0, and on 4 of the 30 PS2 tracks none does — so taking the minimum
        # shifted every index by two and dropped agreement from 99.85% to
        # 51.92% corpus-wide. `manMatIndices` is in *this* file, so the shift
        # can be solved here rather than by reaching into the `.pss`: pick the
        # one that puts each mesh's material inside its own unit's declared
        # set. One integer against tens of thousands of constraints.
        low = min(rel for _mesh, rel in pointers)
        wanted = {}
        for unit in self.units:
            got = set(unit.material_indices or ())
            if got:
                for mesh in unit.meshes:
                    wanted[id(mesh)] = got
        shift = 0
        if wanted:
            scored = []
            for candidate in range(0, MAX_MATERIAL_SHIFT + 1):
                hit = sum(1 for mesh, rel in pointers
                          if id(mesh) in wanted
                          and ((rel - low) // PSS_MATERIAL_SIZE + candidate)
                          in wanted[id(mesh)])
                scored.append((hit, -candidate))
            shift = -max(scored)[1]
        solved = 0
        for mesh, rel in pointers:
            offset = rel - low
            if offset < 0 or offset % PSS_MATERIAL_SIZE:
                continue
            mesh.material_index = offset // PSS_MATERIAL_SIZE + shift
            solved += 1
        return solved

    def material_agreement(self):
        """`(agreeing, total)` — meshes whose material is in their unit's set.

        The self-check for `solve_material_indices`, kept as a method because
        the validator and the corpus tests both want it and neither should
        re-derive it.
        """
        agree = total = 0
        for unit in self.units:
            want = set(unit.material_indices or ())
            if not want:
                continue
            for mesh in unit.meshes:
                if mesh.material_index is None:
                    continue
                total += 1
                agree += mesh.material_index in want
        return agree, total

    def meshes(self):
        for unit in self.units:
            for m in unit.meshes:
                yield m

    def decoded_meshes(self):
        """Meshes with geometry, in **either** serialization.

        A recorded DMA chain and an indexed vertex/index pair are two ways of
        writing the same object, so the caller that wants "the geometry" must
        not have to know which the file used.
        """
        return [m for m in self.meshes()
                if m.block is not None or m.index_count or m.gx is not None]

    def vertex_count(self):
        return sum(u.vertex_count() for u in self.units)

    def material_indices(self):
        """Every `.pss` material index this world's units name, sorted.

        The world's whole appearance vocabulary, and the join key to the
        sibling `.pss`. Deduplicated across units on purpose: a material used
        by forty units is one material, and a count of *uses* would be
        mistaken for a count of materials by every consumer that reads it.
        """
        out = set()
        for unit in self.units:
            out.update(unit.material_indices)
            out.update(unit.post_material_indices)
        return sorted(out)

    def mesh_materials(self):
        """`{(unit index, mesh index): material index}` — the Q12 answer.

        Resolves `maPVSlist` the way `CStreamedWorld::RenderWorld` does: row
        `i` of unit `u`'s PVS describes the unit at `(u + mnUnitOffset) %
        len(units)`, and `macMeshIndex[slot]` selects that unit's mesh for the
        material `manMatIndices[slot]`.

        **Only a unit's own row is used** (`mnUnitOffset == 0`). Every unit
        carries exactly one, on 1,595 of 1,595 PS2 retail units, and it is the
        one whose material list is the same unit's — a neighbor's row pairs
        that neighbor's meshes with *this* unit's material slots, which is
        correct at runtime (the camera's unit owns the PVS) and would be a
        cross-wired claim if recorded as a property of the file. Where rows
        disagree about a mesh, the self row is the one this returns.

        A mesh absent from *both* routes below is absent from the result rather
        than given a default, because inventing a material for it would be
        exactly the fabrication that `mePipelineID`-as-a-material already cost
        this project.

        **Two independent routes, and they agree exactly.** The PVS table above
        is the engine's own — it is how `RenderWorld` selects a material. The
        second is `solve_material_indices`, which relocates each record's
        `mpNiceUsefulPointer` through the slot ring and lands on a
        `PSSMaterial`. They share no field, no constant and no arithmetic, and
        over all 60 PS2 world files they name the same material for **85,198 of
        85,198** meshes with **zero** disagreements.

        The post-specular draw uses the next mnNumBloom2Materials slots,
        starting at mnNumMaterials (retail 0x256450, shared draw 0x257880).
        These are separately decoded, not inferred from mesh pointers. On all
        60 held NTSC-U PSW/P2W worlds they name the previously omitted plane
        windows/neon meshes, with no main-pass overlap or pointer disagreement.
        Native bloom/lighting is a separate presentation capability.
        """
        return {key: material for key, (material, _phase) in self.mesh_draw_assignments().items()}

    def mesh_draw_assignments(self):
        """Self-PVS material and native phase, without a texture-name join.

        Phase0 is the main draw; phase2 is the separately measured post-specular
        draw. A neighbor's PVS remains a visibility context, not mesh ownership.
        """
        out = {}
        n = len(self.units)
        for unit in self.units:
            for phase, mats, rows in ((0, unit.material_indices, unit.pvs_rows),
                    (2, unit.post_material_indices, unit.post_pvs_rows)):
                for delta, row in rows:
                    if (delta % n) if n else delta:
                        continue
                    for slot, mesh in row.items():
                        if 0 <= slot < len(mats):
                            out[(unit.index, mesh)] = (mats[slot], phase)
        return out


    def bind_material_properties(self, properties):
        """Give every indexed (Xbox) mesh the element its material draws with.

        `properties` is the sibling `.pss`'s `mxProperties`, positional by
        material index (`[m.properties for m in pss.materials]`). Each indexed
        mesh takes the material `mesh_materials()` names -- the same
        `maPVSlist` route the retail streamed-world draw walks -- and
        `xboxmesh.world_layout_for` turns that material into a `LAYOUTS` key
        by the executable's own mask chain.

        **Nothing is guessed.** A mesh no PVS slot names, a slot past the
        material table, or a material no pipeline accepts keeps `layout` None
        and states why in `layout_refusal`; `scene()` then leaves it out.
        Returns `{layout or None: mesh count}`.
        """
        from collections import Counter
        assigned = self.mesh_materials()
        got = Counter()
        for mesh in self.meshes():
            if mesh.block is not None or not mesh.index_count \
                    or not mesh.vertex_buffer:
                continue                # not the indexed (Xbox) form
            slot = assigned.get((mesh.unit, mesh.index))
            mesh.layout = mesh.layout_refusal = None
            mesh.stride = 0
            if slot is None:
                mesh.layout_refusal = ("no maPVSlist slot names this mesh, so "
                                       "no material selects its element")
            elif not 0 <= slot < len(properties):
                mesh.layout_refusal = ("material %d is past the %d-entry "
                                       "material table" % (slot, len(properties)))
            else:
                layout = xboxmesh.world_layout_for(properties[slot])
                if layout is None:
                    mesh.layout_refusal = (
                        "material %d (mxProperties 0x%08X) selects no world "
                        "pipeline; the retail draw loop skips it"
                        % (slot, properties[slot] & 0xFFFFFFFF))
                else:
                    spec = xboxmesh.LAYOUTS[layout]
                    count = max(xboxmesh.indices(self.blob, mesh.index_buffer,
                                                 mesh.index_count) or [0]) + 1
                    if mesh.vertex_buffer + count * spec["stride"] > len(self.blob):
                        mesh.layout_refusal = (
                            "%s needs %d bytes past the end of the file"
                            % (layout, count * spec["stride"]))
                    else:
                        mesh.layout = layout
                        mesh.stride = spec["stride"]
            got[mesh.layout] += 1
        return dict(got)

    def pvs_coverage(self):
        """Rows that name fewer meshes than the unit they point at holds.

        `[(viewer, offset, named, target, target_meshes)]`, empty when the
        world satisfies the rule.

        **A visible unit contributes all of its meshes or it is not listed.**
        `RenderWorld` walks `maPVSlist` and draws, for each of the viewer's
        material slots, the mesh that row names in the unit the row points at
        -- so a listed unit whose row names nothing is a unit that is resident,
        fixed up, and never drawn.

        The rule is measured rather than assumed: across the 30 retail PS2
        NTSC-U worlds the named-mesh count equals `mnNumMeshes` of
        `(viewer + offset) % n` on **19,234 of 19,234 rows**, and not one row
        is empty. It is not a plausibility check — a writer that fills only
        the self row passes every structural check there is (the rows are
        present, the offsets sit in the window, every unit lists itself) and
        still ships a world that can only be seen from inside one unit. That
        was R5.

        **Counted over all 80 `macMeshIndex` slots, not over `pvs_rows`.**
        `_read_pvs_rows` deliberately stops at `mnNumMaterials`, which is the
        right bound for asking *which material a mesh wears* — but 832 names
        on 5 of the 30 worlds sit in a slot past that bound (`APTL`, `APTS`,
        `CSTL`, `CSTS`, `P2P1`; the same phenomenon `material_residue` reports
        from the other side). Counting the parsed row would call those 808 rows
        short when the file names every mesh, so this reads the slots.

        Counted against the *target's* mesh total, so a viewer that legally
        drops a distant row is not an offender — only a row that is listed and
        then not filled.
        """
        n = len(self.units)
        if not n:
            return []
        held = dict((u.index, u.num_meshes) for u in self.units)
        blob, e = self.blob, self.endian
        room = (OFF_PVS_NUM_MATERIALS - OFF_PVS_LIST) // PVSMESH_SIZE
        out = []
        for unit in self.units:
            base = unit.offset + self.pvs_offset
            limit = min(len(blob), unit.offset + unit.size)
            for i in range(min(max(unit.num_visible_units, 0), room)):
                rec = base + OFF_PVS_LIST + i * PVSMESH_SIZE
                if rec + PVSMESH_SIZE > limit:
                    break
                delta, = struct.unpack_from(e + "i", blob,
                                            rec + OFF_PVSMESH_UNIT)
                idx = struct.unpack_from(e + "%db" % MAX_UNIT_MATERIALS, blob,
                                         rec + OFF_PVSMESH_INDEX)
                named = sum(1 for m in idx if m != NO_MESH)
                target = (unit.index + delta) % n
                want = held.get(target, 0)
                if named < want:
                    out.append((unit.index, delta, named, target, want))
        return out

    def material_residue(self):
        """Unbound meshes and their independently inferred material pointers.

        The historical 640-mesh residue across five B2 retail PS2 builds was
        plane windows and neon. The omitted native post-specular slots are
        now decoded separately and participate in mesh_materials(). On all
        60 measured NTSC-U PSW/P2W files that closes all 128 former gaps with
        the engine's declared PVS route, not pointer inference. Unknown future
        residue still has a truthful reason rather than a fabricated binding.
        """
        bound = self.mesh_materials()
        vocabulary = set()
        for unit in self.units:
            vocabulary.update(unit.material_indices or ())
            vocabulary.update(unit.post_material_indices or ())
        out = []
        for mesh in self.meshes():
            key = (mesh.unit, mesh.index)
            if key in bound:
                continue
            material = getattr(mesh, "material_index", None)
            if material is None:
                reason = ("no PVS slot names this mesh and its record carries "
                          "no resolvable material pointer either")
            elif material in vocabulary:
                reason = ("no PVS slot names this mesh; its own "
                          "mpNiceUsefulPointer names material %d, which is "
                          "inside the world's declared vocabulary"
                          % material)
            else:
                reason = ("no PVS slot names this mesh; its own "
                          "mpNiceUsefulPointer names material %d, which is "
                          "outside the union of every unit's manMatIndices -- "
                          "a surface the streamed renderer does not select "
                          "through the PVS" % material)
            out.append((mesh.unit, mesh.index, material, reason))
        return out

    def instance_placements(self, counts):
        """Every declared placement of the sibling `.pss`'s instanced objects.

        Returns `[InstancePlacement]`. `counts` is the static world's own
        `{"instances": n, "lit_instances": m}` — **the array lengths are not
        in this file** and never have been, which is the single cross-file
        dependency a `.psw` has (verified on 522 of 522 unit arrays). A caller
        that cannot supply them gets nothing rather than a walk that stops
        when an entry stops looking plausible: that walk was tried, and the
        span ledger rejected it with **10,081 overlaps on PS2 and 55.7 million
        on Xbox**. `spans()` claims the same bytes under the same rule.

        The records themselves have been fully described since the Aug 5 DWARF
        was read — `PSSInstanceInfo` is `{mnNumLTMs, mpLTM}` — and what was
        missing was only this: turning the claim into typed placements. The two
        arrays use different 64-byte layouts, and `INSTANCE_AXES` carries the
        measurement that settles which is which.

        Repeat units are skipped. A Generation 0 `.psw` writes each place into
        the file three or four times so the DVD head never seeks backward, and
        placing from every copy would draw the same scenery three times over.
        Generation 1 has no repeats — 0 in 4,785 units across 90 worlds — so
        this costs it nothing.
        """
        out = []
        lay = self.layout
        if counts and self.indexed_records:
            return self._xbox_instance_placements(counts)
        # **Generation 1 only, and not by title.** Burnout 1's unit tag carries
        # `{count, begin, end}` triples at the offset its layout calls
        # `instanced`, not a `PSSInstanceInfo` array, and its `.pss` declares no
        # instanced objects for them to name. Reading one through the other's
        # layout is the mistake this method exists to stop making.
        if not counts or lay.generation == BURNOUT1_GEN:
            return out
        blob, e = self.blob, self.endian
        shift = self.pvs_offset - lay.pvs
        cube = e == ">"
        for kind, rel, n, axes, colours in (
                ("instance", lay.instanced + shift,
                 counts.get("instances", 0),
                 LIT_AXES if cube else INSTANCE_AXES,
                 GC_INSTANCE_COLOUR_SLOTS if cube else INSTANCE_COLOUR_SLOTS),
                ("lit_instance", lay.lit_instanced + shift,
                 counts.get("lit_instances", 0), LIT_AXES, None)):
            if n <= 0:
                continue
            for unit in self.units:
                if unit.repeat_of is not None:
                    continue
                try:
                    ptr, = struct.unpack_from(e + "I", blob, unit.offset + rel)
                except struct.error:
                    continue
                if not ptr or ptr + n * INSTANCE_INFO_SIZE > unit.size:
                    continue
                for slot in range(n):
                    num, ltm = struct.unpack_from(
                        e + "iI", blob,
                        unit.offset + ptr + slot * INSTANCE_INFO_SIZE)
                    # A zero count beside a non-null `mpLTM` is a stale
                    # pointer, not a placement — 4,470 of them in ten files.
                    if num <= 0 or not ltm:
                        continue
                    if ltm + num * MATRIX_SIZE > unit.size:
                        continue
                    for k in range(num):
                        at = unit.offset + ltm + k * MATRIX_SIZE
                        f = struct.unpack_from(e + "16f", blob, at)
                        transform = tuple(f[i] for row in axes for i in row)
                        colour = None
                        if colours is not None:
                            raw = struct.unpack_from(e + "16I", blob, at)
                            colour = tuple(raw[i] & 0xFF for i in colours)
                        out.append(InstancePlacement(kind, slot, unit.index,
                                                     k, at, transform,
                                                     colour))
        return out

    @property
    def indexed_records(self):
        """Whether this world's render records are the Xbox's indexed form."""
        return any(m.vertex_buffer for u in self.units for m in u.meshes)

    def _instance_tables(self, counts):
        """`(unit, kind, table, slots)`, the table's address unit-relative."""
        lay, shift = self.layout, self.pvs_offset - self.layout.pvs
        for kind, rel, n in (
                ("instance", lay.instanced, counts.get("instances", 0)),
                ("lit_instance", lay.lit_instanced,
                 counts.get("lit_instances", 0))):
            if n <= 0:
                continue
            for unit in self.units:
                if unit.repeat_of is not None \
                        or unit.offset + rel + shift + 4 > len(self.blob):
                    continue
                table, = struct.unpack_from(self.endian + "I", self.blob,
                                            unit.offset + rel + shift)
                yield unit, kind, table, n

    def _xbox_instance_placements(self, counts):
        """`instance_placements` for the Xbox's 12-byte `PSSInstanceInfo`
        and its stock matrices, which `codecs.pssxbox` documents."""
        from . import pssxbox
        return [InstancePlacement(kind, slot, unit.index, copy, at, transform,
                                  None if colour is None
                                  else colour + (INSTANCE_ALPHA,))
                for unit, kind, table, n in self._instance_tables(counts)
                for slot, copy, at, transform, colour in
                pssxbox.unit_placements(self.blob, unit.offset, unit.size,
                                        table, n, kind == "instance")]

    def _asdict(self):                          # for validate.roundtrip
        return {"units": len(self.units), "meshes": sum(u.num_meshes
                                                        for u in self.units),
                "vertices": self.vertex_count()}


#: The world-stream generations, measured over all 502 `.psw`/`.p2w`/`.p1w`
#: files in the corpus (2026-08-01).
#:
#: Burnout 1's world streams open with a **magic, a version, a per-track
#: identifier and a fixed load address**. Burnout 2 dropped all four. That is
#: why this codec declines every Burnout 1 file with *"not a Burnout 2 streamed
#: world"* — it is a Burnout 2 codec behaving correctly, not an unknown
#: variant, and the message was the only thing that ever said so.
#:
#: | order | magic | ver | files | extensions | build |
#: |---|---|---|---:|---|---|
#: | -- | none | -- | 416 | `.p2w` 208, `.psw` 208 | **Burnout 2**, all 3 platforms |
#: | LE | `AF22` | `0A` | 32 | `.p1w` 16, `.p2w` 16 | Burnout 1 PS2 |
#: | LE | `AF20` | `0A` | 20 | `.psw` 20 | Burnout 1 PS2 |
#: | BE | `AF22` | `0B` | 17 | `.p1w` 17 | Burnout 1 GameCube |
#: | BE | `AF20` | `0B` | 17 | `.psw` 17 | Burnout 1 GameCube |
#:
#: Four readings fall out, and each is measured rather than argued:
#:
#: * **The magic names the role, not the generation.** `AF20` is always `.psw`
#:   (the streamed half) and `AF22` is always `.p1w`/`.p2w`. The extension and
#:   the magic agree on every one of the 86 Burnout 1 files.
#: * **The version byte tracks the platform, and so does the byte order** --
#:   `0A` little-endian on PS2, `0B` big-endian on GameCube. A seventh witness
#:   for the standing rule that byte order is platform-specific.
#: * **Word 1 is the per-track identifier** (`EU2` = 0x30, `EU3` = 0x33), the
#:   same convention Burnout 1's Xbox `.xbw`, `.hit`, `.sri`, `.sth` and `.crs`
#:   share. This is the **sixth** format in that family.
#: * **Word 3 is a fixed PS2 EE load address, constant across every track**:
#:   `.p1w` 0x01029000, `.p2w` 0x0159A000, `.psw` 0x01236000. The same
#:   relocated-blob idiom as `.pcf` and `.rcx`, one game earlier.
GENERATIONS = {
    (0xAF20, 0x0A): "Burnout 1 PS2, streamed half",
    (0xAF22, 0x0A): "Burnout 1 PS2, world",
    (0xAF20, 0x0B): "Burnout 1 GameCube, streamed half",
    (0xAF22, 0x0B): "Burnout 1 GameCube, world",
}

#: What this codec reads. Named so that "we do not parse it" and "we do not
#: recognize it" stay separate answers.
BURNOUT2 = "burnout2"

#: Which build wrote a `(unit layout, record size)` pair. Measured over the
#: whole corpus, and stated here rather than inferred from a directory name --
#: the file says which generation it is, and the build name only labels it.
BUILD_OF_GENERATION = {
    (LAYOUT_TRACK_HULL.name, RECORD_BARE.size):
        "Written by the Jul 27 2002 PS2 prototype (64 files).",
    (LAYOUT_TRACK_HULL.name, RECORD_SPHERE.size):
        "Written by the Aug 5 2002 PS2 prototype (56) and the Aug 6 2002 "
        "PAL demo (4).",
    (LAYOUT_RETAIL.name, RECORD_PRISM.size):
        "Written by every retail build on all three platforms, and by the "
        "Mar 28 2003 Xbox prototype (292 files).",
}


def generation(blob):
    """`(name, magic, version, byte_order)` for a world stream, or None.

    Revision detection, deliberately separate from parsing. A file this
    recognizes but cannot parse is **documented**, not unknown — which is the
    distinction the Explorer needs to stop calling Burnout 1's world streams an
    undocumented variant.

    Returns `(BURNOUT2, None, None, "LE")` for the generation this codec reads.
    """
    if len(blob) < 16:
        return None
    for order, fmt in (("LE", "<4I"), ("BE", ">4I")):
        w = struct.unpack(fmt, blob[:16])
        magic = (w[0] >> 16) & 0xFFFF
        version = w[0] & 0xFF
        name = GENERATIONS.get((magic, version))
        if name:
            return (name, magic, version, order)
    return (BURNOUT2, None, None, "LE")


#: The engine generations this codec reads, as the numbers the rest of the
#: project counts in. `BURNOUT1_GEN` / `BURNOUT2_GEN` are this module's own
#: labels for the two unit layouts it solves from the file.
GENERATION_NUMBER = {BURNOUT1_GEN: "0", BURNOUT2_GEN: "1"}


def generation_number(blob):
    """`"0"`, `"1"` or `""` — the generation these **bytes** declare.

    The same answer as `world_generation` for a caller that has not parsed
    yet. It exists for the same reason: a caller comparing `generation(blob)[0]`
    against `BURNOUT2` is taking a decision this module already took, and
    `test_architecture_invariants.TitleNeutralityTests` flags it wherever it
    appears — correctly, because a title name in a conditional is
    indistinguishable from a title branch until somebody reads the surrounding
    twenty lines.
    """
    named = generation(blob)
    if not named:
        return ""
    return "1" if named[0] == BURNOUT2 else "0"


def world_generation(world):
    """`"0"` or `"1"` — the generation a **parsed** world declares.

    **A cross-generation instrument must not re-derive this.** The answer is
    `world.layout.generation`, solved here from the file's own magic and unit
    tiling; a caller comparing that field against a title-named constant is
    taking a decision this module already took, and `test_architecture_
    invariants.TitleNeutralityTests` is right to flag it wherever it appears.
    That is why this function exists rather than the constant being exported
    for callers to test themselves.
    """
    from ..model.gcworldmodel import GcNative80World
    if isinstance(world, GcNative80World):
        return world.generation
    return GENERATION_NUMBER.get(getattr(world.layout, "generation", None), "")


def describe_generation(blob):
    """A one-line explanation of which generation a file is, for a reader."""
    from ..model import gcworldmodel
    if gcworldmodel.matches(blob):
        return ('Burnout 1 GameCube world: geometry, textures, colors, and '
                'collision are read; writing is not supported')
    g = generation(blob)
    if g is None:
        return "too short to identify"
    name, magic, version, order = g
    if name == BURNOUT2:
        tiling = _tiling(blob)
        if tiling is None:
            return ("Burnout 2 world stream -- no magic, and no unit layout "
                    "tiles the file; this codec cannot read it")
        endian, layout = tiling
        record = _record_layout(blob, endian, layout)
        return ("Burnout 2 world stream -- no magic. PSWStreamedUnit %s "
                "(header %d B), GsPS2RenderObjectPSW %d B with %s. %s"
                % (layout.name, layout.header_size, record.size,
                   "no bounding volume" if record.bound == BOUND_NONE
                   else "a bounding " + record.bound,
                   BUILD_OF_GENERATION.get((layout.name, record.size),
                                           "an unrecognised combination")))
    return ("%s -- magic 0x%04X, version 0x%02X, %s. %s"
            % (name, magic, version, order, _burnout1_detail(blob, order)))


def _burnout1_detail(blob, order):
    """What `bin.spoolchain` can say about a Burnout 1 world stream.

    Until 2026-08-02 this said *"recognised, not parsed"* and stopped, because
    the project believed the index locating each world unit was in neither the
    `.psw` nor the `.pss`. **It is in the `.psw`**, as a linked list: the last
    eight bytes of every chunk are the next chunk's `(destination, size)`, and
    `CSpoolBuffer::Update` walks exactly that. So the honest answer is no longer
    "we cannot read this" — it is a unit count, a ring size and a coverage
    figure, and a named remaining gap.
    """
    from ..bin import spoolchain

    endian = "<" if order == "LE" else ">"
    try:
        info = spoolchain.summary(blob, endian)
    except spoolchain.ChainError as exc:
        # GameCube reads its header correctly byte-swapped and then does not
        # walk, so its chunk layout differs. Say so rather than implying the
        # whole generation is unreadable.
        return ("The spool chain does not walk (%s), so this build's chunk "
                "layout differs from the PS2 one. Header and unit count are "
                "read; geometry is not." % exc.reason)
    return ("Spool chain walks %d chunks covering %.1f%% of the file: "
            "**%d unit loads into a %d-slot ring**, %d texture uploads, "
            "%d distinct units, stream base 0x%08X. The file declares %d "
            "units. Geometry is reachable; per-mesh segmentation inside a "
            "unit is not yet established."
            % (info["chunks"], 100.0 * info["coverage"], info["unit_chunks"],
               info["ring"], info["texture_chunks"], info["distinct_slots"],
               info["stream_base"] or 0, info["declared_units"]))


# ---- codec -----------------------------------------------------------------
@register
class PswCodec(Codec):
    name = "psw"
    #: This codec walks to the end of the file, so a window is not enough.
    needs_whole_file = True
    # `.p1w` is the first of the two files Burnout 1's split screen streams,
    # beside `.p2w`; one player has the `.psw` in both games.
    #
    # **Both generations parse.** Until this was written the codec claimed the
    # extension, named the generation in its refusal message, and returned no
    # model — so 102 Burnout 1 world files, 58.9% of that title's corpus by
    # bytes, reported *refused* while `bin.spoolchain` had walked every one of
    # them to EOF since 2026-08-02. Naming a format, explaining it and reading
    # it are three obligations, and the SDK had done the first two.
    ext = (".psw", ".p2w", ".p1w")
    platform = "any"
    schema = "PSWStreamedUnit"
    claims = CLAIMS
    #: **True of exactly one subsystem, and the flag cannot say which.**
    #: `build()` re-emits a `.psw` with an edited **collision sector** and
    #: every other byte carried; it does not write render geometry, the PVS,
    #: coronas, instances or the texture arena, and `codecs.pswwrite` is where
    #: that boundary is stated field by field. Read this as *"the file has a
    #: proven substituting writer"*, never as *"a `.psw` is authorable"* --
    #: `model.ladder`'s rung grades a codec and `COLLISION_CAPABILITY.md` is
    #: the six-stage answer a user actually wants.
    #:
    #: Evidence: **1,054 of 1,054 files that parse re-emit byte for byte**,
    #: across both titles and all three platforms — PS2 754/754, Xbox
    #: 180/180, GameCube 120/120, with 88,678 collision sectors and 0
    #: refusals. The 125 GameCube files that do **not** parse are every
    #: Burnout 1 GameCube world and one blocker: *"the spool chain does not
    #: walk"* (**T215**), which is a reader gap and not a writer one.
    #:
    #: *Corrected 2026-11-12; the sentence above is the 2026-08-11 state and
    #: is kept.* Since RC19 those worlds **parse**, as the read-only *GC
    #: native80* geometry projection (`codecs.pswpolicy`): re-measured today
    #: over the three held Burnout 1 GameCube builds, **97 of 97** `.psw` and
    #: `.p1w` files parse (49 + 48), 0 are refused, and all 97 answer
    #: `authoring_refusal`, so they are read-only and stay outside the
    #: byte-for-byte denominator by design rather than by a reader gap. (The
    #: 125 counted more files than the 97 found today outside the reserved
    #: dot-directories; which copies made the difference was not measured.)
    #: Since 2026-12-23 `codecs.b1gcworld` reads the whole of them, not only
    #: the geometry; they are still read-only.
    #: See `tests/test_pswwrite.py`. `validate.corpus` cannot be that evidence
    #: -- it is scoped to `CORPUS_TITLE = "Burnout 2"` — the same scope point
    #: `codecs.sgd` records.
    round_trip_proven = True

    # -- identification ------------------------------------------------------
    def sniff(self, blob):
        """Does this codec claim these bytes? **Both generations, because
        `parse` reads both.**

        This was `_tiling(blob) is not None` — the *Burnout 2* tiling test --
        while `parse` three lines below has read Generation 0 since the
        generation table was measured. A codec that parses a file it declines
        to claim is not a small inconsistency: `model.scenesource` asks
        `sniff()` directly, so every Burnout 1 world answered **`not-claimed`**
        and produced no mesh, while the very same file rendered 133,262
        collision triangles in the Explorer's scene view, which reaches the
        codec by another route. One file, two SDK answers.

        Third instance of this shape in one sprint — `rwstream.sniff` refused
        154 Generation 0 models for a different reason on the same day. **When
        a codec learns a format, check what still gates on the old test.**

        **A tiling that ends on a 64 KiB window is not a tiling** (2026-10-23).
        `_tiling` is decisive because the chain of unit sizes must land on the
        *last byte of the file*; handed `core.identify`'s 64 KiB window, it
        lands on the last byte of the window instead, and a Generation 2
        `STREAMED.DAT` -- whose 2048-aligned units sum to 65,536 at some unit
        -- does exactly that: the eight Burnout 3 `TRACKS/EU/P1_V2/
        STREAMED.DAT` were claimed here on the window, refused here on the
        whole file, and are `gen2streamed`'s (it parses all eight). No file
        of the psw family is exactly 65,536 bytes (census of 68,074), so a
        blob of exactly the window's length is not taken on its tiling;
        Burnout 1's generation test below still applies. Regression:
        `test_p6misclaims`.
        """
        if _tiling(blob) is not None and len(blob) != _SNIFF_WINDOW:
            return True
        got = generation(blob)
        return got is not None and got[0] != BURNOUT2

    # -- parse ---------------------------------------------------------------
    def parse(self, blob, ctx=None):
        from ..model import gcworldmodel
        if gcworldmodel.matches(blob):
            from . import b1gcworld
            return b1gcworld.parse(blob, ctx)
        tiling = _tiling(blob)
        if tiling is None:
            # **Name the generation before describing the failure.**
            # `describe_generation` has been able to identify a Burnout 1 world
            # stream — magic, version, byte order and build — since the
            # generation table was measured, and this refusal never asked it.
            # A user opening `EU2.PSW` was told "no unit layout tiles a
            # 34957312-byte file", which is true, unhelpful, and never mentions
            # Burnout 1.
            got = generation(blob)
            if got is not None and got[0] != BURNOUT2:
                return self._parse_burnout1(blob, got, ctx)
            raise BinaryError(
                "not a Burnout 2 streamed world: no unit layout tiles a "
                "%d-byte file -- the unit at +0 declares %s"
                % (len(blob), _peek_sizes(blob)),
                offset=LAYOUT_RETAIL.data_size, path="psw/unit0/munDataSize")
        endian, layout = tiling
        source = (ctx.source if ctx else "") or ""
        # Only the GameCube is big-endian, so the bytes overrule the folder.
        world = StreamedWorld(blob, endian,
                              platform=("gc" if endian == ">" else
                                        ctx.platform if ctx else "ps2"),
                              two_player=source.lower().endswith(".p2w"),
                              layout=layout,
                              record=_record_layout(blob, endian, layout))
        world.pvs_offset = _pvs_offset(blob, endian, layout)
        offset = 0
        index = 0
        while offset + layout.header_size <= len(blob):
            size, = struct.unpack_from(endian + "I", blob,
                                       offset + layout.data_size)
            unit = StreamUnit(index, offset, size)
            self._read_unit(world, unit)
            world.units.append(unit)
            offset += size
            index += 1
        world.consumed = offset
        world.solve_material_indices()
        world._mark_repeats()
        return world

    # -- Generation 0 --------------------------------------------------------
    def _parse_burnout1(self, blob, got, ctx):
        """A Burnout 1 world stream, via the chain `bin.spoolchain` walks.

        **The two generations differ in how a unit is FOUND, not in what a unit
        IS.** Burnout 2 tiles its file by `munDataSize`, so `parse` above walks
        offsets. Burnout 1 threads a linked list through the file — the last
        eight bytes of every chunk are the next chunk's `(destination, size)` --
        because `CSpoolBuffer` reads chunks sequentially into a fixed ring and
        never seeks. Once the chunks are in hand the units are the same object
        under an earlier layout, and every consumer below this method --
        `spans`, `outline`, `extents`, `collision_sectors`, the Explorer's
        viewport — is shared, not branched.

        Texture-upload chunks are *not* units and are deliberately not
        modeled here: they are `RwRaster` payloads destined for the buffer
        past `worldUnits`, and the texture codec owns rasters.
        """
        from ..bin import spoolchain
        name, _magic, _version, order = got
        endian = "<" if order == "LE" else ">"
        try:
            chunks = spoolchain.walk(blob, endian)
        except spoolchain.ChainError as exc:
            # **Say which generation refused and why.** GameCube reads its
            # header correctly byte-swapped and then does not walk, so its
            # chunk layout differs — a named, bounded gap, not an unreadable
            # format.
            raise BinaryError(
                "%s -- the spool chain does not walk (%s), so this build's "
                "chunk layout differs from the PS2 one. The header and the "
                "unit count are read; the units are not reachable."
                % (name, exc.reason),
                offset=exc.offset, path="psw/spoolchain")
        base = spoolchain.stream_base(chunks)
        if base is None:
            raise BinaryError(
                "%s -- the chain walks %d chunks and none of them lands on a "
                "unit grid, so no stream base can be solved from the file's "
                "own arithmetic" % (name, len(chunks)),
                offset=0, path="psw/spoolchain/stream_base")
        source = (ctx.source if ctx else "") or ""
        world = StreamedWorld(blob, endian,
                              platform=(ctx.platform if ctx else "ps2"),
                              two_player=source.lower().endswith(".p2w"),
                              layout=LAYOUT_BURNOUT1,
                              record=RecordLayout(RPMESH_SIZE, BOUND_NONE))
        world.pvs_offset = LAYOUT_BURNOUT1.pvs
        # **Keep the whole chain, not only the unit chunks.** `spoolchain.units`
        # filters to the ones that land on the streamed-unit ring; the rest are
        # the world's texture arena, which `_bind_burnout1_textures` needs and
        # which nothing read until 2026-08-05.
        world.chunks = list(chunks)
        world._chunk_starts = [c.offset for c in world.chunks]
        for index, (_slot, chunk) in enumerate(
                spoolchain.units(chunks, base, blob, endian)):
            unit = StreamUnit(index, chunk.offset, chunk.size,
                              pointer_base=chunk.location)
            self._read_burnout1_unit(world, unit)
            world.units.append(unit)
        # `consumed` means "the bytes the units account for". For Generation 1
        # that is the whole file by construction; here the texture uploads sit
        # between them, so it is a sum rather than a cursor and the validator
        # is told which question it is asking.
        world.consumed = sum(u.size for u in world.units)
        world._mark_repeats()
        return world

    def _read_burnout1_unit(self, world, unit):
        """One `SRCWorldUnitTag`, into the same `StreamUnit` Generation 1 uses."""
        blob, e, base = world.blob, world.endian, unit.offset
        lay = world.layout
        unit.bbox = [struct.unpack_from(e + "4f", blob,
                                        base + lay.bbox + 16 * i)
                     for i in range(BBOX_CORNERS)]
        coll = struct.unpack_from(e + "10I", blob, base + lay.collision)
        unit.collision = {
            "num_vertices": coll[0], "vertices": coll[1],
            "vertex_custom_size": coll[2], "vertex_custom": coll[3],
            "num_polys": coll[4], "polys": coll[5],
            "poly_custom_size": coll[6], "poly_custom": coll[7],
            "sector_custom_size": coll[8], "sector_custom": coll[9]}
        unit.collision_tree, = struct.unpack_from(
            e + "I", blob, base + lay.collision_tree)
        unit.num_meshes, = struct.unpack_from(
            e + "i", blob, base + lay.num_meshes)
        # `pAtomic` occupies the slot Burnout 2 gave `mnHullID`. It is a
        # pointer, not an id, so it is *not* published as one — the outline
        # names it for what it is and `hull_id` stays 0 rather than printing an
        # EE address where a reader expects a small integer.
        unit.loaded_state, = struct.unpack_from(
            e + "i", blob, base + lay.loaded_state)
        self._read_burnout1_pvs(world, unit)
        count = min(max(unit.num_meshes, 0), B1_MAX_UNIT_MATERIALS)
        pointers = struct.unpack_from(e + "%dI" % count, blob,
                                      base + lay.objects) if count else ()
        unit.record_span = RPMESH_SIZE
        for i, ptr in enumerate(pointers):
            rel = unit.rel(ptr)
            mesh = RenderMesh(i, unit.index, base + rel)
            unit.meshes.append(mesh)
            if not ptr or rel < 0 or rel + RPMESH_SIZE > unit.size:
                mesh.undecoded_reason = (
                    "pMeshes[%d] is 0x%08X, which is not inside this unit's "
                    "%d bytes at 0x%08X" % (i, ptr, unit.size,
                                            unit.pointer_base))
                continue
            mesh.record_span = RPMESH_SIZE
            self._read_burnout1_mesh(world, unit, mesh)
        # After the records, because the cache is indexed by mesh order and
        # the records are what establish that order.
        self._read_burnout1_instanced(world, unit)
        self._bind_burnout1_textures(world, unit)

    def _bind_burnout1_textures(self, world, unit):
        """Give each mesh the name of the texture its material draws with.

        **The world's textures are in the `.psw`, and the SDK has been walking
        past them.** A unit's `RpMaterial.texture` addresses an arena *above*
        the streamed-unit ring — 0x013FA800..0x0151B800 on `EU2.PSW` — which
        no unit contains, so every earlier reading concluded the rasters lived
        in another file. They do not: `bin.spoolchain` walks **364 chunks
        covering the whole file**, and the ones that are not units are
        textures. That module has counted them as `texture_chunks` since it was
        written and nothing ever read one.

        **The binding is temporal, because the arena is a ring.** 364 chunks
        land on **133 distinct destinations**, reused up to ten times, and 29
        addresses genuinely hold different textures at different moments. So
        the texture a unit draws with is the one written by the last chunk
        *before that unit's own chunk* — which is what a streaming ring means,
        and what makes a single address unambiguous once you know when you are
        asking. Measured on `EU2.PSW`: **3,281 material bindings, 0
        unresolved, 72 distinct names** (`armco`, `roadcob`, `engwall`,
        `balcony`, `base1`...).

        The candidate is confirmed by content before it is believed: the bytes
        must parse as an `RwTexture` whose name is printable and whose raster
        pointer is exactly `address + 96` — the raster RenderWare allocates
        immediately behind it. A wrong chunk fails that instantly.
        """
        blob, e = world.blob, world.endian
        chunk = _chunk_at(world, unit.offset)
        if chunk is None:
            return
        for mesh in unit.meshes:
            pointer = mesh.nice_pointer
            if not pointer:
                continue
            rel = unit.rel(pointer)
            if not (0 <= rel < unit.size - RPMATERIAL_STRIDE):
                continue
            texture, = struct.unpack_from(
                e + "I", blob, unit.offset + rel + RPMATERIAL_TEXTURE)
            if not texture:
                continue
            name = hold_burnout1_texture(world, texture, chunk.index)
            if name:
                mesh.material_name = name

    def _read_burnout1_instanced(self, world, unit):
        """Attach each mesh's DMA chain, found through the RenderWare mesh cache.

        **This is where a Generation 0 unit keeps its render geometry**, and
        until 2026-08-04 the SDK reported it as unknown. The unit's
        `RpGeometry` is *persistent* — `instanceFlags & rpGEOMETRYPERSISTENT`
        -- so its platform-independent arrays were dropped after instancing and
        the drawable form hangs off plugin data. `model.rwinstance` owns the
        route and the evidence for it; this method only joins the result to the
        `RpMesh` records already read, in mesh order, because
        `RwMeshCache.meshes[i]` and `RpMeshHeader`'s mesh `i` are the same mesh.

        Solved once per unit rather than once per geometry: `pointer_base`
        differs per unit, so the *offset* is a build constant but the cache
        address is not.
        """
        blob, e = world.blob, world.endian
        pa, = struct.unpack_from(e + "I", blob,
                                 unit.offset + world.layout.hull_id)
        ar = unit.rel(pa)
        if not pa or not (0 <= ar < unit.size - RPATOMIC_SIZE):
            return
        gp, = struct.unpack_from(e + "I", blob,
                                 unit.offset + ar + RPATOMIC_GEOMETRY)
        gr = unit.rel(gp)
        if not gp or not (0 <= gr < unit.size - rwinstance.GEOMETRY_SIZE):
            return
        geometry = unit.offset + gr
        limit = unit.offset + unit.size

        def rel(pointer):
            return unit.offset + unit.rel(pointer) if pointer else -1

        if not rwinstance.is_persistent(blob, e, geometry):
            return
        found = rwinstance.entries(blob, e, geometry, gp, rel, limit,
                                   offset=world.instance_offset)
        if not found:
            return
        if world.instance_offset is None:
            world.instance_offset = rwinstance.solve_offset(
                blob, e, geometry, gp, rel, limit)
        for entry in found:
            if entry.index >= len(unit.meshes):
                break
            mesh = unit.meshes[entry.index]
            mesh.data_offset = entry.data
            mesh.data_size = entry.span
            try:
                mesh.block = ps2dma.walk(blob, entry.data, entry.span,
                                         path="psw/unit%d/mesh%d"
                                              % (unit.index, entry.index))
            except BinaryError as exc:
                mesh.block = None
                mesh.undecoded_reason = str(exc)
            else:
                mesh.undecoded_reason = None

    def _read_burnout1_mesh(self, world, unit, mesh):
        """One `RpMesh` — `{indices, numIndices, material}`, RenderWare's own.

        **This is the architectural difference between the generations, and it
        is why no DMA chain comes out here.** A Burnout 2 render object owns its
        payload: `GsPS2RenderObjectPSW.mpRenderData` points at a recorded VIF
        chain of `munDataSize` bytes, and `model.ps2mesh` decodes it. An
        `RpMesh` owns nothing but a material and an index range; the geometry
        lives in the `RpGeometry` its `RpAtomic` points at, instanced into a
        RenderWare resource entry, and that is a separate structure this codec
        does not yet read.

        So the record decodes completely and the surface does not, and those
        are stated as two different facts. `numIndices` is 0 on every record
        measured, which is what a PS2-instanced atomic looks like — the index
        list has been consumed into the instanced data — and is recorded
        rather than explained.
        """
        blob, e, r = world.blob, world.endian, mesh.record_offset
        indices, num_indices, material = struct.unpack_from(e + "3I", blob, r)
        mesh.index_buffer = indices
        mesh.index_count = num_indices
        mesh.nice_pointer = material
        mrel = unit.rel(material)
        if material and 0 <= mrel < unit.size - RPMATERIAL_STRIDE:
            mesh.material_index = mrel // RPMATERIAL_STRIDE
            mesh.data_offset = unit.offset + mrel
        mesh.undecoded_reason = (
            "RpMesh names its material and its index range; Generation 0 keeps "
            "the geometry in the unit's RpAtomic/RpGeometry rather than in the "
            "render object, and that structure is not read yet")

    def _read_burnout1_pvs(self, world, unit):
        """`StreamPVS`, Generation 0 — and it is the same mechanism as `.psw`'s.

        Four counts in the first word, `StreamPVSMesh` rows at +20, and a
        **texture pointer** per material slot at +1720 where Burnout 2 puts a
        material *index* into its sibling `.pss`.

        The internal check that makes this trustworthy is the file's own
        arithmetic: `numVisibleMaterialsOpaque + numVisibleMaterialsAlpha`
        equals the number of non-null entries in `pTextureList`, and
        `alphaMaterialOffset` equals the opaque count — so the two halves of a
        two-pass renderer are described twice and agree.
        """
        blob, e, base = world.blob, world.endian, unit.offset
        p = base + world.layout.pvs
        if p + B1_PVS_TEXTURE_LIST + 4 * B1_MAX_UNIT_MATERIALS > (
                base + unit.size):
            return
        (unit.num_visible_units, opaque, alpha,
         unit.wet_road_offset) = struct.unpack_from(e + "4B", blob, p)
        unit.num_bloom_materials = alpha
        unit.texture_pointers = struct.unpack_from(
            e + "%dI" % B1_MAX_UNIT_MATERIALS, blob,
            p + B1_PVS_TEXTURE_LIST)
        # Generation 1 stores `manMatIndices`; here the slot list is the
        # non-null prefix of the texture pointers, and its length is what the
        # counts predict. Publishing it under the same name is what lets the
        # material-slot mechanism be described once for both generations.
        unit.material_indices = tuple(
            i for i, t in enumerate(unit.texture_pointers) if t)
        rows = []
        for i in range(min(unit.num_visible_units, B1_MAX_VISIBLE_UNITS)):
            row = p + B1_PVS_LIST + B1_PVSMESH_SIZE * i
            other, = struct.unpack_from(e + "i", blob, row + B1_PVSMESH_UNIT)
            slots = struct.unpack_from(
                e + "%db" % B1_MAX_UNIT_MATERIALS, blob,
                row + B1_PVSMESH_INDEX)
            rows.append((other, {s: v for s, v in enumerate(slots)
                                 if v != NO_MESH}))
        unit.pvs_rows = tuple(rows)
        del opaque

    def _read_unit(self, world, unit):
        blob, e, base = world.blob, world.endian, unit.offset
        lay = world.layout
        unit.bbox = [struct.unpack_from(e + "4f", blob,
                                        base + lay.bbox + 16 * i)
                     for i in range(BBOX_CORNERS)]
        coll = struct.unpack_from(e + "10I", blob, base + lay.collision)
        unit.collision = {
            "num_vertices": coll[0], "vertices": coll[1],
            "vertex_custom_size": coll[2], "vertex_custom": coll[3],
            "num_polys": coll[4], "polys": coll[5],
            "poly_custom_size": coll[6], "poly_custom": coll[7],
            "sector_custom_size": coll[8], "sector_custom": coll[9]}
        (unit.collision_tree, unit.loaded_state, unit.hull_id,
         unit.num_meshes) = struct.unpack_from(e + "4i", blob,
                                               base + lay.collision_tree)
        # **Everything after the PVS carries the GameCube shift.** `spans()`
        # has applied `world.pvs_offset - lay.pvs` to these four fields since
        # the shift was measured; the parsed *model* never did, so on GameCube
        # `unit.instanced`, `unit.lit_instanced` and the corona pair were read
        # four bytes early. The visible result was a census reporting
        # **283,365,156 coronas** on `GB4E` against 18,572 for the same 60
        # tracks on PS2 and Xbox — a garbage value that no consumer of the
        # model could tell from a real one.
        #
        # The oracle is the other platform. `APTL.PSW` shift-corrected on
        # GameCube gives `(0,4,0,4) (0,8,0,8) (0,9,0,9) (0,6,0,6) (6,17,0,17)`
        # for its first five units — **identical to PS2's**, which is what two
        # ports of one track must state and what the unshifted read does not.
        # Generation 0 sets `pvs_offset` to its own layout's value, so the
        # shift is 0 there and this changes nothing for Burnout 1.
        shift = world.pvs_offset - lay.pvs
        unit.instanced, unit.lit_instanced = struct.unpack_from(
            e + "2I", blob, base + lay.instanced + shift)
        unit.corona_counts = struct.unpack_from(e + "4i", blob,
                                                base + lay.num_coronas + shift)
        unit.coronas = struct.unpack_from(e + "4I", blob,
                                          base + lay.coronas + shift)
        self._read_pvs(world, unit)
        if self._read_gx_unit(world, unit):
            return
        count = min(max(unit.num_meshes, 0), MAX_MESHES)
        offsets = struct.unpack_from(e + "%dI" % count, blob,
                                     base + lay.objects) if count else ()
        unit.record_span = _record_span(offsets)
        record_size = world.record.size
        for i, rel in enumerate(offsets):
            mesh = RenderMesh(i, unit.index, base + rel)
            unit.meshes.append(mesh)
            if not rel or rel + record_size > unit.size:
                mesh.undecoded_reason = (
                    "mpObjects[%d] is +%d, outside this %d-byte unit"
                    % (i, rel, unit.size))
                continue
            # The offsets array states how much room each record has. Where that
            # is less than a `GsPS2RenderObjectPSW` plus its prism, the record
            # cannot be one, and reading it as one produces fields that are not
            # there — which is exactly what happened: a GameCube world reported
            # `mePipelineID` values around 3,300,000,000 against a range of 0–7,
            # and a bounding prism whose corners were not coplanar. Measured, the
            # GameCube records are 64 bytes on 96.1% of 82,102 consecutive gaps
            # across 60 files (the rest are 128 = two records, at unit ends), so
            # there is no room for the 16-byte header at all.
            #
            # Derived from the offsets rather than from `ctx.platform`, for the
            # reason `rcx._bbox` probes for its bounding box: the file states its
            # own layout, and a codec that asks which console it is looking at
            # has started keeping a second copy of a fact the bytes already hold.
            if unit.record_span is not None \
                    and unit.record_span < record_size:
                mesh.record_span = unit.record_span
                mesh.undecoded_reason = (
                    "mpObjects[] spaces its records %d bytes apart, less than "
                    "the %d a render object and its %s need, so this record "
                    "has a layout the project has not documented"
                    % (unit.record_span, record_size,
                       "bounding " + world.record.bound
                       if world.record.bound != BOUND_NONE
                       else "own header"))
                continue
            self._read_mesh(world, unit, mesh)

    def _read_gx_unit(self, world, unit):
        """The GameCube form: one geometry header per unit, one record a mesh.

        The unit holds one more pointer ahead of `mpObjects`, which is what
        shifts its PVS by four bytes, so a world whose PVS sits at the DWARF's
        offset cannot be this form and is not asked. `model.gxworld` states the
        layout and the counts behind it.
        """
        blob, lay = world.blob, world.layout
        if world.endian != ">" or world.pvs_offset - lay.pvs != 4:
            return False
        base, end = unit.offset, unit.offset + unit.size
        pointer, = struct.unpack_from(">I", blob, base + lay.objects)
        count = min(max(unit.num_meshes, 0), MAX_MESHES)
        boxes = struct.unpack_from(">%dI" % count, blob, base + lay.objects + 4)
        try:
            unit.gx = gxworld.read_geometry(
                blob, base + pointer, lambda p: base + p if p else None,
                base, end)
        except gxworld.GxWorldError as exc:
            for i in range(count):
                mesh = RenderMesh(i, unit.index, base + boxes[i])
                mesh.undecoded_reason = "GameCube unit geometry: %s" % exc
                unit.meshes.append(mesh)
            return True
        world.record = RECORD_GX
        unit.record_span = gxworld.RECORD_SIZE
        for draw in unit.gx.draws:
            mesh = RenderMesh(draw.index, unit.index, draw.record_offset)
            mesh.gx = draw
            mesh.record_span = gxworld.RECORD_SIZE
            mesh.data_offset, mesh.data_size = draw.list_offset, draw.list_size
            # Stated by the record itself, and equal to the slot `maPVSlist`
            # gives the mesh on 170,584 of 170,584 records.
            mesh.material_index = draw.material
            if draw.index < count \
                    and boxes[draw.index] + gxworld.BOX_SIZE <= unit.size:
                mesh.bound = BOUND_BOX
                draw.box_offset = base + boxes[draw.index]
            unit.meshes.append(mesh)
        return True

    def _read_pvs(self, world, unit):
        """`PSWStreamPVS`: what this unit can see, and what it is painted with.

        **The material list is the find here.** A `.psw` render record carries
        no material and no texture — `GsPS2RenderObjectPSW` is
        `mePipelineID / mpRenderData / mpNiceUsefulPointer /
        munNiceUsefulNumber` and nothing else, which is why a streamed world
        exported zero textures for as long as this codec existed. The
        appearance data is here instead, one level up, on the unit.

        Read defensively rather than assumed: a unit truncated by its own
        `munDataSize` simply reports nothing, because a world whose PVS block
        runs past its unit is a finding for the validator, not an exception in
        the middle of a parse.
        """
        blob, e = world.blob, world.endian
        base = unit.offset + world.pvs_offset
        if base + OFF_PVS_MAT_INDICES + 4 > min(len(blob),
                                                unit.offset + unit.size):
            return
        unit.num_visible_units, = struct.unpack_from(
            e + "i", blob, base + OFF_PVS_NUM_VISIBLE)
        unit.num_bloom_materials, = struct.unpack_from(
            e + "h", blob, base + OFF_PVS_NUM_BLOOM)
        count, = struct.unpack_from(e + "i", blob,
                                    base + OFF_PVS_NUM_MATERIALS)
        unit.wet_road_offset, = struct.unpack_from(
            e + "b", blob, base + OFF_PVS_WETROAD)
        count = min(max(count, 0), MAX_UNIT_MATERIALS)
        limit = min(len(blob), unit.offset + unit.size)
        end = base + OFF_PVS_MAT_INDICES + 4 * count
        if count and end <= limit:
            unit.material_indices = struct.unpack_from(
                e + "%di" % count, blob, base + OFF_PVS_MAT_INDICES)
        if count:
            unit.pvs_rows = self._read_pvs_rows(world, unit, base, count, limit)
        # RenderWorldPostSpecular walks slots [count, count + bloom). Do not
        # widen the main list: writers use its length as mnNumMaterials.
        post=unit.num_bloom_materials
        # GameCube holds the same slots: 256 records no main slot names are
        # each named by one of these, with the record's own material. So does
        # Xbox (2026-12-23): its record states its material at +20, and that
        # equals the slot these lists give on 85,292 of 85,292 meshes of a
        # retail build. The 128 only this list names are neon and plane windows.
        if (world.platform in ('ps2', 'xbox') or e == '>') \
                and 0 < post <= MAX_UNIT_MATERIALS-count:
            end=base+OFF_PVS_MAT_INDICES+4*(count+post)
            if end <= limit:
                unit.post_material_indices=struct.unpack_from(
                    e+'%di'%post,blob,base+OFF_PVS_MAT_INDICES+4*count)
                all_rows=self._read_pvs_rows(world,unit,base,count+post,limit)
                unit.post_pvs_rows=tuple((delta,{slot-count:mesh for slot,mesh in row.items() if slot>=count}) for delta,row in all_rows)


    def _read_pvs_rows(self, world, unit, base, count, limit):
        """`maPVSlist`: which mesh of which unit wears each material slot.

        Bounded by the PVS block itself (`maPVSlist` ends where `mnNumMaterials`
        begins), so a unit claiming more visible neighbors than the array holds
        contributes the rows that fit and nothing else — the same defensive
        reading `_read_pvs` uses, for the same reason.
        """
        blob, e = world.blob, world.endian
        room = (OFF_PVS_NUM_MATERIALS - OFF_PVS_LIST) // PVSMESH_SIZE
        rows = []
        for i in range(min(max(unit.num_visible_units, 0), room)):
            rec = base + OFF_PVS_LIST + i * PVSMESH_SIZE
            if rec + PVSMESH_SIZE > limit:
                break
            delta, = struct.unpack_from(e + "i", blob, rec + OFF_PVSMESH_UNIT)
            idx = struct.unpack_from(e + "%db" % count, blob,
                                     rec + OFF_PVSMESH_INDEX)
            rows.append((delta, dict((s, m) for s, m in enumerate(idx)
                                     if m != NO_MESH)))
        return tuple(rows)

    #: Bytes between an indexed render record and the index data that follows
    #: it. **Measured, not assumed**: `record[+12]` minus the record's own
    #: unit-relative offset is exactly this on every Xbox world record in the
    #: corpus, which is what identifies the form.
    INDEXED_HEADER = 96

    #: **Word 0 is `mePipelineID`, not a tag.** An earlier revision of this
    #: reader called it one and required it to equal 1, which is the value
    #: every Xbox world record in this corpus happens to carry
    #: (`PRELITWORLD_BFC`). That is a hardcoded content value masquerading as a
    #: structural check: a build using a different pipeline would have been
    #: refused. `codecs/rcx.py` learned the same lesson from `OBJ_SIZE = 48`.
    #:
    #: The structural discriminator is the *equation* below, which is about
    #: layout rather than content. The pipeline is then required only to be a
    #: real enum member — which it is on 85,292 of 85,292 Xbox records, where
    #: PS2 leaves it unset.
    #:
    #: **Corrected 2026-11-12 (B2X-0008):** the first sentence above is not
    #: shown. The retail executable hands this record to `SetStreamSource` as
    #: a `D3DVertexBuffer` and bumps its first dword as a reference count
    #: (0x000C5550 -> 0x00215100), so word 0 reads as `Common` (refcount 1 plus
    #: the resource type), not `mePipelineID` [inferred]. The enum test is kept
    #: as a check that the word holds 1; it says nothing about a pipeline.
    INDEXED_TAG = 1

    def _read_indexed_mesh(self, world, unit, mesh):
        """The **indexed** render record: a vertex buffer plus a u16 index list.

        Not every world mesh is a recorded DMA chain. PS2 records one because
        the EE replays it verbatim; a platform with a conventional GPU stores
        what that GPU wants instead, and the record changes shape with it:

            +0  tag (1)   +4  vertex buffer   +8  zero
            +12 index buffer   +16 index count

        Both buffer fields are **unit-relative**, like everything else in a
        streamed unit, and the index buffer always begins `INDEXED_HEADER`
        bytes after the record. That last relation is what makes this
        self-identifying: it is an equation the record either satisfies or
        does not, so no platform test is needed and a build that changed the
        layout would simply stop matching instead of decoding as noise.

        **The vertex element is not stated by this record, and this reader no
        longer picks one** (corrected 2026-10-11, lane b2xworld). The retail
        executable draws a material slot's meshes through the pipeline its
        `PSSMaterial.mxProperties` selects, and that pipeline's vertex
        declaration is the element: `xboxmesh.WORLD_PIPELINES`. The layout is
        therefore bound per mesh by `StreamedWorld.bind_material_properties`
        from the sibling `.pss`, and a mesh nobody binds has none. The record
        is accepted here on its own arithmetic, with the vertex span checked at
        the smallest element (`xboxmesh.MIN_WORLD_STRIDE`).

        Superseded, kept so the search can be re-run: *"The vertex stride is
        **24** — position 3f, a packed normal, UV 2f -- ... scores **93.1%** at
        24 against 37–50% at 16, 20, 28 and 32."* A pooled score picks the
        commonest element; on CTYL 504 of 1,445 meshes are 28-byte, and the
        24-byte element is position | UV | D3DCOLOR.

        `+20` is the material slot: it equals the slot `maPVSlist` gives the
        mesh (measured in the lane census) and is kept as `record_material`.
        Word 0 is what the executable hands `SetStreamSource` as the vertex
        buffer (0x000C5550): the record opens as a `D3DVertexBuffer`
        (`Common`, `Data`, `Lock`), so the value 1 read as `mePipelineID` is
        consistent with a resource reference count -- recorded, not acted on.
        """
        blob, e = world.blob, world.endian
        r = mesh.record_offset
        pipeline, vertex, zero, index, count = struct.unpack_from(
            e + "5I", blob, r)
        rel = r - unit.offset
        if zero or index - rel != self.INDEXED_HEADER:
            return False
        if pipeline not in PIPELINES:
            return False
        if count <= 0 or count > MAX_INDICES:
            return False
        ioff = unit.offset + index
        voff = unit.offset + vertex
        if ioff + 2 * count > unit.offset + unit.size:
            return False
        try:
            highest = max(struct.unpack_from(e + "%dH" % count, blob, ioff))
        except struct.error:
            return False
        span = (highest + 1) * xboxmesh.MIN_WORLD_STRIDE
        if voff + span > len(blob) or voff < unit.offset:
            return False
        # **The pipeline is real here and must be kept.** PS2 leaves
        # `mePipelineID` unset in a `.psw` (0.02-0.06% of records hold a valid
        # value, from uninitialized memory), which is why `scene()` refuses to
        # use it as a material name. Xbox writes it on every record, and
        # dropping it — as the first version of this reader did — silently
        # lost a field the platform genuinely serializes.
        # Corrected 2026-11-12 (B2X-0008): Xbox writes *a word* here on every
        # record, but it is the `D3DVertexBuffer` header's reference count
        # (see the docstring), not a pipeline id. It is still kept, as the
        # raw word; the outline label it feeds names it as a pipeline on
        # that reading only.
        mesh.pipeline = pipeline
        mesh.vertex_buffer = voff
        mesh.index_buffer = ioff
        mesh.index_count = count
        mesh.stride = 0                 # bound with the layout, never assumed
        mesh.layout = None
        mesh.record_material, = struct.unpack_from(e + "I", blob, r + 20)
        mesh.data_offset = voff
        return True

    def _read_mesh(self, world, unit, mesh):
        blob, e = world.blob, world.endian
        r = mesh.record_offset
        if self._read_indexed_mesh(world, unit, mesh):
            return
        (mesh.pipeline, data, mesh.nice_pointer,
         mesh.data_size) = struct.unpack_from(e + "4I", blob, r)
        mesh.bound = world.record.bound
        if mesh.bound == BOUND_PRISM:
            mesh.prism = [struct.unpack_from(e + "4f", blob,
                                             r + OFF_MESH_BOUND + 16 * i)
                          for i in range(BBOX_CORNERS)]
        elif mesh.bound == BOUND_SPHERE:
            mesh.sphere = struct.unpack_from(e + "4f", blob,
                                             r + OFF_MESH_BOUND)
        mesh.data_offset = unit.offset + data
        if not data or data + mesh.data_size > unit.size:
            mesh.undecoded_reason = (
                "render data [+%d, +%d) lies outside this %d-byte unit"
                % (data, data + mesh.data_size, unit.size))
            return
        raw, = struct.unpack_from(e + "I", blob, mesh.data_offset)
        qwc = raw & 0xFFFF
        if 16 + qwc * 16 != mesh.data_size:
            mesh.undecoded_reason = (
                "not a recorded PS2 DMA chain: the leading tag declares %d "
                "qwords (%d bytes) but munNiceUsefulNumber says %d"
                % (qwc, 16 + qwc * 16, mesh.data_size))
            return
        try:
            mesh.block = ps2dma.walk(blob, mesh.data_offset, mesh.data_size,
                                     path="psw/%s" % mesh.label())
        except (OutOfBounds, BinaryError) as exc:
            mesh.undecoded_reason = str(exc)

    # -- spans ---------------------------------------------------------------
    def spans(self, world, blob, ctx=None):
        """Every byte of a `.psw`, owned or carried.

        **This method is why `.psw` used to report 0.00% interpreted.** The
        codec had no `spans()` at all, so it inherited the base class default,
        which carries the whole file as `psw/(not-integrated)` — an honest
        default for a codec nobody has wired up, and a badly misleading one for
        a codec that decodes every DMA chain in the file. Measured on PS2 the
        moment the parser was asked instead of the ledger: **95.46% of a `.psw`
        is claimable**, and 61.89% of it is render payload that was already
        fully decoded.

        Claims, in the order they were found to matter:

          * the unit header through `PSWStreamPVS` — `layout.header_size`
          * each `GsPS2RenderObjectPSW` record
          * each mesh's render payload, `mpRenderData` for `munDataSize` bytes
          * the collision sector — vertices, polygons and the BSP tree, whose
            extents come from `model.collision`, which owns them

        Collision is the interesting entry. It is 30.51% of a PS2 `.psw` and it
        was **already solved** — 22,618 trees byte-exact via RenderWare 3.1's
        `ctbsp.c` — but nothing connected that to this file's accounting.
        Claiming it here is bookkeeping, not new knowledge.

        Xbox and GameCube claim the container and not the payload, because
        their render data is not a PS2 DMA chain; `seal()` carries it with the
        reason `parse` already recorded. That is about this ledger only: both
        payloads are drawn (`model.xboxmesh`, `model.gxworld`).
        """
        from ..model.gcworldmodel import GcNative80World
        if isinstance(world, GcNative80World):
            # The GC parse model knows the 16-byte chain tags and the native
            # header pointer at +56. Its other geometry and metadata remain
            # carried; a byte ledger does not imply native writing support.
            led = spans_mod.SpanLedger(len(blob), self.name)
            for i, chunk in enumerate(world.chunks):
                led.own(chunk.offset - 16, 16,
                        "psw/gc/chunk[%d]/tag" % i, grade=provenance.OBS,
                        claim="psw.gc-chain", editability=spans_mod.IMMUTABLE)
            for i, loc in enumerate(world.unit_locations):
                led.own(loc.offset + 56, 4,
                        "psw/gc/unit[%d]/native-header-offset" % i,
                        grade=provenance.OBS, claim="psw.gc-native-header",
                        editability=spans_mod.IMMUTABLE)
            return led.seal(reason=spans_mod.NOT_MODELLED,
                            owner="psw/gc/(unmodelled)")
        led = spans_mod.SpanLedger(len(blob), self.name)
        size = len(blob)
        lay = world.layout

        def claim(offset, length, owner, **kw):
            if offset is None or length <= 0:
                return
            if offset < 0 or offset + length > size:
                return
            try:
                led.own(offset, length, owner, **kw)
            except spans_mod.SpanError:
                # An overlap is a real finding, not something to paper over --
                # but it must not stop the ledger being produced. `verify()`
                # reports it.
                pass

        for u in world.units:
            claim(u.offset, min(lay.header_size, u.size),
                  "psw/unit[%d]/header" % u.index,
                  grade=provenance.OBS, claim="psw.unit",
                  editability=spans_mod.DERIVED,
                  detail="PSWStreamedUnit %s + PSWStreamPVS" % lay.name)

            if u.gx is not None:
                for offset, length, what in u.gx.spans():
                    claim(offset, length, "psw/unit[%d]/gx/%s" % (u.index, what),
                          grade=provenance.OBS, claim="psw.gx",
                          editability=spans_mod.DERIVED,
                          detail="GameCube geometry, decoded")
                for m in u.meshes:
                    # Burnout 1's box is inside the record claimed above.
                    if m.gx is not None and m.gx.box_offset is not None \
                            and lay.generation == BURNOUT2_GEN:
                        claim(m.gx.box_offset, gxworld.BOX_SIZE,
                              "psw/unit[%d]/mesh[%d]/box" % (u.index, m.index),
                              grade=provenance.OBS, claim="psw.gx",
                              editability=spans_mod.DERIVED,
                              detail="oriented bounding box")
            for m in (u.meshes if u.gx is None else ()):
                claim(m.record_offset, m.record_span or world.record.size,
                      "psw/unit[%d]/mesh[%d]" % (u.index, m.index),
                      grade=provenance.OBS, claim="psw.mesh_record",
                      editability=spans_mod.EDITABLE,
                      detail="GsPS2RenderObjectPSW")
                if m.data_offset and m.data_size:
                    claim(m.data_offset, m.data_size,
                          "psw/unit[%d]/mesh[%d]/render" % (u.index, m.index),
                          grade=provenance.OBS, claim="psw.render_payload",
                          editability=spans_mod.DERIVED,
                          detail=("DMA chain, decoded" if m.block is not None
                                  else "render payload, %s"
                                  % (m.undecoded_reason or "not a PS2 chain")))

            # --- coronas: four counted arrays of B2CoronaTag ----------------
            # The unit states both halves — `mnNumCoronas[4]` at
            # +num_coronas and `mpCoronas[4]` at +coronas — so this is
            # self-describing and needs no sibling file.
            # **GameCube shifts everything after the PVS by four bytes**, which
            # `parse` already measured into `world.pvs_offset`. Reading the
            # corona fields at the PS2 offsets there produced 308,368
            # overlapping spans and a ledger claiming 366% of the file — the
            # shift is not optional and the ledger says so loudly.
            shift = world.pvs_offset - lay.pvs
            # Generation 0 carries **one** `CoronaData` — `{positions,
            # colors, numCoronas}`, 12 bytes — where Generation 1 carries
            # four counted arrays. Reading four here would read `padData` and
            # claim spans out of it, so the loop is asked which generation it
            # is looking at rather than being allowed to guess.
            for k in range(4 if lay.generation == BURNOUT2_GEN else 0):
                try:
                    n = struct.unpack_from(
                        world.endian + "i", blob,
                        u.offset + lay.num_coronas + shift + 4 * k)[0]
                    ptr = struct.unpack_from(
                        world.endian + "I", blob,
                        u.offset + lay.coronas + shift + 4 * k)[0]
                except struct.error:
                    continue
                # A zero count with a non-null pointer is a stale end-marker,
                # the same shape `.pss` shows on `sound_objects`. No bytes.
                if n > 0 and ptr:
                    claim(u.offset + ptr, n * CORONA_TAG_SIZE,
                          "psw/unit[%d]/coronas[%d]" % (u.index, k),
                          grade=provenance.OBS, claim="psw.coronas",
                          editability=spans_mod.EDITABLE,
                          detail="%d x B2CoronaTag" % n)

            # --- instance placements: PSSInstanceInfo[] + RwMatrixTag[] -----
            # **Claimed only when the array's length is known, and it is not in
            # this file.** `PSSInstanceInfo` is 8 bytes (`mnNumLTMs`, `mpLTM`)
            # and each matrix is a 64-byte `RwMatrixTag`, both from the Aug 5
            # DWARF — the *records* are fully described. What `.psw` never
            # states is how many entries the array has: it is the sibling
            # `.pss`'s `mnNumInstances`, verified on **522 of 522** unit arrays
            # with every entry in range.
            #
            # A first attempt walked the array while each entry proved itself,
            # to avoid the cross-file dependency. The ledger refused it:
            # **10,081 overlaps on PS2 and 55.7 million on Xbox**, because a
            # plausible-looking word pair is not evidence of an array. That is
            # the walk being unsound, not the ledger being strict — so the
            # arrays are claimed only when a caller supplies the count.
            counts = getattr(world, "instance_counts", None)
            if counts and world.indexed_records:
                self._xbox_instance_spans(world, u, counts, claim)
            elif counts:
                for label, rel, n in (
                        ("instanced", lay.instanced + shift,
                         counts.get("instances", 0)),
                        ("lit_instanced", lay.lit_instanced + shift,
                         counts.get("lit_instances", 0))):
                    if n <= 0:
                        continue
                    try:
                        ptr = struct.unpack_from(world.endian + "I", blob,
                                                 u.offset + rel)[0]
                    except struct.error:
                        continue
                    if not ptr or ptr + n * INSTANCE_INFO_SIZE > u.size:
                        continue
                    claim(u.offset + ptr, n * INSTANCE_INFO_SIZE,
                          "psw/unit[%d]/%s" % (u.index, label),
                          grade=provenance.OBS, claim="psw.instances",
                          editability=spans_mod.DERIVED,
                          detail="%d x PSSInstanceInfo" % n)
                    for k in range(n):
                        num, ltm = struct.unpack_from(
                            world.endian + "iI", blob,
                            u.offset + ptr + k * INSTANCE_INFO_SIZE)
                        # A zero count with a non-null `mpLTM` is a stale
                        # pointer, not a placement — 4,470 of them in ten
                        # files. It owns no bytes.
                        if num > 0 and ltm and ltm + num * MATRIX_SIZE <= u.size:
                            claim(u.offset + ltm, num * MATRIX_SIZE,
                                  "psw/unit[%d]/%s[%d]/matrices"
                                  % (u.index, label, k),
                                  grade=provenance.OBS, claim="psw.instances",
                                  editability=spans_mod.EDITABLE,
                                  detail="%d x RwMatrixTag" % num)

            f = u.collision or {}
            nv, vp = f.get("num_vertices") or 0, u.rel(f.get("vertices") or 0)
            npoly, pp = f.get("num_polys") or 0, u.rel(f.get("polys") or 0)
            if nv and vp:
                claim(u.offset + vp, nv * _COLL_VERTEX,
                      "psw/unit[%d]/collision/vertices" % u.index,
                      grade=provenance.OBS, claim="psw.collision",
                      editability=spans_mod.EDITABLE,
                      detail="%d vertices" % nv)
            if npoly and pp:
                claim(u.offset + pp, npoly * _COLL_POLY,
                      "psw/unit[%d]/collision/polygons" % u.index,
                      grade=provenance.OBS, claim="psw.collision",
                      editability=spans_mod.EDITABLE,
                      detail="%d polygons" % npoly)
            if u.collision_tree:
                sector = u.collision_sector(world)
                if sector is not None and sector.tree is not None:
                    t = sector.tree
                    # **Ask the owner for the extent, never re-derive it.** A
                    # hand-rolled `header + branches*16 + leaves*4` was wrong:
                    # revision B spells its leaves *inside* the branch records,
                    # so adding a leaf array double-counted and the tree span
                    # ran over the next mesh record. The ledger caught it as
                    # 24,218 overlaps — which is precisely what overlaps are
                    # for. `model.collision.tree_bytes` is the encoder, so its
                    # length is the extent by construction.
                    try:
                        extent = len(_collision_mod.tree_bytes(
                            sector, u.collision_tree, world.endian))
                    except Exception:                       # noqa: BLE001
                        extent = 0
                    claim(u.offset + u.rel(u.collision_tree), extent,
                          "psw/unit[%d]/collision/tree" % u.index,
                          grade=provenance.OBS, claim="psw.collision",
                          editability=spans_mod.DERIVED,
                          detail="RpCollBSPTree %s, %d branches, %d leaves"
                                 % (t.revision, len(t.branches), len(t.leaves)))

        if lay.generation == BURNOUT1_GEN and world.platform == "gc":
            for offset, length, what in world.other_spans():
                claim(offset, length, "psw/%s" % what, grade=provenance.OBS,
                      claim="psw.gx", editability=spans_mod.DERIVED)
        return led.seal(reason=spans_mod.NOT_MODELLED, owner="psw/(unmodelled)")

    # -- the writer ----------------------------------------------------------
    def _xbox_instance_spans(self, world, unit, counts, claim):
        """The instance bytes of one Xbox unit: records, matrices, boxes."""
        from . import pssxbox
        for u, kind, table, n in world._instance_tables(counts):
            if u is not unit or not table \
                    or table + n * pssxbox.INFO_SIZE > u.size:
                continue
            label = "psw/unit[%d]/%sd" % (u.index, kind)
            claim(u.offset + table, n * pssxbox.INFO_SIZE, label,
                  grade=provenance.OBS, claim="psw.instances",
                  editability=spans_mod.DERIVED,
                  detail="%d x PSSInstanceInfo, 12 bytes each" % n)
            for k in range(n):
                count, matrices, boxes = pssxbox.info(
                    world.blob, u.offset + table + k * pssxbox.INFO_SIZE)
                if count <= 0:
                    continue
                for name, at, size in (
                        ("matrices", matrices, pssxbox.MATRIX_SIZE),
                        ("boxes", boxes, pssxbox.BOX_SIZE)):
                    if at and at + count * size <= u.size:
                        claim(u.offset + at, count * size,
                              "%s[%d]/%s" % (label, k, name),
                              grade=provenance.OBS, claim="psw.instances",
                              editability=spans_mod.DERIVED,
                              detail="%d x %d bytes" % (count, size))

    def build(self, world, ctx=None):
        """Model → bytes, byte-exact when no collision sector was edited.

        Delegates to `codecs.pswwrite`, which owns the authoring surface and
        its refusals. The split follows `.pss`/`psswrite`: this module is
        already 3,000 lines of reader, and a writer that has to argue about
        what it may *not* do belongs beside that argument.
        """
        require_authorable(world, 'build')
        from . import pswwrite
        return pswwrite.build(self, world, ctx)

    # -- validate ------------------------------------------------------------
    def validate(self, world, ctx=None):
        from ..model.gcworldmodel import GcNative80World
        if isinstance(world, GcNative80World):
            return world.validate()
        c = Checker(self.name)
        # **`munDataSize` tiles a Generation 1 file and nothing else.** In
        # Generation 0 the units are links in a chain with texture uploads
        # between them, so they are *not* expected to sum to the file and
        # asserting it here would be a Burnout 2 oracle firing on a Burnout 1
        # file — the same defect class the Xbox port already produced twice.
        # The Generation 0 invariant is the chain's own: it terminated or
        # reached EOF, which `bin.spoolchain.walk` enforces before `parse`
        # returns, and each unit's `dataSize` agreed with its chunk size.
        if world.layout.generation == BURNOUT2_GEN:
            c.error(world.consumed == len(world.blob), "UNIT_TILING",
                    "the units consume %d of %d bytes; munDataSize does not "
                    "tile the file" % (world.consumed, len(world.blob)),
                    claim="psw.units")
        else:
            self._check_burnout1_chain(c, world)
        slots = (MAX_MESHES if world.layout.generation == BURNOUT2_GEN
                 else B1_MAX_UNIT_MATERIALS)
        wide = [u for u in world.units if u.num_meshes > slots]
        c.error(not wide, "MESH_OVERFLOW",
                "%s more than the %d mesh slots the structure holds"
                % (counted(len(wide), "unit declares", "units declare"),
                   slots), claim="psw.layout")
        decoded = world.decoded_meshes()
        undecoded = [m for m in world.meshes() if m.undecoded_reason]
        c.warn(not undecoded, "PIPELINE_NOT_MODELLED",
               "%d of %d meshes %s render data this codec does not model "
               "yet (%s)"
               % (len(undecoded), sum(len(u.meshes) for u in world.units),
                  plural(len(undecoded), "stores", "store"),
                  undecoded[0].undecoded_reason if undecoded else ""),
               claim="psw.platform")
        # **Only a DMA block can tile inexactly.** `decoded_meshes()` now
        # returns both serializations, and an indexed record has no `block` at
        # all — it is a vertex buffer plus an index list, with no VIF packets
        # to tile. Asking it this question raised `AttributeError`, which is
        # the correct outcome for a check applied to the wrong object: the fix
        # is to ask only the meshes the question is about, not to give the
        # indexed form a `block` that means nothing.
        chains = [m for m in decoded if m.block is not None]
        if world.layout.generation == BURNOUT1_GEN:
            # **The law is *fits*, not *fills*, and only on this generation.**
            # Burnout 2 states a chain's exact length in `munDataSize`, so a
            # block that does not tile it is broken. Generation 0 has no such
            # field: the extent comes from `RwResEntry.size`, which is what
            # RenderWare *allocated* before instancing wrote into it, and the
            # unused tail is legitimate. Measured on `EU2.PSW`: 2,238 of 3,327
            # blocks fill their allocation exactly and the rest leave 6 to 314
            # bytes. Demanding exactness here reported 1,089 errors about a
            # file that is fine — a Generation 1 oracle firing on Generation 0,
            # the same class as `UNIT_TILING` and `MESH_OVERFLOW` before it.
            #
            # **And the chain does state its length after all** — in the `ret`
            # tag it opens with, `16 + qwc * 16`. `bin.ps2dma` stops there now,
            # so the allocation's tail is carried rather than walked as more
            # chain: 2,456,214 bytes of slack over 9,831 blocks, and 135
            # spurious positions of 2,130,509 with it. "Fits, not fills" was
            # the right law for an extent that is an allocation, and the better
            # question is whether the chain *ended*.
            overrun = [m for m in chains if m.block.consumed > m.block.size]
            c.error(not overrun, "VIF_OVERRUN",
                    "%s: %s" % (counted(
                        len(overrun),
                        "DMA block reads past the resource entry that owns it",
                        "DMA blocks read past the resource entry that owns "
                        "them"), ", ".join(m.label() for m in overrun[:4])),
                    claim="psw.renderdata")
            loose = [m for m in chains if not m.block.terminated]
            c.error(not loose, "CHAIN_NOT_ENDED",
                    "%s reached the end of %s resource entry "
                    "without meeting a terminating tag, so the chain was "
                    "entered at the wrong offset or the entry is short: %s"
                    % (counted(len(loose), "DMA block"),
                       plural(len(loose), "its", "their"),
                       ", ".join(m.label() for m in loose[:4])),
                    claim="psw.renderdata")
        else:
            inexact = [m for m in chains if not m.block.exact]
            c.error(not inexact, "VIF_INEXACT",
                    "%s did not tile exactly: %s"
                    % (counted(len(inexact), "DMA block"),
                       ", ".join(m.label() for m in inexact[:4])),
                    claim="psw.renderdata")
        self._check_positions(c, world)
        self._check_bounds(c, world, decoded)
        self._check_materials(c, world)
        structural = sum(world.layout.header_size for _ in world.units)
        semantic = sum(m.data_size for m in decoded)
        c.unmodelled(max(0, len(world.blob) - structural - semantic),
                     "collision sectors, PVS tables and per-unit padding")
        rep = c.done()
        rep.stats["bytes_total"] = len(world.blob)
        rep.stats["bytes_structural"] = structural
        rep.stats["bytes_semantic"] = semantic
        rep.stats["units"] = len(world.units)
        rep.stats["meshes"] = sum(len(u.meshes) for u in world.units)
        rep.stats["vertices"] = world.vertex_count()
        return rep

    def _check_burnout1_chain(self, c, world):
        """The invariants a Generation 0 world states about itself.

        Three, each stated with the count it holds on, because two of them hold
        on nearly all of the corpus rather than all of it — and the exceptions
        are the finding, not noise to be smoothed away. Measured over the 68
        PS2 Burnout 1 world files, 14,418 units:

          * a unit's `dataSize` equals the chunk size the chain gave it --
            **14,410 of 14,418**. Two independent statements of one length, so
            a mismatch means the walk drifted or the unit is a ring slot the
            exporter left behind. The 8 that disagree are the same 8 that
            declare no collision sector.
          * `alphaMaterialOffset` equals `numVisibleMaterialsOpaque` --
            **13,966 of 14,418 (96.9%)**, which is what identifies the field as
            Burnout 2's `mcWetRoadOffset` one generation earlier: the slot at
            which the second render pass begins.
          * `pTextureList` holds **at least** `opaque + alpha` non-null entries
            -- 14,416 of 14,418. Not exactly: a PVS counts what is visible from
            this unit while the pointer list is the unit's own material set, so
            the list is the larger of the two and an equality check on it was
            wrong. Recorded because the equality *was* asserted first and 101
            units in one file falsified it immediately.
        """
        blob, e, lay = world.blob, world.endian, world.layout
        drift = []
        for u in world.units:
            declared, = struct.unpack_from(e + "I", blob,
                                           u.offset + lay.data_size)
            if declared != u.size:
                drift.append((u.index, declared, u.size))
        c.warn(not drift, "CHAIN_DRIFT",
               "%d of %d units %s a dataSize that is not the chain's "
               "chunk size, e.g. unit %s"
               % (len(drift), len(world.units),
                  plural(len(drift), "declares", "declare"),
                  drift[0] if drift else ""),
               claim="psw.units")
        # **The ring is the number of distinct DESTINATIONS, not of units.**
        # `CSpoolBuffer::GetWorldUnit` resolves `i % mNumStreamUnits`, so many
        # chunks share one slot over the length of a lap; counting units gives
        # the chunk count and says nothing about the ring.
        slots = len({u.pointer_base for u in world.units})
        c.note("SPOOL_RING",
               "%d unit loads from the chain into %d distinct slots "
               "(CSpoolBuffer::Init compiles in %d one-player / %d two-player)"
               % (len(world.units), slots, _SPOOL_RING_1P, _SPOOL_RING_2P),
               claim="psw.units")
        short = [u for u in world.units
                 if u.texture_pointers
                 and len(u.material_indices) <
                 u.wet_road_offset + u.num_bloom_materials]
        c.warn(not short, "PVS_MATERIAL_COUNT",
               "%d of %d units %s fewer non-null texture pointers than "
               "numVisibleMaterialsOpaque + numVisibleMaterialsAlpha needs"
               % (len(short), len(world.units),
                  plural(len(short), "holds", "hold")), claim="psw.materials")

    def _check_materials(self, c, world):
        """`manMatIndices` must be usable as indices, and nothing more.

        The codec cannot check them *against* anything: the array they index
        lives in the sibling `.pss` and a codec that opened it would be reading
        storage from Layer 2. So this checks the property the file can be held
        to on its own — an index is non-negative — and the cross-file bound is
        checked where the join is made, in `knowledge.relations_asset`.
        """
        negative = [(u.index, i) for u in world.units
                    for i in u.material_indices if i < 0]
        c.error(not negative, "MATERIAL_INDEX_NEGATIVE",
                "%d material index/indices are negative, e.g. unit %d -> %d; "
                "manMatIndices indexes PSSStaticWorld.mpMaterials and cannot "
                "be signed"
                % (len(negative), negative[0][0] if negative else -1,
                   negative[0][1] if negative else 0),
                claim="psw.materials")
        empty = [u for u in world.units if not u.material_indices]
        c.warn(not empty, "NO_MATERIAL_SET",
               "%d of %d units %s surfaces are painted with"
               % (len(empty), len(world.units),
                  plural(len(empty),
                         "names no materials at all, so nothing states what its",
                         "name no materials at all, so nothing states what "
                         "their")), claim="psw.materials")

    #: A position must be a finite float, and a magnitude this large is not a
    #: coordinate under any layout a Burnout world could have. The same figure
    #: `codecs.gen2streamed` and `codecs.pcf` use.
    COORD_LIMIT = 1e6

    def _check_positions(self, c, world):
        """Is every decoded position a coordinate a viewport can frame?

        **This existed nowhere and a whole platform was quietly wrong.** A
        Burnout 2 **Xbox** world walks no DMA chain — correctly, its render
        payload is a vertex and index buffer — and its scene still decodes
        2,244 meshes and 205,845 vertices, of which **13,560 (6.6%) are not
        coordinates**. `validate()` reported `0E/0W`: every check it had was
        about the DMA path, the bounding volumes the Xbox record does not
        carry, or the materials, so nothing ever looked at the numbers.
        A user opening that build got a scene that cannot be framed and a
        report saying the file is fine.
        The Explorer must not present geometry it cannot stand behind, and
        that is what this makes executable. It is an ERROR because a structural
        bit pattern read as a float is a fact about the reader.

        (2026-10-11) Those 13,560 were the 28-byte SPECULAR elements read at
        24. An indexed mesh now has no element until the sibling `.pss` binds
        one, so on an unbound world this says so instead of checking nothing.
        """
        unbound = sum(1 for m in world.meshes() if m.vertex_buffer
                      and m.index_count and m.block is None and not m.layout)
        if unbound:
            c.note("XBOX_ELEMENT_UNBOUND",
                   "%d indexed meshes have no vertex element yet: it is chosen "
                   "by each mesh's material in the sibling .pss "
                   "(StreamedWorld.bind_material_properties), and an unbound "
                   "mesh is left out of the scene rather than guessed" % unbound,
                   claim="psw.renderdata")
        if any(u.gx is not None for u in world.units):
            # 16-bit steps from a center `read_geometry` has already held to
            # this limit; every one is a coordinate, so no scene is built.
            return
        scene = None
        try:
            scene = self.scene(world)
        except Exception:                                      # noqa: BLE001
            return
        meshes = list(getattr(scene, "meshes", ()) or ())
        if not meshes:
            return
        bad = total = 0
        for mesh in meshes:
            for v in mesh.vertices:
                total += 1
                if any(x != x or abs(x) > self.COORD_LIMIT for x in v):
                    bad += 1
        c.error(not bad, "POSITION_NOT_A_COORDINATE",
                "%d of %d decoded positions (%.2f%%) are NaN or beyond %g, so "
                "a viewport cannot frame this scene. A structural bit pattern "
                "read as a float means the render payload is being decoded at "
                "the wrong offset, stride or format for this platform"
                % (bad, total, 100.0 * bad / max(1, total), self.COORD_LIMIT),
                claim="psw.renderdata")

    def _check_bounds(self, c, world, decoded):
        """Each mesh's bounding volume against the vertices it bounds.

        Three builds wrote three different volumes, so this dispatches on what
        the file states rather than testing a prism that may not be there. The
        earlier version tested one unconditionally, which on an Aug 5 world
        would have read a bounding sphere as four corners and reported every
        mesh broken.
        """
        if not decoded:
            return
        if world.record.bound == BOUND_SPHERE:
            return self._check_spheres(c, world, decoded)
        if world.record.bound == BOUND_BOX:
            return self._check_boxes(c, world, decoded)
        if world.record.bound == BOUND_NONE:
            c.note("NO_MESH_BOUND",
                   "this build's GsPS2RenderObjectPSW is %d bytes and carries "
                   "no bounding volume, so there is nothing to check the "
                   "decoded geometry against per mesh"
                   % world.record.size)
            return
        bad_height, bad_bounds, bad_xz = [], [], []
        for mesh in decoded:
            # **A bound check needs a bound.** The indexed record shape puts
            # its index count where PS2 puts the start of a prism, so this
            # codec deliberately reads no bound there rather than reading four
            # floats out of a count and a pointer. A mesh with no bound is
            # skipped; asserting one would be the mistake the whole Xbox
            # reader exists to avoid.
            if mesh.bound == BOUND_NONE or not (mesh.prism or mesh.sphere):
                continue
            pts = _positions(world, mesh)
            if not pts:
                continue
            ys = [p[1] for p in pts]
            tol = _tolerance(ys)
            if abs((max(ys) - min(ys)) - mesh.height) > tol:
                bad_height.append(mesh)
            base_y = mesh.prism[0][1]
            if abs(min(ys) - base_y) > tol:
                bad_bounds.append(mesh)
            # Scaled to x/z, which run ~50x larger than y on a track, not to
            # the y tolerance computed above.
            prism = bounds.Prism(mesh.prism)
            xztol = _tolerance([v for p in pts for v in (p[0], p[2])])
            if not all(prism.contains_xz(p, xztol) for p in pts):
                bad_xz.append(mesh)
        # A warning and not an error, because the corpus says the x/z relation
        # is close but not exact. The height and base-plane relations above are
        # exact everywhere and carry the claim; this one is the exporter's
        # bound being slightly loose, and one PS2 mesh — FWYS unit15/mesh4,
        # the same geometry reused as REVERSE unit1/mesh8 — sits 0.033 world
        # units outside its own quad. Vertices there are full float32 with
        # gaps down to 3e-5, so that is not rounding. Grading it ERROR would
        # mean either failing a shipped file or widening the tolerance until
        # it stopped meaning anything.
        c.warn(not bad_xz, "PRISM_XZ",
               "%d of %d meshes %s own prism in x/z (%s)"
               % (len(bad_xz), len(decoded),
                  plural(len(bad_xz), "decodes vertices just outside its",
                         "decode vertices just outside their"),
                  ", ".join(m.label() for m in bad_xz[:3])),
               claim="psw.prism")
        c.error(not bad_height, "PRISM_HEIGHT",
                "%d of %d meshes %s to a y-extent that disagrees with "
                "the prism height in the record (%s)"
                % (len(bad_height), len(decoded),
                   plural(len(bad_height), "decodes", "decode"),
                   ", ".join(m.label() for m in bad_height[:3])),
                claim="psw.prism")
        c.error(not bad_bounds, "PRISM_BASE",
                "%d of %d meshes %s below the prism's base plane (%s)"
                % (len(bad_bounds), len(decoded),
                   plural(len(bad_bounds), "decodes", "decode"),
                   ", ".join(m.label() for m in bad_bounds[:3])),
                claim="psw.prism")

    def _check_boxes(self, c, world, decoded):
        """Each GameCube mesh against the oriented box the unit gives it."""
        outside, worst = [], 0.0
        # A Burnout 1 file streams each unit up to four times; once is enough.
        for mesh in decoded:
            unit = world.units[mesh.unit]
            box = (unit.gx.box(world.blob, mesh.gx)
                   if mesh.gx is not None and unit.repeat_of is None else None)
            pts = _positions(world, mesh) if box else ()
            if not pts:
                continue
            far = gxworld.outside_box(box, pts)
            worst = max(worst, far)
            if far > GX_BOX_TOLERANCE:
                outside.append(mesh)
        for unit in world.units:
            if unit.gx is not None:
                unit.gx.release()
        c.warn(not outside, "BOX_CONTAINMENT",
               "%d of %d meshes %s vertices up to %.3f outside %s own "
               "bounding box (%s)"
               % (len(outside), len(decoded),
                  plural(len(outside), "decodes", "decode"), worst,
                  plural(len(outside), "its", "their"),
                  ", ".join(m.label() for m in outside[:3])),
               claim="psw.gx")

    def _check_spheres(self, c, world, decoded):
        """The Aug 5 bounding sphere against the geometry it encloses.

        Two relations, and the second is the stronger one. **Containment** says
        no vertex is outside — true of any valid bound, however loose.
        **Tightness** says the radius is the greatest distance from the center
        to a vertex, exactly: measured over all 39,651 Aug 5 meshes the ratio
        is 1.000000 with no spread at all, so the exporter wrote the minimal
        enclosing radius. A vertex format that were merely close would satisfy
        containment and miss tightness, which is why both are graded ERROR.
        """
        loose, outside = [], []
        for mesh in decoded:
            pts = _positions(world, mesh)
            if not pts or not mesh.sphere:
                continue
            cx, cy, cz, radius = mesh.sphere
            if radius <= 0.0:
                outside.append(mesh)
                continue
            far = max(math.sqrt((p[0] - cx) ** 2 + (p[1] - cy) ** 2
                                + (p[2] - cz) ** 2) for p in pts)
            tol = _tolerance([radius, far])
            if far - radius > tol:
                outside.append(mesh)
            elif abs(far - radius) > tol:
                loose.append(mesh)
        c.error(not outside, "SPHERE_CONTAINMENT",
                "%d of %d meshes %s own bounding sphere (%s)"
                % (len(outside), len(decoded),
                   plural(len(outside), "decodes vertices outside its",
                          "decode vertices outside their"),
                   ", ".join(m.label() for m in outside[:3])),
                claim="psw.boundvolume")
        c.error(not loose, "SPHERE_TIGHTNESS",
                "%d of %d meshes %s to a radius smaller than the one "
                "the record states, so the sphere is not the minimal "
                "enclosing sphere of this decode (%s)"
                % (len(loose), len(decoded),
                   plural(len(loose), "decodes", "decode"),
                   ", ".join(m.label() for m in loose[:3])),
                claim="psw.boundvolume")

    def cross_check(self, world, static):
        """Compare the unit tiling with the table the sibling `.pss` holds.

        Two files written by the same tool describing the same cut of the same
        world. Agreement is evidence about both; a mismatch is worth reporting
        loudly, which is why this is a real check and not a comment.
        """
        from ..model.gcworldmodel import GcNative80World
        if isinstance(world, GcNative80World):
            world.refuse_metadata('static stream table cross-check')
        table = static.stream_table(two_player=world.two_player)
        if not table:
            return None
        ours = [(u.offset, u.size) for u in world.units]
        return {"pss_units": len(table), "psw_units": len(ours),
                "identical": table == ours,
                "first_mismatch": next((i for i, (a, b)
                                        in enumerate(zip(table, ours))
                                        if a != b), None)}

    def cross_check_track(self, world, track, tolerance=0.0):
        """Does the sibling `.bgd`'s *logical* track lie in this world?

        The milestone question, and the one the two files can answer between
        them without any help. `.bgd` states where the road is — the node
        graph and the four starting-grid slots, in world space. `.psw` states
        where the *scenery* is, cut into hulls the engine pages in by position.
        Nothing is shared between them: different exporters, different files,
        different codecs in this package, not one constant in common. If the
        two agree on where the track is, both decodes are right about the
        coordinate frame, and the logical and visual worlds are one world.

        Two directions, because they fail differently:

          * **starts** — every grid slot must be inside some hull. The car is
            placed there before the first frame, so a slot outside every hull
            would be a spawn into unloaded space. This is the strict test: full
            3D, and no tolerance is needed on any shipped track.
          * **hulls** — every hull should contain road. A hull with no node in
            it would be scenery the player can never reach.

        The reverse — every *node* inside some hull — is deliberately **not**
        an invariant, and the data says why. A city's long and short routes
        ship the same node graph but stream different hulls, so a short track
        legitimately carries nodes its own world never loads. `nodes_inside`
        is reported as a measurement, not graded as a pass.
        """
        from ..model.gcworldmodel import GcNative80World
        if isinstance(world, GcNative80World):
            world.refuse_metadata('logical track hull cross-check')
        hulls = [h for h in (u.hull() for u in world.units) if h is not None]
        if not hulls:
            return None
        starts = [p for p in track.start_positions if any(p[:3])]
        start_margins = [bounds.best_margin(hulls, p) for p in starts]
        nodes_in = sum(1 for n in track.nodes
                       if bounds.contains_any(hulls, n, tolerance))
        hulls_on_road = sum(1 for h in hulls
                            if any(h.contains_xz(n, tolerance)
                                   for n in track.nodes))
        return {
            "hulls": len(hulls),
            "hulls_on_road": hulls_on_road,
            "starts": len(starts),
            "starts_inside": sum(1 for m in start_margins if m >= -tolerance),
            "worst_start_margin": min(start_margins) if start_margins else None,
            "nodes": len(track.nodes),
            "nodes_inside": nodes_in,
        }

    # -- outline -------------------------------------------------------------
    #: The engine's own names, per generation. **A tree that calls a Burnout 1
    #: file's structures `PSWStreamedUnit` is publishing a false statement to
    #: every reader of the Explorer**, which is why these are looked up rather
    #: than written into the format strings.
    _NAMES = {
        BURNOUT2_GEN: ("Burnout 2 streamed world", "PSWStreamedUnit",
                       "mBBox : PSW3DBox", "mCollisionUnit",
                       "mPVS : PSWStreamPVS", 1772,
                       "GsPS2RenderObjectPSW"),
        BURNOUT1_GEN: ("Burnout 1 streamed world", "SRCWorldUnitTag",
                       "bbox : SRC3DBoxTag", "collisionUnit",
                       "PVS : StreamPVS", 2200, "RpMesh"),
    }

    def outline(self, world, ctx=None):
        from ..model.gcworldmodel import GcNative80World
        if isinstance(world, GcNative80World):
            return world.outline()
        gen = world.layout.generation
        title, _unit, _bbox, _coll, _pvs, _pvs_size, record = self._NAMES[gen]
        root = OutlineNode(
            title, kind=outline_mod.CONTAINER,
            size=len(world.blob), offset=0, grade=provenance.OBS,
            detail="%d units, %d meshes, %s; %s (%d B), %s %d B with %s"
                   % (len(world.units), sum(len(u.meshes) for u in world.units),
                      "big-endian" if world.endian == ">" else "little-endian",
                      world.layout.name, world.layout.header_size,
                      record, world.record.size,
                      "no bounding volume" if world.record.bound == BOUND_NONE
                      else "a bounding " + world.record.bound))
        for unit in world.units:
            root.add(self._unit_node(world, unit))
        return root

    def _unit_node(self, world, unit):
        gen = world.layout.generation
        (_t, unit_name, bbox_name, coll_name, pvs_name, pvs_size,
         _record) = self._NAMES[gen]
        node = OutlineNode(
            "%s %s" % (unit_name, unit.label()), kind=outline_mod.CONTAINER,
            size=unit.size,
            offset=unit.offset, grade=provenance.OBS,
            detail="%d meshes, %d verts, %d collision polys"
                   % (unit.num_meshes, unit.vertex_count(),
                      unit.collision.get("num_polys", 0)))
        node.add(OutlineNode(bbox_name, kind=outline_mod.LEAF,
                             size=64,
                             offset=unit.offset + world.layout.bbox,
                             grade=provenance.OBS,
                             detail=_fmt_corner(unit.bbox[0]) if unit.bbox
                             else ""))
        node.add(OutlineNode(
            "%s : SRCCollisionSector" % coll_name,
            kind=outline_mod.CONTAINER, size=48,
            offset=unit.offset + world.layout.collision, grade=provenance.OBS,
            detail="%d verts, %d polys" % (unit.collision["num_vertices"],
                                           unit.collision["num_polys"])))
        pvs = OutlineNode(
            pvs_name, kind=outline_mod.CONTAINER, size=pvs_size,
            offset=unit.offset + world.pvs_offset, grade=provenance.OBS,
            detail="sees %s, uses %s"
                   % (counted(unit.num_visible_units, "unit"),
                      counted(len(unit.material_indices), "material")))
        if gen == BURNOUT1_GEN:
            pvs.add(OutlineNode(
                "pTextureList", kind=outline_mod.LEAF,
                size=4 * B1_MAX_UNIT_MATERIALS,
                offset=unit.offset + world.pvs_offset + B1_PVS_TEXTURE_LIST,
                grade=provenance.OBS, claim="psw.materials",
                detail=("%d non-null RwTexture pointers into this build's "
                        "texture buffer. Burnout 2 replaced this array with "
                        "manMatIndices, which indexes the sibling .pss instead "
                        "-- the same mechanism with the indirection moved out "
                        "of the unit" % len(unit.material_indices))
                       if unit.material_indices
                       else "this unit names no textures"))
        else:
            pvs.add(OutlineNode(
                "manMatIndices", kind=outline_mod.LEAF,
                size=4 * len(unit.material_indices),
                offset=unit.offset + world.pvs_offset + OFF_PVS_MAT_INDICES,
                grade=provenance.OBS, claim="psw.materials",
                detail=("indexes the sibling .pss's mpMaterials: %s%s"
                        % (", ".join(str(i) for i in unit.material_indices[:12]),
                           " ..." if len(unit.material_indices) > 12 else ""))
                       if unit.material_indices
                       else "this unit names no materials"))
        node.add(pvs)
        for mesh in unit.meshes:
            node.add(self._mesh_node(world, mesh))
        return node

    def _mesh_node(self, world, mesh):
        # **The label names the pipeline only where the file states one.**
        # `mePipelineID` is serialized on Xbox (85,292 of 85,292 valid) and not
        # on PS2 or GameCube (claim `psw.pipeline_unset`), so an unconditional
        # heading published uninitialized memory as a decoded field — 64% of
        # PS2's read `pipeline3212836864`. `pipeline_name` returns "" for a
        # value outside the enum, so this needs no platform test: the value
        # decides, which is also why it keeps working if a build is found that
        # writes the field on a platform this census has not seen.
        # Corrected 2026-11-12 (B2X-0008): on Xbox the word is the vertex
        # buffer's D3D reference count, so the pipeline name an Xbox mesh
        # gets here rests on a reading the executable does not support. The
        # PS2 rule is unaffected.
        named = mesh.pipeline_name
        node = OutlineNode(
            "mesh[%d] %s%s"
            % (mesh.index, "GX draw record" if mesh.gx is not None
               else "GsPS2RenderObjectPSW", " " + named if named else ""),
            kind=outline_mod.CONTAINER, size=world.record.size,
            offset=mesh.record_offset, grade=provenance.OBS,
            detail="%d verts, %s" % (mesh.vertex_count() or 0,
                                     _fmt_bound(mesh)))
        if mesh.undecoded_reason:
            node.add(OutlineNode("render data", kind=outline_mod.RAW,
                                 size=mesh.data_size, offset=mesh.data_offset,
                                 grade=provenance.UNK,
                                 detail=mesh.undecoded_reason))
            return node
        if mesh.gx is not None:
            node.add(OutlineNode("GX display list", kind=outline_mod.LEAF,
                                 size=mesh.data_size, offset=mesh.data_offset,
                                 grade=provenance.OBS,
                                 detail="%s vertices, material %s"
                                        % (mesh.gx.vertices,
                                           mesh.material_name
                                           or mesh.gx.material)))
            return node
        if mesh.block is None:
            node.add(OutlineNode(
                "vertex + index buffers", kind=outline_mod.LEAF,
                size=mesh.index_count * 2, offset=mesh.index_buffer,
                grade=provenance.OBS,
                detail=("%d indices into a %d-byte %s element"
                        % (mesh.index_count, mesh.stride, mesh.layout)
                        if mesh.layout else
                        "%d indices; element unbound (%s)"
                        % (mesh.index_count, mesh.layout_refusal
                           or "the sibling .pss materials were not bound"))))
            return node
        node.add(OutlineNode("DMA chain", kind=outline_mod.LEAF,
                             size=mesh.data_size, offset=mesh.data_offset,
                             grade=provenance.OBS,
                             detail=ps2mesh.describe(mesh.block)))
        return node

    # -- previews ------------------------------------------------------------
    def previews(self, world, ctx=None):
        """Every facet this codec decoded, including the one it used to hide.

        **A codec may not decode something and then not offer it.** `parse`
        has held a Generation 0 world's rasters in `world_textures` since the
        texture arena was found, `trackexport` merged them into the bundle, and
        Blender drew them -- and this method returned `SCENE` and `EXTENTS`
        only, so the Explorer's Image tab showed nothing for a file holding 231
        decoded textures. The same defect class as a `sniff()` refusing what
        `parse()` reads: the knowledge was there and one surface did not report
        it.
        """
        from ..model.gcworldmodel import GcNative80World
        if isinstance(world, GcNative80World):
            return {preview.SCENE: world.scene()}
        out = {}
        scene = self.scene(world)
        if scene.meshes:
            out[preview.SCENE] = scene
        volumes = self.extents(world)
        if volumes:
            out[preview.EXTENTS] = volumes
        images = self.images(world)
        if images:
            out[preview.IMAGE] = images
        return out

    def images(self, world, ctx=None):
        """The world's own streamed rasters, in name order.

        Generation 1 keeps its world textures in the sibling `.pss` and this
        returns nothing for one, which is correct rather than a gap — the
        rasters belong to that file and `pss.images` offers them there.
        """
        from ..model.gcworldmodel import GcNative80World
        if isinstance(world, GcNative80World):
            world.refuse_metadata('texture decoding')
        tracks = getattr(world, "world_textures", None) or {}
        return [tracks[name] for name in sorted(tracks)]

    def extents(self, world):
        """Every stream unit's hull, plus the bounding prism of each mesh whose
        render data could not be decoded.

        The unit hulls are the honest answer for a platform whose render data
        the SDK does not model. On GameCube not one of the 2,244 meshes yields a
        vertex, and yet all 78 unit hulls decode to *exactly* the coordinates
        the PS2 file states — same corners, same heights, same `mnHullID` --
        so the track's footprint in world space is fully recovered even where
        its surfaces are not.

        **A hull is drawn only for a unit that produced no surface.** On PS2 all
        78 units decode, so none is drawn: 78 hulls over 164,683 triangles hid
        the entire track behind its own bounding boxes, which is the same
        mistake in the opposite direction. The rule is one sentence and it holds
        for both platforms without either being named — draw the bound where
        there is nothing better to draw.

        A per-mesh prism is drawn only where the mesh's **record** decoded and
        only its payload did not — which is to say `mePipelineID` is one of the
        eight the engine defines. Where the record base itself is wrong, nothing
        in the record can be trusted, prism included, and the mesh contributes
        only to its unit's hull.

        That rule is what excludes the GameCube per-mesh prisms, and it is not a
        platform test. Measured: GameCube mesh records report pipeline ids like
        3,300,084,608 against a range of 0–7, their prism corners are not
        coplanar (a prism base always is), 121 of the 128 that *are* coplanar are
        four copies of the origin, and no constant offset within +/-64 bytes
        makes any of them planar — 3 hits in 671 records tested. The GameCube
        render record has a layout the project has not documented. The 78 unit
        hulls, by contrast, decode to *exactly* the coordinates the PS2 file
        states — same corners, same heights, same `mnHullID` — so the track's
        footprint in world space is fully recovered even though its surfaces are
        not.
        """
        from ..model.gcworldmodel import GcNative80World
        if isinstance(world, GcNative80World):
            world.refuse_metadata('stream/culling hulls')
        out = []
        # `places()`, not `units` — a repeated unit's hull is the same hull,
        # and drawing it three times over is the same defect the scene had.
        for unit in world.places():
            if not unit.bbox:
                continue
            # **"Produced no surface", not "produced no render surface".**
            # Written as the first test only, this drew all 166 hulls over a
            # Generation 0 world whose collision surface *is* on screen — the
            # 78-hulls-over-164,683-triangles mistake, in a generation the
            # sentence above already covered and the code did not. A unit that
            # contributes a mesh of any kind has something better drawn.
            if any(m.block is not None or m.layout or m.gx is not None
                   for m in unit.meshes):
                continue                # its surfaces are on screen already
            if world.layout.generation == BURNOUT1_GEN \
                    and unit.collision_sector(world) is not None:
                continue                # its collision surface is on screen
            base = [c[:3] for c in unit.bbox]
            if not _is_prism_base(base):
                continue                # not a prism base; do not draw a guess
            out.append(preview.VolumeTrack.prism(
                "unit %d (hull %d)" % (unit.index, unit.hull_id), base,
                unit.height, role="stream unit", grade=provenance.OBS,
                note="mBBox of PSWStreamedUnit %d: %s, hull id %d"
                     % (unit.index, counted(unit.num_meshes, "mesh", "meshes"),
                        unit.hull_id)))
        for mesh in world.meshes():
            if mesh.block is not None or not mesh.prism:
                continue
            if mesh.pipeline not in PIPELINES:
                continue                # the record base is wrong, not just
                                        # the payload — trust none of it
            base = [c[:3] for c in mesh.prism]
            if not _is_prism_base(base):
                continue
            out.append(preview.VolumeTrack.prism(
                mesh.label(), base, mesh.height, role="undecoded mesh",
                grade=provenance.OBS,
                note="bounding prism only: %s" % mesh.undecoded_reason))
        return out

    def scene(self, world, materials=None, material_properties=None, draw_states=None):
        """The world's triangles, each carrying the material slot it draws with.

        `material_properties` (the sibling `.pss`'s `mxProperties`, by
        material index) binds each indexed mesh's vertex element first; see
        `StreamedWorld.bind_material_properties`. **An indexed mesh with no
        bound element is left out** rather than read through an assumed one
        (2026-10-11): a bare `scene(world)` on an unbound Xbox world therefore
        carries no indexed geometry, and `knowledge.resolve.textured_world_scene`
        is the call that binds.

        This used to pass `[mesh.pipeline_name]`, and every consumer downstream
        believed it: `knowledge.resolve` reported 1,213 materials `missing` for
        one track, each one a texture called `PRELITWORLD` or `pipeline526088`
        that nothing could ever hold. Two separate faults, and either alone is
        enough to stop naming a material this way.

        **A pipeline is render state, not a texture** — the rule `codecs/rcx.py`
        already follows, applied here at last.

        **And on PS2 and GameCube the field is not even set** (claim
        `psw.pipeline_unset`): PS2 holds a valid enum value on 0.02-0.06% of
        render objects in every build, GameCube on 0.00%, so those names were
        manufactured out of uninitialized memory. Xbox writes it on 85,292 of
        85,292 — and it is still not a texture there, which is why this is
        unconditional rather than a platform test.

        **What the file does state is the material SLOT, and that is what goes
        here.** `mesh_materials()` resolves `maPVSlist` exactly as
        `CStreamedWorld::RenderWorld` does, so a mesh's material is an index
        into the sibling `.pss`'s `mpMaterials` — a number, not a name. This
        emits it as `material<n>` and stops there, because turning that index
        into `PSSMaterial.mpTexture`'s name is a **cross-file** join and
        therefore `knowledge.relations_asset`'s job, not a codec's.

        `materials` is how a caller that has already opened the sibling `.pss`
        supplies the real names, positionally by material index — and **only
        then does a mesh get a material name**. Without it the scene stays
        unnamed, because a name this codec could invent on its own would be a
        slot number dressed as a material, and `knowledge.resolve` would report
        107 of 107 bindings `missing` for a world whose textures all decode.
        The assignment itself is always available through `mesh_materials()`;
        what is withheld is a *name*, not the knowledge.

        A mesh no slot names is **not** given the material its own pointer
        names — 18 of APTL's 2,244 — because binding it would be exactly the
        fabrication `mePipelineID` already cost this project. It is given a
        material whose *name states the refusal* instead (`UNBOUND_PREFIX`),
        which is a different act: `unbound:APT_Plane_Wnds` asserts nothing
        about how the surface draws and says which texture the unusable
        pointer named. Leaving it with no material at all was the previous
        behavior and it reached Blender as `DefaultMaterial` white --
        indistinguishable from a failed import, which is how the airplane
        windows were reported as a defect (T440/T442).

        The placeholder is only produced when `materials` is present. Without
        the sibling `.pss` nothing *could* have been bound, so every mesh would
        qualify and the name would be describing our own ignorance rather than
        the file's refusal.

        **A render mesh carries no `srcsdk.object_role`, and `SCENE_ROLES`
        holds the measurement that decided that** (register row RC-V24). The
        short version: the only word available here would be one word for
        every mesh in the file, it would move no taxonomy answer, and it would
        take the Objects tree from 81 headings to 4 on `APTL.PSW`. The unit is
        an address and it travels as the label.
        """
        from ..model.gcworldmodel import GcNative80World
        if isinstance(world, GcNative80World):
            return world.scene()
        if world.layout.generation == BURNOUT1_GEN:
            return self._burnout1_scene(world)
        scene = mesh_mod.Scene(name="streamed world")
        if material_properties is not None:
            world.bind_material_properties(material_properties)
        draws = world.mesh_draw_assignments()
        assigned = {key: value[0] for key, value in draws.items()}
        from dataclasses import replace
        from ..model.drawstate import DrawState, worn_by
        residue = ({(u, i): m for u, i, m, _r in world.material_residue()}
                   if materials else {})
        for mesh in world.decoded_meshes():
            slot = assigned.get((mesh.unit, mesh.index))
            if materials is not None and slot is not None and 0 <= slot < len(materials):
                names = [materials[slot]]
            elif (mesh.unit, mesh.index) in residue:
                names = [unbound_material_name(
                    residue[(mesh.unit, mesh.index)], materials)]
            else:
                names = []
            if mesh.block is not None:
                m = ps2mesh.build_mesh(
                    world.blob, mesh.block, world.endian,
                    name=mesh.label(), materials=names,
                    colour_carries_adc=world.colour_carries_adc)
            elif mesh.gx is not None:
                try:
                    m = gxworld.build_mesh(
                        world.blob, world.units[mesh.unit].gx, mesh.gx,
                        name=mesh.label(), materials=names)
                except gxworld.GxWorldError as exc:
                    mesh.undecoded_reason = str(exc)
                    continue
            elif not mesh.layout:
                continue                # element not bound: refused, not guessed
            else:
                # The indexed form. Same semantic object, different
                # serialization — and nothing above this line knows which,
                # which is the property that makes one importer serve both.
                # The element is the one the material's pipeline declares.
                m = xboxmesh.build_layout_mesh(
                    world.blob, mesh.vertex_buffer, mesh.index_buffer,
                    mesh.index_count, mesh.layout,
                    name=mesh.label(), materials=names)
            # Corners on one line make no face, and nothing is drawn.
            if m.triangles or m.segments:
                state = (draw_states or {}).get(slot)
                phase = draws.get((mesh.unit, mesh.index), (None, None))[1]
                m.draw_state = (replace(worn_by(state, m), render_pass=phase) if state is not None
                                else DrawState(render_pass=phase))
                if m.triangles and state is not None and state.shader == LINE_PIPELINE:
                    # The GS draws this chain as lines, vertex pair by vertex
                    # pair (`pss.DRAW_LINELIST`); GameCube and Xbox state the
                    # same wires as line lists themselves.
                    m.triangles = []
                    m.segments = [(i, i + 1)
                                  for i in range(0, len(m.vertices) - 1, 2)]
                # **No role on a render mesh, and `SCENE_ROLES` is where the
                # measurement that decided that lives** (RC-V24).
                scene.add_mesh(m)
        for unit in world.units:
            if unit.gx is not None:
                unit.gx.release()
        return scene

    def _burnout1_scene(self, world, materials=None):
        """A Generation 0 world's **rendered** surface, with collision as backup.

        **This drew the collision hull until 2026-08-04, and said so honestly
        while it did.** The docstring then read *"this is not the rendered
        track and the mesh names say so"*, because the render geometry hung off
        an `RpGeometry` whose arrays are all null. They are null because the
        geometry is *persistent*: RenderWare dropped them after instancing and
        the drawable form lives in the mesh cache. `model.rwinstance` finds it;
        `model.ps2mesh` decodes it — **the same recorded DMA chain Burnout 2
        uses**, so not one line of the decoder is Generation 0's.

        Both surfaces are still produced, and which one a unit contributes is
        decided by what that unit has rather than by a switch:

          * a unit whose meshes decoded contributes them, named `unit N mesh M`;
          * a unit with no decoded mesh falls back to `unit N collision`, which
            is a real surface at roughly the real shape;
          * a unit with neither still draws its prism through `extents()`.

        **Draw the best thing there is to draw, and label it** — unchanged;
        there is simply a better thing to draw now.
        """
        from ..model import collision as collision_mod
        from . import b1blend
        scene = mesh_mod.Scene(name="streamed world")
        materials = materials or []
        # **One copy per place.** The file re-streams each unit three or four
        # times for the DVD head's benefit (`StreamedWorld._mark_repeats`);
        # drawing them all put roughly three and a half copies of every
        # Burnout 1 track on top of each other, which is what an exported
        # `EU2` looked like until 2026-08-05: 355,531 triangles where the
        # track has 102,000.
        for unit in world.places():
            drew = False
            for mesh in unit.meshes:
                if mesh.gx is not None:
                    # A GameCube record with no texture is one the game never
                    # draws (`codecs.b1gcworld`), so it is not drawn here.
                    if mesh.material_name:
                        try:
                            scene.add_mesh(unit.gx.mesh(
                                world.blob, mesh.gx, mesh.label(),
                                [mesh.material_name]))
                            drew = True
                        except gxworld.GxWorldError as exc:
                            mesh.undecoded_reason = str(exc)
                    continue
                if mesh.block is None or not b1blend.is_drawn(world, unit,
                                                               mesh):
                    continue
                # **The name the mesh's own material states**, resolved
                # through the spool chain. The positional `materials` list is
                # Generation 1's join and has nothing to say here.
                names = ([mesh.material_name] if mesh.material_name
                         else [])
                m = ps2mesh.build_mesh(
                    world.blob, mesh.block, world.endian,
                    # `MeshRecord.label()` owns a mesh's name. This spelled it
                    # `unit0 mesh0` while every Generation 1 surface spelled
                    # the same mesh `unit0/mesh0`, so the Objects tree could
                    # not join a Generation 0 world to its own triangles and a
                    # Blender import named Burnout 1 objects unlike Burnout 2's.
                    name=mesh.label(),
                    materials=names,
                    # RenderWare's stock pipeline instanced this, not
                    # Criterion's `_PW2InstanceCode*` — which Burnout 1's
                    # DWARF does not declare at all. See `ps2mesh.adc_flags`.
                    # The property is the owner; this branch is already inside
                    # the Generation 0 scene, so it reads False here.
                    colour_carries_adc=world.colour_carries_adc)
                # As in `scene`: no face, nothing drawn.
                if m is not None and (m.triangles or m.segments):
                    scene.add_mesh(m)                   # no role: SCENE_ROLES
                    drew = True
            if unit.gx is not None:
                unit.gx.release()
            if drew:
                continue
            sector = unit.collision_sector(world)
            if sector is None or not sector.polys:
                continue
            m = collision_mod.to_mesh(sector, "unit%d collision" % unit.index)
            if m.vertices:
                # **The one place the two surfaces differ, and it was only in
                # the name** (RC-V24). `unit N collision` is a stand-in at
                # roughly the right shape, not the track's rendered surface,
                # and a consumer had to parse the label to know it.
                index = scene.add_mesh(m)
                scene.place(index, None, m.name,
                            mesh_extras={"srcsdk.object_role":
                                         SCENE_ROLE_COLLISION})
        from . import b1shared
        b1shared.add_to_scene(scene, world)
        scene.material_alpha.update(getattr(world, "material_alpha", None)
                                    or {})
        if world.platform == "ps2":
            scene.material_alpha.update(b1blend.material_alpha(
                world, {n for m in scene.meshes if m.name.startswith("instance")
                        for n in m.materials}))
        return scene

    def authoring_refusal(self, model, operation='build'):
        from .pswpolicy import authoring_refusal
        return authoring_refusal(model, operation)

    from .pswpolicy import WRITER_SCOPE as writer_scope

    def operation_refusal(self, world, operation):
        from .pswpolicy import operation_refusal
        return operation_refusal(world, operation)

    def capability_overrides(self, world, report=None, previews=None):
        from .pswpolicy import capability_overrides
        return capability_overrides(world, report, previews)

    def ledger_for(self, world):
        from .pswpolicy import is_geometry_world
        return provenance.Ledger(()) if is_geometry_world(world) else self.ledger()


# ---- helpers ---------------------------------------------------------------
def _record_span(offsets):
    """Bytes between consecutive `mpObjects[]` entries, or None.

    The unit's own statement of how large a render record is: the offsets are
    where the records sit, so the gap between neighbors is the room each one
    has. The *minimum* positive gap is taken because the last record in a unit
    is followed by whatever the unit puts after its records, which is not a
    record and would inflate the answer.

    Returns None when there are fewer than two usable offsets and the file
    therefore says nothing.
    """
    live = sorted(o for o in offsets if o)
    gaps = [b - a for a, b in zip(live, live[1:]) if b > a]
    return min(gaps) if gaps else None


def _is_prism_base(corners):
    """Are these four corners the base of a bounding prism the file states?

    Two properties, both of which a real base has and neither of which needs to
    know which platform wrote it:

    **Coplanar in y.** The prism rises from a flat base, so all four corners
    share one y. Verified on 1,595 of 1,595 PS2 units and 1,595 of 1,595
    GameCube units.

    **Non-zero footprint.** A base whose corners coincide bounds nothing. This
    is what excludes the GameCube per-mesh prisms, and the exclusion is not
    cosmetic: 121 of the 128 that pass the coplanarity test are four copies of
    the origin, and drawing them would put a point 1,500 units away from the
    track and reframe the whole view around it.
    """
    if len(corners) < BBOX_CORNERS:
        return False
    corners = corners[:BBOX_CORNERS]
    if len(set(round(c[1], 3) for c in corners)) != 1:
        return False
    xs = [c[0] for c in corners]
    zs = [c[2] for c in corners]
    return (max(xs) - min(xs)) > 0.0 and (max(zs) - min(zs)) > 0.0


def _signed32(v):
    return v - (1 << 32) if v & 0x80000000 else v


def _peek_sizes(blob):
    """What each candidate layout reads as unit 0's length, for the refusal."""
    out = []
    for lay in LAYOUTS:
        if len(blob) < lay.data_size + 4:
            out.append("%s: the file is too short to hold the field" % lay.name)
        else:
            out.append("%d bytes at +%d (%s)"
                       % (struct.unpack_from("<I", blob, lay.data_size)[0],
                          lay.data_size, lay.name))
    return "; ".join(out)


#: `core.identify.WINDOW`: a blob of exactly this length may be a window onto
#: a larger file, on which "the chain lands on the last byte" proves nothing.
_SNIFF_WINDOW = 1 << 16


def _tiling(blob):
    """`(endian, layout)` under which `munDataSize` tiles the file, or None.

    Decisive rather than heuristic, and the reason neither a GameCube world nor
    a prototype has to be recognized by where it came from: only one byte order
    and one field position make the chain of self-declared unit lengths land
    exactly on the last byte.

    **The two layouts are mutually exclusive on every file in the corpus** --
    416 Burnout 2 worlds across PS2, Xbox and GameCube, 124 of them prototype
    and demo, and not one tiles under both. So this is a measurement of the
    file, not a preference between readings.
    """
    for lay in LAYOUTS:
        if len(blob) < lay.header_size:
            continue
        for endian in ("<", ">"):
            offset = 0
            units = 0
            while offset + lay.header_size <= len(blob):
                size, = struct.unpack_from(endian + "I", blob,
                                           offset + lay.data_size)
                if size < lay.header_size or size % 16 \
                        or offset + size > len(blob):
                    break
                offset += size
                units += 1
            if units and offset == len(blob):
                return endian, lay
    return None


#: How far past `UnitLayout.pvs` a `PSWStreamPVS` may actually sit, probed in
#: this order. Zero first: it is what the DWARF states and what PS2 and Xbox
#: write.
PVS_SHIFTS = (0, 4)


def _pvs_offset(blob, endian, layout):
    """Where `PSWStreamPVS` really begins in a unit, measured from the file.

    **GameCube puts it 4 bytes later than the DWARF says**, and at the DWARF's
    offset it reads as empty — `mnNumVisibleUnits` 0, `mnNumMaterials` 0,
    `mcWetRoadOffset` -1 — which is indistinguishable from a world that
    genuinely states no materials. That silence is what made GameCube report
    **0 of 42,646** meshes assigned while PS2 and Xbox reported 99.85% from the
    same offset, and reporting it as a measurement would have been the
    unread-records mistake this codec's material census already made once.

    Probed, not branched on `ctx.platform`, and by the same standard `_tiling`
    uses: a shift is accepted only where the block is **self-consistent on
    every unit tested** — `1 <= mnNumMaterials <= 80`, `0 <= mcWetRoadOffset
    <= mnNumMaterials`, `1 <= mnNumVisibleUnits <= 40`. On `aptl.psw` the
    GameCube hit is 20 of 20 units at +4 and 0 of 20 at +0, and the value it
    finds is 17 visible units and 63 materials — identical to what PS2 and
    Xbox state for the same track.

    Returns `layout.pvs` when nothing scores, so a world that really has no PVS
    is read exactly as before rather than being fitted to a shift.
    """
    best, best_score = layout.pvs, 0
    for shift in PVS_SHIFTS:
        offset, tested, ok = 0, 0, 0
        while offset + layout.header_size <= len(blob) and tested < 20:
            size, = struct.unpack_from(endian + "I", blob,
                                       offset + layout.data_size)
            if size < layout.header_size or size % 16:
                break
            base = offset + layout.pvs + shift
            if base + OFF_PVS_MAT_INDICES + 4 > len(blob):
                break
            tested += 1
            nvis, = struct.unpack_from(endian + "i", blob,
                                       base + OFF_PVS_NUM_VISIBLE)
            nmat, = struct.unpack_from(endian + "i", blob,
                                       base + OFF_PVS_NUM_MATERIALS)
            wet, = struct.unpack_from(endian + "b", blob,
                                      base + OFF_PVS_WETROAD)
            if 1 <= nmat <= MAX_UNIT_MATERIALS and 0 <= wet <= nmat \
                    and 1 <= nvis <= 40:
                ok += 1
            offset += size
        if tested and ok == tested and ok > best_score:
            best, best_score = layout.pvs + shift, ok
    return best


def _record_layout(blob, endian, layout):
    """Which `GsPS2RenderObjectPSW` this file writes, read out of the file.

    A render record states where its own render data begins, so the **smallest
    distance from any record to its own `mpRenderData`** is how much room a
    record has — the exporter packs at least one mesh's data immediately after
    its record in every file measured. That distance is 16 on Jul 27, 32 on
    Aug 5 and the Aug 6 demo, and 80 on retail, per file and with no exceptions
    across 236 PS2 worlds.

    Xbox and GameCube put native geometry behind `mpRenderData` rather than a
    PS2 DMA chain, so the distance says nothing about the record there and is
    not a size this recognizes. Those fall back to the layout's own default
    rather than inventing a record size out of an unrelated pointer.
    """
    best = None
    offset = 0
    while offset + layout.header_size <= len(blob):
        size, = struct.unpack_from(endian + "I", blob,
                                   offset + layout.data_size)
        if size < layout.header_size or offset + size > len(blob):
            break
        num, = struct.unpack_from(endian + "i", blob,
                                  offset + layout.num_meshes)
        count = min(max(num, 0), MAX_MESHES)
        for rel in (struct.unpack_from(endian + "%dI" % count, blob,
                                       offset + layout.objects)
                    if count else ()):
            if not rel or rel + 16 > size:
                continue
            data, = struct.unpack_from(endian + "I", blob,
                                       offset + rel + OFF_MESH_DATA)
            if data > rel and (best is None or data - rel < best):
                best = data - rel
        offset += size
    return RECORD_LAYOUTS.get(best) or RECORD_DEFAULT[layout.name]


#: How far a GameCube vertex may sit outside its box before it is reported.
#: The boxes are fitted loosely: the worst real excess is under one unit.
GX_BOX_TOLERANCE = 1.0


def _positions(world, mesh):
    """Vertex positions for a bounds check, whichever form the mesh uses.

    The indexed form has no DMA block to walk — its positions are a flat
    array at a known stride — so asking `ps2mesh.batches()` for them raised
    `AttributeError` once `decoded_meshes()` began returning both
    serializations. Reading each form the way it is actually stored is the
    fix; giving the indexed form an empty block would have made the bounds
    check silently pass on every Xbox mesh.
    """
    if mesh.gx is not None and world.layout.generation == BURNOUT1_GEN:
        native = world.units[mesh.unit].gx
        try:
            found = native.primitives(world.blob, mesh.gx)
        except gxworld.GxWorldError:
            return []
        values, width = (native.values(world.blob, gxworld.POSITION),
                         len(native.slots()))
        used = set()
        for _opcode, count, at in found:
            used.update(struct.unpack_from(
                ">%d%s" % (count * width, native.index_format), world.blob,
                at)[::width])
        return [values[i] for i in used]
    if mesh.gx is not None:
        geometry = world.units[mesh.unit].gx
        slots, found = gxworld.solve_slots(world.blob, geometry, mesh.gx)
        if slots is None:
            return []
        values, width = geometry.values(world.blob, gxworld.POSITION), len(slots)
        used = set()
        for _opcode, count, at in found:
            used.update(struct.unpack_from(">%dH" % (count * width),
                                           world.blob, at)[::width])
        return [values[i] for i in used]
    if mesh.block is None:
        # An unbound indexed mesh has no element yet (`bind_material_properties`)
        # and contributes no positions rather than positions read at a guess.
        if not mesh.index_count or not mesh.layout:
            return []
        spec = xboxmesh.LAYOUTS[mesh.layout]
        return xboxmesh.positions(
            world.blob, mesh.vertex_buffer,
            max(xboxmesh.indices(world.blob, mesh.index_buffer,
                                 mesh.index_count) or [0]) + 1,
            spec["stride"], base=spec["position"])
    out = []
    for batch in ps2mesh.batches(mesh.block):
        flat = struct.unpack_from(
            world.endian + "%df" % (batch.position.num * batch.position.components),
            world.blob, batch.position.payload_offset)
        step = batch.position.components
        out.extend(flat[i * step:i * step + 3] for i in range(batch.position.num))
    return out


def _tolerance(values):
    """Absolute tolerance scaled to the magnitudes involved.

    World coordinates run to a few thousand, so a fixed epsilon would be either
    meaninglessly loose near the origin or spuriously tight far from it. This
    is float32 precision at the value's own scale.
    """
    scale = max(abs(min(values)), abs(max(values)), 1.0)
    return scale * 1e-4


def _fmt_bound(mesh):
    """The mesh's bounding volume in whatever form its build wrote."""
    if mesh.bound == BOUND_SPHERE and mesh.sphere:
        return "sphere r=%.2f at (%.1f, %.1f, %.1f)" % (
            mesh.sphere[3], mesh.sphere[0], mesh.sphere[1], mesh.sphere[2])
    if mesh.bound == BOUND_BOX:
        return "oriented bounding box"
    if mesh.bound == BOUND_PRISM and mesh.prism:
        return "prism height %.2f" % mesh.height
    return "no bounding volume in this build's record"


def _fmt_corner(v):
    return "(%.1f, %.1f, %.1f) height %.2f" % (v[0], v[1], v[2], v[3])

# ---------------------------------------------------------------------------
# Generation 0's texture arena, reached through the spool chain.
# ---------------------------------------------------------------------------
#: `RwTexture` is 96 bytes in Generation 0 and its raster follows immediately,
#: which is the self-check that makes a candidate chunk provable.
B1_TEXTURE_SIZE = 96
B1_TEXTURE_NAME = 16
B1_RASTER_SIZE = 52


def _chunk_at(world, file_offset):
    """The spool-chain chunk containing a file offset, or None."""
    if not world.chunks:
        return None
    import bisect
    starts = world._chunk_starts
    i = bisect.bisect_right(starts, file_offset) - 1
    return world.chunks[i] if i >= 0 else None


def _resolve_texture(world, address, before):
    """`(name, file offset)` of the `RwTexture` live at `address`, or None.

    Walks the chain **backward** from the referencing unit: the newest write
    to that destination wins, which is the ring's own semantics.
    """
    blob, e = world.blob, world.endian
    for chunk in reversed(world.chunks):
        if chunk.index > before:
            continue
        if not (chunk.location <= address < chunk.location + chunk.size):
            continue
        at = chunk.offset + (address - chunk.location)
        if at + B1_TEXTURE_SIZE > len(blob):
            continue
        raster, = struct.unpack_from(e + "I", blob, at)
        # The raster RenderWare allocates sits immediately behind the texture.
        # This is the whole content check and it is decisive: a stale chunk
        # fails it rather than yielding a plausible wrong name.
        if raster != address + B1_TEXTURE_SIZE:
            continue
        raw = blob[at + B1_TEXTURE_NAME:at + B1_TEXTURE_NAME + 32]
        raw = raw.split(bytes(1))[0]
        if not raw or any(c < 32 or c > 126 for c in raw):
            continue
        return raw.decode("ascii"), at


def hold_burnout1_texture(world, address, before):
    """The texture name live at `address`, its raster kept in the world."""
    found = _resolve_texture(world, address, before) if address else None
    if found is None:
        return ""
    name, at = found
    if name not in world.world_textures:
        track = _burnout1_raster(world, at, name, before)
        if track is not None:
            world.world_textures[name] = track
    return name


def _burnout1_raster(world, texture_offset, name, before):
    """The `RwRaster` behind a Generation 0 world texture, decoded to RGBA.

    **A raster states where its pixels and its CLUT are; neither is adjacent to
    it.** `cpPixels` and `palette` are live EE addresses into the same streamed
    chunk, and between the 52-byte `RwRaster` and its pixels sits the GS
    transfer packet RenderWare's PS2 driver builds — 316 bytes for a single
    level, 444 for a mip chain, which is why an adjacency assumption is not
    merely off by a constant. A second packet sits between the last mip level
    and the CLUT.

    The first implementation read pixels at `raster + 52` and the CLUT at
    `pixels + base level`, which put the CLUT **inside mip level 1** for every
    mipmapped raster and inside a transfer packet for the rest. The indices
    were close enough to stay recognizable and the colors were noise, which is
    what a wrong palette looks like and what a wrong swizzle does not.

    Settled by the GS's own alpha invariant rather than by eye: a CLUT entry's
    alpha byte is 0..0x80 (`model.pixels._alpha`, zero exceptions in 5,786
    Burnout 2 rasters). Across the **1,703** Generation 0 world rasters the
    raster's own pointer satisfies it **1,703 times** and adjacency **230** --
    and mean adjacent-pixel difference, which measures whether the result looks
    like a painted texture at all, falls from 35.31 to 12.97.
    """
    from ..model import pixels as px
    blob, e = world.blob, world.endian
    at = texture_offset + B1_TEXTURE_SIZE
    if at + B1_RASTER_SIZE > len(blob):
        return None
    width, height, depth, _stride = struct.unpack_from(e + "4i", blob, at + 12)
    pixels, palette = struct.unpack_from(e + "2I", blob, at + 4)
    if not (width and height):
        return None
    po = _address_offset(world, pixels, before)
    # A 32-bit raster has no CLUT, and says so with a null pointer: the tree
    # trunks, rails, and balconies of the 2001-09-12 prototype. They were
    # skipped, and reported as pictures no file holds (2026-12-23).
    ao = None if depth == 32 else _address_offset(world, palette, before)
    if po is None or (ao is None and depth != 32):
        return None
    # rwRASTERFORMATMIPMAP is bit 15 of the format word, and the raster keeps
    # the word's high byte at +35. Only the base level is decoded; the rest of
    # the chain is what the CLUT sits behind.
    fmt = blob[at + 35]
    try:
        rgba = px.ps2_rgba(blob, po, ao, width, height, depth)
    except Exception:                                       # noqa: BLE001
        return None
    return preview.ImageTrack(
        label=name, width=width, height=height, rgba=rgba,
        note="PS2 %d-bit %s%s, from the world's own streamed texture chunk; "
             "%s located by the raster's own pointers. "
             "Evidence claim psw.texture [OBS]."
             % (depth, "direct color" if ao is None else "indexed",
                ", mipmapped" if fmt & 0x80 else "",
                "pixels" if ao is None else "pixels and CLUT"))


def _address_offset(world, address, before):
    """File offset of a live EE address, at the moment `before` streams.

    Same ring semantics as `_resolve_texture`: the newest chunk written to that
    destination at or before the referencing unit's own chunk owns the bytes.
    """
    if not address:
        return None
    for chunk in reversed(world.chunks):
        if chunk.index > before:
            continue
        if chunk.location <= address < chunk.location + chunk.size:
            at = chunk.offset + (address - chunk.location)
            return at if 0 <= at < len(world.blob) else None
    return None


def require_authorable(world, operation='build'):
    """Refuse the read-only variant before a direct world writer mutates data."""
    from .base import NotAuthored
    reason = PswCodec().authoring_refusal(world, operation)
    if reason:
        raise NotAuthored('%s refused: %s' % (operation, reason))


def require_world_operation(world, operation):
    from ..model.gcworldmodel import UnsupportedMetadata
    reason = PswCodec().operation_refusal(world, operation)
    if reason:
        raise UnsupportedMetadata(reason)
