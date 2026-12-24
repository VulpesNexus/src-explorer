"""
srcsdk.codecs.bgvmodel — what is *inside* a `.bgv`/`.btv`.

`codecs/bgv.py` models the container: a version word, a byte order, a zlib
wrapper, an inflated length. It says, correctly and deliberately, that it
models nothing of the vehicle. This module is the other half — the payload --
and it exists because the payload turned out not to need discovering at all.

**A `.bgv` payload is `CB4VehicleData`, written out as it sits in memory.**
Criterion's own `.mdebug` in the 2005-07-14 Burnout Revenge prototype declares
that class at 8,576 bytes, and every field below is a transcription of it, not
an inference. The first read of a retail Revenge `.bgv` against those offsets
gave 8 body parts, 4 wheels, LODs 0..3, a 2.581 m object radius and a
0.989 x 0.769 x 2.285 bounding box — all at once, on the first attempt, which
is what a correct struct looks like and what a plausible guess never does.

Two relocation conventions, and this one is the easier
------------------------------------------------------
Generation 1's `.rcx` and `.TRA` are *relocated blobs*: their pointers are the
runtime addresses the exporter happened to have, and `solve_base()` has to
recover the load address from the file's own arithmetic. Generation 2 and 3
dropped that. Every pointer in a `.bgv` is an **offset, and offsets are
relative to the record that holds them** — `mpBodyObject == 0x30` in a 48-byte
`CB4VehicleLODDataBase` means "immediately after me". Nothing has to be solved
and nothing can be mis-based.

Measured rather than assumed: read record-relative, the twelve object slots of
one LOD give mesh counts of 2..5 and glass indices of -1 or 1, and the records
tile exactly — object *n*'s offset plus `12 + 16 * meshes` is object *n+1*'s.
Read field-relative instead, the same slots give mesh counts of -128 and 12 and
mesh pointers of 0x47800080. One reading is a structure and the other is noise.

The version ladder is a *format* boundary, and it is not the one on file
-------------------------------------------------------------------------
`GENERATION_BOUNDARY.md` states that "the world container, the vehicle
container and the RenderWare version are the same on both sides" of the
Generation 2 / Generation 3 line. **The vehicle container is not.** Measured
over 2,615 `.bgv`/`.btv` files that yield a version word:

    version  header  declares size at +8   builds
    0x14      5856   214 / 214             Burnout 3 demo (ps2)
    0x15      5856   220 / 220             Burnout 3 (ps2, xbox)
    0x17      5872   1176 / 1176           Burnout 3, Legends, Dominator (psp)
    0x1D      8576   0 / 324               Revenge (ps2)
    0x1F      8576   0 / 413               Revenge, Dominator (ps2)
    0x25      8720   0 / 268               Revenge (x360, big-endian, zlib)

The header size is not a constant this module carries — it is
`mapLODData[0]`, read out of each file, because the first LOD block must begin
where the header ends. It comes out at exactly one value per version, and at
**8,576 for the two PS2 Generation 3 versions, which is
`sizeof(CB4VehicleData)` to the byte**. That agreement between a number in the
debug information and a number in the data is what makes the identification a
measurement.

**0x25 is the one disagreement in the ladder**, declaring 8,720 on 268 of 268
files — 144 bytes more. It is recorded rather than explained; see
`VERSION_FAMILY`.

The split is exactly the engine generation and not the title: Dominator on PSP
is 0x17 and Dominator on PS2 is 0x1F, which is the same way round as
`GENERATION_BOUNDARY.md`'s own table. So the boundary is real and the vehicle
container *does* cross it — the documented claim that it does not was written
before anything looked inside one.

What Generation 2 and Generation 3 share
----------------------------------------
More than the header suggests. `CB4VehicleLODDataBase` (48 B),
`CB4VehicleObject` (12 B) and `CB4VehicleMesh` (16 B) are the **same records
in both generations**: a Burnout 3 `.bgv` walks the same twelve object slots,
the same `12 + 16 * n` object records and the same mesh flags, and its render
data decodes through the same `model.ps2mesh` the Generation 1 car uses.

**One thing inside those twelve words did move, and this said otherwise until
2026-08-15.** It read *"byte-identical between the two generations"*, which is
true of the sizes and false of the split: the eleven object words after
`mpBodyObject` divide **6 + 5** on Generation 2 and **8 + 3** on Generation 3.
Reading Generation 2 under Generation 3's boundary called two wheel objects
`mapBodyParts[6]` and `[7]` and drew them at the identity, which put a pair of
tires inside the body of 498 of 588 Burnout 3 cars. See
`NUM_BODY_PART_SLOTS_GEN2` for the four measurements that settle it. Only the
root header *grew*; the LOD record was re-divided.

    CB4VehicleData
      +0    mxVersionNumber
      +4    mxLoadedState
      ...   the two generations differ only here, see `_HEADER_*`
      +76   mapLODData[5]          -> CB4VehicleLODDataBase, both generations
      +96   mpTexture, and three more object pointers
      +112  the bone matrices begin

    CB4VehicleLODDataBase (48)
      +0    mpBodyObject           -> CB4VehicleObject
      +4    mapBodyParts[8]        -> CB4VehicleObject
      +36   mapWheelObject[3]      -> CB4VehicleObject

    CB4VehicleObject (12)
      +0    mn8NumMeshes
      +1    mn8GlassMeshIndex      -1 when the object has no glass
      +4    mpaMeshes              -> CB4VehicleMesh[mn8NumMeshes]
      +8    mrNormalShift

    CB4VehicleMesh (16)
      +0    mpRenderDataFirst      -> platform render data
      +4    mpRenderDataRest       -> platform render data, or 0
      +8    mx16MeshFlags
      +10   mu8Alpha1
      +11   mu8TextureIndex
      +12   mu8SourceOpacity
      +13   mu8CurrentOpacity
      +14   mu8Shininess
      +15   mu8UNUSED

What this module does not claim
-------------------------------
**The Generation 2 header past +112 is not decoded.** Generation 3's tail comes
from the `.mdebug` and is read in full; Generation 2 has no debug witness in
this corpus and guessing its offsets from Generation 3's would be exactly the
copy-a-rule-across-a-generation mistake the project keeps finding. One
candidate is recorded and graded as such: a vehicle-sized, x-symmetric
`SRCBBox` sits at **+3712** in 14 of 16 sampled 0x17 files, with six more boxes
following it at stride 32 against `mn8NumBodyParts == 6`. That is suggestive
and it is not yet a field: the box does not contain the union of the decoded
geometry, which is consistent with Generation 2's body parts being authored in
part-local space and needing `maBodyPartMatrices` — the same shape of finding
as `.TRA`'s flying parts — but nothing here has measured that.

**The object chain is PS2's, and the file is asked rather than the platform.**
Xbox, PSP and Xbox 360 payloads have the same header and the same LOD table --
`mapLODData[0]` reads 5872 on a Legends PSP file exactly as it does on a
Burnout 3 PS2 one — but their `CB4VehicleObject` / `CB4VehicleMesh` records do
**not** tile at `12 + 16 * n`, and no other pair of record sizes drawn from
{12, 16, 20, 24, 32} x {8, 12, 16, 20, 24, 32, 48} tiles either. So those
layouts are different and unmeasured.

Rather than branch on `ctx.platform`, `parse()` runs the tiling test and keeps
the objects only when they tile. That is the same discipline `.TRA` uses to
refuse GameCube: the structure is accepted because it was checked, and a
payload that fails is reported with its reason instead of yielding records of
noise. It also means a build nobody has classified still decodes if its records
happen to be PS2's.

**The writer is `codecs.bgvwrite` and it is a substituting one**: it packs
every field this module reads back out of the model and carries every other
byte. 1,145 of 1,145 supported files re-emit byte for byte. *(This paragraph
read "there is no writer" until 2026-08-15, which had been false since T406 --
a claim with no way to stay true, in the module whose reader the writer tests.)*
What it does **not** write is stated in `bgvwrite.REFUSALS`, per region and with
the reason. See `GEN23_VEHICLE_MODEL.md` for the task split.
"""
import collections
import struct

from ..bin import ps2dma
from ..bin.binio import BinaryError, OutOfBounds, IncompleteFile
from ..model import mesh as mesh_mod
from ..model import ps2mesh
from ..core.counts import counted

# ---- families --------------------------------------------------------------
#: The two payload layouts, named for the engine generation that carries them.
#: The name is a fact about the header, never about the file's extension or the
#: platform: `.bgv` and `.btv` share it, and so do PS2, Xbox, PSP and X360.
GEN2, GEN3 = "gen2", "gen3"

#: Which family each version word belongs to, and the header size that version
#: is *expected* to declare. Expected, not imposed — `parse` reads the size out
#: of `mapLODData[0]` and reports a disagreement rather than overriding it.
#: **0x25 declares 8,720, not 8,576, on 268 of 268 files.** That is 144 bytes
#: more than `sizeof(CB4VehicleData)` in the Revenge `.mdebug`, and it is the
#: only version where the two disagree. Version and platform are confounded
#: here — 0x25 occurs only on Xbox 360 and Xbox 360 occurs only at 0x25 — so
#: which of the two grew the header is not decidable from this corpus, and the
#: number is recorded rather than explained.
VERSION_FAMILY = {
    0x14: (GEN2, 5856), 0x15: (GEN2, 5856), 0x17: (GEN2, 5872),
    0x1D: (GEN3, 8576), 0x1F: (GEN3, 8576), 0x25: (GEN3, 8720),
}

#: `CB4VehicleRenderer.mauTex0Registers` is five GS `TEX0_1` values and
#: `CB4VehicleMesh.mu8TextureIndex` selects among them. **Only slot 0 belongs to
#: the vehicle.** Slots 1..4 are copied out of `gGraphicsManager` by
#: `BeginVehicleRendering` before any vehicle is looked at, from four members
#: the Revenge and Dominator `.mdebug` both name, and those four are resolved by
#: *name* out of `Data/Global.txd` by `CB4GraphicsManagerBase::Prepare`.
#:
#: Two functions written for different purposes agree on the ordering, which is
#: what makes this a reading rather than a guess: `BeginVehicleRendering` loads
#: underside/unbroken/cracked/smashed into slots 1/2/3/4, and `RenderVehicle`
#: rewrites the glass mesh's own index to 2, 3 or 4 by damage state. The corpus
#: agrees from the other end — the mesh `mn8GlassMeshIndex` names carries
#: index 2 on **5,103 of 5,103** v0x1F meshes, and no shipped file anywhere
#: carries 3 or 4, because those are written at run time.
#:
#: **This lives here rather than in `codecs.bgv` because it names what
#: `mu8TextureIndex` selects, and this module is what decodes that byte.** It
#: was in the container module until the material work needed it in
#: `model_scene`, which `bgv` calls — so importing upward would have been a
#: cycle and restating it would have been a second owner. `bgv` re-exports the
#: same objects by assignment; there is one definition and every existing
#: `bgv.TEXTURE_SLOTS` caller is unaffected.
#:
#: Full working: `Reversing/Documentation/GEN23_VEHICLE_TEXTURE_PROVENANCE.md`.
TEXTURE_SLOTS = {
    0: ("paint", "the vehicle's own skin, CB4VehicleData.mpTexture"),
    1: ("VehicleUnderside", "gGraphicsManager.mu128UndersideTex0"),
    2: ("UnbrokenGlass", "gGraphicsManager.mu128UnbrokenGlassTex0"),
    3: ("CrackedGlass", "gGraphicsManager.mu128CrackedGlassTex0"),
    4: ("SmashedGlass", "gGraphicsManager.mu128SmashedGlassTex0"),
}

#: `EB4VehicleMeshTextureIndex.eVTI_Num` — Criterion's own count sentinel for
#: the enumeration above, declared by both Generation 3 witnesses:
#:
#:     eVTI_CarTexture 0 · eVTI_UndersideTexture 1 · eVTI_UnbrokenGlass 2
#:     eVTI_CrackedGlass 3 · eVTI_SmashedGlass 4 · eVTI_Num 5
#:
#: **This is a declared bound, not a corpus observation.** The ordering was
#: derived first from two disassembled functions and the corpus agreed; finding
#: the enum afterward is what turns `TEXTURE_SLOTS` from a reading into a
#: transcription, and it is why the writer's five-slot gate can refuse a file
#: rather than merely noting that a value looks high. A mesh naming a register
#: at or above it is not addressing `mauTex0Registers` and this payload is not
#: `CB4VehicleMesh`.
VTI_NUM = 5
assert len(TEXTURE_SLOTS) == VTI_NUM, "TEXTURE_SLOTS must cover eVTI_Num"

#: The name a mesh naming a register the enum does not have is given. It is a
#: **description, not an identity**: such a file is refused by `bgvwrite` and
#: this exists so a scene can still say what it saw rather than dropping the
#: mesh or silently calling it paint.
UNKNOWN_TEXTURE_SLOT = "texture register %d"


def texture_slot_name(index):
    """The material name a `mu8TextureIndex` selects.

    One function so the scene, the exporter, the relationship layer and the
    Explorer all spell a vehicle's materials identically — a name that differs
    between the producer and the resolver is a binding that silently stops
    matching, which is the failure `gen2_texture_names` carries a whole test
    for one generation up.
    """
    slot = TEXTURE_SLOTS.get(index)
    return slot[0] if slot else UNKNOWN_TEXTURE_SLOT % index


#: `mapLODData` is at +76 and `mpTexture` at +96 in **both** families, so the
#: two headers differ only between +8 and +44. Everything from +76 on is shared.
OFF_LOD_TABLE = 76
NUM_LOD_SLOTS = 5
OFF_OBJECT_POINTERS = 96
OFF_MATRICES = 112

SIZEOF_LOD_DATA = 48
SIZEOF_OBJECT = 12
SIZEOF_MESH = 16

#: **Where a LOD record's first object begins, measured from the record.**
#: The twelve slot words are the first 48 bytes in both families, and that is
#: the whole record on Generation 3 — but a Generation 2 record carries a
#: further **24 bytes** before its objects, and the loader RELOCATES every
#: non-zero word in them against the record's own address. Every stock record
#: leaves all six zero, so on a stock disc the relocation is a no-op and the
#: region is invisible.
#:
#: It stopped being invisible the moment a port wrote a body object there.
#: `vehicleport` carried the source's Generation 3 spacing into a Generation 2
#: file, the body object landed at +48, and the loader relocated its first six
#: words twice — once by the LOD pass against the record, once by the object
#: pass against the object. All 96 bytes of the resulting damage were predicted
#: from the file and matched RAM on 4 of 4 LOD records, and repairing them
#: live made the body shell appear (11,744 / 21,435 / 28,577 differing pixels
#: at three phase-locked camera angles, against 0 for the A/A control).
#:
#: Measured, no exceptions: Burnout 3 **268 of 268** LOD records place their
#: first object at +72; Burnout Revenge **315 of 315** and Burnout Dominator
#: **88 of 88** place theirs at +48.
LOD_OBJECT_BASE = {GEN2: 72, GEN3: 48}
#: The six words Generation 2 carries past its slot words. Zero in 268 of 268.
SIZEOF_LOD_TAIL = LOD_OBJECT_BASE[GEN2] - SIZEOF_LOD_DATA
#: `CB4VehicleLODDataBase` is **twelve words in both generations and the split
#: inside it moved.** One body object, then the body parts, then the wheel
#: objects — and Generation 2 divides the eleven remaining words 6 + 5 where
#: Generation 3 divides them 8 + 3.
#:
#: **This was found by asking what the "surplus" body parts were.** 498 of 588
#: Generation 2 files populate what the Generation 3 split calls
#: `mapBodyParts[6]` and `[7]`, against `mn8NumBodyParts` values of 3, 4, 5 and
#: 6 — and the previous reading drew them at the identity, which put two
#: wheel-shaped meshes inside the body of every Burnout 3 car. Four
#: measurements settle it, and each would refute the split if it went the other
#: way:
#:
#: * **`mn8NumBodyParts` never exceeds 6 on Generation 2** — 0, 3, 4, 5 and 6
#:   across 588 files — while Generation 3 declares 7 on 108 and 8 on 102.
#: * **Under 6 + 5 every Generation 2 file's slot words are contiguous.** A
#:   three-part car fills words 0–3 then 7–9; a five-part car 0–5 then 7–9; a
#:   six-part car 0–6 then 7-9. Under 8 + 3 the same files leave words 4, 5 and
#:   6 empty and populate 7 and 8, which no other array in this format does.
#: * **The objects in words 7 and 8 are wheels.** They are discs — two axes
#:   equal, the third under 60% of them — centered on the origin to a median of
#:   0.0024, with a radius that is `mrWheelRadius` to a median ratio of 0.934,
#:   and their extent equals word 9's object's on **985 of 996**.
#: * **They occur exactly where wheels do**: 498 of 498 Generation 2 files with
#:   any wheel object have them, and the 90 with none have neither.
#:
#: So the module's older claim that `CB4VehicleLODDataBase` is *"byte-identical
#: between the two generations"* is corrected: it is the same **size** and the
#: same three fields, and the two array bounds are engine evolution. Only
#: Generation 3 has a declaration; Generation 2's is measured, which is why
#: this is a pair of constants rather than one.
NUM_BODY_PART_SLOTS = 8
NUM_BODY_PART_SLOTS_GEN2 = 6
#: `CB4VehicleLODDataBase.mapWheelObject` — **renderings of one wheel**,
#: selected at run time by that wheel's speed. Not several wheels: see
#: `WHEEL_SPEED_BANDS` and `wheel_placements`.
NUM_WHEEL_SLOTS = 3
NUM_WHEEL_SLOTS_GEN2 = 3
NUM_DEBRIS_SLOTS_GEN2 = 8

def lod_object_slots(family):
    """Total pointer slots, independently declared by Xbox/PSP fixup consumers."""
    return 18 if family == GEN2 else 12

#: `maWheelMatrices`, `marWheelScales`, `maau8WheelBoneIndices` and
#: `maarWheelBoneWeights` — how many wheel **placements** the header can hold.
#: Six, and `mn8NumWheels` is how many of them the engine walks. A fixed array
#: is not a count, the same distinction `model.registry` makes between `count`
#: and `capacity`. That six exceeds the three object slots is not a shortfall;
#: the two arrays are indexed by different things.
NUM_WHEEL_MATRIX_SLOTS = 6

#: Generation 3, transcribed from `CB4VehicleData` in the Revenge 2005-07-14
#: `.mdebug`. Byte offsets, not guesses.
_HEADER_GEN3 = {
    "mn8NumBodyParts": 8, "mn8NumWheels": 9, "mn8MinLOD": 10, "mn8MaxLOD": 11,
    "mrObjectRadius": 12, "mrWheelRadius": 16,
    "marWheelScales": 20, "n_wheel_scales": 6,
    "marBodyPartRadii": 44, "n_body_part_radii": 8,
    "maWheelMatrices": 6432, "maBodyPartMatrices": 6816,
    "mBBox": 7328, "maBodyPartBBoxes": 7360,
    "mHull": 7616, "mbHullExists": 8448,
    "mpaTagPoints": 8452, "mauTagPointCounts": 8524,
    "mnVDBSize": 8568, "mpcVDB": 8564,
}

#: Generation 2, measured. The leading differences are a declared file size
#: where Generation 3 packs its counts, the counts pushed to +12, and a
#: separate LOD-count word at +16. Both layouts reach +76 together.
#:
#: **CORRECTED 2026-08-31 (defect A-6).** This map read `marWheelScales` as
#: four floats at +28 and `marBodyPartRadii` as eight at +44, which put wheel
#: scales [4] and [5] — bytes +44..+51 — inside the radii array. The whole
#: disagreement was those eight bytes; both readings end at +76. Four
#: independent oracles say six-at-+28 and six-at-+52:
#:
#:   * over 3,684 Generation 2 payloads, `(mn8NumWheels, non-zero of the six
#:     floats at +28)` agrees on **3,684 of 3,684**, with 0 exceptions; the
#:     six at +52 are zero on 3,684 of 3,684;
#:   * `marWheelScales` is one of FOUR parallel per-placement arrays, and
#:     `maWheelMatrices`, `maau8WheelBoneIndices` and `maarWheelBoneWeights`
#:     all populate exactly `mn8NumWheels` slots — the four agree on every
#:     file, which a four-float reading cannot produce;
#:   * a four-wheel car reads exactly 0.0 in slots [4] and [5] on 3,338 of
#:     3,338 — the zeroed tail of a fixed array, not a radius;
#:   * the community `CB3VehicleData` table declares `RwReal[6]` at 0x1C and
#:     `RwReal[6]` at 0x34, and that witness is CALIBRATED: its sibling CB4
#:     table reproduces our own Revenge `.mdebug` (20/6 and 44/8) exactly.
#:
#: A byte-exact round trip could not have caught this and did not: the writer
#: reads THIS dict, so it restores whatever the reader took, at the same
#: addresses, under either reading. The discriminating test is
#: `test_bgvmodel.TheGen2WheelScalesAreSixNotFour`.
_HEADER_GEN2 = {
    "munDataSize": 8,
    "mn8NumBodyParts": 12, "mn8NumWheels": 13, "mn8MinLOD": 14,
    "mnMaxLOD": 16,
    "mrObjectRadius": 20, "mrWheelRadius": 24,
    "marWheelScales": 28, "n_wheel_scales": 6,      # +28..+51
    "marBodyPartRadii": 52, "n_body_part_radii": 6,  # +52..+75
    # **Measured 2026-08-14, and it is why a Generation 2 car's wheels all sat
    # at the origin.** Six `RwMatrixTag`, the same array Generation 3 holds at
    # +6432 and in the same shape — and this module's own note used to say the
    # Generation 2 header past +112 "is not decoded".
    #
    # Located by the shape a wheel placement array has to have, each clause
    # being something a wrong offset has no reason to satisfy: exactly
    # `mn8NumWheels` slots carry a basis and the rest are zeroed; every
    # populated translation has **y exactly 0.0**; the X values mirror (a
    # track) and the Z values pair (axles); every basis is mutually
    # perpendicular; and one side's slots carry a **180-degree yaw about the
    # up axis** — `right` and `at` both negated, `up` untouched — which is how
    # one wheel mesh serves both sides.
    #
    # *2026-09-03, superseded wording kept: this clause read "the right-hand
    # slots carry a **mirrored** `right`", and `tests/test_bgvmodel.py` added
    # "so the basis determinant flips". **The determinant does not flip**, and
    # the offset is unaffected — only the mechanism was misnamed. Measured
    # with an independent script over the 274 corners of all 67 SLUS-21050
    # vehicles: 0 of 274 determinants are negative (range +0.55137 ..
    # +1.22504), every basis is exactly diagonal, and the two patterns are
    # `diag(+1,+1,+1)` and `diag(-1,+1,-1)`. Negating `right` alone would be a
    # reflection and would invert the winding of half of every car; negating
    # `right` and `at` is a rotation and preserves it. "Right-hand" was also
    # the wrong side: the yawed slots are the POSITIVE-x ones, which
    # `knowledge.vehicleauthoring.LEFT_IS_POSITIVE_X` makes the car's LEFT on
    # 66 of 67 cars (HEVYCAR9 inverts it). The published statement is
    # `knowledge.vehicleauthoring.WHEEL_BASIS_OPPOSITE_SIDE`; the same
    # correction was already recorded for Generation 1 in `codecs.rcx`'s
    # `rcx.handedness` claim, which this clause did not cite.*
    #
    # **492 of 588** writable Generation 2 files satisfy all of it at +2944 --
    # 196 of 0x14, 96 of 0x15, 200 of 0x17 — with 90 declaring no wheels and
    # **6 failing**, all six on a non-perpendicular basis. The offset is the
    # same on 0x17, whose header is 16 bytes longer, so the array sits before
    # the divergence rather than at a version-dependent place.
    "maWheelMatrices": 2944, "n_wheel_matrices": NUM_WHEEL_MATRIX_SLOTS,
    # **And the body-part array is 384 bytes after it, exactly as Generation 3
    # places its own** — 6432 → 6816 there, 2944 → 3328 here, both a gap of
    # six `RwMatrixTag`. So the tail of the two headers is the same sequence at
    # a different base, which is what made the second array cost one guess
    # rather than a second search.
    #
    # The oracle is the one that corrected me: a Generation 2 part's decoded
    # mesh is **part-local with an off-center origin**, so its own center plus
    # its own matrix must land where that part belongs on a car. On the file
    # that settled it the two doors decode at x = -0.057 and +0.057 — 0.11
    # apart, which no car has — and their matrices are -0.84 and +0.84; the
    # bonnet decodes at x = -0.540 against a matrix of +0.54, and the two
    # cancel to 0.000 at z = 1.78, which is where a bonnet is.
    #
    # I had recorded the opposite an hour earlier, from centers alone: 2,292 of
    # 3,638 Generation 2 parts decode offset from the origin, which reads as
    # car space until you notice that a part-local mesh need not be centered on
    # its own origin. **A center is not a space.**
    "maBodyPartMatrices": 3328,
}

#: The Generation 2 bounding box, **candidate only**. Recorded so the next
#: person measures it rather than rediscovering the search; never read into a
#: field, and never used by `validate`.
#: `marWheelScales` is SIX floats at +28 and `marBodyPartRadii` is SIX at
#: +52 — not four and eight.
#:
#: `RenderVehicle`'s wheel loop is bounded by `mn8NumWheels`, which is 6 on
#: `HEVY/CAR7`, `CAR8` and `CAR10`, so the scales span +28..+51 and the radii
#: +52..+75, ending exactly at `mapLODData` (+76). Measured over the 67 retail
#: Generation 2 vehicles: reading six floats at +28, the number of non-zero
#: entries equals `mn8NumWheels` on **67 of 67**; reading six at +52 gives
#: zero on **67 of 67**. The old map read four and eight, which put two wheel
#: scales inside the radii and was the whole of a standing anomaly.
NUM_WHEEL_SCALES = 6
NUM_BODY_PART_RADII = 6
GEN2_BBOX_CANDIDATE = 3712

#: `maBodyPartBBoxes` in Generation 2 — six `SRCBBox` immediately after
#: `mBBox`, where Generation 3 holds eight at +7360.
#:
#: **Superseded wording, 2026-09-03.** `GEN2_BBOX_CANDIDATE` above still reads
#: *"candidate only ... never read into a field"*, and that was true of this
#: decoder on the day it was written and is still true of `parse`, which fills
#: `model.bbox_sup` and `model.body_part_bboxes` on Generation 3 only. It is no
#: longer true of the project: `model/vehicleledger.py` carries both as
#: measured `DERIVED` rows — the box's x is symmetric and its half-diagonal
#: agrees with `mrObjectRadius` on **67 of 67** Burnout 3 files, and the number
#: of non-zero part boxes equals `mn8NumBodyParts` on **67 of 67** — and
#: `model.carbuild.OFF_BBOX_SUP` reads the same +3712 that
#: `CB4VehiclePhysics::Prepare` reads with `lq $v0,3712($v1)`. The constant is
#: added here so `gen2_located_spans` can name the region rather than restate
#: the ledger's number, and it is deliberately **not** wired into `parse`:
#: adding a reader is a separate change with its own round-trip evidence.
GEN2_BODY_PART_BBOXES = 3744

#: `maeBodyPartType` in Generation 2 — `EVehicleBodyPart[6]`, six slots where
#: Generation 3's +6048 holds eight, matching every other per-part array in the
#: family (see `_HEADER_GEN2`).
#:
#: **Located by signature, not by shifting Generation 3's offset.** The packing
#: rule is the oracle: the first `mn8NumBodyParts` entries are distinct values
#: in `BODY_PART_TYPES`' range and the remaining slots are -1 or 0. Demanding
#: that of all 67 Burnout 3 vehicles at one offset leaves **exactly one
#: candidate out of ~1,440**, and its distribution is sensible on its face --
#: 46 of 67 cars are `[LeftDoor, RightDoor, FrontBumper, RearBumper, Bonnet,
#: Boot]`. Re-measured across the wider 240-file Generation 2 corpus (retail
#: PS2, prototype, Xbox) with no exception.
#:
#: This offset is what retires `vehicleport`'s old refusal of the field, whose
#: stated reason was that Generation 2's copy "is inside the undecoded header".
#: It is not; it is here.
GEN2_BODY_PART_TYPE = 2756

#: Generation 2 declares **six** body-part slots where `NUM_BODY_PART_SLOTS`
#: declares Generation 3's eight. Measured, not assumed: no Generation 2 file in
#: the 240-file corpus declares `mn8NumBodyParts` above 6, and 186 of 240 sit
#: exactly at 6, while Generation 3 files run to 8.
GEN2_NUM_BODY_PART_SLOTS = 6

# ---- the deformation rig ----------------------------------------------------
#: `CB4VehicleData` +112..+6432 is **6,320 bytes — 73.7% of the header — and
#: it is one subsystem**: a skinned bone rig with a hinge per body part. Both
#: Generation 3 witnesses declare every field of it with byte offsets and both
#: declare the two enums that type it, so every offset below is a transcription.
#:
#: **It is one array of nineteen bones plus one sub-rig of three per body
#: part**, and the shapes come from the declared bit sizes rather than from a
#: stride: 9,728 bits of `maMainBoneMatrices` is 19 x `RwMatrixTag`, 12,288 of
#: `maaBodyPartBoneMatrices` is 8 x 3, 608 of `marMainBoneLengths` is 19
#: floats, 2,048 of `maaBodyPartAttachPoints` is 8 x 2 `RwV3d`. Nothing here
#: is inferred from spacing.
GEN3_MAIN_BONE_MATRICES = 112           # RwMatrixTag[19]
GEN3_BODY_PART_BONE_MATRICES = 1328     # RwMatrixTag[8][3]
GEN3_MAIN_SKIN_TO_BONE = 2864           # RwMatrixTag[19]
GEN3_BODY_PART_SKIN_TO_BONE = 4080      # RwMatrixTag[8][3]
GEN3_BODY_PART_ATTACH_POINTS = 5616     # RwV3d[8][2]
GEN3_MAIN_BONE_LENGTHS = 5872           # float[19]
GEN3_BODY_PART_BONE_LENGTHS = 5948      # float[8][3]
GEN3_MAIN_BONE_RIG_TYPE = 6044          # EB4VehicleBoneRigType
GEN3_BODY_PART_TYPE = 6048              # EVehicleBodyPart[8]
GEN3_HINGE_AXES = 6080                  # u8[8]
GEN3_BODY_PART_BONE_INDICES = 6088      # u8[8][2]
GEN3_ATTACH_POINT_BONE_INDICES = 6104   # u8[8][2][2]
GEN3_WHEEL_BONE_INDICES = 6136          # u8[6][2]
GEN3_HINGE_MAX_ANGLES = 6148            # float[8]
GEN3_BODY_PART_BONE_WEIGHTS = 6180      # float[8][2]
GEN3_ATTACH_POINT_WEIGHTS = 6244        # float[8][2][2]
GEN3_WHEEL_BONE_WEIGHTS = 6372          # float[6][2]

#: The rig region as one span, for the ledger and for a caller that wants to
#: say how much of a header it is.
GEN3_RIG_BEGIN = GEN3_MAIN_BONE_MATRICES
GEN3_RIG_END = 6432                     # maWheelMatrices, the next subsystem

# ---- the Generation 2 rig ---------------------------------------------------
#: **Measured 2026-08-16, and it retires four refusals whose stated reason was
#: that these fields "have not been located".** Generation 2's rig occupies
#: +112..+2944 — between the object pointers and the already-measured
#: `maWheelMatrices` — and the region below tiles it exactly, padding
#: included, on **240 of 240** Generation 2 files across four builds.
#:
#: Every offset was settled by an oracle a wrong one has no reason to satisfy,
#: never by scaling Generation 3's field list from eight body parts to six.
#: (That scaling gives an integral answer only under one particular set of
#: absences, which is a fit rather than a measurement, and this project has
#: been wrong that way before.)
#:
#: * **The matrix run.** Requiring three mutually perpendicular rows and the
#:   `RwMatrixTag` pad lanes reproduces Generation 3's *declared* layout
#:   exactly — 86 consecutive matrices from +112, which is 19 + 8x3 + 19 + 8x3
#:   -- so the oracle is calibrated before it is used. On Generation 2 it stops
#:   at **40**, on 67 of 67 files, with the 41st block never a matrix.
#: * **The split.** Forty is two arrays of twenty, because the second is the
#:   first's inverse: at a 20 + 20 split **4,800 of 4,800** matrix pairs
#:   compose to the identity, against 2.7%--22.3% at 16, 18, 19, 21 and 22.
#:   That is what `maMainSkinToBoneMatrices` means and no coincidence produces
#:   it.
#: * **The tail.** Twenty non-negative floats in mirrored left/right pairs,
#:   then `int32 = 1` on all 240 — `meMainBoneRigType`, which Generation 3
#:   also places immediately before `maeBodyPartType`, whose Generation 2
#:   offset was already measured at +2756.
#: * **The byte tables.** Hinge axes take exactly `{0, 1, 2}` (1,340 of 1,340,
#:   distributed 449/456/435); every bone index is below twenty (2,680 of
#:   2,680 body-part and 1,968 of 1,968 wheel); every hinge angle is a whole
#:   or half degree in -90..130; every weight is in [0, 1].
#: * **The wheel-array width was decided by the six-wheel cars.** Under
#:   `u8[4][2]` the twelve six-wheel Generation 2 vehicles would have four
#:   bytes of *padding* carrying bone indices; they carry them, so the array
#:   is `[6][2]` and the padding is the two bytes after it — zero on 240 of
#:   240, as are the twelve after the wheel weights.
GEN2_MAIN_BONE_MATRICES = 112           # RwMatrixTag[20]
GEN2_MAIN_SKIN_TO_BONE = 1392           # RwMatrixTag[20]
GEN2_MAIN_BONE_LENGTHS = 2672           # float[20]
GEN2_MAIN_BONE_RIG_TYPE = 2752          # EB4VehicleBoneRigType, 1 on 240/240
# GEN2_BODY_PART_TYPE = 2756            # declared above, measured earlier
GEN2_HINGE_AXES = 2780                  # u8[6]
GEN2_BODY_PART_BONE_INDICES = 2786      # u8[6][2]
GEN2_WHEEL_BONE_INDICES = 2798          # u8[6][2]
GEN2_HINGE_MAX_ANGLES = 2812            # float[6], degrees
GEN2_BODY_PART_BONE_WEIGHTS = 2836      # float[6][2]
GEN2_WHEEL_BONE_WEIGHTS = 2884          # float[6][2]
GEN2_RIG_BEGIN = GEN2_MAIN_BONE_MATRICES
GEN2_RIG_END = 2944                     # maWheelMatrices, the next subsystem

#: Twenty, where Generation 3 declares nineteen.
GEN2_NUM_MAIN_BONES = 20
#: Stored run: eight car-space body handles, then six part-local IK pairs.
GEN2_NUM_BODY_BONES = 8
GEN2_NUM_PART_BONES = 2

#: **What Generation 2's rig does NOT have, and it is not an absence of
#: measurement.** The region tiles exactly without them: there is no room, and
#: Generation2 carries its two-bone part-local pairs inside the20-matrix
#: run. These dedicated three-bone and attachment arrays are later additions;
#: absence of these arrays does not mean absence of a Generation2 part rig.
GEN2_RIG_ABSENT = (
    "maaBodyPartBoneMatrices",
    "maaBodyPartSkinToBoneMatrices",
    "maarBodyPartBoneLengths",
    "maaBodyPartAttachPoints",
    "maaau8AttachPointBoneIndices",
    "maaarAttachPointWeights",
)

NUM_MAIN_BONES = 19
NUM_PART_BONES = 3
NUM_ATTACH_POINTS = 2
#: Every skinning join in this format binds a thing to **two** bones — body
#: parts, attach points, wheels and the hull's `CB4ConvexHullVertMap` alike.
NUM_BONE_INFLUENCES = 2
SIZEOF_MATRIX = 64
SIZEOF_V3D = 16

#: **`maMainBoneMatrices` is stated relative to a bone's PARENT, and
#: `maMainSkinToBoneMatrices` is the inverse of its OBJECT-space matrix.** That
#: is what makes the graph recoverable, and it was found by a test that failed:
#: read as an ordinary inverse-bind pair the two arrays satisfy
#: `skin[k] . bone[k] == I` on only **835 of 10,583** bones — and *bimodally*,
#: 834 at machine precision with the rest wrong by more than 0.1. A bimodal
#: inverse test is what a parent-relative array looks like, and the population
#: that passes is the roots.
#:
#: So the parent is solved, per file, from the file's own two arrays:
#:
#:     O[k] = inverse(maMainSkinToBoneMatrices[k])       -- object space
#:     O[k] = maMainBoneMatrices[k] . O[parent[k]]       -- parent-relative
#:
#: a search over nineteen candidates with an exact answer, which a wrong
#: reading has no reason to produce. Measured over the writable Generation 3
#: corpus: **555 of 557 files solve every bone**, and the parent vectors
#: collapse to **exactly two** — one per `EB4VehicleBoneRigType`, with no file
#: whose graph disagrees with the rig type it declares. **The enum names the
#: topology**, which is what an enum called `BoneRigType` should mean and had
#: not been measured.
#:
#: These two vectors are the *corroboration*, never the source: `rig_of` solves
#: from the file so a build outside this corpus still reads, and
#: `VehicleRig.graph_agrees` reports whether the solved graph is the one this
#: rig type is known to carry. Recorded here so a test can pin the denominators.
MAIN_RIG_GRAPHS = {
    0: (18, 0, 8, 1, 0, 0, 17, 5, 18, 18, 9, 8, 10, 9, 9, 17, 14, 18, -1),
    1: (16, 16, 3, 0, 0, 16, 7, 0, 16, 16, 11, 8, 8, 16, 15, 8, -1, -1, -1),
}
#: How many files of the writable Generation 3 corpus solved to each graph.
MAIN_RIG_GRAPH_FILES = {0: 415, 1: 140}

#: **And the engine's own table says the same thing, bone for bone.**
#:
#: `CB4VehicleBoneRig` is one `int` — the rig type — and every question about
#: the rig is a lookup keyed by it. Four tables sit contiguously in the Revenge
#: 2005-07-14 `.data`, and their strides corroborate each other:
#:
#:     GetNumBones(rig)                 0x004A7D18  stride 4
#:     GetBoneIndex(rig, name)          0x004A7D20  stride 92  (23 names)
#:     GetBoneEnum(rig, index)          0x004A7DD8  stride 76  (19 bones)
#:     GetMainBodyParentIndex(rig, i)   0x004A7E70  stride 76
#:
#: `0x4A7D20 + 2*92 == 0x4A7DD8` and `0x4A7DD8 + 2*76 == 0x4A7E70`, so the two
#: rig types and the two array lengths are what the layout itself states.
#:
#: **`GetMainBodyParentIndex`'s table is `MAIN_RIG_GRAPHS` exactly.** One
#: derivation is arithmetic over 555 shipped files' two matrix arrays; the
#: other is four `lw` instructions and 152 bytes of static data. They agree on
#: every one of 38 entries across both rigs, and neither could have been
#: derived from the other. That is the strongest agreement this project's
#: evidence tiers allow short of running the game.
#:
#: The tables are transcribed rather than read at runtime because a decoder
#: may not open an executable; `tests/test_bgvmodel.py` reads them back out of
#: the image and fails if they have drifted.
MAIN_RIG_TABLE_ADDRESSES = {
    "GetNumBones": 0x004A7D18,
    "GetBoneIndex": 0x004A7D20,
    "GetBoneEnum": 0x004A7DD8,
    "GetMainBodyParentIndex": 0x004A7E70,
}
MAIN_RIG_TABLE_BUILD = "Burnout Revenge (Prototype) (NTSC-U) (2005-07-14) (PS2)"

#: How many of the nineteen slots each rig actually uses, from `GetNumBones`.
#: **Rig 1 uses 17**, which is why its solved graph left indices 17 and 18
#: unparented: they are not bones, they are unused slots. A reader that called
#: them roots would put two empty bones in an armature.
MAIN_RIG_BONE_COUNT = {0: 19, 1: 17}

#: `EMainBodyBoneName`, declared by both witnesses. **23 names against 19
#: slots**: the four `_Wing` bones are named and only rig 1 uses them, which is
#: what `GetBoneIndex` returning -1 for a name a rig does not have means.
MAIN_BONE_NAMES = (
    "eBoneRoot", "eBoneRear_Control", "eBoneLeft", "eBoneRight",
    "eBoneFront_Control", "eBoneFrontR_Roof", "eBoneFrontL_Roof",
    "eBoneRearR_Roof", "eBoneRearL_Roof", "eBoneRearL", "eBoneRearM",
    "eBoneRearR", "eBoneFrontL", "eBoneFrontM", "eBoneFrontR",
    "eBoneRearLWCrumple", "eBoneRearRWCrumple", "eBoneFrontLWCrumple",
    "eBoneFrontRWCrumple", "eBoneRearL_Wing", "eBoneRearR_Wing",
    "eBoneFrontL_Wing", "eBoneFrontR_Wing",
)
MAIN_BONE_NAME_COUNT = 23

#: `GetBoneEnum(rig, index)` — which `EMainBodyBoneName` each slot holds.
#: **The two rigs order their bones differently**, which is the whole reason
#: the engine addresses a bone by name and not by index, and the reason the
#: index space could never have been read as a fixed identity. `-1` is an
#: unused slot.
MAIN_RIG_BONE_ENUMS = {
    0: (4, 12, 6, 17, 13, 14, 8, 18, 2, 1, 9, 5, 15, 10, 11, 7, 16, 3, 0),
    1: (4, 12, 6, 21, 13, 14, 5, 22, 1, 9, 8, 19, 10, 11, 7, 20, 0, -1, -1),
}


def main_bone_name(rig_type, index):
    """Criterion's own name for slot `index` of this rig, or a description.

    A description rather than a name for a slot the tables do not cover, for
    the same reason `body_part_type_name` gives one: naming it would state an
    identity the executable does not.
    """
    order = MAIN_RIG_BONE_ENUMS.get(rig_type)
    if order is None or not 0 <= index < len(order):
        return "bone %d" % index
    value = order[index]
    if not 0 <= value < len(MAIN_BONE_NAMES):
        return "unused bone slot %d" % index
    return MAIN_BONE_NAMES[value]

#: How far a solved composition may miss, **relative to the magnitude of the
#: matrix it is being compared against**. Relative rather than absolute because
#: an absolute bound would refuse a car whose rig is merely authored at another
#: scale and then blame the format; the two files this does refuse fail
#: relatively too, at a residual of ~1.0 against 1e-3.
RIG_SOLVE_TOLERANCE = 1e-3

#: **The two files whose rig does not solve, and what is wrong with them.**
#: `CAR39.BTV` in two Dominator builds — one asset, shipped twice. Its
#: `maMainBoneMatrices` carry a uniform scale of 25 and its skin matrices a
#: scale of 625, so inverting one does not undo the other: the object-space
#: origins come out at up to 1.5 million on a car whose own `mBBox` is +-25,
#: and the rig-0 graph fits **0 of 19** bones even under a relative tolerance.
#: It declares `mn8NumBodyParts` 0 and `mn8NumWheels` 0 as well. This is a
#: property of that file, not of the reader, and it is why `rig_of` returns a
#: refusal rather than a rig — the classification `MALFORMED_IN_CORPUS` exists
#: for exactly this.
RIG_MALFORMED = ("this file's bone and skin-to-bone matrices are not inverses "
                 "at any scale, so no parent relationship solves and the "
                 "object-space rig would be nonsense")

#: `EB4VehicleBoneRigType`, identical on both witnesses, count sentinel 2.
#: Measured over 557 writable Generation 3 files: **Normal 417, Large 140, and
#: never the sentinel**.
BONE_RIG_TYPES = {-1: "None", 0: "Normal", 1: "Large"}
BONE_RIG_COUNT = 2

#: `EVehicleBodyPart`, identical on both witnesses, count sentinel 13.
#:
#: **The binding is measured and the control is the pairing.** Read to
#: `mn8NumBodyParts` over 557 files: 2,903 entries — the same 2,903 body parts
#: the assembly measurement counts — every one inside `[-1, 13)`, **no car
#: names a type twice**, and **LeftDoor occurs 488 times against RightDoor 488**.
#: A wrong offset has no reason to produce a car that has a right door for every
#: left one.
#:
#: **Read exactly `mn8NumBodyParts` entries.** The unused tail is 1,552 zeros
#: and a stray 10, and zero is `eBodyPartLeftDoor` — so reading all eight slots
#: reports a car with four left doors. The same rule `maBodyPartMatrices`
#: already follows on Generation 2, for the same reason.
BODY_PART_TYPES = {
    -1: "Null", 0: "LeftDoor", 1: "RightDoor", 2: "FrontBumper",
    3: "RearBumper", 4: "Bonnet", 5: "Boot", 6: "Spoiler", 7: "LeftSkirt",
    8: "RightSkirt", 9: "FrontWindscreen", 10: "RearWindscreen",
    11: "RearLeftDoor", 12: "RearRightDoor",
}
BODY_PART_TYPE_COUNT = 13

#: **The enum is shared; the vocabulary each generation actually uses is not.**
#: `BODY_PART_TYPES` is one declaration with 13 names, but a cross-port has to
#: know which of those names the *target* has ever shipped, because writing a
#: role the target's renderer has no case for is not the same risk as writing
#: one it uses constantly.
#:
#: Measured over the whole PS2 corpus, reading `mn8NumBodyParts` entries per
#: file — 240 Generation 2 files (B3 retail, B3 prototype, Legends demo) and
#: 265 Generation 3 files (Revenge retail/prototype/demos, Dominator
#: retail/prototype):
#:
#:     0x17  Generation 2   {0,1,2,3,4,5,6}
#:     0x1D  Revenge demos  {0,1,2,3,4,5,6, 9}
#:     0x1F  Revenge + Dominator
#:                          {0,1,2,3,4,5,6, 9,10,11,12}
#:
#: So `Spoiler` is the highest role Generation 2 ever names, and the four
#: Generation 3 additions are the two windscreens and the two rear doors --
#: **a windscreen is a body part in Generation 3 and is not one in Generation
#: 2**, which is a fact about the games and not about this decoder. Revenge
#: puts `FrontWindscreen` on 73 of its 79 retail cars.
#:
#: Used by `vehicleport` to decide DIRECT against a named limitation. Keep this
#: as data: the moment it becomes an `if` inside the porter it stops being
#: reviewable against the corpus.
BODY_PART_VOCABULARY = {
    GEN2: frozenset((0, 1, 2, 3, 4, 5, 6)),
    GEN3: frozenset((0, 1, 2, 3, 4, 5, 6, 9, 10, 11, 12)),
}


def body_part_role_is_representable(role, family):
    """Has `family` ever shipped `role`? See `BODY_PART_VOCABULARY`."""
    if role in (-1, None):
        return True
    return role in BODY_PART_VOCABULARY.get(family, frozenset())


#: **Which roles a family ships in each slot**, counted over every corpus
#: vehicle's live slots — 240 Generation 2 files and 265 Generation 3 ones --
#: and ordered most-used first.
#:
#: A slot is not free to hold any role in the vocabulary. Generation 2's slot 0
#: is `LeftDoor` on 232 of 240 and `FrontBumper` on the other 8; its slot 5 is
#: `Boot` on 167 and `Spoiler` on 19 and nothing else, ever. So when a source
#: names a role the target family has never shipped, the target's own usage of
#: that slot says what may stand in its place — the same shape of repair as
#: the tag rebinding, which takes the bones the donor's own tags of that kind
#: use rather than inventing one.
#:
#: **A substitution here is a compromise and the ledger has to say so.** There
#: is no Burnout 3 windscreen, so no role is *right*; what this table buys is
#: that the emitted value is one the target engine has a case for, chosen from
#: what Criterion themselves put in that slot rather than from taste.
BODY_PART_SLOT_ROLES = {
    GEN2: {0: (0, 2), 1: (1, 3), 2: (2, 5, 4, 6), 3: (3, 6, 5, 4, 0),
           4: (4, 5, 6), 5: (5, 6)},
    GEN3: {0: (0, 9, 2), 1: (1, 10, 5), 2: (2, 3, 4, 5, 6),
           3: (3, 4, 5, 9), 4: (4, 5, 9, 6, 10), 5: (5, 9, 6, 10, 11),
           6: (9, 6, 10, 11, 12), 7: (10, 9, 12)},
}


def body_part_role_for_slot(slot, family, avoid=()):
    """The role `family` ships in `slot`, skipping any in `avoid`.

    **Two rungs, and the second one is why this is not just the slot list.**
    First what the family puts in that slot; then, if every one of those is
    already taken by another part of this vehicle, any role in the family's
    vocabulary it has not used — in the order the family's own slots reach
    for them, which is derived from `BODY_PART_SLOT_ROLES` rather than typed
    out a second time.

    The second rung is measured against a real case: a Revenge car naming
    `LeftDoor, RightDoor, FrontBumper, Boot, Spoiler, FrontWindscreen` has
    both of Generation 2's slot-5 roles taken, and the choice is then between
    a role the family ships in a different slot and one it has never shipped
    at all. **Only the second can be an index the target has no case for**, so
    an unusual slot is the safer error, and the ledger says which was taken.

    Returns `None` only when the family's whole vocabulary is exhausted, which
    is a genuine refusal: a duplicate role is as far outside the corpus as an
    alien one, since every corpus vehicle names each role at most once.
    """
    slots = BODY_PART_SLOT_ROLES.get(family, {})
    for role in slots.get(slot, ()):
        if role not in avoid:
            return role
    for _s, roles in sorted(slots.items()):
        for role in roles:
            if role not in avoid:
                return role
    return None


#: **What each family hinges each role on**, censused 2026-08-20 over every
#: little-endian vehicle in the corpus — 3,684 Generation 2 files and 2,496
#: Generation 3 ones, both extensions, every build — to `mn8NumBodyParts`.
#:
#: Each row is `(axis mode, max-angle mode, axis counts, angle low, angle high,
#: parts counted)`.
#:
#: **The reason this table exists is that the two families agree.** A hinge is
#: an axis and a magnitude, and `model.vehicleport._port_hinges` carries both
#: `DIRECT` on the stated ground that "neither refers to a bone: they are
#: properties of the body part, and the parts correspond because
#: `maeBodyPartType` travels with them". This census is that claim tested, and
#: it holds: **the dominant axis is the same value in both families for every
#: role both families ship** — doors on 1, bumpers on 2, bonnet and boot on 0
#: -- and the angle ranges overlap on every one. Two independently authored
#: corpora reaching for the same axis symbol per role is what makes carrying
#: the symbol a measurement rather than an assumption.
#:
#: **And it exists because the same sentence names the condition under which
#: the carry is wrong.** The parts correspond *because the type travels*; when
#: `_port_body_part_types` **substitutes** a role the target has never shipped,
#: the type does not travel and the hinge beside it then describes a part that
#: is no longer there. Then this table says what the target itself hinges the
#: emitted role on, which is the target's own authoring rather than a value
#: chosen here.
#:
#: Two excursions worth having in view when reading a ported car:
#:
#: * Generation 3 reaches **-120** on a `LeftDoor` where Generation 2's widest
#:   over 3,247 parts is **-100**, so a carried door angle can exceed anything
#:   the target has authored — by 20 degrees, not by an order.
#: * **0 of 2,646 Generation 2 `Boot` parts and 0 of 2,409 `Bonnet` parts carry
#:   a max angle of exactly zero**, and Generation 3 authors one (its `Bonnet`
#:   range opens at 0.0). A carried zero is a panel that cannot open; it is
#:   faithful to the source and outside the target's demonstrated envelope, and
#:   it is reported rather than altered.
HINGE_VOCABULARY = {
    GEN2: {
        0:  (1,   60.0, {1: 2823, 0: 350, 2: 74},  -100.0,  60.0, 3247),
        1:  (1,  -60.0, {1: 2823, 0: 339, 2: 74},   -60.0, 100.0, 3236),
        2:  (2,  -10.0, {2: 2773, 0: 95, 1: 34},    -30.0,  10.0, 2902),
        3:  (2,  -10.0, {2: 2673, 0: 382},          -15.0,  35.0, 3055),
        4:  (0,   60.0, {0: 2385, 1: 24},           -60.0,  60.0, 2409),
        5:  (0,  -60.0, {0: 2238, 2: 224, 1: 184},  -90.0, 130.0, 2646),
        6:  (0,   10.0, {0: 269, 1: 122, 2: 117},   -10.0,  80.0,  508),
    },
    GEN3: {
        0:  (1,   60.0, {1: 2131, 2: 56},          -120.0,  80.0, 2187),
        1:  (1,  -60.0, {1: 2131, 2: 56},           -80.0, 120.0, 2187),
        2:  (2,  -10.0, {2: 1524, 0: 36, 1: 19},    -20.0,  10.0, 1579),
        3:  (2,  -10.0, {2: 1481, 0: 24},           -20.0,  90.0, 1505),
        4:  (0,   30.0, {0: 1513},                  -60.0,  85.0, 1513),
        5:  (0,  -45.0, {0: 1417, 1: 193},         -120.0, 120.0, 1610),
        6:  (1,   10.0, {1: 245, 0: 168, 2: 7},     -60.0,  40.0,  420),
        7:  (1,   45.0, {1: 76, 2: 67, 0: 14},      -45.0,  45.0,  157),
        8:  (1,  -45.0, {2: 81, 1: 77},             -45.0,  45.0,  158),
        9:  (0, -130.0, {0: 1119, 2: 48},          -160.0,  60.0, 1167),
        10: (0,    0.0, {0: 345, 2: 179},           -45.0, 130.0,  524),
        11: (1,   90.0, {1: 105},                    90.0,  90.0,  105),
        12: (1,  -90.0, {1: 93, 2: 18},             -90.0, -90.0,  111),
    },
}


def hinge_for_role(role, family):
    """`(axis, max angle)` the family most often authors for `role`, or None.

    None is a real answer: it means this family has never shipped that role, so
    there is nothing measured to reach for and a caller must refuse rather than
    substitute.
    """
    row = HINGE_VOCABULARY.get(family, {}).get(role)
    return None if row is None else (row[0], row[1])


def hinge_in_vocabulary(role, family, axis, max_angle):
    """`(axis seen, angle inside the authored range)` for one hinge.

    Both halves are **observations, not verdicts.** An axis the family authors
    3 times in 3,247 is unusual and legal; an angle 20 degrees past the widest
    authored one is outside a census of 3,684 files and is not outside anything
    the format states. A caller that turns either into a refusal is claiming a
    limit this project has not measured.
    """
    row = HINGE_VOCABULARY.get(family, {}).get(role)
    if row is None:
        return None, None
    _mode_axis, _mode_angle, axes, lo, hi, _n = row
    return axis in axes, lo <= max_angle <= hi


#: **Does the family author `marBodyPartRadii` at all?** Generation 2 does not.
#:
#: The array is **exactly zero on 228 of 240** Generation 2 vehicles, and the
#: twelve exceptions are one coherent set rather than a spread: `HEVY/CAR7`,
#: `HEVY/CAR8` and `HEVY/CAR10`, the same three heavy vehicles in each of four
#: builds (Burnout 3's July prototype, its PS2 and Xbox retail discs, and the
#: Burnout Legends demo), each carrying a flat `1.0, 1.0` on the first two
#: slots and zero on the other six. **No Generation 2 vehicle carries a radius
#: that varies with its own geometry.** Generation 3 authors real, per-part,
#: geometry-shaped radii on **265 of 265**.
#:
#: So this is a Generation 3 field that Generation 2 leaves alone, and a
#: cross-family port must leave it alone too: writing the source's radii puts
#: six real numbers into a slot the target family has only ever seen as zero.
#: Same rule as the rig — what the target does not author, the target keeps.
#: Which vehicle families author `marBodyPartRadii` at all.
#:
#: **Exceptionless, and measured over the whole corpus.** 4,057 `.bgv`,
#: 0 unreadable, 2026-08-31: all-zero on **2,257 of 2,257** Generation 2
#: files and on **0 of 1,800** Generation 3 ones. No other header array
#: splits by family — the next closest is `hinge_axes` at 4.3% against 0.4%,
#: which is a car with no hinged part rather than a family that does not
#: author the field.
#:
#: **Both sides of a port must consult this** (RC12 W-4). Reading it for the
#: target alone made a Generation 2 → Generation 3 port write the source's
#: structural zeros over radii the target's own file states, and book it
#: `DIRECT`.
BODY_PART_RADII_AUTHORED = {GEN2: False, GEN3: True}

#: `mau8HingeAxes` holds an axis index and nothing else: **0, 1 or 2 on every
#: populated slot of all 557 files**, never 3 and never a flag word.
HINGE_AXES = {0: "x", 1: "y", 2: "z"}

#: `marHingeMaxAngles` is in **degrees**, and the values say so: 2,903 samples
#: spanning -160..130 and clustering at +-60 (a door), +-10 (a bumper) and
#: 60..70 (a bonnet). Sixty radians is nothing; sixty degrees is a door. The
#: sign is the direction the part swings, which is why the left and right doors
#: of one car read +60 and -60.
HINGE_ANGLE_UNIT = "degrees"

#: **`marMainBoneLengths[k]` is the length of bone `k`, and the engine says so
#: in a function named after what it does.**
#:
#: `CB4VehicleBoneRig::GetLocalEndOfBonePos(CB4VehicleParams *, CB4VehicleData
#: *, EMainBodyBoneName)` at 0x00208210 maps the name to a slot through
#: `GetBoneIndex`, then loads exactly two things:
#:
#:     lwc1  $f0, 5872($s0)      # data->marMainBoneLengths[index]
#:     lq    $a1, 3104($v0)      # params->maMainAnimBoneMatrices[index]
#:
#: -- the bone's length and the bone's *animated* matrix — and combines them
#: into a position. So the scalar is a length along the bone's own axis, in the
#: rig's own space, at the pose the engine currently holds.
#:
#: **That is why the three corpus readings were refuted and why refuting them
#: was right.** They compared the value against distances between *file* bones
#: in object space: the magnitude of the bone's own translation (695 of
#: 10,545), the object-space distance to its parent (415) and the distance to
#: any child (556). None of those is what the engine computes, and none of them
#: could have been — the length is used against `maMainAnimBoneMatrices`,
#: which is runtime state in `CB4VehicleParams` and is in no file.
#:
#: Read, understood, and still carried: nothing here packs it back, and it is
#: a per-bone authored scalar rather than something derived from geometry this
#: SDK can regenerate.
BONE_LENGTH_READER = (
    "CB4VehicleBoneRig::GetLocalEndOfBonePos reads marMainBoneLengths[k] "
    "beside CB4VehicleParams.maMainAnimBoneMatrices[k] to place the end of "
    "bone k, so it is the bone's length along its own axis")

#: The three corpus readings that were refuted before the executable answered.
#: Kept because they are what a reader will try next, and because each is a
#: measurement rather than an opinion.
BONE_LENGTH_READINGS_REFUTED = (
    "marMainBoneLengths is not the magnitude of the bone's own translation "
    "(695 of 10,545), nor the object-space distance to its parent (415), nor "
    "the distance to any of its children (556) -- all three compare it against "
    "the file's rest pose, and the engine uses it against the animated one")


class VehicleBone(object):
    """One bone of the main rig, in both the spaces the file states.

    `name` is Criterion's own, out of `EMainBodyBoneName` through the rig's own
    `GetBoneEnum` table; `used` says whether this rig has this many bones at
    all, because rig 1 declares 19 slots and uses 17.

    `local` is `maMainBoneMatrices[index]` verbatim — the transform from this
    bone to its **parent**. `object` is `inverse(maMainSkinToBoneMatrices
    [index])`, the transform from this bone to the **car**, which is the one an
    armature needs and the one a hull vertex is skinned through.

    Both are kept because they are two independent statements in the file and
    the relationship between them is what solved the graph; deriving either
    from the other here would throw away the check.
    """

    __slots__ = ("index", "parent", "local", "object", "length", "name",
                 "used", "space", "part_slot", "sub_index")

    def __init__(self, index):
        self.index = index
        self.parent = None      # -1 for a root
        self.local = None
        self.object = None
        #: `marMainBoneLengths[index]` — **the bone's own length**, which
        #: `CB4VehicleBoneRig::GetLocalEndOfBonePos` reads together with
        #: `CB4VehicleParams.maMainAnimBoneMatrices[index]` to place the end of
        #: the bone. Read-only here: nothing packs it back.
        self.length = 0.0
        self.name = ""
        self.used = True
        self.space = "car"
        self.part_slot = None
        self.sub_index = None

    @property
    def head(self):
        """Where this bone sits in the car's own space."""
        return (self.object[9], self.object[10],
                self.object[11]) if self.object else (0.0, 0.0, 0.0)

    def __repr__(self):
        return "<VehicleBone %d parent=%s>" % (self.index, self.parent)


class VehiclePartRig(object):
    """One body part's own three bones, and how the part joins the main rig.

    Two joins, both declared and both measured in range on every populated
    slot of all 557 files:

    * `bones` / `weights` — `maau8BodyPartBoneIndices[slot]` and
      `maarBodyPartBoneWeights[slot]`, two **main** bones and the share the
      part takes from each. The larger weight is first on 2,903 of 2,903, so
      `bones[0]` is the dominant one and callers need no sort.
    * `attach_points` — two `RwV3d` from `maaBodyPartAttachPoints[slot]`, each
      with its own pair of main bones and weights. Every one of 5,806 lies
      inside the car's own `mBBox`.

    > **SUPERSEDED 2026-08-19 and kept, because somebody will re-run its
    > search.** This read: *"The sub-rig's own matrices are in the **car's**
    > space, not the part's: solving a part bone's parent against all nineteen
    > main bones returns the identity on 8,053 of 8,053 roots and never a main
    > bone."* The parent measurement stands; the **frame** it concluded is
    > wrong.

    **The sub-rig is part-local.** Comparing each part's sub-bone head centroid
    against the part's own vertex centroid and against its placed one — placed
    through `maBodyPartMatrices[slot]` — the heads are nearer the part-local
    centroid on **572 of 572** Revenge parts and **226 of 226** Dominator ones,
    and nearer the placed centroid on **0** of either. The test is not vacuous:
    those translations run 0.614 to 2.827 with a median of 1.486.

    `maBodyPartMatrices` is a **pure translation** — identity rotation on 947
    of 947 parts across both families — which is why part-local and car space
    share their axes, and why a measurement of a sub-bone's *direction* reads
    the same in either. `CROSSGEN_VEHICLE_PARTDOMAIN.md` 4.3.
    """

    __slots__ = ("slot", "part_type", "bones", "weights", "attach_points",
                 "sub_bones", "sub_parents", "sub_lengths",
                 "hinge_axis", "hinge_max_angle", "sub_locals",
                 "stored_bone_indices", "mechanism")

    def __init__(self, slot):
        self.slot = slot
        self.part_type = -1
        self.bones = []             # 2 main-bone indices
        self.weights = []           # 2 floats, larger first
        self.attach_points = []     # [(position, (b0, b1), (w0, w1))]
        self.sub_bones = []         # 3 object-space transforms
        self.sub_parents = []       # 3 parents, within this trio, -1 for root
        self.sub_lengths = []
        self.hinge_axis = None
        self.hinge_max_angle = None
        self.sub_locals = []
        self.stored_bone_indices = []
        self.mechanism = ""

    @property
    def type_name(self):
        return body_part_type_name(self.part_type)

    def __repr__(self):
        return "<VehiclePartRig %d %s>" % (self.slot, self.type_name)


class VehicleRig(object):
    """The whole deformation graph of one Generation 3 vehicle.

    **A graph, not a field dump.** Every consumer of this — the armature, the
    hull's vertex groups, the body-part weights — asks it the same three
    questions: which bones are there, what is each one's parent, and which
    bones does this thing hang from. Those are answered here once so a Blender
    scene and a JSON record cannot disagree about the skeleton.

    `refused` is a sentence when the file's own arrays do not compose into a
    graph, and then `bones` is empty. See `RIG_MALFORMED`.
    """

    __slots__ = ("rig_type", "bones", "parts", "wheels", "refused",
                 "family", "absent")

    def __init__(self, family=GEN3):
        #: Which generation's layout produced this rig. A consumer has to
        #: know, because the two do not carry the same fields.
        self.family = family
        #: Names the source generation declares that this one does not, so
        #: *"this file has no attach points"* and *"nobody has read this
        #: file's attach points"* cannot be confused. Empty for Generation 3,
        #: which is the superset.
        self.absent = GEN2_RIG_ABSENT if family == GEN2 else ()
        self.rig_type = None
        self.bones = []
        self.parts = []
        #: `{wheel slot: ((b0, b1), (w0, w1))}` from `maau8WheelBoneIndices`
        #: and `maarWheelBoneWeights`.
        #:
        #: **The wheel join is normalized and the other two are not, and that
        #: is a difference in the data rather than a tolerance.** Over 2,204
        #: wheel joins the pair sums to **0.999999940 .. 1.000000060** — one
        #: float32 ULP either side of 1.0, so it was normalized in float and
        #: written out. The 2,903 body-part joins run **0.970001 .. 1.000000**
        #: and the 5,806 attach-point joins **0.970013 .. 1.000000**: the same
        #: three-parts-in-a-hundred authored floor `CB4ConvexHullVertMap`
        #: carries, approached from below and never exceeded. Three arrays, one
        #: authoring tool, and only the wheels get renormalised.
        self.wheels = {}
        self.refused = ""

    @property
    def rig_type_name(self):
        return BONE_RIG_TYPES.get(self.rig_type,
                                  "bone rig type %s" % (self.rig_type,))

    @property
    def parents(self):
        return [b.parent for b in self.bones]

    @property
    def graph_agrees(self):
        """Does the solved graph match the one this rig type is known to use?

        None where the rig type is not one of the two the corpus holds, so a
        build outside it reports *"not checked"* rather than *"disagrees"*.
        """
        # **`MAIN_RIG_GRAPHS` is Generation 3's table and only Generation
        # 3's**, read out of a Revenge prototype's own `GetBoneEnum`. Asking
        # it about a Generation 2 rig returned `False` — *"the graph
        # disagrees"* — for a rig whose graph nothing has ever stated, which
        # is a table keyed on the wrong thing answering anyway.
        if self.family != GEN3:
            return None
        known = MAIN_RIG_GRAPHS.get(self.rig_type)
        if known is None or not self.bones:
            return None
        return tuple(self.parents) == known

    def children_of(self, index):
        return [b.index for b in self.bones if b.parent == index]

    def roots(self):
        """Every **used** bone with no parent. One on each measured rig."""
        return [b.index for b in self.bones if b.parent == -1 and b.used]

    def used_bones(self):
        return [b for b in self.bones if b.used]

    def body_bones(self):
        """Used car-space bones; stored part-local slots are a separate palette.

        The twenty-slot Gen2 array remains intact for fixed-layout writers.
        PS2 consumer evidence establishes its 8 + 6*2 semantic partition;
        native platform matrix bytes alone do not prove that consumer contract.
        """
        return [b for b in self.bones if b.used and b.space == "car"]

    def __repr__(self):
        return "<VehicleRig %s %d bones %d parts>" % (
            self.rig_type_name, len(self.bones), len(self.parts))


def _rw_matrix(blob, e, offset):
    """One `RwMatrixTag` as a 4x3 transform, **including a zero basis**.

    Distinct from `_matrix`, which returns None for a zeroed slot because a
    placement array uses zero to mean *"this slot is unused"*. A bone array
    does not: all nineteen are populated on 557 of 557 files, so a zero here
    would be a fact to report rather than a slot to skip, and collapsing it to
    None would make the rig silently shorter than the file says.
    """
    if offset + SIZEOF_MATRIX > len(blob):
        return None
    right = struct.unpack_from(e + "3f", blob, offset)
    up = struct.unpack_from(e + "3f", blob, offset + 16)
    at = struct.unpack_from(e + "3f", blob, offset + 32)
    pos = struct.unpack_from(e + "3f", blob, offset + 48)
    return mesh_mod.from_rw_basis(right, up, at, pos)


def _magnitude(m):
    return max((abs(v) for v in m), default=1.0) or 1.0


def _fits(got, want):
    """Does `got` equal `want` to `RIG_SOLVE_TOLERANCE`, relatively?"""
    scale = max(_magnitude(want), 1.0)
    return max(abs(a - b) for a, b in zip(got, want)) / scale \
        <= RIG_SOLVE_TOLERANCE


def solve_parents(locals_, objects):
    """`[parent index]` for a bone array, or None where a bone does not solve.

    The whole of the graph recovery, and it is arithmetic rather than a search
    over hypotheses: a bone whose parent is `j` satisfies `local . O[j] == O`,
    and a root satisfies `local == O`. See `MAIN_RIG_GRAPHS` for why the two
    arrays mean what this assumes and for the measurement that says so.
    """
    out = []
    for k, obj in enumerate(objects):
        if obj is None or locals_[k] is None:
            out.append(None)
            continue
        if _fits(locals_[k], obj):
            out.append(-1)
            continue
        found = None
        for j, other in enumerate(objects):
            if j == k or other is None:
                continue
            if _fits(mesh_mod.multiply(locals_[k], other), obj):
                found = j
                break
        out.append(found)
    return out


def _gen2_rig(model):
    """The Generation 2 deformation graph, from the offsets in `GEN2_RIG_*`.

    Twenty stored slots: eight body handles plus six part-local IK pairs.
    `bones` retains the physical run for existing fixed-layout writers;
    `body_bones()` and `parts[k].sub_bones` expose the semantic palettes.
    CB3VehicleDeform::Reset copies 8 main matrices and then 8+2*k+j.
    See model.vehiclerig for the independently measured two-link IK contract.
    """
    p, e = model.payload, model.endian
    if len(p) < GEN2_RIG_END:
        return None
    rig = VehicleRig(GEN2)
    rig.rig_type = struct.unpack_from(e + "i", p, GEN2_MAIN_BONE_RIG_TYPE)[0]

    n = GEN2_NUM_MAIN_BONES
    locals_ = [_rw_matrix(p, e, GEN2_MAIN_BONE_MATRICES + SIZEOF_MATRIX * k)
               for k in range(n)]
    skins = [_rw_matrix(p, e, GEN2_MAIN_SKIN_TO_BONE + SIZEOF_MATRIX * k)
             for k in range(n)]
    objects = [mesh_mod.invert(s) if s is not None else None for s in skins]
    # **Generation 2 states no hierarchy, and that is the file speaking.**
    # `solve_parents` returns -1 for all twenty bones on 240 of 240 files --
    # one parent graph across the whole corpus, every bone a root — against
    # Generation 3's single root on 77 of 79. The reason is in the arrays
    # themselves: here `maMainSkinToBoneMatrices[k]` is the exact inverse of
    # `maMainBoneMatrices[k]` on 4,800 of 4,800 pairs, which can only be true
    # if the first is already in OBJECT space; in Generation 3 the same test
    # passes on 42%, because there the first array is parent-relative and the
    # two are inverses only where the parent is the root.
    #
    # So a Generation 2 `VehicleBone.local` is not "the transform to my
    # parent" the way `VehicleBone`'s docstring describes Generation 3's — it
    # is the same object-space transform as `object`, and there is no encoded
    # tree for a consumer to walk. All roots is the answer, not a failure.
    parents = solve_parents(locals_, objects)
    if any(v is None for v in parents):
        rig.refused = RIG_MALFORMED
        return rig

    lengths = list(struct.unpack_from(e + "%df" % n, p,
                                      GEN2_MAIN_BONE_LENGTHS))
    for k in range(n):
        bone = VehicleBone(k)
        bone.parent = parents[k]
        bone.local = locals_[k]
        bone.object = objects[k]
        bone.length = lengths[k]
        # **No name.** `MAIN_BONE_NAMES` and `MAIN_RIG_BONE_ENUMS` are read out
        # of a Revenge prototype's own `GetBoneEnum` table; nothing in the
        # corpus states Generation 2's ordering, and twenty slots cannot be
        # the same list as nineteen. Naming them from Generation 3's table
        # would put invented names on measured bones.
        known_space = getattr(model, "render_encoding", "") == "ps2-dma"
        if k < GEN2_NUM_BODY_BONES:
            bone.space = "car" if known_space else "unverified"
            if known_space:
                from ..model import vehiclerig
                bone.name = vehiclerig.ZONE_ORDER[k]
        else:
            bone.space = "part-local" if known_space else "unverified"
            bone.part_slot, bone.sub_index = divmod(
                k - GEN2_NUM_BODY_BONES, GEN2_NUM_PART_BONES)
            bone.name = "part%d/bone%d" % (bone.part_slot, bone.sub_index)
        # Every one of the twenty is a real matrix on 240 of 240 files, so
        # unlike Generation 3's rig 1 there is no unused tail to mark.
        bone.used = True
        rig.bones.append(bone)

    slots = GEN2_NUM_BODY_PART_SLOTS
    parts = max(0, min(model.num_body_parts, slots))
    types = list(struct.unpack_from(e + "%di" % slots, p, GEN2_BODY_PART_TYPE))
    axes = list(p[GEN2_HINGE_AXES:GEN2_HINGE_AXES + slots])
    angles = list(struct.unpack_from(e + "%df" % slots, p,
                                     GEN2_HINGE_MAX_ANGLES))
    part_bones = list(p[GEN2_BODY_PART_BONE_INDICES:
                        GEN2_BODY_PART_BONE_INDICES
                        + slots * NUM_BONE_INFLUENCES])
    part_weights = list(struct.unpack_from(
        e + "%df" % (slots * NUM_BONE_INFLUENCES), p,
        GEN2_BODY_PART_BONE_WEIGHTS))
    for k in range(parts):
        part = VehiclePartRig(k)
        part.part_type = types[k]
        part.hinge_axis = axes[k]
        # Degrees in both generations — measured -90..130 here and
        # -160..130 in Generation 3, on whole and half degrees throughout.
        part.hinge_max_angle = angles[k]
        base = k * NUM_BONE_INFLUENCES
        part.bones = part_bones[base:base + NUM_BONE_INFLUENCES]
        part.weights = part_weights[base:base + NUM_BONE_INFLUENCES]
        first = GEN2_NUM_BODY_BONES + GEN2_NUM_PART_BONES * k
        indices = list(range(first, first + GEN2_NUM_PART_BONES))
        part.stored_bone_indices = indices
        part.sub_bones = [objects[j] for j in indices]
        part.sub_locals = [locals_[j] for j in indices]
        part.sub_lengths = [lengths[j] for j in indices]
        part.sub_parents = solve_parents(part.sub_locals, part.sub_bones)
        part.mechanism = ("two-link IK" if getattr(model, "render_encoding", "")
                          == "ps2-dma" else "unverified consumer")
        rig.parts.append(part)

    wheels = max(0, min(model.num_wheels, NUM_WHEEL_MATRIX_SLOTS))
    wheel_bones = list(p[GEN2_WHEEL_BONE_INDICES:
                         GEN2_WHEEL_BONE_INDICES
                         + NUM_WHEEL_MATRIX_SLOTS * NUM_BONE_INFLUENCES])
    wheel_weights = list(struct.unpack_from(
        e + "%df" % (NUM_WHEEL_MATRIX_SLOTS * NUM_BONE_INFLUENCES), p,
        GEN2_WHEEL_BONE_WEIGHTS))
    for k in range(wheels):
        base = k * NUM_BONE_INFLUENCES
        rig.wheels[k] = (tuple(wheel_bones[base:base + NUM_BONE_INFLUENCES]),
                         tuple(wheel_weights[base:base + NUM_BONE_INFLUENCES]))
    return rig


def rig_of(model):
    """The deformation graph of a vehicle, or None.

    None — rather than an empty rig — where the layout has no rig this SDK
    reads at all, so *"this generation states no rig"* and *"this file's rig
    does not solve"* stay different answers. The second is a `VehicleRig` whose
    `refused` says why.

    Both generations answer. They do not answer with the same fields: see
    `GEN2_RIG_ABSENT`, which the returned rig carries so a consumer reads the
    difference off the object rather than off a generation check of its own.
    """
    if model is None:
        return None
    if model.family == GEN2:
        return _gen2_rig(model)
    if model.family != GEN3:
        return None
    p, e = model.payload, model.endian
    if len(p) < GEN3_RIG_END:
        return None
    rig = VehicleRig(GEN3)
    rig.rig_type = struct.unpack_from(e + "i", p, GEN3_MAIN_BONE_RIG_TYPE)[0]

    locals_ = [_rw_matrix(p, e, GEN3_MAIN_BONE_MATRICES + SIZEOF_MATRIX * k)
               for k in range(NUM_MAIN_BONES)]
    skins = [_rw_matrix(p, e, GEN3_MAIN_SKIN_TO_BONE + SIZEOF_MATRIX * k)
             for k in range(NUM_MAIN_BONES)]
    objects = [mesh_mod.invert(s) if s is not None else None for s in skins]
    parents = solve_parents(locals_, objects)
    if any(v is None for v in parents):
        rig.refused = RIG_MALFORMED
        return rig

    lengths = list(struct.unpack_from(e + "%df" % NUM_MAIN_BONES, p,
                                      GEN3_MAIN_BONE_LENGTHS))
    live = MAIN_RIG_BONE_COUNT.get(rig.rig_type, NUM_MAIN_BONES)
    for k in range(NUM_MAIN_BONES):
        bone = VehicleBone(k)
        bone.parent = parents[k]
        bone.local = locals_[k]
        bone.object = objects[k]
        bone.length = lengths[k]
        bone.name = main_bone_name(rig.rig_type, k)
        # **`GetNumBones` says how many of the nineteen slots are bones.**
        # Rig 1 uses 17, so slots 17 and 18 are not roots with no children --
        # they are not bones, and an armature that built them would hold two
        # empties nobody can explain.
        bone.used = k < live
        rig.bones.append(bone)

    parts = max(0, min(model.num_body_parts, NUM_BODY_PART_SLOTS))
    types = list(struct.unpack_from(e + "%di" % NUM_BODY_PART_SLOTS, p,
                                    GEN3_BODY_PART_TYPE))
    axes = list(p[GEN3_HINGE_AXES:GEN3_HINGE_AXES + NUM_BODY_PART_SLOTS])
    angles = list(struct.unpack_from(e + "%df" % NUM_BODY_PART_SLOTS, p,
                                     GEN3_HINGE_MAX_ANGLES))
    part_bones = list(p[GEN3_BODY_PART_BONE_INDICES:
                        GEN3_BODY_PART_BONE_INDICES
                        + NUM_BODY_PART_SLOTS * NUM_BONE_INFLUENCES])
    part_weights = list(struct.unpack_from(
        e + "%df" % (NUM_BODY_PART_SLOTS * NUM_BONE_INFLUENCES), p,
        GEN3_BODY_PART_BONE_WEIGHTS))
    attach_bones = list(p[GEN3_ATTACH_POINT_BONE_INDICES:
                          GEN3_ATTACH_POINT_BONE_INDICES
                          + NUM_BODY_PART_SLOTS * NUM_ATTACH_POINTS
                          * NUM_BONE_INFLUENCES])
    attach_weights = list(struct.unpack_from(
        e + "%df" % (NUM_BODY_PART_SLOTS * NUM_ATTACH_POINTS
                     * NUM_BONE_INFLUENCES), p, GEN3_ATTACH_POINT_WEIGHTS))
    sub_lengths = list(struct.unpack_from(
        e + "%df" % (NUM_BODY_PART_SLOTS * NUM_PART_BONES), p,
        GEN3_BODY_PART_BONE_LENGTHS))

    for k in range(parts):
        part = VehiclePartRig(k)
        part.part_type = types[k]
        part.hinge_axis = axes[k]
        part.hinge_max_angle = angles[k]
        base = k * NUM_BONE_INFLUENCES
        part.bones = part_bones[base:base + NUM_BONE_INFLUENCES]
        part.weights = part_weights[base:base + NUM_BONE_INFLUENCES]
        for a in range(NUM_ATTACH_POINTS):
            at = GEN3_BODY_PART_ATTACH_POINTS + SIZEOF_V3D * (
                k * NUM_ATTACH_POINTS + a)
            pos = struct.unpack_from(e + "3f", p, at)
            j = (k * NUM_ATTACH_POINTS + a) * NUM_BONE_INFLUENCES
            part.attach_points.append((
                pos,
                tuple(attach_bones[j:j + NUM_BONE_INFLUENCES]),
                tuple(attach_weights[j:j + NUM_BONE_INFLUENCES])))
        sub_locals, sub_objs = [], []
        for j in range(NUM_PART_BONES):
            n = k * NUM_PART_BONES + j
            sub_locals.append(_rw_matrix(
                p, e, GEN3_BODY_PART_BONE_MATRICES + SIZEOF_MATRIX * n))
            skin = _rw_matrix(
                p, e, GEN3_BODY_PART_SKIN_TO_BONE + SIZEOF_MATRIX * n)
            sub_objs.append(mesh_mod.invert(skin) if skin is not None else None)
        part.sub_parents = solve_parents(sub_locals, sub_objs)
        part.sub_locals = sub_locals
        part.stored_bone_indices = list(range(NUM_PART_BONES))
        part.mechanism = ("independent crumple segments; bonnet chain"
                          if getattr(model, "render_encoding", "") == "ps2-dma"
                          else "unverified consumer")
        part.sub_bones = sub_objs
        part.sub_lengths = sub_lengths[k * NUM_PART_BONES:
                                       k * NUM_PART_BONES + NUM_PART_BONES]
        rig.parts.append(part)

    wheels = max(0, min(model.num_wheels, NUM_WHEEL_MATRIX_SLOTS))
    wheel_bones = list(p[GEN3_WHEEL_BONE_INDICES:
                         GEN3_WHEEL_BONE_INDICES
                         + NUM_WHEEL_MATRIX_SLOTS * NUM_BONE_INFLUENCES])
    wheel_weights = list(struct.unpack_from(
        e + "%df" % (NUM_WHEEL_MATRIX_SLOTS * NUM_BONE_INFLUENCES), p,
        GEN3_WHEEL_BONE_WEIGHTS))
    for k in range(wheels):
        base = k * NUM_BONE_INFLUENCES
        rig.wheels[k] = (tuple(wheel_bones[base:base + NUM_BONE_INFLUENCES]),
                         tuple(wheel_weights[base:base + NUM_BONE_INFLUENCES]))
    return rig


# ---- the collision hull -----------------------------------------------------
#: `CB4VehicleData.mHull` is 832 bytes and exactly one declared type is 832
#: bytes: **`CB4ConvexHullVehicle : CB4ConvexHull`**, both witnesses agreeing
#: member for member. Every array is inline and its counts are in the base
#: class, so nothing here is inferred from a stride:
#:
#:     CB4ConvexHull (the 28-byte base)
#:       +0..+19  five pointers, fixed up at load, ignored here
#:       +20      mxFlags            (2 on 557 of 557)
#:       +24      mu8NumVerts        (16 of a possible 16)
#:       +25      mu8NumPlanes       (14 of a possible 14)
#:       +26      mu8NumEdges        (28 of a possible 28)
#:     +28   maPlaneVertData   14 x CB4ConvexHullPlane   (u8 mau8Verts[4])
#:     +96   maPlaneData       14 x 16 B plane equations
#:     +320  maVertData        16 x 16 B (RwV3d + pad)
#:     +576  maEdgeData        28 x CB4ConvexHullEdge    (u8 vert0, u8 vert1)
#:     +632  maVertWeightData  16 x CB4ConvexHullVertMap (2 floats, 2 u8 bones)
#:
#: **Measured over 557 writable Generation 3 files, and the checks are ones a
#: wrong offset cannot pass:** every face's vertex index and every edge's two
#: vertex indices are below `mu8NumVerts` — **0 violations** — and no bone
#: index exceeds 18, the last of the 19 `maMainBoneMatrices`. Over all **8,912**
#: hull vertices the weight pairs sum to **0.970001 .. 1.000000**, exactly 1.0
#: on 38.3%, never above it, with **0 negative weights** — a partition of unity
#: approached from below, authored to about three parts in a hundred rather than
#: rounded to it. (An earlier draft of this note said "within float rounding",
#: which reads like a measurement and was not one.)
#:
#: **`maVertWeightData` is the join between collision and damage**, and it is
#: why the two are one subsystem rather than two: the hull is skinned to the
#: same bones the body is, so a crumpled car keeps a collision shape.
#:
#: The hull is **not** inside `mBBox` and that is a fact about the data, not a
#: decode fault: the median per-file worst excess is 0.0292 world units and one
#: file reaches 1.05. A collision envelope is padded. Stated rather than
#: asserted, because a bound chosen to pass is not a measurement.
GEN3_HULL = 7616
HULL_FLAGS = 20
HULL_NUM_VERTS = 24
HULL_NUM_PLANES = 25
HULL_NUM_EDGES = 26
HULL_PLANE_VERTS = 28
HULL_PLANES = 96
HULL_VERTS = 320
HULL_EDGES = 576
HULL_VERT_WEIGHTS = 632
HULL_MAX_VERTS = 16
HULL_MAX_PLANES = 14
HULL_MAX_EDGES = 28
#: `CB4ConvexHullPlane.mau8Verts` is four `u8`, and a face with fewer than four
#: corners has to say so somehow. 0xFF is the only value that never indexes a
#: vertex here, so it is read as "this corner is absent" — and because every
#: index below it is checked against `mu8NumVerts`, a face that used 0xFF for
#: something else would show up as an out-of-range corner rather than silently.
HULL_NO_VERT = 0xFF


class VehicleHull(object):
    """`CB4ConvexHullVehicle`, decoded. **Not render geometry.**

    Held apart from the mesh chain deliberately: this is the shape the physics
    collides, its faces carry no material and its vertices carry bone weights
    rather than UVs. Drawing it beside the body as though it were a surface is
    the failure `psw.extents` already had to correct one generation down, where
    78 hulls drew on top of 164,683 triangles.
    """

    __slots__ = ("flags", "vertices", "faces", "edges", "weights", "bones")

    def __init__(self):
        self.flags = 0
        self.vertices = []      # [(x, y, z)]
        self.faces = []         # [(vertex index, ...)] — 3 or 4 corners
        self.edges = []         # [(v0, v1)]
        self.weights = []       # [(w0, w1)] per vertex
        self.bones = []         # [(b0, b1)] per vertex, into maMainBoneMatrices

    def __repr__(self):
        return "<VehicleHull %d verts %d faces %d edges>" % (
            len(self.vertices), len(self.faces), len(self.edges))


#: `CB3ConvexHull` — **Burnout 3's own record**, and not the one above.
#: Located 2026-08-29 at payload offset 4192 on 67 of 67 SLUS-21050 cars, 67
#: of 67 SLPM-65719 and 67 of 67 of the 2004-07-20 prototype. It is a
#: different structure from `CB4ConvexHullVehicle` in every dimension: 1,536
#: bytes rather than 832, five arrays rather than four, and caps of 22 / 40 /
#: 60 where Generation 3 has 16 / 14 / 28.
#:
#: **That difference is why it was missed.** An investigation searched every
#: 4-byte offset of all 67 Burnout 3 headers for the Generation 3 shape,
#: found 0 candidates against 36 of 36 Dominator files as a positive control,
#: and concluded Burnout 3 has no stored hull. The search was sound; the
#: question was about the wrong record.
GEN2_HULL = 4192
GEN2_HULL_SIZE = 1536
#: The six words the record opens with — five array offsets and a constant --
#: identical on every car measured, and what makes the capacities readable
#: straight off them. A file that does not carry them is not this record.
GEN2_HULL_SHAPE = (28, 160, 800, 1152, 1272, 2)
GEN2_HULL_MAX_VERTS = 22


def _gen2_hull_of(model):
    """`CB3ConvexHull` → `VehicleHull`, or None. Checks, never assumes.

    **There is no `mbHullExists` on this layout**, so the record's own six
    opening words are the presence test — which is a stronger one than a
    flag: a wrong offset reads plausible floats out of the wrong bytes, and
    six exact words do not occur by accident.

    The counts are not independent either. `planes == 2 * (verts - 2)` and
    `edges == 3 * (verts - 2)` is Euler's formula for a triangulated convex
    polyhedron, and a file that breaks it is not one this decoder understands.
    """
    p, e = model.payload, model.endian
    base = GEN2_HULL
    if base + GEN2_HULL_SIZE > len(p):
        return None
    if struct.unpack_from(e + "6I", p, base) != GEN2_HULL_SHAPE:
        return None
    faces_at, planes_at, verts_at, edges_at, per_vert = GEN2_HULL_SHAPE[:5]
    n_v, n_p, n_e = p[base + 24], p[base + 25], p[base + 26]
    if not 4 <= n_v <= GEN2_HULL_MAX_VERTS:
        return None
    if n_p != 2 * (n_v - 2) or n_e != 3 * (n_v - 2):
        return None
    hull = VehicleHull()
    hull.flags = struct.unpack_from(e + "I", p, base + 20)[0]
    for k in range(n_v):
        hull.vertices.append(
            struct.unpack_from(e + "3f", p, base + verts_at + 16 * k))
        # **The fifth array IS Generation 3's per-vertex weights and bones,
        # and it is decoded. Superseded 2026-09-03.** This read: *"Generation
        # 3's per-vertex weights and bones have no counterpart here that
        # anybody has read. The array at +1272 is 12 bytes per vertex, two of
        # which index a vertex, and the engine reads it verbatim — measured
        # against EE RAM in a running race. Leaving these empty says 'not
        # read' rather than inventing a zero weight."* The EE-RAM measurement
        # stands; the "nobody has read it" did not survive 2026-08-31, when
        # `model.vehiclehullgen.hull_vertmap` decoded it as
        # `CB3ConvexHullVertMap` — per hull vertex, the deformation influence
        # of the nearest body vertex in the body's finest level.
        #
        # Two floats then two lane bytes, the same 12-byte stride the
        # Generation 3 branch below reads. The lanes are **deformation zone
        # indices**, and they land in `bones` because Generation 2's eight
        # body bones ARE its eight deformation zones: measured 0..7 with no
        # other value on **11,455 hull vertices over 741 files in 13 builds**
        # that carry the record (every `.BGV` under `Reversing/Source Files`
        # whose six opening words match `GEN2_HULL_SHAPE`), and reproducing
        # the nearest body vertex's own stored influence on 1,035 of 1,035
        # records of the 67 SLUS-21050 cars at LOD 3 (re-measured
        # independently 2026-09-03; 892/911/925 and 472/502/525 at LOD
        # 0/1/2). The reading is stated rather than assumed, which is why
        # this comment says zone lane and the field says bone.
        #
        # Nothing downstream changes shape: `editable_hull_of` still answers
        # None for this family, so `model.vehicleedit` and `codecs.bgvwrite`
        # neither export nor compare these two members for a Generation 2
        # vehicle. What it does change is that
        # `test_bgvmodel.test_every_skin_join_names_a_bone_of_this_rig` now
        # has Generation 2 hull joins to check instead of iterating an empty
        # list — a 0-of-0 denominator that could not fail.
        at = base + per_vert + 12 * k
        hull.weights.append(struct.unpack_from(e + "2f", p, at))
        hull.bones.append((p[at + 8], p[at + 9]))
    for k in range(n_p):
        at = base + faces_at + 3 * k
        corners = tuple(p[at:at + 3])
        if max(corners) < n_v:
            hull.faces.append(corners)
    for k in range(n_e):
        at = base + edges_at + 2 * k
        if p[at] < n_v and p[at + 1] < n_v:
            hull.edges.append((p[at], p[at + 1]))
    return hull


def hull_of(model):
    """The vehicle's convex collision hull, or None. **Both families.**

    Generation 3 reads `CB4ConvexHullVehicle` and only where `mbHullExists`
    says so — the flag is the file's own statement, and reading the bytes
    without it would decode whatever happens to be there on a layout that has
    no hull. Generation 2 reads `CB3ConvexHull`, whose layout carries no such
    flag and whose six opening words serve as one instead.
    """
    if model is None:
        return None
    if model.family == GEN2:
        return _gen2_hull_of(model)
    if model.family != GEN3 or not model.hull_exists:
        return None
    p, e = model.payload, model.endian
    base = GEN3_HULL
    if base + 832 > len(p):
        return None
    hull = VehicleHull()
    hull.flags = struct.unpack_from(e + "I", p, base + HULL_FLAGS)[0]
    n_v = p[base + HULL_NUM_VERTS]
    n_p = p[base + HULL_NUM_PLANES]
    n_e = p[base + HULL_NUM_EDGES]
    if n_v > HULL_MAX_VERTS or n_p > HULL_MAX_PLANES or n_e > HULL_MAX_EDGES:
        return None
    for k in range(n_v):
        hull.vertices.append(
            struct.unpack_from(e + "3f", p, base + HULL_VERTS + 16 * k))
        w0, w1 = struct.unpack_from(e + "2f", p,
                                    base + HULL_VERT_WEIGHTS + 12 * k)
        hull.weights.append((w0, w1))
        at = base + HULL_VERT_WEIGHTS + 12 * k + 8
        hull.bones.append((p[at], p[at + 1]))
    for k in range(n_p):
        at = base + HULL_PLANE_VERTS + 4 * k
        corners = tuple(v for v in p[at:at + 4]
                        if v != HULL_NO_VERT and v < n_v)
        if len(corners) >= 3:
            hull.faces.append(corners)
    for k in range(n_e):
        at = base + HULL_EDGES + 2 * k
        if p[at] < n_v and p[at + 1] < n_v:
            hull.edges.append((p[at], p[at + 1]))
    return hull


def editable_hull_of(model):
    """The vehicle's hull **if a person can edit it**, else None.

    Not `hull_of`, which answers for both families since Burnout 3's
    `CB3ConvexHull` was located on 2026-08-29. The two questions differ for
    exactly one generation and the difference is measured:

    * Generation 3's `CB4ConvexHullVehicle` carries per-vertex **bones and
      weights**, both decoded here, so a vertex can be moved and the planes of
      the faces that use it regenerated with nothing left behind that nobody
      can recompute.
    * Generation 2's carries a 12-byte-per-vertex array at +1272 which **the
      engine reads rather than building** — the loaded copy of an authored
      car's hull was found in EE RAM at eight addresses and compared with the
      file, and that array was identical. Moving a vertex would leave it
      describing a shape that had changed.

      **Corrected 2026-09-03.** That bullet used to say the array was one
      "that nobody has decoded". It was decoded on 2026-08-31 as
      `CB3ConvexHullVertMap` and `_gen2_hull_of` now returns it, so the
      refusal no longer rests on an unread field: it rests on the fact that
      nothing here re-derives the map after a vertex moves.
      `model.vehiclehullgen.hull_vertmap` can — it needs the body's own
      points and influence words, which the same file carries — so making a
      Generation 2 hull editable is now a decision about the record schema
      and a writer, not a missing measurement. Until somebody takes it, this
      answers None and says why.

    A Burnout 3 hull is therefore read-only, and it is not hidden: it draws in
    the Explorer, it travels in the bundle's collision payload, and
    `model.vehiclehull` swaps a whole one at authoring time, ranked by shape,
    inventing nothing.

    **Three consumers need this and one of them had it privately.** The record
    writer, the record reader and the vertex writer must agree about whether a
    hull exists, or a freshly exported bundle refuses on an unedited round
    trip — which is what happened for the hours between `hull_of` learning
    the second family and this function existing.
    """
    if model is None or getattr(model, "family", None) == GEN2:
        return None
    return hull_of(model)


def hull_scene(model, name="hull"):
    """The hull as a `mesh.Scene`, for the bundle's collision payload.

    One mesh at the identity: the hull is authored in the car's own space, the
    same space the body is, so it needs no placement and inventing one would
    state a structure the file does not have.

    A face of four corners is emitted as two triangles rather than a quad
    because `model.mesh` is a triangle model; the edge list is carried in the
    record instead, which is where a corner count survives.
    """
    hull = hull_of(model)
    if hull is None or not hull.faces:
        return None
    geo = mesh_mod.Mesh(name=name, vertices=list(hull.vertices),
                        materials=["collision_hull"])
    # **The tag travels as the material name**, the idiom `model.collision`
    # established: a viewer shows the slot, and nothing has to parse a label
    # to know this is not paint.
    for face in hull.faces:
        for i in range(1, len(face) - 1):
            geo.triangles.append(
                mesh_mod.Triangle(face[0], face[i], face[i + 1], 0))
    scene = mesh_mod.Scene(name="vehicle collision")
    scene.place(scene.add_mesh(geo), None, label=name)
    return scene


#: **`maPlaneData` and `maEdgeData` are derived, and both derivations are
#: decided by the file rather than chosen.** That is what makes a hull vertex
#: authorable at all: an editor that moved a vertex and left the planes alone
#: would leave a hull whose own faces no longer bound its own points.
#:
#: The plane of face `k` is `(n, n.a)` where `n = normalise((b-a) x (c-a))` for
#: the first three corners **in the order `mau8Verts` stores them**. Measured
#: over every face of every hull in the writable Generation 3 corpus:
#:
#: * the sign is the corner order's on **7,798 of 7,798** faces — no exception,
#:   so nothing has to be assumed about winding;
#: * `w == n.a` on **7,798 of 7,798**;
#: * the residual against the stored plane is a median of **1.18e-08**, a 99th
#:   percentile of 0.00118 and a worst of 0.0118.
#:
#: **"Outward-facing" is refuted and was the obvious guess**: 800 of 7,798
#: stored normals have hull vertices on the far side, by up to 3.47. Had the
#: sign been taken from that rule instead, one face in ten would have been
#: written back inverted.
#:
#: `maEdgeData` is the set of adjacent corner pairs of the faces, **equal on
#: 557 of 557 files** — so it is regenerated rather than edited too.
#:
#: The residual is why regeneration is **local**: a plane recomputed here is not
#: bit-identical to the one Criterion's tool wrote, so `bgvwrite` rewrites only
#: the faces whose vertices actually moved and carries the rest. An unedited
#: file is byte-exact because nothing is recomputed at all.
HULL_DERIVED = ("maPlaneData", "maEdgeData")


def face_plane(vertices, face):
    """`(nx, ny, nz, w)` for one hull face, or None if it is degenerate.

    The single owner of the derivation. The reader checks stored planes against
    it and the writer regenerates from it, so the two cannot drift — the same
    reason `codecs.bgd`'s `RECORD_SCHEMA` is read in both directions.
    """
    if len(face) < 3:
        return None
    a, b, c = (vertices[face[0]], vertices[face[1]], vertices[face[2]])
    u = (b[0] - a[0], b[1] - a[1], b[2] - a[2])
    v = (c[0] - a[0], c[1] - a[1], c[2] - a[2])
    n = (u[1] * v[2] - u[2] * v[1],
         u[2] * v[0] - u[0] * v[2],
         u[0] * v[1] - u[1] * v[0])
    length = (n[0] * n[0] + n[1] * n[1] + n[2] * n[2]) ** 0.5
    if length < 1e-12:
        return None
    n = (n[0] / length, n[1] / length, n[2] / length)
    return n + (n[0] * a[0] + n[1] * a[1] + n[2] * a[2],)


def hull_edges(faces):
    """Every edge of a hull, as sorted vertex-index pairs, from its faces.

    Derived, and measured equal to `maEdgeData` on 557 of 557 files. Returned
    sorted so a writer emits a deterministic order.
    """
    out = set()
    for face in faces:
        for i in range(len(face)):
            x, y = face[i], face[(i + 1) % len(face)]
            out.add((min(x, y), max(x, y)))
    return sorted(out)


def body_part_type_name(value):
    """`EVehicleBodyPart` as a word, or a description of an unknown value.

    A description rather than a name for anything the enum does not declare:
    naming it would state an identity the witnesses do not, and this is the
    field a Blender object is about to be *called*.
    """
    return BODY_PART_TYPES.get(value) or "body part type %d" % value


# ---- tag points -------------------------------------------------------------
#: `mpaTagPoints` is `CB4VehicleTag *[18]` and `EB4VehicleTags` declares
#: exactly eighteen kinds plus its count sentinel `eVT_NumPoints`. The two
#: numbers agreeing is what says slot `k` of the pointer array is tag kind `k`;
#: `mauTagPointCounts[k]` is how many that slot holds.
#:
#: **These are the vehicle's lights, its exhausts and its axle centers**, and
#: they were classified as unread for as long as nobody opened the enum.
GEN3_TAG_POINTS = 8452                  # CB4VehicleTag *[18]
GEN3_TAG_POINT_COUNTS = 8524            # u8[18]

#: **Generation 2 has them too, and this is the only field of its 4,848-byte
#: tail anything has located.** Found by an exhaustive pass over +112..+5856
#: looking for the structures Generation 3 declares: no bone rig closes there,
#: no `CB4ConvexHullVehicle` record is shaped there, and exactly one run of 18
#: words addresses the payload — at +5732, with the counts immediately after
#: at +5804, which is the same `pointers then counts` adjacency Generation 3
#: has at +8452 / +8524.
#:
#: Every Generation 3 oracle then agrees, over 120 sampled files: pointer and
#: count agree about presence on **2,160 of 2,160** slots, **2,778 of 2,794**
#: decoded positions lie inside the car's own decoded geometry, and
#: `mPosAndSize`'s fourth component is **1.0 on 2,794 of 2,794** — the same
#: constant Generation 3 carries. Headlights come out symmetric at x = +-0.602
#: with a normal of (0, 0, 1) and exhausts at the back pointing (0, 0, -1).
#:
#: **`RunningLights` is authored here and never in Generation 3** — 60 tags
#: against 0 — so a kind recorded as declared-and-unused one generation up is
#: used one generation down. The 16 positions outside the bounds are stated
#: rather than tuned away: the bound is the geometry this SDK decodes, and a
#: tag may sit slightly outside it.
GEN2_TAG_POINTS = 5732
GEN2_TAG_POINT_COUNTS = 5804
NUM_TAG_KINDS = 18
SIZEOF_TAG = 48

#: **A tag array's payload offset must be a multiple of this.**
#:
#: Every consumer of a tag record reads it with `lq`/`lqc2`, and the R5900
#: masks the low four bits of an `lq` address instead of raising an exception,
#: so a misaligned array reads the wrong bytes and nothing says so. Measured
#: over all 107 retail Burnout 3 PS2 vehicles: **1,149 of 1,149** live
#: `mpaTagPoints[k]` values are congruent to 0 mod 16, 0 exceptions.
TAG_ALIGNMENT = 16

#: **Two more file-absolute pointers into the same carried tail, and this
#: module used to know of eighteen.** Each addresses a structure whose byte at
#: `+0x40` is a record count and whose word at `+0x3c` reaches the records.
#: `0x00287f20` — a virtual method reached through the vtable at `0x004de180`
#: -- walks that count and builds one **80-byte** element per record into a
#: stack array with room for **twelve**. It carries no bound of its own: the
#: count in the file *is* the bound.
#:
#: Measured on ten retail Generation 2 vehicles across two families: both words
#: are non-zero and in range on all ten, the second sits exactly `0x1810` after
#: the first on all ten, and the counts run **9 to 11 — never 12**. Retail
#: leaves a slot spare, which is why the ceiling had never been felt.
#:
#: **CORRECTED 2026-08-23 over the whole NTSC-U build, and the superseded text
#: is kept above because somebody will re-run its search.** Over all **67**
#: retail Burnout 3 PS2 vehicles the second word sits **`0x1C10` = 7,184**
#: after the first — which is `model.soundesm.SPAN` exactly, and that module
#: reached the same number independently on 168 corpus files across three
#: titles, so the two are one measurement rather than two. And the high
#: block's count runs **7 to 11**, not 9 to 11: five vehicles carry 7, and a
#: sample of ten did not contain one. The ceiling claim is untouched --
#: **never 12 on any of the 67** — and it is the ceiling that is load-bearing.
#:
#: A sample of ten is how both errors happened, and `0x1810` was the more
#: expensive of the two: it is a plausible-looking constant that no file
#: satisfies, so anything checking it would have refused every vehicle.
#:
#: **Recorded because carrying these two unrelocated cost a stack smash.** An
#: authored car whose tail moved left them addressing the *donor's* layout; the
#: count byte then read whatever geometry happened to lie at that offset — 95
#: on one build, 163 on another — and the consumer wrote 7,600 bytes into a
#: 960-byte frame, destroying every caller above it. See
#: `model.carbuild._patch_header`.
GEN2_TAIL_STRUCT_POINTERS = (5852, 5856)

#: Inside one of those structures: the record array, and the record count.
GEN2_TAIL_STRUCT_RECORDS = 0x3C
GEN2_TAIL_STRUCT_COUNT = 0x40

#: What the consumer has room for. **A count above this overruns its stack**,
#: so a writer may not emit one and `carbuild.verify` refuses it.
GEN2_TAIL_STRUCT_CAPACITY = 12

#: `EB4VehicleTags`, identical on both witnesses, count sentinel 18.
#:
#: **Three of the eighteen are declared and never authored**, across the whole
#: writable Generation 3 corpus: `RunningLights`, `BluesAndTwos` and
#: `RedsAndTwos` hold 0 of 12,152 tag points. The last two are an emergency
#: vehicle's beacons, and no shipped Revenge or Dominator car is one. Recorded
#: because an empty slot and an unread slot look identical from outside.
TAG_KINDS = (
    "FrontLights", "RearLights", "BrakeLights", "RunningLights",
    "ReverseLights", "LeftIndicators", "RightIndicators", "StrobePoints",
    "ExhaustPoints", "GlassPoints", "SteamPoints", "FirePoints",
    "BluesAndTwos", "RedsAndTwos", "FrontAxleCentre", "RearAxleCentre",
    "FrontArticulationPoint", "RearArticulationPoint",
)
assert len(TAG_KINDS) == NUM_TAG_KINDS, "TAG_KINDS must cover eVT_NumPoints"

#: `CB4VehicleTag`, 48 bytes, both witnesses agreeing member for member:
#:
#:     +0   mPosAndSize          RwV4d — position, then `size`
#:     +16  mNormalAndConeAngle  RwV4d — direction, then a cone term
#:     +32  mColour              32 bits
#:     +36  marWeights[2]        two floats
#:     +44  mau8BoneIndices[2]   two indices into maMainBoneMatrices
#:
#: **A tag is skinned to the same rig as everything else** — the fifth join of
#: that exact shape in this file, after the hull's `CB4ConvexHullVertMap`, the
#: body parts, the attach points and the wheels. So a headlight follows a
#: crumpling wing rather than staying where the undamaged car had it.
TAG_POSITION = 0
TAG_SIZE = 12
TAG_NORMAL = 16
TAG_CONE = 28
TAG_COLOUR = 32
TAG_WEIGHTS = 36
TAG_BONES = 44

#: **`mpaTagPoints[k]` is an offset from the start of the payload**, solved by
#: the only test that separates the three candidate readings: scored by how
#: many populated slots put every one of their points inside the car's own
#: `mBBox`, the file-relative reading takes **5,810** against **981** and
#: **803** for the two record-relative ones. That comparison is the claim, it
#: is a ratio near six to one, and it is what settles the base. The two
#: refused readings do not miss by centimetres — they put a headlight hundreds
#: of metres from the car.
#:
#: **The containment half of that sentence is not a rule, and this is the
#: graded form of it** (register row RC-V20). It used to read *"12,152 tags
#: decode, all inside `mBBox`"*, and as a universal that does not reproduce.
#: Measured 2026-09-06 by
#: `python reconciliation/harnesses/tagbox.py`, through
#: `bgv.VehicleContainerCodec` + `tag_points`, with the box from
#: `bbox_inf`/`bbox_sup` on Generation 3 and from `carbuild.OFF_BBOX_INF` /
#: `OFF_BBOX_SUP` (+3728/+3712, what `CB4VehiclePhysics::Prepare` reads) on
#: Generation 2:
#:
#:     Burnout 3 NTSC-U  PVEH        107 files  2,399 tags   35 outside
#:       BrakeLights 8, ReverseLights 6, Left/RightIndicators 5+5,
#:       FrontLights 4, ExhaustPoints 2, RearLights 2, FirePoints 1,
#:       Front/RearArticulationPoint 1+1
#:     Revenge   NTSC-U  PVEH/HIGH    31 files    749 tags   49 outside
#:       StrobePoints 37, ExhaustPoints 8, BrakeLights 2, ReverseLights 2
#:
#: 84 of 3,148, so **1 tag in 37 is outside its own car's box** — far too many
#: for a rule and far too few to disturb the 5,810/981/803 comparison above.
#: The box read is not the suspect: on `CAR1A.BGV` the drawn geometry's upper
#: corner equals `bbox_sup` to the float on all three axes.
#:
#: **Which population and which box the 12,152 was taken over is**
#: **NOT MEASURED**, so that figure is kept here as the original scoring's own
#: and is not restated as a property of the corpus; the three NTSC-U retail
#: Generation 2/3 vehicle populations this project holds carry 6,868 tags in
#: 3,269 populated slots (measured the same day, same instrument), which is
#: not 12,152 either. The consumer rule that follows from all of it: **a
#: consumer may frame on these points and may not clip by them** --
#: `bgv.vehicle_markers` states it where a viewer reads it.
#:
#: The bone half is untouched and was not re-measured here: **all 24,304 bone
#: indices name one of the nineteen main bones**.
TAG_POINTER_BASE = "file"

#: What was measured about the two scalars, so nobody reads more into them.
#: `mPosAndSize`'s fourth component is **1.0 on 12,152 of 12,152**, so nothing
#: in the corpus exercises it as a size. The cone term takes exactly two values,
#: **1.0 on 12,117 and 0.2 on 35**. And the direction is *not* always unit --
#: 515 of 12,152 have magnitudes clustering at 0.800, 0.832, 1.108 and 1.200 --
#: so it is carried as read and never normalized.
TAG_SIZE_CONSTANT = 1.0
TAG_CONE_VALUES = (1.0, 0.2)


class VehicleTag(object):
    """One `CB4VehicleTag`: a light, an emitter or an axle center."""

    __slots__ = ("kind", "index", "position", "size", "normal", "cone",
                 "colour", "bones", "weights")

    def __init__(self, kind, index):
        self.kind = kind            # 0..17, an EB4VehicleTags value
        self.index = index          # position within its own kind's array
        self.position = (0.0, 0.0, 0.0)
        self.size = 0.0
        self.normal = (0.0, 0.0, 0.0)
        self.cone = 0.0
        self.colour = (0, 0, 0, 0)
        self.bones = (0, 0)
        self.weights = (0.0, 0.0)

    @property
    def kind_name(self):
        return tag_kind_name(self.kind)

    @property
    def label(self):
        return "%s[%d]" % (self.kind_name, self.index)

    def __repr__(self):
        return "<VehicleTag %s>" % self.label


def tag_kind_name(value):
    """`EB4VehicleTags` as a word, or a description of a value it lacks."""
    if 0 <= value < len(TAG_KINDS):
        return TAG_KINDS[value]
    return "vehicle tag kind %d" % value


#: An Xbox 360 vehicle's header is the PS2 one with 144 more bytes before the
#: rig (`codecs.bgvx360render._Rig`), and the tag arrays follow it. **Measured
#: 2026-12-23** over the 134 vehicles of a retail disc: pointer and count agree
#: about presence on every slot of all 134; the counts equal the PS2 car's on
#: 110 of 123 pairs, and on 81 of those 110 every point is the same to 0.001.
#: The other cars were re-tagged for the console.
X360_HEADER_SHIFT = 144


def tag_points(model):
    """Every `CB4VehicleTag` this vehicle declares, in kind then index order.

    **Both families.** Generation 3 states the arrays at +8452 / +8524 and
    Generation 2 at +5732 / +5804 — see `GEN2_TAG_POINTS` for how the second
    pair was found and what agrees with it. An empty list where the layout has
    none, and a kind whose count is zero contributes nothing: the pointer and
    the count agree about presence on **10,026 of 10,026** Generation 3 slots
    and **2,160 of 2,160** sampled Generation 2 ones, so neither has to be
    believed without the other.
    """
    out = []
    if model is None or model.family not in (GEN2, GEN3):
        return out
    p, e = model.payload, model.endian
    at_ptrs, at_counts = ((GEN2_TAG_POINTS, GEN2_TAG_POINT_COUNTS)
                          if model.family == GEN2
                          else (GEN3_TAG_POINTS, GEN3_TAG_POINT_COUNTS))
    if model.version == 0x25 and e == ">":
        at_ptrs += X360_HEADER_SHIFT
        at_counts += X360_HEADER_SHIFT
    if len(p) < at_counts + NUM_TAG_KINDS:
        return out
    ptrs = struct.unpack_from(e + "%dI" % NUM_TAG_KINDS, p, at_ptrs)
    counts = p[at_counts:at_counts + NUM_TAG_KINDS]
    for kind in range(NUM_TAG_KINDS):
        at, n = ptrs[kind], counts[kind]
        if not at or not n or at + SIZEOF_TAG * n > len(p):
            continue
        for i in range(n):
            o = at + SIZEOF_TAG * i
            tag = VehicleTag(kind, i)
            tag.position = struct.unpack_from(e + "3f", p, o + TAG_POSITION)
            tag.size = struct.unpack_from(e + "f", p, o + TAG_SIZE)[0]
            tag.normal = struct.unpack_from(e + "3f", p, o + TAG_NORMAL)
            tag.cone = struct.unpack_from(e + "f", p, o + TAG_CONE)[0]
            tag.colour = tuple(p[o + TAG_COLOUR:o + TAG_COLOUR + 4])
            tag.weights = struct.unpack_from(e + "2f", p, o + TAG_WEIGHTS)
            tag.bones = (p[o + TAG_BONES], p[o + TAG_BONES + 1])
            out.append(tag)
    return out


# ---- payloads ---------------------------------------------------------------
#: The cargo a truck carries and sheds in a crash. `mpaPayloadSets` is
#: `CB4VehiclePayloadSet *`, `mn8NumPayloadSets` how many, and each set holds
#: `CB4VehiclePayload` records of 80 bytes.
#:
#:     CB4VehiclePayloadSet (12)      CB4VehiclePayload (80)
#:       +0  mn8NumPayloads             +0   mPartID      a CGtID
#:       +4  mxFlags                    +8   mxFlags
#:       +8  mpaPayloads                +12  mnPartIndex
#:                                      +16  mPosition    RwMatrixTag
#:
#: **Two closures and one name recovery.** The sets' counts sum to
#: `mn8NumPayloads` on **42 of 42** files that carry any; the sub-array pointer
#: is relative to **its own set record**, which is the convention this format
#: uses everywhere and is the only one of five candidates under which every
#: payload's `mPosition` basis is orthogonal (42 of 42); and `mPartID` decodes
#: through `core.gtid` to **eleven English prop names repeated 668 times** --
#: `OILDRUM`, `SACK01`, `WOODCRATE`, `LOG`, `TIMBER`, `WOODENCRATE`,
#: `GASBOTTLE`, `CARDBOARDBOX`, `SUITCASE02`, `CONTAINER`, `RUCKSACK01`.
#:
#: That last is the case `core.gtid`'s own warning is about — every 8-byte
#: value below `40**12` decodes to a legal GtID string, and a blind sweep of
#: six `.bgv` produced 161,926 meaningless "names". The discriminators here are
#: that the **member is declared `mPartID`** at a 64-bit type, and that the
#: decodings are eleven words repeated rather than 668 distinct ones. Read on
#: the wrong base the same field gave gibberish, which is what says the base
#: matters and that this one is right.
GEN3_PAYLOAD_SETS = 8544
GEN3_PAYLOADS = 8548
GEN3_NUM_PAYLOAD_SETS = 8552
GEN3_NUM_PAYLOADS = 8553
GEN3_CURRENT_PAYLOAD_SET = 8554
GEN3_ESMS = 8556
SIZEOF_PAYLOAD_SET = 12
SIZEOF_PAYLOAD = 80
MAX_PAYLOAD_SETS = 8

#: `mn8CurrentPayloadSet` is **-1 on 557 of 557** files: which set is loaded is
#: a runtime choice and the file always ships the sentinel.
PAYLOAD_SET_NONE = -1


class VehiclePayload(object):
    """One `CB4VehiclePayload`: a prop, where it rides, and on what."""

    __slots__ = ("set_index", "index", "part_id", "part_name", "flags",
                 "part_index", "transform")

    def __init__(self, set_index, index):
        self.set_index = set_index
        self.index = index
        self.part_id = 0
        #: The `CGtID` decoded, or "" where it does not decode. A name rather
        #: than a number because the whole point of a reversible encoding is
        #: that it carries one.
        self.part_name = ""
        self.flags = 0
        #: 0..12 across the corpus, which is `EVehicleBodyPart`'s range — and
        #: that is an observation, **not a binding**. Nothing here measures
        #: which part a sack rides on, so the number is carried as read.
        self.part_index = 0
        self.transform = None

    def __repr__(self):
        return "<VehiclePayload %s>" % (self.part_name or self.part_id)


class VehiclePayloadSet(object):
    """One `CB4VehiclePayloadSet`: an alternative load for this vehicle."""

    __slots__ = ("index", "flags", "payloads")

    def __init__(self, index):
        self.index = index
        self.flags = 0
        self.payloads = []

    def __repr__(self):
        return "<VehiclePayloadSet %d, %d payloads>" % (self.index,
                                                        len(self.payloads))


def payload_sets(model):
    """Every `CB4VehiclePayloadSet` this vehicle declares.

    Empty on the 515 of 557 Generation 3 files that carry none — their pointer
    and their count are both zero, and those two agree on every file.
    """
    from ..core import gtid

    out = []
    if model is None or model.family != GEN3:
        return out
    p, e = model.payload, model.endian
    if len(p) < GEN3_ESMS:
        return out
    base = struct.unpack_from(e + "I", p, GEN3_PAYLOAD_SETS)[0]
    n_sets = struct.unpack_from("b", p, GEN3_NUM_PAYLOAD_SETS)[0]
    if not base or n_sets <= 0 or n_sets > MAX_PAYLOAD_SETS:
        return out
    if base + SIZEOF_PAYLOAD_SET * n_sets > len(p):
        return out
    for i in range(n_sets):
        at = base + SIZEOF_PAYLOAD_SET * i
        count = struct.unpack_from("b", p, at)[0]
        record = VehiclePayloadSet(i)
        record.flags = struct.unpack_from(e + "I", p, at + 4)[0]
        # **Relative to this set record**, the convention every pointer in this
        # format follows — see the note above for the four readings it beat.
        rel = struct.unpack_from(e + "I", p, at + 8)[0]
        payloads = at + rel
        if count > 0 and rel and payloads + SIZEOF_PAYLOAD * count <= len(p):
            for j in range(count):
                o = payloads + SIZEOF_PAYLOAD * j
                item = VehiclePayload(i, j)
                item.part_id = struct.unpack_from(e + "Q", p, o)[0]
                try:
                    item.part_name = gtid.decode(item.part_id)
                except Exception:               # a value the encoding rejects
                    item.part_name = ""
                item.flags = struct.unpack_from(e + "I", p, o + 8)[0]
                item.part_index = struct.unpack_from("b", p, o + 12)[0]
                item.transform = _rw_matrix(p, e, o + 16)
                record.payloads.append(item)
        out.append(record)
    return out

#: **`mapWheelObject`'s three slots are one wheel at three speeds**, and the
#: index into them is a runtime float. From `RenderVehicle`'s wheel loop, which
#: is identical in both Generation 3 witnesses — see `wheel_placements` for the
#: addresses and the corpus corroboration.
#:
#: The bands are `fabsf(CB4VehicleParams.marWheelSpeeds[i])`, and each higher
#: one falls back to a lower slot when its own is null, so slot 0 is the one
#: every wheel draws at rest and the only one that must exist.
WHEEL_SPEED_BANDS = ((0, 0.0), (1, 25.0), (2, 50.0))
#: The slot a still vehicle draws, which is the one an exporter wants.
WHEEL_REST_OBJECT = 0

#: Why a bundle carries no geometry for slots 1 and 2. A sentence rather than a
#: silence, because "this wheel was left out" and "this wheel could not be
#: read" are different facts and the previous refusal was the second.
WHEEL_SPEED_VARIANT_NOTE = (
    "mapWheelObject[1] and [2] are the same wheel drawn at speed -- the engine "
    "picks between them by |marWheelSpeeds[i]| at 25 and 50, falling back to "
    "slot 0 -- so drawing them would stand a second wheel inside the first")

#: The search that could not answer this, kept because it was the right search
#: of the wrong place and the next person will reach for it again. **The join
#: is not in the file because there is no join**: every wheel draws one object
#: and the selector is a runtime speed.
SURPLUS_WHEEL_SEARCH_SUPERSEDED = (
    "every offset of the header was read as u8[6] and as u16[6] and the only "
    "arrays that could index the three object slots are constant zero; that "
    "was correct, and the reason is that mapWheelObject is indexed by wheel "
    "speed rather than by wheel")

#: What the twelve words of a `CB4VehicleLODDataBase` are relative to. **Solved
#: per file, never selected by version.**
#:
#: The whole of T426 is here. Version 0x14 stores each object slot as an offset
#: from the *start of the payload*; every later version stores it from the LOD
#: record that holds it. Read a 0x14 file under the later convention and the
#: slots miss their objects by exactly `lod_offset` — on the file that settled
#: it, `0x1728 - 0x16E0 = 0x48`, which is `SIZEOF_LOD_DATA` and is the value
#: retail actually stores.
#:
#: A version table would be right about the six version words this corpus holds
#: and silent about every one it does not, so the base is *measured*: the object
#: records tile at `12 + 16 * meshes` under exactly one of the two readings, and
#: a wrong base does not tile by accident. Measured over the whole corpus --
#: 0x14 file-relative on 214 of 214, every other PS2 version record-relative on
#: 881 of 881, and **no file where both readings tile**, so the test never has
#: to break a tie it cannot justify.
#:
#: Pointers *inside* a record — the mesh array, the render chains — stay
#: relative to their own record on every version, including 0x14 (840 of 840
#: objects and 1,950 of 1,950 meshes). Only these twelve words moved.
SLOT_BASE_RECORD = "record"
SLOT_BASE_FILE = "file"

#: How far a mesh's render data may run before the walk gives up. The chain
#: ends on its own terminating tag, so this only has to be larger than any real
#: block.
#:
#: **This was 0x10000 until 2026-08-21, and 0x10000 is smaller than the corpus.**
#: The note it carried — *"the largest measured is under 8 KB"* — was measured
#: on Burnout 3, and Burnout 3 is the one family in which it is true. Over
#: **3,318 walkable vehicle files** the 64 KB window silently drops **369 render
#: chains across 32 files**, every one of them a single `ret` tag whose own `qwc`
#: declares 65,568 to 135,184 bytes: Burnout 1's `PVEH/CAR1..6.BGV` and Burnout
#: Revenge's `HIGH/`, `LOWR/` and `MEDI/` cars. Widening the window to 256 KB
#: recovers all 369 and **loses nothing** — 0 chains that walked before stop
#: walking, because a chain still ends at its own terminating tag and the span
#: only bounds the search.
#:
#: The cost of the old value was not an error anywhere. `render_blocks` skips a
#: chain that does not terminate, so `PVEH/HIGH/US/CAR1C.BGV` decoded with its
#: body's largest continuation block missing and rendered as a car with an open
#: rear quarter — correct counts, correct extents, a hole. `render_blocks` now
#: reports what it skips; see its `dropped` argument.
MAX_RENDER_SPAN = 0x40000


class VehicleMesh(object):
    """One `CB4VehicleMesh`: a material and up to two render-data blocks."""

    __slots__ = ("index", "offset", "render_first", "render_rest", "flags",
                 "alpha", "texture_index", "source_opacity",
                 "current_opacity", "shininess")

    def __init__(self, index, offset):
        self.index = index
        self.offset = offset

    @property
    def render_offsets(self):
        """The block offsets that are actually present, first then rest."""
        return [o for o in (self.render_first, self.render_rest) if o]

    def __repr__(self):
        return "<VehicleMesh %d flags=0x%04X tex=%d>" % (
            self.index, self.flags, self.texture_index)


class VehicleObject(object):
    """One `CB4VehicleObject`: a drawable part as a list of meshes."""

    __slots__ = ("role", "slot", "offset", "num_meshes", "glass_mesh_index",
                 "normal_shift_raw", "meshes")

    def __init__(self, role, slot, offset):
        self.role = role            # "body", "bodypart" or "wheel"
        self.slot = slot
        self.offset = offset
        self.meshes = []

    @property
    def label(self):
        return self.role if self.role == "body" else "%s[%d]" % (self.role,
                                                                 self.slot)

    @property
    def has_glass(self):
        """`mn8GlassMeshIndex` is -1 when the object carries no glass mesh."""
        return self.glass_mesh_index is not None and self.glass_mesh_index >= 0

    def extent(self):
        """`12 + 16 * n` — the bytes this record and its meshes occupy.

        The records tile: this is what the next object's offset must be, and
        checking that is what turned "these offsets look plausible" into "this
        is the layout".
        """
        return SIZEOF_OBJECT + SIZEOF_MESH * self.num_meshes

    def __repr__(self):
        return "<VehicleObject %s %d meshes>" % (self.label, self.num_meshes)


class VehicleLod(object):
    """One `CB4VehicleLODDataBase`: a body, some body parts, some wheels.

    **How many of each depends on the family and the record does not say.**
    Twelve words either way; Generation 2 divides them 1 + 6 + 5 and
    Generation 3 divides them 1 + 8 + 3. See `NUM_BODY_PART_SLOTS_GEN2` for
    the four measurements that settle the boundary.
    """

    __slots__ = ("level", "offset", "slots", "body", "body_parts", "wheels", "debris")

    def __init__(self, level, offset, parts=NUM_BODY_PART_SLOTS,
                 wheels=NUM_WHEEL_SLOTS, debris=0):
        self.level = level
        self.offset = offset
        #: The twelve raw slot words, exactly as the record stores them --
        #: record-relative offsets, 0 for an empty slot.
        #:
        #: **Kept because they were being read and discarded.** The decoder
        #: used them to find objects and then held only the objects, whose
        #: `offset` is absolute; so a slot the reader rejected (out of range,
        #: an implausible mesh count) left no trace, and 48 bytes per LOD --
        #: 192 in a four-LOD file — were claimed `INTERPRETED` by the span
        #: ledger while nothing could reproduce them. A writer that carried
        #: them would pass an identity test *without testing the one field
        #: whose wrongness moves every object in the record.*
        self.slots = []
        self.body = None
        self.body_parts = [None] * parts
        self.wheels = [None] * wheels
        self.debris = [None] * debris

    def objects(self):
        """Every present object of this LOD, body first."""
        out = []
        if self.body is not None:
            out.append(self.body)
        out.extend(o for o in self.body_parts if o is not None)
        out.extend(o for o in self.wheels if o is not None)
        out.extend(o for o in self.debris if o is not None)
        return out

    def __repr__(self):
        return "<VehicleLod %d, %d objects>" % (self.level,
                                                len(self.objects()))


class VehicleModel(object):
    """A decoded `.bgv`/`.btv` payload.

    Holds the payload bytes, because in this project editing is re-encoding and
    a model that has forgotten its source cannot be asked what it did not read.
    """

    def __init__(self, payload, endian="<"):
        self.payload = payload
        self.endian = endian
        self.version = 0
        self.family = None
        self.header_size = 0            # read from mapLODData[0]
        self.expected_header_size = None
        self.data_size = None           # Generation 2 only
        self.num_body_parts = 0
        self.num_wheels = 0
        self.min_lod = 0
        self.max_lod = 0
        self.object_radius = 0.0
        self.wheel_radius = 0.0
        self.wheel_scales = []
        self.body_part_radii = []
        self.lod_offsets = []
        self.lods = []
        self.object_pointers = []       # the four slots at +96
        self.bbox_sup = None            # Generation 3 only, from the .mdebug
        self.bbox_inf = None
        self.body_part_bboxes = []
        self.wheel_matrices = []
        self.body_part_matrices = []
        self.hull_exists = None
        #: The deformation rig's identity and constraint half, Generation 3
        #: only. Read-only: the writer carries these bytes and nothing packs
        #: them from here. See `BODY_PART_TYPES`.
        self.bone_rig_type = None       # EB4VehicleBoneRigType
        self.body_part_types = []       # EVehicleBodyPart, mn8NumBodyParts
        self.hinge_axes = []            # 0/1/2 per body part
        self.hinge_max_angles = []      # degrees, signed, per body part
        self.tag_point_counts = []
        self.vdb_size = None
        self.notes = []                 # what was not decoded, and why
        self.objects_refused = None     # why, when the records do not tile
        #: Solved by `_solve_slot_base`; None when neither reading tiles, in
        #: which case no object is decoded and `objects_refused` says so.
        self.slot_base = None
        #: False when neither reading tiled and `slot_base` is a fallback used
        #: only to phrase the refusal. Never read it as a decode.
        self.slot_base_solved = False
        self.render_encoding = "unknown"

    @property
    def big_endian(self):
        return self.endian == ">"

    @property
    def populated_lods(self):
        return [l for l in self.lods if l is not None]

    def objects(self):
        for lod in self.populated_lods:
            for obj in lod.objects():
                yield lod, obj

    @property
    def material_names(self):
        """Every register this vehicle's meshes name, in first-use order.

        **The materials a car has, and not the textures it owns** — the two
        differ and the difference is the whole of this subsystem. A `.bgv`
        contains one raster and its meshes select among five registers, four of
        which the graphics manager fills from `Data/Global.txd`. Naming all of
        them is what lets a surface say *"this car has glass and the glass is
        not in this file"*; naming only the local one would hide three of the
        five and naming none — which is what this model did until now — makes
        every downstream consumer report an untextured car.
        `codecs.bgv.render_resources` grades each one's owner.

        First-use order rather than sorted, so the paint (which every car's
        body names first) leads the list a person reads.

        This is also the gate `knowledge.relations_asset._own_rasters` opens
        on: a model that declares no material names is not asked for its
        rasters, which is why a `.bgv` was invisible to a producer written to
        cover exactly its shape.
        """
        out = []
        for _lod, obj in self.objects():
            for mesh in obj.meshes:
                name = texture_slot_name(mesh.texture_index)
                if name not in out:
                    out.append(name)
        return out

    def __repr__(self):
        return "<VehicleModel v0x%02X %s %d LODs %d parts %d wheels>" % (
            self.version, self.family, len(self.populated_lods),
            self.num_body_parts, self.num_wheels)


def family_of(version):
    """`(family, expected header size)` for a version word, or `(None, None)`."""
    return VERSION_FAMILY.get(version, (None, None))


def _matrix(blob, e, offset):
    """One `RwMatrixTag` as a 4x3 transform, or None when its basis is zero.

    The same rule the Generation 1 codecs reached: a zero matrix is how an
    unused slot and an unprimed runtime field both look, and applying either
    collapses a mesh to a point.
    """
    if offset + 64 > len(blob):
        return None
    right = struct.unpack_from(e + "3f", blob, offset)
    up = struct.unpack_from(e + "3f", blob, offset + 16)
    at = struct.unpack_from(e + "3f", blob, offset + 32)
    pos = struct.unpack_from(e + "3f", blob, offset + 48)
    if not any(right) and not any(up) and not any(at):
        return None
    return mesh_mod.from_rw_basis(right, up, at, pos)


#: Structural refusals this module can produce, as `code -> what it protects`.
#: **A closed table, so a refusal can never be an unimplemented case**, and so
#: the alpha documentation can name every code a modder might meet.
STRUCTURAL_CODES = {
    "BGV_TRUNCATED_PREFIX":
        "shorter than the %d-byte prefix both generations share, so the LOD "
        "table cannot be read at all" % OFF_MATRICES,
    "BGV_TRUNCATED_HEADER":
        "shorter than the fixed header its own version word declares",
    "BGV_LOD_TABLE_PAST_EOF":
        "a LOD slot points at or past the end of the file",
    "BGV_OBJECT_TABLE_PAST_EOF":
        "an object pointer points at or past the end of the file",
    "BGV_DATA_SIZE_DISAGREES":
        "the Generation 2 header's munDataSize is not the file's length",
    # Raised by `codecs.bgv`, not by this module — the compression is the
    # container's business — but named here so the table of codes a modder
    # can meet has one owner rather than two.
    "BGV_ZLIB_TRUNCATED":
        "the compressed (version 0x25) stream ends before it decompresses",
}

#: **Generation 3 states no total length anywhere in its fixed header**, so a
#: `.bgv` of that family truncated *after* the last structure its header names
#: cannot be refused by this module. Measured rather than assumed: no `u32`
#: slot anywhere in the 5,872/8,576/8,720-byte fixed header equals the payload
#: length on any Generation 3 file, and the intersection over 51 files is
#: empty. Generation 2 does declare one — `munDataSize` at +8, equal to the
#: payload on **3,605 of 3,605** — which is why the tail law below is family
#: -scoped rather than universal. Stating the gap is the deliverable; a
#: plausible substitute would refuse real files.
GEN3_DECLARES_NO_TOTAL_LENGTH = True


def structural_problem(payload, endian="<"):
    """`(code, sentence)` when this buffer cannot be a whole `.bgv`, else None.

    **Derived, not chosen.** Every rule here is a law the corpus states, and
    each was measured over **6,905 `.bgv`/`.btv` in the corpus -- every one of
    the six versions, both byte orders -- where all four hold at 6,905 of
    6,905. None of them is a size threshold: a file is refused for
    contradicting something *it declares about itself*, never for being smaller
    than the smallest file anybody has seen.

    That distinction is the whole point. `P-2` was a `.bgv` truncated to 512
    bytes parsing silently, and the tempting repair -- refuse anything under
    the smallest corpus payload, 47,104 bytes -- would be a corpus maximum
    dressed as a format rule, and would refuse a legitimate small variant the
    day one is accessioned. What is checked instead:

    * the fixed prefix both families share must be present, because the LOD
      table at +%d is read out of it;
    * `family_of(version)` states a **fixed header size** -- 5,856 / 5,872 /
      8,576 / 8,720 bytes depending on the version -- and the file must be at
      least that long;
    * every non-zero LOD slot must admit a whole LOD record;
    * every non-zero object pointer must admit a whole object record.

    **An unrecognised version is not a refusal.** `family_of` answers
    `(None, None)` and the header and LOD-record laws simply do not apply --
    the same argument `parse` already makes for walking an unknown version's
    LOD chain rather than withholding it. A file is refused for a rule that
    *applies* and fails, never for a rule nobody can evaluate.
    """ % (OFF_LOD_TABLE,)
    n = len(payload)
    if n < OFF_MATRICES:
        return ("BGV_TRUNCATED_PREFIX",
                "the file is %d bytes and the vehicle header's shared prefix "
                "is %d, so the LOD table at +%d was never present"
                % (n, OFF_MATRICES, OFF_LOD_TABLE))
    e = endian
    version = struct.unpack_from(e + "I", payload, 0)[0]
    family, expected = family_of(version)
    if expected and n < expected:
        return ("BGV_TRUNCATED_HEADER",
                "version 0x%02X declares a %d-byte fixed header and the file "
                "is %d bytes, so %d bytes of the header are missing"
                % (version, expected, n, expected - n))
    lods = [struct.unpack_from(e + "I", payload, OFF_LOD_TABLE + 4 * i)[0]
            for i in range(NUM_LOD_SLOTS)]
    base = LOD_OBJECT_BASE.get(family)
    if base is not None:
        for i, off in enumerate(lods):
            if off and off + base > n:
                return ("BGV_LOD_TABLE_PAST_EOF",
                        "LOD slot %d starts at +%d and its record is %d bytes, "
                        "so it needs %d bytes and the file has %d"
                        % (i, off, base, off + base, n))
    for i in range(4):
        ptr = struct.unpack_from(e + "I", payload, OFF_OBJECT_POINTERS + 4 * i)[0]
        if ptr and ptr + SIZEOF_OBJECT > n:
            return ("BGV_OBJECT_TABLE_PAST_EOF",
                    "object pointer %d is +%d and an object record is %d "
                    "bytes, so it needs %d bytes and the file has %d"
                    % (i, ptr, SIZEOF_OBJECT, ptr + SIZEOF_OBJECT, n))
    # **The tail, and only Generation 2 can state it.** `munDataSize` equals
    # the payload length on 3,605 of 3,605 Generation 2 files, so a single
    # byte off the end is refusable there. Generation 3 declares no such
    # field — see `GEN3_DECLARES_NO_TOTAL_LENGTH` — and inventing one would
    # be a constant fitted to the corpus rather than a rule the file states.
    if family == GEN2:
        declared = struct.unpack_from(
            e + "I", payload, _HEADER_GEN2["munDataSize"])[0]
        if declared != n:
            return ("BGV_DATA_SIZE_DISAGREES",
                    "the header declares munDataSize = %d and the file is %d "
                    "bytes, a difference of %d" % (declared, n, declared - n))
    return None


def parse(payload, endian="<"):
    """Decode a `.bgv`/`.btv` payload into a `VehicleModel`.

    `payload` is the *inflated* buffer — `bgv.VehicleContainer.payload` --
    because the compression is a storage decision of one platform and no offset
    in a compressed file maps to anything.

    **Refuses a structurally incomplete buffer** through `structural_problem`,
    which is the one owner of those laws. This is a safety net rather than the
    front door: `codecs.bgv.parse` runs the same check before it builds a
    container, so a truncated *file* is refused at the boundary a user meets.
    The net still earns its place — `bgvwrite` and `bgvrelayout` re-parse
    their own output here, so a writer that emitted a short buffer is caught
    by the same rule that catches a damaged download.
    """
    e = endian
    problem = structural_problem(payload, e)
    if problem is not None:
        raise IncompleteFile(problem[1], offset=0, path="bgv/structure",
                             code=problem[0])
    m = VehicleModel(payload, e)
    m.version = struct.unpack_from(e + "I", payload, 0)[0]
    m.family, m.expected_header_size = family_of(m.version)

    u32 = lambda o: struct.unpack_from(e + "I", payload, o)[0]
    i8 = lambda o: struct.unpack_from("b", payload, o)[0]
    f32 = lambda o: struct.unpack_from(e + "f", payload, o)[0]

    # The LOD table sits at +76 in both families, and `mapLODData[0]` is the
    # end of the header — so the file states its own header size and this
    # module never has to pick one.
    m.lod_offsets = [u32(OFF_LOD_TABLE + 4 * i) for i in range(NUM_LOD_SLOTS)]
    m.header_size = m.lod_offsets[0]
    m.object_pointers = [u32(OFF_OBJECT_POINTERS + 4 * i) for i in range(4)]

    if m.family == GEN3:
        F = _HEADER_GEN3
        m.num_body_parts = i8(F["mn8NumBodyParts"])
        m.num_wheels = i8(F["mn8NumWheels"])
        m.min_lod = i8(F["mn8MinLOD"])
        m.max_lod = i8(F["mn8MaxLOD"])
    elif m.family == GEN2:
        F = _HEADER_GEN2
        m.data_size = u32(F["munDataSize"])
        m.num_body_parts = i8(F["mn8NumBodyParts"])
        m.num_wheels = i8(F["mn8NumWheels"])
        m.min_lod = i8(F["mn8MinLOD"])
        m.max_lod = u32(F["mnMaxLOD"])
    else:
        # An unrecognised version still gets its LOD chain walked: the object
        # records are shared by both known families, so refusing outright would
        # withhold more than the header warrants.
        m.notes.append(
            "version 0x%02X is not one of the six the corpus holds, so no "
            "header layout is applied; the LOD table at +%d is read because "
            "both known families place it there" % (m.version, OFF_LOD_TABLE))
        _read_lods(m)
        return m

    m.object_radius = f32(F["mrObjectRadius"])
    m.wheel_radius = f32(F["mrWheelRadius"])
    m.wheel_scales = [f32(F["marWheelScales"] + 4 * i)
                      for i in range(F["n_wheel_scales"])]
    m.body_part_radii = [f32(F["marBodyPartRadii"] + 4 * i)
                         for i in range(F["n_body_part_radii"])]

    if m.family == GEN3:
        m.bbox_sup = tuple(f32(F["mBBox"] + 4 * i) for i in range(3))
        m.bbox_inf = tuple(f32(F["mBBox"] + 16 + 4 * i) for i in range(3))
        m.body_part_bboxes = [
            (tuple(f32(F["maBodyPartBBoxes"] + 32 * k + 4 * i)
                   for i in range(3)),
             tuple(f32(F["maBodyPartBBoxes"] + 32 * k + 16 + 4 * i)
                   for i in range(3)))
            for k in range(NUM_BODY_PART_SLOTS)]
        m.wheel_matrices = [_matrix(payload, e, F["maWheelMatrices"] + 64 * k)
                            for k in range(NUM_WHEEL_MATRIX_SLOTS)]
        m.body_part_matrices = [
            _matrix(payload, e, F["maBodyPartMatrices"] + 64 * k)
            for k in range(NUM_BODY_PART_SLOTS)]
        # **The rig's identity and constraint half.** Read to
        # `mn8NumBodyParts`, because the unused tail is zeros and zero is
        # `eBodyPartLeftDoor` — see `BODY_PART_TYPES`. Carried by the writer
        # verbatim and absent from `own_spans`: the ledger's `INTERPRETED`
        # means a parser read it **and can rebuild it from the model**, and
        # nothing packs these back, so claiming them would overstate the
        # writer rather than the reader.
        parts = max(0, min(m.num_body_parts, NUM_BODY_PART_SLOTS))
        m.bone_rig_type = struct.unpack_from(
            e + "i", payload, GEN3_MAIN_BONE_RIG_TYPE)[0]
        m.body_part_types = list(struct.unpack_from(
            e + "%di" % parts, payload, GEN3_BODY_PART_TYPE)) if parts else []
        m.hinge_axes = list(
            payload[GEN3_HINGE_AXES:GEN3_HINGE_AXES + parts])
        m.hinge_max_angles = list(struct.unpack_from(
            e + "%df" % parts, payload,
            GEN3_HINGE_MAX_ANGLES)) if parts else []
        m.hull_exists = struct.unpack_from(e + "i", payload,
                                           F["mbHullExists"])[0]
        m.tag_point_counts = list(struct.unpack_from(
            "18B", payload, F["mauTagPointCounts"]))
        m.vdb_size = u32(F["mnVDBSize"])
    else:
        # **Generation 2 holds both placement arrays**, at +2944 and +3328.
        #
        # This comment used to say it held a wheel array and no body-part one,
        # because "a Generation 2 body part's vertices are already in car
        # space". That was the conclusion `_HEADER_GEN2` records being drawn
        # from centers alone and then retracted — **a center is not a
        # space** — and the code below was corrected while the comment was
        # not. Both generations author a part in its own space and place it by
        # its own slot's matrix; what differs is the count rule, immediately
        # below. See `maBodyPartMatrices` in `_HEADER_GEN2` for the oracle.
        m.wheel_matrices = [_matrix(payload, e, F["maWheelMatrices"] + 64 * k)
                            for k in range(F["n_wheel_matrices"])]
        # **Only the declared parts.** Generation 3 zeroes its unused
        # `maBodyPartMatrices` slots and Generation 2 does not — slots 6 and 7
        # of a six-part car hold values that are not plausible placements — so
        # reading eight here would model bytes that may belong to the next
        # field. `mn8NumBodyParts` is what the engine walks and it is what this
        # reads; a slot with no object is never placed anyway.
        m.body_part_matrices = [
            _matrix(payload, e, F["maBodyPartMatrices"] + 64 * k)
            for k in range(max(0, min(m.num_body_parts,
                                      NUM_BODY_PART_SLOTS)))]
        # **What each part is, in Generation 2 too.** Read to
        # `mn8NumBodyParts` for the same reason Generation 3 is: the unused
        # tail is 0 or -1 and 0 is `eBodyPartLeftDoor`, so reading the full six
        # would invent a left door for every car with fewer parts. See
        # `GEN2_BODY_PART_TYPE` for how the offset was located.
        _g2parts = max(0, min(m.num_body_parts, GEN2_NUM_BODY_PART_SLOTS))
        m.body_part_types = list(struct.unpack_from(
            e + "%di" % _g2parts, payload,
            GEN2_BODY_PART_TYPE)) if _g2parts else []
        # **The constraint half, on Generation 2 too, as of 2026-08-16.** Read
        # to `mn8NumBodyParts` for the same reason as above. Both fields have
        # the same meaning and the same unit as Generation 3's, which is what
        # lets them cross the generation boundary when almost nothing else in
        # the rig can — see `GEN2_MAIN_BONE_MATRICES`.
        m.bone_rig_type = struct.unpack_from(
            e + "i", payload, GEN2_MAIN_BONE_RIG_TYPE)[0]
        m.hinge_axes = list(
            payload[GEN2_HINGE_AXES:GEN2_HINGE_AXES + _g2parts])
        m.hinge_max_angles = list(struct.unpack_from(
            e + "%df" % _g2parts, payload,
            GEN2_HINGE_MAX_ANGLES)) if _g2parts else []
        # **Read here too, and it was not.** `GEN2_TAG_POINT_COUNTS` has been
        # measured and `tag_points()` has read through it for weeks, but the
        # model left `tag_point_counts` empty on Generation 2 — so a
        # cross-generation port compared 18 counts against 0 and reported a
        # loss the port had not caused. A field with a located offset and no
        # line in the model is a reporting gap, not a decode gap.
        if len(payload) >= GEN2_TAG_POINT_COUNTS + NUM_TAG_KINDS:
            m.tag_point_counts = list(struct.unpack_from(
                "%dB" % NUM_TAG_KINDS, payload, GEN2_TAG_POINT_COUNTS))
        m.notes.append(
            "the Generation 2 header is decoded at +%d (munDataSize) through "
            "+%d (marBodyPartRadii), across the rig at +%d..+%d and at +%d "
            "(maWheelMatrices); what is still not decoded is the tail, "
            "because this corpus holds no debug witness for Generation 2 and "
            "Generation 3's offsets do not transfer. The measured "
            "SRCBBox at +%d and declared part boxes now expose their bounds."
            % (F["munDataSize"], F["marBodyPartRadii"], GEN2_RIG_BEGIN,
               GEN2_RIG_END, F["maWheelMatrices"], GEN2_BBOX_CANDIDATE))

    _read_lods(m)
    if m.family == GEN2 and m.render_encoding == "ps2-dma":
        # The field ledger and generating writer already use this measured
        # SRCBBox. Expose the same max/min values in the shared reader.
        m.bbox_sup = tuple(f32(GEN2_BBOX_CANDIDATE + 4 * i) for i in range(3))
        m.bbox_inf = tuple(f32(GEN2_BBOX_CANDIDATE + 16 + 4 * i) for i in range(3))
        m.body_part_bboxes = [
            (tuple(f32(GEN2_BBOX_CANDIDATE + 32 + 32 * k + 4 * i) for i in range(3)),
             tuple(f32(GEN2_BBOX_CANDIDATE + 48 + 32 * k + 4 * i) for i in range(3)))
            for k in range(_g2parts)]
    return m


def _slot_objects(m, lod_off, base):
    """`[(offset, num_meshes)]` for one LOD read under one base, or None.

    None means *this base does not read this LOD at all* — a slot pointing
    outside the payload, a mesh count outside 1..64, or a mesh array that does
    not fit. That is deliberately stricter than `_read_object`, which returns
    None per slot so a damaged file yields fewer objects: here a single
    unreadable slot disqualifies the base, because the question being asked is
    which of two readings the whole record was written under.
    """
    if lod_off + SIZEOF_LOD_DATA > len(m.payload):
        return None
    out = []
    for rel in struct.unpack_from(m.endian + "%dI" % lod_object_slots(m.family), m.payload, lod_off):
        if not rel:
            continue
        off = (lod_off + rel) if base == SLOT_BASE_RECORD else rel
        if off < 0 or off + SIZEOF_OBJECT > len(m.payload):
            return None
        num = struct.unpack_from("b", m.payload, off)[0]
        if num <= 0 or num > 64:
            return None
        mesh_rel = struct.unpack_from(m.endian + "I", m.payload, off + 4)[0]
        if off + mesh_rel + SIZEOF_MESH * num > len(m.payload):
            return None
        out.append((off, num))
    expected = lod_off + LOD_OBJECT_BASE.get(m.family, SIZEOF_LOD_DATA)
    if out and min(off for off, _num in out) != expected:
        return None
    return out or None


def _slots_tile(objs):
    """Do these object records sit `12 + 16 * meshes` apart, in address order?"""
    ordered = sorted(objs)
    return all(a + SIZEOF_OBJECT + SIZEOF_MESH * n == b
               for (a, n), (b, _n) in zip(ordered, ordered[1:]))


def _solve_slot_base(m):
    """Which base makes this file's LOD slots tile. None when neither does.

    The two readings are tried against every declared LOD and scored by how
    many tile. A tie is impossible in this corpus and is still handled — the
    record-relative reading wins it, because that is the convention every other
    pointer in the format follows and the one 881 of 881 later-version files
    use. A base that reads nothing scores nothing, so an unreadable file
    refuses rather than defaulting.
    """
    score = {SLOT_BASE_RECORD: 0, SLOT_BASE_FILE: 0}
    for off in m.lod_offsets:
        if not off:
            continue
        for base in (SLOT_BASE_RECORD, SLOT_BASE_FILE):
            objs = _slot_objects(m, off, base)
            if objs and _slots_tile(objs):
                score[base] += 1
    declared = sum(bool(off) for off in m.lod_offsets)
    if not declared or max(score.values()) != declared:
        return None
    return (SLOT_BASE_RECORD
            if score[SLOT_BASE_RECORD] >= score[SLOT_BASE_FILE]
            else SLOT_BASE_FILE)


def _read_lods(m):
    """Walk `mapLODData` into `VehicleLod` records, then check that they tile.

    The tiling test is the accept/refuse decision, not a diagnostic. A layout
    whose object records do not sit `12 + 16 * meshes` apart is not this
    layout, and emitting its slots anyway would be inventing structure — so
    the LODs are dropped and the reason is recorded.
    """
    m.lods = []
    if _read_platform_lods(m):
        return
    m.slot_base = _solve_slot_base(m)
    if m.slot_base is None:
        m.slot_base_solved = False
        m.lods = [None] * len(m.lod_offsets)
        m.objects_refused = ("no complete native object directory matches: PS2 records "
                             "do not tile at their declared first-object boundary; "
                             "platform adapters also refused the payload")
        return
    else:
        m.slot_base_solved = True
    for level, off in enumerate(m.lod_offsets):
        if not off or off + SIZEOF_LOD_DATA > len(m.payload):
            m.lods.append(None)
            continue
        m.lods.append(_read_lod(m, level, off))

    if m.slot_base_solved:
        m.render_encoding = "ps2-dma"
    declared = [o for o in m.lod_offsets if o]
    checkable = [l for l in m.lods if l is not None and len(l.objects()) > 1]
    if declared and not any(l is not None and l.objects() for l in m.lods):
        # **A LOD table that yields nothing is a refusal, not a success.**
        # Without this the Xbox 360 files reported "not refused" while
        # decoding zero objects, which is the most expensive way a check can
        # fail: it retires the question.
        m.objects_refused = (
            "%s declared and not one yields a "
            "CB4VehicleObject whose mesh count is in 1..64, so this payload "
            "does not use the PS2 object layout"
            % counted(len(declared), "LOD block is", "LOD blocks are"))
        m.lods = [None] * len(m.lod_offsets)
        m.objects_refused += "; " + platform_sentence(m)
    elif checkable and objects_tile(m) < len(checkable):
        m.objects_refused = (
            "the object records do not tile at %d + %d * meshes on %d of %d "
            "LODs, so this payload does not use the PS2 CB4VehicleObject / "
            "CB4VehicleMesh layout and its objects are withheld rather than "
            "decoded as noise"
            % (SIZEOF_OBJECT, SIZEOF_MESH,
               len(checkable) - objects_tile(m), len(checkable)))
        m.lods = [None] * len(m.lod_offsets)
        m.objects_refused += "; " + platform_sentence(m)


def _read_platform_lods(m):
    """Platform records must pass their own complete structural gate."""
    from . import bgvxbox, bgvpsp, bgvx360
    lods = bgvxbox.read_lods(m)
    if lods is not None:
        m.lods = lods
        m.render_encoding = "xbox-indexed24"
        m.slot_base = SLOT_BASE_RECORD
        m.slot_base_solved = True
        m.objects_refused = None
        return True
    if bgvpsp.parse_lods(m):
        m.slot_base = SLOT_BASE_RECORD
        m.slot_base_solved = True
        return True
    records = bgvx360.object_records(m)
    if records is not None:
        m.platform_records = records
        m.render_encoding = "x360-opaque"
        m.slot_base = SLOT_BASE_RECORD
        m.slot_base_solved = True
        m.objects_refused = None
        return True
    return False


def lod_slot_split(family):
    """`(body parts, wheel objects)` for one family's `CB4VehicleLODDataBase`.

    One function so the reader, the writer, the ledger and any future consumer
    all divide the twelve words the same way — the split is a fact about the
    format and a second copy of it would drift.
    """
    if family == GEN2:
        return NUM_BODY_PART_SLOTS_GEN2, NUM_WHEEL_SLOTS_GEN2
    return NUM_BODY_PART_SLOTS, NUM_WHEEL_SLOTS


def _read_lod(m, level, off):
    e = m.endian
    parts, wheels = lod_slot_split(m.family)
    lod = VehicleLod(level, off, parts, wheels,
                     NUM_DEBRIS_SLOTS_GEN2 if m.family == GEN2 else 0)
    slots = struct.unpack_from(e + "%dI" % lod_object_slots(m.family), m.payload, off)
    lod.slots = list(slots)
    lod.body = _read_object(m, "body", 0, off, slots[0])
    for k in range(parts):
        lod.body_parts[k] = _read_object(m, "bodypart", k, off, slots[1 + k])
    for k in range(wheels):
        lod.wheels[k] = _read_object(m, "wheel", k, off,
                                     slots[1 + parts + k])
    for k in range(len(lod.debris)):
        lod.debris[k] = _read_object(m, "debris", k, off,
                                     slots[1 + parts + wheels + k])
    return lod


def _read_object(m, role, slot, lod_offset, relative):
    """One `CB4VehicleObject`, at the offset `m.slot_base` says this word means.

    **What the slot is relative to is solved per file, not chosen by version**
    -- see `SLOT_BASE_RECORD`. Every pointer *inside* the object, including the
    mesh array below, stays relative to its own record on every version. An
    empty slot is 0 and returns None; an out-of-range or implausible one also
    returns None, so a damaged file yields fewer objects rather than a
    traceback.
    """
    if not relative:
        return None
    off = (lod_offset + relative if m.slot_base == SLOT_BASE_RECORD
           else relative)
    if off < 0:
        return None
    if off + SIZEOF_OBJECT > len(m.payload):
        return None
    e = m.endian
    num = struct.unpack_from("b", m.payload, off)[0]
    if num <= 0 or num > 64:
        return None
    obj = VehicleObject(role, slot, off)
    obj.num_meshes = num
    obj.glass_mesh_index = struct.unpack_from("b", m.payload, off + 1)[0]
    mesh_rel = struct.unpack_from(e + "I", m.payload, off + 4)[0]
    obj.normal_shift_raw = struct.unpack_from(e + "I", m.payload, off + 8)[0]
    base = off + mesh_rel
    if base + SIZEOF_MESH * num > len(m.payload):
        return None
    for k in range(num):
        obj.meshes.append(_read_mesh(m, base + SIZEOF_MESH * k, k))
    return obj


def _read_mesh(m, off, index):
    e = m.endian
    mesh = VehicleMesh(index, off)
    first, rest = struct.unpack_from(e + "2I", m.payload, off)
    # Both are relative to the mesh record, and either may be absent.
    mesh.render_first = (off + first) if first else 0
    mesh.render_rest = (off + rest) if rest else 0
    mesh.flags = struct.unpack_from(e + "H", m.payload, off + 8)[0]
    (mesh.alpha, mesh.texture_index, mesh.source_opacity,
     mesh.current_opacity, mesh.shininess) = struct.unpack_from(
        "5B", m.payload, off + 10)
    return mesh


# ---- platform --------------------------------------------------------------
#: This module answers with the platform codes `core.identity.PLATFORM_WORDS`
#: uses, so a content answer and a directory claim are comparable without a
#: translation table, and the word a person reads comes from
#: `core.identity.platform_label` -- the one table for that, rather than a
#: fifth copy of it here.
#:
#: What is local is the article, because only a sentence needs one.
PLATFORM_ARTICLE = {"ps2": "a", "psp": "a", "xbox": "an", "x360": "an"}


def identity_label(code):
    """`core.identity.platform_label`, imported where it is used.

    Lazy because `core` is the layer under `codecs` and this module is
    imported by `codecs.bgv` at import time; a top-level import here would
    make the cycle visible for a two-word lookup.
    """
    from ..core import identity
    return identity.platform_label(code)


def platform_phrase(code):
    """`"an Xbox"` -- the label with the article a sentence needs."""
    return "%s %s" % (PLATFORM_ARTICLE.get(code, "a"), identity_label(code))


#: What `payload_platform` answers when its oracles contradict each other.
#: **Not a platform** -- a refusal to name one, and deliberately distinct from
#: `""` so a caller can tell *"nobody asked"* from *"the file was asked and the
#: reads do not agree"*. `absence-is-not-measurement` in the other direction:
#: a contradiction is a measurement, and it is not an answer.
PLATFORM_UNKNOWN = "unknown"

#: `platform` is a `PLATFORM_LABELS` key or `PLATFORM_UNKNOWN`; `label` is the
#: word for a person; `basis` names which reads said so, so a reader can
#: re-derive the answer instead of trusting it.
PayloadPlatform = collections.namedtuple("PayloadPlatform",
                                         "platform label basis")


def payload_platform(model):
    """Which console wrote this `.bgv` payload, read from the payload.

    **One owner for a question four call sites were each answering privately.**
    `model.carbuild._refuse_non_ps2` asked `render_blocks`; `bgv.vehicle_texture`
    recorded its half of the answer in a docstring; `bgv.paint_is_ps2` held the
    third oracle; and the refusal a person actually reads named no platform at
    all. Knowledge and capability stay apart here: this function *names* a
    platform and nothing in this SDK gains a writer for one by being named.

    The oracles, in the order a header read makes them available.

    * **Big-endian, or a version `bgv.BIG_ENDIAN_VERSIONS` lists -- Xbox 360.**
      `render_blocks` already short-circuits on `big_endian` for the same
      reason: a big-endian payload's `mpRenderDataFirst` is not a DMA chain.
    * **No `CGtTexture` at `mpTexture` -- Xbox or Xbox 360.** OBSERVED: a
      plausible raster header on 1,922 of 2,615 corpus files, and the split is
      exactly PS2+PSP against Xbox+X360 (`bgv.vehicle_texture`).
    * **A raster whose CLUT is not a GS CLUT -- PSP.** OBSERVED: every one of
      84 sampled PSP files carries a palette entry whose alpha byte is above
      `bgv.GS_MAX_ALPHA`, against zero of 204 PS2 files (`bgv.paint_is_ps2`).
    * **PS2 otherwise**, and `render_blocks` is the confirming test: only a PS2
      payload walks as a DMA chain. It is the test `carbuild._refuse_non_ps2`
      already refuses a carrier on, asked here so the refusal and the label
      cannot disagree with each other.

    OBSERVED 2026-09-12, one file per platform, `PVEH/COMP/CAR1.BGV` unless
    named: Burnout 3 (Retail) (NTSC-U) (SLUS-21050) (PS2) -- raster present,
    GS CLUT, chain walks -> `ps2`; Burnout 3 (Retail) (PAL) (EA-091) (Xbox) --
    no raster, no chain -> `xbox`; Burnout Legends (Retail) (NTSC-U)
    (ULUS-10025) (PSP) -- raster present, CLUT alpha above 0x80, no chain ->
    `psp`; Burnout Revenge (Retail) (NTSC-U) (223759FA) (Xbox 360)
    `PVEH/HIGH/AS/CAR1A.BGV` -- big-endian -> `x360`.

    `PLATFORM_UNKNOWN` when the oracles contradict each other: a GS CLUT on a
    payload whose chain does not walk, or a walking chain on a payload with no
    raster. Naming a platform on a contradiction is how a byte answer becomes a
    guess wearing evidence.
    """
    from . import bgv          # lazy: bgv imports this module at import time
    if model.big_endian or model.version in bgv.BIG_ENDIAN_VERSIONS:
        why = ("the payload is big-endian" if model.big_endian else
               "version 0x%02X is big-endian on every file that carries it"
               % model.version)
        return PayloadPlatform("x360", identity_label("x360"),
                               "%s; only Xbox 360 writes this container "
                               "big-endian" % why)
    if model.render_encoding == "xbox-indexed24":
        return PayloadPlatform("xbox", identity_label("xbox"),
                               "all declared objects validate as Xbox indexed24 records")
    walks = any(True for _ in render_blocks(model))
    chain = ("a walkable PS2 render chain is present" if walks else
             "no walkable PS2 render chain is present")
    tex = bgv.vehicle_texture(model)
    if tex is None:
        got = "xbox"
        why = ("no CGtTexture reads at mpTexture "
               "-- an indexed raster there is what PS2 and PSP carry and "
               "Xbox does not")
    elif not bgv.paint_is_ps2(model, tex):
        got = "psp"
        why = ("a raster reads at mpTexture and its CLUT is not a GS one -- an "
               "alpha byte above 0x%02X, which no PS2 file has"
               % bgv.GS_MAX_ALPHA)
    else:
        got = "ps2"
        why = "a raster reads at mpTexture and its CLUT is a GS one"
    if walks != (got == "ps2"):
        return PayloadPlatform(
            PLATFORM_UNKNOWN, PLATFORM_UNKNOWN,
            "the oracles disagree -- %s; %s -- so no platform is named"
            % (why, chain))
    return PayloadPlatform(got, identity_label(got), "%s; %s"
                           % (why, chain))


def platform_sentence(model):
    """One sentence naming the platform these bytes are, for a refusal.

    **Every refusal a person reads about a `.bgv` travels through
    `objects_refused`**, and until this existed not one of them named a
    platform: a tester holding a Burnout 3 Xbox car was told about a tiling law
    at `12 + 16 * meshes` and left to infer the rest. Six consumers quote
    `objects_refused` verbatim -- `bgvwrite.writable`, `bgvrelayout`,
    `model.carbuild`, `model.resourcevalidity`, `model.vehicleport` and
    `tools.crossgen` -- so the answer goes *inside* it rather than beside it,
    and all six inherit it without an edit.
    """
    got = payload_platform(model)
    if got.platform == PLATFORM_UNKNOWN:
        return "which platform wrote these bytes is not established: %s" \
            % got.basis
    if got.platform == "ps2":
        return ("these bytes read as a PS2 payload (%s), so the refusal is "
                "about this file and not about its platform" % got.basis)
    return ("this is %s payload (%s), and this SDK reads those and writes "
            "only PS2 ones" % (platform_phrase(got.platform), got.basis))


def platform_of_blob(blob):
    """The verdict-facing entry point: `PayloadPlatform` for raw bytes, or None.

    `core.identify` asks this when the reader selected for a file is `bgv`.
    None when the bytes do not open as a vehicle container at all -- the
    extension chose which question to ask and the bytes declined to answer it,
    which is the honest outcome for a file wearing the wrong name and is why
    nothing here falls back to a folder claim or to PS2.
    """
    from . import bgv
    from .base import CONTENT_ERRORS
    codec = bgv.VehicleContainerCodec()
    try:
        model = codec.model_of(codec.parse(blob))
    except CONTENT_ERRORS:
        # **`CONTENT_ERRORS` and nothing wider.** These mean *the bytes are
        # not a vehicle container*, which is the answer this function exists
        # to give. `DEFECT_ERRORS` -- an AttributeError out of this SDK's own
        # reader -- must not be turned into "no platform", because that is a
        # defect reported as a fact about the file, and it is the rule
        # `test_sdkarchitecture.NoCodecStageMayCrash` enforces.
        return None
    if model is None:
        return None
    return payload_platform(model)


# ---- geometry --------------------------------------------------------------
def render_blocks(model, lods=None, dropped=None):
    """Every walkable PS2 render chain in this vehicle.

    Yields `(lod, obj, mesh, which, block)` where `which` is `"first"` or
    `"rest"`. A block whose chain does not walk is **skipped and counted by its
    absence** — which is how the non-PS2 platforms report themselves, since
    their `mpRenderDataFirst` resolves to bytes that are not a DMA chain.

    `lods` selects levels; the default is every populated one.

    **Pass a list as `dropped` to see what was skipped.** Each skipped slot
    appends `(obj.label, mesh.index, which, offset, reason)`. Silence is what
    made `MAX_RENDER_SPAN` cost a car its rear quarter for two builds: a
    geometry loss that changes no count and raises nothing is a geometry loss
    nobody looks for.
    """
    if model.big_endian or model.render_encoding != "ps2-dma":
        # Xbox 360 payloads are big-endian and their render data is not a PS2
        # DMA chain. Yielding nothing is the honest answer, not an empty walk.
        return
    for lod in model.populated_lods:
        if lods is not None and lod.level not in lods:
            continue
        for obj in lod.objects():
            for mesh in obj.meshes:
                for which, off in (("first", mesh.render_first),
                                   ("rest", mesh.render_rest)):
                    if not off:
                        continue
                    if off >= len(model.payload):
                        if dropped is not None:
                            dropped.append((obj.label, mesh.index, which, off,
                                            "offset past the payload"))
                        continue
                    span = min(MAX_RENDER_SPAN, len(model.payload) - off)
                    try:
                        block = ps2dma.walk(model.payload, off, span,
                                            path="bgv/%s" % obj.label)
                    except (OutOfBounds, BinaryError) as exc:
                        if dropped is not None:
                            dropped.append((obj.label, mesh.index, which, off,
                                            "walk raised %s"
                                            % type(exc).__name__))
                        continue
                    if not block.terminated:
                        if dropped is not None:
                            need = 0
                            if block.tags:
                                last = block.tags[-1]
                                need = last.offset + 16 + last.qwc * 16
                            dropped.append((obj.label, mesh.index, which, off,
                                            "chain does not terminate inside "
                                            "%d bytes (it declares %d)"
                                            % (span, need)))
                        continue
                    yield lod, obj, mesh, which, block


def placements_for(model, obj):
    """Every transform `obj` is drawn at, as `[(group, slot, transform)]`.

    **This is what `model_scene` did not do, and it is the whole of the
    reported convergence.** It placed every object at the identity, on the
    stated reasoning that whether a part is authored in part-local space "has
    not been measured". It has been now, and the two generations differ:

    * **Generation 3 parts are part-local.** 2,828 of 2,903 body parts across
      the writable corpus decode centered within 0.25 of the origin, and a
      part's own `maBodyPartBBoxes[k]` contains its own decoded geometry on
      **2,903 of 2,903** — against a *different* slot's box fitting on only
      955 of 18,712 (5.1%), which is the control that makes the index
      correspondence a measurement rather than an availability. So slot `k` is
      placed by `maBodyPartMatrices[k]`, and at the identity every part of
      every Generation 3 car sat on top of the body.
    * **Generation 2 parts are already in car space** and take no transform.
      Its wheels are not, and its `maWheelMatrices` is at +2944 — see
      `_HEADER_GEN2`, where that offset is measured.

    A wheel is a placement of a shared mesh, the idiom Generation 0/1 already
    use — and **every wheel places the same object**, which is what
    `WHEEL_SPEED_BANDS` records. `mapWheelObject[0]` is drawn at every populated
    `maWheelMatrices` slot; slots 1 and 2 are the same wheel at speed and are
    not placed here at all.
    """
    if obj.role == "debris":
        return []  # Auxiliary objects have no proven assembled placement.
    if obj.role == "wheel":
        if obj.slot != WHEEL_REST_OBJECT:
            # A speed variant. Real geometry, and drawing it would stand a
            # second wheel inside the first — see `WHEEL_SPEED_BANDS`. The
            # exporter names it; this returns no placement rather than an
            # unplaced one, because there is nothing wrong with the file.
            return []
        return [("wheels", k, m) for k, m in wheel_placements(model)]
    if obj.role == "bodypart":
        if obj.slot < len(model.body_part_matrices):
            matrix = model.body_part_matrices[obj.slot]
            if matrix is not None:
                return [("body_parts", obj.slot, matrix)]
        return [_unplaced(obj)]
    return [(None, None, None)]


def _unplaced(obj):
    """An object whose slot holds no matrix: drawn, and **not a placement**.

    Two things have to be true at once. The geometry is drawn where the file
    put it — dropping it would delete a decoded mesh to tidy a scene, and
    moving it to somebody else's matrix would invent a placement. It must not
    be *tagged*, because a tag claims an authorable placement at a slot the
    record cannot address: `vehicleedit.PROJECTION` calls presence structural,
    so a slot that is `None` may not become a matrix and a person who moved
    that object would have been refused at apply time. **Enabled implies
    appliable**, and a tag is what makes a thing look enabled.

    **This branch is now unreachable on the whole corpus, and that is the
    finding rather than dead code.** It was written for the 498 of 588
    Generation 2 files that appeared to carry body-part slots 6 and 7 against
    an `mn8NumBodyParts` of 6 — and those two slots turned out to be *wheel
    objects*, because `CB4VehicleLODDataBase` divides its object words 6 + 5 on
    Generation 2 and 8 + 3 on Generation 3 (`NUM_BODY_PART_SLOTS_GEN2`). Under
    the corrected split **0 of 1,145 files** populate a body-part or wheel slot
    the header does not declare.

    It stays because the property it protects is about a *reader*, not about
    these files: a layout this SDK has not measured may put an object where no
    matrix answers, and drawing it untagged is still the right answer. A test
    pins that it is reached by nothing in the corpus, so the day it fires,
    something is being read under the wrong bound.
    """
    return (None, None, None)


def wheel_placements(model):
    """`[(matrix slot, transform)]` — every wheel this vehicle draws.

    **Every wheel draws `mapWheelObject[0]`, and that is read out of the engine
    rather than inferred from the file.** `RenderVehicle__18CB4VehicleRenderer`
    is declared by both Generation 3 witnesses, and its wheel loop is
    *instruction for instruction identical* in the Revenge 2005-07-14
    prototype (`@0x001390B8`) and the Dominator 2007-01-31 one
    (`@0x001A7560`), eighteen months apart:

        for (i = 0; i < mn8NumWheels; ++i) {
            matrix = params->maWheelMatrices[i];        // one matrix per wheel
            speed  = fabsf(params->marWheelSpeeds[i]);
            slot = 0;
            if (speed > 50.0f && lod->mapWheelObject[2]) slot = 2;
            else if (speed > 25.0f) slot = (lod->mapWheelObject[1] != 0);
            RenderObject(..., lod->mapWheelObject[slot], ...);
        }

    So **there is no wheel-to-object join at all**, which is why no arrangement
    of bytes in the header was ever going to state one: the three object slots
    are *one wheel at three speeds* and the index into them is a runtime float
    the file does not contain. The previous reading — object `k` is wheel `k`
    -- drew three different blur levels at three corners and left the fourth
    corner empty, which is exactly the symptom that was reported.

    **The corpus corroborates the fallback ladder, and could have refuted it.**
    Over 1,145 writable files: `mapWheelObject[0]` is populated on **1,041 of
    1,041** LODs that populate any slot, and **0** populate 1 or 2 without 0 --
    which is required, because slot 0 is what the ladder falls back to and a
    hole there would draw nothing at rest. 745 files populate slot 0 alone, 290
    populate all three, 3 populate `[0, 1]` and 3 populate `[0, 2]`; the last
    is legal rather than an exception, because the engine null-checks slot 2
    independently. The slots agree in size where they coexist — median extent
    ratio **1.000** and median vertex ratio **1.000** against slot 0 — which is
    what one wheel drawn three ways looks like and not what three wheels do.

    **Generation 2 is included on the invariant, not on the disassembly.**
    Burnout 3 has no type-bearing executable, so the rule is not read there;
    what is measured is that its `CB4VehicleLODDataBase` holds the same three
    fields at the same total size — the split inside it moved, and
    `lod_slot_split` owns that — and that its data satisfies the same
    requirement --
    **498 of 498** Generation 2 LODs with any wheel object populate slot 0.
    That is corroboration, not a second proof, and it is why this function
    branches on nothing.
    """
    out = []
    if not model.populated_lods:
        return out
    wheels = max(0, min(model.num_wheels, len(model.wheel_matrices)))
    for k in range(wheels):
        matrix = model.wheel_matrices[k]
        if matrix is not None:
            out.append((k, matrix))
    return out


def wheel_speed_variants(model):
    """The `mapWheelObject` slots that are alternate renderings, never wheels.

    Returned so a bundle can say what it left out, in the same shape the LOD
    decision is reported: these are decoded, they are not drawn, and the reason
    is that drawing them would stand a second wheel inside the first.
    """
    if not model.populated_lods:
        return []
    lod = detail_lod(model) or model.populated_lods[0]
    return [i for i, o in enumerate(lod.wheels)
            if o is not None and i != WHEEL_REST_OBJECT]


#: Which of the four object pointers at `OFF_OBJECT_POINTERS` is the shadow
#: body and which is the shadow wheel, **keyed by the version word**.
#:
#: The two Generation 3 debug witnesses declare the block as
#: `{mpTexture, mpTextureColourOverlay, mpShadowBodyObject,
#: mpShadowWheelObject}`, which is the **0x1F** layout and the only one either
#: of them describes — Revenge 2005-07-14 and Dominator 2007-01-31 are both
#: 0x1F builds. Applying it to every version puts the shadow *body* in the
#: color-overlay slot and the shadow *wheel* in the body's, on 1,565 corpus
#: files, and that is what this table exists to prevent.
#:
#: Measured over 2,347 little-endian corpus vehicles, **0 exceptions**: every
#: 0x14 / 0x15 / 0x17 / 0x1D file populates slots 0,1,2 with slot 3 zero, and
#: every 0x1F file populates slots 0,2,3 with slot 1 zero. The occupancy
#: alone would only say the slots differ; what says *which* is which is the
#: geometry behind them, against an oracle the file supplies --
#: `longest extent / (2 * mrWheelRadius)`, which reads **0.94 (p10 0.89,
#: p90 1.02)** for the wheel slot and **6.5-7.0** for the body slot. A wheel
#: is one wheel diameter across; nothing else in a car is.
#:
#: So `mpTextureColourOverlay` was **inserted at +100 in version 0x1F**,
#: displacing both shadow pointers by one word, and it is null on 372 of the
#: 372 shipped files that declare it. Two independent readings agree and the
#: version word is the discriminator, so this is keyed by version and never by
#: family — 0x1D and 0x1F are both `GEN3` and they disagree.
SHADOW_SLOTS = {
    0x14: (1, 2), 0x15: (1, 2), 0x17: (1, 2),           # Generation 2
    0x1D: (1, 2),                                        # Generation 3, early
    0x1F: (2, 3),                                        # Generation 3, late
}

#: What a slot holds where `SHADOW_SLOTS` gives no answer. A version this
#: table does not know yields **nothing**, rather than the 0x1F reading with
#: its fingers crossed: reading a shadow out of the wrong word is exactly the
#: silent failure the measurement above was needed to find.
SHADOW_ROLES = ("shadow_body", "shadow_wheel")


def shadow_objects(model):
    """`{role: CB4VehicleObject}` for this vehicle's two shadow shapes.

    The flattened low-polygon bodies the engine projects under a car — 36
    triangles for a body and 36 for a wheel, at the median. They are ordinary
    `CB4VehicleObject` records reached from the header rather than from a LOD
    slot, which is why the LOD walk has never produced them and why nothing in
    this project drew them: **1,344 pointers across 1,344 files, 49,600
    triangles, and no consumer.**

    Returns `{}` on a version `SHADOW_SLOTS` does not name, on a big-endian
    payload (whose render data is not a DMA chain at all), and on the 194
    files that populate only the texture slot — a vehicle with no shadow is
    an ordinary case, not a decode failure.
    """
    out = {}
    slots = SHADOW_SLOTS.get(model.version)
    if slots is None or model.big_endian or model.render_encoding != "ps2-dma":
        return out
    for role, slot in zip(SHADOW_ROLES, slots):
        ptr = (model.object_pointers[slot]
               if slot < len(model.object_pointers) else 0)
        if not ptr:
            continue
        obj = _read_object(model, role, slot, 0, ptr)
        if obj is not None:
            out[role] = obj
    return out


def shadow_scene(model):
    """The shadow shapes as ordinary decoded geometry, or None.

    A separate payload rather than extra meshes in `model_scene`: a shadow is
    the car's own silhouette at the car's own place, so adding it to the body
    would put a second surface inside the first and every count of *"how many
    meshes has this car?"* would answer with two populations added together.
    It travels the way the collision hull does, and Blender hides it for the
    same reason.
    """
    objects = shadow_objects(model)
    if not objects:
        return None
    return _object_scene(
        model, "shadow",
        [(role, obj, [], 0) for role, obj in sorted(objects.items())],
        None, identity=False)


def _object_scene(model, name, entries, extras, identity=True):
    """Decode a list of `(label, CB4VehicleObject, [transform], level)`.

    The shared half of `shadow_scene`, `wheel_variant_scene` and
    `detail_scene`. It deliberately produces **untagged** placements: these are
    the populations the return path does not address, and a tag is what makes a
    thing look editable. *Enabled implies appliable*, applied to a scene.
    """
    scene = mesh_mod.Scene(name=name)
    if model.render_encoding == "xbox-indexed24":
        from . import bgvxbox
        import hashlib
        by_level = {l.level: l for l in model.populated_lods}
        for label_prefix, obj, transforms, level in entries:
            for mesh in obj.meshes:
                geo = bgvxbox.geometry(model, by_level[level], obj, mesh)
                geo.name = "%s/mesh%d" % (label_prefix, mesh.index)
                index = scene.add_mesh(geo)
                tag = _mesh_tag(level, obj.role, obj.slot, mesh) if identity else {}
                tag.update({"srcsdk.render_encoding": "xbox-indexed24",
                            "srcsdk.source_sha256": hashlib.sha256(model.payload).hexdigest()})
                for transform in transforms:
                    scene.place(index, transform, label=geo.name,
                                extras=dict(extras) if extras else None, mesh_extras=tag)
        return scene if scene.meshes else None
    if model.render_encoding == "psp-ge":
        from . import bgvpsp
        for label_prefix, obj, transforms, level in entries:
            local = bgvpsp.object_scene(model, obj)
            for geo in local.meshes:
                geo.name = "%s/%s" % (label_prefix, geo.name)
                index = scene.add_mesh(geo)
                for transform in transforms:
                    scene.place(index, transform, label=geo.name,
                                extras=dict(extras, **{"srcsdk.read_only": True}) if extras
                                else {"srcsdk.read_only": True},
                                mesh_extras={"srcsdk.render_encoding": "psp-ge",
                                             "srcsdk.read_only": True})
        return scene if scene.meshes else None
    if model.render_encoding != "ps2-dma":
        return None
    from ..model import drawstate
    import hashlib
    material_source="bgv:"+hashlib.sha256(model.payload).hexdigest()
    for label_prefix, obj, transforms, level in entries:
        for mesh in obj.meshes:
            for which, off in (("first", mesh.render_first),
                               ("rest", mesh.render_rest)):
                if not off or off >= len(model.payload):
                    continue
                span = min(MAX_RENDER_SPAN, len(model.payload) - off)
                try:
                    block = ps2dma.walk(model.payload, off, span,
                                        path="bgv/%s" % label_prefix)
                    if not block.terminated:
                        continue
                    geo = ps2mesh.build_mesh(
                        model.payload, block, model.endian,
                        name="%s/mesh%d%s" % (label_prefix, mesh.index,
                                              "" if which == "first"
                                              else "+rest"))
                except (OutOfBounds, BinaryError):
                    continue
                if not geo.vertices:
                    continue
                geo.materials = [texture_slot_name(mesh.texture_index)]
                geo.draw_state=drawstate.from_vehicle_mesh(mesh,material_source)
                index = scene.add_mesh(geo)
                # **The mesh identity travels here too — where there is
                # one.** A coarser level and a wheel speed variant are entries
                # in `lods[]`, so their `mu8TextureIndex` is as authorable as
                # the finest level's and the identity is what carries an edit
                # back. It is also what lets `_join_render_blocks` pair the two
                # halves of one `CB4VehicleMesh`.
                #
                # A **shadow proxy is not in `lods[]` at all** — it hangs off
                # `CB4VehicleData` — so `identity=False`. Emitting a LOD
                # identity for it was false and not harmless: `sceneread`
                # collected the tag, found no record entry, and reported a
                # refusal on an **unedited** round trip, which is exactly the
                # identity property the whole return path is judged on.
                tag = (_mesh_tag(level, obj.role, obj.slot, mesh)
                       if identity else
                       {"srcsdk.shadow_role": str(obj.role),
                        "srcsdk.shadow_mesh": int(mesh.index)})
                for transform in (list(transforms) or [None]):
                    scene.place(index, transform, label=geo.name,
                                extras=dict(extras) if extras else None,
                                mesh_extras=tag)
    return scene if scene.meshes else None


def wheel_variant_scene(model, slot):
    """One `mapWheelObject` speed variant, at **every level that carries it**.

    `placements_for` returns nothing for a variant, on the correct reasoning
    that drawing it beside the resting wheel stands two wheels in one place.
    That is right for `geometry.glb` and wrong for the **question an author
    asks**, which is *"why does this car carry three wheels?"* — so a variant
    travels as its own payload, at the same transforms the resting wheel uses,
    and Blender puts it in a hidden collection named for the speed band it
    draws. Present and hidden, never omitted.

    **Every populated level, not just the finest.** This payload used to carry
    `detail_lod(model)` alone, and the effect was a silent geometry loss two
    stages downstream: the projection then stated a variant only at the finest
    level, so `carauthor._fill_wheel_slots` filled the coarser slots by copying
    the *resting* wheel — and a resting wheel is exactly the thing a speed
    variant exists not to be. Measured on retail `PVEH/MSCL/CAR1.BGV`: at LOD 2
    slots 1 and 2 ship 103 triangles each and the clone drew the standing
    wheel's 111, so the car rendered an unblurred wheel in the 25 m/s and
    50 m/s bands at middle distance. That was the last unexplained difference
    in generated-clone parity.

    A retail variant has its **own chain at every level** — 0 of the 67 PS2
    cars share one between two `mapWheelObject` slots — so carrying one level
    and copying was never equivalent, even where the triangle counts agreed.

    Each level's meshes carry their own `srcsdk.lod`, which is what keeps them
    apart in one payload and what `blender.carauthoring` groups on.
    """
    if not model.populated_lods or model.big_endian:
        return None
    band = dict(WHEEL_SPEED_BANDS).get(slot)
    placements = [m for _k, m in wheel_placements(model)]
    entries = []
    for lod in model.populated_lods:
        if slot >= len(lod.wheels) or lod.wheels[slot] is None:
            continue
        # **The label carries the level.** Two levels of one variant in one
        # payload would otherwise produce two objects with one name, and the
        # add-on names Blender objects from it.
        entries.append(("wheelspeed%d/lod%d" % (slot, lod.level),
                        lod.wheels[slot], placements, lod.level))
    if not entries:
        return None
    return _object_scene(
        model, "wheel_speed%d" % slot, entries,
        {"srcsdk.wheel_speed_slot": int(slot),
         "srcsdk.wheel_speed_from": float(band if band is not None else 0.0)})


def detail_scene(model, level):
    """One LOD's whole object chain, drawn where the file puts it.

    `model_scene` carries the finest level and owns every placement identity,
    because `maWheelMatrices` and `maBodyPartMatrices` belong to the **car**
    rather than to a level — so a coarser LOD tagging the same slots would put
    two objects on one record, which `blender.sceneread` refuses and should.
    This yields the same geometry with no identity at all: it is a thing to
    look at, and the thing to edit is one collection away.

    The transforms are `placements_for`'s, with the tags dropped. Drawing a
    coarse level at the identity instead would pile every body part of every
    Generation 3 car on the origin — the exact defect `placements_for` exists
    to fix, reintroduced one level down.
    """
    if model.big_endian:
        return None
    for lod in model.populated_lods:
        if lod.level != level:
            continue
        entries = []
        for obj in lod.objects():
            if obj.role == "wheel" and obj.slot != WHEEL_REST_OBJECT:
                continue                # its own payload; see above
            entries.append(("lod%d/%s" % (level, obj.label), obj,
                            [t for _g, _s, t in placements_for(model, obj)],
                            level))
        return _object_scene(model, "lod%d" % level, entries,
                             {"srcsdk.detail_level": int(level)})
    return None


def _placement_tag(group, slot, model=None):
    """The identity a placement carries into the scene, or None.

    The property names are `blender.sceneread`'s own, so an imported object is
    already tagged the way that module reads — nothing on either side parses a
    label, and a placement with no group (the body, which *is* the car's space)
    carries no tag because there is nothing to author about it.

    **A body part also carries what it is.** `maeBodyPartType` names it --
    `Bonnet`, `LeftDoor`, `FrontWindscreen` — and that name is the difference
    between a person opening a car and finding eight objects called
    `bodypart[k]` and finding the bonnet. It rides as a separate property
    rather than in the name, because `blender.sceneread`'s first rule is that
    identity is a tag and renaming things is what people do in a 3D editor:
    `srcsdk.index` stays the identity and this is a label beside it.
    """
    out = {}
    if group is not None and slot is not None:
        out["srcsdk.group"] = group
        out["srcsdk.index"] = int(slot)
        if model is not None and group == "body_parts":
            types = getattr(model, "body_part_types", None) or []
            if slot < len(types):
                out["srcsdk.part_type"] = body_part_type_name(types[slot])
    return out or None


#: `mx16MeshFlags` as a role NAME, per object role.
#:
#: **The inverse of `model.carbuild.MESH_ROLES`, and it has to be keyed by the
#: object's role because the flag alone is ambiguous**: `0x0001` is the shell
#: on a body and the rim on a wheel, `0x0002` the second body group and the
#: tire. `carbuild.ROLES_FOR` states the same split from the writing side;
#: `tests.test_meshroleboundary` holds the two tables against each other so
#: neither can drift.
#:
#: Written here rather than imported because `carbuild` imports this module.
MESH_ROLE_NAMES = {
    "body": {0x0001: "body", 0x0002: "body2", 0x0004: "frontlights",
             0x0008: "rearlights", 0x0010: "brakelights",
             0x0020: "leftindicators", 0x0040: "rightindicators",
             0x0080: "reverselights", 0x0100: "glass",
             0x0200: "translucent"},
    "wheel": {0x0001: "rim", 0x0002: "tyre"},
}
MESH_ROLE_NAMES["bodypart"] = MESH_ROLE_NAMES["body"]


def mesh_role_name(object_role, flags):
    """The role `mx16MeshFlags` names on this kind of object, or None.

    None for a flag the vocabulary has no name for — a combination, or a bit
    no corpus file sets. A caller must treat that as *not stated* rather than
    substituting one, which is the whole point of carrying the number.
    """
    if flags is None:
        return None
    return MESH_ROLE_NAMES.get(str(object_role), {}).get(int(flags))


def _mesh_tag(level, role, slot, mesh):
    """Which `CB4VehicleMesh` a drawn surface is, and what it says about itself.

    **The identity used to be all this carried, and that made the import
    boundary lossy.** A `CB4VehicleMesh` stores `mx16MeshFlags`, `mu8Alpha`,
    `mu8SourceOpacity`, `mu8TextureIndex` and `mrShininess`; the scene carried
    a material *name* and four indices, so every one of those five was dropped
    at the boundary and re-invented downstream from geometry and from the
    material's spelling. Measured on a clone of retail `MSCL/CAR1`: 40 mesh
    role flags synthesized from an ordinal that disagrees with the role on
    27.5% of the corpus, `mu8SourceOpacity` 37 replaced by a project default
    of 128, and 14 of 73 shared meshes carrying a flag the source does not.
    The values are the file's own and travel with it now.

    **The mesh's identity, not the placement's**, and the two travel on
    different glTF nodes for a measured reason. The material a surface draws
    with is `mu8TextureIndex`, which is `PROVEN_EDITABLE` and was reachable
    from every surface except the one a person would use: a Blender material
    slot could be changed and nothing could say *which* mesh record it
    belonged to.

    Putting it in the *placement's* `extras` did make it reachable and broke
    something else — `model.gltf` merges placements whose identity and
    transform match, so a body part drawn by three meshes became three
    placements claiming one matrix and `sceneread` refused the whole export.
    A placement is what a person grabs; a mesh is what carries a material.
    """
    out = {
        "srcsdk.lod": int(level),
        "srcsdk.object_role": str(role),
        "srcsdk.object_slot": int(slot),
        "srcsdk.mesh_index": int(mesh.index),
    }
    # Absent rather than zero where the record does not state one: a consumer
    # has to be able to tell "the file says 0" from "the file did not say".
    for key, attr in (("srcsdk.mesh_flags", "flags"),
                      ("srcsdk.mesh_alpha", "alpha"),
                      ("srcsdk.source_opacity", "source_opacity"),
                      ("srcsdk.current_opacity", "current_opacity"),
                      ("srcsdk.texture_index", "texture_index"),
                      ("srcsdk.shininess", "shininess")):
        value = getattr(mesh, attr, None)
        if value is not None:
            out[key] = int(value)
    named = mesh_role_name(role, getattr(mesh, "flags", None))
    if named is not None:
        out["srcsdk.mesh_role"] = named
    return out


def detail_lod(model):
    """The populated LOD a person should be shown, or None if there are none.

    **Measured per file, not assumed from the index.** A car's LOD 0 is its
    *crudest* form and the last populated one is usually its finest — on a
    Burnout 3 car the four levels decode to 225 / 1,014 / 2,161 / 5,202
    triangles, in that order. Exporting `populated_lods[0]` therefore shipped
    the blockiest version of every vehicle, which is what the Explorer smoke
    test caught. Ties break to the higher index, which is the direction the
    corpus orders detail in.

    **The subject is the triangle count, and it used to be the declared mesh
    count.** That proxy was chosen because it needs no DMA walk, and it is
    wrong on **116 of 1,095 multi-level PS2 vehicles (10.6%)**: a level can
    declare more `CB4VehicleMesh` records and decode to fewer triangles.
    `COMP/CAR1.BGV` declares 33 meshes at LOD 2 and 32 at LOD 3, and its LOD 3
    holds **4,806 triangles against LOD 2's 1,992** — so one car in ten
    reached Blender at a median **46.9%** of its own finest triangle count,
    worst case 19.9%, and nothing said so. *Counting meshes is not fidelity*,
    a fifth time.

    The walk it costs is one the caller was about to do anyway, and where
    nothing walks — every non-PS2 platform — every count is zero and the
    declared mesh count breaks the tie, so those files select exactly as
    before.
    """
    best = None
    for lod in model.populated_lods:
        triangles = 0
        if model.render_encoding == "xbox-indexed24":
            from . import bgvxbox
            triangles = sum(len(bgvxbox.geometry(model, lod, obj, mesh).triangles)
                            for obj in lod.objects() for mesh in obj.meshes)
        if model.render_encoding == "psp-ge":
            from . import bgvpsp
            triangles = bgvpsp.triangle_count(model, lod.level)
        for _lod, _obj, _mesh, _which, block in render_blocks(model,
                                                              [lod.level]):
            try:
                geo = ps2mesh.build_mesh(model.payload, block, model.endian,
                                         name="count")
            except (OutOfBounds, BinaryError):
                continue
            triangles += len(geo.triangles)
        meshes = sum(len(o.meshes) for o in lod.objects())
        key = (triangles, meshes)
        if best is None or key >= best[0]:
            best = (key, lod)
    return best[1] if best else None


def model_scene(model, lods=None):
    if model.render_encoding == "psp-ge":
        from . import bgvpsp
        return bgvpsp.scene(model, lods)
    if model.render_encoding == "xbox-indexed24":
        from . import bgvxbox
        return bgvxbox.model_scene(model, lods)
    """This vehicle as ordinary decoded geometry, **assembled**.

    A `mesh.Scene` built by the same `model.ps2mesh` the Generation 1 vehicle
    and traffic pipelines use — so this adds no second decoder, and what comes
    out is the shape the exporters already consume.

    Each object is placed by `placements_for`, which is where the measurement
    lives. A mesh is added **once** and placed once per transform, because a
    wheel is one mesh drawn several times and baking a transform into vertices
    would state a structure the engine does not have — and would put the
    placement somewhere no return path could read back out.

    An object `placements_for` gives no placement at all — a wheel speed
    variant — is **not added**, rather than added and left floating. A mesh
    with no placement is not in the scene in any useful sense: it draws
    nowhere, it moves nothing, and it would still be counted by every consumer
    that asks how many meshes a car has.
    """
    from ..model import drawstate
    import hashlib
    material_source="bgv:"+hashlib.sha256(model.payload).hexdigest()
    scene = mesh_mod.Scene(name="vehicle")
    added = {}
    for lod, obj, mesh, which, block in render_blocks(model, lods):
        placements = placements_for(model, obj)
        if not placements:
            continue
        label = "lod%d/%s/mesh%d%s" % (lod.level, obj.label, mesh.index,
                                       "" if which == "first" else "+rest")
        try:
            geo = ps2mesh.build_mesh(model.payload, block, model.endian,
                                     name=label)
        except (OutOfBounds, BinaryError):
            continue
        if not geo.vertices:
            continue
        # **The mesh states which register it draws with, so the scene says
        # so.** `ps2mesh` builds geometry and knows nothing about a vehicle's
        # texture registers, so `materials` came out empty on every mesh of
        # every car — and an empty material list is not "this surface is
        # untextured", it is the scene declining to answer. Four consumers
        # inherited that silence at once: `export.material_names` returned
        # nothing, `gltf.glb_bytes` wrote no material and therefore no image,
        # `resolve.material_bindings` produced zero rows, and the relationship
        # producer that binds an embedded raster is gated on the names and
        # never looked. One name here lights all four.
        #
        # One name per mesh, because `mu8TextureIndex` is one byte per
        # `CB4VehicleMesh` — a vehicle mesh is not split by material the way a
        # track's collision sector is, so `model.gltf` emits one primitive and
        # every existing scene stays byte-identical in shape.
        geo.materials = [texture_slot_name(mesh.texture_index)]
        geo.draw_state=drawstate.from_vehicle_mesh(mesh,material_source)
        index = scene.add_mesh(geo)
        added.setdefault((lod.level, obj.role, obj.slot), []).append(index)
        identity = _mesh_tag(lod.level, obj.role, obj.slot, mesh)
        for group, slot, transform in placements:
            scene.place(index, transform, label=label,
                        extras=_placement_tag(group, slot, model),
                        mesh_extras=identity)

    return scene


def geometry_bounds(model, lods=None):
    """`(sup, inf)` over every decoded vertex, or None if nothing decodes."""
    lo = [float("inf")] * 3
    hi = [float("-inf")] * 3
    seen = False
    for _lod, _obj, _mesh, _which, block in render_blocks(model, lods):
        try:
            geo = ps2mesh.build_mesh(model.payload, block, model.endian,
                                     name="b")
        except (OutOfBounds, BinaryError):
            continue
        for v in geo.vertices:
            seen = True
            for i in range(3):
                lo[i] = min(lo[i], v[i])
                hi[i] = max(hi[i], v[i])
    return (tuple(hi), tuple(lo)) if seen else None


def summarise(model):
    """A row for the corpus table: counts, not opinions."""
    objects = [o for _l, o in model.objects()]
    meshes = sum(len(o.meshes) for o in objects)
    blocks = sum(1 for _ in render_blocks(model))
    return {
        "version": model.version,
        "family": model.family,
        "header_size": model.header_size,
        "header_agrees": (model.expected_header_size is None
                          or model.header_size == model.expected_header_size),
        "payload_size": len(model.payload),
        "declares_size": (model.data_size == len(model.payload)
                          if model.data_size is not None else None),
        "lods": len(model.populated_lods),
        "body_parts": model.num_body_parts,
        "wheels": model.num_wheels,
        "objects": len(objects),
        "meshes": meshes,
        "render_blocks": blocks,
        "tiles": objects_tile(model),
        "objects_refused": bool(model.objects_refused),
    }


def record_floor(model):
    """The lowest payload offset any decoded LOD, object or mesh record holds.

    **The bound a header claim is tested against, and it is the hazard rather
    than a proxy for it.** Everything `own_spans` says about the root header is
    only true up to the point where the record chain starts; below that offset
    a header span would collide with a record span the same ledger owns, which
    is an overlap and a real defect rather than a conservative over-claim.

    Written twice within an hour on 2026-09-03 — once inline for the two
    Generation 2 placement arrays and once for `gen2_located_spans` — and
    factored here rather than left as two copies, because a bound that decides
    what a published ledger claims is exactly the kind of rule this project has
    watched police half a product from one implementation.

    `model.header_size` is **not** this number and was tried first in both
    places: it is `mapLODData[0]`, so a file with no LOD 0 declares 0 and looks
    like a header of no size. That describes **216 of 3,250** version 0x17
    files in the corpus, every one of which has a readable header.
    """
    floor = len(model.payload)
    for lod in model.populated_lods:
        floor = min(floor, lod.offset)
        for obj in lod.objects():
            floor = min(floor, obj.offset)
            for mesh in obj.meshes:
                floor = min(floor, mesh.offset)
    return floor


def gen2_located_spans(model):
    """The Generation 2 header regions this decoder **locates and does not
    rebuild**, as `[(offset, size, owner, detail)]`.

    These are `carry()` and not `own()`, and the rule deciding that is the one
    `test_vehicleassembly.test_the_rig_is_read_and_not_written` states:
    `INTERPRETED` means a parser read it **and the writer packs it back out of
    the model.** `bgvwrite._pack_header_gen2` writes the first 112 bytes and
    the two placement arrays and nothing else, so everything below — decoded
    by `rig_of`, `hull_of` or `tag_points`, or by no reader in this module at
    all — is located, carried verbatim, and says so.

    **Why this exists at all.** Until 2026-09-03 the Generation 2 branch of
    `own_spans` claimed the first 112 bytes and stopped, so every one of these
    regions came back from `seal()` as `(unmodelled)` — the rig, the hull, the
    tag tables and `mapESMs` alike. That is the state a span ledger is for
    reporting *against*: `model/vehicleledger.py`'s `GEN2_FIELDS` has had a
    measured row for each of them, `model.carbuild` relocates three of them
    when it moves a car's tail, and `led.at()` answered "nobody" for all of it.
    A located region reported as unlocated is the same class of defect as an
    opaque region reported as modeled, one sign flipped.

    Offsets and sizes are `GEN2_FIELDS`' rows, which tile `CB4VehicleData` to
    5,872; this function must not restate a number that table owns without the
    two agreeing, and `test_bgvmodel` checks that they do.

    **Bounded by `record_floor`, and this matters most for `mapESMs`.** Two
    Generation 2 header sizes ship: measured over every build under
    `Reversing/Source Files` at up to 200 vehicle files each, 0x14 declares
    5,856 on 214 of 214, 0x15 on 220 of 220, and 0x17 declares 5,872 on 2,837
    of 2,837 that declare one. `mapESMs` at +5852..+5860 does not fit a
    5,856-byte header, and the corpus agrees it is not there: the pair resolves
    as two payload offsets exactly 7,184 apart on **156 of 156** files where it
    resolves at all, every one of them a 5,872-byte header, against **0 of
    240** at 5,856 and 0 of 180 that declare no header size at all. Claiming it
    on a 0x14 file would not merely overstate — it would overlap
    `mapLODData[0]`'s own record, which this same ledger owns.

    **Superseded, same day:** this was written bounded by `model.header_size`,
    which is the same proxy the placement-array guard in `own_spans` had to
    retract — a file with no LOD 0 declares 0 and looks like a header of no
    size, which describes **216 of 3,250** version 0x17 files. `record_floor`
    tests the hazard itself and gives the same answer on a 0x14 file, because
    that file's first LOD record *is* at +5856.
    """
    end = record_floor(model)

    out = [
        (GEN2_RIG_BEGIN, GEN2_RIG_END - GEN2_RIG_BEGIN,
         "bgv/gen2 deformation rig",
         "twenty maMainBoneMatrices at +%d, twenty maMainSkinToBoneMatrices "
         "at +%d, twenty marMainBoneLengths at +%d, meMainBoneRigType, the "
         "six maeBodyPartType, the hinge axes and angles and the bone index "
         "and weight tables. `rig_of` decodes all of it and `parse` reads "
         "four of the fields; `bgvwrite._pack_header_gen2` writes none of "
         "them, so the region is located and carried, never rebuilt"
         % (GEN2_MAIN_BONE_MATRICES, GEN2_MAIN_SKIN_TO_BONE,
            GEN2_MAIN_BONE_LENGTHS)),
        (GEN2_BBOX_CANDIDATE, 32, "bgv/mBBox (Generation 2)",
         "the physics bounding box, two RwV4d as max then min. Located on 67 "
         "of 67 SLUS-21050 cars and read at run time by "
         "`CB4VehiclePhysics::Prepare` (`lq $v0,3712($v1)`), which is what "
         "`model.carbuild.OFF_BBOX_SUP` names. **This decoder does not read "
         "it on this family** — `parse` fills `model.bbox_sup` on Generation "
         "3 only — so it is located, not interpreted"),
        (GEN2_BODY_PART_BBOXES, 32 * NUM_BODY_PART_SLOTS_GEN2,
         "bgv/maBodyPartBBoxes (Generation 2)",
         "six per-part boxes where Generation 3 has eight; the non-zero count "
         "equals mn8NumBodyParts on 67 of 67. Located and not read here, the "
         "same standing as mBBox above"),
        (GEN2_HULL, GEN2_HULL_SIZE, "bgv/mHull CB3ConvexHull",
         "1,536 bytes, five arrays, decoded by `hull_of` and by "
         "`model.vehiclehull.read`. Carried rather than owned because no "
         "individual field of it is packed back through this writer — "
         "`vehiclehull.swap` and `vehiclehullgen` replace the record whole, "
         "which is a different operation from rebuilding it from the model"),
        (GEN2_TAG_POINTS, 4 * NUM_TAG_KINDS, "bgv/mpaTagPoints",
         "the eighteen payload offsets `tag_points` follows; the records they "
         "reach are elsewhere in the payload and are not claimed here. "
         "`bgvwrite.REFUSALS` names this field, and `model.carbuild` "
         "relocates it rather than packing it"),
        (GEN2_TAG_POINT_COUNTS, NUM_TAG_KINDS, "bgv/mauTagPointCounts",
         "read into `model.tag_point_counts` since 2026-08-20 and **not** "
         "written by `_pack_header_gen2`, which is where this family parts "
         "company with Generation 3: the same field is `own()`ed above "
         "because `_pack_header_gen3` packs it"),
        (GEN2_TAIL_STRUCT_POINTERS[0], 8, "bgv/mapESMs",
         "two file-relative offsets, the second 7,184 bytes after the first. "
         "Carried and remapped by `model.carbuild._patch_header`, never "
         "followed and never packed from a model field"),
    ]
    if hull_of(model) is None:
        # **The six opening words are the presence test and a file may fail
        # it** — 102 of 107 SLUS-21050 cars carry the record and 120 of 154 in
        # the 2004-06-21 NTSC-J demo. Naming the span on a file that does not
        # carry one would be the mistake `_gen2_hull_of` exists to refuse.
        out = [row for row in out if row[0] != GEN2_HULL]
    return [row for row in out if row[0] + row[1] <= end]


def own_spans(model, led, base=0):
    """Record what this decoder accounts for into an existing `SpanLedger`.

    Split the way the project's ledger wants it: `own()` for bytes whose
    *meaning* is known, `carry()` for bytes located and not interpreted. The
    difference is the whole point of the modeled fraction, and a codec that
    `own()`s an opaque region reports total success for a blob.

    `base` offsets every span, so a compressed payload can be ledgered against
    the inflated buffer rather than against the stored file — where none of
    these offsets mean anything.
    """
    from ..core import provenance

    grade = provenance.OBS
    claim = "bgv.payload"
    if model.family == GEN3:
        led.own(base, OFF_MATRICES, "bgv/CB4VehicleData.header",
                grade=grade, claim=claim,
                detail="version, counts, radii, wheel scales, body-part radii, "
                       "the LOD table and four object pointers")
        F = _HEADER_GEN3
        led.own(base + F["maWheelMatrices"], 384,
                "bgv/maWheelMatrices", grade=grade, claim=claim)
        led.own(base + F["maBodyPartMatrices"], 512,
                "bgv/maBodyPartMatrices", grade=grade, claim=claim)
        led.own(base + F["mBBox"], 32, "bgv/mBBox", grade=grade, claim=claim)
        led.own(base + F["maBodyPartBBoxes"], 256, "bgv/maBodyPartBBoxes",
                grade=grade, claim=claim)
        led.own(base + F["mbHullExists"], 4, "bgv/mbHullExists",
                grade=grade, claim=claim)
        led.own(base + F["mauTagPointCounts"], 18, "bgv/mauTagPointCounts",
                grade=grade, claim=claim)
        led.own(base + F["mnVDBSize"], 4, "bgv/mnVDBSize",
                grade=grade, claim=claim)
    elif model.family == GEN2:
        led.own(base, OFF_MATRICES, "bgv/vehicle header (Generation 2)",
                grade=grade, claim=claim,
                detail="version, declared size, counts, radii, wheel scales, "
                       "the LOD table and three object pointers")
        # **The two placement arrays, owned 2026-09-03.** This branch was one
        # `own()` of the first 112 bytes and nothing else, so `maWheelMatrices`
        # at +2944 and `maBodyPartMatrices` at +3328 fell into `seal()`'s gap
        # and came back **carried, not-modelled, IMMUTABLE** — on 67 of 67
        # Burnout 3 NTSC-U (SLUS-21050) `PVEH` files, against a Generation 3
        # control of 0 of 79 (Revenge SLUS-21242 `PVEH`).
        #
        # Both readings of that were live at once and both were published:
        # this function said the bytes are not modelled, while
        # `model/vehicleledger.py` calls the same two arrays `PROVEN_EDITABLE`
        # and `bgvwrite._pack_header_gen2` has packed them from the model
        # since 2026-08-14. The ledger and the writer were right and this was
        # stale — the reader gained the field, the writer gained it the same
        # day, and the byte accounting did not.
        #
        # **The rule is the one `test_the_rig_is_read_and_not_written` states
        # and it is unchanged: `INTERPRETED` means a parser read it AND the
        # writer rebuilds it from the model.** That is why the Generation 2
        # rig at +112..+2944 stays carried below — `_pack_header_gen2` never
        # touches it — and it is exactly why these two arrays may not: it
        # does. The mistake was not a reservation about the offsets, which
        # this module has claimed by measurement since 2026-08-14 and pins in
        # `test_bgvmodel.TestGeneration2PS2`; it was a branch that never grew
        # the eight `own()` calls its Generation 3 twin has.
        F = _HEADER_GEN2
        gen2_matrix_end = (F["maBodyPartMatrices"]
                           + SIZEOF_MATRIX * NUM_BODY_PART_SLOTS_GEN2)
        # **The guard tests the hazard, not a proxy for it.** The only way
        # these offsets can be wrong for a file this module already called
        # Generation 2 is a LOD chain that begins inside them, so `floor` is
        # the lowest offset this same function is about to own below — and the
        # arrays are claimed only where they cannot collide with one. A short
        # payload is refused the same way, because `own()` past the end of the
        # ledger is an error rather than a finding.
        #
        # **Written first as `model.header_size >= 3712` and that was wrong.**
        # `header_size` is `mapLODData[0]`, so a file with no LOD 0 states 0
        # and looks like a short header; measured over the corpus that proxy
        # declined **216 of 3,250** version 0x17 files whose arrays the reader
        # reads and the writer writes. A guard that refuses a claim for a
        # reason unrelated to the claim is a measurement gap dressed as
        # caution.
        #
        # **The loop that used to stand here moved to `record_floor` the same
        # day**, unchanged, because `gen2_located_spans` needs the identical
        # bound and two copies of it would be one rule policing half the
        # ledger. Superseded text: `floor = len(model.payload)` then a triple
        # loop over `populated_lods`, their objects and their meshes.
        floor = record_floor(model)
        if (base + gen2_matrix_end <= led.size
                and gen2_matrix_end <= floor):
            led.own(base + F["maWheelMatrices"],
                    SIZEOF_MATRIX * F["n_wheel_matrices"],
                    "bgv/maWheelMatrices", grade=grade, claim=claim,
                    detail="six RwMatrixTag; the model reads all six slots, "
                           "as Generation 3 does at +%d"
                           % _HEADER_GEN3["maWheelMatrices"])
            # **Only the slots the model holds.** Generation 3 decodes all
            # eight of its body-part slots and this decodes `mn8NumBodyParts`
            # of six, because Generation 2 does not zero its unused tail — so
            # owning the whole 384 bytes here would claim slots no field
            # carries and no writer emits. The spare slots are carried, and
            # that is the same distinction, applied one array down.
            parts = len(model.body_part_matrices)
            if parts:
                led.own(base + F["maBodyPartMatrices"],
                        SIZEOF_MATRIX * parts, "bgv/maBodyPartMatrices",
                        grade=grade, claim=claim,
                        detail="%d of six RwMatrixTag, one per declared body "
                               "part" % parts)
            spare = NUM_BODY_PART_SLOTS_GEN2 - parts
            if spare > 0:
                led.carry(
                    base + F["maBodyPartMatrices"] + SIZEOF_MATRIX * parts,
                    SIZEOF_MATRIX * spare,
                    "bgv/maBodyPartMatrices (slots past mn8NumBodyParts)",
                    detail="%s; Generation 2 does not zero "
                           "them, no field reads them and the writer does "
                           "not emit them" % counted(spare, "spare slot"))
        # **And the other half of the same defect: the located regions, named
        # 2026-09-03.** Owning the two placement arrays fixed the bytes this
        # writer rebuilds; it left the rig, `mBBox`, the per-part boxes,
        # `mHull`, the tag tables and `mapESMs` answering `(unmodelled)` to
        # `led.at()` — 0 named spans over +112..+5872 on a Burnout 3 NTSC-U
        # (SLUS-21050) car, against 7 of the 8 `own()` calls the Generation 3
        # branch makes over the same structure. Every one of them has a
        # measured row in `model/vehicleledger.py`, three of them are
        # relocated by `model.carbuild` when a car's tail moves, and one of
        # them — `mHull` — the SDK generates from scratch. `carry()` is the
        # correct kind for all of them, because none is packed back out of the
        # model, and `carry()` with a name is the whole difference between "we
        # have not looked" and "we have looked and do not rebuild it".
        for _off, _size, _owner, _why in gen2_located_spans(model):
            if base + _off + _size <= led.size:
                led.carry(base + _off, _size, _owner, grade=grade,
                          detail=_why)
    else:
        led.own(base, OFF_LOD_TABLE + 4 * NUM_LOD_SLOTS,
                "bgv/version and LOD table", grade=provenance.UNK,
                claim=claim,
                detail="version 0x%02X is unclassified; only the LOD table "
                       "both known families share is read" % model.version)

    if model.render_encoding != "ps2-dma":
        # Platform records are parsed, but the PS2 field writer does not own
        # their bytes. Located spans retain the explicit platform boundary.
        for lod in model.populated_lods:
            led.carry(base + lod.offset, 4 * len(lod.slots),
                      "bgv/%s/LOD slots" % model.render_encoding)
            for obj in lod.objects():
                led.carry(base + obj.offset, obj.extent(),
                          "bgv/%s/%s records" % (model.render_encoding, obj.label))
        for record in getattr(model, "platform_records", ()):
            led.carry(base + record["offset"],
                      record["object_size"] + record["mesh_size"] * record["mesh_count"],
                      "bgv/x360/object and mesh records")
        return led

    for lod in model.populated_lods:
        led.own(base + lod.offset, SIZEOF_LOD_DATA,
                "bgv/mapLODData[%d] CB4VehicleLODDataBase" % lod.level,
                grade=grade, claim=claim)
        for obj in lod.objects():
            led.own(base + obj.offset, SIZEOF_OBJECT,
                    "bgv/lod%d/%s CB4VehicleObject" % (lod.level, obj.label),
                    grade=grade, claim=claim)
            for mesh in obj.meshes:
                led.own(base + mesh.offset, SIZEOF_MESH,
                        "bgv/lod%d/%s/mesh%d CB4VehicleMesh"
                        % (lod.level, obj.label, mesh.index),
                        grade=grade, claim=claim)

    # Render data is *located* and decoded into geometry, but this module does
    # not model the DMA chain byte for byte — `model.dmaencode` is what would
    # -- so it is carried, not owned. Blocks are sorted and de-overlapped
    # because two meshes may name the same chain.
    seen = {}
    for lod, obj, mesh, which, block in render_blocks(model):
        if block.consumed <= 0:
            continue
        seen[block.offset] = max(seen.get(block.offset, 0), block.consumed)
    for off in sorted(seen):
        led.carry(base + off, seen[off], "bgv/render data",
                  detail="a terminated DMA chain of %d bytes, decoded to "
                         "geometry and not modeled byte for byte"
                         % seen[off])
    return led


def objects_tile(model):
    """Do the object records of every LOD tile exactly, `12 + 16 * n` apart?

    This is the structural check that identified the layout in the first place
    and it is cheap enough to run on every file. It is a much stronger
    statement than "the offsets are in range": a wrong record size leaves gaps
    or overlaps, and this reports the count of LODs whose objects tile with
    neither.
    """
    ok = 0
    for lod in model.populated_lods:
        objs = sorted(lod.objects(), key=lambda o: o.offset)
        if not objs:
            continue
        good = True
        for a, b in zip(objs, objs[1:]):
            if a.offset + a.extent() != b.offset:
                good = False
                break
        ok += 1 if good else 0
    return ok
