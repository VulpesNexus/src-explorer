"""
srcsdk.codecs.tra — `.TRA`, the traffic vehicle model library.

**What this file is, stated first, because the name invites the wrong answer.**
`.TRA` is *not* traffic routes, spawn points, density or timing. It is the
**model library**: one file per build holding the geometry, wheels, lights,
attachment points and bounding hulls of every traffic vehicle the game can
spawn. The authored traffic *layout* — generators, fillers, hulls, lights,
light groups and per-segment density — lives in `.bgd` and is already read by
`codecs/bgd.py`. The two had never been joined; see `TRAFFIC_SUBSYSTEM.md`.

The layout is not inferred. `TrafficStreamStructure` and `TrafficCarStructure`
are named types in the Aug 5 2002 prototype's DWARF-1, and this codec is a
transcription of them:

    TrafficStreamStructure                       99904 bytes
      +0   mxVersionNumber   u32     0xB2DA____ : 'B2DA' + a platform revision
      +4   mxLoadedState     i32
      +8   munDataSize       u32     == the file size, on 8 of 8 B2 files
      +12  munNumVehicles    u32     **0 in every shipped file** — see below
      +16  mpWheelObject     GsPS2RenderObjectCar *
      +20  mpWheelTexture    RwTexture *
      +24  mnPaddingData     40 bytes reserved — and the ports spend it
      +64  mTrafficModels    TrafficCarStructure[26]

26 is not a guess: `EB2VehicleType` terminates at `eB2VEHICLE_MAX_TYPES` = 26,
`(99904 - 64) / 3840` is exactly 26, and every record's `meVehicleID` equals
its own index.

**The same `mxVersionNumber` scheme as `.rcx`, and that is an engine
convention rather than a coincidence.** High half is a format tag (`.rcx` is
`0xB2CA`, `.TRA` is `0xB2DA`), low half a layout revision, with PS2 counting
from zero and the ports in a separate `0x20xx` family:

    PS2 proto 07–27 / 08–05 / demo 08–06   0x0007
    PS2 retail (NTSC-U and NTSC-J)         0x0008
    Xbox proto 2003-03-28 and retail       0x2001
    GameCube retail                        0x2004

Branch on the revision the *file* declares, never on `ctx.platform` — the same
rule `rcx.py` earned, and the reason `_endian_of` reads the byte order out of
the magic.

**`munNumVehicles` is zero in every shipped file and that is not a defect.**
The count the engine loops over comes from the *track*, not from this file:
`CTrafficSystemDraw.cpp::FixUpTRA` bounds its registration loop with
`gTrack->mpData->mnNumTrafficVehicles` (`TrackData+12`, read out of `.bgd`), and
writes `mpTrafficModels[i] = &mpTRABuffer->mTrafficModels[i]` for each `i` whose
model has at least one LOD object. So the field is written at runtime, and a
validator that demanded 26 here would be wrong about the format.

**PS2 and Xbox share the record layout, and GameCube appends 64 bytes to it.**
Measured on every `.TRA` in the corpus by taking the layout's own declared
pointer slots and asking whether they land inside the file under one common
base:

    PS2  (5 files)   170 / 170 in range, 170 / 170 aligned to 16
    Xbox (2 files)   174 / 174 in range, 174 / 174 aligned to 16
    GC   (1 file)      9 in range, and **76 non-zero slots hold non-pointers**

The third row is what the GameCube file scores at PS2's stride of 3,840 bytes,
and this codec refused its records on it until 2026-12-23. The stride is 3,904;
at that size every slot resolves and every field is PS2's.
`codecs.gctraffic` reads the rest: the extra header words, the display lists,
and the textures.

The file is a **relocated blob**: its pointers are the runtime addresses it had
when the exporter dumped it. `solve_base()` recovers the load address from the
file's own arithmetic instead of hardcoding one — the smallest declared pointer
lands on `sizeof(TrafficStreamStructure)`, which is where the first datum after
the header must be, and every other declared pointer is then checked to land
inside the file. That is the same self-describing trick `.bgd` uses for its
record sizes.

**A flying part is authored in its own space and placed by a matrix the record
already carries.** This was the codec's one real defect: it walked the flying
render objects and put them in the scene untransformed, so all three piled up
around the vehicle's origin instead of sitting on the bonnet, the bumpers or
the doors. Nothing was missing from the file — `TrafficCarStructure` names
the matrices and this codec simply did not read them:

    +128   mMainMatrix       RwMatrixTag        one
    +192   mWheelMatrices    RwMatrixTag[6]     placement, and it carries scale
    +576   mFlyingMatrices   RwMatrixTag[3]     **the placement that was lost**
    +768   mWheelCache       RwMatrixTag[6]     runtime; == mWheelMatrices in file
    +1152  mFlyingCache      RwMatrixTag[3]     runtime; zero in every file
    +1376  mFlyingBBoxes     SRCBBox[3]         each piece's *local* box

`mnNumFlyingObjects[3]` and `mpFlyingObjects[3]` are indexed by **LOD level**,
exactly as the LOD pair is — `RenderTrafficModel` computes both from the same
`record + level * 4`. Within a level the object index `k` is the *piece*, and
there are at most three because `mFlyingMatrices`, `mFlyingCache` and
`mFlyingBBoxes` are all three long. Piece `k` at every level shares one matrix.

Three independent measurements agree, and the first is the engine's own:

1. `RenderTrafficModel` (0x24F180, Aug 5 prototype) at 0x24FE28 and 0x24FEE4
   calls `RwMatrixMultiply(out, &mFlyingMatrices[k], vehicleMatrix)` and draws
   piece `k` with `out`. The only other path copies a matrix out of the
   *detached-part* runtime struct, which is what a knocked-off piece flies by.
2. Every LOD-0 flying object's decoded local bounding box equals
   `mFlyingBBoxes[k]` — **720 of 720** across the 12 PS2 files, median error
   0.0000 m and worst 0.062 m. The geometry is therefore in piece-local space,
   and `k` names the same piece in the render array, the matrix array and the
   box array. **Compared against piece `k+1` instead, only 24 of 720 agree**,
   with a median error of 0.363 m: the measure discriminates, so the residual
   centimeters are the exporter's rounding and not a misassociation. (600 of
   720 agree to 0.011 m; the 120 that do not are ten named thin panels — the
   `PAYLOAD_*` sides, the `BUS_TOWN` door — repeating identically in all
   twelve files, which is an authoring fact rather than a decode error.)
3. `mBBox` is reproduced from the geometry only when the flying pieces are
   transformed first: **288 of 300** models, against 90 of 300 untransformed.

That third measurement also dates the revision bump. On revision **0x0007**
(the demo and the prototypes through 2002-08-05) `mBBox` is the union of the
LOD-0 *body* objects alone; on **0x0008** (the 2002-08-31 PAL prototype and
every retail build) it is the union of the body objects **and the transformed
flying pieces**. That is what changed between 08–05 and 08–31, and it is why
the revision moved. `VAN_STANDARD` is the one standing exception in both
families: its declared `inf.y` is floored to exactly 0.0 where the geometry
reaches 0.081, identically in all 12 files, so it is an authored override and
not a decode error.

`mMainMatrix` and `mFlyingCache` are **all zero in every record of every PS2
file** — runtime fields the exporter never primed. They are read, and they are
never applied: a zero matrix collapses its mesh to a point, so "absent" has to
stay distinguishable from "identity". `mWheelCache` is different: it is a
byte-exact copy of `mWheelMatrices` in the file, so it is runtime state that
happens to have been dumped warm, and an identity writer must reproduce it.
"""
import collections
import struct

from ..bin import ps2dma
from ..bin.binio import BinaryError, OutOfBounds
from ..core import outline as outline_mod
from ..core import preview as preview_mod
from ..core import provenance
from ..core import spans as spans_mod
from ..core.outline import OutlineNode
from ..model import assetcapability as cap_mod
from ..model import lineup
from ..model import mesh as mesh_mod
from ..model import ps2mesh
from ..model import rwinstance
from ..validate.framework import Checker
from . import b1traffic, gctraffic
from .base import MAGIC, Codec, register
from ..core.counts import counted, plural

# ---- the format's own constants (all from the Aug 5 DWARF) ------------------
MAGIC16 = 0xB2DA                 # high half of mxVersionNumber
SIZEOF_HEADER = 99904            # sizeof(TrafficStreamStructure)
SIZEOF_RECORD = 3840             # sizeof(TrafficCarStructure)
RECORD_BASE = 64                 # offsetof(TrafficStreamStructure, mTrafficModels)
NUM_MODELS = (SIZEOF_HEADER - RECORD_BASE) // SIZEOF_RECORD    # == 26
SIZEOF_RENDER_OBJECT = 48        # sizeof(GsPS2RenderObjectCar)

SIZEOF_MATRIX = 64               # sizeof(RwMatrixTag)
SIZEOF_BBOX = 32                 # sizeof(SRCBBox)

# ---- the textures, which are inside this file -------------------------------
#
# **`mpTexture` resolves inside the `.TRA`, and nothing had followed it.** The
# record's field was read as a bare pointer and stored; the far end is an
# ordinary `RwTexture` whose first word is its `RwRaster`, and the raster's own
# `cpPixels` and `palette` are relocated pointers into this same file — the
# `field += base` idiom the whole container is built on. So a traffic library
# carries **26 rasters** and the SDK was reporting none: 25 vehicle skins plus
# the one shared `wheels` texture at `mpWheelTexture`, all 8 bpp palettised,
# all with both pointers landing in range, on every PS2 file in the corpus.
#
# The layout is RenderWare's and the same one `codecs/rcx.py` reads for a race
# car — which is why this needs no new decoder and reaches `model.pixels`
# unchanged. Offsets are RenderWare 3.1's, not inferred here.
SIZEOF_TEXTURE = 88              # sizeof(RwTexture)
OFF_TEXTURE_RASTER = 0           # RwRaster *raster
OFF_TEXTURE_NAME = 16            # RwChar name[32]
TEXTURE_NAME_BYTES = 32
SIZEOF_RASTER = 52               # sizeof(RwRaster)
OFF_RASTER_PIXELS = 4            # RwUInt8 *cpPixels
OFF_RASTER_PALETTE = 8           # RwUInt8 *palette
OFF_RASTER_EXTENT = 12           # RwInt32 width, height, depth

#: Depths `model.pixels` can turn into a raster. A traffic library uses one of
#: them for every texture it holds; the tuple is the decoder's limit, stated
#: rather than assumed, so a file at another depth reports rather than blanks.
DECODABLE_DEPTHS = (4, 8, 32)

#: How many of each a `TrafficCarStructure` can hold. None of these is a guess:
#: each is the declared array's byte length divided by its element size, and
#: the three flying counts agree with each other, which is what makes "piece
#: `k`" mean one thing across the matrices, the caches and the boxes.
MAX_WHEELS = 6                   # mWheelMatrices  384 / 64
MAX_FLYING = 3                   # mFlyingMatrices 192 / 64, mFlyingBBoxes 96 / 32
NUM_LOD_LEVELS = 3               # mnNumLODObjects  12 / 4

OFF_VERSION, OFF_LOADED, OFF_DATASIZE, OFF_NUMVEH = 0, 4, 8, 12

# ---- Generation 0: the same extension, a different format -------------------
#
# **Burnout 1's `.TRA` has no banner and is not a `TrafficStreamStructure`.**
# It is the fourth format in this corpus whose extension names two things, and
# the first where the older of the two declares nothing at all: offset 0 of a
# Burnout 1 traffic library is already an EE pointer, so there is no version, no
# `munDataSize` and no revision to branch on. It is identified structurally --
# which is allowed to *identify* and, per `CONTENT_IDENTIFICATION.md`, may never
# *refute* a name. Nothing here refutes anything; `.tra` is the name and this
# decides which of the two formats the bytes are.
#
# The header was not inferred from the bytes. `PreLoadTRAFile` (0x00171C20 in
# the 2001-09-12 PS2 prototype) reads four words out of the buffer and stores
# each into a named `CTrafficSystem` member, which names all four for us:
#
#     lw $v1, 0($s0)  → mpNormalGlossRaster    (CTrafficSystem +282504)
#     lw $v1, 4($s0)  → mpPreGlossRaster       (           +282508)
#     lw $v1, 8($s0)  → mpWheelsTexture        (           +282516)
#     lw $v1,12($s0)  → mpUndersideTexture     (           +282512)
#
# and its zeroing loop runs `slti $v0, $v1, 34` over `mpModelPtrs`,
# `mpTextureHigh` and `mpTextureLow` — so the model table is **34 slots**, not
# a number anybody counted off a hex dump. `InitFromTRAFile` then reads
# `16($s1)` and `176($s1)`.
#
# **Those are the shadow and `low[5]`, the sedan every unused id falls back
# to.** Until 2026-12-23 they were read as `high[0]` and `low[6]`, which put
# both tables one word early: every vehicle carried its successor's id, the
# shadow was a vehicle, and the last one, the tanker, was the shadow. The
# executable's own 34 names settle it (`codecs.b1traffic`): at +20, +156, and
# +292 every vehicle has the skin of its name, and every box its geometry's.
GEN0_OFF_NORMAL_GLOSS = 0        # RwRaster *  mpNormalGlossRaster
GEN0_OFF_PRE_GLOSS = 4           # RwRaster *  mpPreGlossRaster
GEN0_OFF_WHEELS_TEXTURE = 8      # RwTexture * mpWheelsTexture
GEN0_OFF_UNDERSIDE_TEXTURE = 12  # RwTexture * mpUndersideTexture
GEN0_NUM_MODELS = 34             # PreLoadTRAFile's own loop bound
GEN0_OFF_SHADOW = 16             # RpClump *, the one shadow they share
GEN0_OFF_HIGH = 20               # RpClump *[34], full detail, by vehicle id
GEN0_OFF_LOW = GEN0_OFF_HIGH + 4 * GEN0_NUM_MODELS          # 156
GEN0_SIZEOF_HEADER = GEN0_OFF_LOW + 4 * GEN0_NUM_MODELS     # 292

#: The offset the first datum in a Generation 0 library sits at, measured: word
#: 0 resolves to exactly this on **7 of 7** PS2 files across five builds and two
#: buffer sizes (3 MB and the 2001-09-12 prototype's 4 MB). It is the anchor
#: `_gen0_base` solves the relocation with, and it is checked rather than
#: trusted — every clump pointer must then land on an `RwObject.type` of
#: `rpCLUMP`, which a wrong base has no reason to satisfy.
GEN0_FIRST_DATUM = 0xFE10

#: Four texture slots plus 34 + 34 clump slots plus the shadow clump. Measured
#: over the PS2 corpus: **37 of 41 populated slots hold an `RwObject` whose type
#: is `rpCLUMP`**, and the four that do not are exactly the four texture
#: pointers, which open with a pointer rather than a type word.
GEN0_MODEL_TABLES = ((GEN0_OFF_HIGH, "high"), (GEN0_OFF_LOW, "low"))

#: The revision at which `mBBox` began to include the transformed flying
#: pieces. Below it the box covers the LOD-0 body objects alone. Branch on the
#: revision the file declares, never on the platform.
REV_BBOX_INCLUDES_FLYING = 0x0008

#: The design radius of the one shared wheel mesh at `mpWheelObject`, recovered
#: as `mrWheelRadii[k] / scale(mWheelMatrices[k])` over 1080 corpus wheels
#: (mean 0.334986, population sd 2.7e-4). Not a tuning constant: it is the
#: single number that makes the record's own radius a derived value.
WHEEL_MESH_RADIUS = 0.3350

#: How far a flying piece's decoded box may sit from its declared
#: `mFlyingBBoxes` entry before the association is in doubt. Set from the
#: corpus, not from taste: the worst correct pairing is 0.062 m and the
#: *median* wrong pairing is 0.363 m, so anything between the two separates
#: them and this sits just above the observed maximum.
FLYING_BBOX_TOLERANCE = 0.07

FAMILY_PS2, FAMILY_XBOX, FAMILY_GC = "ps2", "xbox", "gc"

#: Generation 0's two. They are families of this codec rather than a second
#: codec because `.tra` must keep exactly one claimant — two codecs claiming
#: one extension is the defect `.dic` already demonstrated, where probe order
#: rather than content decided which answer a user saw.
FAMILY_GEN0_PS2, FAMILY_GEN0_GC = "gen0-ps2", "gen0-gc"

#: Every family whose per-vehicle records this codec decodes. All five since
#: 2026-12-23: `codecs.gctraffic` and `codecs.b1traffic` read the last two.
RECORDS_DECODABLE = (FAMILY_PS2, FAMILY_XBOX, FAMILY_GC, FAMILY_GEN0_PS2,
                     FAMILY_GEN0_GC)

#: Families whose model records are `TrafficCarStructure`. Generation 0's are
#: `RpClump` pointers instead, so every consumer that walks the 26 records must
#: ask this rather than assuming `lib.models` is one shape.
GEN1_FAMILIES = (FAMILY_PS2, FAMILY_XBOX, FAMILY_GC)
GEN0_FAMILIES = (FAMILY_GEN0_PS2, FAMILY_GEN0_GC)

#: `EB2VehicleType`, recovered from the DWARF-1 `AT_element_list` body. The
#: array is indexed by this enum — `meVehicleID == index` on every record of
#: every PS2 and Xbox file in the corpus — so these are names for slots, not a
#: lookup table anyone has to keep in step.
VEHICLE_TYPES = (
    "eB2VEHICLE_NULL",
    "eB2VEHICLE_CAR_COMPACT", "eB2VEHICLE_CAR_ESTATE", "eB2VEHICLE_CAR_LUXURY",
    "eB2VEHICLE_CAR_PEOPLECARRIER", "eB2VEHICLE_CAR_PICKUP",
    "eB2VEHICLE_CAR_SUV", "eB2VEHICLE_CAR_TAXI",
    "eB2VEHICLE_VAN_STANDARD", "eB2VEHICLE_VAN_SOFTDRINKS",
    "eB2VEHICLE_BUS_TOWN", "eB2VEHICLE_BUS_STANDARD", "eB2VEHICLE_BUS_AIRPORT",
    "eB2VEHICLE_CAB_1", "eB2VEHICLE_CAB_2",
    "eB2VEHICLE_PAYLOAD_CABLE", "eB2VEHICLE_PAYLOAD_CONTAINER",
    "eB2VEHICLE_PAYLOAD_FLATBED", "eB2VEHICLE_PAYLOAD_PIPES",
    "eB2VEHICLE_PAYLOAD_TANKER", "eB2VEHICLE_PAYLOAD_TARPAULIN",
    "eB2VEHICLE_PROP_TRAIN_CARRIAGE", "eB2VEHICLE_PROP_TRAIN_ENGINE",
    "eB2VEHICLE_PROP_MONORAIL_CARRIAGE", "eB2VEHICLE_PROP_LIGHTAIRCRAFT",
    "eB2VEHICLE_PROP_AIRLINER",
)

#: `TrafficCarStructure`'s eleven `TrafficPointOffset` slots, at +3008..+3029.
#: Each is `{i8 count, i8 offset}` into `maTags`, so a traffic car names its own
#: lights and effect anchors exactly the way a race car does in `.rcx`.
POINT_KINDS = ("mFrontLights", "mRearLights", "mBrakeLights", "mRunningLights",
               "mLeftIndicators", "mRightIndicators", "mStrobes",
               "mExhaustPoints", "mGlassPoints", "mSteamPoints", "mFirePoints")
OFF_POINTS = 3008

#: Offsets inside one `TrafficCarStructure`, transcribed from the DWARF.
F = {
    "meVehicleID": 0, "mrVehicleRadius": 4,
    "mnNumLODObjects": 8, "mpLODObjects": 20,
    "mnNumFlyingObjects": 32, "mpFlyingObjects": 44,
    "mnGlassMaterialIndices": 56, "mnNumWheels": 64, "mrWheelRadii": 68,
    "mnWheelID": 92, "mpTexture": 96,
    "mbFrontAxleExists": 100, "mrFrontAxleOffset": 104,
    "mbRearAxleExists": 108, "mrRearAxleOffset": 112,
    "mrGlassOpacity": 116, "mbMainSurfaceChangesColour": 120,
    "mbMainSurfaceHasEnvMap": 124, "mMainMatrix": 128,
    "mWheelMatrices": 192, "mFlyingMatrices": 576,
    "mWheelCache": 768, "mFlyingCache": 1152,
    "mBBox": 1344, "mFlyingBBoxes": 1376,
    "maTags": 1472, "mbBoundingHull": 3052, "mBoundingHull": 3056,
}

CLAIMS = (
    provenance.Claim(
        "tra.header",
        "`.TRA` is `TrafficStreamStructure`: a 64-byte header followed by "
        "`TrafficCarStructure mTrafficModels[26]`. Every field name and offset "
        "is a DWARF-1 type in the Aug 5 2002 prototype, not an inference.",
        provenance.OBS, builds=("b2-ps2-proto-2002-08-05",),
        evidence="dwarf1/b2_dwarf.sqlite: TrafficStreamStructure (99904 bytes), "
                 "TrafficCarStructure (3840); (99904-64)/3840 == 26 exactly.",
        reproduce="python -m unittest srcsdk.tests.test_tra"),
    provenance.Claim(
        "tra.magic",
        "`mxVersionNumber` is `0xB2DA` + a layout revision, the same scheme "
        "`.rcx` uses with `0xB2CA`: PS2 0x0007 (prototypes and demo) and 0x0008 "
        "(retail), Xbox 0x2001, GameCube 0x2004.",
        provenance.OBS, builds=("b2-ps2-retail", "b2-xbox-retail", "b2-gc-retail"),
        evidence="8 of 8 Burnout 2 .TRA files declare the magic; the byte order "
                 "follows from it (GameCube alone is big-endian)."),
    provenance.Claim(
        "tra.datasize",
        "`munDataSize` equals the file size on 8 of 8 Burnout 2 files, so the "
        "container declares its own length.",
        provenance.OBS, builds=("b2-ps2-retail",),
        evidence="corpus sweep over every .TRA held."),
    provenance.Claim(
        "tra.base",
        "The blob is relocated and its load base is recoverable from its own "
        "pointers: the smallest declared pointer lands on "
        "`sizeof(TrafficStreamStructure)`, and under that base every declared "
        "pointer is inside the file and 16-byte aligned -- 170/170 on each of "
        "the 5 PS2 files, 174/174 on each of the 2 Xbox files.",
        provenance.SUP, builds=("b2-ps2-retail", "b2-xbox-retail"),
        evidence="A wrong base scores near zero on the alignment test; the "
                 "measure discriminates.",
        tier=3),
    provenance.Claim(
        "tra.numvehicles",
        "`munNumVehicles` is 0 in every shipped file. The registration loop is "
        "bounded by `gTrack->mpData->mnNumTrafficVehicles` (`.bgd` TrackData+12), "
        "so this field is written at runtime, not authored.",
        provenance.OBS, builds=("b2-ps2-proto-2002-08-05",),
        evidence="CTrafficSystemDraw.cpp::FixUpTRA at 0x002518D0 loads the bound "
                 "from [gTrack+4]+12 and stores into mpTrafficModels (+176128)."),
    provenance.Claim(
        "tra.flying_placement",
        "A flying part is authored in piece-local space and placed on the "
        "vehicle by `mFlyingMatrices[k]` (+576, RwMatrixTag[3]). The object "
        "index within `mpFlyingObjects[level]` is the piece, so piece k shares "
        "one matrix across all three LOD levels.",
        provenance.OBS,
        builds=("b2-ps2-proto-2002-08-05", "b2-ps2-retail"),
        evidence="RenderTrafficModel 0x0024F180: at 0x0024FE28 and 0x0024FEE4 "
                 "it calls RwMatrixMultiply(out, record+576+k*64, "
                 "vehicleMatrix) and draws piece k with `out`; the only other "
                 "path reads the detached-part runtime matrix. Independently, "
                 "every LOD-0 flying object's decoded local bounding box "
                 "equals mFlyingBBoxes[k] to 0.062 m -- 720 of 720 over the 12 "
                 "PS2 files, median 0.0000. Against piece k+1 only 24 of 720 "
                 "agree, median error 0.363 m, so the association is measured "
                 "and not assumed.",
        reproduce="python -m unittest srcsdk.tests.test_tra.TestFlyingPartsArePlaced"),
    provenance.Claim(
        "tra.bbox_derived",
        "`mBBox` is derived, not independent: it is the union of the LOD-0 "
        "body objects, plus the flying pieces *after* their matrices are "
        "applied on revision 0x0008 and later. On revision 0x0007 the flying "
        "pieces are excluded, which is what the revision bump records.",
        provenance.SUP, builds=("b2-ps2-retail", "b2-ps2-proto-2002-08-05"),
        evidence="312 of 325 populated models over the 13 PS2 files "
                 "reproduce their own mBBox to 0.011 under the revision-aware "
                 "rule. The 13 misses are one model -- VAN_STANDARD, whose "
                 "declared inf.y is floored to 0.0 against geometry reaching "
                 "0.081, identically in every file. Re-measured 2026-09-03 "
                 "when a thirteenth PS2 file entered the corpus; the "
                 "per-file shape did not move (25 populated, 24 reproduced, "
                 "60 flying). The control -- 90 of 300 with the flying "
                 "pieces left untransformed -- is stated over the TWELVE-file "
                 "population it was measured on and has not been re-run.",
        tier=3),
    provenance.Claim(
        "tra.runtime_matrices",
        "`mMainMatrix` (+128) and `mFlyingCache` (+1152) are all-zero in every "
        "record of every PS2 file: runtime fields the exporter never primed, "
        "which must be read and never applied. `mWheelCache` (+768) is the "
        "same kind of field but was dumped warm -- it is a byte-exact copy of "
        "`mWheelMatrices`, so an identity writer must reproduce it.",
        provenance.OBS, builds=("b2-ps2-retail",),
        evidence="Corpus sweep over the 12 PS2 .TRA files: mMainMatrix and "
                 "mFlyingCache non-zero in 0 of 26 records each; mWheelCache "
                 "non-zero in 22 and equal to mWheelMatrices wherever it is."),
    provenance.Claim(
        "tra.wheel_radius_derived",
        "`mrWheelRadii[k]` is derived from the wheel matrix: it is 0.3350 "
        "times the scale in `mWheelMatrices[k]`, the shared `mpWheelObject` "
        "mesh being the same one for every vehicle.",
        provenance.SUP, builds=("b2-ps2-retail",),
        evidence="1080 wheels over the 12 PS2 files: mrWheelRadii[k] / "
                 "scale(mWheelMatrices[k]) has mean 0.334986 and population "
                 "standard deviation 2.7e-4.",
        tier=3),
    provenance.Claim(
        "tra.gc_records_differ",
        "The GameCube `.TRA` (revision 0x2004) holds `TrafficCarStructure` "
        "with 64 bytes appended: 26 records of 3,904 bytes, every field at "
        "its PS2 offset, and six more object pointers at +3840. Its header "
        "names eight wheel objects and then the wheel texture at +48.",
        provenance.OBS, builds=("b2-gc-retail",),
        evidence="At stride 3,904 the vehicle id, radius, and counts of all "
                 "26 records equal PS2's, and every declared pointer resolves "
                 "under one base. The refusal this replaces read the records "
                 "at 3,840, where 76 slots held something else."),
)


#: What each family reaches, why it stops there, and what it holds. **Measured,
#: per variant, and the five rows deliberately do not agree** — the whole
#: reason this is a table and not a flag.
FAMILY_CAPABILITY = {
    FAMILY_PS2: dict(
        title="Burnout 2", platform="PS2", label="Burnout 2 PS2",
        geometry=True, edits=True, exports=True, round_trips=True, why="",
        categories=(
            ("placement", cap_mod.AUTHORED,
             "mFlyingMatrices and mWheelMatrices -- where a bonnet or a wheel "
             "sits on the vehicle"),
            ("wheels", cap_mod.AUTHORED,
             "mrWheelRadii, mnWheelID and the two axle flags and offsets"),
            ("glass", cap_mod.AUTHORED, "mrGlassOpacity"),
            ("colours", cap_mod.AUTHORED,
             "mbMainSurfaceChangesColour and mbMainSurfaceHasEnvMap"),
            ("bounds", cap_mod.DERIVED,
             "mBBox follows the geometry and the placements, and the rule is "
             "revision-aware: 0x0008 includes the transformed flying pieces "
             "and 0x0007 does not"),
            ("flying parts", cap_mod.AUTHORED,
             "each piece's placement; its mFlyingBBoxes entry is the local box "
             "of geometry this writer cannot rewrite, so that stays derived"),
            ("geometry", cap_mod.UNREAD,
             "the DMA chains decode to meshes and no encoder writes them back"),
            ("tags", cap_mod.UNREAD,
             "maTags is 32 TrafficPoints the model does not hold"),
            # **Read since 2026-08-15, and still not authorable.** The earlier
            # detail said the texture is "outside the record", which was true
            # of the record and false of the file: `mpTexture` and
            # `mpWheelTexture` resolve to `RwTexture` records inside this
            # library and all 26 rasters decode. What is missing is a
            # `model.textureedit.RasterSite` producer, so the pixels are
            # carried through untouched — which is what UNREAD means, and
            # STRUCTURAL was the wrong reason: replacing a raster in place is
            # a same-size substitution and moves nothing.
            ("textures", cap_mod.UNREAD,
             "the 26 embedded RwTexture records resolve and decode; no "
             "RasterSite producer models them as a writable field, so they "
             "are re-emitted exactly as read"),
            ("roster", cap_mod.STRUCTURAL,
             "meVehicleID equals its own slot, so the array is indexed by "
             "EB2VehicleType and a record cannot be moved"),
        )),
    FAMILY_XBOX: dict(
        title="Burnout 2", platform="Xbox", label="Burnout 2 Xbox",
        geometry=True, edits=True, exports=True, round_trips=True,
        why="",
        categories=(
            ("placement", cap_mod.AUTHORED, "as PS2 -- the record is the same"),
            ("wheels", cap_mod.AUTHORED, "as PS2"),
            ("glass", cap_mod.AUTHORED, "as PS2"),
            ("colours", cap_mod.AUTHORED, "as PS2"),
            ("bounds", cap_mod.DERIVED,
             "mBBox is derived from geometry; this platform's geometry is "
             "read and not written, so the box is carried, not repaired"),
            ("flying parts", cap_mod.AUTHORED, "as PS2"),
            ("geometry", cap_mod.UNREAD,
             "the vertex and index buffers decode to meshes through "
             "codecs.traxbox and no encoder writes them back"),
            ("tags", cap_mod.UNREAD, "as PS2"),
            ("textures", cap_mod.UNREAD,
             "the 25 skins and the wheel sheet decode through relocated Xbox "
             "native DXT resources; read-only pixels, no raster writer"),
            ("roster", cap_mod.STRUCTURAL, "as PS2"),
        )),
    FAMILY_GC: dict(
        title="Burnout 2", platform="GameCube", label="Burnout 2 GameCube",
        geometry=True, edits=False, exports=False, round_trips=False,
        why="the SDK has no writer for a GameCube traffic library. It is read "
            "in full: the record is PS2's with 64 bytes appended, and "
            "the geometry is GX display lists (codecs.gctraffic)",
        categories=(
            ("placement", cap_mod.UNREAD, "read and drawn; no GameCube writer re-emits it"),
            ("wheels", cap_mod.UNREAD, "as placement"),
            ("glass", cap_mod.UNREAD, "as placement"),
            ("colours", cap_mod.UNREAD, "as placement"),
            ("bounds", cap_mod.UNREAD, "as placement"),
            ("flying parts", cap_mod.UNREAD, "as placement"),
            ("geometry", cap_mod.UNREAD,
             "decoded from its display lists; no encoder is wired to them"),
            ("tags", cap_mod.UNREAD, "as placement"),
            ("textures", cap_mod.UNREAD,
             "26 CMPR rasters decode; no raster writer"),
            ("roster", cap_mod.UNREAD, "as placement"),
        )),
    FAMILY_GEN0_PS2: dict(
        title="Burnout 1", platform="PS2", label="Burnout 1 PS2",
        # **`edits=False`, and the coherence checker is what made that
        # honest.** The first version of this row claimed EDIT, and
        # `Capability.problems()` reported *"EDIT is true and no category is
        # authored, so every edit would be refused"* on its first run. It was
        # right: a Generation 0 traffic library holds two clump pointer tables
        # and a derived bounding box, and nothing a user would call a property.
        # The scalars Generation 1 puts in the record — wheel radii, glass,
        # axles — do not exist here; Burnout 1 keeps them in plain-text
        # configuration files instead. Claiming EDIT would have lit a button
        # that refuses every change, which is exactly *enabled implies
        # appliable* the wrong way round.
        geometry=True, edits=False, exports=True, round_trips=True,
        why="a Generation 0 traffic slot is an RpClump pointer, so this "
            "library has no authored property to change: the only field the "
            "SDK models is the per-vehicle bounding box, and that is derived "
            "from geometry and repaired rather than authored. Burnout 1 keeps "
            "the values Burnout 2 stores per record -- wheel radii, glass, "
            "axles -- outside this file",
        categories=(
            # **ABSENT, not UNREAD.** A Generation 0 traffic slot is an
            # `RpClump` pointer and carries none of Generation 1's authored
            # scalars — Burnout 1 keeps handling and appearance parameters in
            # plain-text `.CFG` files instead. Reporting these as unread would
            # book somebody to go and read a field that does not exist.
            ("placement", cap_mod.ABSENT,
             "a Generation 0 slot is a clump and its atomics carry their own "
             "frames; there is no mFlyingMatrices to move"),
            ("wheels", cap_mod.ABSENT,
             "numWheels and the wheel atomics live in the runtime "
             "TrafficCarModel, which is built from the clump rather than "
             "stored in the file"),
            ("glass", cap_mod.ABSENT,
             "glassSpecularValue is a runtime TrafficCarModel field"),
            ("colours", cap_mod.ABSENT, "as glass"),
            ("bounds", cap_mod.DERIVED,
             "a per-vehicle {sup, inf} at +292, 24 bytes each, indexed by "
             "vehicle id; it follows the geometry, so it is repaired rather "
             "than authored"),
            ("flying parts", cap_mod.ABSENT,
             "Generation 0 traffic has no detachable pieces -- the model is "
             "one clump"),
            ("geometry", cap_mod.UNREAD,
             "the clumps decode to meshes through model.rwinstance and no "
             "encoder writes them back"),
            ("tags", cap_mod.ABSENT,
             "maTags is a Generation 1 structure; nothing here corresponds"),
            ("textures", cap_mod.STRUCTURAL,
             "the skins, wheels, underside, and shadow decode from the "
             "file; replacing one would need a relayout"),
            ("roster", cap_mod.STRUCTURAL,
             "the two clump tables are indexed by the engine's own vehicle id, "
             "and moving one would need a relayout"),
        )),
    FAMILY_GEN0_GC: dict(
        title="Burnout 1", platform="GameCube", label="Burnout 1 GameCube",
        geometry=True, edits=False, exports=False, round_trips=False,
        why="the SDK has no writer for a GameCube traffic library. Its 17 "
            "vehicles, near and far, are read with their wheels in place and "
            "their textures (codecs.b1traffic)",
        categories=(
            ("placement", cap_mod.ABSENT,
             "the atomics carry their own frames; there is no mFlyingMatrices "
             "to move"),
            ("wheels", cap_mod.UNREAD,
             "separate atomics, drawn where their frames put them"),
            ("glass", cap_mod.ABSENT,
             "the loader sets every window to white at alpha 64"),
            ("colours", cap_mod.ABSENT, "as on PlayStation 2"),
            ("bounds", cap_mod.UNREAD, "read; no GameCube writer re-emits it"),
            ("flying parts", cap_mod.ABSENT,
             "Generation 0 traffic has no detachable pieces"),
            ("geometry", cap_mod.UNREAD,
             "decoded from its display lists; no encoder is wired to them"),
            ("tags", cap_mod.ABSENT,
             "maTags is a Generation 1 structure; nothing here corresponds"),
            ("textures", cap_mod.UNREAD,
             "48 CMPR and C8 rasters inside, and the wheels and underside in "
             "misc/texture.dic; no raster writer"),
            ("roster", cap_mod.STRUCTURAL,
             "17 pairs of clumps in the order of a table in the executable"),
        )),
}


#: Why a damaged library is read and never written.
DAMAGED = ("some of this file's pointers lead nowhere: it is damaged or cut "
           "short, so what can be read is shown and nothing is written")


def capability(lib):
    """What can be done with *this* library. One owner for the whole answer.

    Fills a `model.assetcapability.Capability`, the shared shape every format
    answers in — so the Explorer renders traffic libraries, vehicle models and
    whatever comes next through one code path, and a new format is a table
    rather than a new panel.
    """
    fam = lib.family
    row = FAMILY_CAPABILITY.get(fam)
    cap = cap_mod.Capability(
        "tra", (row or {}).get("label") or (fam or "unrecognised"),
        title=(row or {}).get("title", ""),
        platform=(row or {}).get("platform", ""),
        revision=lib.revision if lib.generation == 1 else None)

    # IMPORT is true by construction: `lib` exists, so `parse()` returned it.
    cap.reach(cap_mod.IMPORT, True)
    if lib.generation == 0:
        cap.note("this file declares no version at all; its family was decided "
                 "structurally, by whether a relocation base puts its model "
                 "table on RenderWare clumps")

    if row is None:
        cap.reach(cap_mod.DECODE, False,
                  "revision 0x%04X is not one of the layouts this codec knows, "
                  "so nothing is claimed for it" % lib.revision)
        return cap
    cap.reach(cap_mod.DECODE, True)

    for name, kind, detail in row["categories"]:
        cap.declare(name, kind, detail)

    represents = not lib.records_refused and bool(lib.models)
    if not represents:
        cap.reach(cap_mod.INSPECT, False, lib.records_refused or row["why"])
        return cap
    if lib.base is None:
        cap.reach(cap_mod.INSPECT, False,
                  "this file's relocation could not be solved, so its record "
                  "offsets are not trustworthy")
        return cap
    cap.reach(cap_mod.INSPECT, True)

    cap.reach(cap_mod.PROJECT, row["geometry"],
              "" if row["geometry"] else row["why"])
    if lib.damaged:
        row = dict(row, edits=False, exports=False, round_trips=False,
                   why=DAMAGED)
    cap.reach(cap_mod.EDIT, row["edits"], "" if row["edits"] else row["why"])
    cap.reach(cap_mod.EXPORT, row["exports"],
              "" if row["exports"] else row["why"])
    cap.reach(cap_mod.ROUND_TRIP, row["round_trips"],
              "" if row["round_trips"] else row["why"])
    # **Never derived.** No static analysis proves a file ran, so this is the
    # one stage a measurement may not set. T412.
    cap.reach(cap_mod.RUNTIME, False,
              "nothing this SDK has written to a .TRA has been loaded by the "
              "game or an emulator")
    return cap


def revision_family(version):
    """Which layout family this file **declares**. `None` when it declares none.

    **The magic is part of the declaration, not a separate check.** Without
    that guard `revision_family(0)` returns `ps2`, because 0 satisfies
    `rev < 0x1000` — so a Generation 0 library, which has no version word at
    all and leaves it zero, was classified as a Burnout 2 PS2 file and its own
    family never got a chance to answer. The zero is *the absence of a
    declaration*, and reading it as the smallest revision is the same error as
    treating a missing measurement as a measurement of zero.
    """
    if version >> 16 != MAGIC16:
        return None
    rev = version & 0xFFFF
    if rev < 0x1000:
        return FAMILY_PS2
    if rev == 0x2001:
        return FAMILY_XBOX
    if rev == 0x2004:
        return FAMILY_GC
    return None


def platform_of_blob(blob):
    """The platform these `.tra` bytes declare, or `""`. Witness "content".

    The verdict-facing entry point for `revision_family`: the revision word is
    a **declaration made by the file**, read at `OFF_VERSION` in whichever byte
    order the magic answers in, so neither the directory nor `ctx.platform` is
    consulted.

    OBSERVED 2026-09-12 over every `.tra` in the corpus: the family the bytes
    declare agrees with the build directory on 4 of 4 GameCube, 26 of 26 PS2
    and 6 of 6 Xbox libraries, and 20 more declare no family at all -- the
    Generation 0 libraries, which have no version word and leave it zero.
    Those get `""`, because `revision_family` refuses to read an absent
    declaration as the smallest revision and this must not undo that. The three
    of them for GameCube say it another way since 2026-12-25: their table is 36
    addresses of that console's memory. One opened outside its game was called
    a PlayStation 2 file.
    """
    e = _endian_of(blob)
    if e is None and _gen0_gc_shape(blob, GC_SPARED):
        return "gc"
    if e is None or len(blob) < OFF_VERSION + 4:
        return ""
    version = struct.unpack_from(e + "I", blob, OFF_VERSION)[0]
    return revision_family(version) or ""


def _endian_of(blob):
    """Byte order read out of the declared magic, never out of `ctx.platform`."""
    if len(blob) < 4:
        return None
    if struct.unpack_from("<I", blob, 0)[0] >> 16 == MAGIC16:
        return "<"
    if struct.unpack_from(">I", blob, 0)[0] >> 16 == MAGIC16:
        return ">"
    return None


def _matrix(blob, e, offset):
    """One `RwMatrixTag` as a 4x3 transform, or None when its basis is zero.

    All-zero is how an unused slot and an unprimed runtime field both look, and
    neither may be applied — a zero matrix collapses its mesh to a point.
    Returning None keeps "absent" distinguishable from "identity", which is the
    same rule `rcx.py` reached for the race car.

    The basis is **not** normalized. Traffic wheels carry their scale here (a
    cab's front wheel is 2.5x the shared mesh on one axis and 1.734x on the
    others), so normalizing would silently discard authored data.
    """
    if offset + SIZEOF_MATRIX > len(blob):
        return None
    right = struct.unpack_from(e + "3f", blob, offset)
    up = struct.unpack_from(e + "3f", blob, offset + 16)
    at = struct.unpack_from(e + "3f", blob, offset + 32)
    pos = struct.unpack_from(e + "3f", blob, offset + 48)
    if not any(right) and not any(up) and not any(at):
        return None
    return mesh_mod.from_rw_basis(right, up, at, pos)


class TrafficPoints(object):
    """One `TrafficPointOffset`: a count and an index into `maTags`."""

    __slots__ = ("kind", "count", "offset")

    def __init__(self, kind, count, offset):
        self.kind = kind
        self.count = count
        self.offset = offset

    def __repr__(self):
        return "%s x%d @%d" % (self.kind, self.count, self.offset)


def _texture_at(lib, pointer, role):
    """One `RwTexture` and its raster, or None if that pointer is not one.

    Every test here is a fact the record must satisfy and not a plausibility
    judgment: the name decodes as printable ASCII, the raster pointer resolves
    inside the file, and the extent is a real raster shape. A pointer that is
    not a texture fails the first or the second, which is what lets this be
    called on a header slot the ports repurpose without inventing a texture for
    it.

    The same shape as `codecs.rcx._texture_at`, deliberately — one engine, one
    `RwTexture` — with the one difference that matters here: a `.TRA` is a
    relocated blob, so every pointer goes through `lib.offset_of` rather than
    being used as a file offset.
    """
    off = lib.offset_of(pointer)
    if off is None or off + SIZEOF_TEXTURE > len(lib.blob):
        return None
    blob, e = lib.blob, lib.endian
    raw = blob[off + OFF_TEXTURE_NAME:
               off + OFF_TEXTURE_NAME + TEXTURE_NAME_BYTES]
    name = raw.split(b"\x00")[0]
    try:
        name = name.decode("ascii")
    except UnicodeDecodeError:
        return None
    if not name or not name.isprintable():
        return None
    ras, = struct.unpack_from(e + "I", blob, off + OFF_TEXTURE_RASTER)
    ras_off = lib.offset_of(ras)
    if ras_off is None or ras_off + SIZEOF_RASTER > len(blob):
        return None
    w, h, d = struct.unpack_from(e + "3I", blob, ras_off + OFF_RASTER_EXTENT)
    if not (0 < w <= 2048 and 0 < h <= 2048 and d in (4, 8, 16, 32)):
        return None
    pixels, palette = struct.unpack_from(e + "2I", blob,
                                         ras_off + OFF_RASTER_PIXELS)
    pixels_off = lib.offset_of(pixels) or 0
    if pixels_off and pixels_off + w * h * d // 8 > len(blob):
        pixels_off = 0
    palette_off = lib.offset_of(palette) or 0
    result = TrafficTexture(name, role, off, ras_off, w, h, d,
                            pixels_off, palette_off)
    if lib.family == FAMILY_XBOX:
        from ..model import xboxraster
        try:
            result.native = xboxraster.descriptor(
                blob, ras_off, relocation_base=lib.base)
        except ValueError as exc:
            result.native_refusal = str(exc)
    elif lib.family in (FAMILY_GC, FAMILY_GEN0_GC):
        gctraffic.attach_raster(lib, result)
    return result


def texture_image(lib, texture):
    """A `TrafficTexture` as a `core.preview.ImageTrack`, or None.

    PS2 indexed rasters use the shared GS page/CLUT decoder. Xbox native
    rasters use the shared DXT decoder after explicit relocation of the
    resource/Data pointers. Neither route introduces traffic-specific pixel
    packing or enables raster writing.
    """
    ok, why = texture.decodable
    if not ok:
        return preview_mod.ImageTrack(
            label=texture.name, width=texture.width, height=texture.height,
            rgba=None, note=why, obj=texture)
    if texture.native is not None and lib.family in (FAMILY_GC,
                                                     FAMILY_GEN0_GC):
        return gctraffic.image(lib, texture)
    if texture.native is not None:
        from ..model import xboxraster
        rgba = xboxraster.rgba(lib.blob, texture.native)
        return preview_mod.ImageTrack(
            label=texture.name, width=texture.width, height=texture.height,
            rgba=rgba, note="Read-only Xbox native DXT raster; explicit relocated resource/Data pointers inside this file",
            obj=texture)
    from ..model import pixels as px
    w, h, d = texture.width, texture.height, texture.depth
    said = {"wheel": "the shared wheel texture, selected by every vehicle",
            "gloss": "a reflection the engine lays over the paint",
            "underside": "the underside, shared by every vehicle",
            }.get(texture.role, "this vehicle's own skin")
    return preview_mod.ImageTrack(
        label=texture.name, width=w, height=h,
        rgba=lambda: px.ps2_rgba(lib.blob, texture.pixels, texture.palette,
                                 w, h, d),
        levels=preview_mod.ps2_chain(lib.blob, texture.pixels,
                                     texture.palette, w, h, d),
        note="read from RwRaster.cpPixels inside this file; %s" % said,
        obj=texture)


def texture_images(lib):
    """`[ImageTrack]` for every texture this library holds, in file order."""
    return [t for t in (texture_image(lib, tex)
                        for tex in lib.textures.values()) if t is not None]


class TrafficTexture(object):
    """One `RwTexture` this library embeds, with the raster behind it.

    `role` is what the file says it is for — `"skin"` for a vehicle's own
    `mpTexture`, `"wheel"` for the header's shared `mpWheelTexture` — and
    `owners` names the models that select it, because a texture is shared by
    every mesh drawn with it and a surface listing it once needs to say whose.

    `pixels` and `palette` are file offsets, zero where the raster's own
    pointers do not land inside this file. Kept as offsets rather than decoded
    here for the same reason `codecs.rcx` keeps them: whether a given depth can
    be read is `model.pixels`' question, not this codec's.
    """

    __slots__ = ("name", "role", "offset", "raster_offset", "width", "height",
                 "depth", "pixels", "palette", "owners", "native", "native_refusal")

    def __init__(self, name, role, offset, raster_offset, width, height,
                 depth, pixels, palette):
        self.name = name
        self.role = role
        self.offset = offset
        self.raster_offset = raster_offset
        self.width = width
        self.height = height
        self.depth = depth
        self.pixels = pixels
        self.palette = palette
        self.owners = []
        self.native = None
        self.native_refusal = ""

    @property
    def decodable(self):
        """Whether `model.pixels` can produce a raster, and why not if it
        cannot. A reason, never a bare False — an undecoded texture that
        cannot say why is indistinguishable from one nobody looked at."""
        if self.native is not None:
            return True, ""
        if self.native_refusal:
            return False, self.native_refusal
        if self.depth not in DECODABLE_DEPTHS:
            return False, ("%d bpp; this codec decodes %s"
                           % (self.depth,
                              " and ".join(str(d) for d in DECODABLE_DEPTHS)))
        if not self.pixels:
            return False, "RwRaster.cpPixels does not resolve inside this file"
        if not self.palette and self.depth <= 8:
            return False, "RwRaster.palette does not resolve inside this file"
        return True, ""

    @property
    def pixel_bytes(self):
        return self.width * self.height * self.depth // 8

    @property
    def palette_entries(self):
        return (1 << self.depth) if self.depth in (4, 8) else 0

    def label(self):
        return "%s %dx%d %dbpp" % (self.name, self.width, self.height,
                                   self.depth)

    def __repr__(self):
        return "TrafficTexture(%s, %s)" % (self.role, self.label())


class TrafficModel(object):
    """One `TrafficCarStructure` — a spawnable traffic vehicle."""

    __slots__ = ("index", "record_offset", "vehicle_id", "radius",
                 "num_lod_objects", "lod_objects", "num_flying_objects",
                 "flying_objects", "num_wheels", "wheel_radii", "wheel_id",
                 "texture", "texture_name", "front_axle", "front_axle_offset",
                 "rear_axle",
                 "rear_axle_offset", "glass_opacity", "changes_colour",
                 "has_env_map", "bbox_sup", "bbox_inf", "has_bounding_hull",
                 "hull_vertices", "hull_edges", "hull_planes", "points",
                 "main_matrix", "wheel_matrices", "wheel_cache",
                 "flying_matrices", "flying_cache", "flying_bboxes")

    def __init__(self, index, record_offset):
        self.index = index
        self.record_offset = record_offset
        self.points = []
        self.flying_bboxes = []
        #: The name of the `RwTexture` at `mpTexture`, or "" where the pointer
        #: does not resolve. This is the *material* every mesh of this vehicle
        #: binds — see `_mesh_materials`.
        self.texture_name = ""

    def flying_placement(self, piece):
        """The transform that puts flying piece `piece` on the vehicle.

        `None` when the slot is unused, which a caller must treat as "do not
        draw" rather than "draw at the origin" — drawing at the origin is the
        defect this accessor exists to make impossible to reintroduce.
        """
        if 0 <= piece < len(self.flying_matrices):
            return self.flying_matrices[piece]
        return None

    def wheel_placement(self, wheel):
        """The transform for wheel `wheel` of the shared `mpWheelObject` mesh.

        Carries scale as well as position: the one wheel mesh in the header is
        every vehicle's wheel, resized here.
        """
        if 0 <= wheel < len(self.wheel_matrices):
            return self.wheel_matrices[wheel]
        return None

    def wheel_radius_from_matrix(self, wheel):
        """`mrWheelRadii[wheel]` as the file's own matrix implies it.

        The declared radius is 0.3350 times the wheel matrix's scale on every
        one of 1080 corpus wheels, so this is a derivation the record can be
        checked against rather than a second authored number.
        """
        m = self.wheel_placement(wheel)
        if m is None:
            return None
        scale = (m[3] ** 2 + m[4] ** 2 + m[5] ** 2) ** 0.5     # |up|
        return WHEEL_MESH_RADIUS * scale

    @property
    def name(self):
        """The `EB2VehicleType` member this slot is, or a numbered fallback."""
        if 0 <= self.index < len(VEHICLE_TYPES):
            return VEHICLE_TYPES[self.index]
        return "eB2VEHICLE_%d" % self.index

    @property
    def short_name(self):
        return self.name.replace("eB2VEHICLE_", "")

    @property
    def vehicle_class(self):
        """`CAR`, `VAN`, `BUS`, `CAB`, `PAYLOAD` or `PROP`.

        **Criterion's own grouping, read out of the enumerator rather than
        invented.** `EB2VehicleType`'s members are `<CLASS>_<VARIANT>` without
        exception across all 26 slots, so the leading token is a classification
        the engine's author wrote down. Six classes over 25 populated slots is
        what makes a fleet navigable without a taxonomy nobody can check.
        """
        return self.short_name.split("_", 1)[0]

    @property
    def populated(self):
        """Does this slot hold a vehicle at all?

        `FixUpTRA` registers a model only when `mnNumLODObjects[0] > 0`, so that
        is the engine's own test for an occupied slot and this uses no other.
        """
        return bool(self.num_lod_objects and self.num_lod_objects[0] > 0)

    def extent(self):
        """`(dx, dy, dz)` of the declared bounding box."""
        return tuple(self.bbox_sup[i] - self.bbox_inf[i] for i in range(3))

    def __repr__(self):
        return "<TrafficModel %d %s>" % (self.index, self.short_name)


class Gen0TrafficModel(object):
    """One Generation 0 traffic slot: a full-detail clump and a low one.

    **Deliberately not a `TrafficModel`.** The two share a name and almost
    nothing else: a Generation 1 record is 3,840 bytes of Criterion-authored
    fields with placement matrices, wheel radii, axles and a bounding hull, and
    a Generation 0 slot is two stock `RpClump` pointers. Giving them one class
    would mean every field of one being absent on the other, and the first
    caller to forget which it held would read `wheel_radii` off a clump. They
    are joined where it is true — both are a *slot in a traffic library* — and
    `TrafficLibrary.populated_models` returns whichever the file holds.

    Naming: Generation 0 has no `EB2VehicleType` and nothing in the file names
    a vehicle, but the executable does, by the id that indexes these tables
    (`codecs.b1traffic.VEHICLES`).
    """

    __slots__ = ("index", "name", "high", "low", "high_offset", "low_offset",
                 "box_offset", "radius", "atomics", "geometries")

    def __init__(self, index, high, low, high_offset, low_offset):
        self.index = index
        #: The runtime pointers, as the file stores them.
        self.high = high
        self.low = low
        #: Where in the file those two words live — what a writer would splice.
        self.high_offset = high_offset
        self.low_offset = low_offset
        #: `model.rwinstance.Atomic` for the full-detail clump, once walked.
        self.atomics = []
        self.geometries = []
        self.name = b1traffic.model_name(index)
        #: The declared `{sup, inf}` box. GameCube keeps its own somewhere else.
        self.box_offset = gen0_bbox_offset(index)
        self.radius = 0.0

    @property
    def short_name(self):
        return self.name

    @property
    def populated(self):
        """Does this slot hold a vehicle?

        The file's own test, and it is the *high* pointer that decides: the two
        tables have identical live-slot patterns on 7 of 7 PS2 files, so either
        would answer the same, and the high one is the one the engine reads
        first in `InitFromTRAFile`.
        """
        return bool(self.high)

    def __repr__(self):
        return "<Gen0TrafficModel %d %s>" % (
            self.index, "live" if self.populated else "empty")


#: GameCube main RAM. A relocated GameCube image's pointers all live here, and
#: the window is the console's, not a guess: MEM1 is 24 MB mapped at
#: 0x80000000, so 0x81800000 is its end.
GC_RAM_LO, GC_RAM_HI = 0x80000000, 0x81800000

#: How many pointer slots Generation 0's GameCube library opens with. Measured
#: on three byte-identical acquisitions: 36 dense non-zero MEM1 addresses.
#: Slots 0 and 2-35 are clumps; slot 1 is separately typed. The paired banks
#: are 2-18 and 19-35, not two tables of eighteen vehicles.
GEN0_GC_TABLE = 36

#: How many of them may be anything in a file that is damaged or cut short.
GC_SPARED = 3


def _gen0_gc_shape(blob, spared=0):
    """Is this a relocated *GameCube* Generation 0 traffic library?

    Identification and supported decoding are separate: `gctra` reads what
    this names, and refuses it where the targets of the table are not clumps.

    The test claims only what it measures: the leading table is 36 non-zero
    words, every one a plausible MEM1 address, and they span less than the
    file. Only the separately verified container reader asserts their targets.
    `spared` words may be anything, for a file that is known to be a library
    and may be damaged.
    """
    if len(blob) < 4 * GEN0_GC_TABLE:
        return False
    words = struct.unpack_from(">%dI" % GEN0_GC_TABLE, blob, 0)
    words = sorted(w for w in words if GC_RAM_LO <= w < GC_RAM_HI)
    most = GEN0_GC_TABLE - spared
    return any(last - first < len(blob) for first, last in
               zip(words, words[most - 1:]))


#: How much has to be where a base says before one is believed that does not
#: satisfy every pointer.
BASE_WITNESSES = 3


def _gen0_endian(blob):
    """Which byte order a Generation 0 traffic library is in, or None.

    There is no banner to read it out of, so it is decided the way the format
    allows: word 0 is a pointer to `GEN0_FIRST_DATUM`, which fixes a candidate
    base, and the base is accepted only if the model table then lands on
    RenderWare clumps. Both orders are tried and at most one can pass.
    """
    if len(blob) < GEN0_SIZEOF_HEADER:
        return None
    for e in ("<", ">"):
        if _gen0_base(blob, e) is not None:
            return e
    return None


def _gen0_base(blob, endian, spared=False):
    """The relocation base of a Generation 0 library, or None. `spared`: half
    of the slots may lead elsewhere, in a file that is damaged or cut short.

    Two conditions, and the second is the one that makes this a measurement
    rather than a guess. The first fixes a *candidate*: word 0 points at the
    first datum, so `base = word0 - GEN0_FIRST_DATUM`. The second tests it --
    **every populated model slot must land on an `RwObject` whose type is
    `rpCLUMP`**. A wrong base has no reason to satisfy that, which is exactly
    why this PS2-layout hypothesis is not reused for GameCube. Its separate
    native container is handled by gctra rather than guessed through this path.
    """
    n = len(blob)
    word0, = struct.unpack_from(endian + "I", blob, 0)
    if not word0:
        return None
    base = word0 - GEN0_FIRST_DATUM
    if base <= 0:
        return None
    slots = []
    for table, _label in GEN0_MODEL_TABLES:
        for i in range(GEN0_NUM_MODELS):
            at = table + 4 * i
            if at + 4 > n:
                return None
            ptr, = struct.unpack_from(endian + "I", blob, at)
            if ptr:
                slots.append(ptr)
    good = sum(rwinstance.is_clump(blob, endian, ptr - base) for ptr in slots)
    if spared:
        return base if good >= max(BASE_WITNESSES, len(slots) / 2) else None
    return base if slots and good == len(slots) else None


class TrafficLibrary(object):
    """A parsed `.TRA`. Holds the source bytes: editing is re-encoding."""

    def __init__(self, blob):
        self.blob = blob
        self.endian = "<"
        self.version = 0
        self.loaded_state = 0
        self.data_size = 0
        self.num_vehicles = 0
        self.header_pointers = []       # the 8 slots at +16..+44
        self.wheel_texture = 0          # GameCube's slot for it; see codecs.gctraffic
        self.record_size = SIZEOF_RECORD
        self.header_size = SIZEOF_HEADER
        self.base = None                # solved load address, or None
        #: Some of its pointers lead nowhere, and `base` is the one the rest
        #: agree on. What they lead to is shown, and nothing is written.
        self.damaged = False
        self.models = []
        self.records_refused = None     # why, when the family is not decodable
        self.gc_native = None          # read-only container/local geometry, not an assembled vehicle
        #: Generation 0 declares no version, so the family cannot be derived
        #: from `mxVersionNumber` the way Generation 1's is. `parse()` sets it
        #: for Generation 0 and leaves it None otherwise, and `family` prefers
        #: the derivation whenever there is one — so the declared route stays
        #: authoritative and this never overrides a file that speaks for itself.
        self.declared_family = None
        #: The four Generation 0 header slots, by the names `PreLoadTRAFile`
        #: stores them under. Empty on Generation 1.
        self.gen0_textures = {}
        self.gen0_shadow = 0
        #: `{name: TrafficTexture}` in file order — every `RwTexture` this
        #: library embeds, deduplicated by name because the shared wheel
        #: texture is one raster selected by every vehicle.
        self.textures = collections.OrderedDict()

    def texture_named(self, name):
        return self.textures.get(name)

    @property
    def cut_short(self):
        """`(bytes it should hold at least, bytes held)` of a cut file, or None."""
        return (self.data_size, len(self.blob)) \
            if self.data_size > len(self.blob) else None

    @property
    def magic(self):
        return self.version >> 16

    @property
    def revision(self):
        return self.version & 0xFFFF

    @property
    def generation(self):
        """0 or 1 — which of the two formats these bytes are."""
        return 0 if self.family in GEN0_FAMILIES else 1

    @property
    def family(self):
        return revision_family(self.version) or self.declared_family

    @property
    def populated_models(self):
        return [m for m in self.models if m.populated]

    def painted_models(self):
        """The vehicles that take one of the traffic colors.

        Burnout 2 says so per record (`mbMainSurfaceChangesColour`); Burnout 1
        by pipeline, per material (`b1traffic.KIND_PAINTED`).
        """
        if self.generation:
            return [m for m in self.populated_models if m.changes_colour]
        return [m for m in self.populated_models
                if b1traffic.is_painted(self, m)]

    def offset_of(self, pointer):
        """A runtime pointer as a file offset, or None if it is not in range."""
        if self.base is None or not pointer:
            return None
        off = pointer - self.base
        return off if 0 <= off < len(self.blob) else None

    def rel(self, pointer):
        """`offset_of` as `model.rwinstance` asks for it: -1 for one that is
        not in range. It was given None, so that one bad pointer in one
        vehicle ended the picture of all (2026-12-25)."""
        off = self.offset_of(pointer)
        return -1 if off is None else off


def solve_base(blob, endian, pointers, header_size=SIZEOF_HEADER):
    """Recover the load address from the file's own pointers.

    The anchor is structural rather than a constant: whatever the exporter's
    base was, the first datum it could have written sits immediately after
    `sizeof(TrafficStreamStructure)`, so the smallest pointer in the file minus
    that size is the candidate. It is accepted only if every declared pointer
    then lands inside the file — which is the part that would fail loudly if
    the anchor were wrong.
    """
    live = [p for p in pointers if p]
    if not live:
        return None
    base = min(live) - header_size
    if base <= 0:
        return None
    n = len(blob)
    if all(0 <= p - base < n for p in live):
        return base
    return None


def likely_base(lib, pointers):
    """The load base of a Generation 1 library that is damaged or cut short.

    `solve_base` wants every pointer inside the file. So one damaged record of
    26, or a file a thousandth too short, hid every vehicle in it (2026-12-25).
    Here the textures are the witness: under the right base each record leads
    to an `RwTexture` with a name and a raster. Measured on the ten libraries
    held and on 30 damaged copies: 24 or 25 records do under the right base,
    fewer in a cut file, and none under any other.
    """
    found = []
    for base in sorted({p - lib.header_size for p in pointers
                        if p > lib.header_size}):
        lib.base = base
        found.append((sum(_texture_at(lib, m.texture, "skin") is not None
                          for m in lib.models), base))
    lib.base = None
    found = sorted(found)[-2:]
    if not found or found[-1][0] < BASE_WITNESSES or (
            len(found) == 2 and found[0][0] == found[1][0]):
        return None
    return found[-1][1]


@register
class TraCodec(Codec):
    """`.TRA` — the traffic vehicle model library."""

    ext = (".tra",)
    magic = None                # the magic is 16-bit and endian-dependent, so
    magic_offset = 0            # `sniff` tests it rather than a byte string
    platform = "any"
    schema = "TrafficStreamStructure"
    name = "tra"
    claims = CLAIMS
    #: **Earned on the corpus, not asserted here.** `codecs.trawrite` re-packs
    #: every modeled field out of the model into a copy of the source, so a
    #: field the reader mis-read comes back different — and 12 of 12 PS2 and
    #: 3 of 3 Xbox files re-emit byte for byte. GameCube never reaches the
    #: writer: `trawrite.writable` refuses a library whose records this codec
    #: declined to decode, so the flag is a claim about the *codec* and the
    #: refusal is what keeps it from becoming a claim about every revision.
    round_trip_proven = True

    # ---- identification ----------------------------------------------------
    def sniff(self, blob):
        """The declared magic, or Generation 0's structure.

        **A codec may not refuse what it parses**, and that rule is what puts
        the Generation 0 test here rather than only in `parse`. Before it, 10
        Burnout 1 files were claimed by this codec's extension and refused by
        its own sniff, so `model.scenesource` — which asks `sniff()` directly
        -- reported no geometry for a file the codec can now read.

        The magic half is a *declared signature*; the Generation 0 half is a
        *structural* test, and the distinction matters: a structural sniff may
        identify and may never refute a filename
        (`CONTENT_IDENTIFICATION.md`). Nothing here refutes anything — `.tra`
        is the name either way — so this only decides which format the bytes
        are.
        """
        return (_endian_of(blob) is not None
                or _gen0_endian(blob) is not None
                or _gen0_gc_shape(blob))

    def match_magic(self, blob):
        return self.sniff(blob) if blob else False

    def match(self, path=None, blob=None):
        """As the base class, but naming the signature it actually matched.

        `Codec.magic` is a byte string at a fixed offset, and this format's
        signature is a 16-bit word whose *byte order is part of what is being
        tested* — so it cannot be declared that way, and leaving `magic` None
        made the base class report the match as "magic None at +0". The claim
        is still MAGIC-strength: a declared signature was found in the content.
        """
        m = super(TraCodec, self).match(path, blob)
        if m is not None and m.confidence == MAGIC:
            e = _endian_of(blob)
            return m._replace(reason="mxVersionNumber high half 0x%04X at +0 (%s)"
                              % (MAGIC16, "big-endian" if e == ">"
                                 else "little-endian"))
        return m

    # ---- parse -------------------------------------------------------------
    def parse(self, blob, ctx=None):
        endian = _endian_of(blob)
        if endian is None:
            # No banner. Either Generation 0, or not a traffic library at all.
            # Order matters: the declared signature is tried first and always
            # wins, so a Generation 1 file can never be mistaken for a
            # Generation 0 one by a structural coincidence.
            return self._parse_gen0(blob)
        if len(blob) < SIZEOF_HEADER:
            raise BinaryError(
                "file is %d bytes, shorter than sizeof(TrafficStreamStructure) "
                "= %d" % (len(blob), SIZEOF_HEADER),
                offset=0, path="tra/header")

        lib = TrafficLibrary(blob)
        lib.endian = endian
        u32 = lambda o: struct.unpack_from(endian + "I", blob, o)[0]
        i32 = lambda o: struct.unpack_from(endian + "i", blob, o)[0]

        lib.version = u32(OFF_VERSION)
        lib.loaded_state = i32(OFF_LOADED)
        lib.data_size = u32(OFF_DATASIZE)
        lib.num_vehicles = u32(OFF_NUMVEH)
        # +16..+44. PS2 names two (mpWheelObject, mpWheelTexture) and pads the
        # rest; the ports spend the reserved words, so read all eight and let
        # the outline say which are named.
        lib.header_pointers = [u32(16 + 4 * i) for i in range(8)]

        family = lib.family
        if family not in RECORDS_DECODABLE:
            lib.base = solve_base(blob, endian, lib.header_pointers)
            lib.records_refused = (
                "revision 0x%04X is not a layout this codec knows"
                % lib.revision)
            return lib
        if family == FAMILY_GC:
            # 64 bytes longer, and the header names eight wheels and then the
            # atlas (`codecs.gctraffic`).
            lib.record_size = gctraffic.RECORD_SIZE
            lib.header_size = gctraffic.HEADER_SIZE
            lib.wheel_texture = u32(gctraffic.WHEEL_TEXTURE)

        lib.models = [self._record(blob, endian, i, lib.record_size)
                      for i in range(NUM_MODELS)]
        ptrs = list(lib.header_pointers)
        for m in lib.models:
            ptrs.extend(m.lod_objects)
            ptrs.extend(m.flying_objects)
            ptrs.append(m.texture)
        if family == FAMILY_GC:
            ptrs.append(lib.wheel_texture)
        lib.base = solve_base(blob, endian, ptrs, lib.header_size)
        if lib.base is None:
            lib.base = likely_base(lib, ptrs)
            lib.damaged = lib.base is not None
        self._read_textures(lib)
        return lib

    def _read_textures(self, lib):
        """Resolve `mpWheelTexture` and every `mpTexture` into `lib.textures`.

        Runs after `solve_base` because every pointer here is a runtime
        address, and it is the only reason this is a separate pass rather than
        part of `_record`.

        A texture that does not resolve is **omitted and its model records no
        name**, which is what keeps *"this vehicle has no texture"* and *"this
        vehicle's texture could not be read"* apart downstream: the first is a
        model with no `texture_name`, the second is a `TrafficTexture` whose
        `decodable` says why.
        """
        if lib.base is None:
            return
        pointer = lib.header_pointers[1]
        if lib.family == FAMILY_XBOX:       # its eight words are wheel meshes
            from . import traxbox
            pointer = traxbox.wheel_texture_pointer(lib)
        elif lib.family == FAMILY_GC:
            pointer = lib.wheel_texture
        wheel = _texture_at(lib, pointer, "wheel")
        if wheel is not None:
            lib.textures[wheel.name] = wheel
        for m in lib.models:
            ref = _texture_at(lib, m.texture, "skin")
            if ref is None:
                continue
            m.texture_name = ref.name
            lib.textures.setdefault(ref.name, ref).owners.append(m.index)

    def _parse_gen0(self, blob):
        """A Generation 0 traffic library — Burnout 1's, which declares nothing.

        Raises when the bytes are neither generation, so a caller that hands
        this codec something else still gets a message about what was tested.
        """
        endian = _gen0_endian(blob)
        spared = endian is None and len(blob) >= GEN0_SIZEOF_HEADER and \
            _gen0_base(blob, "<", True) is not None
        if spared:
            endian = "<"
        if endian is None:
            if _gen0_gc_shape(blob, GC_SPARED):
                lib = TrafficLibrary(blob)
                lib.endian = ">"
                lib.declared_family = FAMILY_GEN0_GC
                from . import gctra
                try:
                    lib.gc_native = gctra.parse(blob)
                except (gctra.Unsupported, ValueError) as exc:
                    lib.records_refused = str(exc)
                else:
                    lib.base = lib.gc_native["container"]["base"]
                    lib.header_pointers = lib.gc_native["container"]["pointers"]
                    b1traffic.attach_gamecube(lib)
                return lib
            raise BinaryError(
                "not a traffic library: mxVersionNumber's high half is not "
                "0x%04X in either byte order, and no relocation base places "
                "the Generation 0 model table on RenderWare clumps"
                % MAGIC16, offset=OFF_VERSION, path="tra/mxVersionNumber")

        lib = TrafficLibrary(blob)
        lib.endian = endian
        lib.declared_family = (FAMILY_GEN0_GC if endian == ">"
                               else FAMILY_GEN0_PS2)
        lib.base = _gen0_base(blob, endian, spared)
        lib.damaged = spared
        u32 = lambda o: struct.unpack_from(endian + "I", blob, o)[0]

        lib.gen0_textures = collections.OrderedDict((
            ("mpNormalGlossRaster", u32(GEN0_OFF_NORMAL_GLOSS)),
            ("mpPreGlossRaster", u32(GEN0_OFF_PRE_GLOSS)),
            ("mpWheelsTexture", u32(GEN0_OFF_WHEELS_TEXTURE)),
            ("mpUndersideTexture", u32(GEN0_OFF_UNDERSIDE_TEXTURE)),
        ))
        lib.gen0_shadow = u32(GEN0_OFF_SHADOW)
        # `header_pointers` keeps its Generation 1 meaning — "the named
        # pointer slots of this file's header" — so surfaces that render it
        # need no branch. It is the four textures plus the shadow clump here.
        lib.header_pointers = list(lib.gen0_textures.values()) + [lib.gen0_shadow]

        lib.models = []
        for i in range(GEN0_NUM_MODELS):
            hi_at = GEN0_OFF_HIGH + 4 * i
            lo_at = GEN0_OFF_LOW + 4 * i
            lib.models.append(Gen0TrafficModel(i, u32(hi_at), u32(lo_at),
                                               hi_at, lo_at))
        for m in lib.models:
            if m.populated:
                m.atomics = rwinstance.walk_clump(blob, endian, lib.offset_of,
                                                  m.high)
                m.geometries = [a.geometry for a in m.atomics
                                if a.geometry is not None]
        b1traffic.attach_station(lib)
        return lib

    def _record(self, blob, e, index, size=SIZEOF_RECORD):
        off = RECORD_BASE + index * size
        u32 = lambda o: struct.unpack_from(e + "I", blob, off + o)[0]
        i32 = lambda o: struct.unpack_from(e + "i", blob, off + o)[0]
        f32 = lambda o: struct.unpack_from(e + "f", blob, off + o)[0]
        i8 = lambda o: struct.unpack_from(e + "b", blob, off + o)[0]

        m = TrafficModel(index, off)
        m.vehicle_id = i32(F["meVehicleID"])
        m.radius = f32(F["mrVehicleRadius"])
        # `mnNumLODObjects` is 12 bytes and `mpLODObjects` 12 bytes: three LOD
        # levels, each a count and a pointer. Same shape for the flying parts.
        m.num_lod_objects = [i32(F["mnNumLODObjects"] + 4 * k) for k in range(3)]
        m.lod_objects = [u32(F["mpLODObjects"] + 4 * k) for k in range(3)]
        m.num_flying_objects = [i32(F["mnNumFlyingObjects"] + 4 * k)
                                for k in range(3)]
        m.flying_objects = [u32(F["mpFlyingObjects"] + 4 * k) for k in range(3)]
        m.num_wheels = i32(F["mnNumWheels"])
        m.wheel_radii = [f32(F["mrWheelRadii"] + 4 * k) for k in range(6)]
        m.wheel_id = i32(F["mnWheelID"])
        m.texture = u32(F["mpTexture"])
        m.front_axle = i32(F["mbFrontAxleExists"])
        m.front_axle_offset = f32(F["mrFrontAxleOffset"])
        m.rear_axle = i32(F["mbRearAxleExists"])
        m.rear_axle_offset = f32(F["mrRearAxleOffset"])
        m.glass_opacity = f32(F["mrGlassOpacity"])
        m.changes_colour = i32(F["mbMainSurfaceChangesColour"])
        m.has_env_map = i32(F["mbMainSurfaceHasEnvMap"])
        # The placement matrices. `mMainMatrix` and `mFlyingCache` are zero in
        # every shipped record, so `_matrix` returns None for them and nothing
        # downstream can apply a collapsing transform by accident.
        m.main_matrix = _matrix(blob, e, off + F["mMainMatrix"])
        m.wheel_matrices = [
            _matrix(blob, e, off + F["mWheelMatrices"] + SIZEOF_MATRIX * k)
            for k in range(MAX_WHEELS)]
        m.wheel_cache = [
            _matrix(blob, e, off + F["mWheelCache"] + SIZEOF_MATRIX * k)
            for k in range(MAX_WHEELS)]
        m.flying_matrices = [
            _matrix(blob, e, off + F["mFlyingMatrices"] + SIZEOF_MATRIX * k)
            for k in range(MAX_FLYING)]
        m.flying_cache = [
            _matrix(blob, e, off + F["mFlyingCache"] + SIZEOF_MATRIX * k)
            for k in range(MAX_FLYING)]
        # SRCBBox is {RwV3d sup; i32 tag; RwV3d inf; i32 pad} — sup FIRST.
        m.bbox_sup = tuple(f32(F["mBBox"] + 4 * k) for k in range(3))
        m.bbox_inf = tuple(f32(F["mBBox"] + 16 + 4 * k) for k in range(3))
        # One local box per flying piece, in the piece's own space.
        m.flying_bboxes = [
            (tuple(f32(F["mFlyingBBoxes"] + SIZEOF_BBOX * k + 4 * j)
                   for j in range(3)),
             tuple(f32(F["mFlyingBBoxes"] + SIZEOF_BBOX * k + 16 + 4 * j)
                   for j in range(3)))
            for k in range(MAX_FLYING)]
        m.has_bounding_hull = i32(F["mbBoundingHull"])
        h = F["mBoundingHull"]
        m.hull_vertices = i32(h + 768)
        m.hull_edges = i32(h + 772)
        m.hull_planes = i32(h + 776)
        m.points = [TrafficPoints(k, i8(OFF_POINTS + 2 * j),
                                  i8(OFF_POINTS + 2 * j + 1))
                    for j, k in enumerate(POINT_KINDS)]
        return m

    # ---- build -------------------------------------------------------------
    def build(self, lib, ctx=None):
        """Re-emit the library with every modeled field packed from the model.

        Delegated to `codecs.trawrite`, which owns the writer and its refusals.
        Kept as a one-line forward rather than inlined so the authoring surface
        has one owner: `trawrite.EDITABLE_FIELDS` is the answer to *"what can I
        change?"*, and a second list here would drift from it.
        """
        from . import trawrite
        return trawrite.build(self, lib, ctx)

    # ---- validate ----------------------------------------------------------
    def validate(self, lib, ctx=None):
        if lib.generation == 0:
            return self._validate_gen0(lib)
        c = Checker(self.name)
        c.error(lib.magic == MAGIC16, "MAGIC",
                "mxVersionNumber high half is 0x%04X, not 0x%04X"
                % (lib.magic, MAGIC16), claim="tra.magic")
        c.warn(lib.family is not None, "REVISION",
               "revision 0x%04X is not one of the four the corpus contains "
               "(0x0007, 0x0008, 0x2001, 0x2004)" % lib.revision,
               claim="tra.magic")
        c.error(lib.data_size == len(lib.blob), "DATASIZE",
                "munDataSize is 0x%X but the file is 0x%X bytes"
                % (lib.data_size, len(lib.blob)), claim="tra.datasize")

        # `munNumVehicles` is 0 in every shipped file — an INFO, never a
        # failure. A validator that demanded 26 here would be asserting the
        # opposite of what the engine does.
        c.note("NUMVEHICLES",
               "munNumVehicles is %d; the engine takes its bound from "
               "TrackData.mnNumTrafficVehicles in the .bgd, so 0 is expected"
               % lib.num_vehicles, claim="tra.numvehicles")

        if lib.records_refused:
            c.note("RECORDS_REFUSED", lib.records_refused,
                   claim="tra.header")
            return c.count("models", 0).done()

        c.error(lib.base is not None and not lib.damaged, "BASE",
                "no load base satisfies every declared pointer, so " + (
                    "what the others lead to is shown" if lib.damaged else
                    "this file's relocation could not be solved"),
                claim="tra.base")
        c.error(len(lib.models) == NUM_MODELS, "COUNT",
                "expected %d TrafficCarStructure records, read %d"
                % (NUM_MODELS, len(lib.models)), claim="tra.header")

        bad_id = [m.index for m in lib.models if m.vehicle_id != m.index]
        c.error(not bad_id, "VEHICLE_ID",
                "meVehicleID differs from the slot index on %s %s -- the "
                "array is indexed by EB2VehicleType, so they must agree"
                % (plural(len(bad_id), "record"), bad_id[:8]), claim="tra.header")

        if lib.base is not None:
            ptrs = []
            for m in lib.models:
                ptrs.extend([("lod", m.index, p) for p in m.lod_objects if p])
                ptrs.extend([("flying", m.index, p) for p in m.flying_objects if p])
                if m.texture:
                    ptrs.append(("texture", m.index, m.texture))
            out = [p for p in ptrs if lib.offset_of(p[2]) is None]
            c.error(not out, "POINTERS",
                    "%d of %d declared pointers fall outside the file under the "
                    "solved base" % (len(out), len(ptrs)), claim="tra.base")
            mis = [p for p in ptrs if (p[2] - lib.base) % 16]
            c.warn(not mis, "ALIGNMENT",
                   "%d of %d declared pointers are not 16-byte aligned"
                   % (len(mis), len(ptrs)), claim="tra.base")

        # A populated slot should have a positive radius and a non-degenerate
        # box; an empty slot should have neither. Either way round is a real
        # signal, so check both directions rather than only the populated one.
        for m in lib.models:
            if not m.populated:
                continue
            c.error(m.radius > 0.0, "RADIUS",
                    "%s is populated but mrVehicleRadius is %g"
                    % (m.short_name, m.radius), claim="tra.header")
            dx, dy, dz = m.extent()
            c.error(dx > 0.0 and dy > 0.0 and dz > 0.0, "BBOX",
                    "%s has a degenerate bounding box (%g, %g, %g)"
                    % (m.short_name, dx, dy, dz), claim="tra.header")
            # mrVehicleRadius should bound the box it ships with. Compared
            # against the box's half-diagonal, which is what a radius about the
            # center must cover.
            half = 0.5 * (dx * dx + dy * dy + dz * dz) ** 0.5
            c.warn(m.radius >= half * 0.5, "RADIUS_SCALE",
                   "%s: mrVehicleRadius %.2f is small for a %.2f x %.2f x %.2f "
                   "box" % (m.short_name, m.radius, dx, dy, dz),
                   claim="tra.header")

        # `mMainMatrix` and `mFlyingCache` are runtime fields the exporter
        # never primes. If one ever arrives non-zero the codec is looking at a
        # build whose record it has not measured, and saying so beats applying
        # it.
        live_main = [m.short_name for m in lib.models if m.main_matrix]
        c.warn(not live_main, "MAIN_MATRIX",
               "mMainMatrix is non-zero on %s; it is zero in every measured "
               "file and is treated as runtime state" % live_main[:4],
               claim="tra.runtime_matrices")
        live_cache = [m.short_name for m in lib.models if any(m.flying_cache)]
        c.warn(not live_cache, "FLYING_CACHE",
               "mFlyingCache is non-zero on %s; it is zero in every measured "
               "file" % live_cache[:4], claim="tra.runtime_matrices")

        # Every populated flying piece must have a matrix. Without one the
        # piece can only be drawn on the origin, which is exactly the defect
        # this check exists to make loud.
        missing = []
        for m in lib.models:
            if not m.populated:
                continue
            for level in range(NUM_LOD_LEVELS):
                for k in held(lib, KIND_FLYING, m.num_flying_objects[level]):
                    if m.flying_matrices[k] is None:
                        missing.append("%s[%d]" % (m.short_name, k))
        c.error(not missing, "FLYING_PLACEMENT",
                "%s could only be drawn at the vehicle origin: %s"
                % (counted(len(missing), "flying object has no "
                           "mFlyingMatrices entry, so it",
                           "flying objects have no mFlyingMatrices entry, so "
                           "they"), sorted(set(missing))[:6]),
                claim="tra.flying_placement")

        # The record states each flying piece's *local* box independently of
        # its geometry, so the two are an oracle for the piece association: if
        # index k in the render array were not index k in the matrix array,
        # this would not agree.
        checked = agreed = 0
        for m in lib.populated_models:
            for kind, level, k, block, _t in render_blocks(
                    lib, m, levels=(0,)):
                if kind != KIND_FLYING or k >= MAX_FLYING:
                    continue
                try:
                    geo = ps2mesh.build_mesh(lib.blob, block, lib.endian,
                                             name="fly")
                except (OutOfBounds, BinaryError):
                    continue
                if not geo.vertices:
                    continue
                lo, hi = geo.bounds()
                sup, inf = m.flying_bboxes[k]
                checked += 1
                if all(abs(hi[i] - sup[i]) <= FLYING_BBOX_TOLERANCE
                       and abs(lo[i] - inf[i]) <= FLYING_BBOX_TOLERANCE
                       for i in range(3)):
                    agreed += 1
        if checked:
            c.error(agreed == checked, "FLYING_BBOX",
                    "%d of %d LOD-0 flying objects do not match their own "
                    "mFlyingBBoxes entry, so the piece index does not mean the "
                    "same thing in the render array and the matrix array"
                    % (checked - agreed, checked),
                    claim="tra.flying_placement")
            c.count("flying_placed", checked)

        # `mBBox` is derived, and reconstructing it is the measurement that
        # separates placed flying pieces from unplaced ones. Reported rather
        # than enforced: VAN_STANDARD's box is floored by hand in every file.
        rebuilt = matched = 0
        for m in lib.populated_models:
            got = derived_bbox(lib, m)
            if got is None:
                continue
            rebuilt += 1
            sup, inf = got
            if all(abs(sup[i] - m.bbox_sup[i]) <= 0.011
                   and abs(inf[i] - m.bbox_inf[i]) <= 0.011 for i in range(3)):
                matched += 1
        if rebuilt:
            c.warn(matched >= rebuilt - 1, "BBOX_DERIVED",
                   "only %d of %d models reproduce their own mBBox from the "
                   "geometry; one authored exception (VAN_STANDARD) is "
                   "expected, more than one means a placement is wrong"
                   % (matched, rebuilt), claim="tra.bbox_derived")
            c.count("bbox_reproduced", matched)

        pop = len(lib.populated_models)
        c.note("POPULATED", "%d of %d vehicle slots hold a model"
               % (pop, len(lib.models)), claim="tra.header")
        c.count("models", len(lib.models))
        c.count("populated", pop)
        return c.done()

    # ---- byte accounting ---------------------------------------------------
    def _validate_gen0(self, lib):
        """Generation 0's invariants, which are not Generation 1's.

        **A Generation 1 oracle firing on Generation 0 is this project's most
        repeated mistake** — `UNIT_TILING`, `MESH_OVERFLOW`, `VIF_INEXACT`,
        the mipmap check and `XBOX_PAYLOAD_SLACK` all did it. Every check the
        Generation 1 path makes is about a field this format does not have:
        there is no magic, no `munDataSize` and no revision, so running them
        here would report three errors about a healthy file.
        """
        c = Checker(self.name)
        if getattr(lib, "gc_native", None) is not None:
            from . import gctra
            summary = gctra.summary(lib.gc_native)
            for key, value in summary["metrics"].items():
                c.count("gc_local_" + key, value)
            odd = [m.short_name for m in lib.models if not m.atomics]
            c.error(not odd, "GC_CLUMPS", "no geometry decoded for %s"
                    % ", ".join(odd), claim="tra.header")
            lost = lib.gc_native.get("damaged") or ()
            c.error(not lost, "GC_DAMAGED", "%s of the vehicles cannot be "
                    "read (%s)" % (counted(len(lost), "shape"), "; ".join(
                        "%s: %s" % (b1traffic.gamecube_slot(slot), why)
                        for slot, why in lost[:4])), claim="tra.header")
            return c.count("models", len(lib.models)).done()
        c.error(lib.base is not None, "GEN0_BASE",
                "no relocation base places this file's model table on "
                "RenderWare clumps", claim="tra.header")
        if lib.records_refused:
            c.note("GEN0_RECORDS", lib.records_refused, claim="tra.header")
            return c.done()
        live = lib.populated_models
        lost = [m.short_name for m in live if not all(
            rwinstance.is_clump(lib.blob, lib.endian, lib.offset_of(p))
            for p in (m.high, m.low) if p)]
        c.error(not lib.damaged, "GEN0_DAMAGED", "the table of this file "
                "leads nowhere for %s" % (", ".join(lost) or "its shadow"),
                claim="tra.header")
        c.warn(bool(live), "GEN0_MODELS",
               "no model slot is populated", claim="tra.header")
        # The two tables are parallel: a slot with a high clump and no low one
        # would mean the pattern the corpus shows on 7 of 7 files had broken.
        odd = [m.index for m in lib.models if bool(m.high) != bool(m.low)]
        c.warn(not odd, "GEN0_LOD_PAIRING",
               "slots %s have one detail level and not the other; the high "
               "and low tables agree on every corpus file"
               % ", ".join(str(i) for i in odd[:8]), claim="tra.header")
        return c.done()

    def spans(self, lib, blob, ctx=None):
        led = spans_mod.SpanLedger(len(blob), self.name)
        if not blob:
            return led.seal()
        if lib.generation == 0:
            return self._spans_gen0(lib, blob, led)
        led.own(OFF_VERSION, 4, "tra/mxVersionNumber",
                grade=provenance.OBS, claim="tra.magic")
        led.own(OFF_LOADED, 4, "tra/mxLoadedState", grade=provenance.OBS,
                claim="tra.header")
        led.own(OFF_DATASIZE, 4, "tra/munDataSize", grade=provenance.OBS,
                claim="tra.datasize")
        led.own(OFF_NUMVEH, 4, "tra/munNumVehicles", grade=provenance.OBS,
                claim="tra.numvehicles")
        led.own(16, 48, "tra/header.pointers", grade=provenance.OBS,
                claim="tra.header")
        for m in lib.models:
            led.own(m.record_offset, lib.record_size,
                    "tra/mTrafficModels[%d] %s" % (m.index, m.short_name),
                    grade=provenance.OBS, claim="tra.header")
        # Everything past the header is render data the codec locates but does
        # not model: carried verbatim, and reported as such.
        return led.seal()

    def _spans_gen0(self, lib, blob, led):
        """The Generation 0 header, its two tables and its bounding boxes.

        Deliberately does **not** claim the clumps, atomics or instanced DMA
        beyond the header: they are located and read for display, and the
        ledger's `INTERPRETED` means *a parser read it and can rebuild it*.
        Claiming them would report understanding this codec has not got, which
        is the `.pss` 0.64% mistake run in the other direction.
        """
        if lib.family == FAMILY_GEN0_GC:
            # Never attribute the PS2 header/bounding-box layout to GC.
            # Local geometry is readable but has no span-backed writer.
            return led.seal()
        for off, name, claim in (
                (GEN0_OFF_NORMAL_GLOSS, "mpNormalGlossRaster", "tra.header"),
                (GEN0_OFF_PRE_GLOSS, "mpPreGlossRaster", "tra.header"),
                (GEN0_OFF_WHEELS_TEXTURE, "mpWheelsTexture", "tra.header"),
                (GEN0_OFF_UNDERSIDE_TEXTURE, "mpUndersideTexture",
                 "tra.header")):
            led.own(off, 4, "tra/gen0/%s" % name, grade=provenance.OBS,
                    claim=claim)
        for base, label in GEN0_MODEL_TABLES:
            led.own(base, 4 * GEN0_NUM_MODELS, "tra/gen0/clumps.%s" % label,
                    grade=provenance.OBS, claim="tra.header")
        led.own(GEN0_OFF_SHADOW, 4, "tra/gen0/mpShadowClump",
                grade=provenance.OBS, claim="tra.header")
        for m in lib.models:
            at = gen0_bbox_offset(m.index)
            if at is not None and at + GEN0_BBOX_STRIDE <= len(blob):
                led.own(at, GEN0_BBOX_STRIDE, "tra/gen0/bbox[%d]" % m.index,
                        grade=provenance.OBS, claim="tra.header")
        return led.seal()

    # ---- outline -----------------------------------------------------------
    def outline(self, lib, ctx=None):
        if lib.generation == 0:
            return self._outline_gen0(lib)
        fam = lib.family or "unrecognised"
        root = OutlineNode(
            "Traffic vehicle library", kind=outline_mod.CONTAINER,
            offset=0, size=len(lib.blob), grade=provenance.OBS,
            detail="%d models, revision 0x%04X (%s)"
                   % (len(lib.populated_models), lib.revision, fam),
            claim="tra.header",
            fields=[
                ("mxVersionNumber", "0x%08X" % lib.version),
                ("magic", "0x%04X" % lib.magic),
                ("revision", "0x%04X (%s family)" % (lib.revision, fam)),
                ("byte order", "big-endian" if lib.endian == ">"
                               else "little-endian"),
                ("mxLoadedState", lib.loaded_state),
                ("munDataSize", "0x%X (%s the file size)"
                 % (lib.data_size,
                    "matches" if lib.data_size == len(lib.blob) else "DIFFERS FROM")),
                ("munNumVehicles", "%d -- runtime field, bound comes from "
                                   ".bgd TrackData.mnNumTrafficVehicles"
                                   % lib.num_vehicles),
                ("load base", "0x%08X (solved from the file's own pointers)"
                              % lib.base if lib.base is not None
                              else "[UNK] not solvable"),
            ])

        hdr = OutlineNode(
            "TrafficStreamStructure header", kind=outline_mod.CONTAINER,
            offset=0, size=RECORD_BASE, grade=provenance.OBS,
            detail="%d bytes" % RECORD_BASE, claim="tra.header")
        named = ("mpWheelObject", "mpWheelTexture")
        for i, p in enumerate(lib.header_pointers):
            if lib.family == FAMILY_GC:
                label, grade = "wheel object[%d]" % i, provenance.OBS
            elif i < len(named):
                label, grade = named[i], provenance.OBS
            else:
                # +24 onward is `mnPaddingData` on PS2 and the ports spend it.
                label, grade = "mnPaddingData[%d]" % (i - 2), provenance.UNK
            off = lib.offset_of(p)
            hdr.children.append(OutlineNode(
                label, kind=outline_mod.LEAF, offset=16 + 4 * i, size=4,
                grade=grade, claim="tra.header",
                detail="0x%08X%s" % (p, "" if not p else
                                     " -> +0x%X" % off if off is not None
                                     else " (outside the file)")))
        if lib.family == FAMILY_GC:
            off = lib.offset_of(lib.wheel_texture)
            hdr.children.append(OutlineNode(
                "mpWheelTexture", kind=outline_mod.LEAF,
                offset=gctraffic.WHEEL_TEXTURE, size=4, grade=provenance.OBS,
                claim="tra.header", detail="0x%08X%s"
                % (lib.wheel_texture, " -> +0x%X" % off if off is not None
                   else " (outside the file)")))
        root.children.append(hdr)

        if lib.records_refused:
            root.children.append(OutlineNode(
                "mTrafficModels[26]", kind=outline_mod.RAW,
                offset=RECORD_BASE, size=SIZEOF_HEADER - RECORD_BASE,
                grade=provenance.UNK, claim="tra.header",
                detail="not decoded on this revision",
                fields=[("reason", lib.records_refused)]))
            return root

        arr = OutlineNode(
            "mTrafficModels[%d]" % len(lib.models), kind=outline_mod.CONTAINER,
            offset=RECORD_BASE, size=len(lib.models) * lib.record_size,
            grade=provenance.OBS, claim="tra.header",
            detail="%d populated" % len(lib.populated_models))
        for m in lib.models:
            arr.children.append(self._model_node(lib, m))
        root.children.append(arr)
        return root

    def _model_node(self, lib, m):
        dx, dy, dz = m.extent()
        node = OutlineNode(
            "[%d] %s" % (m.index, m.short_name),
            kind=outline_mod.MESH if m.populated else outline_mod.LEAF,
            offset=m.record_offset, size=lib.record_size,
            grade=provenance.OBS if m.populated else provenance.UNK,
            claim="tra.header",
            detail=("%.2f m radius, %d wheels, %.1f x %.1f x %.1f m"
                    % (m.radius, m.num_wheels, dx, dy, dz)) if m.populated
                   else "empty slot",
            fields=[
                ("meVehicleID", "%d (%s)" % (m.vehicle_id, m.name)),
                ("mrVehicleRadius", "%.4f" % m.radius),
                ("mnNumLODObjects", tuple(m.num_lod_objects)),
                ("mnNumFlyingObjects", tuple(m.num_flying_objects)),
                ("mnNumWheels", m.num_wheels),
                ("mrWheelRadii", ", ".join("%.3f" % r for r in m.wheel_radii
                                           if r) or "none"),
                ("mnWheelID", m.wheel_id),
                ("mpTexture", "0x%08X" % m.texture),
                ("mbFrontAxleExists", "%d @ %.3f" % (m.front_axle,
                                                     m.front_axle_offset)),
                ("mbRearAxleExists", "%d @ %.3f" % (m.rear_axle,
                                                    m.rear_axle_offset)),
                ("mrGlassOpacity", "%.3f" % m.glass_opacity),
                ("mbMainSurfaceChangesColour", m.changes_colour),
                ("mbMainSurfaceHasEnvMap", m.has_env_map),
                ("mBBox.sup", "(%.3f, %.3f, %.3f)" % m.bbox_sup),
                ("mBBox.inf", "(%.3f, %.3f, %.3f)" % m.bbox_inf),
                ("mbBoundingHull", "%d (%d verts, %d edges, %d planes)"
                 % (m.has_bounding_hull, m.hull_vertices, m.hull_edges,
                    m.hull_planes)),
            ], obj=m)
        live_flying = [k for k in range(MAX_FLYING)
                       if m.flying_matrices[k] is not None]
        if live_flying:
            node.children.append(OutlineNode(
                "mFlyingMatrices[%d]" % MAX_FLYING,
                kind=outline_mod.CONTAINER,
                offset=m.record_offset + F["mFlyingMatrices"],
                size=SIZEOF_MATRIX * MAX_FLYING, grade=provenance.OBS,
                claim="tra.flying_placement",
                detail="places each flying piece on the vehicle",
                fields=[("piece %d" % k,
                         "at (%.3f, %.3f, %.3f), local box %.2f x %.2f x %.2f"
                         % (m.flying_matrices[k][9], m.flying_matrices[k][10],
                            m.flying_matrices[k][11],
                            m.flying_bboxes[k][0][0] - m.flying_bboxes[k][1][0],
                            m.flying_bboxes[k][0][1] - m.flying_bboxes[k][1][1],
                            m.flying_bboxes[k][0][2] - m.flying_bboxes[k][1][2]))
                        for k in live_flying]))
        live_wheels = [k for k in range(MAX_WHEELS)
                       if m.wheel_matrices[k] is not None]
        if live_wheels:
            node.children.append(OutlineNode(
                "mWheelMatrices[%d]" % MAX_WHEELS,
                kind=outline_mod.CONTAINER,
                offset=m.record_offset + F["mWheelMatrices"],
                size=SIZEOF_MATRIX * MAX_WHEELS, grade=provenance.OBS,
                claim="tra.wheel_radius_derived",
                detail="places the header's shared mpWheelObject, with scale",
                fields=[("wheel %d" % k,
                         "at (%.3f, %.3f, %.3f), radius %.3f declared / "
                         "%.3f implied by the matrix"
                         % (m.wheel_matrices[k][9], m.wheel_matrices[k][10],
                            m.wheel_matrices[k][11], m.wheel_radii[k],
                            m.wheel_radius_from_matrix(k)))
                        for k in live_wheels]))
        pts = [p for p in m.points if p.count]
        if pts:
            node.children.append(OutlineNode(
                "attachment points", kind=outline_mod.CONTAINER,
                offset=m.record_offset + OFF_POINTS, size=2 * len(POINT_KINDS),
                grade=provenance.OBS, claim="tra.header",
                detail="%d kinds populated" % len(pts),
                fields=[(p.kind, "%s at maTags[%d]"
                         % (counted(p.count, "point"), p.offset))
                        for p in pts]))
        return node

    def _outline_gen0(self, lib):
        """The Generation 0 structure tree: four textures and two tables."""
        if getattr(lib, "gc_native", None) is not None:
            from . import gctra
            summary = gctra.summary(lib.gc_native)
            root = OutlineNode(
                "Traffic vehicle library (Burnout 1, GameCube)",
                kind=outline_mod.CONTAINER, offset=0, size=len(lib.blob),
                grade=provenance.OBS, claim="tra.header",
                detail="%d vehicles, %d textures; read-only"
                       % (len(lib.models), len(lib.textures)),
                fields=list(summary["metrics"].items()))
            for m in lib.models:
                box = struct.unpack_from(">6f", lib.blob, m.box_offset)
                node = OutlineNode(
                    m.short_name, kind=outline_mod.CONTAINER,
                    offset=m.high_offset, size=4, grade=provenance.OBS,
                    claim="tra.header",
                    detail="%.2f m radius" % m.radius,
                    fields=[("clump high", "0x%08X" % m.high),
                            ("clump low", "0x%08X" % m.low),
                            ("box sup", "(%.3f, %.3f, %.3f)" % box[:3]),
                            ("box inf", "(%.3f, %.3f, %.3f)" % box[3:])])
                for k, local in enumerate(m.atomics):
                    node.children.append(OutlineNode(
                        "atomic %d" % k, kind=outline_mod.LEAF,
                        offset=local["atomic"] - lib.base, size=0,
                        grade=provenance.OBS, claim="tra.header",
                        detail="%d vertices, %d meshes"
                               % (len(local["positions"]),
                                  len(local["records"]))))
                root.children.append(node)
            return root
        root = OutlineNode(
            "Traffic vehicle library (Burnout 1)",
            kind=outline_mod.CONTAINER, offset=0, size=len(lib.blob),
            grade=provenance.OBS, claim="tra.header",
            detail="%d of %d slots populated"
                   % (len(lib.populated_models), len(lib.models)),
            fields=[("format", "Generation 0 -- no version word"),
                    ("byte order",
                     "big-endian" if lib.endian == ">" else "little-endian"),
                    ("load base", ("0x%08X" % lib.base) if lib.base
                                  else "[UNK]")])
        if lib.records_refused:
            root.children.append(OutlineNode(
                "traffic models", kind=outline_mod.CONTAINER, offset=0,
                size=0, grade=provenance.OBS, claim="tra.header",
                detail=lib.records_refused))
            return root
        tex = OutlineNode("header textures", kind=outline_mod.CONTAINER,
                          offset=0, size=16, grade=provenance.OBS,
                          claim="tra.header",
                          detail="named by PreLoadTRAFile itself",
                          fields=[(k, "0x%08X" % v)
                                  for k, v in (lib.gen0_textures or {}).items()])
        root.children.append(tex)
        for m in lib.models:
            if not m.populated:
                continue
            box = struct.unpack_from(lib.endian + "6f", lib.blob, m.box_offset)
            root.children.append(OutlineNode(
                m.short_name, kind=outline_mod.LEAF, offset=m.high_offset,
                size=4, grade=provenance.OBS, claim="tra.header",
                detail=counted(len(m.atomics), "atomic"),
                fields=[("mpClumpHigh", "0x%08X" % m.high),
                        ("mpClumpLow", "0x%08X" % m.low),
                        ("box sup", "(%.3f, %.3f, %.3f)" % box[:3]),
                        ("box inf", "(%.3f, %.3f, %.3f)" % box[3:])]))
        return root

    # ---- geometry ----------------------------------------------------------
    def scene(self, lib):
        """The whole traffic fleet as one `model.mesh.Scene`.

        **This method's absence was the defect, not its contents.**
        `model.scenesource.scene_codecs()` selects codecs by
        `hasattr(type(c), "scene")`, and this codec had only `previews()` --
        which emits `preview.SCENE` and which that query cannot see. So
        `scenesource.scene_of()` answered *"no registered codec produces
        geometry for .tra"* about a file the Explorer draws 407 meshes from,
        and `core.verbs` repeated it as *"this format has nothing to show"*,
        *"no visual payload"* and *"nothing to export"* while `edit` sat at
        `sdk-only` with the note *"nothing offers editing"*.

        Four modules asked one question and the codec had not answered it in
        the shape they ask. That is the ninth instance in this project of a
        fact the SDK holds with no reporting path, and the second time
        `model.scenesource` has been the place it was missing — `codecs.sgd`
        needed exactly this in the Generation 0 semantic sprint.

        Both generations answer here, so a Burnout 1 library reaches every
        geometry surface the same way a Burnout 2 one does.

        The vehicles stand side by side (`model.lineup`): the file states no
        place for any of them, and each is modeled around the origin.
        """
        scene = mesh_mod.Scene(name="traffic fleet")
        if lib.records_refused or lib.base is None:
            return scene
        if lib.generation == 0:
            return lineup.side_by_side(b1traffic.fleet_scene(lib))
        for m in lib.populated_models:
            vehicle=model_scene(lib,m,levels=(0,),include_flying=True,include_wheels=True)
            scene.absorb(vehicle)
            scene.material_alpha.update(vehicle.material_alpha)
        return lineup.side_by_side(scene)

    # ---- previews ----------------------------------------------------------
    def previews(self, lib, ctx=None):
        """A Scene of the traffic fleet, on the families whose records decode.

        Geometry reuses `model.ps2mesh` unchanged: a traffic model's LOD entries
        are `GsPS2RenderObjectCar`, the very record `.rcx` already walks, so this
        adds no second decoder. The Xbox payload is a vertex and an index
        buffer, which `codecs.traxbox` reads (2026-12-23, T410).

        The rasters travel as images in their own right, and until now the
        Explorer showed the fleet while the SDK held 26 textures it never put
        on screen. Same seam `codecs.rcx` opened for a race car's skin: the
        codec emits `preview.IMAGE` and the viewer it already has renders it.
        """
        out = {}
        scene = self.scene(lib)
        if scene.meshes:
            out[preview_mod.SCENE] = scene
        tracks = texture_images(lib)
        if tracks:
            out[preview_mod.IMAGE] = tracks
        return out

    def _mesh_of(self, lib, m):
        """Walk LOD 0's first render object into a `mesh.Mesh`, or None."""
        off = lib.offset_of(m.lod_objects[0])
        if off is None or not m.num_lod_objects[0]:
            return None
        e = lib.endian
        try:
            _pipeline, data_ptr, _nice, data_size = struct.unpack_from(
                e + "IIII", lib.blob, off)
        except struct.error:
            return None
        data_off = lib.offset_of(data_ptr)
        if data_off is None or not data_size:
            return None
        try:
            block = ps2dma.walk(lib.blob, data_off, data_size,
                                path="tra/%s" % m.short_name)
        except (OutOfBounds, BinaryError):
            return None
        if not block.exact:
            # The same test `rcx.py` applies: a walk that does not consume
            # exactly what the DMA tag declares is not a recorded chain, and
            # building a mesh from it would invent geometry.
            return None
        try:
            return ps2mesh.build_mesh(lib.blob, block, e, name=m.short_name)
        except (OutOfBounds, BinaryError):
            # A model whose chain this codec cannot walk is reported by its
            # absence from the scene, never by a crash in the viewer.
            return None


#: `sizeof(GsPS2RenderObjectCar)` — **the same 48-byte record `.rcx` walks.**
#: Solved from the corpus rather than assumed from the DWARF: at stride 48 all
#: **207 of 207** LOD render objects across every traffic model walk a chain
#: that terminates on its own `ret` and consumes exactly the size the record
#: declares. 16, 32, 64 and 80 score 93, 93, 65 and 65 with 114–142 failures,
#: so the answer is not marginal.
TRA_OBJ_SIZE = 48

#: What the record holds. Measured over 137 objects, no exceptions:
#:
#:     +0   u32   0            (140 of 143; three models carry a non-zero word)
#:     +4   u32   render data pointer, base-relative
#:     +8   u32   0
#:     +12  u32   render data size == the chain's own `ret` length, 137/137
#:     +16  f32   1.1 on every object; unmodelled
#:
#: **+12 and the `ret` tag are two independent statements of one length**, and
#: they agree everywhere — which is what makes a walk here checkable rather
#: than trusting. `.rcx` carries the same pair for the same reason.
TRA_OBJ_DATA_PTR = 4
TRA_OBJ_DATA_SIZE = 12


#: What each render group's object index means, and where its placement lives.
#: `"lod"` objects are already in vehicle space and take no transform;
#: `"flying"` objects are in piece-local space and take `mFlyingMatrices[k]`;
#: `"wheel"` is the one shared `mpWheelObject` mesh repeated under
#: `mWheelMatrices[k]`. Keeping this as data rather than as three branches is
#: what stops a fourth group being added later with no placement at all.
KIND_LOD, KIND_FLYING, KIND_WHEEL = "lod", "flying", "wheel"


def _placement(model, kind, index):
    """The transform a render object of this group is drawn with.

    Returns `False` — not `None` — when the group needs a placement and the
    record does not supply one, so a caller can drop the object instead of
    quietly stacking it on the origin. `None` means "no transform needed",
    which is a different and legitimate answer.
    """
    if kind == KIND_LOD:
        return None
    if kind == KIND_FLYING:
        m = model.flying_placement(index)
    else:
        m = model.wheel_placement(index)
    return m if m is not None else False


def held(lib, kind, count, base=0, size=TRA_OBJ_SIZE):
    """The indices of `count` objects of a group, as far as there can be any:
    a record places 3 flying pieces and 6 wheels, and a body is `size` bytes of
    the file from `base` on. A damaged file said 1,700,000,000, and took 79
    seconds to answer that it holds nothing (2026-12-25)."""
    most = {KIND_FLYING: MAX_FLYING, KIND_WHEEL: MAX_WHEELS}.get(
        kind, max(0, len(lib.blob) - base) // size)
    return range(max(0, min(count, most)))


def render_blocks(lib, model, levels=(0,), include_flying=True,
                  include_wheels=False):
    """Every walkable render chain of one traffic model.

    Yields `(kind, level, index, block, transform)`, where `transform` is the
    4x3 placement the object is drawn with and `None` means vehicle space
    already. A record whose pointer does not resolve, whose size is zero, whose
    chain does not terminate exactly, **or whose group needs a placement the
    record does not hold** is skipped and counted by its absence — never
    guessed at, and never a crash in a viewer.

    `levels` selects LOD tiers. The default is tier 0, the tier the game draws
    up close, which is the one an authoring pipeline wants; the others exist
    and are reachable by asking. A flying piece keeps one matrix across all
    three tiers, because the index within the tier is the piece.

    Wheels are off by default: they do not live in this record at all but in
    the single `mpWheelObject` the header shares between every vehicle, and a
    caller asking for "this model's geometry" usually means the model's own.
    """
    if lib.base is None or lib.family != FAMILY_PS2:
        return
    groups = [(KIND_LOD, model.num_lod_objects, model.lod_objects)]
    if include_flying:
        groups.append((KIND_FLYING, model.num_flying_objects,
                       model.flying_objects))
    if include_wheels and model.num_wheels > 0:
        # One pointer, one object, repeated once per wheel: the count is the
        # vehicle's wheel count and the pointer is the header's, at every level.
        groups.append((KIND_WHEEL,
                       [model.num_wheels] * NUM_LOD_LEVELS,
                       [lib.header_pointers[0]] * NUM_LOD_LEVELS))
    for kind, counts, pointers in groups:
        for level in levels:
            if level >= len(pointers) or level >= len(counts):
                continue
            count, pointer = counts[level], pointers[level]
            if not pointer or count <= 0:
                continue
            base = lib.offset_of(pointer)
            if base is None:
                continue
            for k in held(lib, kind, count, base):
                transform = _placement(model, kind, k)
                if transform is False:
                    continue
                # The wheel mesh is one object drawn `count` times, so its
                # record offset does not advance with the index.
                off = base + (0 if kind == KIND_WHEEL else k * TRA_OBJ_SIZE)
                if off + TRA_OBJ_SIZE > len(lib.blob):
                    continue
                try:
                    data_ptr, = struct.unpack_from(
                        lib.endian + "I", lib.blob, off + TRA_OBJ_DATA_PTR)
                    data_size, = struct.unpack_from(
                        lib.endian + "I", lib.blob, off + TRA_OBJ_DATA_SIZE)
                except struct.error:
                    continue
                data_off = lib.offset_of(data_ptr)
                if data_off is None or not data_size:
                    continue
                if data_off + data_size > len(lib.blob):
                    continue
                try:
                    block = ps2dma.walk(lib.blob, data_off, data_size,
                                        path="tra/%s" % model.short_name)
                except (OutOfBounds, BinaryError):
                    continue
                if not (block.terminated and block.consumed == data_size):
                    continue
                yield kind, level, k, block, transform


def paint_state(model, kind, index, mesh_id):
    """`{PAINTED: True}` for a render object that takes the vehicle's color.

    `CTrafficVehicle::SetColour`'s rule: a vehicle whose main surface changes
    color writes it to its first body and to each flying piece whose mesh id
    has bit 0.
    """
    painted = model.changes_colour and (
        (kind == KIND_LOD and index == 0)
        or (kind == KIND_FLYING and mesh_id & 1))
    return {mesh_mod.PAINTED: True} if painted else {}


def model_scene(lib, model, levels=(0,), include_flying=True,
                include_wheels=False):
    """One traffic model as ordinary decoded geometry, correctly placed.

    A `mesh.Scene` built by the same `model.ps2mesh` the vehicle pipeline
    already uses — these records *are* `GsPS2RenderObjectCar`, so this adds no
    second decoder and the result is the shape `rcxwrite`'s callers expect.

    Each instance carries the placement `render_blocks` resolved, so a flying
    piece lands on the bonnet rather than on the origin. The shared wheel mesh
    is added once and *instanced* per wheel, which is both what the engine does
    and what keeps the mesh count honest.

    **Every mesh names its material and every placement says whose it is.**
    The material is the texture the *file* selects — `mpTexture` for a body or
    a flying piece, `mpWheelTexture` for a wheel — so `model.gltf` can bind an
    image to it and the fleet stops arriving in Blender as 223 objects called
    `lod[0]` with a white default material. The identity rides on the **mesh**
    node rather than on a placement of its own (`mesh_extras`), because a
    traffic library has no return path: an empty a modder can grab and move
    would promise a write-back that nothing performs.
    """
    if lib.family == FAMILY_GC:
        return gctraffic.model_scene(lib, model, levels, include_flying,
                                     include_wheels)
    scene = mesh_mod.Scene(name=model.short_name or "traffic")
    shared = {}
    native = lib.family == FAMILY_XBOX
    if native:
        from . import traxbox
    for kind, level, index, block, transform in (
            traxbox.blocks if native else render_blocks)(
            lib, model, levels, include_flying, include_wheels):
        # **The vehicle's name is part of the placement's, and that is what
        # stopped a fleet arriving as `lod[0]` twenty-five times.** It also
        # takes `model.gltf._group_by_role` past `MAX_ROLE_GROUPS` on purpose:
        # 25 vehicles x 3 roles is 75 groups, which is the case that writer's
        # own fallback exists for, and the grouping a modder wants here is the
        # collection tree `blender.scenebuild._traffic_layout` builds from the
        # tags below — a vehicle, not a role shared across the whole fleet.
        role = kind if level == 0 else "%s%d" % (kind, level)
        label = "%s/%s[%d]" % (model.short_name, role, index)
        tag = _placement_identity(lib, model, kind, level, index)
        tag.update(_render_state(lib, model, kind, level, index))
        if tag.get('srcsdk.textured') and 'srcsdk.gs_alpha_1' in tag:
            from ..model import gsstate
            mode=gsstate.transparency(tag['srcsdk.gs_alpha_1'],tag['srcsdk.gs_test_1'])
            if mode=='OPAQUE':
                # The native traffic draw uploads the record's ALPHA lowword
                # plus FIX=128*materialColour.a. These opaque source-color
                # surfaces must not turn the atlas's lighting alpha into holes.
                for name in _mesh_materials(lib,model,kind):scene.material_alpha[name]=('OPAQUE',.5)
        if kind == KIND_WHEEL and KIND_WHEEL in shared:
            scene.place(shared[KIND_WHEEL], transform, label=label,
                        mesh_extras=tag)
            continue
        elif native and tag.get("srcsdk.textured") \
                and tag["srcsdk.material_colour"][3] >= 1.0:
            # The record states no blend word. Its PlayStation 2 twin, equal in
            # color and flag, reduces to the source color [inferred].
            for name in _mesh_materials(lib, model, kind):
                scene.material_alpha[name] = ("OPAQUE", .5)
        try:
            m = (block.mesh(lib.blob, label, _mesh_materials(lib, model, kind))
                 if native else
                 ps2mesh.build_mesh(lib.blob, block, lib.endian, name=label,
                                    materials=_mesh_materials(lib, model,
                                                              kind)))
        except (OutOfBounds, BinaryError):
            continue
        if not m.vertices:
            continue
        if kind == KIND_WHEEL and not native:
            _wheel_atlas_coordinates(lib, model, m)
        idx = scene.add_mesh(m)
        if kind == KIND_WHEEL:
            shared[KIND_WHEEL] = idx
        scene.place(idx, transform, label=label, mesh_extras=tag)
    return scene


def _wheel_atlas_coordinates(lib, model, mesh):
    """Express the game's wheel subtexture sampler in whole-atlas UVs.

    NTSC-U executable 0x2640B0..0x2640FC makes eight TEX0 variants:
    TW/TH=7 (128x128), TBP0 += (wheelID&3)*32 + (256 if ID>=4 else 0),
    retaining TBW and PSM. With the held 512x256 PSMT8 atlas this is exactly
    four columns by two rows of 128px tiles (GS pages are 128x64).
    Drawing the original UVs against the entire atlas repeats wheel faces
    across a tire. Keep the raw raster and map only this scene instance's UVs;
    exporters and viewers therefore consume the same native sampler result.
    Other atlas layouts are deliberately left unclaimed.
    """
    texture = lib.texture_named(wheel_texture_name(lib))
    if (texture is None or (texture.width, texture.height, texture.depth) != (512, 256, 8)
            or not 0 <= model.wheel_id < 8):
        return
    # RwRaster's native TEX0 cache: PSMT8, TBW=8, TW=9, TH=8.
    # Raster dimensions alone do not establish the GS page interpretation.
    if texture.raster_offset + 68 > len(lib.blob):
        return
    tex0, = struct.unpack_from(lib.endian + "Q", lib.blob, texture.raster_offset + 60)
    if ((tex0 >> 14) & 0x3f, (tex0 >> 20) & 0x3f,
            (tex0 >> 26) & 0xf, (tex0 >> 30) & 0xf) != (8, 19, 9, 8):
        return
    col, row = model.wheel_id & 3, model.wheel_id >> 2
    mesh.uvs = [[((u + col) / 4.0, (v + row) / 2.0) for u, v in channel]
                for channel in mesh.uvs]


def _render_state(lib, model, kind, level, index):
    """Read the same GsPS2RenderObjectCar draw state used by race cars.

    Traffic glass also carries UVs, but its GIF PRIM clears TME. Sampling
    those coordinates paints the entire body atlas across the windows.
    Shared wheel records with zero PRIM state neither texturing nor tint.
    """
    if lib.family == FAMILY_XBOX:
        from . import traxbox
        return traxbox.render_state(lib, model, kind, level, index)
    from types import SimpleNamespace
    from .rcx import render_state
    pointer = (lib.header_pointers[0] if kind == KIND_WHEEL else
               model.flying_objects[level] if kind == KIND_FLYING else
               model.lod_objects[level])
    base = lib.offset_of(pointer)
    if base is None:
        return {}
    off = base + (0 if kind == KIND_WHEEL else index * TRA_OBJ_SIZE)
    if off + TRA_OBJ_SIZE > len(lib.blob):
        return {}
    colour = struct.unpack_from(lib.endian + "4f", lib.blob, off + 16)
    prim, = struct.unpack_from(lib.endian + "I", lib.blob, off + 40)
    out=render_state(SimpleNamespace(material_colour=colour,gif_tag=prim,kind=kind))
    if prim and 0<=colour[3]<=1:
        alpha_low,test=struct.unpack_from(lib.endian+'2I',lib.blob,off+32)
        fix=max(0,min(255,int(colour[3]*128)))
        # Held NTSC-U renderer26291c..262950 constructs precisely this ALPHA
        # value then writes it to GS0x42; +36 is sent to TEST0x47.
        out['srcsdk.gs_alpha_1']=alpha_low|(fix<<32)
        out['srcsdk.gs_test_1']=test
    mesh_id,=struct.unpack_from(lib.endian+'H',lib.blob,off+44)
    out.update(paint_state(model,kind,index,mesh_id))
    return out


def wheel_texture_name(lib):
    """The name of the one shared `mpWheelTexture`, or "".

    Read from `lib.textures` by role rather than by name: `wheels` is what
    every corpus file happens to call it and the *role* is what the header
    field states.
    """
    for tex in lib.textures.values():
        if tex.role == "wheel":
            return tex.name
    return ""


def _mesh_materials(lib, model, kind):
    """The texture this render object binds, as `mesh.Mesh.materials`.

    One name or none. **A vehicle's body and its flying pieces sample its own
    skin and a wheel samples the library's**, which is not a convention picked
    to look right: `mpTexture` is per record and `mpWheelTexture` is per file,
    and the wheel geometry is one object at `mpWheelObject` that every vehicle
    draws.

    An empty list where the pointer did not resolve, never a placeholder name:
    a material bound to nothing is the `PRELITWORLD` mistake `codecs.rcx`
    already had to undo, and it reads downstream as a texture this build failed
    to ship.
    """
    name = (wheel_texture_name(lib) if kind == KIND_WHEEL
            else model.texture_name)
    return [name] if name else []


def _placement_identity(lib, model, kind, level, index):
    """What this drawn object *is*, as glTF `extras`.

    Descriptive only, and deliberately not `srcsdk.group` / `srcsdk.index` --
    those two keys are the writable-placement contract `blender.sceneread`
    reads back, and a `.TRA` bundle has no importer. Tagging with them would
    offer an edit nothing applies, which is the *enabled implies appliable*
    rule one layer down.

    `vehicle_class` is `EB2VehicleType`'s own leading token; `object_role` is
    this codec's own `KIND_*`. Both are read, neither is invented, and
    `blender.scenebuild` builds the outliner from them rather than from a name.
    """
    return {
        "srcsdk.asset_kind": "traffic-library",
        "srcsdk.model": model.short_name,
        "srcsdk.model_index": model.index,
        "srcsdk.vehicle_class": model.vehicle_class,
        "srcsdk.object_role": kind,
        "srcsdk.object_slot": index,
        "srcsdk.lod_level": level,
        "srcsdk.texture": (wheel_texture_name(lib) if kind == KIND_WHEEL
                           else model.texture_name),
    }


#: Where a Generation 0 slot's declared `{sup, inf}` box lives.
#:
#: **Predicted before it was checked.** A search for each decoded model's own
#: extents found boxes at 364, 412, 436, 460, 580, ...; the deltas are 24 and
#: the slots they belong to are 4, 6, 7, 8, 13, so the rule
#: `364 + 24 * (slot - 4)` was written down and *then* measured: it holds for
#: **114 of 126** decoded models across seven PS2 files at 0.01 m, against a
#: slot+1 control of 7 of 126 — and those 7 are the slot 13 / slot 14 pair,
#: which are genuinely the same vehicle geometry rather than a failure of the
#: measure. Twelve of the twelve misses are the 2001-09-12 prototype, whose
#: geometry differs from every later build.
#:
#: The rule stands and its slots were one too high (see `GEN0_OFF_SHADOW`): the
#: array follows the header at once, one box per vehicle id, tanker included.
GEN0_BBOX_BASE = GEN0_SIZEOF_HEADER
GEN0_BBOX_STRIDE = 24            # {RwV3d sup; RwV3d inf}


def gen0_bbox_offset(slot):
    """File offset of slot `slot`'s declared box, or None if it has none."""
    if not 0 <= slot < GEN0_NUM_MODELS:
        return None
    return GEN0_BBOX_BASE + GEN0_BBOX_STRIDE * slot


def gen0_owned_extent(lib):
    """How many leading bytes a Generation 0 writer owns.

    The header plus the whole bounding-box array. Everything past it is
    RenderWare — clumps, atomics, geometries, instanced DMA — which this SDK
    reads and does not encode, so a writer that touched it would be authoring
    what its decoder cannot restore.
    """
    last = gen0_bbox_offset(GEN0_NUM_MODELS - 1)
    return (last + GEN0_BBOX_STRIDE) if last else GEN0_SIZEOF_HEADER


def gen0_model_scene(lib, model):
    """One Generation 0 vehicle, its wheels on and its materials named."""
    return b1traffic.model_scene(lib, model)


def derived_bbox(lib, model):
    """`mBBox` recomputed from the geometry, or `None` if nothing decodes.

    Returns `(sup, inf)`. The union is over the LOD-0 body objects, and over
    the *transformed* flying pieces as well once the file declares revision
    0x0008 — which is the whole content of that revision bump. Wheels are
    excluded, and the corpus agrees: a wheel hangs below `mBBox.inf.y` on
    every vehicle.

    This is the codec's own oracle. It is what makes a placement error visible
    without a screenshot: with the flying pieces left in local space the
    reconstruction matches 90 of 300 corpus models, and with them placed it
    matches 288 of 300.
    """
    include_flying = lib.revision >= REV_BBOX_INCLUDES_FLYING
    lo = [float("inf")] * 3
    hi = [float("-inf")] * 3
    seen = False
    for kind, _level, _index, block, transform in render_blocks(
            lib, model, levels=(0,), include_flying=include_flying):
        try:
            m = ps2mesh.build_mesh(lib.blob, block, lib.endian, name="bbox")
        except (OutOfBounds, BinaryError):
            continue
        for v in m.vertices:
            w = mesh_mod.transform_point(transform, v) if transform else v
            seen = True
            for i in range(3):
                lo[i] = min(lo[i], w[i])
                hi[i] = max(hi[i], w[i])
    return (tuple(hi), tuple(lo)) if seen else None


def model_named(lib, needle):
    """The first model whose name contains `needle`, case-insensitively.

    Traffic models name themselves from the engine's own `EB2Vehicle` enum, so
    a caller asks for `"BUS_STANDARD"` rather than an index that moves.
    """
    want = (needle or "").upper()
    for m in lib.models:
        if want in (m.name or "").upper():
            return m
    return None
