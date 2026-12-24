"""srcsdk.codecs.rcx — Burnout 2 car models (`.rcx`).

A `.rcx` file is not a designed wire format. It is a **memory image of
`RaceCarStreamStructure`**, written straight out and loaded straight back in.
`CRaceCar::FixupRCXFile` (Aug 5 prototype, `0x00238FD0`, `CRaceCar.cpp`) walks
the loaded image and converts its stored pointer fields from file-relative
offsets to absolute addresses by adding the load address — `field += base`,
with zero meaning "absent". Everything this codec knows about the header comes
from the DWARF type, not from pattern-matching bytes:

    RaceCarStreamStructure   6224 bytes   b2_dwarf.sqlite
      +0    mxVersionNumber        0xB2CA____ : 'B2CA' + a platform version
      +8    munDataSize            == the file size, on all 66 corpus files
      +12   mrObjectRadius
      +40   mnNumMainObjects       +44 flying  +48 wheels  +52 shadow wheels
      +56   mpMainObjects          -> GsPS2RenderObjectCar[mnNumMainObjects]
      +124  mpWheelObject   +128 main shadow  +132 wheel shadow
      +136  mpTexture              -> RwTexture
      +3248 mBBox                  SRCBBox
      +3284 mnNumVerticesInCar
      +3288 mpUniqueRevCounter

Each `GsPS2RenderObjectCar` (48 B) carries a pipeline id, a pointer to a
recorded PS2 DMA chain (`mpRenderData`), that chain's length
(`munNiceUsefulNumber`), a material color and a mesh-id bitmask. The geometry
itself is inside the chain — see `bin.ps2dma`.

**The validation oracle is inside the file**, twice over. `mnNumVerticesInCar`
equals the body objects' position unpacks minus two per batch continuation,
because each strip is split into batches and each batch after the first repeats
the previous two; and the wheel object's own `munNiceUsefulNumber` equals the
wheel's vertex count under the same rule. Both hold **exactly on all 22 PS2
cars**, which is what promotes the position array from "floats in a plausible
range" to `[OBS]`.

Wheels and shadows unpack V4-32 positions rather than V3-32 and are otherwise
identical — same address-0 destination, same `ITOP`/`MSCNT` batches, same
two-vertex overlap. Array roles therefore come from `model.ps2mesh`, which keys
on the VU1 destination address; that is what made these two objects decodable
after they had been recorded as an unmodelled pipeline.

**A car has no prelit color.** The five arrays a body object unpacks are named
by `_RaceCarInstanceCode` (gamesource/Render/PS2CarRenderer/PS2CarRenderer.cpp)
as `pXYZ`, `pUV`, `pNormal`, `pXYZ2ADC` and `pNormal2` — two morph targets with
a normal each. The per-vertex V4-8 array at VU address 11 is `pXYZ2ADC`: three
signed bytes of the second morph target's position and then the **ADC** kick
flag. Reading it as RGBA, which is what its format suggests and what this codec
used to do, threw the flag away and drew a triangle across the car at every
strip restart. See `model.ps2mesh`.

**Placement.** A car does not ship four wheels. It ships *one* wheel mesh and a
table of matrices saying where to draw it, and the structure forces that
reading before any byte is looked at: `mpWheelObject` is a single
`GsPS2RenderObjectCar *` while `mnNumWheels` is 4, and the DWARF gives

    +3328 mMainMatrix       RwMatrixTag        the car's own placement
    +3392 mWheelMatrices    RwMatrixTag[6]     384 bytes / 64
    +3776 mFlyingMatrices   RwMatrixTag[8]     512 bytes / 64
    +4288 mWheelMatrixCache RwMatrixTag[6]     the runtime copy
    +4672 mFlyingMatrixCache RwMatrixTag[8]

The data confirms it: the wheel mesh is centered on the origin and the four
matrices hold a wheelbase — `(+-0.80, 0, 1.86)` front and `(+-0.80, 0, -1.27)`
rear on `CLASSIC`. The opposite-side matrices negate `right`, which looks like
a mirror and is not one: they negate `at` as well, so they are 180-degree
rotations about Y and the determinant stays positive. **No car placement in the
game reverses handedness** — 263 of 263 checked. Worth stating because the
wrong reading is the obvious one and would flip the winding of half of every
car.

Two fields nobody involved in geometry reads agree about the scale.
`mrWheelRadii` at +16 is the physics radius per wheel, and where a car states
different front and rear radii the matrix scale explains the difference
exactly: `HOTROD` 0.5555/0.3937 = 1.4110 against 1.5240/1.0800 = 1.4111, and
`SUPER` 1.1300 both ways.

`mMainMatrix` is all zeros in every shipped file — it is where the engine
writes the car's world placement at runtime — so it is read, reported, and
deliberately **not** applied. Flying objects are grouped in eight slots; slot
`s` holds `mnNumFlyingRenderObjects[s]` render objects and is placed by
`mFlyingMatrices[s]`, not per object.

Editing: the model keeps every byte range it decoded and the raw image, so
`build()` is re-encoding what is already held rather than reconstruction. It
was refused until a corpus round trip proved it (2026-08-10, 404 of 404 PS2
files; `codecs.rcxwrite`). Reshaped Blender meshes go back through
`tools.rcxreturn` (RC21), for PS2 layout 0x000B at fixed topology.
"""
import collections
import math
import os
import struct

from .base import Codec, register
from ..bin import ps2dma
from ..bin.binio import BinaryError, OutOfBounds
from ..core import outline as outline_mod
from ..core import preview, provenance
from ..core import spans as spans_mod
from ..core.outline import OutlineNode
from ..model import mesh as mesh_mod
from ..model.mesh import MATERIAL_COLOUR, PAINTED, TEXTURED
from ..model import ps2mesh
from ..model import appearance as appearance_mod
from ..model import gcmesh
from ..model import xboxmesh
from ..model import carshadow
from ..validate.framework import Checker
from ..core.counts import counted

MAGIC16 = 0xB2CA                # 'B2CA' — the high half of mxVersionNumber
HEADER_SIZE = 6224              # sizeof(RaceCarStreamStructure)
OBJ_SIZE = 48                   # sizeof(GsPS2RenderObjectCar)
BASE_OBJ_SIZE = 16              # sizeof(GsPS2RenderObject) — PS2 only
#: Record size per object role. `mpMainShadowObject` and `mpWheelShadowObject`
#: are declared `GsPS2RenderObject *` in the Aug 5 DWARF, so a shadow record is
#: the 16-byte base and has no material, mesh id or texture index at all.
RECORD_SIZE = {"main": OBJ_SIZE, "wheel": OBJ_SIZE, "flying": OBJ_SIZE,
               "shadow": BASE_OBJ_SIZE}
MAX_BATCH = 64                  # vertices per VU1 batch
STRIP_OVERLAP = 2               # vertices repeated when a strip continues

# Field offsets, named from the DWARF rather than discovered.
OFF_VERSION = 0
OFF_LOADED_STATE = 4
OFF_DATA_SIZE = 8
OFF_OBJECT_RADIUS = 12
OFF_WHEEL_RADII = 16
OFF_NUM_MAIN = 40
OFF_NUM_FLYING = 44
OFF_NUM_WHEELS = 48
OFF_NUM_SHADOW_WHEELS = 52
OFF_MAIN_OBJECTS = 56
OFF_NUM_FLYING_RENDER = 60      # int[8]
OFF_FLYING_OBJECTS = 92         # ptr[8]
OFF_WHEEL_OBJECT = 124
OFF_MAIN_SHADOW = 128
OFF_WHEEL_SHADOW = 132
OFF_TEXTURE = 136
OFF_GLASS_OPACITY = 140
OFF_TAGS = 144
#: `maTags` is 3,072 bytes and the fifteen `RaceCarPointOffset` records that
#: index it begin immediately after. The stride is 48 — derived, not chosen:
#: the only capacity at which every used slot's second vector is unit length
#: (48 → 25/25, against 9/25 at 32 and 7/25 at 64 on `CLASSIC`).
OFF_TAGS_CLASSES = 3216
TAG_STRIDE = 48
TAG_CAPACITY = 64                       # (OFF_TAGS_CLASSES - OFF_TAGS) / 48
TAG_CLASS_COUNT = 15                    # the engine's fixed tag vocabulary
TAG_CLASS_BYTES = TAG_CLASS_COUNT * 2   # RaceCarPointOffset is {s8, s8}
OFF_BBOX = 3248
BBOX_SIZE = 32                          # sizeof(SRCBBox)
OFF_BOUNDING_HULL_FLAG = 3280
OFF_NUM_VERTICES = 3284
OFF_UNIQUE_REV_COUNTER = 3288
OFF_BSM_TREES = 3292
BSM_TREES_BYTES = 12                    # mapBSMTrees: three pointers
OFF_FLYING_MATRIX_CACHE = 4672
OFF_FLYING_BBOXES = 5184
OFF_BOUNDING_HULL = 5440
BOUNDING_HULL_SIZE = 784                # sizeof(BoundingHull)
TEXTURE_RECORD_SIZE = 88                # sizeof(RwTexture)
RASTER_RECORD_SIZE = 52                 # sizeof(RwRaster)
# Where `mBBox` can start. PS2 and GameCube use the first; Xbox uses the second
# and carries the three fields after the box along with it. `_bbox` decides by
# reading, so this is a list of candidates and not a platform table — see the
# oracles documented there. The order is the corpus's frequency order (44 files
# to 22), which only affects which is tested first.
BBOX_OFFSETS = (3248, 3264)
# A car is meters-scaled: no corner is a denormal and none is kilometers out.
BBOX_MIN_MAGNITUDE = 1e-4
BBOX_MAX_MAGNITUDE = 50.0
# How big to draw a placement marker for an object with no recovered extent, as
# a fraction of mrObjectRadius. Presentation only: the position is data, the
# size is not, and `extents` says so on every marker it emits.
MARKER_FRACTION = 0.08
OFF_MAIN_MATRIX = 3328          # RwMatrixTag  -- runtime, zero in every file
OFF_WHEEL_MATRICES = 3392       # RwMatrixTag[6]
OFF_FLYING_MATRICES = 3776      # RwMatrixTag[8]
OFF_WHEEL_MATRIX_CACHE = 4288   # RwMatrixTag[6]
MATRIX_SIZE = 64                # sizeof(RwMatrixTag)
MAX_WHEEL_MATRICES = 6          # (mFlyingMatrices - mWheelMatrices) / 64
MAX_FLYING_SLOTS = 8
# Flying render objects are numbered slot*100 + n so one flat object list can
# still say which slot — and therefore which matrix — each belongs to.
FLYING_INDEX_STRIDE = 100
WHEEL_SHADOW_INDEX = 1          # shadow[0] is the body's, shadow[1] the wheel's

PIPELINES = {
    0: "PRELITWORLD", 1: "PRELITWORLD_BFC", 2: "PRELITWORLD_SPECULAR",
    3: "PRELITWORLD_BFC_SPECULAR", 4: "PRELITWORLD_WATER",
    5: "PRELITWORLD_GLASS", 6: "PRELITWORLD_BFC_GLASS", 7: "PRELITINSTANCES",
}

CLAIMS = (
    provenance.Claim(
        "rcx.header",
        "A .rcx file is a memory image of RaceCarStreamStructure: field names, "
        "offsets and types are read from the Aug 5 DWARF, not inferred.",
        provenance.OBS, ("PS2 Aug5 Prototype",),
        "b2_dwarf.sqlite type RaceCarStreamStructure (6224 B); "
        "CRaceCar::FixupRCXFile @0x00238FD0 relocates mpTexture(+136), "
        "mpUniqueRevCounter(+3288), mpMainObjects(+56) and mpWheelObject(+124).",
        "python -m srcsdk.tools.rcxdump --claims",
        witnesses=(provenance.BURNOUT, provenance.REVERSED)),
    provenance.Claim(
        "rcx.datasize",
        "munDataSize (+8) is the file's own length.",
        provenance.OBS, ("PS2 Retail", "Xbox Retail", "GC Retail"),
        "Holds on all 66 .rcx files across three platforms.",
        "python -m srcsdk.tools.rcxdump --corpus",
        witnesses=(provenance.BURNOUT, provenance.REVERSED)),
    provenance.Claim(
        "rcx.pointers",
        "Pointer fields hold file-relative offsets; zero means absent. They are "
        "relocated in place at load by adding the image base.",
        provenance.OBS, ("PS2 Aug5 Prototype",),
        "FixupRCXFile: each field is guarded by beq $v0,$zero then rewritten "
        "as field += base (addu $v0,$v0,$s0).",
        "python -m srcsdk.tools.rcxdump --claims",
        witnesses=(provenance.BURNOUT, provenance.REVERSED)),
    provenance.Claim(
        "rcx.renderdata",
        "mpRenderData points at a recorded PS2 DMA chain; "
        "munNiceUsefulNumber is its length in bytes.",
        provenance.OBS, ("PS2 Retail",),
        "The first tag's QWC x 16 + 16 equals munNiceUsefulNumber, and the VIF "
        "walk consumes each block exactly.",
        "python -m srcsdk.tools.rcxdump --corpus",
        witnesses=(provenance.BURNOUT, provenance.REVERSED)),
    provenance.Claim(
        "rcx.positions",
        "V3-32 UNPACK arrays are vertex positions, one per vertex, paired with "
        "a V2-16 array of the same length.",
        provenance.OBS, ("PS2 Retail",),
        "sum(V3-32) - 2*(batches - objects) == mnNumVerticesInCar exactly on "
        "all 22 PS2 cars; V2-16 count equals V3-32 count in every object.",
        "python -m srcsdk.tools.rcxdump --corpus",
        witnesses=(provenance.BURNOUT, provenance.REVERSED)),
    provenance.Claim(
        "rcx.strips",
        "A render object is ONE triangle strip, split into batches of at most "
        "64 vertices; a continuation batch repeats the previous two and the "
        "strip runs through them, so the two triangles spanning the seam are "
        "drawn.",
        provenance.OBS, ("PS2 Retail", "PS2 Aug5 Prototype"),
        "_RaceCarInstanceCode (PS2CarRenderer.cpp) indexes one index list at "
        "batch*(batchSize-2) -- the same arithmetic _PW2InstanceCode uses at "
        "batch*78 for 80-vertex batches -- so the repeat is a step backward "
        "into a continuing strip, not a restart. The -2 per continuation is "
        "also what makes the vertex-count identity hold on 22/22 cars.",
        "python -m srcsdk.tools.rcxdump --corpus",
        witnesses=(provenance.BURNOUT, provenance.REVERSED)),
    provenance.Claim(
        "rcx.morphadc",
        "The per-vertex V4-8 array at VU address 11 is pXYZ2ADC: three "
        "signed bytes of the second morph target's position, then the ADC "
        "kick-suppression flag. It is NOT prelit color -- a car has none.",
        provenance.OBS, ("PS2 Retail", "PS2 Aug5 Prototype"),
        "_RaceCarInstanceCode names the destination pXYZ2ADC (signed_char *) "
        "alongside pXYZ, pUV, pNormal, pNormal2 and pADC, and at 0x001E172C "
        "stores three clamped bytes then `sb 1, 3(dst)` guarded by pADC[i]. "
        "The byte takes only 0 and 1 in all 22 PS2 cars. Retracts rcx.colours, "
        "which read the array as RGBA on nothing more than its format: "
        "honouring the flag drops spanning triangles from 1,577 to 14.",
        "python -m srcsdk.tools.geomcheck --corpus --ext .rcx",
        witnesses=(provenance.BURNOUT, provenance.REVERSED)),
    provenance.Claim(
        "rcx.wheelcount",
        "For the wheel object munNiceUsefulNumber is the wheel's unique vertex "
        "count, not the block length; the DMA tag's own QWC is the length.",
        provenance.OBS, ("PS2 Retail",),
        "COUPE: 8 batches of 76/66 V4-32 positions = 598, minus 2 per "
        "continuation = 584 = munNiceUsefulNumber. The identity holds on all "
        "22 PS2 cars, and it is the test _attach_block applies before "
        "accepting a wheel decode.",
        "python -m srcsdk.tools.rcxdump --corpus",
        witnesses=(provenance.BURNOUT, provenance.REVERSED)),
    provenance.Claim(
        "rcx.shadow",
        "Shadow objects are ordinary triangle strips whose positions are V4-32 "
        "rather than V3-32; there are no texture coordinates or colors.",
        provenance.OBS, ("PS2 Retail",),
        "Position arrays go to VU1 address 0 like every other pipeline, "
        "ITOP declares each batch, and consecutive batches share their two "
        "boundary vertices exactly -- the same strip rule as the body.",
        "python -m srcsdk.tools.rcxdump --corpus",
        witnesses=(provenance.BURNOUT, provenance.REVERSED)),
    provenance.Claim(
        "rcx.placement",
        "A car ships one wheel mesh and one wheel-shadow mesh and draws each "
        "mnNumWheels times through mWheelMatrices; a flying object is placed "
        "by its slot's mFlyingMatrices entry; main objects and the body "
        "shadow are already in car space. mMainMatrix is runtime state and is "
        "never applied.",
        provenance.OBS, ("PS2 Retail", "PS2 Aug5 Prototype"),
        "The structure forces it before any byte is read: mpWheelObject is a "
        "single GsPS2RenderObjectCar * while mnNumWheels is 4, and the DWARF "
        "sizes mWheelMatrices at 384 bytes = 6 RwMatrixTag and mFlyingMatrices "
        "at 512 = 8. Two fields confirm it that no geometry code reads: "
        "mBBox equals the AABB of the placed main+flying objects exactly on "
        "all 44 retail PS2 cars (0.33 average error if they are left at the "
        "origin), and where mrWheelRadii differ front-to-rear their ratio "
        "equals the wheel matrices' scale ratio (HOTROD 1.4110 vs 1.4111). "
        "mMainMatrix is all zeros in every shipped file.",
        "python -m srcsdk.tools.rcxdump --corpus",
        witnesses=(provenance.BURNOUT, provenance.REVERSED)),
    provenance.Claim(
        "rcx.bboxsubject",
        "What mBBox measures changed during development: below revision 0x000B "
        "it is the AABB of the placed MAIN objects alone; from 0x000B it also "
        "covers the flying objects. The placement rule itself did not change.",
        provenance.OBS, ("PS2 Retail", "PS2 Aug5 Prototype",
                         "PS2 Jul27 Prototype"),
        "Asking which subset of a file's own placed geometry reproduces its own "
        "declared mBBox: main-only matches 22/22 at 0x0009 and 26/26 at 0x000A "
        "and 0/44 at 0x000B; main+flying matches 0/22, 0/26 and 44/44. Every "
        "match is exact to 0.00000, so this is a change of subject and not a "
        "tolerance. mFlyingMatrices is present and non-identity at every "
        "revision (175 non-null over the 22 Jul 27 cars, 350 over the 44 "
        "retail ones), so the parts are placed identically throughout and only "
        "the measurement differs.",
        "python -m srcsdk.tools.rcxdump --corpus",
        witnesses=(provenance.BURNOUT, provenance.REVERSED)),
    provenance.Claim(
        "rcx.handedness",
        "Opposite-side wheels are 180-degree rotations about Y, not mirrored "
        "copies: no Burnout 2 car placement reverses handedness.",
        provenance.OBS, ("PS2 Retail",),
        "mWheelMatrices[0] negates both right and at where [1] negates "
        "neither, which is a rotation and leaves the determinant positive. "
        "All 263 wheel and flying placements across the 22 PS2 cars have "
        "positive determinant (values 0.847 .. 3.54, the spread being "
        "authored scale). Recorded because the opposite reading -- right.x "
        "= -1 therefore mirrored -- is the obvious wrong one, and would "
        "invert the winding of half of every car.",
        "python -m srcsdk.tools.rcxdump --corpus",
        witnesses=(provenance.BURNOUT, provenance.REVERSED)),
    provenance.Claim(
        "rcx.platform",
        "Only the PS2 layout is modeled. Xbox and GameCube .rcx share the "
        "first fields but diverge later.",
        provenance.OBS, ("PS2 Retail", "Xbox Retail", "GC Retail"),
        "Version is 0xB2CA000B (PS2), 0xB2CA2003 (GC), 0xB2CA2001 (Xbox); "
        "object counts and radius agree across all three, but "
        "mnNumVerticesInCar at +3284 is only valid on PS2 and GC, and every "
        "Xbox file is padded to exactly 1,073,152 bytes.",
        "python -m srcsdk.tools.rcxdump --corpus",
        witnesses=(provenance.BURNOUT, provenance.REVERSED)),
)


# ---- layout, selected by the revision the FILE declares ---------------------
#
# `mxVersionNumber`'s low half is a layout revision, and the codec used to mask
# it off. Measured over every Burnout 2 build in the corpus, 132 files:
#
#     PS2 proto 07–27 0x0009 · proto 08–05 + demo 0x000A · retail 0x000B
#     Xbox proto 2003-03-28 and retail   0x2001
#     GameCube retail                    0x2003
#
# It is stable within a generation across a year of development, so it keys the
# *layout* rather than the build — which is why this branches on the revision
# and never on `ctx.platform`. Trusting the caller's platform guess is how a
# GameCube dump silently parses as garbage, the same reason `_endian_of` reads
# the byte order out of the file.
FAMILY_PS2 = "ps2"
FAMILY_XBOX = "xbox"
FAMILY_GC = "gc"


def revision_family(version):
    """Which layout generation this file declares. `None` when unrecognised."""
    rev = version & 0xFFFF
    if rev < 0x1000:
        return FAMILY_PS2
    if rev == 0x2001:
        return FAMILY_XBOX
    if rev == 0x2003:
        return FAMILY_GC
    return None


#: **The Xbox revision's header is 16 bytes longer ahead of `mrGlassOpacity`,
#: so everything from that member to `mapBSMTrees` sits 16 bytes later.**
#:
#: Until 2026-11-12 only the `mBBox` group followed the move (it is found by
#: search), while `mrGlassOpacity`, `maTags`, and the fifteen class records
#: were read at the PS2 offsets. On an Xbox file that read the tag array 16
#: bytes early and the class records as the last 16 bytes of the tag array
#: plus the first 14 of the real table, which is why `CLASSIC` showed 6
#: classes under the wrong names on Xbox against 11 on PS2 and GameCube
#: (T184). Measured over every held Xbox car (132 files: `.rcx` and `.rcf`
#: of two retail builds and the 2003-03-28 prototype; observed):
#:
#:     at the PS2 offsets          0 of 132 class tables tile `[0, n)`, and
#:                                 0 of 132 have unit directions on every
#:                                 used slot
#:     16 bytes later            132 of 132 tile, 132 of 132 unit directions,
#:                               132 of 132 class tables equal the PS2 retail
#:                               car of the same name, and 132 of 132 tag
#:                               positions and directions equal it to 1e-3
#:
#: `mBBox` is found at +3264 instead of +3248 on the same 132 of 132, so the
#: two shifts are one. The glass opacity at +156 equals the PS2 car's at +140
#: on 129 of 132 (the other three hold 1.0 against 0.5). **What the 16 bytes
#: are is not established**: the Xbox header holds a non-zero word at +136,
#: `mpTexture` at +140 (where the texture probe already finds it), and three
#: words at +144..+155 that are zero on 78 files and not on 54; no Xbox debug
#: record names them. GameCube does not shift (88 of 88 at the PS2 offsets).
XBOX_HEADER_SHIFT = 16
#: What those 16 bytes are: `mpTexture` became a count (+136) and four
#: `RwTexture` pointers (+140..+152). **Decoded 2026-12-23**: the count is 1 or
#: 4 on every held Xbox car, exactly that many pointers are non-zero, and each
#: names a texture (`cscomp`, `compcs2`, `compcs3`, `compcs4`). The seven
#: Custom Series cars, the stock car and the super car hold four, and the
#: executable gives those nine cars a second count of 4 beside their one
#: paint color, so these are liveries a player picks from.
XBOX_SKIN_SLOTS = 4


def header_shift(version):
    """How far `mrGlassOpacity`..`mapBSMTrees` sit past their PS2 offsets."""
    return XBOX_HEADER_SHIFT if revision_family(version) == FAMILY_XBOX else 0


#: The first PS2 revision whose `mBBox` covers the flying objects as well as the
#: main ones. Below it the exporter measured the main body alone.
#:
#: **Measured, not chosen, and exact on both sides of the boundary** — this is
#: not a tolerance that was widened until prototypes passed. Taking each file's
#: declared `mBBox` and asking which subset of its own placed geometry
#: reproduces it:
#:
#:     revision   main only     main+flying
#:     0x0009      22 / 22   *      0 / 22
#:     0x000A      26 / 26   *      0 / 26
#:     0x000B       0 / 44        44 / 44   *
#:
#: Every starred cell agrees to 0.00000 — not "within tolerance", identical.
#: A decoder defect cannot produce an exact answer to the wrong question on 48
#: files and an exact answer to the right one on 44, so what changed is what
#: Criterion's exporter measured, some time between 2002-08-05 and release.
#:
#: The prototypes' flying matrices are present and non-identity in the same
#: proportion as retail's (175 non-null over 22 files, against 350 over 44), so
#: the parts are placed the same way in every revision. Only the box differs.
REV_FLYING_IN_BBOX = 0x000B


def bbox_subject(version):
    """Which render objects `mBBox` is the AABB of, for this declared revision.

    Selected by the revision the *file* states, like every other layout choice
    in this codec — never by `ctx.platform` and never by which build directory
    the bytes were found in.
    """
    if revision_family(version) == FAMILY_PS2 \
            and (version & 0xFFFF) < REV_FLYING_IN_BBOX:
        return ("main",)
    return CarModel.BODY_KINDS


class _IndexedBlock(object):
    """Xbox render data: a vertex buffer and a separate u16 index buffer.

    The counterpart of a walked PS2 DMA block, and a distinct type on purpose --
    `isinstance` is what lets one `RenderObject` serve both representations
    without either path guessing which it holds.
    """

    __slots__ = ("vertex_offset", "index_offset", "index_count", "stride",
                 "vertex_count")

    def __init__(self, vertex_offset, index_offset, index_count, stride,
                 vertex_count):
        self.vertex_offset = vertex_offset
        self.index_offset = index_offset
        self.index_count = index_count
        self.stride = stride
        self.vertex_count = vertex_count

    def summary(self):
        """One line for the structure tree. The counterpart of
        `ps2dma.VifBlock.summary`, naming what this representation actually has
        instead of the DMA vocabulary it does not."""
        return ("%d vertices x %dB + %d indices (u16)"
                % (self.vertex_count, self.stride, self.index_count))

    @property
    def size(self):
        """Bytes this block occupies: both buffers.

        Used by the coverage accounting, which asks how much of the file the
        codec interpreted. Counting only the vertex buffer would understate it
        and quietly inflate the "unmodelled" figure.
        """
        return self.vertex_count * self.stride + self.index_count * 2

    @property
    def span(self):
        """The **contiguous** byte range this block occupies: the vertices.

        Deliberately not `(offset, size)` over both buffers. Measured on 279
        indexed blocks across twelve Xbox cars, the index buffer follows the
        vertex buffer immediately **0 times** — so a hull from the first start
        to the last end would claim bytes belonging to something else, which is
        precisely what `core.spans` refuses overlaps to catch.

        A consumer that wants both asks `vertex_offset`/`index_offset`; a
        consumer that wants one range to highlight gets the geometry.
        """
        return (self.vertex_offset, self.vertex_count * self.stride)

    @property
    def exact(self):
        """Always True, and it is not a stub.

        On a DMA block `exact` means the VIF walk consumed the declared bytes;
        an indexed block has no walk to desynchronize. Its equivalent invariant
        is enforced *before* construction — `_attach_indexed` refuses to build
        one unless its complete buffers and a known vertex schema validate.
        The body-volume oracle or exact-allocation plus dual-normal oracle
        establishes 40-byte car elements; silhouettes have a separate raw
        12-byte position-only schema. So an
        `_IndexedBlock` that exists has already passed its check, and reporting
        otherwise would be inventing a failure mode this representation does not
        have.
        """
        return True

    def __repr__(self):
        return ("IndexedBlock(v=+%d x%d @%dB, i=+%d x%d)"
                % (self.vertex_offset, self.vertex_count, self.stride,
                   self.index_offset, self.index_count))


class _DisplayList(object):
    """GameCube render data: a GX display list over shared attribute arrays.

    The third block type, and the reason `RenderObject.block` is examined by
    `isinstance` rather than by a flag: three consoles serialize one concept
    three ways, and each block type knows how to describe itself.
    """

    __slots__ = ("offset", "size", "vertex_count", "arrays", "widths",
                 "scales")

    def __init__(self, offset, size, vertex_count, arrays,
                 widths=gcmesh.INDEX_WIDTHS,
                 scales=(gcmesh.POSITION_SCALE, gcmesh.TEXCOORD_SCALE)):
        self.widths = widths
        self.scales = scales
        self.offset = offset
        self.size = size
        self.vertex_count = vertex_count
        #: `{gcmesh.SLOT_*: (offset, count)}` — position, normal, texcoord.
        self.arrays = dict(arrays)

    @property
    def position_count(self):
        return self.arrays.get(gcmesh.SLOT_POSITION, (0, 0))[1]

    @property
    def exact(self):
        """True by construction: `_attach_display_list` refuses to build one
        unless the list consumed its declared size exactly."""
        return True

    def summary(self):
        names = {gcmesh.SLOT_POSITION: "position",
                 gcmesh.SLOT_NORMAL: "normal",
                 gcmesh.SLOT_TEXCOORD: "texcoord"}
        arrays = ", ".join("%s x%d" % (names[s], self.arrays[s][1])
                           for s in sorted(self.arrays))
        return ("GX display list, %d bytes, %d vertices over %s"
                % (self.size, self.vertex_count, arrays))

    def __repr__(self):
        return "DisplayList(+%d %dB, %d verts)" % (self.offset, self.size,
                                                   self.vertex_count)


class _Layout(object):
    """How one revision family stores a render object."""

    def __init__(self, family, obj_size, colour_offset):
        self.family = family
        self.obj_size = obj_size
        self.colour_offset = colour_offset

    def record_size(self, kind):
        """Platform-specific records: PS2 DWARF does not declare Xbox/GX types."""
        if kind == "shadow":
            return BASE_OBJ_SIZE if self.family == FAMILY_PS2 else 20
        if kind == "wheel" and self.family == FAMILY_XBOX:
            return 20
        return self.obj_size

    def prepare(self, blob, endian, table_offset):
        """Read anything the *table* states before its records.

        Returns `(records_offset, context)`. `context` is handed back to every
        `read_record` of that table — **not** stored on the car, because a car
        has several tables and each states its own arrays; putting it on the car
        meant the last table read silently overwrote the others.
        """
        return table_offset, None

    def read_record(self, blob, endian, kind, index, rec, size_of, ctx=None):
        raise NotImplementedError


class _Ps2Layout(_Layout):
    """48 bytes: one DMA-chain pointer and its length."""

    def read_record(self, blob, endian, kind, index, rec, size_of, ctx=None):
        pipe, data, nice, size = struct.unpack_from(endian + "IIII", blob, rec)
        if size_of >= self.obj_size:
            colour = struct.unpack_from(endian + "4f", blob,
                                        rec + self.colour_offset)
            a1, t1, gif = struct.unpack_from(endian + "III", blob, rec + 32)
            mid, tix = struct.unpack_from(endian + "HH", blob, rec + 44)
        else:
            colour, a1, t1, gif, mid, tix = (None,) * 6
        return RenderObject(kind, index, rec,
                            (pipe, data, nice, size, colour, a1, t1, gif,
                             mid, tix), blob[rec:rec + size_of])


class _XboxLayout(_Layout):
    """52 bytes: a vertex buffer, a u16 index buffer, and the index count.

    Established by cross-platform agreement — the material color is authored
    content, so it must be identical on both platforms, and `+20` is the only
    offset in the 52-byte record where all of a car's objects match PS2's `+16`
    exactly. That holds on 20 of the 22 cars; the two that differ (`GANGSTA` has
    two extra objects, `HOTROD`'s shadow object changed) differ in **content**,
    which is a third independent confirmation that the Xbox models were
    modified rather than a failure of this layout.

    `data_size` is set to the index count so the object reports a non-zero
    payload, and `size_field_is_length` is cleared: on Xbox that field is a
    count of indices, not a length in bytes, and letting it read as a length is
    exactly the mistake that made the PS2 reading produce nonsense here.
    """

    def read_record(self, blob, endian, kind, index, rec, size_of, ctx=None):
        tag, vbuf, zero, ibuf = struct.unpack_from(endian + "IIII", blob, rec)
        if kind in ("wheel", "shadow"):
            count, = struct.unpack_from(endian + "I", blob, rec + 16)
            obj = RenderObject(kind, index, rec,
                               (tag, vbuf, zero, count) + (None,) * 6,
                               blob[rec:rec + size_of])
            obj.index_offset, obj.index_count = ibuf, count
            obj.size_field_is_length = False
            return obj
        count, = struct.unpack_from(endian + "I", blob, rec + 16)
        colour = struct.unpack_from(endian + "4f", blob,
                                    rec + self.colour_offset)
        # The draw state follows the colour as it does on PS2: `ALPHA_1` 100,
        # `TEST_1`, the GIF prim (0x5C, or 0x4C with `TME` clear on glass) and
        # the mesh id, which equals the PS2 twin's on 489 of 492 objects of the
        # 22 retail cars (2026-12-23).
        a1, t1, prim, mid = struct.unpack_from(endian + "4I", blob, rec + 36)
        obj = RenderObject(kind, index, rec,
                           (tag, vbuf, 0, count, colour, a1, t1, prim,
                            mid, None), blob[rec:rec + size_of])
        obj.index_offset = ibuf
        obj.index_count = count
        obj.size_field_is_length = False
        return obj


class _GcLayout(_Layout):
    """32 bytes, after a 64-byte table head that names the attribute arrays.

    GameCube stores a **GX display list** and indexes shared attribute arrays,
    so a render object names a list and the *table* names the arrays. That is
    why this layout has a `prepare` step the other two do not need: the position
    array is a property of the table, not of the record.

    The records begin at `+64`. Measured: at that start every one of `numMain`
    objects passes both list oracles on all 44 files, and starting at `+96`
    loses exactly one — which is what an off-by-one-record table start looks
    like.
    """

    #: Where the geometry records begin, past the attribute-array head.
    RECORDS_AT = 64
    #: Attribute array descriptors within that head, as word indices.
    #: Word indices of each attribute array descriptor within the head. Each
    #: index slot's global maximum is exactly its array's count minus one, so
    #: the slot-to-array mapping is one-to-one and measured, not assumed.
    ARRAY_WORDS = ((0, 4, 5), (1, 6, 7), (2, 10, 11))

    def prepare(self, blob, endian, table_offset):
        """**Every** GameCube object table carries this head, not just the main
        one — measured: records validate at `+64` for the main, wheel and
        flying tables alike, on all 44 files, and at `+0` for none of them."""
        if table_offset + self.RECORDS_AT > len(blob):
            return table_offset, None
        head = struct.unpack_from(endian + "16I", blob, table_offset)
        ctx = dict((slot, (head[o], head[c]))
                   for slot, o, c in self.ARRAY_WORDS if head[c])
        return table_offset + self.RECORDS_AT, ctx

    def read_record(self, blob, endian, kind, index, rec, size_of, ctx=None):
        w = struct.unpack_from(endian + "8I", blob, rec)
        size, off, count = w[5], w[6], w[7]
        obj = RenderObject(kind, index, rec,
                           (w[0], off, 0, size, None, None, None, None,
                            None, None), blob[rec:rec + size_of])
        obj.index_count = count          # vertices the list walks, not indices
        obj.size_field_is_length = True
        obj.arrays = ctx or {}
        return obj


#: One GameCube draw material: `{RwRGBAReal colour, u32 ALPHA_1, u16 5, u16 3,
#: u16 mesh id, u16}`. A table's first record points at an array of them, one
#: per object in the table's order; the records after it point elsewhere.
GC_MATERIAL_SIZE = 28


def _gc_materials(car, blob, endian, objects):
    """Give one GameCube table's objects their material color and mesh id.

    Measured 2026-12-23 against the PS2 twins of the 22 retail cars: the ids
    agree object for object, painted bodies hold the PS2's (1.1, 1.1, 1.1) and
    windows its (0, 0, 0, glass opacity).
    """
    if not objects or not objects[0].pipeline:
        return
    at = objects[0].pipeline
    if at + GC_MATERIAL_SIZE * len(objects) > len(blob):
        return
    rows = [struct.unpack_from(endian + "4fI4H", blob, at + GC_MATERIAL_SIZE * k)
            for k in range(len(objects))]
    if any(row[4] != 0x64 for row in rows):
        return
    for obj, row in zip(objects, rows):
        obj.material_colour, obj.mesh_id = row[:4], row[7]


LAYOUTS = {
    FAMILY_PS2: _Ps2Layout(FAMILY_PS2, OBJ_SIZE, 16),
    FAMILY_XBOX: _XboxLayout(FAMILY_XBOX, 52, 20),
    FAMILY_GC: _GcLayout(FAMILY_GC, 32, None),
}


# ---- model -----------------------------------------------------------------
class RenderObject(object):
    """One `GsPS2RenderObjectCar`, plus the DMA block it points at.

    Keeps `record_offset` and the raw 48-byte record so a rebuild can rewrite
    the record in place; keeps the block's byte range so the packet can be
    re-emitted or replaced wholesale.
    """

    __slots__ = ("kind", "index", "record_offset", "pipeline", "data_offset",
                 "data_size", "material_colour", "alpha1", "test1", "gif_tag",
                 "mesh_id", "tex_index", "block", "raw", "undecoded_reason",
                 "size_field_is_length",
                 # Xbox only: the render data is a vertex buffer plus a
                 # separate u16 index buffer, so one offset does not describe
                 # it. None on PS2, where the DMA chain is self-contained.
                 "index_offset", "index_count", "vertex_stride",
                 # GameCube: the attribute arrays this object's
                 # display list indexes, named by its own table.
                 "arrays")

    def __init__(self, kind, index, record_offset, fields, raw):
        self.kind = kind                  # main | wheel | shadow | flying
        self.index = index
        self.record_offset = record_offset
        (self.pipeline, self.data_offset, _nice, self.data_size) = fields[:4]
        self.material_colour = fields[4]
        self.alpha1, self.test1, self.gif_tag = fields[5:8]
        self.mesh_id, self.tex_index = fields[8:10]
        self.raw = raw
        self.block = None
        self.undecoded_reason = None
        self.size_field_is_length = True
        self.index_offset = None
        self.index_count = None
        self.vertex_stride = None
        self.arrays = None

    @property
    def record_size(self):
        """How many bytes of this object's record are modeled and retained."""
        return len(self.raw)

    @property
    def record_type(self):
        if self.kind in ("wheel", "shadow") and self.record_size == 20:
            return "platform position-only %s record" % self.kind
        if self.record_size == 52:
            return "Xbox car render record"
        if self.record_size == 32:
            return "GX car render record"
        return ("GsPS2RenderObject" if self.record_size <= BASE_OBJ_SIZE
                else "GsPS2RenderObjectCar")

    @property
    def empty_geometry(self):
        """A zero-count front-end wheel record explicitly carries no surface."""
        return self.kind == "wheel" and self.index_count == 0 and self.data_size == 0

    @property
    def pipeline_name(self):
        return PIPELINES.get(self.pipeline, "pipeline%d" % self.pipeline)

    @property
    def batches(self):
        # An indexed block has no DMA batches — it is one buffer pair, not a
        # chain of uploads. `geometry_objects()` tests this, so it returns a
        # single synthetic entry rather than [] : an Xbox object *does* carry
        # geometry, and reporting none would hide every Xbox mesh from the
        # scene builder that filters on it.
        if self.block is None:
            return []
        if isinstance(self.block, _DisplayList):
            return [self.block.offset]
        if isinstance(self.block, _IndexedBlock):
            return [self.block.vertex_offset]
        return [b.position for b in ps2mesh.batches(self.block)]

    def vertex_count(self):
        if isinstance(self.block, (_IndexedBlock, _DisplayList)):
            return self.block.vertex_count
        return sum(u.num for u in self.batches)

    def unique_vertex_count(self):
        if isinstance(self.block, (_IndexedBlock, _DisplayList)):
            return self.block.vertex_count
        return ps2mesh.vertex_count(self.block) if self.block else 0

    def label(self):
        return "%s[%d] %s" % (self.kind, self.index, self.pipeline_name)


#: The fifteen tag classes, in `RaceCarStreamStructure` declaration order --
#: which is also `RaceCarPointOffset` index order, because the fifteen records
#: are consecutive `{s8 count, s8 offset}` pairs from `OFF_TAGS_CLASSES`.
#: Criterion's own member names, and an engine invariant unchanged 2001..2007.
TAG_CLASSES = ("mFrontLights", "mRearLights", "mBrakeLights",
               "mRunningLights", "mReverseLights", "mLeftIndicators",
               "mRightIndicators", "mBluesAndTwosBlue", "mBluesAndTwosRed",
               "mStrobes", "mExhaustPoints", "mGlassPoints", "mSteamPoints",
               "mFirePoints", "mKojackPoints")

#: **The order Criterion's exporter packs the classes in, which is NOT the
#: declaration order.** Measured over 404 PS2 files: the used slots tile
#: `[0, n)` with no gaps and no overlaps on 404 of 404, and the classes appear
#: in exactly **four** distinct sequences — the difference being only *which*
#: classes a car has, never their relative order. All four are consistent with
#: this one total order, and no pair of files contradicts it.
#:
#: `mGlassPoints` first and the effect points before the lamps is not
#: guessable, which is the point: assuming declaration order put
#: `mFrontLights` at slot 0 and the packing test failed on the first file it
#: saw. **A derivation must be measured, not assumed to follow the struct.**
TAG_LAYOUT_ORDER = ("mGlassPoints", "mSteamPoints", "mFirePoints",
                    "mExhaustPoints", "mFrontLights", "mRearLights",
                    "mBrakeLights", "mReverseLights", "mLeftIndicators",
                    "mRightIndicators", "mBluesAndTwosRed", "mStrobes",
                    "mBluesAndTwosBlue", "mKojackPoints")

#: Where each class is consumed, read off the Aug 5 image. **Two classes have
#: no reader at all** — `mSteamPoints` and `mFirePoints` are declared, sized
#: and never loaded by any located consumer, which is a fact about this build
#: rather than an SDK limitation.
TAG_CONSUMERS = {
    "mExhaustPoints": ("CParticles::DoEnginePop", "CRaceCar::Update"),
    "mGlassPoints": ("CParticles::DoGlass",),
    "mKojackPoints": ("CCoronas::AddRaceCarCoronas", "CRaceCar::GetKojackMatrix"),
    "mSteamPoints": (),
    "mFirePoints": (),
}


class Tag(object):
    """One attachment point: a position, a direction, and 16 reserved bytes.

    **The layout is the engine's, not an inference.**
    `CCoronas::AddRaceCarCoronas` computes a tag's address as
    `mpStream + 144 + offset * 48` — literally `offset*2 + offset` then `<< 4`
    at `0x00204860`-`0x0020486C` — and steps `addiu $s1, $s1, 48`. It then
    hands `tag + 0` to **`RwV3dTransformPoints`** and `tag + 16` to
    **`RwV3dTransformVectors`**, which is RenderWare's own distinction between
    an affine point and a linear direction. So both fields are *named by the
    functions that consume them*.

    That supersedes the stride's earlier basis. Phase 0 derived 48 from an
    oracle — the second vector is unit length on 25/25 slots at stride 48
    against 9/25 at 32 and 7/25 at 64 — and the oracle was right; it is now
    independent corroboration of a proven fact rather than the evidence for it.

    `reserved` is **never read by any located consumer** and is zero on
    **25,856 of 25,856** corpus tags, used and unused slots alike. It is
    carried rather than declared padding, because "nothing reads it" and
    "nothing may ever read it" are different claims.
    """

    __slots__ = ("index", "position", "direction", "reserved")

    def __init__(self, index, position, direction, reserved=b""):
        self.index = index
        self.position = position        # RwV3d, transformed as a POINT
        self.direction = direction      # RwV3d, transformed as a VECTOR
        self.reserved = reserved        # 16 bytes; zero everywhere measured

    @property
    def is_empty(self):
        """A slot no class references and whose vectors are zero."""
        return (not any(self.position) and not any(self.direction)
                and not any(self.reserved))

    def __repr__(self):
        return ("Tag(%d, pos=(%.3f, %.3f, %.3f), dir=(%.3f, %.3f, %.3f))"
                % ((self.index,) + tuple(self.position)
                   + tuple(self.direction)))


class TagClass(object):
    """One `RaceCarPointOffset`: a contiguous run of tags with a role.

    `{signed_char munNumPoints, signed_char munOffset}` — **count first**,
    which `AddRaceCarCoronas` settles by taking `+3217` (the *offset*) into the
    byte it multiplies by 48 and `+3216` (the *count*) into the byte it uses as
    a bound.

    **Both fields are DERIVED**, and a writer must produce them rather than
    accept them: the used slots pack contiguously from 0 with no gaps, measured
    across the corpus, so the run boundaries follow from the tag list alone.
    `offset` is in tag units, and `-1` with `count` 0 is how a class says it is
    absent.
    """

    __slots__ = ("name", "count", "offset")

    def __init__(self, name, count, offset):
        self.name = name
        self.count = count
        self.offset = offset

    @property
    def present(self):
        return self.count > 0 and self.offset >= 0

    def slots(self):
        return range(self.offset, self.offset + self.count) \
            if self.present else range(0)

    def __repr__(self):
        return ("TagClass(%s, %d @%d)" % (self.name, self.count, self.offset))


class TextureRef(object):
    """One `RwTexture` a car embeds, with the raster behind it.

    Two exist per car and the SDK modeled one. `mpUniqueRevCounter` is
    Criterion's own name for the second, and it is not an afterthought: it is
    the dial the player looks at for the whole race, `speedo`, 256x128 at
    8 bpp, present on **22 of 22** retail PS2 cars with `cpPixels` and
    `palette` both resolving inside the file. It was 34,536 bytes of every
    `.rcx` that no field could hold, and therefore 34,536 bytes an author
    could not supply.

    `raster_offset` is kept as well as the pixels, because a writer has to
    re-emit the `RwRaster` record and cannot derive its unmodelled tail.
    """

    __slots__ = ("role", "offset", "name", "width", "height", "depth",
                 "raster_offset", "pixels", "palette")

    def __init__(self, role, offset, name, width, height, depth,
                 raster_offset, pixels, palette):
        self.role = role                # "skin" | "rev_counter"
        self.offset = offset            # the RwTexture record
        self.name = name
        self.width = width
        self.height = height
        self.depth = depth
        self.raster_offset = raster_offset
        self.pixels = pixels            # 0 where the pointer left the file
        self.palette = palette

    @property
    def pixel_bytes(self):
        return self.width * self.height * self.depth // 8

    @property
    def palette_entries(self):
        """CLUT entries this depth implies, or 0 where it is not palettised."""
        return (1 << self.depth) if self.depth in (4, 8) else 0

    def label(self):
        return "%s %dx%d %dbpp" % (self.name, self.width, self.height,
                                   self.depth)

    def __repr__(self):
        return "TextureRef(%s, %s)" % (self.role, self.label())


class CarModel(object):
    """A parsed `.rcx`. Holds the source bytes: editing is re-encoding."""

    def __init__(self, blob, platform="ps2"):
        self.blob = blob
        self.platform = platform
        self.version = 0
        self.data_size = 0
        self.object_radius = 0.0
        self.wheel_radii = ()
        self.num_main = self.num_flying = self.num_wheels = 0
        self.num_shadow_wheels = 0
        self.num_vertices = 0
        self.glass_opacity = 0.0
        self.bbox = None
        #: Where `mBBox` was found, or None when no candidate offset held one.
        self.bbox_offset = None
        #: `header_shift(version)`: 16 on the Xbox revision, else 0. Where
        #: `mrGlassOpacity`, `maTags`, and the class records were read.
        self.header_shift = 0
        # Vertex-buffer starts, for `buffer_span`. Xbox only; PS2
        # DMA blocks are self-delimiting and need no bound.
        self._buffer_seen = set()
        self._buffer_starts = []
        self.texture_offset = 0
        self.texture_name = ""
        self.texture_width = 0
        self.texture_height = 0
        self.texture_depth = 0
        #: `RwRaster.cpPixels` and `.palette`, as file offsets. Zero where the
        #: raster's own pointers do not land inside this file, which is the
        #: state on every platform whose pixels this codec cannot yet read.
        self.texture_pixels = 0
        self.texture_palette = 0
        self.rev_counter_offset = 0
        #: **Every `RwTexture` this file embeds, not just the skin.**
        #: `[TextureRef]`, in role order. A car carries two — the body skin at
        #: `mpTexture` and the rev counter at `mpUniqueRevCounter`, which the
        #: engine's own symbol names and which is called `speedo` on all 22
        #: retail PS2 cars, 256x128 at 8 bpp with live pixel and palette
        #: pointers. The flat `texture_*` fields above are the skin, kept
        #: because six consumers read them by name; they are `textures[0]`.
        self.textures = []
        #: `[Tag]`, always `TAG_CAPACITY` long — the file stores a fixed array
        #: and a writer must emit all 64 slots, occupied or not.
        self.tags = []
        #: `[TagClass]`, always 15 long, in `TAG_CLASSES` order. Derived from
        #: `tags` by packing; read here so a round trip can check the
        #: derivation against what Criterion's exporter actually wrote.
        self.tag_classes = []
        #: The five members Phase 1 recorded as having no field at all.
        self.bounding_hull_flag = 0      # carried: not a boolean in a .rcf
        self.bsm_trees = ()              # three pointers; nothing decodes them
        self.flying_matrix_cache = []
        self.flying_bboxes = []
        self.bounding_hull = None
        self.objects = []
        self.flying_slots = ()
        self.main_matrix = None             # authored as zero; never applied
        self.wheel_matrices = []            # RwMatrixTag[6], 4x3 form
        self.flying_matrices = []           # RwMatrixTag[8], 4x3 form
        self.wheel_matrix_cache = []

    # -- placement ----------------------------------------------------------
    def placements_for(self, obj):
        """Where this render object is drawn, as 4x3 transforms.

        The engine's rule, read off `RaceCarStreamStructure`'s own shape:

          * `main` and the main shadow are already in car space — their mesh
            centers sit where the part belongs on the car — so they are drawn
            once at the identity.
          * the single wheel object, and the single wheel-shadow object, are
            centered on the origin and drawn `mnNumWheels` /
            `mnNumShadowWheels` times through `mWheelMatrices`.
          * a flying object belongs to a slot, and the *slot* carries the
            matrix; `index // FLYING_INDEX_STRIDE` recovers it.

        An out-of-range or zero table yields the identity rather than nothing:
        a car whose matrices are missing should still show its geometry, in the
        wrong place, instead of vanishing.
        """
        if obj.kind == "wheel":
            return self._wheel_placements(self.num_wheels)
        if obj.kind == "shadow" and obj.index == WHEEL_SHADOW_INDEX:
            return self._wheel_placements(self.num_shadow_wheels)
        if obj.kind == "flying":
            slot = obj.index // FLYING_INDEX_STRIDE
            if 0 <= slot < len(self.flying_matrices):
                m = self.flying_matrices[slot]
                if m is not None:
                    return [m]
            return [mesh_mod.IDENTITY]
        return [mesh_mod.IDENTITY]

    def _wheel_placements(self, count):
        out = [m for m in self.wheel_matrices[:max(count, 0)] if m is not None]
        return out or [mesh_mod.IDENTITY]

    # -- derived ------------------------------------------------------------
    @property
    def cut_short(self):
        """`(bytes it should hold at least, bytes held)` of a cut file, or None."""
        return (self.data_size, len(self.blob)) \
            if self.data_size > len(self.blob) else None

    @property
    def format_version(self):
        return self.version & 0xFFFF

    @property
    def magic(self):
        return (self.version >> 16) & 0xFFFF

    @property
    def revision_family(self):
        """Which layout generation this file declares — not which console the
        caller thinks it came from."""
        return revision_family(self.version)

    @property
    def texture_label(self):
        """`name 512x256 8bpp`, or just the name, or None.

        The car's own skin. Every `.rcx`/`.rcf` embeds one and names it, and the
        names are meaningful and **identical across PS2 and GameCube** for the
        same car — `cscoupe`, `stockcar`, `supacar`, and one leftover working
        title, `cssport_test3`.
        """
        if not self.texture_name:
            return None
        if self.texture_width and self.texture_height:
            return "%s %dx%d %dbpp" % (self.texture_name, self.texture_width,
                                       self.texture_height, self.texture_depth)
        return self.texture_name

    def buffer_span(self, offset):
        """Bytes available at `offset` before the next vertex buffer begins.

        The arithmetic oracle: `span / (max(index) + 1)` is what produced
        `40.00` exactly, and it settles the cases where two strides both look
        plausible. Returns None when this is the last buffer or the layout does
        not use separate ones — the caller then falls back to the volume test.

        Built from the record table on demand and cached, because every object
        asks and the answer is a property of the file rather than of the object.
        """
        if not self._buffer_starts:
            return None
        import bisect
        i = bisect.bisect_right(self._buffer_starts, offset)
        if i >= len(self._buffer_starts):
            return None
        return self._buffer_starts[i] - offset

    def note_buffer(self, offset):
        """Record a vertex-buffer start so `buffer_span` can bound it."""
        if offset and offset not in self._buffer_seen:
            self._buffer_seen.add(offset)
            self._buffer_starts = sorted(self._buffer_seen)

    def geometry_objects(self):
        return [o for o in self.objects if o.batches]

    def decoded_vertex_count(self):
        return sum(o.unique_vertex_count() for o in self.geometry_objects())

    # `mnNumVerticesInCar` counts the car itself. Wheels and shadows are
    # separate render objects with their own counts, so the header oracle is
    # checked against exactly the objects it covers — widening it would break
    # a relation that is true, which is worse than not checking.
    BODY_KINDS = ("main", "flying")

    def body_vertex_count(self):
        return sum(o.unique_vertex_count() for o in self.geometry_objects()
                   if o.kind in self.BODY_KINDS)

    def _asdict(self):                      # for validate.roundtrip
        return {"version": self.version, "objects": len(self.objects),
                "vertices": self.decoded_vertex_count()}


# ---- codec -----------------------------------------------------------------
@register
class RcxCodec(Codec):
    name = "rcx"
    # `.rcf` is the same RaceCarStreamStructure at front-end detail:
    # CRaceCar::Setup(lnIndex, lbIsFrontEnd) picks the extension and the buffer
    # size, and hands both to the same loader.
    ext = (".rcx", ".rcf")
    platform = "ps2"
    schema = "RaceCarStreamStructure"
    claims = CLAIMS
    #: **True as of 2026-08-10.** `build()` is a *substituting* writer: the
    #: fields this codec models are packed from the model and every other byte
    #: is carried. It re-emits **404 of 404** PS2 vehicle files — 202 `.rcx`
    #: and 202 `.rcf` across ten builds — byte-exact, and `rcxwrite.verify()`
    #: passes on all of them, including a re-parse of the emitted bytes that
    #: the writer never sees.
    #:
    #: **The round trip alone would not have earned this**, because
    #: `return blob` passes one. What earns it is that every modeled field is
    #: packed from a typed value and a mutation test requires each edit to
    #: change only its own bytes — and that the 15 `RaceCarPointOffset` are
    #: **re-derived**, so shrinking a tag class moves seven bytes across the
    #: record array rather than the two that were edited.
    #:
    #: It is **not** a generating writer. The generating route is separate:
    #: `model.vifencode` constructs the VIF packets and `tools.vehiclegen`
    #: regenerates every chain from decoded floats (byte-identical unedited on
    #: every retail PS2 car held, RC21), and `tools.rcxreturn` takes reshaped
    #: Blender meshes through it. Building a car from a new triangle list (a
    #: different topology) is still unwritten.
    #: `PLAYER_VEHICLE_ENCODER_SPEC.md` §0b has the ledger.
    round_trip_proven = True
    #: **What the format-level row may not hide** (RC21 Candidate 2, audit
    #: D2). Every `.rcx` read "edit and write back", Xbox and GameCube
    #: included, because nothing narrowed the row. The per-file answer is
    #: `authoring_refusal`, which asks `core.productcap`; this sentence is
    #: what a row about the format, with no file in hand, must still say.
    writer_scope = ("the shape of a car's render meshes goes back from "
                    "Blender into Burnout 2 PlayStation 2 cars of layout "
                    "0x000B only (the five PS2 retail builds and the "
                    "2002-08-31 prototypes); Xbox, GameCube, the demos and "
                    "the earlier prototypes are opened and exported, not "
                    "written back")

    def authoring_refusal(self, model, operation="build"):
        """Why `operation` cannot run on this car, or `""` (RC21 C2).

        The product contract's answer from the model alone — the layout
        revision and byte order — because a codec holds the model and not
        where it was opened. `core.productcap.answer` adds the source kind.
        """
        from ..core import productcap
        return productcap.model_refusal(self.name, model, operation)

    def build(self, car, ctx=None):
        """Re-emit the vehicle. See `codecs.rcxwrite` for the whole of it.

        `.rcf` callers should prefer `codecs.rcfwrite`, which adds the four
        front-end invariants; this entry point serves both containers because
        they share a header, a record layout and a payload format.
        """
        from . import rcxwrite
        return rcxwrite.build(car, ctx)

    def sniff(self, blob):
        if len(blob) < HEADER_SIZE:
            return False
        for endian in ("<", ">"):
            ver, = struct.unpack_from(endian + "I", blob, OFF_VERSION)
            if (ver >> 16) == MAGIC16:
                size, = struct.unpack_from(endian + "I", blob, OFF_DATA_SIZE)
                if size == len(blob):
                    return True
        return False

    # -- parse ---------------------------------------------------------------
    def parse(self, blob, ctx=None):
        if len(blob) < HEADER_SIZE:
            raise OutOfBounds("file is %d bytes; RaceCarStreamStructure needs "
                              "%d" % (len(blob), HEADER_SIZE),
                              offset=0, path="rcx/header")
        endian = self._endian(blob)
        car = CarModel(blob, "ps2" if endian == "<" else "gc")
        car.endian = endian
        u32 = lambda o: struct.unpack_from(endian + "I", blob, o)[0]   # noqa: E731
        i32 = lambda o: struct.unpack_from(endian + "i", blob, o)[0]   # noqa: E731
        f32 = lambda o: struct.unpack_from(endian + "f", blob, o)[0]   # noqa: E731

        car.version = u32(OFF_VERSION)
        # The revision declares Xbox as well as byte order declaring GameCube.
        car.platform = car.revision_family or car.platform
        if car.magic != MAGIC16:
            raise BinaryError("not a Burnout 2 car model: mxVersionNumber is "
                              "0x%08X, expected 0x%04X____"
                              % (car.version, MAGIC16),
                              offset=OFF_VERSION, path="rcx/mxVersionNumber")
        car.loaded_state = i32(OFF_LOADED_STATE)
        car.data_size = u32(OFF_DATA_SIZE)
        car.object_radius = f32(OFF_OBJECT_RADIUS)
        car.wheel_radii = struct.unpack_from(endian + "6f", blob,
                                             OFF_WHEEL_RADII)
        car.num_main = i32(OFF_NUM_MAIN)
        car.num_flying = i32(OFF_NUM_FLYING)
        car.num_wheels = i32(OFF_NUM_WHEELS)
        car.num_shadow_wheels = u32(OFF_NUM_SHADOW_WHEELS)
        # The revision says where the members from `mrGlassOpacity` on sit
        # (`XBOX_HEADER_SHIFT`); until 2026-11-12 this read +140 on every
        # family, which on Xbox is `mpTexture`, not a float.
        car.header_shift = header_shift(car.version)
        car.glass_opacity = f32(OFF_GLASS_OPACITY + car.header_shift)
        car.texture_offset = u32(OFF_TEXTURE)
        self._read_texture(car, blob, endian)
        # `mBBox` and the three fields after it move together, so everything in
        # that group is read relative to where the box was actually found. The
        # PS2 constants stay the documented names for the PS2 layout.
        car.bbox, car.bbox_offset = self._bbox(blob, endian)
        group = OFF_BBOX if car.bbox_offset is None else car.bbox_offset
        shift = group - OFF_BBOX
        car.num_vertices = i32(OFF_NUM_VERTICES + shift)
        car.rev_counter_offset = u32(OFF_UNIQUE_REV_COUNTER + shift)
        # Zero is absent, and legally so: every `.rcf` has none, because a
        # front-end car is shown on a turntable and has no HUD. 202 of 202.
        if car.rev_counter_offset:
            ref = self._texture_at(blob, endian, car.rev_counter_offset,
                                   "rev_counter")
            if ref is not None:
                car.textures.append(ref)
        car.flying_slots = struct.unpack_from(
            endian + "%di" % MAX_FLYING_SLOTS, blob, OFF_NUM_FLYING_RENDER)
        self._read_tags(car, blob, endian)
        car.bounding_hull_flag = i32(OFF_BOUNDING_HULL_FLAG + shift)
        car.bsm_trees = struct.unpack_from(endian + "3I", blob,
                                           OFF_BSM_TREES + shift)
        car.flying_bboxes = [
            struct.unpack_from(endian + "8f", blob, OFF_FLYING_BBOXES + i * 32)
            for i in range(MAX_FLYING_SLOTS)]
        car.bounding_hull = _bounding_hull(blob, endian)
        car.main_matrix = _matrix(blob, endian, OFF_MAIN_MATRIX)
        car.wheel_matrices = _matrices(blob, endian, OFF_WHEEL_MATRICES,
                                       MAX_WHEEL_MATRICES)
        car.flying_matrices = _matrices(blob, endian, OFF_FLYING_MATRICES,
                                        MAX_FLYING_SLOTS)
        car.wheel_matrix_cache = _matrices(blob, endian,
                                           OFF_WHEEL_MATRIX_CACHE,
                                           MAX_WHEEL_MATRICES)
        car.flying_matrix_cache = _matrices(blob, endian,
                                            OFF_FLYING_MATRIX_CACHE,
                                            MAX_FLYING_SLOTS)

        # Object tables. Every pointer here is a file offset (rcx.pointers).
        self._table(car, blob, endian, "main", u32(OFF_MAIN_OBJECTS),
                    car.num_main)
        self._table(car, blob, endian, "wheel", u32(OFF_WHEEL_OBJECT), 1)
        self._table(car, blob, endian, "shadow", u32(OFF_MAIN_SHADOW), 1)
        self._table(car, blob, endian, "shadow", u32(OFF_WHEEL_SHADOW), 1,
                    index_base=1)
        ptrs = struct.unpack_from(endian + "%dI" % MAX_FLYING_SLOTS, blob,
                                  OFF_FLYING_OBJECTS)
        for slot, (count, ptr) in enumerate(zip(car.flying_slots, ptrs)):
            self._table(car, blob, endian, "flying", ptr, count,
                        index_base=slot * 100)

        # Render data is attached only after **every** record is read, because
        # the strongest stride oracle is how far a vertex buffer reaches before
        # the next one starts — and that cannot be known while the tables are
        # still being walked. PS2 blocks are self-delimiting and do not care;
        # this ordering exists for the indexed layouts.
        for obj in car.objects:
            if obj.data_offset and obj.data_size:
                self._attach_block(car, blob, obj)
        return car

    def _attach_display_list(self, car, blob, obj):
        """GameCube: a GX display list over shared attribute arrays.

        Two oracles, both from the file, and both must hold before the decode is
        believed. The list is self-delimiting, so it must consume the record's
        declared `size` **exactly**; and the vertices it walks must equal the
        record's own count field. On all 44 GameCube car files every object
        passes both.
        """
        if obj.data_offset + obj.data_size > len(blob):
            obj.undecoded_reason = (
                "the display list at +%d runs %d bytes past the end of a "
                "%d-byte file"
                % (obj.data_offset,
                   obj.data_offset + obj.data_size - len(blob), len(blob)))
            return
        if not gcmesh.list_is_exact(blob, obj.data_offset, obj.data_size,
                                    car.endian):
            obj.undecoded_reason = (
                "the display list at +%d does not end on its declared %d "
                "bytes, so it was not walked at the right vertex stride"
                % (obj.data_offset, obj.data_size))
            return
        walked = gcmesh.walked_vertex_count(blob, obj.data_offset,
                                            obj.data_size, car.endian)
        if obj.index_count is not None and walked != obj.index_count:
            obj.undecoded_reason = (
                "the display list walks %d vertices but the record says %d"
                % (walked, obj.index_count))
            return
        if not (obj.arrays or {}).get(gcmesh.SLOT_POSITION):
            obj.undecoded_reason = ("this object's table names no position "
                                    "array, so its indices resolve to nothing")
            return
        obj.block = _DisplayList(obj.data_offset, obj.data_size, walked,
                                 obj.arrays)

    def _attach_indexed(self, car, blob, obj):
        """Xbox: a vertex buffer plus a u16 index buffer, checked before it is
        believed.

        The vertex count is derived rather than read — `max(index) + 1` is what
        a draw actually uses, and it is the quantity that established the stride
        in the first place. The check is the car's **own declared bounding
        box**: at the true stride the corpus scores 100.00% and every wrong
        stride scores 50–66%, so this is a decision procedure, not a heuristic.
        An object that fails it is recorded as unmodelled rather than drawn.
        """
        if not obj.index_offset or not obj.index_count or obj.index_offset + obj.index_count * 2 > len(blob):
            obj.undecoded_reason = "the declared Xbox index buffer is empty or outside source"
            return
        idx = xboxmesh.indices(blob, obj.index_offset, obj.index_count or 0)
        if not idx:
            obj.undecoded_reason = (
                "the index buffer at +%d is empty or outside a %d-byte file"
                % (obj.index_offset, len(blob)))
            return
        count = max(idx) + 1
        # `mBBox` bounds the **body**. A wheel is authored in its own local
        # space and placed by `mWheelMatrices`; a flying part is positioned by
        # its own slot. Applying the body's box to those rejects a correct
        # decode — it rejected 195 objects, all of them wheels, shadows and
        # flying parts, while every one of the 188 main objects passed. So the
        # strict oracle is used exactly where it is an oracle.
        bounds = car.bbox if (car.bbox and obj.kind == "main") \
            else _loose_bounds(car.bbox)
        stride = xboxmesh.solve_stride(blob, obj.data_offset, count, bounds,
                                       threshold=STRIDE_THRESHOLD,
                                       limit=car.buffer_span(obj.data_offset))
        if stride is None and obj.kind == "main":
            # A model box is not a vertex schema. Twelve records have an
            # exact allocation equation; three more contain the same complete
            # dual-normal morph prefix followed by typed native images. Fence
            # the USED prefix with those independent owners. Do not promote
            # intervening padding to a vertex allocation or classify it by zeroes.
            span = car.buffer_span(obj.data_offset)
            expected = ((count * xboxmesh.CAR_STRIDE + 15) // 16) * 16
            limit = self._xbox_used_prefix_limit(car, blob, obj)
            if (span == expected or limit is not None) and xboxmesh.is_morph_pair_buffer(
                    blob, obj.data_offset, count, limit):
                stride = xboxmesh.CAR_STRIDE
        if stride is None:
            obj.undecoded_reason = (
                "no known vertex element (%s bytes) fits %d vertices at +%d "
                "for this object"
                % ("/".join(str(s) for s in xboxmesh.CANDIDATE_STRIDES),
                   count, obj.data_offset))
            return
        obj.vertex_stride = stride
        obj.block = _IndexedBlock(obj.data_offset, obj.index_offset,
                                  obj.index_count, stride, count)

    def _xbox_used_prefix_limit(self, car, blob, obj):
        """First independent owner past a VB; None when ownership is invalid.

        Native raster descriptors declare compressed pixel spans. Object tables
        declare index spans and other VB starts. They bound the used prefix;
        they do not state how much VB capacity or padding was allocated.
        """
        from ..model import xboxraster
        start = obj.data_offset
        if start < HEADER_SIZE:
            return None
        boundaries = [len(blob)]
        owned = [(0, HEADER_SIZE)]
        for other in car.objects:
            owned.append((other.record_offset, other.record_offset + other.record_size))
            if other.index_offset and other.index_count:
                owned.append((other.index_offset, other.index_offset + other.index_count * 2))
            if other.data_offset and other.data_offset != start and other.data_offset > start:
                boundaries.append(other.data_offset)
        for ref in car.textures:
            try:
                native = xboxraster.descriptor(blob, ref.raster_offset)
            except (ValueError, struct.error):
                return None
            owned.extend(((ref.offset, ref.offset + 88),
                          (ref.raster_offset, ref.raster_offset + 96),
                          (native.pixels, native.pixels + native.size)))
        for a, z in owned:
            if a <= start < z:
                return None
            if a > start:
                boundaries.append(a)
        return min(boundaries)

    def _attach_block(self, car, blob, obj):
        """Decode the render data, and only accept a decode the file agrees with.

        `munNiceUsefulNumber` means two different things, and which one it means
        is decidable rather than assumed:

          * body, flying and shadow objects — it is the block length, so
            `16 + qwc*16 == munNiceUsefulNumber`;
          * the wheel object — it is the wheel's **unique vertex count**, and
            the DMA tag's own QWC is the length. `598 - 2x7 == 584` on COUPE,
            and the same identity holds on every PS2 car.

        Either reading is a test the decode must pass. If neither reconciles,
        the object is recorded as an unmodelled layout instead of being walked
        anyway — which is what keeps the Xbox and GameCube files, whose render
        data is not a PS2 DMA chain at all, from producing confident nonsense.
        """
        if obj.undecoded_reason:
            return
        if obj.kind == "shadow" and car.revision_family in (FAMILY_GC, FAMILY_XBOX):
            try:
                if obj.data_offset < HEADER_SIZE:
                    raise ValueError("shadow payload points into the vehicle header")
                if car.revision_family == FAMILY_XBOX:
                    if obj.index_offset < HEADER_SIZE:
                        raise ValueError("shadow indices point into the vehicle header")
                    pts, strips, walked = carshadow.xbox(blob, obj.data_offset,
                                                       obj.index_offset, obj.index_count)
                    obj.vertex_stride = 12
                    obj.block = _IndexedBlock(obj.data_offset, obj.index_offset,
                                              walked, 12, len(pts))
                else:
                    poff, pcount = obj.arrays[gcmesh.SLOT_POSITION]
                    if poff < HEADER_SIZE:
                        raise ValueError("shadow position array points into the vehicle header")
                    pts, strips, walked = carshadow.gamecube(blob, obj.data_offset,
                        obj.data_size, poff, pcount, obj.index_count)
                    obj.block = _DisplayList(obj.data_offset, obj.data_size, walked, obj.arrays)
            except (ValueError, KeyError, struct.error) as exc:
                obj.undecoded_reason = str(exc)
            return
        if obj.data_offset >= len(blob):
            obj.undecoded_reason = ("render data starts at +%d, past the end of "
                                    "a %d-byte file"
                                    % (obj.data_offset, len(blob)))
            return
        if car.revision_family == FAMILY_GC:
            return self._attach_display_list(car, blob, obj)
        if obj.index_offset is not None:
            return self._attach_indexed(car, blob, obj)
        raw, = struct.unpack_from(car.endian + "I", blob, obj.data_offset)
        qwc = raw & 0xFFFF
        declared = 16 + qwc * 16
        obj.size_field_is_length = (declared == obj.data_size)
        if obj.data_offset + declared > len(blob):
            obj.undecoded_reason = (
                "the leading word is not a DMA tag for this block: it declares "
                "%d qwords (%d bytes) from +%d, past the end of a %d-byte file"
                % (qwc, declared, obj.data_offset, len(blob)))
            return
        try:
            block = ps2dma.walk(blob, obj.data_offset, declared,
                                path="rcx/%s" % obj.label())
        except (OutOfBounds, BinaryError) as exc:
            obj.undecoded_reason = str(exc)
            return
        if not block.exact:
            obj.undecoded_reason = (
                "the VIF walk consumed %d of the %d bytes the DMA tag declares, "
                "so this is not a recorded PS2 chain"
                % (block.consumed, declared))
            return
        if not (obj.size_field_is_length
                or ps2mesh.vertex_count(block) == obj.data_size):
            obj.undecoded_reason = (
                "munNiceUsefulNumber is %d, which is neither this block's "
                "length (%d) nor the %d vertices it decodes to -- this "
                "pipeline's layout is not modeled yet"
                % (obj.data_size, declared, ps2mesh.vertex_count(block)))
            return
        obj.block = block

    def _endian(self, blob):
        """PS2 and Xbox are little-endian; GameCube writes the same struct big.

        Decided from the magic rather than from `ctx.platform`: a file carries
        its own byte order, and trusting the caller's guess is how a GameCube
        dump silently parses as garbage.
        """
        for endian in ("<", ">"):
            ver, = struct.unpack_from(endian + "I", blob, OFF_VERSION)
            if (ver >> 16) == MAGIC16:
                return endian
        return "<"

    def _bbox(self, blob, endian):
        """`mBBox`, located from the file rather than from the platform.

        The record is 16 bytes later in every Xbox `.rcx` than in every PS2 and
        GameCube one, and the fields immediately after it — the bounding-hull
        flag, `mnNumVerticesInCar`, `munUniqueRevCounter` — move with it, while
        `mMainMatrix` and the matrix tables that follow do **not**: the two
        shifts cancel before them. Reading the PS2 offset on an Xbox car
        returned `(1.0043, 1.195, 2.0536)` as the *minimum* corner and a
        denormal as the maximum, and the Explorer drew that.

        Probed, not switched on `ctx.platform`, for the reason `texdict` probes
        offset 0 then 4 for its texture-count prefix: the revision is a property
        of the bytes, and a codec that asks which console it is looking at has
        started keeping a second copy of a fact the file already states.

        **The oracle is the box's own definition** — `inf < sup` on all three
        axes, at a magnitude a meters-scaled car can have. Measured over a
        600-byte window, 37 times wider than the 16-byte difference it resolves,
        it finds **exactly one** qualifying offset in all 132 car files: 3248 in
        every PS2 and GameCube `.rcx` and `.rcf`, 3264 in every Xbox one, never
        two candidates and never none.

        `mbBoundingHull` was tried as a second oracle and **rejected**, because
        in a `.rcf` it is not a boolean. Re-measured over all 404 PS2 files: it
        is `1` in every `.rcx`, and in a `.rcf` it takes exactly two values --
        `0x1B1A1918` in the Jul 27 and Jul 29 2002 prototypes and `0x0B0A0908`
        in every build from Aug 5 on. Both are runs of four ascending bytes
        differing by `0x10`; each is identical across all 22 cars of its build
        and the value changed once, in lockstep, mid-development. **Its meaning
        is unestablished** and a writer must carry it rather than derive it.

        An earlier revision of this docstring gave the value as `0x0B0B0B08`
        and explained it as "runtime state the offline tool never wrote". The
        value was wrong and nothing measured supports the explanation — unlike
        `mMainMatrix`, which really is zero on 404 of 404.
        """
        for base in BBOX_OFFSETS:
            if base + 32 > len(blob):
                continue
            sup = struct.unpack_from(endian + "3f", blob, base)
            inf = struct.unpack_from(endian + "3f", blob, base + 16)
            if all(inf[i] < sup[i] for i in range(3)) \
                    and all(BBOX_MIN_MAGNITUDE < abs(v) < BBOX_MAX_MAGNITUDE
                            for v in inf + sup if v):
                return (inf, sup), base
        return None, None

    #: Where `mpTexture` sits. The Xbox record shifts the fields after the
    #: header's first block by 16, exactly as `mBBox` does, so both are probed
    #: and the one that yields a usable descriptor wins. Probing rather than
    #: switching on `ctx.platform` is the same rule `_bbox` and `_endian_of`
    #: follow: the file states its layout and the caller's guess is a second
    #: copy of a fact.
    TEXTURE_OFFSETS = tuple(range(OFF_TEXTURE, OFF_TEXTURE + 40, 4))

    def _read_texture(self, car, blob, endian):
        """The car's own skin: its name and raster shape.

        `mpTexture` points at an `RwTexture` whose name sits at +16 and whose
        first word is the raster. Measured across the corpus: **PS2 512x256 at
        8 bpp and GameCube 512x256 at 4 bpp on 44 of 44 files each**, both
        palettised; **Xbox 512x512 at 32 bpp**, four times the pixels, which is
        consistent with the independently established finding that the Xbox car
        art was reworked.

        **The pixels are here too, and this used to stop before them.** The
        descriptor is an `RwRaster` in memory-image form, so `cpPixels` (+4)
        and `palette` (+8) are relocated pointers into this same file — the
        same `field += base` idiom `FixupRCXFile` applies to everything else.
        Recording them is what lets `previews()` hand the skin to the image
        viewer and the exporter, instead of a model arriving in Blender
        untextured while the file holding its texture was open the whole time.

        Both are kept as offsets rather than decoded here: whether a given
        depth can be read is `model.pixels`' question, and a raster whose
        pointers fall outside this file simply reports zero.
        """
        if car.header_shift:
            # The Xbox revision holds a count and up to four skins where the
            # others hold one pointer (`XBOX_SKIN_SLOTS`).
            count, *skins = struct.unpack_from(endian + "5I", blob,
                                               OFF_TEXTURE)
            for k, tex in enumerate(skins[:count]):
                ref = self._texture_at(blob, endian, tex,
                                       "livery" if k else "skin")
                if ref is not None:
                    car.textures.append(ref)
            ref = next((t for t in car.textures if t.role == "skin"), None)
            if ref is not None:
                car.texture_offset = ref.offset
                car.texture_name, car.texture_width = ref.name, ref.width
                car.texture_height, car.texture_depth = ref.height, ref.depth
                car.texture_pixels = ref.pixels
                car.texture_palette = ref.palette
                return
        for off in self.TEXTURE_OFFSETS:
            if off + 4 > len(blob):
                continue
            tex, = struct.unpack_from(endian + "I", blob, off)
            ref = self._texture_at(blob, endian, tex, "skin")
            if ref is None:
                continue
            car.textures.append(ref)
            car.texture_offset = ref.offset
            car.texture_name, car.texture_width = ref.name, ref.width
            car.texture_height, car.texture_depth = ref.height, ref.depth
            car.texture_pixels, car.texture_palette = ref.pixels, ref.palette
            return

    def _read_tags(self, car, blob, endian):
        """`maTags[64]` and the fifteen `RaceCarPointOffset` records.

        Both arrays are at fixed offsets and neither moves with `mBBox`: the
        tag block ends at `OFF_TAGS_CLASSES` and the class records sit
        immediately after it, before the two-byte `mPad16` and the box.

        *Corrected 2026-11-12:* fixed within a revision family, not across
        them. The Xbox revision holds both 16 bytes later
        (`XBOX_HEADER_SHIFT`), and reading them at the PS2 offsets is what
        gave Xbox cars the wrong tag classes (T184).
        """
        shift = car.header_shift
        for i in range(TAG_CAPACITY):
            o = OFF_TAGS + shift + i * TAG_STRIDE
            if o + TAG_STRIDE > len(blob):
                break
            pos = struct.unpack_from(endian + "3f", blob, o)
            dirn = struct.unpack_from(endian + "3f", blob, o + 16)
            car.tags.append(Tag(i, pos, dirn, blob[o + 32:o + TAG_STRIDE]))
        for i, name in enumerate(TAG_CLASSES):
            o = OFF_TAGS_CLASSES + shift + i * 2
            if o + 2 > len(blob):
                break
            count, offset = struct.unpack_from(endian + "2b", blob, o)
            car.tag_classes.append(TagClass(name, count, offset))

    def _texture_at(self, blob, endian, tex, role):
        """One `RwTexture` and its raster, or `None` if that is not one.

        Extracted from `_read_texture` so the **rev counter** can use the same
        reader. It had none: `mpUniqueRevCounter` was stored as a bare pointer
        and nothing followed it, so `speedo` — 256x128 at 8 bpp, on 22 of 22
        retail PS2 cars — was 34,536 bytes per file that no field could hold.
        The span ledger is what surfaced it: it was the single largest
        unmodelled run in every PS2 `.rcx`.

        The tests are the same ones `_read_texture` already applied, which is
        the point of extracting rather than copying: a second reader is a
        second answer to "is this an RwTexture?".
        """
        if not (0 < tex < len(blob) - 64):
            return None
        name = blob[tex + 16:tex + 48].split(bytes(1))[0]
        try:
            name = name.decode("ascii")
        except UnicodeDecodeError:
            return None
        if not name or not name.isprintable():
            return None
        ras, = struct.unpack_from(endian + "I", blob, tex)
        if not (0 < ras < len(blob) - 32):
            return None
        w, h, d = struct.unpack_from(endian + "3I", blob, ras + 12)
        if not (0 < w <= 2048 and 0 < h <= 2048 and d in (4, 8, 16, 32)):
            return None
        pixels, palette = struct.unpack_from(endian + "2I", blob, ras + 4)
        if not (0 < pixels and pixels + w * h * d // 8 <= len(blob)):
            pixels = 0
        if not (0 < palette < len(blob)):
            palette = 0
        return TextureRef(role, tex, name, w, h, d, ras, pixels, palette)

    def _table(self, car, blob, endian, kind, offset, count, index_base=0):
        """Read one object table.

        **A PS2 shadow object is a 16-byte `GsPS2RenderObject`, not the 48-byte
        `GsPS2RenderObjectCar`.** `mpMainShadowObject` and `mpWheelShadowObject`
        are declared as the base type in the Aug 5 DWARF, and the first 16 bytes
        -- pipeline, render data, the nice number, the size — are what the two
        share, which is why the geometry was always right. Everything past that
        was adjacent bytes reported as a material color, a `mxMeshID` and a
        `munTex0Index` that the record does not contain.

        Reading only what the declared type has is `ARTIFACT_ROOT_CAUSES.md`
        §2.4 / TODO S4, and it removes three fabricated fields per shadow object
        rather than compensating for them anywhere downstream.
        """
        if not offset or count <= 0:
            return
        layout = LAYOUTS.get(car.revision_family, LAYOUTS[FAMILY_PS2])
        if kind == "shadow" and car.revision_family == FAMILY_GC:
            # The table explicitly points to its position-only record at +48.
            # General GX car records at table+64 have a different field order.
            if count != 1 or offset + 64 > len(blob):
                return
            head = struct.unpack_from(endian + "16I", blob, offset)
            rec = head[12]
            if rec < HEADER_SIZE or rec + 20 > len(blob):
                return
            pipe, size, data, walked, parent = struct.unpack_from(endian + "5I", blob, rec)
            obj = RenderObject(kind, index_base, rec,
                               (pipe, data, 0, size) + (None,) * 6,
                               blob[rec:rec + 20])
            obj.index_count = walked
            obj.arrays = {gcmesh.SLOT_POSITION: (head[4], head[5])}
            if parent != offset or head[7] or head[11]:
                obj.undecoded_reason = "shadow GX parent/position-only array declaration disagrees"
            car.objects.append(obj)
            return
        size_of = layout.record_size(kind)
        offset, table_ctx = layout.prepare(blob, endian, offset)
        first = len(car.objects)
        for i in range(count):
            rec = offset + i * size_of
            if rec + size_of > len(blob):
                return
            obj = layout.read_record(blob, endian, kind, index_base + i, rec,
                                     size_of, table_ctx)
            if obj.index_offset is not None:
                car.note_buffer(obj.data_offset)
            car.objects.append(obj)
        if car.revision_family == FAMILY_GC and kind in ("main", "flying"):
            _gc_materials(car, blob, endian, car.objects[first:])

    # -- validate ------------------------------------------------------------
    def validate(self, car, ctx=None):
        c = Checker(self.name)
        c.error(car.data_size == len(car.blob), "DATA_SIZE",
                "munDataSize is %d but the file is %d bytes"
                % (car.data_size, len(car.blob)), claim="rcx.datasize")
        c.warn(car.magic == MAGIC16, "MAGIC",
               "mxVersionNumber high half is 0x%04X, not 0x%04X"
               % (car.magic, MAGIC16), claim="rcx.header")
        geom = car.geometry_objects()
        c.warn(bool(geom), "NO_GEOMETRY", "no object yielded a vertex batch",
               claim="rcx.renderdata")
        undecoded = [o for o in car.objects if o.undecoded_reason]
        c.warn(not undecoded, "PIPELINE_NOT_MODELLED",
               "%s render data this codec does not model yet "
               "(%s)" % (counted(len(undecoded), "object stores",
                                 "objects store"),
                         "; ".join(o.label() for o in undecoded[:4])),
               claim="rcx.renderdata")
        inexact = [o for o in car.objects
                   if o.block is not None and not o.block.exact]
        c.error(not inexact, "VIF_INEXACT",
                "%s did not tile exactly: %s"
                % (counted(len(inexact), "DMA block"),
                   ", ".join(o.label() for o in inexact[:4])),
                claim="rcx.renderdata")
        # The oracle inside the file — **where it is an oracle.** `rcx.header`
        # already records that `mnNumVerticesInCar` "is only valid on PS2 and
        # GC". It never fired on Xbox before, because no Xbox object decoded and
        # `geom` was empty; now that they do, the guard has to say what the
        # claim always did. Asserting a PS2 relation about an Xbox file would
        # report a correct decode as an error.
        # **Proven exact on PS2 only.** On GameCube the field is present and
        # plausible but its relation to a display-list decode is *not*
        # established: `classic.RCX` declares 6,445 while its body lists walk
        # 6,003 vertices and reference 3,095 distinct positions. Neither
        # matches, and picking whichever measure came closest would be fitting
        # the oracle to the answer. Noted, so the discrepancy stays visible; it
        # was a warning until 2026-12-23, which marked every sound GameCube car
        # as a doubtful one.
        if geom and car.num_vertices > 0 and car.revision_family != FAMILY_XBOX:
            got = car.body_vertex_count()
            if car.revision_family == FAMILY_PS2:
                c.error(got == car.num_vertices, "VERTEX_COUNT",
                        "decoded %d unique body vertices, header says %d"
                        % (got, car.num_vertices), claim="rcx.positions")
            elif got != car.num_vertices:
                c.note("VERTEX_COUNT",
                       "decoded %d unique body vertices, header says %d; the "
                       "two are equal on the PS2 layout only"
                       % (got, car.num_vertices), claim="rcx.positions")
        # Second oracle, one level down: the wheel object states its own count.
        for o in car.objects:
            # `munNiceUsefulNumber` is the wheel's unique vertex count only in
            # the PS2 layout. In the Xbox record that field is the **index
            # count**, so this oracle does not apply there and asserting it
            # would report a correct decode as an error.
            if (o.kind == "wheel" and o.block is not None
                    and not isinstance(o.block, (_IndexedBlock, _DisplayList))):
                c.error(o.unique_vertex_count() == o.data_size, "WHEEL_COUNT",
                        "%s decodes %d unique vertices but its "
                        "munNiceUsefulNumber says %d"
                        % (o.label(), o.unique_vertex_count(), o.data_size),
                        claim="rcx.wheelcount")
        for o in geom:
            # UV *batches* are a VIF concept: the Xbox element interleaves its
            # UV with the position, so there is nothing to count against.
            if isinstance(o.block, (_IndexedBlock, _DisplayList)):
                continue
            uv = len(o.block.unpacks_of(2, 16))
            c.warn(not uv or uv == len(o.batches), "UV_COUNT",
                   "%s has %d position batches but %d uv batches"
                   % (o.label(), len(o.batches), uv), claim="rcx.positions")
        self._check_placement(c, car, geom)
        structural = sum(o.block.size for o in car.objects if o.block)
        c.unmodelled(max(0, len(car.blob) - HEADER_SIZE - structural),
                     "payload outside the header and decoded DMA blocks")
        rep = c.done()
        rep.stats["bytes_total"] = len(car.blob)
        rep.stats["bytes_structural"] = HEADER_SIZE
        rep.stats["bytes_semantic"] = structural
        rep.stats["objects"] = len(car.objects)
        rep.stats["vertices"] = car.decoded_vertex_count()
        return rep

    def _check_placement(self, c, car, geom):
        """The two oracles that decide whether placement is right.

        Neither field is read by the vertex decoder or by each other, so both
        are free tests of a reconstruction they know nothing about.

        **mBBox.** The file's own bounding box is exactly the AABB of its
        `bbox_subject` objects *with their matrices applied*, wheels and shadows
        excluded. From revision 0x000B that subject is `main` + `flying`, and
        leaving the flying objects at the origin instead misses by 0.33 on
        average — which is what proves the flying placement rather than merely
        permitting it. **Below 0x000B the subject is `main` alone**, and both
        readings are exact on every file of their own revision; see
        `REV_FLYING_IN_BBOX` for the measurement.

        **mrWheelRadii.** Where a car states different front and rear wheel
        radii, their ratio equals the ratio of the wheel matrices' scales:
        HOTROD 1.4110 against 1.4111, SUPER 1.1300 both ways. Cars with
        uniform radii are skipped rather than asserted — some of those do
        scale the rear wheels visually while leaving the physics radius alone,
        which is a fact about the artists and not about this decode.
        """
        # **What mBBox covers is a property of the revision, not a constant.**
        # Before 0x000B the exporter measured the main objects alone; from
        # 0x000B it measures the flying objects too. Asserting retail's subject
        # against a prototype reported a decode that is exact as a failure --
        # the only check either prototype revision ever failed.
        subject = bbox_subject(car.version)
        body = [o for o in geom if o.kind in subject]
        if car.bbox and body:
            lo, hi = _placed_bounds(car, body)
            inf, sup = car.bbox
            # `1e-4` relative is the PS2 result, where positions are float32
            # and the quantization error is nil. **GameCube stores s16 in 12.4
            # fixed point, so its position quantum is 1/4096 = 0.000244** --
            # larger than that tolerance on a 2-unit car, which made a decode
            # that reproduces `mBBox` to four decimal places read as a failure.
            #
            # This is not widening a tolerance to pass. The quantum is a
            # measured property of the representation, and a bound that ignores
            # it is asserting a precision the format cannot carry. A decode that
            # is wrong is wrong by whole units, not by half a quantum.
            tol = max(abs(v) for v in inf + sup) * 1e-4
            quantum = _position_quantum(car, body)
            if quantum:
                tol = max(tol, quantum)
            off = max(max(abs(lo[i] - inf[i]) for i in range(3)),
                      max(abs(hi[i] - sup[i]) for i in range(3)))
            # A `1e-4` tolerance is the PS2 result: the placed body reproduces
            # `mBBox` to four decimal places there, which is what makes this an
            # oracle rather than a sanity check. It has **not** been calibrated
            # on the indexed layout — Xbox comes within 0.17 of a ~2.5-unit
            # box, which is close enough to indicate the decode is right and far
            # enough that asserting the PS2 tolerance would be claiming a
            # precision nobody has established. So it is reported, at the
            # strength the evidence supports.
            exact = car.revision_family != FAMILY_XBOX
            severity = c.error if exact else c.warn
            severity(off <= tol, "BBOX_PLACEMENT",
                     "the placed %s spans %s..%s but mBBox says %s..%s "
                     "(worst axis off by %.4f)%s"
                     % ("+".join(subject), _fmt3(lo), _fmt3(hi),
                        _fmt3(inf), _fmt3(sup), off,
                        "" if exact else
                        " -- reported rather than asserted: this tolerance is "
                        "calibrated on the PS2 layout only"),
                     claim="rcx.placement")
        radii = [r for r in car.wheel_radii[:car.num_wheels] if r > 0]
        scales = [_scale_of(m) for m in car.wheel_matrices[:car.num_wheels]
                  if m is not None]
        if len(radii) == len(scales) and len(radii) > 1 \
                and max(radii) - min(radii) > 1e-4 and min(scales) > 0:
            ratios = [radii[i] / scales[i] for i in range(len(radii))]
            spread = (max(ratios) - min(ratios)) / max(ratios)
            c.error(spread < 1e-3, "WHEEL_SCALE",
                    "mrWheelRadii %s do not share a ratio with the wheel "
                    "matrix scales %s (spread %.4f)"
                    % (["%.4f" % r for r in radii],
                       ["%.4f" % s for s in scales], spread),
                    claim="rcx.placement")

    # -- spans ---------------------------------------------------------------
    def spans(self, car, blob, ctx=None):
        """Every byte of a `.rcx`/`.rcf`, owned or carried.

        **This method is why a car used to report 0.00% interpreted**, on all
        three platforms, while meshing 660 of 660 PS2 objects. There was no
        `spans()`, so the codec inherited the base class default, which carries
        the whole file as `rcx/(not-integrated)`. That is honest for a codec
        nobody has wired up and badly misleading for the SDK's best
        cross-platform decoder. Fifth occurrence of the pattern, after 80,169
        DWARF line rows, `.pss` at 0.64%, `.psw` at 0.00% and `.rws`.

        **A span may be `interpreted` only if `CarModel` can rebuild it**, and
        that is what makes this ledger a measurement of the *representation*
        rather than of the parser's ambition. `maTags` is 3,072 bytes of
        authored content the file states plainly and `CarModel` has no field
        for, so it is `carried`, not owned — and the interpreted percentage
        drops accordingly. Claiming it here because the bytes are understood
        would put the writer's future problem out of sight, which is the one
        thing the ledger exists to prevent.

        The regions claimed, and the field that holds each:

          * `+0..56`    scalars      -- version, size, radius, radii, counts
          * `+56..140`  pointers     -- resolved into `objects`
          * `+136..144` texture ref  -- `texture_offset`, `glass_opacity`
            (on the Xbox revision `mpTexture` is +140 and `mrGlassOpacity`
            +156, with the 16 added bytes carried; `XBOX_HEADER_SHIFT`)
          * `mBBox`, `mnNumVerticesInCar`, `mpUniqueRevCounter`  (anchored on
            `bbox_offset`, because the group moves by 16 on Xbox)
          * `mMainMatrix`, `mWheelMatrices`, `mFlyingMatrices`,
            `mWheelMatrixCache`
          * each render-object record, at its own declared size
          * each object's render payload — the DMA chain, the Xbox vertex and
            index buffers, or the GameCube display list
          * the `RwTexture` and `RwRaster` records, and the pixels and palette
            where the raster's own pointers resolve inside the file

        Everything else is carried with a reason: `mFlyingMatrixCache` and
        `mFlyingBBoxes` and `mBoundingHull` are `not-modelled`, `mMainMatrix`
        is `runtime-state`, and the two declared pads are `padding`.
        """
        led = spans_mod.SpanLedger(len(blob), self.name)
        size = len(blob)

        def claim(offset, length, owner, **kw):
            if offset is None or length <= 0:
                return
            if offset < 0 or offset + length > size:
                return
            try:
                led.own(offset, length, owner, **kw)
            except spans_mod.SpanError:
                # An overlap is a real finding and `problems()` reports it; it
                # must not stop the ledger being produced.
                pass

        def claim_ptr(offset, length, owner, **kw):
            """Claim a region a **pointer field** names.

            **Zero is absent, not offset zero** — `rcx.pointers` says so, and
            this rule has now been broken twice at two levels: a null
            `mpUniqueRevCounter` put an 88-byte RwTexture over the file header
            on 202 `.rcf`, and a null `RwRaster.cpPixels` — the normal state
            on Xbox and GameCube, which keep car pixels outside the file --
            claimed a **megabyte** at offset 0 on every Xbox car. Both were
            caught by the ledger and neither would have been caught by a
            reading. A plain `claim()` cannot enforce this, because offset 0 is
            a legitimate place for the header to start.
            """
            if not offset:
                return
            claim(offset, length, owner, **kw)

        def carry(offset, length, owner, reason, detail=""):
            if offset is None or length <= 0 or offset + length > size:
                return
            try:
                led.carry(offset, length, owner, reason=reason, detail=detail)
            except spans_mod.SpanError:
                pass

        if size < HEADER_SIZE:
            return led.seal(reason=spans_mod.NOT_MODELLED,
                            owner="rcx/(truncated)")

        claim(OFF_VERSION, OFF_NUM_MAIN, "rcx/header/scalars",
              grade=provenance.OBS, claim="rcx.header",
              editability=spans_mod.EDITABLE,
              detail="mxVersionNumber, mxLoadedState, munDataSize, "
                     "mrObjectRadius, mrWheelRadii[6]")
        claim(OFF_NUM_MAIN, OFF_TEXTURE - OFF_NUM_MAIN, "rcx/header/hierarchy",
              grade=provenance.OBS, claim="rcx.header",
              editability=spans_mod.DERIVED,
              detail="four counts and the six object-table pointers")
        # `hs` is 16 on the Xbox revision and 0 elsewhere (`XBOX_HEADER_SHIFT`,
        # 2026-11-12). Where it is 0 these are the claims this method has
        # always made; on Xbox the same members are claimed where they are,
        # and the 16 bytes the revision adds are carried, not named.
        hs = getattr(car, "header_shift", 0)
        if not hs:
            claim(OFF_TEXTURE, 8, "rcx/header/texture_ref",
                  grade=provenance.OBS, claim="rcx.header",
                  editability=spans_mod.EDITABLE,
                  detail="mpTexture, mrGlassOpacity")
        else:
            carry(OFF_TEXTURE, 4, "rcx/header/xbox_word_136",
                  spans_mod.NOT_MODELLED,
                  "a word the Xbox revision holds ahead of mpTexture; "
                  "non-zero on every held file, meaning unmeasured")
            claim(OFF_TEXTURE + 4, 4, "rcx/header/texture_ref",
                  grade=provenance.OBS, claim="rcx.header",
                  editability=spans_mod.EDITABLE, detail="mpTexture")
            carry(OFF_TEXTURE + 8, hs - 4, "rcx/header/xbox_words_144",
                  spans_mod.NOT_MODELLED,
                  "three words the Xbox revision adds; zero on 78 of 132 "
                  "held files, meaning unmeasured")
            claim(OFF_GLASS_OPACITY + hs, 4, "rcx/header/mrGlassOpacity",
                  grade=provenance.OBS, claim="rcx.header",
                  editability=spans_mod.EDITABLE, detail="mrGlassOpacity")

        # `maTags` and the fifteen class records are modeled now: the stride
        # and both field roles are the engine's own (`AddRaceCarCoronas` hands
        # `tag+0` to RwV3dTransformPoints and `tag+16` to
        # RwV3dTransformVectors), so these are interpreted rather than carried.
        claim(OFF_TAGS + hs, OFF_TAGS_CLASSES - OFF_TAGS, "rcx/header/maTags",
              grade=provenance.OBS, claim="rcx.tags",
              editability=spans_mod.EDITABLE,
              detail="%d slots x %d bytes" % (TAG_CAPACITY, TAG_STRIDE))
        claim(OFF_TAGS_CLASSES + hs, TAG_CLASS_BYTES,
              "rcx/header/tag_classes",
              grade=provenance.OBS, claim="rcx.tags",
              editability=spans_mod.DERIVED,
              detail="15 RaceCarPointOffset, packed from the tag list")
        carry(OFF_TAGS_CLASSES + hs + TAG_CLASS_BYTES, 2, "rcx/header/mPad16",
              spans_mod.PADDING, "mPad16")

        # The bbox group moves by 16 on Xbox and the fields after it move with
        # it, so everything here is anchored on where the box was found.
        group = OFF_BBOX if car.bbox_offset is None else car.bbox_offset
        shift = group - OFF_BBOX
        claim(group, BBOX_SIZE, "rcx/header/mBBox",
              grade=provenance.OBS, claim="rcx.placement",
              editability=spans_mod.DERIVED, detail="SRCBBox")
        # **Modeled but still not derivable.** `mbBoundingHull` is `1` in
        # every `.rcx` and a four-byte era-correlated constant in every `.rcf`
        # (0x1B1A1918 in the July 2002 prototypes, 0x0B0A0908 from Aug 5 on),
        # so `CarModel` holds it and a writer must carry the value rather than
        # compute it. Interpreted: the model can reproduce it exactly.
        claim(OFF_BOUNDING_HULL_FLAG + shift, 4, "rcx/header/mbBoundingHull",
              grade=provenance.OBS, claim="rcx.header",
              editability=spans_mod.IMMUTABLE,
              detail="selector in .rcx; an unexplained constant in .rcf")
        claim(OFF_NUM_VERTICES + shift, 4, "rcx/header/mnNumVerticesInCar",
              grade=provenance.OBS, claim="rcx.positions",
              editability=spans_mod.DERIVED)
        claim(OFF_UNIQUE_REV_COUNTER + shift, 4,
              "rcx/header/mpUniqueRevCounter",
              grade=provenance.OBS, claim="rcx.header",
              editability=spans_mod.EDITABLE)
        claim(OFF_BSM_TREES + shift, BSM_TREES_BYTES, "rcx/header/mapBSMTrees",
              grade=provenance.OBS, claim="rcx.header",
              editability=spans_mod.IMMUTABLE,
              detail="three sound-model pointers; two live from Aug 5 2002 on")
        carry(OFF_BSM_TREES + shift + BSM_TREES_BYTES,
              OFF_MAIN_MATRIX - (OFF_BSM_TREES + shift + BSM_TREES_BYTES),
              "rcx/header/mnPad32_3", spans_mod.PADDING, "mnPad32_3")

        carry(OFF_MAIN_MATRIX, MATRIX_SIZE, "rcx/header/mMainMatrix",
              spans_mod.RUNTIME_STATE,
              "the engine's world placement; all zero in every shipped file")
        claim(OFF_WHEEL_MATRICES, MATRIX_SIZE * MAX_WHEEL_MATRICES,
              "rcx/header/mWheelMatrices",
              grade=provenance.OBS, claim="rcx.placement",
              editability=spans_mod.EDITABLE, detail="RwMatrixTag[6]")
        claim(OFF_FLYING_MATRICES, MATRIX_SIZE * MAX_FLYING_SLOTS,
              "rcx/header/mFlyingMatrices",
              grade=provenance.OBS, claim="rcx.placement",
              editability=spans_mod.EDITABLE, detail="RwMatrixTag[8]")
        claim(OFF_WHEEL_MATRIX_CACHE, MATRIX_SIZE * MAX_WHEEL_MATRICES,
              "rcx/header/mWheelMatrixCache",
              grade=provenance.OBS, claim="rcx.placement",
              editability=spans_mod.DERIVED,
              detail="a byte-identical copy of mWheelMatrices in every .rcx")
        claim(OFF_FLYING_MATRIX_CACHE, MATRIX_SIZE * MAX_FLYING_SLOTS,
              "rcx/header/mFlyingMatrixCache",
              grade=provenance.OBS, claim="rcx.placement",
              editability=spans_mod.DERIVED,
              detail="cache[i] = mFlyingMatrices[i] for i < mnNumFlyingObjects")
        claim(OFF_FLYING_BBOXES, BBOX_SIZE * MAX_FLYING_SLOTS,
              "rcx/header/mFlyingBBoxes",
              grade=provenance.OBS, claim="rcx.placement",
              editability=spans_mod.DERIVED, detail="SRCBBox[8], one per slot")
        claim(OFF_BOUNDING_HULL, BOUNDING_HULL_SIZE,
              "rcx/header/mBoundingHull",
              grade=provenance.OBS, claim="rcx.header",
              editability=spans_mod.DERIVED,
              detail="verts[384] planes[320] edges[64] + three counts")

        for obj in car.objects:
            claim(obj.record_offset, obj.record_size,
                  "rcx/%s/record" % obj.label(),
                  grade=provenance.OBS, claim="rcx.header",
                  editability=spans_mod.EDITABLE, detail=obj.record_type)
            block = obj.block
            if block is None:
                continue
            if isinstance(block, _IndexedBlock):
                claim(block.vertex_offset,
                      block.vertex_count * block.stride,
                      "rcx/%s/vertices" % obj.label(),
                      grade=provenance.OBS, claim="rcx.renderdata",
                      editability=spans_mod.EDITABLE, detail=block.summary())
                claim(block.index_offset, block.index_count * 2,
                      "rcx/%s/indices" % obj.label(),
                      grade=provenance.OBS, claim="rcx.renderdata",
                      editability=spans_mod.DERIVED)
            elif isinstance(block, _DisplayList):
                claim(block.offset, block.size,
                      "rcx/%s/display_list" % obj.label(),
                      grade=provenance.OBS, claim="rcx.renderdata",
                      editability=spans_mod.EDITABLE, detail=block.summary())
                if obj.kind == "shadow":
                    off, count = block.arrays[gcmesh.SLOT_POSITION]
                    claim(off, count * 6, "rcx/%s/shadow_positions" % obj.label(),
                          grade=provenance.OBS, claim="rcx.renderdata",
                          editability=spans_mod.IMMUTABLE, detail="s16 x3 at 1/4096; native shadow")
            else:
                claim(obj.data_offset, block.size,
                      "rcx/%s/dma" % obj.label(),
                      grade=provenance.OBS, claim="rcx.renderdata",
                      editability=spans_mod.EDITABLE,
                      detail="recorded PS2 DMA chain")

        # Both textures, through `car.textures`. Every extent here is named by
        # a pointer, so every one goes through `claim_ptr`: on Xbox and
        # GameCube the portable `cpPixels` and `palette` may be null; the
        # native extension is a distinct owner, not evidence of absent pixels.
        for ref in car.textures:
            claim_ptr(ref.offset, TEXTURE_RECORD_SIZE,
                      "rcx/texture/%s" % ref.role,
                      grade=provenance.OBS, claim="rcx.header",
                      editability=spans_mod.EDITABLE, detail="RwTexture")
            claim_ptr(ref.raster_offset, RASTER_RECORD_SIZE,
                      "rcx/texture/%s/raster" % ref.role,
                      grade=provenance.OBS, claim="rcx.header",
                      editability=spans_mod.DERIVED, detail="RwRaster")
            claim_ptr(ref.pixels, ref.pixel_bytes,
                      "rcx/texture/%s/pixels" % ref.role,
                      grade=provenance.OBS, claim="rcx.header",
                      editability=spans_mod.EDITABLE, detail=ref.label())
            claim_ptr(ref.palette, ref.palette_entries * 4,
                      "rcx/texture/%s/palette" % ref.role,
                      grade=provenance.OBS, claim="rcx.header",
                      editability=spans_mod.EDITABLE,
                      detail="%d CLUT entries" % ref.palette_entries)

            if car.revision_family == FAMILY_XBOX:
                from ..model import xboxraster
                try:
                    native = xboxraster.descriptor(blob, ref.raster_offset)
                except (ValueError, struct.error):
                    continue
                claim(ref.raster_offset + xboxraster.EXTENSION, 24,
                      "rcx/texture/%s/native_extension" % ref.role,
                      grade=provenance.OBS, claim="rcx.header",
                      editability=spans_mod.IMMUTABLE, detail="RwXboxRasterExtension, read-only")
                claim(native.resource + 4, 4,
                      "rcx/texture/%s/native_data_pointer" % ref.role,
                      grade=provenance.OBS, claim="rcx.header",
                      editability=spans_mod.IMMUTABLE, detail="native resource Data offset")
                claim(native.pixels, native.size,
                      "rcx/texture/%s/native_pixels" % ref.role,
                      grade=provenance.OBS, claim="rcx.header",
                      editability=spans_mod.IMMUTABLE, detail="Xbox native compression%d, read-only" % native.compression)

        return led.seal(reason=spans_mod.NOT_MODELLED,
                        owner="rcx/(unmodelled)")

    # -- outline -------------------------------------------------------------
    def outline(self, car, ctx=None):
        root = OutlineNode(
            "Burnout 2 car model", kind=outline_mod.CONTAINER,
            offset=0, size=len(car.blob), grade=provenance.OBS,
            fields=[("version", "0x%08X" % car.version),
                    ("format version", car.format_version),
                    ("data size", car.data_size),
                    ("object radius", round(car.object_radius, 4)),
                    ("vertices (header)", car.num_vertices),
                    ("vertices (decoded)", car.decoded_vertex_count()),
                    ("main / flying / wheels", "%d / %d / %d"
                     % (car.num_main, car.num_flying, car.num_wheels)),
                    ("glass opacity", round(car.glass_opacity, 3)),
                    ("byte order", "little" if car.endian == "<" else "big")])
        hdr = OutlineNode("RaceCarStreamStructure", kind=outline_mod.LEAF,
                          offset=0, size=HEADER_SIZE, grade=provenance.OBS,
                          detail="memory image; pointer fields are file offsets",
                          # `mBBox` may be absent: `_bbox` probes for it and
                          # reports None rather than presenting whatever those
                          # bytes happen to hold, which is what the Xbox layout
                          # difference used to make it do.
                          fields=[("bbox min", _fmt3(car.bbox[0])
                                   if car.bbox else "not located"),
                                  ("bbox max", _fmt3(car.bbox[1])
                                   if car.bbox else "not located"),
                                  ("bbox record", "+%d" % car.bbox_offset
                                   if car.bbox_offset is not None
                                   else "no candidate offset held one"),
                                  ("wheel radii", _fmt3(car.wheel_radii[:4])),
                                  ("mpTexture", "+%d" % car.texture_offset),
                                  ("mpUniqueRevCounter",
                                   "+%d" % car.rev_counter_offset)])
        root.children.append(hdr)
        for obj in car.objects:
            root.children.append(self._object_node(car, obj))
        return root

    def _object_node(self, car, obj):
        # A shadow object's record is the 16-byte base type, which has no
        # material, mesh id or texture index. Those rows are omitted rather than
        # shown as zero: "absent" and "zero" are different statements about a
        # file, and showing the second for the first is what §2.4 was about.
        fields = [("pipeline", obj.pipeline_name)]
        if obj.mesh_id is not None:
            fields.append(("mesh id", "0x%X" % obj.mesh_id))
        if obj.tex_index is not None:
            fields.append(("texture index", obj.tex_index))
        if obj.material_colour is not None:
            fields.append(("material color", _fmt4(obj.material_colour)))
        fields.append(("record", "%d bytes (%s)"
                       % (obj.record_size, obj.record_type)))
        fields.extend([("render data", "+%d" % obj.data_offset),
                       ("render size", obj.data_size)])
        node = OutlineNode(
            obj.label(), kind=outline_mod.CONTAINER,
            offset=obj.record_offset, size=obj.record_size,
            grade=provenance.OBS, fields=fields)
        if obj.block is None:
            if obj.empty_geometry:
                node.children.append(OutlineNode(
                    "empty front-end wheel", kind=outline_mod.LEAF,
                    grade=provenance.OBS, detail="The record declares zero draw vertices."))
            if obj.undecoded_reason:
                node.children.append(OutlineNode(
                    "render data (not modeled)", kind=outline_mod.RAW,
                    offset=obj.data_offset, size=obj.data_size,
                    grade=provenance.UNK, detail=obj.undecoded_reason))
            return node
        blk = obj.block
        if isinstance(blk, _DisplayList):
            node.children.append(OutlineNode(
                "GX display list", kind=outline_mod.LEAF, offset=blk.offset,
                size=blk.size, grade=provenance.OBS, detail=blk.summary(),
                fields=[("vertices", blk.vertex_count),
                        ("primitive", "GX_DRAW_TRIANGLE_STRIP (0x98)"),
                        ("index stride", "2 bytes -- position only" if obj.kind == "shadow" else
                         "%d bytes -- position, normal, texcoord" % gcmesh.INDEX_STRIDE)]))
            names = {gcmesh.SLOT_POSITION: ("position array", "s16 x3 at 1/4096"),
                     gcmesh.SLOT_NORMAL: ("normal array", "s8 x3 at 1/64"),
                     gcmesh.SLOT_TEXCOORD: ("texcoord array", "s16 x2 at 1/1024")}
            for slot in sorted(blk.arrays):
                off, cnt = blk.arrays[slot]
                label, how = names.get(slot, ("array %d" % slot, ""))
                node.children.append(OutlineNode(
                    label, kind=outline_mod.LEAF, offset=off, size=0,
                    grade=provenance.OBS, detail=how,
                    fields=[("entries", cnt)]))
            return node
        if isinstance(blk, _IndexedBlock):
            # Two buffers, so two child nodes: the hex view syncs on a node's
            # offset and size, and one node spanning both would select a range
            # that is mostly the gap between them.
            data = OutlineNode(
                "vertex buffer", kind=outline_mod.LEAF,
                offset=blk.vertex_offset, size=blk.vertex_count * blk.stride,
                grade=provenance.OBS, detail=blk.summary(),
                fields=[("vertices", blk.vertex_count),
                        ("element", "%d bytes" % blk.stride),
                        ("morph pair", "yes" if blk.stride ==
                         xboxmesh.CAR_STRIDE else "no"),
                        ("normals", "absent" if blk.stride == 12 else "packed 11:11:10")])
            node.children.append(data)
            node.children.append(OutlineNode(
                "index buffer", kind=outline_mod.LEAF,
                offset=blk.index_offset, size=blk.index_count * 2,
                grade=provenance.OBS,
                detail="%d u16 indices, triangle strip with degenerate "
                       "stitching" % blk.index_count,
                fields=[("indices", blk.index_count),
                        ("topology", "strip")]))
            return node
        data = OutlineNode(
            "DMA chain", kind=outline_mod.LEAF, offset=obj.data_offset,
            size=obj.data_size,
            grade=provenance.OBS if blk.exact else provenance.UNK,
            detail=blk.summary(),
            fields=[("tags", len(blk.tags)), ("vif codes", len(blk.codes)),
                    ("unpacks", len(blk.unpacks)),
                    ("consumed", "%d / %d" % (blk.consumed, blk.size)),
                    ("vertices", obj.unique_vertex_count())])
        for i, u in enumerate(blk.unpacks):
            data.children.append(OutlineNode(
                "UNPACK %s" % ps2dma.unpack_name(u.components, u.width),
                kind=outline_mod.LEAF, offset=u.payload_offset,
                size=u.payload_size,
                grade=provenance.OBS if u.components == 3 else provenance.INF,
                fields=[("count", u.num), ("vu address", "0x%03X" % u.addr),
                        ("batch", i)]))
        node.children.append(data)
        return node

    # -- previews ------------------------------------------------------------
    def skin(self, car):
        """The car's own texture as an `ImageTrack`, or None.

        A track is returned only when the raster decodes. A car whose skin is
        named but unreadable reports through `texture_label`, never as a blank
        image — the difference between `listed` and `bound`.
        """
        ref = next((t for t in car.textures if t.role == "skin"), None)
        return self._image(car, ref) if ref is not None else None

    def images(self, car):
        """Every raster the car holds: its skin and its rev counter's dial."""
        tracks = [t for t in (self._image(car, ref) for ref in car.textures)
                  if t is not None]
        skins = [ref for ref in car.textures if ref.role in ("skin", "livery")]
        if len(skins) > 1:
            names = [ref.name for ref in skins]
            for t in tracks:
                if t.label in names:
                    t.paint, t.material = names.index(t.label), names[0]
                    t.title = "Livery %d (%s)" % (t.paint + 1, t.label)
        return tracks

    #: What the note calls each raster.
    ROLE_WORDS = {"skin": "the car's own skin",
                  "livery": "another livery of the same car",
                  "rev_counter": "the car's own rev counter"}

    def _image(self, car, ref):
        """One of the car's rasters, by the platform's own record of it.

        PS2 reads `cpPixels` and `palette`; Xbox the native raster extension
        and its resource's Data pointer; GameCube the native extension's GX
        format and pixel pointer (CMPR on every held car). The portable
        `cpPixels` is null on the last two, which says nothing about whether
        the pixels are in the file.
        """
        name = ref.name or ref.role
        said = self.ROLE_WORDS.get(ref.role, ref.role)
        levels = ()
        try:
            if car.platform == "xbox":
                from ..model import xboxraster
                desc = xboxraster.descriptor(car.blob, ref.raster_offset)
                width, height = desc.width, desc.height
                note = ("Xbox native DXT pixels from RwXboxRasterExtension."
                        "texture -> resource.Data; " + said)
                rgba = lambda: xboxraster.rgba(car.blob, desc)
            elif car.platform == "gc":
                from ..model import gcvehicleraster
                desc = gcvehicleraster.descriptor(
                    car.blob, ref.raster_offset, lambda pointer: pointer)
                width, height = desc.width, desc.height
                note = "GameCube CMPR from the native raster extension; " + said
                rgba = lambda: gcvehicleraster.rgba(car.blob, desc)
            else:
                if not (ref.pixels and ref.palette) or ref.depth not in (4, 8):
                    return None
                from ..model import pixels as px
                width, height = ref.width, ref.height
                note = "%s, read from RwRaster.cpPixels inside this file" % said
                across, down = px.ps2_storage(width, height, ref.depth)
                if ref.pixels + across * down * ref.depth // 8 > len(car.blob):
                    return None
                rgba = lambda: px.ps2_rgba(car.blob, ref.pixels, ref.palette,
                                           width, height, ref.depth)
                levels = preview.ps2_chain(car.blob, ref.pixels, ref.palette,
                                           width, height, ref.depth)
        except (ValueError, struct.error):
            return None
        return preview.ImageTrack(label=name, width=width, height=height,
                                  rgba=rgba, note=note, obj=car, levels=levels)

    def previews(self, car, ctx=None):
        out = {}
        scene = self.scene(car)
        if scene.meshes:
            out[preview.SCENE] = scene
        volumes = self.extents(car)
        if volumes:
            out[preview.EXTENTS] = volumes
        # The skin travels as an image in its own right. A car is one of the
        # few assets that carries its texture inside itself, and until now the
        # Explorer showed the model and the SDK held the pixels without ever
        # putting them on screen.
        tracks = self.images(car)
        if tracks:
            out[preview.IMAGE] = tracks
        return out

    def extents(self, car):
        """`mBBox` and every placement the file states, as drawable volumes.

        This is what remains recoverable when the render data itself is a
        platform pipeline the SDK does not model — which is the state of every
        Xbox and GameCube car, where 26 objects, their roles, their pipelines,
        their placements and the car's own bounding box all decode and not one
        vertex does. Showing nothing there reports the SDK as knowing nothing,
        which is false by a wide margin.

        Every volume here is read from the file. The wheel volumes are sized by
        `mrWheelRadii`, not by a constant chosen to look right, so a car with
        larger rear wheels shows larger rear boxes.

        **A placement marker is emitted only for an object whose render data did
        not decode.** Where the surfaces are there, a box around them adds
        nothing and hides the model it is supposed to describe — the same rule
        `psw.extents` follows, and it needs no platform test: on PS2 every object
        decodes and only `mBBox` is drawn, on Xbox and GameCube none of them do
        and every placement appears.
        """
        out = []
        if car.bbox:
            out.append(preview.VolumeTrack.box(
                "mBBox (car body)", car.bbox[0], car.bbox[1],
                # The array's own name: `classify.RCX_EXTRAS` says what it is.
                role="bbox", grade=provenance.OBS,
                note="the file's own bounding box, at +%d; on PS2 it is exactly "
                     "the AABB of the placed %s objects at this revision"
                     % (car.bbox_offset or OFF_BBOX,
                        " and ".join(bbox_subject(car.version)))))
        for obj in car.objects:
            if obj.block is not None or not obj.undecoded_reason:
                continue                # its surfaces are on screen already,
                                        # or the file gives it none: the wheel
                                        # record of a menu car is empty
            radius = self._marker_radius(car, obj)
            if radius <= 0.0:
                continue
            for n, m in enumerate(car.placements_for(obj)):
                if m is None:
                    continue
                pos = (m[9], m[10], m[11])
                out.append(preview.VolumeTrack.box(
                    "%s%s" % (obj.label(), "#%d" % n if n else ""),
                    tuple(pos[k] - radius for k in range(3)),
                    tuple(pos[k] + radius for k in range(3)),
                    role="%s placement" % obj.kind, grade=provenance.INF,
                    note="the RwMatrixTag this object is drawn with. Its "
                         "translation is recovered; the marker's size is not an "
                         "extent the file states -- %s -- because this object's "
                         "render data is %s"
                         % (self._marker_basis(car, obj),
                            obj.undecoded_reason or "not modeled")))
        return out

    @staticmethod
    def _marker_radius(car, obj):
        if obj.kind == "wheel" and car.wheel_radii:
            return max(car.wheel_radii[:max(car.num_wheels, 1)] or [0.0])
        return car.object_radius * MARKER_FRACTION

    @staticmethod
    def _marker_basis(car, obj):
        if obj.kind == "wheel" and car.wheel_radii:
            return "mrWheelRadii"
        return "a %g fraction of mrObjectRadius" % MARKER_FRACTION

    def scene(self, car):
        """Build a `model.mesh.Scene`. Strip topology is `rcx.strips` [SUP].

        One mesh per render object, then one placement per copy the car draws
        (`rcx.placement`). The wheel mesh is added once and placed four times,
        which is both what the engine does and what an exporter needs in order
        to write four instances of one object rather than four copies of it.

        **Every mesh says which array it came out of** (`srcsdk.object_role`,
        register row RC-V2). `obj.kind` is this codec's own pointer-field name
        -- `main`, `wheel`, `shadow`, `flying` -- and it is exactly what
        `semantics.explorer.classify.RCX_KINDS` is keyed on, so a consumer
        reads a decoded fact instead of classifying anything. Without it every
        one of the 34 meshes on `CLASSIC.RCX` reached a consumer with no role
        at all, was therefore called `visible`, and the **shadow shell** --
        a full car-shaped shell `CRaceCar::DrawShadow` draws in its own pass,
        wider than the body on 16 of 22 cars -- was drawn over the car with no
        switch to take it off. `codecs.tra` and `codecs.bgvmodel` already do
        this; the two that draw Generation 1 geometry did not.

        It rides on `mesh_extras`, the level the other two use, and **not** on
        the placement's: `model.gltf` merges placement nodes by identity and
        transform (`gltf.py:657-664`), so an identity on the placement would
        fold this car's four wheel placements -- one mesh, four `RwMatrixTag`s
        with distinct transforms -- differently from how it folds them now.
        `model/mesh.py:134-146` records what putting identity on the wrong
        level cost the last time. Measured before and after over 132 `.rcx`
        and `.rcf` on three platforms: node count, node transforms, mesh
        buffers, accessors and materials byte-identical; `extras` appear.

        **And which object of that array** (`srcsdk.rcx_index`, RC21): the
        role alone cannot tell `flying[100]` from `flying[101]`, and the
        Blender return route (`tools.rcxreturn`) has to name the one render
        object whose chain it regenerates. Same level, same reason.

        **And how the object is drawn, where the record says** (2026-10-24,
        after glass parts on Burnout 2 cars showed the whole texture sheet):
        `render_state` below. Same level, same reason again.
        """
        scene = mesh_mod.Scene(name="car")
        for obj in car.geometry_objects():
            m = self._mesh(car, obj)
            if not m.vertices:
                continue
            index = scene.add_mesh(m)
            role = {"srcsdk.object_role": obj.kind,
                    RCX_INDEX: int(obj.index)}
            role.update(render_state(obj))
            if obj.kind == "shadow":
                role[TEXTURED] = False
            if is_painted(obj):
                role[PAINTED] = True
            for n, transform in enumerate(car.placements_for(obj)):
                scene.place(index, transform,
                            "%s#%d" % (obj.label(), n) if n else obj.label(),
                            mesh_extras=role)
        return scene

    def appearance(self, car, ctx=None):
        """What this car is supposed to look like.

        The whole of the codec's appearance knowledge, handed up as one semantic
        object. Before this existed the material color lived on a
        `RenderObject`, the skin's name and shape on the model, and the pipeline
        on a third field — so a consumer wanting to know what a car looks like
        had to reach into the codec three times and understand all three.

        Color is `SEMANTIC` because it is authored: measured **identical across
        PS2 and Xbox on 20 of 22 cars**. The raster shape is `PLATFORM` because
        it is not: the same named skin is 512x256 at 8 bpp here, 4 bpp on
        GameCube and 512x512 at 32 bpp on Xbox.
        """
        tex = None
        if car.texture_name:
            tex = appearance_mod.TextureRef(
                car.texture_name, car.texture_width, car.texture_height,
                car.texture_depth,
                appearance_mod.storage_of(car.texture_depth,
                                          compression_read=False),
                source=os.path.basename(getattr(ctx, "source", "") or "")
                       or "this file",
                note="the car's own skin, embedded; pixels not decoded, and no "
                     "compression code was read")
        surfaces, seen = [], set()
        for obj in car.objects:
            key = (obj.pipeline, obj.material_colour)
            if key in seen:
                continue
            seen.add(key)
            extra = []
            if obj.tex_index is not None:
                extra.append(appearance_mod.Property(
                    "texture slot", obj.tex_index,
                    appearance_mod.SERIALISATION,
                    "munTex0Index -- an index into this file's own table"))
            surfaces.append(appearance_mod.Surface(
                name=obj.label(), colour=obj.material_colour, texture=tex,
                pipeline=obj.pipeline_name if obj.pipeline in PIPELINES else "",
                extra=extra))
        notes = []
        if tex is not None:
            notes.append("the skin's pixels are %s and are not decoded"
                         % tex.storage)
        if not any(s.colour for s in surfaces):
            notes.append("no surface carries a material color in this layout")
        return appearance_mod.Appearance(surfaces, notes)

    def _mesh(self, car, obj):
        """One render object → a mesh, under `car_mesh`'s two rules.

        Both rules — the material channel is the car's texture, and a PS2
        car's normals are not published — live in `car_mesh`, because a second
        route builds car geometry from the same bytes and used to state
        neither (register row RC-V14b).
        """
        return _build_mesh(car, obj, name=obj.label(),
                           texture=object_texture(car, obj))


#: How far outside the body box a non-body part may reach before its decode is
#: disbelieved. Four times the body's own half-extent, centered on the origin: a
#: wheel authored in local space sits near zero and a flying part is placed by
#: its slot, so neither is bounded by `mBBox` — but neither is kilometers away
#: either, and a misread buffer is off by orders of magnitude rather than by a
#: factor of four.
_LOOSE_SCALE = 4.0

#: How much of a buffer must land inside its expected volume before that stride
#: is accepted. **Measured, not chosen:** at 0.99 the Xbox cars separate cleanly
#: -- 22 of 22 wheels fit only 24, 185 of 188 bodies fit only 40 — while at
#: 0.90 every wheel also passed at 40 and was silently mis-read. See
#: `HEURISTIC_REGISTER.md` H13.
STRIDE_THRESHOLD = 0.99


def _position_quantum(car, objects):
    """The smallest position step this car's representation can express.

    Zero for float32 positions, `1/4096` where a display list stores s16 in the
    engine's 12.4 fixed point. Read from the block type rather than from the
    platform, for the same reason everything else here is.
    """
    for obj in objects:
        if isinstance(obj.block, _DisplayList):
            return 1.0 / gcmesh.POSITION_SCALE
    return 0.0


def _loose_bounds(bbox):
    """A generous box for parts `mBBox` does not bound. None when there is no
    box to scale, in which case the caller falls back to a finite-float test."""
    if not bbox:
        return None
    inf, sup = bbox
    reach = max(max(abs(v) for v in inf), max(abs(v) for v in sup))
    r = reach * _LOOSE_SCALE
    return ((-r, -r, -r), (r, r, r))


def _car_materials(texture):
    """The material list of a car mesh. The rule is `car_mesh`'s; this is the
    one expression of it, so the three builders cannot disagree about it."""
    return [texture] if texture else []


#: The glTF extra naming which render object of its array a mesh is. Read by
#: `blender.sceneread` (restated there across the add-on's process boundary)
#: and by `tools.rcxreturn`.
RCX_INDEX = "srcsdk.rcx_index"

#: `mxMeshID`'s low bits: a painted surface, and the two kinds of glass.
MESH_ID_PAINTED = 0x0001
MESH_ID_GLASS = 0x0300


def is_painted(obj):
    """Is this one of the objects `SetAndRebuildColour` writes the color to?

    The engine's own rule (2002-08-05 prototype, 0x239460): the first main
    object always, and every flying object whose mesh id has bit 0. The color
    goes into the object's material color as `channel / 255 * 1.1`, and the
    files ship those same objects at (1.1, 1.1, 1.1) — white, before a color
    is chosen.
    """
    return ((obj.kind == "main" and obj.index == 0)
            or (obj.kind == "flying"
                and bool((obj.mesh_id or 0) & MESH_ID_PAINTED)))
#: GS `PRIM` bit 4, texture-mapping enable. `0x5C` (textured, blended
#: triangle strip) sets it, `0x4C` (the same, untextured) does not.
GIF_PRIM_TME = 0x10


def render_state(obj):
    """`{MATERIAL_COLOUR: (r, g, b, a), TEXTURED: bool}` for one render object,
    holding only what its record states. **The fix for Burnout 2 glass.**

    The windows of a Burnout 2 car showed the whole texture sheet. Measured over every `.rcx`/`.rcf` under the 18 held
    Burnout 2 PS2 builds (464 files, 13 builds; the program's
    `stagec/viewerfix/census_rcx_glass*.py`): **726 of 726** render objects
    whose `mxMeshID` carries a glass bit (`0x100` or `0x200`,
    `SCENE_SEMANTICS_VALIDATION.md` E15) have GIF prim `0x4C` — `TME` clear,
    drawn untextured — and no other object has a prim without `TME`. 686 are
    `main` objects with `mMaterialColour = (0, 0, 0, alpha)` (alpha < 1 on
    683; on every `0x100` one alpha equals the car's `mrGlassOpacity`), and 40
    are `flying` lamp lenses at `(1, 1, 1, alpha < 1)`. Their UV0 is not a
    lookup the game makes: 196 of the glass objects span the whole sheet,
    which is exactly what the viewport drew. So the record already says how
    the glass looks; the scene dropped it.

    **PS2.** `munGIFTagPrim` states the prim, so `TEXTURED` is its `TME` bit
    and the colour is the draw's. A record whose prim word is **0** (all 464
    PS2 wheel objects, and only they) states neither —
    `VEHICLE_DESIGN_LANGUAGE.md` §12 excludes those records' colour for the
    same reason — so nothing is emitted.

    **Xbox** keeps the same words after its colour at +20, so the rule above
    is the same one. Only `main`/`flying` records carry them: an Xbox wheel
    record holds a denormal there (1.4e-45, measured), which is not a colour.
    **GameCube** names its color and mesh id in a separate material row
    (`_gc_materials`) and has no prim, so its glass is known by the glass bits
    of the id, which are set on exactly the objects PS2 draws untextured.

    What a consumer does with the two is its own business; the viewport
    draws an untextured object in its colour and uses the alpha as opacity.
    """
    out = {}
    colour = getattr(obj, "material_colour", None)
    prim = getattr(obj, "gif_tag", None)
    if colour is None:
        return out
    if prim is not None:
        if not prim:
            return out
        out[TEXTURED] = bool(prim & GIF_PRIM_TME)
    elif obj.kind == "wheel" or obj.kind == "shadow":
        return out
    elif (obj.mesh_id or 0) & MESH_ID_GLASS:
        out[TEXTURED] = False
    out[MATERIAL_COLOUR] = tuple(float(c) for c in colour[:4])
    return out


def object_texture(car, obj):
    """The texture one render object samples: the car's, or none for a shadow
    blob, which the game draws in a flat color. Both routes `car_mesh` names
    ask here."""
    return "" if obj.kind == "shadow" else car.texture_name or ""


def car_mesh(blob, block, endian="<", name="mesh", texture=""):
    """One **PlayStation 2** car render object → a `mesh.Mesh`, under the two
    rules a `.rcx`/`.rcf` mesh answers to. **Public because two routes build
    car geometry and both must read the same rules** (register row RC-V14b):
    this codec's `_build_mesh`, and `semantics.explorer.build._project_rcx`,
    which projects the same bytes into the semantic scene the incumbent's 3D
    View, `diagnostics.diagnose_scene` and `cli.py` read. Measured 2026-09-06
    on `RACECARS/CLASSIC/CLASSIC.RCX`, the two routes agreed on 7,268
    positions and 4,682 triangles, object for object, and disagreed on
    **5,781 normals** and on **28 of 28 material names** — the two values
    below, which one route applied and the other did not.

    **1. A PS2 car's normals do not describe its surface, so they are not
    claimed.** Measured 2026-08-03 by taking each vertex's supplied normal
    against the average geometric normal of the faces touching it:

        track  `.psw`   mean dot = +0.970   over    170 vertices
        car    `.rcx`   mean dot = +0.203   over  5,687 vertices

    +1.0 means the normals describe that surface; 0.0 means they are
    unrelated. The world pipeline is right and the car pipeline is not.

    It is not a framing error and not a sign error. The array is the
    documented one (VU address 8, V4-8, 48 elements per 64-vertex batch, the
    stride `_normals` derives), every vector comes back unit length
    (0.988..1.000, mean 0.995), and no index offset from -4 to +4 improves the
    correlation — all of them score ~0.08 on the worst mesh. So the bytes
    decode cleanly and mean something other than the base pose's normals.
    `NORMAL2_VU_ADDRESS = 15` and the Xbox car's 40-byte vertex is a **morph
    pair**, so the likeliest reading is that one of these arrays belongs to
    the damaged pose — unproven, and deliberately not guessed at here.

    **Correction, 2026-10-06 (RC23 byte audit, F9).** The +0.203 was
    measured under the strip-winding rule of its day, which ran a winding
    alternation *through* a suppressed kick. Generation 1 ends the run there
    (`ps2mesh.adc_ends_strip`), and under that rule the same normals meet
    the surface at mean +0.85 (audit) and +0.80 over the 44 NTSC-U retail
    models (*rc23/evidence/normals/NORMALS.json*, area-weighted, per batch).
    So the normals do describe the base pose, loosely, and they are not the
    damaged pose's. The writer now treats them as real: a reshape turns each
    with its surface (`tools.vehiclegen._turn_normals`). The export still
    omits them: Blender derives its shading from the faces, and the
    paragraph below is why an absence was chosen over values that shade
    worse than derived ones; that choice was not re-measured.

    **Exporting them is worse than exporting nothing**, and that was settled
    by rendering rather than by argument: the same car imported into Blender
    shades in hard black zig-zag bands across the roof, bonnet and doors with
    these normals, and shades correctly with the `NORMAL` accessor removed --
    because the *winding* is right, so a consumer that derives normals from
    geometry gets the correct answer. `model.gltf` omits the accessor when a
    mesh has none, and the viewport flat-shades from face winding, so both
    frontends already do the right thing with an honest absence.

    **2. The material is the car's texture, and a pipeline name is not one.**
    `obj.pipeline_name` is render state. Passing it as the material made every
    car export a slot named `PRELITWORLD` that could never resolve to an
    image: `resolve.material_bindings` reported it `missing`, and an artist
    opening the model finds a second material slot bound to nothing.
    `codecs/psw.py` reached the same conclusion for streamed worlds and passes
    no materials at all. The pipeline stays available as `obj.pipeline_name`
    and reaches the `Appearance` model, which is where render state belongs.

    Strip topology and array roles belong to `model.ps2mesh`, not here: `.psw`
    and `.pss` reach the same PS2 packets by another route.
    """
    built = ps2mesh.build_mesh(blob, block, endian, name=name,
                               materials=_car_materials(texture))
    if built is not None and built.normals:
        built.normals = []
    return built


def _build_mesh(car, obj, name="mesh", texture=""):
    """One render object → a `mesh.Mesh`, whichever representation it holds.

    **The only place this codec chooses a mesh builder.** `_mesh` and
    `_placed_bounds` both go through it, because the moment two call sites make
    that choice independently they can disagree — and the second one, in the
    placement oracle, is exactly where a disagreement would be hardest to see.

    The PS2 branch is `car_mesh`, which is also what the semantic projector
    calls; the two console branches keep their own builders and share the
    material rule through `_car_materials`. **Their normals are left alone**:
    the +0.203 measurement is the PS2 car pipeline's, and stripping a Xbox or
    GameCube car's normals on the strength of it would be a claim nothing
    here has measured.
    """
    if obj.kind == "shadow" and car.revision_family == FAMILY_XBOX:
        b = obj.block
        return carshadow.build(carshadow.xbox(car.blob, b.vertex_offset,
                               b.index_offset, b.index_count), name)
    if obj.kind == "shadow" and car.revision_family == FAMILY_GC:
        b = obj.block
        poff, pcount = b.arrays[gcmesh.SLOT_POSITION]
        return carshadow.build(carshadow.gamecube(car.blob, b.offset, b.size,
                               poff, pcount, b.vertex_count), name)
    if isinstance(obj.block, _DisplayList):
        b = obj.block
        return gcmesh.build_mesh(car.blob, b.offset, b.size, b.arrays,
                                 car.endian, name=name,
                                 materials=_car_materials(texture),
                                 widths=b.widths, scales=b.scales)
    if isinstance(obj.block, _IndexedBlock):
        b = obj.block
        # B2 Xbox car bodies and wheels have distinct named vertex elements.
        layout = {xboxmesh.CAR_STRIDE: "car40", 24: "wheel24"}.get(b.stride)
        if layout is not None:
            return xboxmesh.build_layout_mesh(car.blob, b.vertex_offset, b.index_offset,
                                              b.index_count, layout, name=name,
                                              materials=_car_materials(texture))
        return xboxmesh.build_mesh(car.blob, b.vertex_offset, b.index_offset,
                                   b.index_count, b.stride, name=name,
                                   materials=_car_materials(texture))
    return car_mesh(car.blob, obj.block, car.endian, name=name,
                    texture=texture)


def _scale_of(m):
    """Length of a transform's `right` row — the wheel's authored scale."""
    return (m[0] * m[0] + m[1] * m[1] + m[2] * m[2]) ** 0.5


def _placed_bounds(car, objects):
    """World AABB of these objects with their placements applied."""
    lo = [float("inf")] * 3
    hi = [float("-inf")] * 3
    for obj in objects:
        pts = _build_mesh(car, obj).vertices
        for t in car.placements_for(obj):
            for v in pts:
                w = mesh_mod.transform_point(t, v)
                for k in range(3):
                    lo[k] = min(lo[k], w[k])
                    hi[k] = max(hi[k], w[k])
    return tuple(lo), tuple(hi)


def _matrix(blob, endian, offset):
    """One `RwMatrixTag` as a 4x3 transform, or None if it is all zeros.

    All-zero is how an unused slot and an unwritten runtime field both look,
    and both must not be applied — a zero matrix collapses its mesh to a
    point. Returning None keeps "absent" distinguishable from "identity".
    """
    if offset + MATRIX_SIZE > len(blob):
        return None
    right = struct.unpack_from(endian + "3f", blob, offset)
    up = struct.unpack_from(endian + "3f", blob, offset + 16)
    at = struct.unpack_from(endian + "3f", blob, offset + 32)
    pos = struct.unpack_from(endian + "3f", blob, offset + 48)
    if not any(right) and not any(up) and not any(at):
        return None
    return mesh_mod.from_rw_basis(right, up, at, pos)


def _matrices(blob, endian, offset, count):
    return [_matrix(blob, endian, offset + i * MATRIX_SIZE)
            for i in range(count)]


def _bounding_hull(blob, endian):
    """`BoundingHull` at +5440: verts[384], planes[320], edges[64], 3 counts.

    784 bytes, and every extent comes from the declared type rather than from
    a gap: 384 + 320 + 64 + 12 = 780, then 4 bytes of tail padding.
    """
    o = OFF_BOUNDING_HULL
    if o + BOUNDING_HULL_SIZE > len(blob):
        return None
    nv, ne, npl = struct.unpack_from(endian + "3i", blob, o + 768)
    return {"verts": blob[o:o + 384], "planes": blob[o + 384:o + 704],
            "edges": blob[o + 704:o + 768],
            "num_verts": nv, "num_edges": ne, "num_planes": npl}


def derive_tag_classes(tags, classes):
    """The fifteen `RaceCarPointOffset` records a writer must emit.

    **Derived, not carried.** The used slots pack contiguously from 0 with no
    gaps, so given which tags belong to which class the run boundaries follow.
    The SDK does not yet hold that assignment — the file states only the
    ranges — so this reproduces them *from the ranges it read*, which is what
    lets a round trip check the packing rather than assume it.

    Two facts make it a derivation rather than a transcription, and both are
    measured over 404 PS2 files:

      * the used slots tile `[0, n)` — **no gaps, no overlaps, 404 of 404**
      * the classes pack in `TAG_LAYOUT_ORDER`, which is **not** the struct's
        declaration order

    So a writer needs only *which tags belong to which class*; the counts are
    the run lengths and the offsets are the running sum.

    Returns `[(name, count, offset)]` in `TAG_CLASSES` (declaration) order,
    because that is the order the fifteen records are stored in.
    """
    counts = dict((c.name, c.count) for c in classes)
    offset = {}
    cursor = 0
    for name in TAG_LAYOUT_ORDER:
        n = counts.get(name, 0)
        if n > 0:
            offset[name] = cursor
            cursor += n
    return [(c.name, c.count, offset.get(c.name, -1)) for c in classes]


def _fmt3(v):
    return "(" + ", ".join("%.3f" % x for x in v) + ")"


def _fmt4(v):
    return "(" + ", ".join("%.2f" % x for x in v) + ")"
