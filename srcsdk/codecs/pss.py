"""srcsdk.codecs.pss — Burnout 2's static world (`.pss`).

The half of a track that does not stream. Materials and textures, the sky, the
backdrops behind the skyline, water, chevrons, the props that can be knocked
over, the ambient sound emitters — and the index that says how the *other*
half, the `.psw` streamed world, is cut into units.

Found by following the executable:

  * `CStaticWorld::Setup(char *lpacPSSFilename)` (Aug 5, `0x00243DC0`) hands
    the filename straight to `CAsyncLoadManager::QueueLoadRequest` with
    `gB2PSSBuffer` (`0x00980000`) and a size of `0x780000`. Nothing parses the
    file: it is read whole into a fixed buffer.
  * `CStaticWorld::Reset` then stores that buffer address into `this + 8`,
    which the DWARF types as `PSSStaticWorld *`. **The file is a memory image
    of `PSSStaticWorld` at offset 0**, exactly as `.rcx` is one of
    `RaceCarStreamStructure`.
  * There is no fixup pass, and there does not need to be one: the buffer
    address is a link-time constant, so the tool baked **absolute addresses**
    into the file. Retail's buffer is `0x009A8000` — confirmed twice over, by
    the three `lui/addiu` pairs forming it in the retail image (`0x00255B34`
    writes it to `this + 8`) and, independently, by solving for the only
    page-aligned base that puts every pointer inside the file.
  * `CStaticWorld::FixupPSSBuffer` (`0x00243B60`) is not relocation. It walks
    the materials and copies each one's VU microcode, VIF offset and update /
    setup callbacks out of the `GsPS2Pipeline` its `mxProperties` bits select.

`PSSStaticWorld` (448 bytes, from the Aug 5 DWARF) is read field-for-field;
nothing here is inferred from byte patterns. The version word is `0xB230____`
with a platform in the low half — PS2 `0x16`, Xbox `0x08`, GameCube `0x07` --
and GameCube writes the identical structure big-endian.

**What the file proves about itself.** `mnNumOriginalHulls` and
`mapStreamSeekOffsets1P` describe the sibling `.psw` completely: 78 records for
`APTL`, contiguous, no gaps, summing to 11,220,992 bytes — the streamed
world's exact length. Two files written by different code paths agreeing to the
byte is the strongest evidence available without running the game.

Platform reach is decided by the data, not by a flag. PS2 and GameCube resolve
to a single page-aligned base from the bounds alone; on Xbox many bases fit the
bounds, and the rasters' self-pointers elect one (`_vote_base`). Its render
objects are Direct3D resources in records of their own, which `codecs.pssxbox`
reads (2026-12-23); the header, the textures, and the materials are read here.
"""
import collections
import struct

from .base import Codec, register
from . import b1gcstatic, gcstatic
from ..bin import ps2dma
from ..bin.binio import BinaryError, OutOfBounds
from ..core import outline as outline_mod
from ..core import spans as spans_mod
from ..core import preview, provenance
from ..core.outline import OutlineNode
from ..model import gsstate
from ..model import mesh as mesh_mod
from ..model import ps2mesh
from ..model import rwinstance
from ..validate.framework import Checker
from ..core.counts import counted, plural

MAGIC16 = 0xB230                 # high half of mxPSSVersionNumber
HEADER_SIZE = 448                # sizeof(PSSStaticWorld)
PAGE = 0x1000                    # the load buffer is page aligned

# PSSStaticWorld, from the Aug 5 DWARF.
OFF_VERSION = 0
OFF_NUM_MATERIALS = 4
OFF_NUM_ANIM_MATERIALS = 8
OFF_MATERIALS = 12
OFF_NUM_TEXTURES = 16
OFF_TEXTURES = 20
OFF_NUM_INSTANCES = 24
OFF_INSTANCES = 28
OFF_NUM_LIT_INSTANCES = 32
OFF_LIT_INSTANCES = 36
OFF_NUM_PROP_OBJECTS = 40
OFF_PROP_OBJECTS = 44
OFF_PROP_BBOXES = 48
OFF_PROPS = 52
OFF_SKY = 56
OFF_NUM_OPAQUE_BACKDROPS = 60
OFF_OPAQUE_BACKDROPS = 64
OFF_NUM_TRANS_BACKDROPS = 68
OFF_TRANS_BACKDROPS = 72
OFF_NUM_WATER = 76
OFF_WATER = 80
OFF_NUM_CHEVRONS = 84
OFF_CHEVRONS = 88
OFF_NUM_ORIGINAL_HULLS = 92
OFF_SEEK_1P = 96
OFF_SEEK_2P = 100
OFF_TOTAL_CORONAS = 104
OFF_WEATHER = 112                # PSSSceneInformation[3] — off / min / max
OFF_LIGHT_DIRECTION = 400
OFF_SUN_PROPERTIES = 416
OFF_SUN_TEXTURE = 420
OFF_SUN_RADIUS = 424
OFF_ALT_SKY_TEXTURE = 428
OFF_PROPS_BACKUP = 432
OFF_SOUND_OBJECTS = 436
OFF_NUM_SOUND_OBJECTS = 440

MATERIAL_SIZE = 64               # sizeof(PSSMaterial) — PS2 and GameCube

#: What a material is called when it **declares that it has no texture** --
#: `mpTexture == 0` and `mnNumTextures == 0`, both fields agreeing.
#:
#: **This is a declaration, not a gap, and the distinction is the whole point
#: of the prefix.** It is deliberately *not* `psw.UNBOUND_PREFIX`: that one
#: marks a mesh the PVS does not select, where an identity exists and binding
#: it is what is withheld. Here the file states the surface samples nothing at
#: all, and the two must not read alike to a consumer.
#:
#: **Measured over every `.pss` in the corpus — 591 files, all three
#: platforms** — and `mpTexture` falls in exactly two classes with nothing in
#: between:
#:
#:     platform   resolves   null   dangling
#:     ps2          44,881    600          0
#:     xbox         11,774    168          0
#:     gc            8,768    128          0
#:
#: **The zero in the third column is what licenses this name off PS2.** A null
#: pointer is a *declaration*; a pointer that names a texture this reader
#: cannot find would be a *decode gap*, and calling the second one "untextured"
#: would dress a defect as a fact about the art. The distinction is worth
#: keeping even though nothing in the corpus currently exercises it, because
#: Xbox `.pss` material pointers were misread once already
#: (`test_goldenworld.MaterialLayoutTests`) and that is exactly the shape a
#: future misread would take. `material_names` therefore tests `texture == 0`
#: and not "did not resolve".
#:
#: On the 30 Burnout 2 NTSC-U retail PS2 worlds specifically the split is
#: **4,390 name a texture and 64 carry a null pointer**, and those 64 are drawn
#: by 951 of the 42,663 streamed meshes.
#:
#: **Why they must be named at all.** `material_names()` returned `""` for
#: these, `model.export.material_names` drops a falsy name, and the primitive
#: reached glTF with no material — so Blender drew it with `DefaultMaterial`
#: white and the mesh's own `COLOR_0` and declared `alphaMode` were both lost.
#: That is the identical failure `UNBOUND_PREFIX` was created for in T442, one
#: cause further along: an untextured surface presenting as a failed import.
#: It stayed invisible because APTL — the golden world, and the track every
#: material sprint was measured on — has only **12 such meshes of 2,244**,
#: all small. `FWYL` has **72**, and 52 of them are the freeway's power line
#: spans: dark gray (44,44,44) ribbons that the GS draws with the subtractive
#: blend `Cd - Cs*As`, which is how this engine draws a wire against the sky.
#: At 34% gray they read as cable; as untextured white they are opaque sheets
#: across the whole track, which is how they were reported.
#:
#: The name carries the **slot**, because that is this material's only
#: identity — it names no texture to be called after, and two untextured
#: slots in one world may declare different render state (FWYL's 65 and 116
#: are `OPAQUE`, its 137 is `BLEND`), so one shared label would merge them.
UNTEXTURED_PREFIX = "untextured:"


#: What a material is called when it **names a texture and this reader cannot
#: find it** — `mpTexture != 0` and the pointer is not in `texture_by_pointer`.
#:
#: **Nothing in the corpus produces this**: 0 of 65,423 materials across 591
#: `.pss` files on all three platforms (see `UNTEXTURED_PREFIX` for the table).
#: It exists so that the day one does, it says *the join failed here* rather
#: than borrowing `untextured:`, which would report a decode gap as a
#: statement about the art — and rather than falling back to `""`, which is
#: the empty name that hid 951 meshes until 2026-09-01. A case that cannot
#: currently happen still needs a name that would be true if it did.
UNRESOLVED_PREFIX = "unresolved:"


def untextured_material_name(index):
    """The stated name for a material that declares it samples no texture.

    Positional, so it is stable across runs and unique within a world; see
    `UNTEXTURED_PREFIX` for why the slot rather than a texture name.
    """
    return "%smaterial[%d]" % (UNTEXTURED_PREFIX, index)


def unresolved_material_name(index):
    """The stated name for a material whose `mpTexture` did not resolve."""
    return "%smaterial[%d]" % (UNRESOLVED_PREFIX, index)

#: **`PSSMaterial` has two layouts, and the difference is the render state at
#: the front.** The docstring on `Material` already said `+0`/`+8` are the
#: platform's precomputed render state and are not the same field everywhere;
#: what nobody had measured is that Xbox also gives that block **four more
#: bytes**, which shifts every field after it and shortens the record overall.
#:
#:      field            PS2/GC   Xbox
#:      render state     +0..12   +0..16
#:      mxProperties     +12      +16
#:      mpTexture        +16      +20
#:      specularity      +20      +24
#:      glossiness       +24      +28
#:      mnNumTextures    +28      +32
#:      anim rate        +32      +36
#:      sizeof           64       52
#:
#: Solved on `APTL.PSS`, and then confirmed field by field against the PS2 copy
#: of the same track: the **`mxProperties` histograms are equal**, not merely
#: similar (`{0x80000000: 57, 0x20000000: 19, 0x1000000: 16, ...}` on both);
#: `mnNumTextures` is `{1: 146, 0: 2, 17: 1}` on both; the anim rates are
#: `{0.0: 147, 0.0333: 1, 4.0: 1}` on both; and the two materials with a null
#: `mpTexture` are at **the same indices** on both. That is the same authored
#: data read correctly, not a layout that happens to fit.
MaterialLayout = collections.namedtuple(
    "MaterialLayout", "name size state properties texture specularity "
                      "glossiness num_textures anim_rate")

MATERIAL_PS2 = MaterialLayout("PS2/GameCube", 64, 12, 12, 16, 20, 24, 28, 32)
MATERIAL_XBOX = MaterialLayout("Xbox", 52, 16, 16, 20, 24, 28, 32, 36)

#: Ordered so the long-standing layout is tried first and wins ties. A file
#: that matches neither keeps `None` and reports it, rather than being read
#: through whichever fits better.
MATERIAL_LAYOUTS = (MATERIAL_PS2, MATERIAL_XBOX)
# Both DWARF-proven and independently corroborated by the Xbox executable's own
# stores in RwRasterCreate (SDK_AUDIT.md, XBOX_TEXTURE_PIPELINE.md 2.3). Named
# so the reader and the span ledger cannot disagree about a record's extent.
TEXTURE_SIZE = 88                # sizeof(RwTexture)
RASTER_SIZE = 52                 # sizeof(RwRaster)
SCENE_INFO_SIZE = 96             # sizeof(PSSSceneInformation)
WEATHER_STATES = 3               # ePSS_WEATHER_OFF / _ON_MIN / _ON_MAX
SOUND_OBJECT_SIZE = 32           # sizeof(PSSAmbientSoundObject)
STREAM_LOCATION_SIZE = 8         # sizeof(PSSStreamLocation)
INSTANCE_INFO_SIZE = 8           # sizeof(PSSInstanceInfo)
MATRIX_SIZE = 64                 # sizeof(RwMatrixTag)
#: `sizeof(B2PropObject)` — the same 64 bytes as an `RwMatrixTag`, because it
#: *is* one with Criterion's own fields written into the slots RenderWare
#: leaves as padding: `mnPropObjectID` at +44 and `mnPropLTMArrayIndex` at +60.
#: Those two make a placement self-describing, which is what lets the walk
#: below be checked rather than assumed.
PROP_OBJECT_SIZE = 64
OFF_PROP_OBJECT_ID = 44
OFF_PROP_LTM_INDEX = 60

#: **`B2PropObject`, field for field, as the Aug 5 2002 DWARF declares it.**
#: All eight members, 64 bytes, nothing carried as padding — which is what
#: makes the writer able to state, per field, whether it may be authored.
#: Reproduced here rather than derived at run time because the writer must be
#: able to refuse a field on a build with no debug information.
#:
#:     +0   mRight                     RwV3d      basis, authored
#:     +12  mMatrixFlagsDONOTTOUCH     RwUInt32   0x00020003 on 2,441 of 2,441
#:     +16  mUp                        RwV3d      basis, authored
#:     +28  mrCollisionWorldIntensity  RwReal     7 values; varies within a type
#:     +32  mAt                        RwV3d      basis, authored
#:     +44  mnPropObjectID             RwInt32    == the mpProps[] index, 2441/2441
#:     +48  mPos                       RwV3d      position, authored
#:     +60  mnPropLTMArrayIndex        RwUInt32   == the slot, 2441/2441
OFF_PROP_RIGHT = 0
OFF_PROP_MATRIX_FLAGS = 12
OFF_PROP_UP = 16
OFF_PROP_INTENSITY = 28
OFF_PROP_AT = 32
OFF_PROP_POS = 48

#: The value `mMatrixFlagsDONOTTOUCH` carries in every corpus placement --
#: `rwMATRIXTYPEORTHONORMAL | rwMATRIXINTERNALIDENTITY`, 0x00020003. Measured
#: constant on **2,441 of 2,441**, and it is *not* a description of the data:
#: the basis is orthogonal and carries a uniform scale of 1.0, 1.048, 1.112 or
#: 1.204, so the word claims orthonormality the records do not have. That is
#: Criterion's, the member name says what to do about it, and a writer that
#: "corrected" it would change what RenderWare believes it may skip.
PROP_MATRIX_FLAGS = 0x00020003
BBOX_SIZE = 32                   # sizeof(SRCBBox)
RENDER_OBJECT_SIZE = 16          # sizeof(GsPS2RenderObject)
CHEVRON_SIZE = 40                # sizeof(GsPS2RenderObjectChevron)
CHEVRON_OBJECTS = 2              # maChevrons is 32 bytes of render objects
#: `mabChevronExists` — `RwBool[2]` at +32, so **eight bytes and not two**.
#: `RwBool` is `RwInt32`; reading the array as `u8[2]` takes slot 1's flag from
#: byte 1 of slot 0's, which is `0x00` for every true value a little-endian
#: build can write.
CHEVRON_EXISTS = 32

# The Aug 5 DWARF sizes GsPS2RenderObjectInstance at 32; retail writes 48. The
# stride is therefore *solved* per file rather than assumed — see _solve_stride.
INSTANCE_STRIDE_CANDIDATES = (48, 32, 96)

# The pointer fields, so a base can be solved from all of them at once.
POINTER_OFFSETS = (
    OFF_MATERIALS, OFF_TEXTURES, OFF_INSTANCES, OFF_LIT_INSTANCES,
    OFF_PROP_OBJECTS, OFF_PROP_BBOXES, OFF_PROPS, OFF_SKY,
    OFF_OPAQUE_BACKDROPS, OFF_TRANS_BACKDROPS, OFF_WATER, OFF_CHEVRONS,
    OFF_SEEK_1P, OFF_SEEK_2P, OFF_SUN_TEXTURE, OFF_ALT_SKY_TEXTURE,
    OFF_PROPS_BACKUP, OFF_SOUND_OBJECTS)

#: Burnout 1's static world. Same word, same shape — a 16-bit magic and a
#: 16-bit revision — with the title's own magic. **Read since 2026-08-04**;
#: this constant said "for recognition only" until then.
MAGIC16_BURNOUT1 = 0xF00D

#: Generation 0's `PSSHeaderTag`, straight out of Burnout 1's DWARF. 2048
#: bytes, and every field named by Criterion.
#:
#: The whole structure is a **relocated memory image**, exactly like the
#: Generation 0 `.psw`: word 0 is the version, word 1 is the file's own size,
#: and every remaining word is an absolute EE pointer. There is no table of
#: materials, no instance array and no seek table — the things Generation 1's
#: `.pss` is almost entirely made of. Generation 0 keeps *scenery and
#: atmosphere* here and nothing else, which is why none of the Burnout 2
#: reader could be pointed at it.
B1_HEADER_SIZE = 2048
B1_OFF_VERSION = 0
B1_OFF_FILE_SIZE = 4
B1_OFF_SKY_CLUMP = 8
B1_OFF_SKYS_CLUMP = 12
B1_OFF_CHEV_CLUMP = 16
B1_OFF_SUN_TEXTURE = 20
B1_OFF_ENVMAPS = 24
B1_NUM_ENVMAPS = 16
B1_OFF_FOG_COLOUR = 88
B1_OFF_FOG_START = 92
B1_OFF_FOG_END = 96
B1_OFF_FOG_END_INTENSITY = 100
B1_OFF_AMB_COLOUR = 104
B1_OFF_DIR_COLOUR = 108
B1_OFF_DIR_PITCH = 112
B1_OFF_DIR_HEADING = 116
B1_OFF_SUN_RADIUS = 120
B1_OFF_SUN_COLOUR = 124
B1_OFF_MIN_COL_INTENSITY = 128
B1_OFF_WATER_CLUMP = 132

#: The header's pointer slots, in declaration order, with the names Criterion
#: gave them. Kept as data so the walk, the outline and the ledger cannot
#: disagree about which slots exist.
B1_CLUMPS = (("sky", B1_OFF_SKY_CLUMP), ("sky_s", B1_OFF_SKYS_CLUMP),
             ("chevrons", B1_OFF_CHEV_CLUMP), ("water", B1_OFF_WATER_CLUMP))

#: **One concept must not reach a scene under two spellings.** `model.gltf`
#: groups placements by the word before the bracket, so a Generation 0
#: `chevrons[0]` beside a Generation 1 `chevron[0]` would be two role groups
#: for the object Criterion named once. The *model* keeps each generation's own
#: field name — `_B1Clump.name` is `pChevClump`'s — and only the **scene
#: label** is normalized, here, where the two vocabularies meet.
#:
#: `sky_s` is deliberately not mapped onto `backdrop`: `pSkySClump` and
#: `mpOpaqueBackdrops` are both world-space scenery and nothing measured says
#: they are the same array, so they keep separate roles.
B1_SCENE_ROLE = {"chevrons": "chevron"}

#: `RwTexture` is **96 bytes in Generation 0 and 88 in Generation 1** — the
#: three `RwTextureFilterMode`/`RwTextureAddressMode` members are separate
#: words here and packed into one later. Read from each build's own DWARF; a
#: shared constant would mis-read one of them.
B1_TEXTURE_SIZE = 96
B1_TEXTURE_NAME = 16
B1_TEXTURE_MASK = 48

#: `RpClump` 32, `RpAtomic` 112, `RpGeometry` 80 — Burnout 1's DWARF.
B1_CLUMP_ATOMIC_LIST = 8
B1_ATOMIC_IN_CLUMP_LINK = 64
B1_ATOMIC_GEOMETRY = 24
B1_ATOMIC_FRAME = 4
#: How far into an `RwFrame` its label's pointer is looked for. The PlayStation
#: 2 frame is 192 bytes with its plugins and keeps it at +176.
B1_FRAME_SPAN = 256
B1_GEOM_MATLIST = 16
B1_GC_GEOM_MATLIST = 32
B1_GEOM_NUM_TRIANGLES = 28
B1_GEOM_NUM_VERTICES = 32
B1_GEOM_TRIANGLES = 40
B1_GEOM_MORPH_TARGET = 72
B1_MORPH_VERTS = 20
B1_MATERIAL_TEXTURE = 0

#: A clump's atomic list is a circular `RwLinkList`; this bounds the walk so a
#: corrupt image cannot spin. No Generation 0 clump in the corpus holds more.
B1_MAX_ATOMICS = 256


#: The value `StaticWorld.generation` carries for a Generation 0 file. The
#: same two words `codecs/psw.py` uses, so a caller asking "which generation
#: is this?" gets one vocabulary across both halves of a track.
BURNOUT1_GEN = "gen0"
BURNOUT2_GEN = "gen1"


def _b1_endian(blob):
    """`"<"` or `">"` for a Generation 0 static world, else `None`.

    **The file states its own byte order and the oracle is free**: word 1 is
    `fileSize`, and it equals the file's actual length on 70 of 70 corpus
    files. Reading the magic alone would have been enough to *recognize* the
    format and not enough to *read* it — the first version of this parser
    hardcoded little-endian and silently refused the **18 GameCube files**,
    which are big-endian and otherwise identical.

    Sixth format to be settled this way, after `.bcd`, `.sgd` and the rest:
    **byte order is the authoring host's, read from the file, never from
    `ctx.platform`.**
    """
    if len(blob) < 8:
        return None
    for endian in ("<", ">"):
        version, size = struct.unpack_from(endian + "2I", blob,
                                           B1_OFF_VERSION)
        if (version >> 16) == MAGIC16_BURNOUT1 and size == len(blob):
            return endian
    # A truncated or padded file still deserves to be recognized; the magic
    # alone decides that, and `parse` reports the size disagreement.
    for endian in ("<", ">"):
        version, = struct.unpack_from(endian + "I", blob, B1_OFF_VERSION)
        if (version >> 16) == MAGIC16_BURNOUT1:
            return endian
    return None


def _is_burnout1(blob):
    """Does this file declare Generation 0's static-world magic?"""
    return _b1_endian(blob) is not None


def _b1_base(blob, endian="<"):
    """`(base, reason)` — where this relocated image was loaded.

    **Solved from the file, never tabled, and not from an assumed layout.**
    The header pointers bound the base from both sides — every one must land
    inside the file and past the 2048-byte header:

        max(pointer) - size  <   base  <=  min(pointer) - 2048

    The upper bound alone was the first answer, on the strength of `pSun`
    sitting exactly at offset 2048 on PS2. **It is wrong on GameCube**, whose
    first object sits at 2072, and being 24 bytes out made every clump walk
    land mid-structure and return nothing — 18 files that parsed, reported
    four clumps and yielded zero atomics. A bound is not a measurement.

    What settles it is the same equation Generation 1's `_solve_base` uses:
    **`RwRaster.parent` points at the raster itself**, so for a raster at file
    offset `o` the stored word is `base + o`, and every one of them yields the
    same `word - o`. Taking the mode over the whole file turns dozens of
    independent witnesses into one answer, and the window rejects coincidences.

    Falls back to the bound when no self-pointer is found, and says which
    route produced the answer — a base found by equation and a base found by
    assumption are different amounts of confidence.
    """
    if len(blob) < B1_HEADER_SIZE:
        return None, "file is shorter than its 2048-byte header"
    slots = [B1_OFF_SKY_CLUMP, B1_OFF_SKYS_CLUMP, B1_OFF_CHEV_CLUMP,
             B1_OFF_SUN_TEXTURE, B1_OFF_WATER_CLUMP]
    slots += [B1_OFF_ENVMAPS + 4 * i for i in range(B1_NUM_ENVMAPS)]
    live = []
    for slot in slots:
        ptr, = struct.unpack_from(endian + "I", blob, slot)
        if ptr:
            live.append(ptr)
    if not live:
        return None, "the header names no objects at all"

    size = len(blob)
    lo = max(live) - size + 1
    hi = min(live) - B1_HEADER_SIZE
    votes = collections.Counter()
    fmt = endian + "I"
    for off in range(B1_HEADER_SIZE, size - 4, 4):
        word, = struct.unpack_from(fmt, blob, off)
        candidate = word - off
        if lo <= candidate <= hi:
            votes[candidate] += 1
    if votes:
        base, count = votes.most_common(1)[0]
        outside = [p for p in live if not 0 <= p - base < size]
        if not outside:
            return base, ("base 0x%08X, from %d self-pointers agreeing "
                          "(RwRaster.parent)" % (base, count))

    base = hi
    outside = [p for p in live if not 0 <= p - base < size]
    if outside:
        return None, ("%d of %d header pointers do not address this file at "
                      "base 0x%08X" % (len(outside), len(live), base))
    return base, ("base 0x%08X, from the lowest of %d header pointers -- no "
                  "self-pointer agreed, so this is a bound rather than a "
                  "measurement" % (base, len(live)))


class _B1Clump(object):
    """One of the four scenery clumps a Generation 0 `.pss` names."""

    __slots__ = ("name", "offset", "atomics", "pieces")

    def __init__(self, name, offset):
        self.name = name
        self.offset = offset
        #: Each atomic's `piece_number`, in the same order.
        self.pieces = []
        #: `[(geometry_offset, geometry_pointer)]` in list order.
        self.atomics = []


#: The pieces of far scenery one Burnout 1 track can hold (`CSky`'s array).
SKY_STREAM_PIECES = 20


def piece_number(label):
    """Which piece of far scenery a frame's label names: its trailing number
    less one, so `skys:5` is 4.

    `_SkyGetIndexFromAtomic` in the 2001-09-12 prototype, instruction for
    instruction: no label or no number is piece 0, and so is a number past the
    array. A world unit names the pieces it shows by this number.
    """
    digits = len(label) - len(label.rstrip("0123456789"))
    number = int(label[-digits:]) if digits else 0
    number -= number > 0
    return number if number < SKY_STREAM_PIECES else 0


def _b1_frame_label(w, atomic):
    """The label of an atomic's frame, or "".

    The frame points at a record whose first word is the address of its own
    text eight bytes on, which is what tells it from the frame's other
    pointers.
    """
    blob, e = w.blob, w.endian
    frame = w.offset_of(struct.unpack_from(
        e + "I", blob, atomic + B1_ATOMIC_FRAME)[0])
    if frame is None:
        return ""
    for at in range(frame, min(frame + B1_FRAME_SPAN, len(blob) - 3), 4):
        pointer, = struct.unpack_from(e + "I", blob, at)
        record = w.offset_of(pointer)
        if record is None or record + 9 > len(blob):
            continue
        if struct.unpack_from(e + "I", blob, record)[0] != pointer + 8:
            continue
        text = blob[record + 8:record + 72].split(b"\0", 1)[0]
        if text and all(32 <= c < 127 for c in text):
            return text.decode("ascii")
    return ""


def _b1_read_clump(w, group, wanted):
    """Walk a clump's circular atomic list, collecting geometries and textures.

    RenderWare's list is `RwLinkList{RwLLLink}` and each member link is the
    atomic's `inClumpLink` at +64, so the atomic is the link's address minus
    64. The walk stops when it returns to the list head, which is the
    terminating condition RenderWare itself uses.
    """
    blob, e = w.blob, w.endian
    head = group.offset + B1_CLUMP_ATOMIC_LIST
    ptr, = struct.unpack_from(e + "I", blob, head)
    seen = set()
    for _ in range(B1_MAX_ATOMICS):
        link = w.offset_of(ptr)
        if link is None or link == head or link in seen:
            break
        seen.add(link)
        atomic = link - B1_ATOMIC_IN_CLUMP_LINK
        if atomic < 0 or atomic + rwinstance.GEOMETRY_SIZE > len(blob):
            break
        gp, = struct.unpack_from(e + "I", blob, atomic + B1_ATOMIC_GEOMETRY)
        geom = w.offset_of(gp)
        if geom is not None and geom + rwinstance.GEOMETRY_SIZE <= len(blob):
            group.atomics.append((geom, gp))
            group.pieces.append(piece_number(_b1_frame_label(w, atomic)))
            _b1_collect_materials(w, geom, wanted)
        ptr, = struct.unpack_from(e + "I", blob, link)


def _b1_collect_materials(w, geom, wanted):
    """Add every texture this geometry's material list names."""
    blob, e = w.blob, w.endian
    mats, count = struct.unpack_from(
        e + "Ii", blob,
        geom + (B1_GC_GEOM_MATLIST if e == ">" else B1_GEOM_MATLIST))
    at = w.offset_of(mats)
    if at is None or count <= 0 or count > 512:
        return
    for i in range(count):
        if at + 4 * i + 4 > len(blob):
            break
        mp, = struct.unpack_from(e + "I", blob, at + 4 * i)
        mo = w.offset_of(mp)
        if mo is None or mo + 4 > len(blob):
            continue
        tp, = struct.unpack_from(e + "I", blob, mo + B1_MATERIAL_TEXTURE)
        if tp:
            wanted.setdefault(tp, "")


def _b1_plain_mesh(w, geom, label):
    """A non-instanced `RpGeometry`: `RwV3d` positions and an `RpTriangle` list.

    RenderWare's platform-independent form, read straight out of the memory
    image. `RpTriangle` is `{u16 vertIndex[3]; s16 matIndex}` — 8 bytes — and
    the positions hang off `morphTarget[0].verts`.
    """
    blob, e = w.blob, w.endian
    ntri, nvert = struct.unpack_from(e + "2i", blob,
                                     geom + B1_GEOM_NUM_TRIANGLES)
    if ntri <= 0 or nvert <= 0:
        return None
    tri_ptr, = struct.unpack_from(e + "I", blob, geom + B1_GEOM_TRIANGLES)
    mt_ptr, = struct.unpack_from(e + "I", blob, geom + B1_GEOM_MORPH_TARGET)
    tris = w.offset_of(tri_ptr)
    morph = w.offset_of(mt_ptr)
    if tris is None or morph is None:
        return None
    vp, = struct.unpack_from(e + "I", blob, morph + B1_MORPH_VERTS)
    verts = w.offset_of(vp)
    if verts is None or verts + 12 * nvert > len(blob):
        return None
    if tris + 8 * ntri > len(blob):
        return None
    positions = [struct.unpack_from(e + "3f", blob, verts + 12 * i)
                 for i in range(nvert)]
    # `RpGeometry.preLitLum` and `texCoords[0]`, right behind `triangles`.
    lit, coords = (w.offset_of(p) for p in struct.unpack_from(
        e + "2I", blob, geom + B1_GEOM_TRIANGLES + 4))
    colors = ([tuple(blob[at:at + 4]) for at in
               range(lit, lit + 4 * nvert, 4)]
              if lit is not None and lit + 4 * nvert <= len(blob) else [])
    uv = ([struct.unpack_from(e + "2f", blob, coords + 8 * i)
           for i in range(nvert)]
          if coords is not None and coords + 8 * nvert <= len(blob) else [])
    faces = []
    for i in range(ntri):
        a, b, c = struct.unpack_from(e + "3H", blob, tris + 8 * i)
        material, = struct.unpack_from(e + "h", blob, tris + 8 * i + 6)
        if a < nvert and b < nvert and c < nvert and a != b and b != c:
            faces.append(mesh_mod.Triangle(a, b, c, max(material, 0)))
    return mesh_mod.Mesh(name=label, vertices=positions, triangles=faces,
                         colors=colors, color_unity=128.0 if colors else None,
                         uvs=[uv] if uv else [])


def _b1_texture(w, index, pointer, hint):
    """One 96-byte Generation 0 `RwTexture`, with its raster resolved."""
    blob, e = w.blob, w.endian
    at = w.offset_of(pointer)
    if at is None or at + B1_TEXTURE_SIZE > len(blob):
        return None
    raster_ptr, = struct.unpack_from(e + "I", blob, at)
    name = blob[at + B1_TEXTURE_NAME:at + B1_TEXTURE_NAME + 32]
    mask = blob[at + B1_TEXTURE_MASK:at + B1_TEXTURE_MASK + 32]
    tex = Texture(index, at, (
        name.split(b"\x00")[0].decode("ascii", "replace") or hint,
        mask.split(b"\x00")[0].decode("ascii", "replace"),
        0, 0, raster_ptr))
    roff = w.offset_of(raster_ptr)
    if roff is not None and roff + RASTER_SIZE <= len(blob):
        width, height, depth, stride = struct.unpack_from(
            e + "4i", blob, roff + 12)
        pixels, palette = struct.unpack_from(e + "2I", blob, roff + 4)
        gx_format = None
        # **The same native extension Generation 1 already reads.** GameCube
        # leaves `cpPixels` and `.palette` null and puts the real pointers,
        # with the GX format code, past the 52-byte `RwRaster`. Not reading it
        # here was a propagation bug rather than a knowledge gap: the offsets,
        # the decoder and the evidence all existed and only the Generation 0
        # path did not ask. The record says which form it is by which fields it
        # filled in, so no platform test is needed.
        if not pixels and roff + B1_GC_RASTER_EXT_END <= len(blob):
            code, = struct.unpack_from(e + "I", blob, roff + GC_EXT_FORMAT)
            gpal, = struct.unpack_from(e + "I", blob, roff + B1_GC_EXT_PALETTE)
            gpix, = struct.unpack_from(e + "I", blob, roff + GC_EXT_PIXELS)
            if gpix:
                pixels, palette, gx_format = gpix, gpal, code
        tex.raster = Raster(roff, (
            width, height, depth, stride,
            w.offset_of(pixels), w.offset_of(palette), pixels, palette))
        tex.raster.gx_format = gx_format
        if gx_format in (8, 9):
            # B1 GC native TLUT format; original consumer 0x8005E5DC.
            tex.raster.gx_palette_format, = struct.unpack_from(
                e + "I", blob, roff + B1_GC_EXT_PALETTE_FORMAT)
    return tex

#: **`mxPSSVersionNumber`'s low half is a REVISION, not a platform code.**
#:
#: It was read as a platform code (`{0x16: ps2, 0x08: xbox, 0x07: gc}`), which
#: is true of retail and false of everything else: **62 Burnout 2 PS2 files --
#: every prototype and the Aug 6 demo — reported platform `unknown` and raised
#: `UNKNOWN_PLATFORM`**, because PS2 alone spans six revisions. The mapping was
#: a coincidence of sampling retail only, and this is the same defect class
#: `.rcx` already had (`BOTTLENECK_ANALYSIS.md`): a format declares its own
#: revision and the codec read it as something else.
#:
#: Measured over all 242 `.pss` in the corpus (2026-08-02, after Burnout 1's
#: two PS2 retail discs were extracted — see the note below the table):
#:
#: | rev | title | platform | build | files |
#: |---|---|---|---|---:|
#: | `0x02` | Burnout 1 | PS2 | Sep 12 2001 prototype | 16 |
#: | `0x03` | Burnout 1 | PS2 | Oct + Dec 2001 demos | 4 |
#: | `0x03` | Burnout 1 | PS2 | **retail, both regions** | **32** |
#: | `0x03` | Burnout 1 | GameCube | Mar 2002 prototype, retail | 18 |
#: | `0x10` | Burnout 2 | PS2 | Jul 27 2002 prototype | 2 |
#: | `0x11` | Burnout 2 | PS2 | Jul 27 2002 prototype | 30 |
#: | `0x12` | Burnout 2 | PS2 | Aug 5 2002 prototype, Aug 6 demo | 30 |
#: | `0x16` | Burnout 2 | PS2 | retail | 52 |
#: | `0x07` | Burnout 2 | GameCube | retail | 30 |
#: | `0x08` | Burnout 2 | Xbox | Mar 2003 prototype, retail | 60 |
#:
#: Three readings, each measured rather than argued:
#:
#: * **PS2's revision rises monotonically with build date across BOTH titles**
#:   -- 2, 3, 16, 17, 18, 22 — so Burnout 1 and Burnout 2's static worlds are
#:   one versioned sequence, not two implementations that happen to rhyme. The
#:   magic changes with the title (`F00D` → `B230`, and `B230` reads as "B2");
#:   the revision does not restart.
#: * **A revision is not a platform.** Burnout 1 revision 3 ships on PS2 *and*
#:   GameCube. Byte order is the platform signal, as it always is here.
#: * **Burnout 2's ports sit BELOW its PS2 sequence** (7 and 8 against 16–22)
#:   while Burnout 1's port shared PS2's number. The `.rcx` family shows the
#:   same shape — PS2 sequential, ports branched — so the branch happened
#:   between the two titles.
#:
#: **Burnout 1 froze at revision 3 and shipped there.** The retail rows are the
#: ones this table lacked until 2026-08-02, and they change what the sequence
#: means rather than extending it: revision 3 covers October 2001 through
#: retail (Feb 2002) on PS2 *and* the whole GameCube branch, so **one title
#: shipped one revision on two platforms** while Burnout 2 turned over four PS2
#: revisions in the six weeks before release. The revision tracks the *format*,
#: not the build — which is the strongest evidence yet that these are
#: generations of one codec.
#:
#: **Why the retail rows were missing is a lesson about the corpus, not the
#: format.** Both discs are held and hash-verified against Redump; the
#: accession protocol had given them a residency of three files each, so the
#: extracted tree held their executable and nothing else, and a previous
#: session read that tree and concluded no Burnout 1 PS2 retail track data was
#: ever accessioned. The discs carry 16 tracks each and **0 of their 64 world
#: files match any build already held**. Check the image before concluding a
#: build is absent.
Revision = collections.namedtuple("Revision", "title platform note")

#: One placed prop. `index` is the prop *type* (its slot in `mpPropObjects`),
#: `hull` is which of the world's original hulls the placement belongs to, and
#: `slot` is its position within that hull's run. The identity is three
#: numbers because `mpProps` is two-dimensional: one placement is not
#: addressable by its type alone, which is what an earlier reading assumed.
#:
#: `transform` is the 3x4 row-major basis and position — the part a viewport
#: can show and a user can move. `intensity` and `flags` are the other two
#: words the record carries; they are read so the writer can preserve them and
#: so the loss ledger can see them, **not** so they can be authored. `offset`
#: is where this record starts in the file, which is what makes an edit a
#: splice rather than a relayout, and `backup_offset` is the same record's
#: address inside `mpPropsBackup` — the array the engine restores a knocked
#: over prop from. Measured 2026-08-14: the two arrays hold identical records
#: on 30 of 30 retail tracks and are at **different addresses on 26 of them**,
#: so an edit written to one and not the other is undone the first time the
#: prop resets. `backup_offset` is None where the file states no backup.
PropPlacement = collections.namedtuple(
    "PropPlacement",
    "index hull slot transform intensity flags offset backup_offset")

REVISIONS = {
    (MAGIC16_BURNOUT1, 0x02): Revision(
        "Burnout 1", "ps2", "Sep 12 2001 prototype"),
    (MAGIC16_BURNOUT1, 0x03): Revision(
        "Burnout 1", None,
        "Oct/Dec 2001 PS2 demos, PS2 retail (both regions) and the "
        "GameCube branch -- the revision Burnout 1 shipped"),
    (MAGIC16, 0x10): Revision(
        "Burnout 2", "ps2", "Jul 27 2002 prototype"),
    (MAGIC16, 0x11): Revision(
        "Burnout 2", "ps2", "Jul 27 2002 prototype"),
    (MAGIC16, 0x12): Revision(
        "Burnout 2", "ps2", "Aug 5 2002 prototype and the Aug 6 demo"),
    (MAGIC16, 0x16): Revision("Burnout 2", "ps2", "retail"),
    (MAGIC16, 0x08): Revision(
        "Burnout 2", "xbox", "Mar 2003 prototype and retail"),
    (MAGIC16, 0x07): Revision("Burnout 2", "gc", "retail"),
}

#: The revisions this codec's `PSSStaticWorld` layout actually describes.
#: Recognizing a revision and reading it are separate answers, and keeping them
#: separate is what lets a Burnout 1 world be *explained* instead of merely
#: refused.
READS = tuple(k for k in REVISIONS if k[0] == MAGIC16)


def revision_of(blob):
    """`(magic, revision, endian)` a static world declares, or None.

    Revision detection, deliberately separate from parsing and from the layout
    -- the same split `codecs/psw.generation` makes, and for the same reason.
    """
    if len(blob) < 4:
        return None
    for endian in ("<", ">"):
        word, = struct.unpack_from(endian + "I", blob, OFF_VERSION)
        magic = word >> 16
        if magic in (MAGIC16, MAGIC16_BURNOUT1):
            return (magic, word & 0xFFFF, endian)
    return None


def describe_revision(blob):
    """One line naming which generation a static world is, for a reader."""
    got = revision_of(blob)
    if got is None:
        return ("not a static world: mxPSSVersionNumber starts with neither "
                "0x%04X (Burnout 2) nor 0x%04X (Burnout 1)"
                % (MAGIC16, MAGIC16_BURNOUT1))
    magic, rev, endian = got
    known = REVISIONS.get((magic, rev))
    order = "little-endian" if endian == "<" else "big-endian"
    if known is None:
        return ("magic 0x%04X revision 0x%02X, %s -- a combination the corpus "
                "has not shown" % (magic, rev, order))
    where = "%s %s" % (known.platform or "", known.note)
    if (magic, rev) in READS:
        return "%s, %s (%s)" % (known.title, where.strip(), order)
    return ("%s, %s (%s). **Recognized, not parsed**: this codec reads the "
            "Burnout 2 PSSStaticWorld layout only"
            % (known.title, where.strip(), order))

#: Raster depths `model.pixels` can turn into color. Both are confirmed by
#: cross-platform agreement — see `codecs.rwtexture.PS2_DECODED_DEPTHS`.
PS2_IMAGE_DEPTHS = (8, 4)

#: Offsets into the **GameCube native raster extension**, which follows the
#: 52-byte `RwRaster`. Measured 2026-08-02 over all 30 retail GameCube `.pss`:
#: the format code takes exactly three values (CMPR 5,653, I4 2,542,
#: RGB5A3 12) and the pixel pointer resolves on 8,207 of 8,207 rasters.
GC_EXT_FORMAT = 64
GC_EXT_PALETTE = 76
GC_EXT_PIXELS = 80
GC_RASTER_EXT_END = 84

# B1 native extension: palette-lock and streaming consumers establish these.
# Keep separate from the Generation 1 offsets above.
B1_GC_EXT_PALETTE_FORMAT = 68
B1_GC_EXT_PALETTE = 84
B1_GC_RASTER_EXT_END = 88

#: Offsets into the **Xbox native raster extension**. Xbox does not interleave
#: its payloads with the descriptors the way GameCube does — the pointer at
#: +84 reaches a bulk pixel region later in the file — and the word at +68
#: carries the **raw `D3DFORMAT` in byte 1**, which is the reading this project
#: already established for `.rcx` (`dxtFormat` is a `D3DFORMAT`, not a 1–5 DXT
#: index). Measured on `APTL.PSS`: 0x0C on 61 rasters and 0x0F on 99, and
#: scored against the PS2 copy of the same-named texture the two decode to a
#: median mean|diff| of **2.65** and **3.11** with a best of **0.00** — an
#: exact match on one texture.
XB_EXT_FORMAT = 68
XB_EXT_PIXELS = 84
XB_RASTER_EXT_END = 88

#: `D3DFORMAT -> (block bytes, alpha mode)`. The names are Microsoft's and the
#: values are the ones the corpus carries; a code that is not here is reported
#: as unsupported rather than decoded as the nearest neighbor.
D3DFMT_BLOCKS = {
    0x0C: (8, "punchthrough"),      # D3DFMT_DXT1
    0x0E: (16, "explicit"),         # D3DFMT_DXT3
    0x0F: (16, "interpolated"),     # D3DFMT_DXT5
}

PIPELINES = {
    0: "PRELITWORLD", 1: "PRELITWORLD_BFC", 2: "PRELITWORLD_SPECULAR",
    3: "PRELITWORLD_BFC_SPECULAR", 4: "PRELITWORLD_WATER",
    5: "PRELITWORLD_GLASS", 6: "PRELITWORLD_BFC_GLASS", 7: "PRELITINSTANCES",
}

# ---- mxProperties → EPSSRenderPipeline ------------------------------------
# Recovered wholesale from `CStaticWorld::FixupPSSBuffer` (Aug 5 `0x00243B60`),
# which is the *importer*: it walks every PSSMaterial, picks a pipeline slot
# from these bits, and copies four fields out of the chosen `GsPS2Pipeline`
# into the material's load-time half (see `Material`).
#
# The structure of the test is the finding, not the individual bits:
#
#   * **`0x00020000` is "double sided" on its own.** It is the only bit
#     consulted in all three Gen/BFC pairs (0/1, 2/3, 5/6), and it selects the
#     `G3_Gen_*` microprogram over `G3_BFC_*` every time. `0x20020000` and
#     `0x20000000` both occur in the corpus and differ only in that bit, which
#     is the pair showing up in the data.
#   * The remaining bits are tested in a fixed priority order, first match
#     wins, and several *groups* of bits are equivalent — any one of the
#     eight `PRELIT` bits routes to the same pair.
#
# Ordered exactly as the executable tests them. First match wins.
PRELIT_BITS = 0x80000000 | 0x40000000 | 0x20000000 | 0x10000000 \
    | 0x08000000 | 0x04000000 | 0x00004000 | 0x00000800
SPECULAR_BITS = 0x02000000 | 0x01000000 | 0x00800000 | 0x00400000 | 0x00200000
WATER_BIT = 0x00100000
REFLECTIVE_BIT = 0x00080000
INSTANCED_PRELIT_BITS = 0x00040000 | 0x00002000
INSTANCED_LIT_BIT = 0x00001000
LINELIST_BIT = 0x00008000
DOUBLE_SIDED_BIT = 0x00020000

# `EPSSRenderPipeline`, the engine's own names (recovered by
# `Software/archaeology/enums.py` from the Aug 5 DWARF). Ten slots, filled in
# this order by `CStaticWorld::Init`. Distinct from `PIPELINES` above, which is
# `EGSPS2PipelineID` — the eight-value enum a *mesh record* stores. Only these
# ten are reachable from a material.
PIPELINE_NAMES = {
    0: "PRELIT", 1: "PRELIT_BFC", 2: "PRELIT_SPECULAR",
    3: "PRELIT_SPECULAR_BFC", 4: "WATER", 5: "REFLECTIVE",
    6: "REFLECTIVE_BFC", 7: "INSTANCES_PRELIT", 8: "INSTANCES_LIT",
    9: "LINELIST",
}


# ---- mxProperties at DRAW time ---------------------------------------------
# `CStaticWorld::SetCurrentMaterial` (Aug 5 `0x00240E60`) reads the *same* word
# a second time, with a different set of masks. It is not a duplicate test:
#
#   The importer asks **which pipeline object** — a static choice (VU program,
#   callbacks) that is cached into the material and never recomputed.
#   Draw time asks **which parameter block** the callback needs — built fresh
#   every draw out of state that cannot be cached: the sun, the camera, the
#   clock.
#
# Two questions over one partition, which is why the mask *values* line up with
# the importer's groups but the *groupings* differ: draw time does not care
# about culling (no double-sided bit) and does not distinguish the eight PRELIT
# bits from each other.
DRAW_INSTANCED = 0x00043000     # skip the VIF-offset setup; IP2/IL2 do their own
DRAW_LINELIST = 0x00008000      # GS PRIM type 1 (LINE) instead of 4 (TRI STRIP)
DRAW_NO_ALPHA_NO_Z = 0x08008000  # mask alpha writes AND set ZMSK
DRAW_NO_ALPHA = 0x00000800      # mask alpha writes only
DRAW_BLOCK_SPECULAR = 0x03E00000
DRAW_BLOCK_WATER = 0x00100000
DRAW_BLOCK_REFLECTIVE = 0x00080000
DRAW_TEXTURE_ANIM = 0x00000400  # blend factor between animation frames

# Observed in shipped data but tested by neither the importer nor the draw
# path. `0x200` is a material class the importer has no case for, so those
# materials fall through and inherit the previous material's pipeline (§1.4 of
# RENDERING_ARCHITECTURE.md) — 132 on PS2, 126 on GameCube, and every one of
# them carries `0x200` alone or with the double-sided bit.
CLASS_UNHANDLED = 0x00000200

# GameCube-only. Present on 54 and 12 GC materials respectively, on **zero**
# PS2 materials, and always alongside a class bit that already decides the
# pipeline — `0x00001080`, `0x00040040`, `0x80000040`. So they are platform
# modifiers layered onto a shared classification, not new classes.
GC_MODIFIER_BITS = 0x000000C0


# The setup callback uploads the parameter block to **VU1 address 1000** as a
# single `UNPACK V4-32`. Only the qword count differs between families, and
# `_PW2MatSetupCodeGlass`, `_PW2MatSetupCodeWater` and `_PW2MatSetupCodeSpecular`
# are **byte-identical** (136 bytes, same SHA-1) — three symbols, one
# implementation. See RENDERING_ARCHITECTURE.md §3.
PARAMETER_VU_ADDRESS = 1000
PARAMETER_BLOCK_QWORDS = {"none": 1, "specular": 4, "water": 4,
                          "reflective": 4}


def draw_semantics(properties):
    """What the draw path does with this material's `mxProperties`.

    Every mask `SetCurrentMaterial` tests, decoded. Returns a dict of flags and
    the parameter block the material's setup callback will be handed.
    """
    if properties & DRAW_BLOCK_SPECULAR:
        block = "specular"
    elif properties & DRAW_BLOCK_WATER:
        block = "water"
    elif properties & DRAW_BLOCK_REFLECTIVE:
        block = "reflective"
    else:
        block = "none"
    return {
        "parameter_block": block,
        # Instanced pipelines emit their own VIF offset from the IP2/IL2 update
        # code, so the per-material setup is skipped for them.
        "skip_vif_setup": bool(properties & DRAW_INSTANCED),
        "primitive": "line" if properties & DRAW_LINELIST else "triangle_strip",
        # The executable nests these: `(mx & 0x8008000)` masks alpha *and* sets
        # ZMSK; failing that, `(mx & 0x800)` masks alpha alone. So Z masking
        # implies alpha masking but not the reverse.
        "mask_alpha_write": bool(properties
                                 & (DRAW_NO_ALPHA_NO_Z | DRAW_NO_ALPHA)),
        "mask_z_write": bool(properties & DRAW_NO_ALPHA_NO_Z),
        "texture_animation": bool(properties & DRAW_TEXTURE_ANIM),
    }


def pipeline_for(properties):
    """`EPSSRenderPipeline` a material's `mxProperties` selects, or `None`.

    `None` means the executable's chain fell through every test. That is not a
    decode failure — it is a real behavior, and a peculiar one: the register
    holding the chosen pipeline is **not reinitialized per material**, so a
    material matching nothing silently inherits whatever the *previous*
    material in the array selected. Ghidra names it `unaff_s2_lo` for exactly
    that reason. Modeled as `None` rather than as an inherited value because
    the inheritance is an artifact of register allocation, and reproducing it
    would mean asserting the compiler's choices are the design.
    """
    two_sided = bool(properties & DOUBLE_SIDED_BIT)
    if properties & PRELIT_BITS:
        return 0 if two_sided else 1
    if properties & SPECULAR_BITS:
        return 2 if two_sided else 3
    if properties & WATER_BIT:
        return 4
    if properties & REFLECTIVE_BIT:
        return 5 if two_sided else 6
    if properties & INSTANCED_PRELIT_BITS:
        return 7
    if properties & INSTANCED_LIT_BIT:
        return 8
    if properties & LINELIST_BIT:
        return 9
    return None

CLAIMS = (
    provenance.Claim(
        "pss.image",
        "A .pss file is a memory image of PSSStaticWorld written at offset 0; "
        "field names, offsets and types are the Aug 5 DWARF's.",
        provenance.OBS, ("PS2 Aug5 Prototype", "PS2 Retail"),
        "CStaticWorld::Setup @0x00243DC0 queues the file into gB2PSSBuffer "
        "with no parse step; CStaticWorld::Reset stores that buffer address "
        "into this+8, typed PSSStaticWorld * by the DWARF.",
        "python -m srcsdk.tools.worlddump --claims",
        witnesses=(provenance.BURNOUT, provenance.REVERSED)),
    provenance.Claim(
        "pss.absolute",
        "Pointer fields hold absolute addresses into a fixed load buffer, not "
        "file offsets; the base is a link-time constant of the build.",
        provenance.OBS, ("PS2 Retail",),
        "Retail's gB2PSSBuffer is 0x009A8000: three lui/addiu pairs form it, "
        "0x00255B34 writes it to CStaticWorld+8, and solving independently for "
        "the only page-aligned base that puts all 18 header pointers inside "
        "the file gives 0x009A8000 on all 30 PS2 files. Aug 5's buffer is at "
        "0x00980000, which is why the constant is solved and not hardcoded.",
        "python -m srcsdk.tools.worlddump --corpus",
        witnesses=(provenance.BURNOUT, provenance.REVERSED)),
    provenance.Claim(
        "pss.streamtable",
        "mnNumOriginalHulls and mapStreamSeekOffsets1P/2P describe the sibling "
        ".psw exactly: one PSSStreamLocation per stream unit, contiguous.",
        provenance.OBS, ("PS2 Retail",),
        "APTL: 78 records, zero gaps, sum of sizes = 11,220,992 = the length "
        "of APTL.PSW, and each record matches the tiling the .psw declares "
        "for itself. Holds on all 30 PS2 tracks.",
        "python -m srcsdk.tools.worlddump --corpus",
        witnesses=(provenance.BURNOUT, provenance.REVERSED)),
    provenance.Claim(
        "pss.renderobjects",
        "Backdrops, water, the sky and chevrons are GsPS2RenderObject arrays "
        "whose mpRenderData is a recorded PS2 DMA chain.",
        provenance.OBS, ("PS2 Retail",),
        "Each chain's own leading tag gives its length and the VIF walk "
        "consumes it exactly. Note munNiceUsefulNumber is *not* the length "
        "here -- it holds a small sequential id -- so the tag is the authority.",
        "python -m srcsdk.tools.worlddump --corpus",
        witnesses=(provenance.BURNOUT, provenance.REVERSED)),
    provenance.Claim(
        "pss.instancestride",
        "Retail's GsPS2RenderObjectInstance record is 48 bytes, not the 32 the "
        "Aug 5 DWARF declares.",
        provenance.SUP, ("PS2 Retail",),
        "At stride 48 every record in every array has a pipeline id below 8, a "
        "render pointer that resolves, and plausible radius/fade fields; at "
        "stride 32 the second record onward is float noise. The stride is "
        "solved per file by that test rather than assumed, so an older build "
        "with 32-byte records would still read.",
        "python -m srcsdk.tools.worlddump --corpus",
        witnesses=(provenance.BURNOUT, provenance.REVERSED)),
    provenance.Claim(
        "pss.weather",
        "maWeatherInfo is PSSSceneInformation[3], one per EPSSWeather state.",
        provenance.SUP, ("PS2 Aug5 Prototype",),
        "The member spans 288 bytes = 3 x sizeof(PSSSceneInformation), and "
        "EPSSWeather has exactly three real values (OFF, ON_MIN, ON_MAX). The "
        "correspondence of index to state is not separately confirmed.",
        "python -m srcsdk.tools.worlddump --claims",
        witnesses=(provenance.BURNOUT, provenance.REVERSED)),
    provenance.Claim(
        "pss.platform",
        "PS2, GameCube, and Xbox .pss resolve to a single page-aligned load "
        "base; Xbox needs the self-pointer vote, and 12 MNTL/MNTS files also "
        "need two non-pointer header words set aside.",
        provenance.OBS, ("PS2 Retail", "Xbox Retail", "GC Retail"),
        "PS2 solves to 0x009A8000 and GameCube to 0x80446000 uniquely on all "
        "30 files each. Xbox solves on all 90 files, 30 in each of the three "
        "builds held (measured 2026-12-24). Its header pointers span roughly "
        "0x8000 bytes inside a 5 MB file, so 1,187 bases fit APTL; 160 self-pointers "
        "(RwRaster.parent) elect 0x8381C000 against 1 for the runner-up, and "
        "the header declares 160 textures.",
        "python -m srcsdk.tools.worlddump --corpus",
        witnesses=(provenance.BURNOUT, provenance.REVERSED)),
)


# ---- model -----------------------------------------------------------------
class RenderObject(object):
    """A `GsPS2RenderObject`(+Instance) and the DMA block it points at."""

    __slots__ = ("kind", "index", "record_offset", "pipeline", "data_offset",
                 "nice_pointer", "nice_number", "radius", "fade_start",
                 "fade_end", "rotation_speed", "block", "undecoded_reason",
                 "gx", "gx_pipeline")

    def __init__(self, kind, index, record_offset):
        self.kind = kind
        self.index = index
        self.record_offset = record_offset
        self.pipeline = 0
        self.data_offset = 0
        self.nice_pointer = 0
        self.nice_number = 0
        self.radius = self.fade_start = self.fade_end = 0.0
        self.rotation_speed = 0.0
        self.block = None
        self.undecoded_reason = None
        #: `(gxworld.Geometry, gxworld.Draw)` on GameCube (`codecs.gcstatic`),
        #: whose record states no pipeline id; the name is its material's.
        self.gx = None
        self.gx_pipeline = ""

    @property
    def pipeline_name(self):
        if self.gx is not None:
            return self.gx_pipeline
        return PIPELINES.get(self.pipeline, "pipeline%d" % self.pipeline)

    def vertex_count(self):
        if self.gx is not None:
            return self.gx[1].vertices
        return ps2mesh.vertex_count(self.block) if self.block else 0

    #: A PlayStation 2 record names its material by address and by index
    #: (`PssCodec.object_material`). A native record that names it once says so.
    names_material_by_pointer = True

    @property
    def decoded(self):
        return self.block is not None or self.gx is not None

    @property
    def data_size(self):
        """Bytes of render data this object accounts for."""
        if self.gx is not None:
            # One GameCube resource holds several display lists over shared
            # arrays; its first list accounts for the whole of it.
            resource, piece = self.gx
            return (sum(n for _at, n, _what in resource.spans())
                    if piece.index == 0 else 0)
        return self.block.size if self.block is not None else 0

    def describe(self):
        return ps2mesh.describe(self.block)

    def native_mesh(self, blob, name, materials):
        """The mesh of an object that is not a DMA chain, else None."""
        return None

    def label(self):
        return "%s[%d] %s" % (self.kind, self.index, self.pipeline_name)


class Material(object):
    """One 64-byte `PSSMaterial`.

    **The record has two halves, and only one of them is the architecture.**

    `mxProperties` at +12 is the **platform-independent** description of what
    the material is: it is what the importer tests to choose a pipeline
    (`pipeline_for`). Its values and their frequencies are near-identical
    between PS2 and GameCube — `0x80000000` appears 1,812 times on PS2 and
    1,810 on GC, `0x01000000` 832 times on both — and the PS2 executable's
    decision tree applied to GameCube data reproduces the PS2 pipeline
    histogram exactly. Two platforms, different endianness, different compiler,
    different GPU, same authored intent.

    `+0` and `+8` are the **platform's precomputed render state**, and they are
    not the same field on every platform:

      * **PS2** names them `mlAlpha1` / `mlTest1` in the Aug 5 DWARF and they
        are literally GS register words — `CStaticWorld::SetCurrentMaterial`
        (`0x00240E60`) writes them as A+D to registers `0x42` (`ALPHA_1`) and
        `0x47` (`TEST_1`) with no interpretation in between. 16 and 8 distinct
        values across the corpus.
      * **GameCube** leaves `+0` **zero in all 4,448 materials** and uses `+8`
        differently — 14 distinct values, byte-oriented (`0xFF`, `0x7F`,
        `0xFE` in the leading byte). Whatever GX state it holds, it is not a
        GS register, and the PS2 DWARF's names do not describe it.

    So `blend()` and `test()` are **PS2 accessors** and return `None`
    elsewhere, rather than reinterpreting another platform's bytes through the
    PS2 hardware's bitfields.

    Fields the record leaves for load time — `mpVUCode` (+48), `mnVifOffset`
    (+52), `mUpdateFunction` (+56) and `mMatSetupFunction` (+60) — are zero in
    every shipped file, because `CStaticWorld::FixupPSSBuffer` fills them from
    the `GsPS2Pipeline` that `mxProperties` selects.
    """

    __slots__ = ("index", "offset", "properties", "texture", "specularity",
                 "glossiness", "num_textures", "anim_rate", "alpha1", "test1",
                 "platform")

    def __init__(self, index, offset, fields, platform="ps2"):
        self.index = index
        self.offset = offset
        self.platform = platform
        (self.properties, self.texture, self.specularity, self.glossiness,
         self.num_textures, self.anim_rate, self.alpha1, self.test1) = fields

    def blend(self):
        """GS `ALPHA_1` split out: `(A - B) * C + D`. **PS2 only**; `None`
        elsewhere — GameCube leaves this field zero in every material.

        Values are the hardware's own encodings (0 = Cs, 1 = Cd, 2 = zero /
        FIX), not names, because naming them would be this module deciding what
        a blend means. The commonest material in the corpus is `A=0 B=1 C=1
        D=1` — ordinary source-alpha blending.
        """
        if self.platform != "ps2":
            return None
        v = self.alpha1
        return {"a": v & 3, "b": (v >> 2) & 3, "c": (v >> 4) & 3,
                "d": (v >> 6) & 3, "fix": (v >> 32) & 0xFF}

    def test(self):
        """GS `TEST_1` split out. **PS2 only**; `None` elsewhere.

        GameCube's +8 holds 14 distinct byte-oriented values that are not a GS
        register, so splitting them through this hardware's bitfields would
        manufacture a reading rather than recover one.
        """
        if self.platform != "ps2":
            return None
        v = self.test1
        return {"ate": v & 1, "atst": (v >> 1) & 7, "aref": (v >> 4) & 0xFF,
                "afail": (v >> 12) & 3, "date": (v >> 14) & 1,
                "datm": (v >> 15) & 1, "zte": (v >> 16) & 1,
                "ztst": (v >> 17) & 3}

    def transparency(self):
        """`"OPAQUE"`, `"MASK"` or `"BLEND"` — what this material declares.

        **The file states this and the exporter used to guess it from the
        picture.** `model/gltf.alpha_mode`'s docstring asserted that the
        histogram inference "remains correct as the only available answer for
        Generation 0 and 1 worlds … none of which serialize a render state
        beside the raster". `PSSMaterial` serializes both registers, by
        Criterion's own names, and `blend()`/`test()` have decoded them for as
        long as this class has existed — so the claim was about the exporter,
        not about the format. **That docstring was corrected in place on
        2026-09-03**, keeps the sentence as superseded wording, and now states
        the populations per platform: PS2 declares on 2,228 of 2,228 retail
        NTSC-U forward materials, GameCube on 2,225 of 2,225 through
        `codecs.gcstatic`, and Xbox on 2,224 of 2,224 through
        `model.xboxmaterial` (both 0 until 2026-12-23; the Xbox denominator
        was 1,991 until `_solve_base` gave more files a load base on
        2026-11-12), which is why the correction is a population and not a
        generation. It is the same defect the Generation 2/3 sprint measured at
        39.25% disagreement, one generation down.

        Measured over 22,262 Generation 1 retail PS2 materials: `ATST` is
        `ALWAYS` on 15,227, `GREATER` on 6,145 and `GEQUAL` on 890 — so
        **7,035 declare a genuine cut-out** that a histogram can only agree
        with by luck.

        Off PS2, +0 and +8 are not GS registers and splitting them through
        this hardware's bitfields would manufacture a reading. Each console's
        executable derives the same answer from `mxProperties` and a constant
        alpha, and that is what is read there (`codecs.gcstatic`,
        `model.xboxmaterial`); until 2026-12-23 this answered `None` on both.
        """
        if self.platform == "xbox":
            return self._xbox_transparency()[0]
        if self.platform == "gc":
            # The same record states it another way: `codecs.gcstatic`.
            return gcstatic.alpha_state(self.properties, self.test1)[0]
        if self.platform != "ps2":
            return None
        return gsstate.transparency(self.alpha1, self.test1)

    @property
    def xbox_alpha(self):
        """The Xbox record's float at +4: the material's own alpha, 0..128."""
        return struct.unpack("<f", struct.pack("<I", self.alpha1 >> 32))[0]

    def _xbox_transparency(self):
        # An Xbox record states no blend register. Its `mxProperties` and this
        # float select the state, by the chain `model.xboxmaterial` holds.
        from ..model import xboxmaterial
        return xboxmaterial.transparency(self.properties, self.xbox_alpha)

    def source_opacity(self):
        """The whole surface's opacity in 0..128 where the record states one
        below unity, else None. Xbox only: see `model.xboxmaterial.opacity`."""
        if self.platform != "xbox":
            return None
        from ..model import xboxmaterial
        return xboxmaterial.opacity(self.properties, self.xbox_alpha)

    def alpha_cutoff(self):
        """The declared cut-off as a 0..1 fraction in glTF's `>=` sense."""
        if self.platform == "xbox":
            return self._xbox_transparency()[1]
        if self.platform == "gc":
            return gcstatic.alpha_state(self.properties, self.test1)[1]
        if self.platform != "ps2":
            return None
        return gsstate.alpha_cutoff(self.test1)

    def pipeline(self):
        """`EPSSRenderPipeline` the importer would select. See `pipeline_for`."""
        return pipeline_for(self.properties)

    def pipeline_name(self):
        p = self.pipeline()
        return "inherited" if p is None else PIPELINE_NAMES.get(p, "pipeline%d"
                                                                % p)

    def double_sided(self):
        """True when the material takes a `G3_Gen_*` program, not `G3_BFC_*`.

        The single bit that distinguishes every Gen/BFC pair, and therefore the
        whole of Burnout 2's back-face culling decision for world geometry.
        """
        return bool(self.properties & DOUBLE_SIDED_BIT)

    def label(self):
        return "material[%d]" % self.index


class Raster(object):
    """One `RwRaster` (52 bytes) — the surface a texture draws from.

    Dimensions, depth and stride are read; `pixels` and `palette` are kept as
    the file's own pointers and resolved to offsets, not decoded. Decoding PS2
    swizzled/palettised pixels is a separate job (T32) and putting a guess here
    would make the graph's most-linked leaf its least trustworthy node.
    """

    __slots__ = ("offset", "width", "height", "depth", "stride",
                 "pixels_offset", "palette_offset",
                 "pixels_pointer", "palette_pointer", "gx_format", "gx_palette_format",
                 "dxt_format")

    def __init__(self, offset, fields):
        self.offset = offset
        (self.width, self.height, self.depth, self.stride,
         self.pixels_offset, self.palette_offset,
         self.pixels_pointer, self.palette_pointer) = fields
        #: The GX texture format code, when this raster came from the GameCube
        #: native extension. `None` on PS2, where the depth alone decides.
        #: **Depth does not identify a GX format** — CMPR and I4 are both
        #: depth 4 and are completely different encodings, so decoding on depth
        #: would have produced confident nonsense on 2,542 rasters.
        self.gx_format = None
        self.gx_palette_format = None
        #: The raw `D3DFORMAT` when this raster came from the Xbox native
        #: extension. `None` elsewhere.
        self.dxt_format = None

    def label(self):
        return "%dx%d @%d bpp" % (self.width, self.height, self.depth)


class Texture(object):
    """One `RwTexture` (88 bytes). **`name` is the logical identity.**

    The 32-byte name survives everything an address does not: it is the same
    across builds, and measured across the corpus **all 914 distinct PS2
    texture names also occur on GameCube** (which carries 344 more). That makes
    it the correlation key for the asset graph, in the way `mxProperties` is
    for materials.
    """

    __slots__ = ("index", "offset", "name", "mask", "filter_addressing",
                 "ref_count", "raster_pointer", "raster")

    def __init__(self, index, offset, fields):
        self.index = index
        self.offset = offset
        (self.name, self.mask, self.filter_addressing, self.ref_count,
         self.raster_pointer) = fields
        self.raster = None

    def label(self):
        return self.name or "texture[%d]" % self.index


class SoundEmitter(object):
    __slots__ = ("index", "position", "max_distance", "sound_type",
                 "min_distance", "volume")

    def __init__(self, index, fields):
        self.index = index
        (self.position, self.max_distance, self.sound_type,
         self.min_distance, self.volume) = fields


class StaticWorld(object):
    """A parsed `.pss`. Keeps the source bytes; editing is re-encoding."""

    def __init__(self, blob, endian="<"):
        self.blob = blob
        self.endian = endian
        self.version = 0
        #: The low half of `mxPSSVersionNumber` — the layout revision. See
        #: `REVISIONS`: it is a revision, and reading it as a platform code
        #: made every prototype report an unknown platform.
        self.revision = 0
        self.platform = "unknown"
        self.base = None
        self.base_reason = ""
        #: Header pointer slots whose word does not address this file at
        #: `base` (`header_non_pointers`); carried, never recomputed.
        self.non_pointers = {}
        self.counts = {}
        self.materials = []
        self.textures = []        # raw RwTexture* as the file stores them
        self.rw_textures = []     # decoded Texture objects
        self.objects = []               # [RenderObject]
        self.prop_matrices = []         # [PropPlacement]
        #: Why a prop's per-hull table stopped short, if one did. A prop whose
        #: table breaks the pointer law is reported rather than truncated: the
        #: whole point of the array is that a missing tail is invisible.
        self.prop_refusals = []         # [(prop_index, reason)]
        self.sound_emitters = []
        self.object_layout_reason = ""
        #: Which `PSSMaterial` layout this file uses, solved from its own
        #: texture pointers rather than from `ctx.platform`.
        self.material_layout = MATERIAL_PS2
        #: How many of the records the winning layout explained. Kept so a
        #: near-miss is visible instead of silently becoming the answer.
        self.material_layout_score = 0
        self.stream_1p = []             # [(seek, size)]
        self.stream_2p = []
        self.weather = []               # [dict] x 3
        #: Generation 1 only: the three header fields that light the world
        #: outside the weather states — `mLightDirection` (+400),
        #: `mSunProperties` (+416) and `mrSunRadius` (+424). Their offsets have
        #: been declared in this module by Criterion's own names for as long as
        #: it has existed and **nothing read them**; the fields are named in
        #: `PSSStaticWorld` exactly as the weather block is.
        #:
        #: `mLightDirection` is an `RwV4d` and is **unit length on 30 of 30**
        #: Burnout 2 NTSC-U PS2 retail static worlds, with `w` = 1.0 on all
        #: thirty — which is the check that says the offset is right.
        self.light = collections.OrderedDict()
        self.instance_stride = None
        #: `gen0` or `gen1`. Generation 0's static world is a different
        #: document with the same extension — scenery and atmosphere rather
        #: than materials and instances — so a caller that assumes one shape
        #: must be able to ask.
        self.generation = BURNOUT2_GEN
        #: Generation 0 only: the file's own declared size (word 1), the four
        #: scenery clumps, and the lighting model.
        self.declared_size = None
        self.clumps = []
        self.atmosphere = collections.OrderedDict()

    @property
    def resolved(self):
        return self.base is not None

    @property
    def scenery_is_clumps(self):
        """Whether the game draws this file's sky, water, and chevrons as
        RenderWare clumps, blended by their picture's alpha
        (`codecs.b1blend.scenery_alpha`)."""
        return self.generation == BURNOUT1_GEN

    @property
    def colour_carries_adc(self):
        """Whether this static world's kick suppression rides in the color array.

        **The same fact `codecs.psw.StreamedWorld.colour_carries_adc` states,
        for the other file of the track** (2026-12-12). `model.worldedit.
        colour_adc` asks the world and read False here because this class had
        no answer, while `static_mesh` (and so `scene()`) decoded with
        `ps2mesh.build_mesh`'s default True, so the chevron and resident return
        paths joined edits through a different triangle list than the bundle
        was built from.

        True on Generation 1: its render objects are drawn by the
        `PRELITWORLD*` pipelines, Criterion's `_PW2InstanceCode*`, which pack
        the flag into blue's low bit. Measured over the 30 Burnout 2 NTSC-U PS2
        retail `.pss` (1,118 decoded objects, 374,129 vertices on arrays that
        would carry it): blue's low bit is set on 23.44%, beside the `.psw`'s
        19.8% and far from the 53.8% coin toss a color array that does not
        carry it shows (*observed*; receipt `PSS_ADC.before-fix.json` of the
        2026-12-11 iteration's review-b-fix lane). False on Generation 0, whose
        scenery is drawn by RenderWare's own pipeline (`burnout1_objects`
        already passes False).
        """
        return self.generation != BURNOUT1_GEN

    @property
    def chevron_picture(self):
        """The picture a chevron whose material names none wears, or "".

        A file with Burnout 1's magic leaves it to the program, which builds
        `d_arrws%d` (the string is in the PlayStation 2, GameCube, and Xbox
        images alike, beside `misc/`) and puts `d_arrws1` to `d_arrws5` of
        `misc/texture.dic` on every chevron in turn. The first frame is shown.
        """
        return "d_arrws1" if self.generation == BURNOUT1_GEN else ""

    def offset_of(self, pointer):
        """File offset for an absolute pointer, or None if it is not ours."""
        if not pointer or self.base is None:
            return None
        off = pointer - self.base
        return off if 0 <= off < len(self.blob) else None

    def decoded_objects(self):
        return [o for o in self.objects if o.decoded]

    def vertex_count(self):
        return sum(o.vertex_count() for o in self.objects)

    def stream_table(self, two_player=False):
        return self.stream_2p if two_player else self.stream_1p

    def _asdict(self):                  # for validate.roundtrip
        return {"version": self.version, "objects": len(self.objects),
                "vertices": self.vertex_count()}


# ---- codec -----------------------------------------------------------------
@register
class PssCodec(Codec):

    #: How a material that names no texture begins (`UNTEXTURED_PREFIX`).
    UNTEXTURED = UNTEXTURED_PREFIX
    name = "pss"
    #: This codec walks to the end of the file, so a window is not enough.
    needs_whole_file = True
    ext = (".pss",)
    platform = "any"
    schema = "PSSStaticWorld"
    claims = CLAIMS
    #: **True as of 2026-08-04.** `build()` is a *substituting* writer: the
    #: records this codec models are packed from the model and every other byte
    #: is carried. It reproduces **196 of 196** Burnout 2 static worlds
    #: byte-exact — all three platforms, all five revisions — and
    #: `psswrite.verify()` passes seven invariants on every one, including a
    #: `_solve_base()` round-trip on the emitted file. Semantic edits to
    #: `PSSMaterial`, `RwTexture` and `RwRaster` survive a re-parse and touch
    #: only their own bytes. It is **not** a generating writer: producing a
    #: `.pss` from a semantic world needs a DMA-chain encoder, which
    #: `model.encoders` grades `ps2-dma-chain` -- Category A,
    #: `Missing.VALIDATION`, implemented in `model/tier1.py`, with byte
    #: identity to Criterion's own chain unobtainable. (Until 2026-09-03 this
    #: line read *"Category C with byte-exactness `Kind.UNKNOWABLE`"*; the
    #: writer landed on 2026-08-13 and the register lagged it.)
    round_trip_proven = True

    def sniff(self, blob):
        """Both generations, because `parse` reads both.

        Third instance of this shape in two sprints: `rwstream.sniff` and
        `psw.sniff` each declined files their own `parse` reads, and each split
        the Explorer — `model.scenesource` asks `sniff()` directly while other
        surfaces reach the codec another way. Here it left a Generation 0
        static world answering `not-claimed` to the mesh view while the same
        file rendered its sky and water in the scene view.

        **When a codec learns a format, check what still gates on the old
        test.**
        """
        return _endian_of(blob) is not None or _is_burnout1(blob)

    # -- parse ---------------------------------------------------------------
    def _parse_burnout1(self, blob, ctx=None):
        """Generation 0's static world — scenery, atmosphere and its textures.

        **What a Generation 0 `.pss` is for is not what a Generation 1 one is
        for**, and that is why none of the Burnout 2 reader applies. Burnout 2
        keeps materials, instances, props and seek tables here, and its `.psw`
        indexes into them. Burnout 1's `.psw` is self-contained, so its `.pss`
        holds only what is *not* part of the streamed world: the sky, the
        second sky, the chevrons, the water, the sun, the environment maps, and
        the numbers that light all of it.

        Every pointer is an absolute EE address, so the file is relocated the
        same way the Generation 0 world is — `StaticWorld.offset_of` already
        does the arithmetic and needs only the base.
        """
        e = _b1_endian(blob) or "<"
        w = StaticWorld(blob, e)
        w.generation = BURNOUT1_GEN
        w.version, declared = struct.unpack_from(e + "2I", blob,
                                                 B1_OFF_VERSION)
        w.revision = w.version & 0xFFFF
        w.platform = "gc" if e == ">" else "ps2"
        w.declared_size = declared
        w.base, w.base_reason = _b1_base(blob, e)
        if w.base is None:
            raise BinaryError(
                "Burnout 1 static world: %s" % w.base_reason,
                offset=B1_OFF_SKY_CLUMP, path="pss/PSSHeaderTag")

        f = lambda o: struct.unpack_from(e + "f", blob, o)[0]
        rgba = lambda o: tuple(blob[o:o + 4])
        w.atmosphere = collections.OrderedDict([
            ("fog_colour", rgba(B1_OFF_FOG_COLOUR)),
            ("fog_start", f(B1_OFF_FOG_START)),
            ("fog_end", f(B1_OFF_FOG_END)),
            ("fog_end_intensity", f(B1_OFF_FOG_END_INTENSITY)),
            ("ambient_colour", rgba(B1_OFF_AMB_COLOUR)),
            ("directional_colour", rgba(B1_OFF_DIR_COLOUR)),
            ("directional_pitch", f(B1_OFF_DIR_PITCH)),
            ("directional_heading", f(B1_OFF_DIR_HEADING)),
            ("sun_radius", struct.unpack_from(e + "i", blob,
                                              B1_OFF_SUN_RADIUS)[0]),
            ("sun_colour", rgba(B1_OFF_SUN_COLOUR)),
            ("min_collision_intensity", f(B1_OFF_MIN_COL_INTENSITY)),
        ])

        # -- textures: the sun, the environment maps, and every material's ---
        wanted = collections.OrderedDict()
        sun, = struct.unpack_from(e + "I", blob, B1_OFF_SUN_TEXTURE)
        if sun:
            wanted[sun] = "sun"
        for i in range(B1_NUM_ENVMAPS):
            ptr, = struct.unpack_from(e + "I", blob,
                                      B1_OFF_ENVMAPS + 4 * i)
            if ptr:
                wanted.setdefault(ptr, "envmap%d" % i)

        for name, slot in B1_CLUMPS:
            ptr, = struct.unpack_from(e + "I", blob, slot)
            if not ptr:
                continue
            group = _B1Clump(name, w.offset_of(ptr))
            if group.offset is None:
                continue
            _b1_read_clump(w, group, wanted)
            w.clumps.append(group)

        for i, (ptr, hint) in enumerate(wanted.items()):
            tex = _b1_texture(w, i, ptr, hint)
            if tex is not None:
                w.rw_textures.append(tex)
        w.textures = [t.raster_pointer for t in w.rw_textures]
        w.counts = collections.OrderedDict([
            ("clumps", len(w.clumps)),
            ("atomics", sum(len(c.atomics) for c in w.clumps)),
            ("textures", len(w.rw_textures)),
            ("envmaps", sum(1 for k in wanted.values()
                            if k.startswith("envmap"))),
        ])
        return w

    def parse(self, blob, ctx=None):
        endian = _endian_of(blob)
        if endian is None:
            if _is_burnout1(blob):
                return self._parse_burnout1(blob, ctx)
            # **Say which generation it is, not just that it is not ours.**
            # A Burnout 1 static world used to be refused with "should start
            # 0xB230", a sentence that never mentions Burnout 1 even though
            # the SDK can name the build that wrote the file.
            raise BinaryError(
                "not a Burnout 2 static world -- %s" % describe_revision(blob),
                offset=OFF_VERSION, path="pss/mxPSSVersionNumber")
        w = StaticWorld(blob, endian)
        u32 = lambda o: struct.unpack_from(endian + "I", blob, o)[0]
        i32 = lambda o: struct.unpack_from(endian + "i", blob, o)[0]
        w.version = u32(OFF_VERSION)
        w.revision = w.version & 0xFFFF
        known = REVISIONS.get((MAGIC16, w.revision))
        # The revision names the platform where the corpus shows one; byte
        # order settles it otherwise, because byte order is always the
        # platform signal and a revision is a revision.
        if known is not None and known.platform:
            w.platform = known.platform
        else:
            w.platform = "gc" if endian == ">" else "unknown"
        w.counts = {
            "materials": i32(OFF_NUM_MATERIALS),
            "animated_materials": i32(OFF_NUM_ANIM_MATERIALS),
            "textures": i32(OFF_NUM_TEXTURES),
            "instances": i32(OFF_NUM_INSTANCES),
            "lit_instances": i32(OFF_NUM_LIT_INSTANCES),
            "prop_objects": i32(OFF_NUM_PROP_OBJECTS),
            "opaque_backdrops": i32(OFF_NUM_OPAQUE_BACKDROPS),
            "transparent_backdrops": i32(OFF_NUM_TRANS_BACKDROPS),
            "water": i32(OFF_NUM_WATER),
            "chevrons": i32(OFF_NUM_CHEVRONS),
            "original_hulls": i32(OFF_NUM_ORIGINAL_HULLS),
            "sound_objects": i32(OFF_NUM_SOUND_OBJECTS),
        }
        w.base, w.base_reason = _solve_base(blob, endian)
        w.non_pointers = header_non_pointers(blob, endian, w.base)
        w.weather = [_scene_information(blob, endian,
                                        OFF_WEATHER + i * SCENE_INFO_SIZE)
                     for i in range(WEATHER_STATES)]
        w.light = collections.OrderedDict([
            ("light_direction",
             struct.unpack_from(endian + "4f", blob, OFF_LIGHT_DIRECTION)),
            ("sun_properties", u32(OFF_SUN_PROPERTIES)),
            ("sun_radius",
             struct.unpack_from(endian + "f", blob, OFF_SUN_RADIUS)[0]),
        ])
        if w.resolved:
            self._read_tables(w)
        return w

    def _read_tables(self, w):
        blob, e = w.blob, w.endian
        u32 = lambda o: struct.unpack_from(e + "I", blob, o)[0]
        # **Textures first, and the order is load-bearing.** The material
        # layout is solved by asking whether each record's texture pointer
        # names a texture this file actually holds, so the texture table has to
        # exist before the materials are read. Reading materials first — which
        # is what this did — left the oracle empty and forced a guess.
        self._read_textures(w, w.offset_of(u32(OFF_TEXTURES)),
                            w.counts.get("textures", 0))
        self._read_materials(w, w.offset_of(u32(OFF_MATERIALS)))
        tex = w.offset_of(u32(OFF_TEXTURES))
        if tex is not None:
            n = max(w.counts["textures"], 0)
            w.textures = list(struct.unpack_from(e + "%dI" % n, blob, tex)) \
                if tex + 4 * n <= len(blob) else []
        if w.material_layout is MATERIAL_XBOX:
            # The same counts over Direct3D resources: other records.
            from . import pssxbox
            w.instance_stride = pssxbox.PLACED_SIZE
            w.object_layout_reason = pssxbox.read_objects(w)
            if not w.object_layout_reason:
                self._read_props(w, u32(OFF_PROPS), w.counts["prop_objects"],
                                 backup=u32(OFF_PROPS_BACKUP))
            return self._read_tail(w, u32)
        if gcstatic.read_objects(w, RenderObject, tuple(
                (kind, u32(ptr_off), 1 if key is None else w.counts[key],
                 kind in ("instance", "lit_instance", "prop"))
                for kind, ptr_off, key in (
                    ("instance", OFF_INSTANCES, "instances"),
                    ("lit_instance", OFF_LIT_INSTANCES, "lit_instances"),
                    ("prop", OFF_PROP_OBJECTS, "prop_objects"),
                    ("sky", OFF_SKY, None),
                    ("backdrop", OFF_OPAQUE_BACKDROPS, "opaque_backdrops"),
                    ("backdrop_alpha", OFF_TRANS_BACKDROPS,
                     "transparent_backdrops"),
                    ("water", OFF_WATER, "water"),
                    ("chevron", OFF_CHEVRONS, "chevrons")))):
            w.instance_stride = gcstatic.PLACED_STRIDE
            self._read_props(w, u32(OFF_PROPS), w.counts["prop_objects"],
                             backup=u32(OFF_PROPS_BACKUP))
            return self._read_tail(w, u32)
        w.instance_stride = _solve_stride(w, u32(OFF_INSTANCES),
                                          w.counts["instances"])
        # A render record this codec cannot even find the stride of is a
        # different platform's layout. Reading it anyway would fill the model
        # with float noise wearing a pipeline id's clothes, so the arrays are
        # left unread and the reason is carried to validate().
        if w.instance_stride is None or not _records_read(
                w, u32(OFF_OPAQUE_BACKDROPS), w.counts["opaque_backdrops"],
                RENDER_OBJECT_SIZE):
            w.object_layout_reason = (
                "the render-object records are not the PS2 "
                "GsPS2RenderObject/Instance layout -- no stride makes every "
                "record declare a pipeline id in 0..7 with a resolvable "
                "mpRenderData")
            return self._read_tail(w, u32)
        for kind, ptr_off, count_key in (
                ("instance", OFF_INSTANCES, "instances"),
                ("lit_instance", OFF_LIT_INSTANCES, "lit_instances"),
                ("prop", OFF_PROP_OBJECTS, "prop_objects")):
            self._read_objects(w, kind, u32(ptr_off), w.counts[count_key],
                               w.instance_stride, instanced=True)
        for kind, ptr_off, count_key in (
                ("sky", OFF_SKY, None),
                ("backdrop", OFF_OPAQUE_BACKDROPS, "opaque_backdrops"),
                ("backdrop_alpha", OFF_TRANS_BACKDROPS,
                 "transparent_backdrops"),
                ("water", OFF_WATER, "water")):
            count = 1 if count_key is None else w.counts[count_key]
            self._read_objects(w, kind, u32(ptr_off), count,
                               RENDER_OBJECT_SIZE, instanced=False)
        self._read_chevrons(w, u32(OFF_CHEVRONS), w.counts["chevrons"])
        self._read_props(w, u32(OFF_PROPS), w.counts["prop_objects"],
                         backup=u32(OFF_PROPS_BACKUP))
        return self._read_tail(w, u32)

    def _read_tail(self, w, u32):
        """Tables whose layout is platform-independent."""
        self._read_sounds(w, u32(OFF_SOUND_OBJECTS),
                          w.counts["sound_objects"])
        n = max(w.counts["original_hulls"], 0)
        w.stream_1p = _stream_table(w, u32(OFF_SEEK_1P), n)
        w.stream_2p = _stream_table(w, u32(OFF_SEEK_2P), n)

    def _solve_material_layout(self, w, off, count):
        """Which `PSSMaterial` layout this file uses, decided by the file.

        **The oracle is the texture pointer.** A material either names an
        `RwTexture` or names none, so under the right layout every record's
        pointer field is either a known texture address or zero — and under
        the wrong one it is neither, because it is landing on `mxProperties` or
        on a float. On `APTL.PSS` the correct layout scores **147 resolving +
        2 null = 149 of 149** and the runner-up scores 0.

        Solved rather than branched on `ctx.platform` for the reason `.rcx`
        already had to learn: a platform test is a guess about which build
        wrote the file, and the file can simply be asked. It also means a
        prototype that changed layout mid-development is read correctly without
        anyone adding a build to a table.
        """
        blob, e = w.blob, w.endian
        known = {t.offset + w.base for t in w.rw_textures} if w.base else set()
        if not known or count <= 0:
            return MATERIAL_PS2, 0
        best, score = None, -1
        for layout in MATERIAL_LAYOUTS:
            hits = 0
            for i in range(count):
                r = off + i * layout.size + layout.texture
                if r + 4 > len(blob):
                    break
                value, = struct.unpack_from(e + "I", blob, r)
                if value == 0 or value in known:
                    hits += 1
            if hits > score:
                best, score = layout, hits
        return best, score

    def _read_materials(self, w, off):
        if off is None:
            return
        blob, e = w.blob, w.endian
        count = max(w.counts["materials"], 0)
        layout, score = self._solve_material_layout(w, off, count)
        w.material_layout = layout
        w.material_layout_score = score
        for i in range(count):
            r = off + i * layout.size
            if r + layout.size > len(blob):
                return
            # The render state block is the platform's own and is not the same
            # field on every one — `alpha1`/`test1` are GS registers on PS2
            # and something else on Xbox, so they are read as raw words and
            # `Material.blend()`/`test()` stay PS2 accessors.
            alpha1, = struct.unpack_from(e + "Q", blob, r)
            test1, = struct.unpack_from(e + "I", blob, r + 8)
            props, = struct.unpack_from(e + "I", blob, r + layout.properties)
            tex, = struct.unpack_from(e + "I", blob, r + layout.texture)
            spec, gloss = struct.unpack_from(e + "2f", blob,
                                             r + layout.specularity)
            ntex = blob[r + layout.num_textures]
            rate, = struct.unpack_from(e + "f", blob, r + layout.anim_rate)
            w.materials.append(Material(i, r, (props, tex, spec, gloss, ntex,
                                               rate, alpha1, test1),
                                        w.platform))

    def _read_textures(self, w, off, count):
        """`mpTextures` → `RwTexture *` array → the textures and rasters.

        The array is pointers, not embedded structs: the textures follow it but
        are spaced by their raster payloads, so the indirection is load-bearing
        and stride cannot be assumed. Every pointer is resolved through
        `offset_of`, and one that does not land inside the file leaves a
        `None`-rastered texture rather than a guess — measured across the
        corpus, **5,667 PS2 and 8,207 GameCube textures all resolve**, so a
        failure here is a finding.
        """
        if off is None or count <= 0:
            return
        blob, e = w.blob, w.endian
        for i in range(count):
            slot = off + i * 4
            if slot + 4 > len(blob):
                return
            pointer, = struct.unpack_from(e + "I", blob, slot)
            toff = w.offset_of(pointer)
            if toff is None or toff + TEXTURE_SIZE > len(blob):
                continue
            raster_ptr, = struct.unpack_from(e + "I", blob, toff)
            name = blob[toff + 16:toff + 48].split(b"\x00")[0]
            mask = blob[toff + 48:toff + 80].split(b"\x00")[0]
            filt, refs = struct.unpack_from(e + "2I", blob, toff + 80)
            texture = Texture(i, toff, (
                name.decode("ascii", "replace"),
                mask.decode("ascii", "replace"), filt, refs, raster_ptr))
            roff = w.offset_of(raster_ptr)
            if roff is not None and roff + RASTER_SIZE <= len(blob):
                width, height, depth, stride = struct.unpack_from(
                    e + "4i", blob, roff + 12)
                pixels, palette = struct.unpack_from(e + "2I", blob, roff + 4)
                # **`cpPixels` and `.palette` are the PS2 members, and reading
                # them on GameCube is why that platform reported 0 of 8,207
                # textures decoded.** Both words are genuinely zero there; the
                # real pointers live in a native extension past the 52-byte
                # `RwRaster`, together with the GX format code:
                #
                #     +64 format code   +76 palette   +80 pixels
                #
                # Measured over the 30 retail GameCube `.pss`: the pixel
                # pointer is non-null on **8,207 of 8,207** rasters, so the
                # honest classification was never "missing asset" but
                # "incorrect parser" — and the two are only distinguishable by
                # looking. The extension is read whenever the PS2 members are
                # null and the file has room for it, so no platform test is
                # needed: the record says which form it is by which fields it
                # filled in.
                gx_format = dxt_format = None
                if not pixels and roff + GC_RASTER_EXT_END <= len(blob):
                    code, = struct.unpack_from(e + "I", blob, roff + GC_EXT_FORMAT)
                    gpal, = struct.unpack_from(e + "I", blob, roff + GC_EXT_PALETTE)
                    gpix, = struct.unpack_from(e + "I", blob, roff + GC_EXT_PIXELS)
                    if gpix and w.offset_of(gpix) is not None:
                        pixels, palette, gx_format = gpix, gpal, code
                if not pixels and roff + XB_RASTER_EXT_END <= len(blob):
                    word, = struct.unpack_from(e + "I", blob, roff + XB_EXT_FORMAT)
                    xpix, = struct.unpack_from(e + "I", blob, roff + XB_EXT_PIXELS)
                    if xpix and w.offset_of(xpix) is not None:
                        pixels = xpix
                        dxt_format = (word >> 8) & 0xFF
                # The raw pointers are kept beside the resolved offsets so a
                # consumer can tell "the asset declares nothing" (null) from
                # "the SDK could not follow it" (unresolvable). Collapsing the
                # two reports a decode failure where the data is simply empty.
                texture.raster = Raster(roff, (
                    width, height, depth, stride,
                    w.offset_of(pixels), w.offset_of(palette),
                    pixels, palette))
                texture.raster.gx_format = gx_format
                texture.raster.dxt_format = dxt_format
            w.rw_textures.append(texture)

    def texture_by_pointer(self, w):
        """`{file pointer: Texture}` — how a material's `mpTexture` resolves."""
        return {w.base + texture.offset: texture for texture in w.rw_textures}

    def material_names(self, w):
        """Positional texture names, one per `PSSMaterial`, indexed by slot.

        The same shape `knowledge.resolve.world_material_names` returns for the
        streamed half, so a scene binds a material the one way regardless of
        which half of the track it came from. The difference is only *where the
        join lives*: a `.psw`'s material is an index into its **sibling**, so
        that join is a producer's; a `.pss`'s materials are its own records and
        this one crosses no file boundary.

        A material naming no texture keeps its slot and is named
        `untextured:material[N]` — see `UNTEXTURED_PREFIX` for the measurement
        and for why an empty string was wrong. The list is positional either
        way, because dropping an entry would mis-name every material after it.

        **This is the only implementation of this join.**
        `knowledge.resolve.world_material_names` had a second copy of the same
        loop and now delegates here; the two were compared over all 30 NTSC-U
        retail worlds and agreed 30/30 before they were merged, so the
        consolidation moved no name. Two copies of a naming rule is how one
        half of a product ends up policed and the other half not.
        """
        by_pointer = self.texture_by_pointer(w)
        names = []
        for slot, material in enumerate(self._ordered_materials(w)):
            pointer = getattr(material, "texture", 0)
            texture = by_pointer.get(pointer)
            name = getattr(texture, "name", "") or ""
            if not name:
                # **A null pointer and a pointer that missed are two facts,
                # and the test is on the pointer rather than on the lookup.**
                # Deciding by "did the lookup fail" would fold a future decode
                # gap into `untextured:` and report it as the art declaring
                # something. See `UNRESOLVED_PREFIX`.
                name = (unresolved_material_name(slot) if pointer
                        else untextured_material_name(slot))
            names.append(name)
        return names

    @staticmethod
    def _ordered_materials(w):
        """`w.materials` in slot order.

        `munNiceUsefulNumber` indexes the array as the file lays it out, so the
        list has to be ordered by record offset before it can be subscripted.
        The parser appends in read order, which is the same order today and is
        not guaranteed to stay so.
        """
        return sorted(getattr(w, "materials", None) or (),
                      key=lambda m: m.offset)

    def object_material(self, w, obj):
        """The `PSSMaterial` slot a resident render object draws with, or None.

        **`GsPS2RenderObject` states its material twice, and this is the join
        that had never been made.** The Aug 5 DWARF declares

            +8   mpNiceUsefulPointer  void *
            +12  munNiceUsefulNumber  unsigned_integer

        and both name the same record: `mpNiceUsefulPointer` resolves to
        `&PSSMaterial[munNiceUsefulNumber]` on **9,351 of 9,351 resident
        objects across 278 `.pss` files** — 0 disagreements, 0 landing off the
        array, 0 null. Two independent fields, stored four bytes apart, with no
        exception in the corpus.

        This docstring replaces one that said *"what is not stated anywhere is
        which object draws with which material … so the objects go out
        untextured rather than guessed at"*. The refusal to guess was right;
        the premise was wrong, and it cost every Burnout 1 and Burnout 2 track
        its resident textures — the sky, every backdrop, every instanced tree
        and lamp post, every prop and both halves of every chevron.

        **Both witnesses must agree or this returns None.** Accepting the index
        alone would let a wrong `base` silently produce a plausible slot, and
        accepting the pointer alone would lose the cross-check that makes the
        result trustworthy. A disagreement is a real finding and must not be
        rounded off into a material.
        """
        materials = self._ordered_materials(w)
        if not materials:
            return None
        if getattr(obj, "gx", None) is not None:
            # A GameCube draw record holds the index and no second witness.
            number = obj.gx[1].material
            return number if number < len(materials) else None
        pointer = getattr(obj, "nice_pointer", 0)
        number = getattr(obj, "nice_number", None)
        if not getattr(obj, "names_material_by_pointer", True):
            return number if number is not None \
                and 0 <= number < len(materials) else None
        if not pointer or number is None:
            return None
        offset = pointer - w.base - materials[0].offset
        # The stride is the solved layout's, not `MATERIAL_SIZE`: that
        # constant is the PS2 and GameCube `sizeof` (64) and an Xbox record
        # is 52 (T318, fixed 2026-11-12). With 64 on Xbox this refused every
        # slot but the first, because no other pointer is a multiple of 64.
        stride = (w.material_layout or MATERIAL_PS2).size
        if offset % stride:
            return None
        index = offset // stride
        if not 0 <= index < len(materials) or index != number:
            return None
        return index

    def object_texture(self, w, obj, names=None):
        """The texture name a resident render object draws with, or `""`.

        `object_material()` says **which slot**; `material_names()` says what
        that slot is called; this is the pair, stated once because two routes
        make it (register row RC-V26). `names` is the list when the caller
        already has it, which a loop over every object should — it is a sort
        and a lookup per material and there is no reason to rebuild it 43
        times.

        A slot that does not resolve gets `""`, not a fabricated label:
        `scene()` leaves such a mesh unnamed for the same reason `psw.scene`
        does, and `static_mesh` below is where that becomes *no material* as
        opposed to *a material called nothing*.
        """
        slot = self.object_material(w, obj)
        if slot is None:
            return ""
        if names is None:
            names = self.material_names(w)
        if not 0 <= slot < len(names):
            return ""
        return names[slot] or ""

    def _read_objects(self, w, kind, pointer, count, stride, instanced):
        off = w.offset_of(pointer)
        if off is None or count <= 0:
            return
        blob, e = w.blob, w.endian
        for i in range(count):
            r = off + i * stride
            if r + stride > len(blob):
                return
            obj = RenderObject(kind, i, r)
            (obj.pipeline, data, obj.nice_pointer,
             obj.nice_number) = struct.unpack_from(e + "4I", blob, r)
            if instanced:
                (obj.radius, obj.fade_start, obj.fade_end,
                 obj.rotation_speed) = struct.unpack_from(e + "4f", blob,
                                                          r + 16)
            w.objects.append(obj)
            self._attach(w, obj, data)

    def _read_chevrons(self, w, pointer, count):
        """`GsPS2RenderObjectChevron` is 32 bytes of render objects plus flags.

        A chevron is a **corner-warning sign assembly**: one render object is
        the arrow decal and the other the barrier board it sits on, each with
        its own `PSSMaterial`. Criterion's own texture names say which --
        `d_arrws` and `d_barrier` — and **the slot order is not the role**:
        twelve retail tracks ship arrows first, DSTL and DSTS ship them second,
        and MNTL and MNTS ship no board at all. A reader must resolve the
        material rather than index a table.

        **`mabChevronExists` is `RwBool[2]`, which is eight bytes, not two.**
        This read `blob[base+32:base+34]` and indexed it per slot, so slot 1's
        flag was really *byte 1 of slot 0's flag* — always `0x00`, because a
        little-endian `RwBool` holding 1 is `01 00 00 00`. Slot 1 was therefore
        skipped on every chevron in the corpus regardless of what the file
        said: measured over the five Burnout 2 retail PS2 builds, 160 records
        and 320 slots, of which **300 exist and only 160 were ever read**.

        The flag and the pointer are two independent witnesses and they agree
        exactly — `mabChevronExists[j]` is true on precisely the 300 slots
        whose `mpRenderData` is non-null and false on precisely the 20 that are
        null, no exceptions — so a slot is skipped only when *both* say so and
        a disagreement would be a real finding rather than something to
        tolerate.
        """
        off = w.offset_of(pointer)
        if off is None or count <= 0:
            return
        blob, e = w.blob, w.endian
        for i in range(count):
            base = off + i * CHEVRON_SIZE
            if base + CHEVRON_SIZE > len(blob):
                return
            exists = struct.unpack_from(e + "%dI" % CHEVRON_OBJECTS, blob,
                                        base + CHEVRON_EXISTS)
            for j in range(CHEVRON_OBJECTS):
                if not exists[j]:
                    continue
                r = base + j * RENDER_OBJECT_SIZE
                obj = RenderObject("chevron", i * CHEVRON_OBJECTS + j, r)
                (obj.pipeline, data, obj.nice_pointer,
                 obj.nice_number) = struct.unpack_from(e + "4I", blob, r)
                if not data:
                    continue
                w.objects.append(obj)
                self._attach(w, obj, data)

    def _attach(self, w, obj, pointer):
        """Walk the DMA chain, whose own leading tag states its length.

        `munNiceUsefulNumber` is the block length for the cars and the streamed
        world, but here it holds a small sequential id instead — so the tag is
        the only authority, and a walk that does not consume the block exactly
        is reported rather than trusted.
        """
        off = w.offset_of(pointer)
        obj.data_offset = off or 0
        if off is None:
            obj.undecoded_reason = ("mpRenderData %#010x does not resolve to an "
                                    "offset inside this file" % pointer)
            return
        if off + 4 > len(w.blob):
            obj.undecoded_reason = "render data starts past the end of the file"
            return
        raw, = struct.unpack_from(w.endian + "I", w.blob, off)
        size = 16 + (raw & 0xFFFF) * 16
        if off + size > len(w.blob):
            obj.undecoded_reason = (
                "the leading word is not a DMA tag: it declares %d bytes from "
                "+%d, past the end of a %d-byte file"
                % (size, off, len(w.blob)))
            return
        try:
            block = ps2dma.walk(w.blob, off, size, path="pss/%s" % obj.label())
        except (OutOfBounds, BinaryError) as exc:
            obj.undecoded_reason = str(exc)
            return
        if not block.exact:
            obj.undecoded_reason = (
                "the VIF walk consumed %d of the %d bytes the tag declares, so "
                "this is not a recorded PS2 chain -- Xbox and GameCube keep "
                "this geometry in their own native form"
                % (block.consumed, size))
            return
        obj.block = block

    def _read_props(self, w, pointer, count, backup=None):
        """`PSSInstanceInfo *mpProps[]` — and each entry is an ARRAY.

        `mpProps[type]` does not point at one `PSSInstanceInfo`; it points at
        `PSSInstanceInfo[original_hulls]`, one `{count, B2PropObject *}` pair
        per hull. Reading only element 0 — which this did until 2026-08-14 --
        reports a prop as unplaced whenever its first hull happens to be empty,
        and empty is the common case: the corpus places **2,441** props and the
        first-element reading found **38**.

        Two independent things say the second dimension is the hull index. The
        table length closes on `original_hulls` for **114 of 114** prop arrays
        across the 30 retail PS2 tracks, and the blocks tile: entry `k+1`'s
        pointer is entry `k`'s plus `(count + 1) * 64`, a law a wrong length
        cannot satisfy. The `+ 1` is a zeroed terminator, not a placement, and
        counting it would invent one prop per non-empty hull.

        `backup` is `mpPropsBackup`, walked by the same rules to find the
        *address* of each record's twin. The engine mutates `mpProps` as props
        are knocked over and restores from `mpPropsBackup` — measured on the
        console 2026-08-14 — and the file holds the two arrays at **different
        addresses on 26 of 30** retail tracks while their records are identical
        on 30 of 30. So a writer needs both offsets or its edit survives only
        until the first reset. Nothing is *read* out of the backup: it supplies
        a location, and where the two walks disagree about which records exist
        the pairing is dropped rather than guessed at.
        """
        found = self._walk_props(w, pointer, count, refuse=True)
        twins = (self._walk_props(w, backup, count, refuse=False)
                 if backup else {})
        blob, e = w.blob, w.endian
        for key in sorted(found):
            p = found[key]
            m = struct.unpack_from(e + "16f", blob, p)
            index, hull, slot = key
            w.prop_matrices.append(PropPlacement(
                index, hull, slot,
                (m[0], m[1], m[2],
                 m[4], m[5], m[6],
                 m[8], m[9], m[10],
                 m[12], m[13], m[14]),
                struct.unpack_from(e + "f", blob,
                                   p + OFF_PROP_INTENSITY)[0],
                struct.unpack_from(e + "I", blob,
                                   p + OFF_PROP_MATRIX_FLAGS)[0],
                p, twins.get(key)))

    def _walk_props(self, w, pointer, count, refuse):
        """`{(type, hull, slot): file offset}` for one `PSSInstanceInfo **`.

        One walk, used for `mpProps` and for `mpPropsBackup` alike. `refuse`
        says whether a malformed table is a fact about the *file* worth
        reporting: true for the live array, false for the backup, where a
        failure means only that no twin can be paired and the placement is
        still perfectly well authored.
        """
        out = {}
        off = w.offset_of(pointer) if pointer else None
        if off is None or count <= 0:
            return out
        blob, e = w.blob, w.endian
        hulls = w.counts.get("original_hulls") or 0
        for i in range(count):
            if off + 4 * (i + 1) > len(blob):
                return out
            table = w.offset_of(struct.unpack_from(e + "I", blob,
                                                   off + 4 * i)[0])
            if table is None:
                if refuse:
                    w.prop_refusals.append(
                        (i, "mpProps[%d] does not resolve inside this file"
                            % i))
                continue
            self._walk_prop_table(w, i, table, hulls, out, refuse)
        return out

    def _walk_prop_table(self, w, index, table, hulls, out, refuse):
        """One prop type's per-hull table, walked under the tiling law."""
        if w.material_layout is MATERIAL_XBOX:
            from . import pssxbox
            return pssxbox.walk_prop_table(w, index, table, hulls, out, refuse)
        blob, e = w.blob, w.endian
        if hulls <= 0:
            if refuse:
                w.prop_refusals.append(
                    (index, "the world declares no hulls, so the per-hull prop "
                            "table has no stated length"))
            return
        expect = None
        for hull in range(hulls):
            r = table + hull * INSTANCE_INFO_SIZE
            if r + INSTANCE_INFO_SIZE > len(blob):
                if refuse:
                    w.prop_refusals.append(
                        (index, "the per-hull table runs past the end of the "
                                "file at hull %d of %d" % (hull, hulls)))
                return
            n, ltm = struct.unpack_from(e + "iI", blob, r)
            if e == ">" and n <= 0 and not ltm:
                continue        # GameCube leaves an empty run's pointer null
            if expect is not None and ltm != expect:
                if refuse:
                    w.prop_refusals.append(
                        (index, "hull %d of %d breaks the tiling law: its "
                                "records start at %#010x and the previous run "
                                "ends at %#010x" % (hull, hulls, ltm, expect)))
                return
            expect = ltm + (max(n, 0) + 1) * PROP_OBJECT_SIZE
            base = w.offset_of(ltm)
            if base is None or n <= 0:
                continue
            for k in range(n):
                p = base + k * PROP_OBJECT_SIZE
                if p + PROP_OBJECT_SIZE > len(blob):
                    if refuse:
                        w.prop_refusals.append(
                            (index, "hull %d placement %d runs past the end "
                                    "of the file" % (hull, k)))
                    return
                out[(index, hull, k)] = p

    def _read_sounds(self, w, pointer, count):
        off = w.offset_of(pointer)
        if off is None or count <= 0:
            return
        blob, e = w.blob, w.endian
        for i in range(count):
            r = off + i * SOUND_OBJECT_SIZE
            if r + SOUND_OBJECT_SIZE > len(blob):
                return
            pos = struct.unpack_from(e + "3f", blob, r)
            maxd, kind, mind, vol = struct.unpack_from(e + "fiff", blob, r + 12)
            w.sound_emitters.append(
                SoundEmitter(i, (pos, maxd, kind, mind, vol)))

    # -- build ---------------------------------------------------------------
    def build(self, w, ctx=None):
        """Re-emit the static world. See `codecs.psswrite` for the whole of it.

        Kept as a delegation so the ownership table, the layout law and the
        seven verification invariants live in one module that can be read as
        the ownership graph made executable, rather than being spread through
        the parser.
        """
        from . import psswrite
        return psswrite.build(w, ctx)

    # -- spans ---------------------------------------------------------------
    def spans(self, w, blob, ctx=None):
        """Header, material array and texture/raster records; the rest carried.

        The flat counterpart to `rwstream`'s recursive walk. `.pss` is the
        codec where carrying matters most — it models 8.19% of a PS2 scene --
        and the ledger makes that visible as structure instead of leaving 92%
        of the file unaccounted for.

        Offsets come from the parsed records themselves (`Material.offset`,
        `Texture.offset`, `Raster.offset`), never from a re-derivation, so the
        ledger cannot drift from the parser. Sizes are the DWARF-proven ones
        audited in `SDK_AUDIT.md`: `PSSStaticWorld` 448, `PSSMaterial` 64,
        `RwTexture` 88, `RwRaster` 52.
        """
        led = spans_mod.SpanLedger(len(blob), self.name)
        size = len(blob)

        def claim(offset, length, owner, **kw):
            """Register only if the record really lies inside this file."""
            if offset is None or length <= 0:
                return
            if offset < 0 or offset + length > size:
                return
            led.own(offset, length, owner, **kw)

        claim(0, min(HEADER_SIZE, size), "pss/header",
              grade=provenance.OBS, claim="pss.header",
              editability=spans_mod.DERIVED,
              detail="PSSStaticWorld, %d bytes" % HEADER_SIZE)

        # T318: the claim is as long as the layout this file was solved to
        # (64 on PS2 and GameCube, 52 on Xbox). Claiming 64 on Xbox made each
        # record own the first 12 bytes of the next: 148 overlaps on one file.
        material_size = (w.material_layout or MATERIAL_PS2).size
        for m in w.materials:
            claim(m.offset, material_size, "pss/material[%d]" % m.index,
                  grade=provenance.OBS, claim="pss.material",
                  editability=spans_mod.EDITABLE,
                  detail="PSSMaterial")

        for t in w.rw_textures:
            claim(t.offset, TEXTURE_SIZE, "pss/texture[%d]" % t.index,
                  grade=provenance.OBS, claim="pss.texture",
                  editability=spans_mod.EDITABLE,
                  detail=t.label())
            r = t.raster
            if r is not None:
                claim(r.offset, RASTER_SIZE, "pss/raster[%d]" % t.index,
                      grade=provenance.OBS, claim="pss.raster",
                      editability=spans_mod.DERIVED,
                      detail=r.label())

        return led.seal(reason=spans_mod.NOT_MODELLED, owner="pss/(unmodelled)")

    # -- validate ------------------------------------------------------------
    def validate(self, w, ctx=None):
        c = Checker(self.name)
        if w.generation == BURNOUT1_GEN:
            return self._validate_burnout1(c, w)
        # **Warn on an unknown REVISION, not an unknown platform.** The old
        # check tested the low half against three retail platform codes and
        # fired on all 62 Burnout 2 PS2 prototype and demo worlds, which are
        # revisions 0x10/0x11/0x12 of the same format and parse correctly.
        # A revision the corpus has not shown is the real finding.
        c.warn((MAGIC16, w.revision) in REVISIONS, "UNKNOWN_REVISION",
               "mxPSSVersionNumber is %#010x; revision 0x%02X is not one the "
               "corpus has shown, so this layout may differ in ways nothing "
               "here checks" % (w.version, w.revision), claim="pss.image")
        c.warn(w.resolved, "BASE_UNRESOLVED",
               "the load base could not be solved: %s. Counts and weather "
               "settings still read, but every pointer table is out of reach "
               "until the platform's layout is modeled" % w.base_reason,
               claim="pss.platform")
        if not w.resolved:
            return self._finish(c, w, 0)
        c.warn(not w.object_layout_reason, "OBJECT_LAYOUT",
               "%s. The header counts, weather settings, ambient sound "
               "emitters and the streamed-world index still read; the "
               "geometry does not" % w.object_layout_reason,
               claim="pss.platform")
        stray = [o for o in w.objects if o.undecoded_reason]
        c.warn(not stray, "PIPELINE_NOT_MODELLED",
               "%d of %d render objects %s data this codec does not model "
               "yet (%s)" % (len(stray), len(w.objects),
                             plural(len(stray), "holds", "hold"),
                             stray[0].undecoded_reason if stray else ""),
               claim="pss.renderobjects")
        wild = [o for o in w.objects
                if o.gx is None and o.pipeline not in PIPELINES]
        c.error(not wild, "PIPELINE_ID",
                "%s a pipeline id outside 0..7, so the record stride is wrong"
                % counted(len(wild), "render object declares",
                          "render objects declare"),
                claim="pss.instancestride")
        self._check_stream_table(c, w)
        semantic = sum(o.data_size for o in w.decoded_objects())
        c.unmodelled(max(0, len(w.blob) - HEADER_SIZE - semantic),
                     "textures, material tables, collision hulls and padding")
        return self._finish(c, w, semantic)

    def _check_stream_table(self, c, w):
        n = max(w.counts["original_hulls"], 0)
        if not n:
            return
        c.error(len(w.stream_1p) == n, "STREAM_TABLE",
                "mnNumOriginalHulls is %d but only %d PSSStreamLocation "
                "records are readable" % (n, len(w.stream_1p)),
                claim="pss.streamtable")
        for label, table in (("1P", w.stream_1p), ("2P", w.stream_2p)):
            if len(table) != n:
                continue
            gaps = [i for i in range(n - 1)
                    if table[i][0] + table[i][1] != table[i + 1][0]]
            c.error(not gaps, "STREAM_GAPS",
                    "the %s stream table is not contiguous: %s, first "
                    "after unit %d" % (label, counted(len(gaps), "gap"),
                                       gaps[0] if gaps else -1),
                    claim="pss.streamtable")
            c.error(table[0][0] == 0, "STREAM_START",
                    "the %s stream table starts at %d, not 0"
                    % (label, table[0][0]), claim="pss.streamtable")

    def _finish(self, c, w, semantic):
        rep = c.done()
        rep.stats["bytes_total"] = len(w.blob)
        rep.stats["bytes_structural"] = HEADER_SIZE
        rep.stats["bytes_semantic"] = semantic
        rep.stats["objects"] = len(w.objects)
        rep.stats["materials"] = len(w.materials)
        rep.stats["vertices"] = w.vertex_count()
        rep.stats["stream_units"] = len(w.stream_1p)
        return rep

    def cross_check(self, w, psw_size, two_player=False):
        """Does the stream table describe a `.psw` of exactly this length?"""
        table = w.stream_table(two_player)
        if not table:
            return None
        total = sum(size for _, size in table)
        return {"units": len(table), "declared_bytes": total,
                "psw_bytes": psw_size, "matches": total == psw_size}

    # -- outline -------------------------------------------------------------
    def outline(self, w, ctx=None):
        root = OutlineNode(
            "Burnout 2 static world", kind=outline_mod.CONTAINER,
            size=len(w.blob), offset=0, grade=provenance.OBS,
            detail="version %#010x (%s), %d materials, %d render objects"
                   % (w.version, w.platform, len(w.materials), len(w.objects)))
        head = OutlineNode("PSSStaticWorld", kind=outline_mod.CONTAINER,
                           size=HEADER_SIZE, offset=0, grade=provenance.OBS,
                           detail=(("load base %#010x" % w.base) if w.resolved
                                   else w.base_reason))
        for key in sorted(w.counts):
            head.add(OutlineNode(key, kind=outline_mod.LEAF, size=4,
                                 grade=provenance.OBS,
                                 detail=str(w.counts[key])))
        root.add(head)
        if w.weather:
            wx = OutlineNode("maWeatherInfo : PSSSceneInformation[3]",
                             kind=outline_mod.CONTAINER,
                             size=SCENE_INFO_SIZE * WEATHER_STATES,
                             offset=OFF_WEATHER, grade=provenance.SUP,
                             detail="one scene setup per EPSSWeather state")
            for i, state in enumerate(("OFF", "ON_MIN", "ON_MAX")):
                info = w.weather[i]
                wx.add(OutlineNode(
                    state, kind=outline_mod.CONTAINER, size=SCENE_INFO_SIZE,
                    offset=OFF_WEATHER + i * SCENE_INFO_SIZE,
                    grade=provenance.SUP,
                    detail="fog %.0f..%.0f, sun %s"
                           % (info["fog_start"], info["fog_end"],
                              "on" if info["draw_sun"] else "off")))
            root.add(wx)
        if not w.resolved:
            return root
        for kind in ("sky", "backdrop", "backdrop_alpha", "water", "chevron",
                     "instance", "lit_instance", "prop"):
            group = [o for o in w.objects if o.kind == kind]
            if not group:
                continue
            node = OutlineNode(kind, kind=outline_mod.CONTAINER, size=0,
                               offset=group[0].record_offset,
                               grade=provenance.OBS,
                               detail="%s, %s"
                                      % (counted(len(group), "object"),
                                         counted(sum(o.vertex_count()
                                                     for o in group), "vert")))
            for obj in group:
                node.add(self._object_node(obj))
            root.add(node)
        if w.stream_1p:
            root.add(OutlineNode(
                "mapStreamSeekOffsets1P : PSSStreamLocation[]",
                kind=outline_mod.CONTAINER,
                size=STREAM_LOCATION_SIZE * len(w.stream_1p),
                grade=provenance.OBS,
                detail="%d stream units describing %s of .psw"
                       % (len(w.stream_1p),
                          _bytes(sum(s for _, s in w.stream_1p)))))
        if w.sound_emitters:
            root.add(OutlineNode(
                "mpSoundObjects : PSSAmbientSoundObject[]",
                kind=outline_mod.CONTAINER,
                size=SOUND_OBJECT_SIZE * len(w.sound_emitters),
                grade=provenance.OBS,
                detail=counted(len(w.sound_emitters), "ambient emitter")))
        return root

    def _object_node(self, obj):
        node = OutlineNode("GsPS2RenderObject %s" % obj.label(),
                           kind=outline_mod.CONTAINER,
                           size=RENDER_OBJECT_SIZE, offset=obj.record_offset,
                           grade=provenance.OBS,
                           detail=("%d verts" % obj.vertex_count()
                                   + (", radius %.1f" % obj.radius
                                      if obj.radius else "")))
        if obj.undecoded_reason:
            node.add(OutlineNode("render data", kind=outline_mod.RAW,
                                 offset=obj.data_offset, grade=provenance.UNK,
                                 detail=obj.undecoded_reason))
        elif obj.gx is not None:
            node.add(OutlineNode("GX display list", kind=outline_mod.LEAF,
                                 size=obj.gx[1].list_size,
                                 offset=obj.data_offset, grade=provenance.OBS,
                                 detail="material %d" % obj.gx[1].material))
        elif obj.decoded:
            node.add(OutlineNode("DMA chain" if obj.block is not None
                                 else "vertex and index buffers",
                                 kind=outline_mod.LEAF,
                                 size=obj.data_size, offset=obj.data_offset,
                                 grade=provenance.OBS,
                                 detail=obj.describe()))
        return node

    # -- previews ------------------------------------------------------------
    def previews(self, w, ctx=None):
        out = {}
        scene = self.scene(w)
        if scene.meshes:
            out[preview.SCENE] = scene
        images = self.images(w)
        if images:
            out[preview.IMAGE] = images
        return out

    def images(self, w):
        """The track's own textures, as `core.preview.ImageTrack` rows.

        A `.pss` is a memory image, so its `RwRaster` records already hold
        resolved offsets for the pixels and the palette — this codec has read
        them for as long as it has read materials. What was missing was anything
        that could turn them into color, and `model.pixels` now can, for the
        depth the corpus confirmed.

        Unlike a `.dic` payload there are no GS transfer packets here: the
        engine's loader has already unpacked the upload, so `pixels_offset`
        addresses the indices directly. The interleave is the same one, and the
        same evidence covers it — de-interleaving a world texture drops its
        neighbor variation from 24.21 to 9.55, the signature of a page layout
        being undone rather than applied.
        """
        from ..model import pixels as px
        tracks = []
        planes = gcstatic.alpha_textures(w)
        for tex in getattr(w, "rw_textures", ()) or ():
            r = getattr(tex, "raster", None)
            if r is None or not r.width or not r.height:
                continue
            rgba = note = None
            # **A GX format is named, not inferred from depth.** CMPR and I4
            # are both depth 4 and are unrelated encodings, so branching on
            # depth here would decode 2,542 intensity maps as compressed
            # color. The code comes from the raster's own extension.
            if getattr(r, "gx_format", None) is not None and r.pixels_offset:
                code = r.gx_format
                rgba = gcstatic.raster_loader(
                    w, r, planes.get(w.base + tex.offset) if planes else None)
                if rgba is None:
                    note = ("GameCube GX format %s (0x%02X) has no decoder. "
                            "The pixels are present and located; only this "
                            "encoding is unread."
                            % (px.GX_FORMAT_NAME.get(code, "?"), code))
                else:
                    note = ("GameCube %s, tiled, from the native raster "
                            "extension at raster+%d. Evidence claim "
                            "rwtex.gc_pixels [SUP]."
                            % (px.GX_FORMAT_NAME.get(code, "0x%02X" % code),
                               GC_EXT_PIXELS))
                    if planes and w.base + tex.offset in planes:
                        note += gcstatic.plane_note(
                            planes[w.base + tex.offset])
            elif getattr(r, "dxt_format", None) is not None and r.pixels_offset:
                code = r.dxt_format
                entry = D3DFMT_BLOCKS.get(code)
                if entry is None:
                    note = ("Xbox D3DFORMAT %d has no decoder. The pixels are "
                            "present and located; only this encoding is unread."
                            % code)
                else:
                    block, mode = entry
                    try:
                        rgba = px.decode_blocks(w.blob, r.pixels_offset,
                                                r.width, r.height, block, mode)
                        note = ("Xbox D3DFMT_DXT%d, from the native raster "
                                "extension at raster+%d. Evidence claim "
                                "rwtex.xbox_pixels [SUP]."
                                % (1 if code == 0x0C else (3 if code == 0x0E
                                                           else 5),
                                   XB_EXT_PIXELS))
                    except Exception:                   # noqa: BLE001
                        rgba = None
            elif r.depth in PS2_IMAGE_DEPTHS and r.pixels_offset                     and r.palette_offset:
                try:
                    idx = px.ps2_indices(w.blob, r.pixels_offset, r.width,
                                         r.height, r.depth)
                    pal = px.clut_rgba(w.blob, r.palette_offset,
                                       256 if r.depth == 8 else 16)
                    rgba = px.indexed_to_rgba(idx, pal, r.width, r.height)
                    note = ("PS2 %d-bit indexed, palette at +%d. Evidence "
                            "claim rwtex.ps2_pixels [SUP]."
                            % (r.depth, r.palette_offset))
                except Exception:                       # noqa: BLE001
                    rgba = None
            if rgba is None:
                # "No pixels" and "pixels in a layout we cannot read" are
                # different statements, and the GameCube worlds are the first
                # case: all 202 rasters in a GC `.pss` have a null
                # `pixels_offset`. Reporting them as an unresolved interleave
                # would blame the wrong thing — there is nothing to interleave.
                if not r.pixels_offset or not r.palette_offset:
                    note = ("this raster carries no pixel data: its "
                            "mpPixels%s is null, so there is nothing to decode "
                            "rather than something undecoded."
                            % ("" if not r.pixels_offset else "/mpPalette"))
                else:
                    note = ("%d-bit indexed: this depth's page interleave is "
                            "not established -- checked against the Xbox copies "
                            "it lands at a mean RGB difference of 35.6 against "
                            "3.5 for 8-bit. See rwtexture.PS2_DECODED_DEPTHS."
                            % (r.depth or 0))
            tracks.append(preview.ImageTrack(
                label=tex.name or "(unnamed)", width=r.width, height=r.height,
                rgba=rgba, note=note, obj=tex))
        return tracks

    def scene(self, w, source=""):
        """The static world's triangles, each carrying the material it draws with.

        **The mesh rule is `static_mesh`'s and is stated there**, because the
        semantic projector builds this same geometry and read a different rule
        until 2026-09-07 (register row RC-V26): `obj.pipeline_name` is render
        state, not a texture — the rule `codecs/rcx.py` already follows, and
        `codecs.rcx.car_mesh` is the shape this now takes. Passing it here made
        every static world report six missing textures called `PRELITWORLD`,
        `PRELITWORLD_WATER` and so on, none of which is a texture name and
        none of which anything can ever hold.

        Unlike a `.psw`, this file's `mePipelineID` is genuinely serialized --
        valid on 1,090 of 1,090 objects across the 30 PS2 retail tracks — so
        it stays on `obj.label()`, where it is true. It is simply not a
        material.

        **The material is `object_material()`**, and until 2026-08-14 nothing
        asked for it: this method's own docstring asserted that a
        `GsPS2RenderObject` "carries neither" a texture nor a material slot,
        which is false — it carries the slot twice. Every resident object in
        both generations reached Blender white because of that sentence.

        A material the two witnesses do not agree on gets **no** name rather
        than a default, exactly as `psw.scene` leaves an unassigned mesh
        unnamed: inventing one is the fabrication `mePipelineID` already cost
        this project once.

        **Every mesh says which array it came out of** (`srcsdk.object_role`,
        register row RC-V2). `obj.kind` is the pointer field `_read_objects`
        reached the record through -- `instance`, `lit_instance`, `prop`,
        `sky`, `backdrop`, `backdrop_alpha`, `water`, `chevron` -- and those,
        **together with Generation 0's `sky_s`** (`B1_CLUMPS` normalized by
        `B1_SCENE_ROLE`; register row RC-V23 gave it the row it lacked), are
        exactly the keys of `semantics.explorer.classify.PSS_OBJECTS`, so
        a consumer reads a decoded fact rather than classifying a name. Until
        this landed the 1,118 meshes of the 30 PS2 retail worlds arrived with
        no role at all and every one of them was called `visible`, including
        the props `CStaticWorld::AnimateProps` moves.

        The role rides on `mesh_extras`, the level `codecs.tra` and
        `codecs.bgvmodel` use. **The geometry is unchanged**: a scene with no
        explicit instances already draws each mesh once at the identity
        (`model/mesh.py:196-206`), so the placements written here are that
        same list made explicit, with each label the mesh's own name. Measured
        before and after over the 30 PS2, 30 Xbox and 30 GameCube `.pss`:
        node count, node transforms, mesh buffers, accessors and materials
        byte-identical; `extras` appear.
        """
        if w.generation == BURNOUT1_GEN:
            return self._burnout1_scene(w)
        scene = mesh_mod.Scene(name="static world")
        names = self.material_names(w)
        from ..model.drawstate import from_pss, worn_by
        states = {m.index: from_pss(m, source) for m in w.materials}
        for obj in w.decoded_objects():
            texture = self.object_texture(w, obj, names)
            m = (gcstatic.object_mesh(w, obj, obj.label(), texture)
                 if obj.gx is not None else
                 obj.native_mesh(w.blob, obj.label(), _static_materials(texture)))
            if m is None and obj.gx is None:
                m = static_mesh(w.blob, obj.block, w.endian, name=obj.label(),
                                texture=texture,
                                float_instanced_normals=obj.kind in
                                ("lit_instance", "prop"),
                                colour_carries_adc=w.colour_carries_adc)
            if m is not None and m.vertices:
                slot = self.object_material(w, obj)
                m.draw_state = worn_by(states.get(slot), m)
                index = scene.add_mesh(m)
                extras = {"srcsdk.object_role": obj.kind}
                if obj.kind in ("backdrop", "backdrop_alpha"):
                    extras["srcsdk.backdrop"] = obj.index
                scene.place(index, None, m.name, mesh_extras=extras)
        return scene

    def _validate_burnout1(self, c, w):
        """Generation 0's own checks. **Its own, because the questions differ.**

        Every Generation 1 check here asks about something Generation 0 does
        not have — a pipeline id, a render-object stride, a stream table, a
        material layout — and running them raised `KeyError: 'original_hulls'`
        out of the middle of `validate()`. That is a fact about the SDK, not
        about the file, which is exactly the split `codecs.base.attempt`
        exists to keep visible: the Explorer showed a DEFECT, not a refusal,
        and the parity audit caught it on its first run.

        What is worth checking here is what the format actually states:

          * the declared `fileSize` against the real one — the same oracle
            that settles byte order, so a disagreement means one of the two
            readings is wrong;
          * every header pointer resolving inside the image;
          * the base having been *measured* from self-pointers rather than
            inferred from a bound.
        """
        c.warn(w.declared_size == len(w.blob), "SIZE_DISAGREES",
               "the header declares %s bytes and the file is %d"
               % (w.declared_size, len(w.blob)), claim="pss.image")
        c.warn(w.resolved, "BASE_UNRESOLVED",
               "the load base could not be solved: %s" % w.base_reason,
               claim="pss.platform")
        if not w.resolved:
            return self._finish(c, w, 0)
        c.warn("self-pointer" in w.base_reason
               and "no self-pointer" not in w.base_reason,
               "BASE_FROM_BOUND",
               "the base was taken from a bound rather than measured from "
               "RwRaster self-pointers (%s), so every offset below rests on "
               "the assumption that the first object follows the header "
               "immediately -- which is false on GameCube" % w.base_reason,
               claim="pss.platform")
        empty = [g.name for g in w.clumps if not g.atomics]
        c.warn(not empty, "CLUMP_EMPTY",
               "%s no atomic at all (%s), which on a "
               "resolved image means the list walk did not follow"
               % (counted(len(empty), "scenery clump names",
                          "scenery clumps name"), ", ".join(empty)), claim="pss.image")
        loose = [t for t in w.rw_textures if t.raster is None]
        c.warn(not loose, "TEXTURE_NO_RASTER",
               "%s no raster" % counted(len(loose), "texture names",
                                        "textures name"),
               claim="pss.raster")
        semantic = B1_HEADER_SIZE
        c.unmodelled(max(0, len(w.blob) - semantic),
                     "scenery geometry, rasters and RenderWare object headers")
        return self._finish(c, w, semantic)

    def _burnout1_scene(self, w):
        """The four scenery clumps, each atomic drawn however it stored itself.

        **The walk is `burnout1_objects`' and is stated there**, because the
        semantic projector needs the same objects and read Generation 1's
        empty array instead (register row RC-V27). What is left here is the
        scene: one placement per drawn object, at the identity, carrying the
        role its clump states.

        **Its clumps say which one they are too** (register row RC-V2). The
        role is the same normalized word the label already carries -- the
        normalization is three lines below, and its own note says this is
        *"where the two vocabularies meet"* -- so a consumer reads the tag
        rather than parsing `sky[3]`.

        **All four have a taxonomy row now** (register row RC-V23).
        `pSkySClump` reached `classify.for_pss_object` as `sky_s` and came
        back `unknown` — FLAGGED and drawn, never hidden, which was the
        taxonomy working and a real gap in it, and not this codec's to close:
        inventing a row here would be the second owner RC-V2 exists to remove.
        It was closed where it belonged, in the registry, with the measurement
        that supports it — 27 atomics in 37 meshes across all 16 Burnout 1 PS2
        `.pss`, vertices spanning 1295.30 to 3776.46 against `mpSky`'s unit
        dome. Nothing here changed for it.
        """
        scene = mesh_mod.Scene(name="static world (scenery)")
        pieces = {group.name: group.pieces for group in w.clumps}
        for item in burnout1_objects(w):
            extras = {"srcsdk.object_role": item.role}
            if item.role == "sky_s":
                extras["srcsdk.backdrop"] = pieces[item.clump][item.index]
            scene.place(scene.add_mesh(item.mesh), None, item.mesh.name,
                        mesh_extras=extras)
        return scene


# ---- helpers ---------------------------------------------------------------
#: One drawn Generation 0 scenery object: the word its clump carries, which
#: clump and which atomic it came out of, the mesh, and where the geometry is.
#: A record rather than a bare mesh, because the semantic projector needs the
#: address and the role and would otherwise parse them back out of a name.
B1SceneObject = collections.namedtuple(
    "B1SceneObject", "role clump index label mesh offset")


def burnout1_objects(w):
    """Every drawn object of a **Generation 0** static world, in file order.

    **The Generation 0 accessor both routes read** (register row RC-V27).
    `w.objects` is Generation 1's `GsPS2RenderObject` array and a Burnout 1
    `.pss` has none: its scenery is four RenderWare clumps of atomics
    (`B1_CLUMPS`), and `semantics.explorer.build._project_pss` read the empty
    array, so **16 of 16 Burnout 1 PS2 `.pss` projected to a root with no
    children at all** while this codec decoded 94 meshes out of the same bytes
    (measured 2026-09-07, `reconciliation/harnesses/pssroutes.py`). A projector
    that reads one generation's array is a capability nothing can reach for the
    other.

    **Two storage forms live in one file, and that is what made them
    readable.** The sky and the water are *persistent* geometries: their arrays
    were dropped after instancing and the drawable form is a DMA chain behind
    the mesh cache (`model.rwinstance`), so one atomic yields one object per
    cache entry. The chevrons are not — `instanceFlags` is 0 and `numVertices`
    is 512 — so they still carry plain `RwV3d` positions and an `RpTriangle`
    list, one object per atomic. Having both in one file is why the mesh cache
    was found at all: the chevron clump is the control that proves the walk is
    reading geometry and not noise.

    `role` is the same normalized word the label carries (`B1_SCENE_ROLE`,
    register rows RC-V2 and RC-V23) and is what `scene()` attaches as
    `srcsdk.object_role`; a consumer reads it here rather than parsing
    ``sky[3]``.
    """
    blob, e = w.blob, w.endian

    def rel(pointer):
        got = w.offset_of(pointer)
        return got if got is not None else -1

    for group in w.clumps:
        role = B1_SCENE_ROLE.get(group.name, group.name)
        for i, (geom, gp) in enumerate(group.atomics):
            label = "%s[%d]" % (role, i)
            if e == ">":
                names = _b1_mesh_textures(
                    w, b1gcstatic.mesh_materials(w, geom))
                for m in b1gcstatic.meshes(w, geom, label, names):
                    if m.vertices:
                        yield B1SceneObject(role, group.name, i, label, m,
                                            geom)
                continue
            if rwinstance.is_persistent(blob, e, geom):
                names = _b1_mesh_textures(
                    w, rwinstance.mesh_materials(blob, e, geom, rel))
                for entry in rwinstance.entries(blob, e, geom, gp, rel,
                                                len(blob)):
                    try:
                        block = ps2dma.walk(blob, entry.data, entry.span,
                                            path="pss/%s" % label)
                    except BinaryError:
                        continue
                    m = ps2mesh.build_mesh(
                        blob, block, e,
                        name="%s.%d" % (label, entry.index),
                        materials=names[entry.index:entry.index + 1],
                        # RenderWare's own pipeline, not Criterion's --
                        # see `ps2mesh.adc_flags`.
                        colour_carries_adc=False)
                    if m is not None and m.vertices:
                        yield B1SceneObject(role, group.name, i, label, m,
                                            geom)
                continue
            m = _b1_plain_mesh(w, geom, label)
            if m is not None and m.vertices:
                mats, count = struct.unpack_from(e + "Ii", blob,
                                                 geom + B1_GEOM_MATLIST)
                at = w.offset_of(mats)
                if at is not None and 0 < count <= 512:
                    m.materials = _b1_mesh_textures(
                        w, struct.unpack_from(e + "%dI" % count, blob, at))
                yield B1SceneObject(role, group.name, i, label, m, geom)


def _b1_mesh_textures(w, materials):
    """The texture name each `RpMaterial` pointer draws with, positionally.

    A material naming no texture is flat on purpose and is called that, as
    Generation 1's are (`UNTEXTURED_PREFIX`).
    """
    by_pointer = {w.base + t.offset: t.name for t in w.rw_textures}
    out = []
    for i, pointer in enumerate(materials):
        at = w.offset_of(pointer)
        texture = 0
        if at is not None and at + 4 <= len(w.blob):
            texture, = struct.unpack_from(w.endian + "I", w.blob,
                                          at + B1_MATERIAL_TEXTURE)
        out.append(by_pointer.get(texture)
                   or (unresolved_material_name(i) if texture
                       else untextured_material_name(i)))
    return out


def _static_materials(texture):
    """The material list a resident render object's mesh carries.

    One expression, because both the codec and the projector build it and a
    second spelling is how the two routes disagreed in the first place.
    """
    return [texture] if texture else []


def static_mesh(blob, block, endian="<", name="mesh", texture="",
                float_instanced_normals=False, colour_carries_adc=True):
    """One **Generation 1** resident render object → a `mesh.Mesh`, under the
    one rule a `.pss` mesh answers to. **Public because two routes build this
    geometry and both must read the same rule** (register row RC-V26): this
    codec's `scene()`, and `semantics.explorer.build._project_pss`, which
    projects the same bytes into the semantic scene that the incumbent's 3D
    View, `diagnostics.diagnose_scene` and `cli.py` read. The shape is
    `codecs.rcx.car_mesh`'s, and for the same reason — RC-V14b was this defect
    one projector over.

    **The material is `object_material()`'s texture, and a pipeline name is
    not one.** `obj.pipeline_name` is render state. Passing it as the material
    made every static world report six missing textures called `PRELITWORLD`,
    `PRELITWORLD_WATER`, `PRELITWORLD_BFC_GLASS` and so on, none of which is a
    texture name and none of which anything can ever hold:
    `resolve.material_bindings` reports them `missing`, and an artist opening
    the model finds a slot bound to nothing. Measured 2026-09-07 over the 30
    Burnout 2 NTSC-U PS2 retail `.pss`: the semantic route published **1,118
    material entries drawn from 8 pipeline names**, and this codec published
    the same 1,118 entries drawn from **149 texture names the file states**.
    Identical geometry, one decode described two ways.

    `mePipelineID` stays available as `obj.pipeline_name` and on `obj.label()`,
    where it is true — unlike in `.rcx` it is genuinely serialized, valid on
    1,090 of 1,090 objects across the 30 retail tracks. It is simply not a
    material.

    A material the two witnesses do not agree on gets **no** name rather than
    a default, exactly as `psw.scene` leaves an unassigned mesh unnamed:
    inventing one is the fabrication `mePipelineID` already cost this project
    once.

    Strip topology and array roles belong to `model.ps2mesh`, not here: `.psw`
    and `.rcx` reach the same PS2 packets by another route.

    `colour_carries_adc` is the world's `StaticWorld.colour_carries_adc`;
    `scene()` passes it, so the codec and `model.worldedit.decode` read one
    answer (2026-12-12). The default is that answer for every Generation 1
    file this function is called on.
    """
    return ps2mesh.build_mesh(
        blob, block, endian, name=name,
        materials=_static_materials(texture),
        colour_carries_adc=colour_carries_adc,
        float_instanced_normals=float_instanced_normals)


def _endian_of(blob):
    if len(blob) < HEADER_SIZE:
        return None
    for endian in ("<", ">"):
        ver, = struct.unpack_from(endian + "I", blob, OFF_VERSION)
        if (ver >> 16) == MAGIC16:
            return endian
    return None


def _solve_base(blob, endian):
    """Solve for the load address the file's absolute pointers assume.

    Every non-zero header pointer has to land inside the file, which bounds the
    base from both sides, and the load buffer is page aligned — so a correct
    file leaves exactly one candidate. On Xbox the pointers span far less than
    the file, so bounds alone leave several candidates, and `_vote_base` decides.
    "Unsolved" is still the answer when neither settles it.
    """
    pointers = []
    for off in POINTER_OFFSETS:
        value, = struct.unpack_from(endian + "I", blob, off)
        if value:
            pointers.append(value)
    if not pointers:
        return None, "the header holds no non-zero pointers"
    low = max(pointers) - len(blob) + 1
    high = min(pointers) - HEADER_SIZE
    outliers = []
    if high < low:
        # **A header word that is not a pointer must not veto the base**
        # (2026-11-12, from lane b2xworld's lead of 2026-10-11, B2X-0010).
        # Xbox MNTL/MNTS hold 0x0076C940 / 0x0076A750 (0x0076A740 on the RF
        # prototype MNTS) at both +52 and +432 beside 0x838..... pointers,
        # which no load base can reconcile; that left 12 files with no base
        # and 6,548 world meshes per Xbox build with no material. Keep the
        # largest set of pointers that fits one file, only when it drops at
        # most two words; the self-pointer vote below must still elect the
        # base on its own, so bounds never decide such a file.
        cluster = _largest_cluster(pointers, len(blob))
        if len(cluster) < 3 or len(pointers) - len(cluster) > 2:
            return None, ("the header's pointers span %d bytes but the file is "
                          "%d, so they do not address this file"
                          % (max(pointers) - min(pointers), len(blob)))
        outliers = sorted(set(p for p in pointers if p not in cluster))
        pointers = cluster
        low = max(pointers) - len(blob) + 1
        high = min(pointers) - HEADER_SIZE
        if high < low:
            return None, "no single file holds the header's pointer cluster"
    first = (low + PAGE - 1) // PAGE * PAGE
    candidates = list(range(first, high + 1, PAGE))
    if outliers:
        # Bounds alone never decide a file whose header disagreed with itself.
        base, votes = (_vote_base(blob, endian, candidates[0], candidates[-1])
                       if candidates else (None, 0))
        if base is None:
            return None, ("header words %s are not pointers into this file and "
                          "the rest leave the base undetermined"
                          % ", ".join("%#x" % v for v in outliers))
        return base, ("header words %s are not pointers into this file; the "
                      "rest fit %d page-aligned bases, solved to %#x by %d "
                      "self-pointers (RwRaster.parent)"
                      % (", ".join("%#x" % v for v in outliers),
                         len(candidates), base, votes))
    if len(candidates) == 1:
        return candidates[0], ""
    if not candidates:
        return None, ("no page-aligned load base fits between %#x and %#x"
                      % (low, high))
    # **Bounds leave Xbox ambiguous; a self-pointer does not.** RenderWare sets
    # `RwRaster.parent` to the raster's own address, so somewhere in the file a
    # word `W` at offset `O` satisfies `W - O == base` exactly — an equation
    # rather than an inequality. Every raster votes for the same value and
    # nothing else does.
    #
    # Validated where the answer was already known by an independent route:
    # PS2 `APTL.PSS` votes 0x009A8000 with **160** ballots and GameCube
    # 0x80446000 with **209**, both matching the bounds solution exactly, and
    # both vote counts equal that file's texture count. Applied to Xbox, which
    # bounds cannot solve, it returns 0x8381C000 with **160** votes against 1
    # for the runner-up — and the Xbox header declares 160 textures.
    base, votes = _vote_base(blob, endian, candidates[0], candidates[-1])
    if base is not None:
        return base, ("%d page-aligned bases fit the bounds; solved to %#x by "
                      "%d self-pointers (RwRaster.parent)"
                      % (len(candidates), base, votes))
    return None, ("%d page-aligned load bases fit (%#x..%#x), so the base is "
                  "not determined by this file alone"
                  % (len(candidates), candidates[0], candidates[-1]))


def _largest_cluster(pointers, size):
    """The largest multiset of `pointers` whose span fits inside `size` bytes."""
    ordered = sorted(pointers)
    best, j = [], 0
    for i in range(len(ordered)):
        while ordered[i] - ordered[j] >= size:
            j += 1
        if i + 1 - j > len(best):
            best = ordered[j:i + 1]
    return best


def header_non_pointers(blob, endian, base):
    """`{header offset: word}` for non-zero pointer slots that do not address
    this file at `base`.

    Empty on every solved file but the 12 Xbox MNTL/MNTS `.pss`, whose +52
    (`OFF_PROPS`) and +432 (`OFF_PROPS_BACKUP`) words `_solve_base` set aside
    (B2X-0010). What those two values mean is **unmeasured**; the writer
    carries them unchanged rather than recomputing a pointer they are not.
    """
    if base is None:
        return {}
    out = {}
    for off in POINTER_OFFSETS:
        value, = struct.unpack_from(endian + "I", blob, off)
        if value and not 0 <= value - base < len(blob):
            out[off] = value
    return out


#: How many times the winning self-pointer base must beat the runner-up before
#: it is trusted. A structure pointing at itself is rare enough that a real
#: answer wins by orders of magnitude — the measured margins are 160:1 on
#: Xbox and 160:0 / 209:0 on PS2 and GameCube — so a narrow win means the
#: relation is not present and the file should stay unsolved.
VOTE_MARGIN = 8


def _vote_base(blob, endian, low, high):
    """`(base, votes)` from self-pointers, or `(None, 0)` if not decisive."""
    votes = {}
    fmt = endian + "I"
    for off in range(0, len(blob) - 3, 4):
        value, = struct.unpack_from(fmt, blob, off)
        if not value:
            continue
        base = value - off
        if base % PAGE or not low <= base <= high:
            continue
        votes[base] = votes.get(base, 0) + 1
    if not votes:
        return None, 0
    ranked = sorted(votes.items(), key=lambda kv: -kv[1])
    best, count = ranked[0]
    runner = ranked[1][1] if len(ranked) > 1 else 0
    if count >= VOTE_MARGIN and count >= runner * VOTE_MARGIN:
        return best, count
    return None, 0


def _records_read(w, pointer, count, stride):
    """Does every record in a fixed-stride array look like a render object?"""
    off = w.offset_of(pointer)
    if off is None or count <= 0:
        return True
    if off + stride * count > len(w.blob):
        return False
    for i in range(count):
        pipe, data = struct.unpack_from(w.endian + "II", w.blob,
                                        off + i * stride)
        if pipe not in PIPELINES or (data and w.offset_of(data) is None):
            return False
    return True


def _solve_stride(w, pointer, count):
    """Which record stride makes *every* record in the array read sensibly.

    The Aug 5 DWARF says 32 and retail writes 48. Rather than pick one, try
    each and require the whole array to validate: a pipeline id below 8 and a
    render pointer that resolves. A wrong stride fails on the second record.
    """
    off = w.offset_of(pointer)
    if off is None or count < 2:
        return INSTANCE_STRIDE_CANDIDATES[0]
    for stride in INSTANCE_STRIDE_CANDIDATES:
        if off + stride * count > len(w.blob):
            continue
        ok = True
        for i in range(count):
            pipe, data = struct.unpack_from(w.endian + "II", w.blob,
                                            off + i * stride)
            if pipe not in PIPELINES or (data and w.offset_of(data) is None):
                ok = False
                break
        if ok:
            return stride
    return None


def _stream_table(w, pointer, count):
    off = w.offset_of(pointer)
    if off is None or count <= 0:
        return []
    end = off + count * STREAM_LOCATION_SIZE
    if end > len(w.blob):
        return []
    flat = struct.unpack_from(w.endian + "%dI" % (2 * count), w.blob, off)
    return [(flat[i * 2], flat[i * 2 + 1]) for i in range(count)]


def _scene_information(blob, endian, off):
    """One `PSSSceneInformation`. **All eleven members, all 96 bytes.**

    `mSkyDarkener` (+52) and `mSunCoronaColour` (+64) were carried unread here
    until the August 5 DWARF was consulted for this type; they are declared,
    not anonymous. `mlPadding` (+88) is padding by declaration and is the only
    span this does not surface.
    """
    fog_start, fog_end = struct.unpack_from(endian + "2f", blob, off + 56)
    draw_sun, draw_coronas = struct.unpack_from(endian + "2i", blob, off + 80)
    return {"ambient": struct.unpack_from(endian + "4f", blob, off),
            "directional": struct.unpack_from(endian + "4f", blob, off + 16),
            "specular": struct.unpack_from(endian + "4f", blob, off + 32),
            "fog_colour": tuple(blob[off + 48:off + 52]),
            "sky_darkener": tuple(blob[off + 52:off + 56]),
            "fog_start": fog_start, "fog_end": fog_end,
            "sun_corona_colour": struct.unpack_from(endian + "4f", blob,
                                                    off + 64),
            "draw_sun": draw_sun, "draw_coronas": draw_coronas}


def _bytes(n):
    for unit in ("B", "KB", "MB", "GB"):
        if n < 1024 or unit == "GB":
            return "%.0f%s" % (n, unit) if unit == "B" else "%.1f%s" % (n, unit)
        n /= 1024.0


def register_texture_provider():
    """Claim `.pss` in `model.texturecapability`'s registry.

    **The codec that owns the format is the one that says it has a texture
    route.** Before this, `tools.textures` kept its own table of which
    extensions hold a writable raster, and every surface that wanted to know
    read that table — a second answer to a question this codec is the authority
    on. RC-T3.

    A function rather than a call at import: a registry that fills itself as a
    side effect of whichever codec a caller happened to touch first is a
    registry with no defined contents. `srcsdk.codecs.install()` calls this
    once, for all of them, at the moment the codec registry is complete.
    """
    from ..model import texturecapability as tc
    from ..model import textureedit as te
    return tc.register(tc.flat_provider(
        "world", (".pss",), PssCodec, te.world_survey, __name__))
