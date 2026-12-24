r"""
srcsdk.model.carbuild — assemble a whole Generation 2 vehicle payload from
authored geometry.

    authored meshes + a donor container  ->  a `.bgv` payload

`model.vehicleport` moves a Criterion vehicle's render regions into another
Criterion vehicle's container; `codecs.bgvrelayout` re-tiles one LOD's object
block and **refuses to grow it**; `codecs.bgvwrite` substitutes and refuses a
length change outright. None of the three can put geometry into a file that
did not already contain it. This module can, and it is what makes a vehicle
that never existed in a Criterion game a `.bgv`.

What is authored and what is carried
------------------------------------
**Authored** — every byte of the geometry region. The four LOD records, the
object and mesh records, and every render chain, built by `model.carencode`
from triangles the caller supplies.

**Carried by this assembler when no authored replacement is supplied** —
the versioned header prefix, the texture record and its palette layout, and
the two shadow proxy objects. The higher-level carauthor route can write an
author PNG into that texture layout. It generates the main rig, collision
hull and bounding boxes from the authored geometry, and writes a complete
tag table from Blender anchors; each has a source fallback when absent.

Superseded: "the tag-point arrays, the main bone rig, and both bounding
boxes. Each is a region this SDK can read and cannot yet author". That
blanket reason described an earlier stage of the pipeline.

**Authored into the donor's header** — the LOD table, the four object
pointers, the eighteen tag pointers, `munDataSize`, the wheel and body-part
matrices, the body-part types, both hinge arrays, the counts, the radii and
the wheel scales.

The layout, and why it is this one
----------------------------------
::

    +0                header, the donor's, patched
    +header_size      LOD 0 record (72 B) | object block | render chains
                      LOD 1 …
                      LOD 2 …
                      LOD 3 …
                      texture region      (moved as one blob)
                      shadow + tag region (moved as one blob)
                      padded to the sector

LOD 0 normally marks the end of the header. It may be absent, in which case
`mapLODData[0]` is zero and the version's measured header length supplies the
boundary; later LODs can retain their original offsets. A LOD's objects begin
at `record + 72` on 268 of 268 Burnout 3 records, and the six words between
the slot table and them are relocated by
the loader, so they are written as zero exactly as every stock record leaves
them.

**Both carried blobs move as single contiguous regions**, which is what keeps
their internal pointers valid without this module understanding them: a
`CGtTexture`'s `cpPixels` and `palette` are relative to its own record, a
shadow object's `mpaMeshes` is relative to its own record, and each of its
meshes' `mpRenderDataFirst`/`Rest` are relative to theirs. Only the pointers
*into* those blobs are file-absolute, and each moves by one constant: four
object pointers, eighteen tag pointers, and the **two** at
`bgvmodel.GEN2_TAIL_STRUCT_POINTERS`. This sentence read "eighteen tag
pointers" and stopped there, and the two it omitted were the whole of the
load-time crash in TEST-0088 through TEST-0095.

Every render chain, every LOD record and both blobs are placed on a **16-byte
boundary**. `model.vehicleport.QUADWORD` records what a relayout that broke
that cost: the body drew and every texture in the frame came back as static.

The size ceiling is the console's, not the format's
---------------------------------------------------
Burnout 3 PS2 holds player vehicles in six slots of **0x72000 = 466,944
bytes** (`tools.vehicleresident.POOLS`), and its own largest `.bgv` is exactly
that. `build` refuses a payload that does not fit, because a record larger
than its slot overwrites its neighbor.

Stdlib-only apart from the SDK.
"""
import collections
import hashlib
import struct

from ..codecs import bgv, bgvmodel
from ..bin import ps2dma
from ..bin.binio import BinaryError, OutOfBounds
from ..knowledge import authorseverity
from . import (carencode, mesh as mesh_mod, ps2mesh, vehiclebodyweights,
               vehicledeform, vehiclepartweights, vehicleraster, vehicletagauthor,
               vehicletagcheck)

#: Every `verify` finding is classified where it is raised, so the tier
#: travels with the sentence rather than being guessed from it later.
#: `knowledge.authorseverity` owns the ranking and the reason for each.
_F = authorseverity.Finding

#: Payloads are sector-aligned on 324 of 324 Generation 2 vehicles measured,
#: and `munDataSize` equals the payload length on the same 324.
SECTOR = 2048

#: The PS2 moves quadwords; every render block, LOD record and texture in the
#: corpus sits on one. Restated from `vehicleport` rather than re-derived.
QUADWORD = carencode.QUADWORD

#: `the-b3-player-vehicle-pool-is-six-slots-of-0x72000`.
SLOT_BYTES = 0x72000

#: Header fields this module writes, all Generation 2 offsets.
OFF_DATA_SIZE = 8
OFF_NUM_BODY_PARTS = 12
OFF_NUM_WHEELS = 13
OFF_MIN_LOD = 14
OFF_MAX_LOD = 16
OFF_OBJECT_RADIUS = 20
OFF_WHEEL_RADIUS = 24
OFF_WHEEL_SCALES = 28
#: CORRECTED 2026-08-31 (A-6): +44 was inside `marWheelScales`, so writing
#: six radii there would have clobbered wheel scales [4] and [5]. Latent only
#: because the write is gated on `BODY_PART_RADII_AUTHORED`, which is False
#: for this family.
OFF_BODY_PART_RADII = 52

#: A `CB4VehicleObject`'s `mrNormalShift`: `65537.0f`, and the constant the
#: normal array's offset mode is biased against. 2,572 of 2,572 Burnout 3
#: objects, and `carencode` derives the quantizer from it.
NORMAL_SHIFT = carencode.NORMAL_SHIFT_WORD

#: `mu8Alpha`. 100 on 6,420 of 6,893 measured meshes.
ALPHA_DRAWN = 100

#: `mu8Alpha` for a spinning wheel's **motion-blur disc**: 68, on the 473
#: meshes that carry it.
#:
#: **This was recorded here as "a mesh the engine does not draw", and that was
#: wrong.** The claim was never measured against the geometry; decoding it is
#: what settled the matter. Over `MSCLCAR1` the 68-alpha mesh is 29 vertices
#: with extent 0.039 x 0.371 x 0.374 — a flat plate 39 mm thick and 371 mm
#: across, centered on the axle and lying in the wheel's own plane. It appears
#: in **wheel slots 1 and 2 only, and only at LODs 2 and 3**, which is exactly
#: where a wheel is both close enough to see and turning fast enough to blur:
#: `mapWheelObject[1]` and `[2]` are the speed variants selected at 25 and
#: 50 m/s. Slot 0, the standing wheel, has no such mesh anywhere in the
#: corpus.
#:
#: A blur disc therefore has to be authored, and it has to be authored as its
#: **own mesh** — it shares the paint register with the rim and the tire and
#: differs from them only here, so any merge that keys on the texture slot
#: alone destroys it. See `tools.carauthor._merge_by_material`.
BLUR_ALPHA = 68

#: The `mu8Alpha` values the corpus uses at all. A mesh outside this set is
#: refused rather than written, because the field is read by the vehicle
#: renderer and an unmeasured value is not a shade — it is a guess.
ALPHA_VALUES = (ALPHA_DRAWN, BLUR_ALPHA)

#: Which `mapWheelObject` slots are the **speed variants**: slot 0 is the
#: standing wheel and 1 and 2 are selected as the wheel's own speed passes 25
#: and 50 m/s.
#:
#: **It is not true that only these two carry a motion-blur disc**, which is
#: what was written here first and what the corpus refused: over 536 files the
#: disc appears 680 times in slot 0 as well, mostly at the two coarse levels.
#: What *is* exceptionless is the role — 3,784 blur meshes, every one of them
#: on a wheel, against 41,924 body and body-part meshes of which none is — so
#: that is what `verify` gates on and this constant documents the selection
#: rather than licensing a refusal.
WHEEL_SPEED_SLOTS = (1, 2)

#: How far a wheel object's own bounding-box center may sit from its origin,
#: in meters.
#:
#: **The engine places a wheel with `maWheelMatrices[corner]`, so the geometry
#: must be authored about the hub** — a wheel that carries its position in its
#: vertices is drawn at that position *plus* the corner's, four times over.
#:
#: Measured 2026-08-22 over **6,432 retail Burnout 3 PS2 wheel objects**: the
#: median center is 5 mm from the origin, p95 is 35 mm, and the single worst
#: is 133 mm on a five-vertex LOD 0 stub in `MSCL/CAR1.BGV`. The gate is set
#: well above that so it refuses a misplaced wheel and not a coarse one.
#:
#: This exists because an authored car reached the disc with every wheel 1.38 m
#: off its hub. The projection named two source wheels — a standing one and a
#: speed variant — modeled at opposite ends of the car as visual references,
#: and one hub was taken across both, so each wheel was shifted by half the
#: wheelbase in opposite directions. Nothing else in the chain could see it:
#: the counts, the chains, the alphas and the roster all passed.
WHEEL_HUB_TOLERANCE = 0.20

#: The engine's own scale for `mu8SourceOpacity`: 128 is opaque. Measured and
#: stated with the geometry (`model.mesh.OPAQUE_OPACITY`).
OPAQUE_OPACITY = mesh_mod.OPAQUE_OPACITY

#: A glass mesh is **never** 128 — the corpus spreads it from 4 to 102 across
#: fourteen values, which makes it a per-vehicle artistic choice rather than a
#: constant.
#:
#: **So it is a declared field, and inheritance is the fallback.** An authored
#: vehicle used to take whichever value its donor happened to have, which is
#: the donor architecture in one byte: a modder who wanted darker windows had
#: to go and find a car that had them. `VehicleSpec.glass_opacity` states it;
#: unset, the texture carrier's own glass mesh supplies it, and a carrier with
#: no glass mesh supplies this — the commonest value, 77 of 248 in the
#: corpus, and 23 of the 67 Burnout 3 PS2 vehicles.
GLASS_OPACITY_FALLBACK = 77

#: The largest value the field carries. Fully opaque; a glass mesh is never
#: this, and the builder refuses anything above it rather than truncating a
#: byte a user typed.
GLASS_OPACITY_MAX = OPAQUE_OPACITY

#: The bit a glass mesh's `mnFlags` carries: **0x100 on 816 of 816** meshes an
#: object's `mn8GlassMeshIndex` names. Every other mesh's flags is a single
#: bit and never this one.
GLASS_FLAG = 0x0100

#: How many non-glass meshes an object may hold. Each takes one bit below the
#: glass bit, and eight is what the corpus reaches.
MAX_NON_GLASS_MESHES = 8

#: The bit a **translucent non-glass** mesh carries.
#:
#: Derived as a §17 prediction from the role model below and then tested
#: against a property it was not built from: if bit 9 names "a second
#: transparent mesh", the non-glass meshes carrying non-default
#: `mu8SourceOpacity` should be exactly the bit-9 meshes.
#:
#:     target          translucent&bit9   translucent&!bit9   bit9&opaque
#:     B3 PS2                        37                   0             0
#:     Revenge PS2                   67                   0             0
#:     Dominator PS2                 45                   0             0
#:
#: 149 of 149, both directions, three titles, and every one carries exactly
#: `0x0200` with no other bit. **`mx16MeshFlags` bit 9 and `mu8SourceOpacity`
#: are a coupled pair** — the bit declares a translucent non-glass mesh and
#: the byte carries how translucent — so a writer that emits one without the
#: other produces a combination retail never ships. `verify` gates on it.
TRANSLUCENT_FLAG = 0x0200

#: **`mx16MeshFlags` is a ROLE, not an ordinal**, and this table is the
#: vocabulary. Measured over the 67 retail Burnout 3 PS2 vehicles, 6,893 mesh
#: records, with a second and third witness on Revenge and Dominator.
#:
#: The refuted model was `1 << (index among non-glass meshes)`. It is wrong on
#: **1,893 of 6,893 (27.5%)** — body 1,009/1,961, wheel 618/1,653, bodypart
#: 266/3,279 — and the corpus refutes it in the strongest available way: a
#: single-mesh **wheel** carries `0x0002` on 216 objects and `0x0001` on 3, so
#: the commonest one-mesh object in the game takes the *second* bit. Sequences
#: `0002 0001` and `0001 0002 0001` occur, so the bits are not even monotonic.
#:
#: How each row was settled, and each is a test the ordinal model fails:
#:
#: * **`0x0100` glass** — 816 of 816 meshes an object's `mn8GlassMeshIndex`
#:   names, and every one is texture slot 2.
#: * **`0x0002` underside** — texture slot 1 carries this bit on 380 of 380
#:   (218 body, 162 bodypart). Bit 1 is **shared**: a body's second paint mesh
#:   takes it too, which is why `0001 0002 0002` is the commonest body prefix.
#: * **`0x0020` / `0x0040` the indicators** — the decisive measurement. Per
#:   car at LOD 3, comparing the mesh's own lateral centroid against the car's
#:   own `LeftIndicators` and `RightIndicators` tag points: **0x20 is on the
#:   left on 62 of 62 and 0x40 on the right on 64 of 64, zero exceptions.**
#:   (+x is left and +z is front, from the tag points themselves:
#:   `LeftIndicators` mean x **+0.773**, `RightIndicators` **-0.774**,
#:   `FrontAxleCentre` mean z **+1.387**, `RearAxleCentre` **-1.456**.)
#: * **`0x0080` reverse lights** — a car carries a `0x0080` mesh if and only
#:   if it declares `ReverseLights` tags: 55 both, **0 bit-without-kind**, 1
#:   kind-without-bit, 11 neither. phi **+0.95**.
#: * **`0x0004` / `0x0008` / `0x0010`** — front, rear and brake. Normalized
#:   longitudinal centroid within the body's own box puts `0x0004` at
#:   **0.94** (the front end) and the other three at **0.02-0.03** (the rear);
#:   matching each against its own car's tag-kind centroids at LOD 3 gives
#:   FrontLights 54/64, RearLights 48/61, BrakeLights 49/65, ReverseLights
#:   44/55. The residual confusion is **entirely within the rear cluster**,
#:   whose lamps are physically within centimeters of each other, which is
#:   what a geometric match cannot separate and is not evidence against.
#: * **`0x0001` / `0x0002` on a wheel** — rim and tire. Within wheel objects
#:   holding exactly one of each at `mu8Alpha` 100, the bit-1 mesh has the
#:   larger radius about the hub on **357 of 376 (95%)**; median radius 0.255
#:   against 0.335.
#:
#: **CLOSURE STATE: MODEL STRONGLY SUPPORTED, not MECHANISM PROVEN.** No
#: renderer function has been disassembled. `CB4VehicleMesh::SetMeshFlags`
#: takes a bare `Us` on both Generation 3 witnesses — there is no declared
#: enumeration for these values anywhere in the corpus — so the vocabulary is
#: recovered from the consumer's *data* rather than its code. What would raise
#: it: `RenderMesh__18CB4VehicleRenderer...`, whose symbol-table address in the
#: Revenge witness is **not trustworthy** (0x433xxx is claimed by dozens of
#: source files — folded template instantiations — and disassembling it
#: yields a 42-way type dispatch, not a renderer).
#:
#: Full working: `Reversing/Documentation/BGV_MESH_ROLE_MODEL.md`.
MESH_ROLES = {
    "body":            0x0001,
    "body2":           0x0002,
    "underside":       0x0002,
    "frontlights":     0x0004,
    "rearlights":      0x0008,
    "brakelights":     0x0010,
    "leftindicators":  0x0020,
    "rightindicators": 0x0040,
    "reverselights":   0x0080,
    "glass":           0x0100,
    "translucent":     0x0200,
    # A wheel's two material groups. Named separately from `body`/`body2`
    # because they are the same bits used for a different distinction, and a
    # caller saying "tyre" should not have to know it spells that "body2".
    "rim":             0x0001,
    "tyre":            0x0002,
}

#: The roles that may appear on each object role. A body part is a piece of
#: the shell, so it takes the shell's vocabulary; a wheel takes only its own.
ROLES_FOR = {
    "body":     ("body", "body2", "underside", "frontlights", "rearlights",
                 "brakelights", "leftindicators", "rightindicators",
                 "reverselights", "glass", "translucent"),
    "bodypart": ("body", "body2", "underside", "frontlights", "rearlights",
                 "brakelights", "leftindicators", "rightindicators",
                 "reverselights", "glass", "translucent"),
    "wheel":    ("rim", "tyre"),
}

#: `mu8TextureIndex`. Restated from `bgvmodel.TEXTURE_SLOTS`, which names them.
TEXTURE_PAINT = 0
TEXTURE_UNDERSIDE = 1
TEXTURE_GLASS = 2

#: The influence weight one lane carries when it is the only real one, and the
#: total the two lanes are given when both are live.
#:
#: **252 is the corpus MAXIMUM and not the corpus pair sum**, and the earlier
#: wording — *"the pair sums to 252 at most across the corpus, and 252 with an
#: inert partner is a state Burnout 3 authors on its own body vertices"* — is
#: true and reads as far more than it says. Measured 2026-09-03 over the
#: 405,997 body vertices of the 67 retail Burnout 3 PS2 cars
#: (`Burnout 3 (Retail) (NTSC-U) (SLUS-21050) (PS2)/PVEH/<SERIES>/CARn.BGV`,
#: all four LODs, body-role objects):
#:
#: * the two lanes sum to 252 on **6.64%** of body vertices;
#: * on the 136,616 blended ones the sum runs **200 to 252, median 228**, and
#:   is 252 on **4.24%**;
#: * on the 269,381 single-lane ones lane A runs **204 to 252, median 228**,
#:   and is 252 on **7.85%** — 21,157 vertices, so the state is authored and
#:   not invented.
#:
#: It is kept at the maximum because that is a value Burnout 3 writes, and
#: because moving it moves every authored body vertex for a second reason that
#: nothing here has measured. **The median 228 is what a later pass should
#: weigh it against**; this constant is a choice, not a derivation.
WEIGHT_FULL = 252

#: **Burnout 3's deformation blend, as its exporter wrote it.** Measured
#: 2026-09-03 over all 405,997 body vertices of the 67 retail SLUS-21050 cars
#: (all four LODs, body-role objects), and replicated on the 1,647 tag points
#: of the same cars, which carry the same quantity as an unquantized float.
#: Session log: `Reversing/Documentation/Sessions/2026-09-03 B3 Deformation
#: Blend Rule.md`. The four facts, each with the measurement that fixes it:
#:
#: 1. **The second lane is a fixed pairing by band, not a distance band.**
#:    Every roof vertex (zones 6 and 7) carries the bone beneath it: 31,261
#:    of 31,261 zone-6 and 26,634 of 26,636 zone-7 vertices blend, with 0/3
#:    over the middle band and 1/2/4/5 where the roof reaches over an end
#:    band. An end-zone vertex (1/2/4/5) carries the OPPOSITE side iff
#:    `|x| < 0.5 * marMainBoneLengths[1]` — the rear corner bone's
#:    half-length, which is the rig's half-width. That predicate separates
#:    19,225 blends from 37,773 singles on rear-left with AUC **1.0000** and
#:    accuracy 1.0000 at threshold 0.4999; rear-right 0.9960, front-left
#:    0.9999, front-right 0.9905; P(blend) is 0.9866 in [0.495, 0.500) and
#:    **0.0000** in [0.500, 0.505). The front corner bones are 0.8x the rear
#:    ones on 67 of 67 cars, so the same slab reads 0.625 of a front bone.
#:    Zones 0 and 3 blend on 3.8% / 2.8% — only where a roof vertex's noisy
#:    split let the lower bone win. Nothing crosses FRONT, MID or REAR.
#:
#: 2. **The total weight is a per-vertex uniform random draw on [0.8, 1.0).**
#:    `wa + wb` takes 14 values 200..252 and the twelve interior bins hold
#:    30.4k–33.2k each — flat — on every one of 67 cars (each has min 200,
#:    median 228, max 252). It is deterministic per source vertex (114 of
#:    383,181 duplicate-position copies disagree) and independent across LODs
#:    (134 of 149 LOD pairs agree at chance, 7.6%); lag-1 correlation along a
#:    strip is 0.06. The 1,647 tag totals are floats 0.8005..0.9999 whose
#:    ten-bin histogram is 154 171 167 178 145 159 171 206 141 155. So
#:    `WEIGHT_FULL = 252` is the ceiling of a random variable, written on
#:    7.85% of single-lane vertices, and "never 1.0" is the half-open range.
#:
#: 3. **The split is a noisy fraction around a spatial mean, larger lane
#:    first.** Lane A is the larger weight on 136,616 of 136,616. The
#:    secondary fraction `wb / (wa + wb)` on roof pairs has mean 0.3119, sd
#:    0.1070, range 0.0167..0.5 and NO spatial correlate (|r| <= 0.15 against
#:    y, normalized y, bone distances and |x|); on lateral pairs its mean
#:    falls linearly from 0.4264 at |x| < 0.05 W to 0.3293 at 0.45..0.50 W
#:    while its sd grows 0.052 -> 0.093. Cross-LOD correlation of the share at
#:    identical positions is 0.26 against 0.9999 for within-LOD duplicates:
#:    about a quarter of the share is position and the rest is noise.
#:
#: 4. **Each lane is quantized as `floor(64 * w) * 4`** — the top six bits of
#:    the high byte. 0.8 * 64 = 51.2 -> 204, which is the single-lane minimum
#:    (200 appears only as a blended sum, through the double floor), and
#:    w >= 0.984375 -> 252 on 1/12.8 of the range, 7.8%, against 7.85%
#:    observed. `vehicledeform.WEIGHT_MASK` already records the six live bits.
#:
#: The rule below reproduces retail's blend DECISION on **0.9755** of the
#: 405,997 vertices (MCC +0.9451) from `vehicledeform.partition` alone,
#: against 0.8394 (+0.6311) for the fitted two-plane band it replaces and
#: 0.6635 for never blending; on the vertices where both blend, the unordered
#: pair is retail's on 91.95%. The residual is the primary label itself:
#: inside the lateral slab retail's own zone agrees with itself across LODs
#: on 73.85% (52.92% within 0.1 W of the centerline) against 99.87% outside,
#: because the side is decided there by the noisy weights. **No position
#: rule can beat that floor, and this one is not tuned toward it.**
#:
#: What is still inferred rather than measured: the roof/lower cut. It is a
#: horizontal cut per car (accuracy 1.000 on 61 of 67 cars, min 0.908) at a
#: normalized height whose median is 0.497 and 10th..90th percentiles
#: 0.408..0.540 — the beltline — so `ZONE_PLANE_ROOF` = 0.52 keeps the right
#: shape and a per-car height nothing here derives. Not per mesh: 1,095 of
#: 2,764 body meshes are mixed roof/lower.
#:
#: **The noise is reproduced, not omitted.** A writer that wrote 252 on every
#: single lane wrote a value retail writes on 7.85% of them, and a crumple
#: whose every vertex follows its bone identically is what the noise exists to
#: break up. It is drawn from a hash of the vertex position
#: (`_vertex_noise`), so a rebuild is byte-identical and a duplicated source
#: vertex gets one value, as retail's do. Retail redraws per LOD; this does
#: not, which no consumer can observe.

#: An end-zone vertex blends with the opposite side iff `|x|` is under this,
#: in normalized body coordinates. Retail measures it as half the rear corner
#: bone's length; `vehiclerig.derive_main_rig` sets that length to the body
#: box's half-width, so the two statements coincide on an authored car.
BLEND_LATERAL_HALF_WIDTH = 0.50

#: The per-vertex total, `BLEND_TOTAL_MIN + BLEND_TOTAL_RANGE * u`, u in
#: [0, 1). Fact 2 above.
BLEND_TOTAL_MIN = 0.8
BLEND_TOTAL_RANGE = 0.2

#: Six-bit quantization: a lane's byte is `min(63, floor(w * 64)) * 4`. Fact
#: 4 above. `WEIGHT_FLOOR` is what the minimum total quantizes to, and it is
#: asserted from the formula rather than restated.
WEIGHT_LEVELS = 64
WEIGHT_FLOOR = 204

#: The secondary lane's fraction of the total. Roof pairs: a constant mean
#: with noise. Lateral pairs: a mean and a spread that both move with
#: `t = |x| / BLEND_LATERAL_HALF_WIDTH` in [0, 1). Fact 3 above; the noise
#: is uniform with the measured standard deviation, and the fraction is
#: clipped to `[SECONDARY_FLOOR, 0.5]` so the secondary lane is live and
#: never the larger.
ROOF_SECONDARY_MEAN = 0.312
ROOF_SECONDARY_SD = 0.107
LATERAL_SECONDARY_AT_CENTRE = 0.426
LATERAL_SECONDARY_AT_EDGE = 0.329
LATERAL_SECONDARY_SD_AT_CENTRE = 0.052
LATERAL_SECONDARY_SD_AT_EDGE = 0.093
SECONDARY_FLOOR = 0.02

#: > *Superseded 2026-09-03 by the block above, and kept because somebody
#: > will re-run its search. The fitted two-plane band was right that the
#: > lateral blend is a half-width slab and wrong that the roof blend is a
#: > margin: it blended the roof within +-0.10 of the plane where retail
#: > blends every roof vertex, which is why it under-blended (23.24% against
#: > 33.65%) and why its share ramp had nothing to fit.*
#: > How far, in normalized body coordinates, a vertex blends across a zone
#: > boundary — **one margin per plane, because Burnout 3 blends across two of
#: > its five planes and essentially never across the other three.**
#: >
#: > Measured 2026-09-03 over 405,997 retail body vertices, 136,616 of which
#: > (33.650%) carry a live second lane. Of those blends **48.46% cross the
#: > lateral plane x = 0 and 49.68% the roof plane y = 0.52** — 98.1% across two
#: > planes — while FRONT takes 0.70%, REAR 0.54% and **MID nine vertices out of
#: > 192,474 eligible**. The lateral one is not a seam at all: P(blend |
#: > distance) is 0.93 to 0.97 in every band from 0.00 to 0.50 and 0.0039 beyond
#: > it, which is a half-width. The roof one is a margin, at 0.1994 normalized.
#: >
#: > Fitted on 34 cars and scored on the 33 it never saw: **test accuracy
#: > 0.83907**, against 0.66702 for never blending and 0.51942 for the single
#: > 0.15 margin this replaces. Whole corpus 0.83941, MCC +0.63111; the PAL
#: > export SLES-52584 — a genuinely different export, all 67 files
#: > byte-different — gives 0.83942 and +0.63112.
#: >
#: > **MEASURED AND INCOMPLETE.** It still under-blends — 94,368 vertices
#: > (23.24%) against retail's 136,616 (33.65%) — and it is a fit to a decision
#: > whose mechanism nobody has disassembled. A better rule, not a solved one.
#: >
#: > > *Superseded 2026-09-03. The premise survived and every particular of it
#: > > failed.* "`BLEND_MARGIN = 0.15` — how far, in normalized body
#: > > coordinates, a vertex blends across a zone boundary. Burnout 3's own
#: > > bodies blend — (7,3), (3,0) and (3,5) are its three commonest zone pairs
#: > > — so a hard assignment would author a tear at every plane that its own
#: > > cars do not have."
#: > >
#: > > **Of the three pairs it names, only (7,3) is real.** The ordered census
#: > > over all 136,616 blends is (6,0) 18.504%, (7,3) 18.204%, (1,2) 14.072%,
#: > > (2,1) 13.675%, (4,5) 10.474%, (5,4) 10.240% — while **(3,0) occurs 9
#: > > times (0.007%), (0,3) 0, (3,5) 0 and (5,3) 0**. The value was worse than
#: > > not blending: accuracy 0.53001 against never-blending's 0.66350, MCC
#: > > +0.020, firing on 177,453 vertices (43.71%). And the shape was wrong
#: > > rather than the number — AUC of its own distance against retail's
#: > > decision is 0.5281, against 0.5000 for a shuffled label and 0.9863 for a
#: > > positive control, and the best single margin anywhere in a 0 to 0.5 sweep
#: > > is t = 0.0025 at 0.67710, 1.4 points over doing nothing. Of the blends it
#: > > emitted, **85,052 (47.93%) named a zone pair Burnout 3 authors zero
#: > > times**, the commonest being (0,3) at 11.32%. Kept because somebody will
#: > > re-run its search.
#: > BLEND_MARGIN_LATERAL = 0.50
#: > BLEND_MARGIN_ROOF = 0.10
#: > 
#: > FRONT, MID and REAR. **Zero is a measurement, not an omission**: retail
#: > crosses MID on 9 of 192,474 eligible vertices, FRONT on 0.70% of its blends
#: > and REAR on 0.54%. The three are carried in `BLEND_PLANES` with this margin
#: > rather than left out of it, so the "never" is a value a reader can see and
#: > a test can check, instead of an absence.
#: > BLEND_MARGIN_LONGITUDINAL = 0.0
#: > 
#: > The cells the lateral plane x = 0 actually divides — `partition`'s two end
#: > pairs, `{1, 2}` at the rear and `{4, 5}` at the front. The other planes
#: > divide different cells, which is the reason one margin could never have
#: > expressed this: a single number has to be applied to every plane at once.
#: > LATERAL_CELLS = (1, 2, 4, 5)
#: > 
#: > `(name, axis, plane, cells it divides or None for all, margin)`, **in the
#: > order they are consulted**, which is itself measured: on the 3,007 vertices
#: > where both live margins fire and retail blends, the lateral partner is
#: > retail's own second zone on 1,863 (61.96%) and the roof partner on 210
#: > (6.98%), so lateral wins the tie.
#: > BLEND_PLANES = (
#: >     ("LATERAL", 0, 0.0, LATERAL_CELLS, BLEND_MARGIN_LATERAL),
#: >     ("ROOF", 1, vehicledeform.ZONE_PLANE_ROOF, None, BLEND_MARGIN_ROOF),
#: >     ("FRONT", 2, vehicledeform.ZONE_PLANE_FRONT, None,
#: >      BLEND_MARGIN_LONGITUDINAL),
#: >     ("MID", 2, vehicledeform.ZONE_PLANE_MID, None, BLEND_MARGIN_LONGITUDINAL),
#: >     ("REAR", 2, vehicledeform.ZONE_PLANE_REAR, None,
#: >      BLEND_MARGIN_LONGITUDINAL),
#: > )
#: > 
#: > The share of `WEIGHT_FULL` the vertex's own zone keeps, as a base plus a
#: > ramp in how far into the band the vertex sits (`distance / margin`, 0 at
#: > the plane and 1 at the edge of the band).
#: >
#: > **Fitted on 34 cars and scored on the 33 it never saw**, over the vertices
#: > where the rule fires and retail blends: mean |error| against retail's own
#: > `wa / (wa + wb)` is **0.069520** on the held-out cars, against 0.074037 for
#: > the best single constant fitted the same way (wa = 156). The ramp is small
#: > — it spans six quantization steps and buys 0.28 of one — but it holds out
#: > on cars it never saw and wins on every statistic taken: mean error, worst
#: > error, 90th percentile, and the share of predictions inside one and two
#: > quantization steps. Retail's own share on that population runs 0.5000 to
#: > 0.9492, median 0.6140.
#: >
#: > > *Superseded 2026-09-03.* `share = 0.5 + 0.5 * (distance / BLEND_MARGIN)`.
#: > > Its **direction** was right and its slope was 19x too steep on the
#: > > lateral plane and 3.8x on the roof: measured against retail on the
#: > > 61,628 vertices where that rule itself fired and retail blended, mean
#: > > |error| **0.150770** and correlation +0.1434, where a bare constant at
#: > > retail's median scores 0.079438 on the same vertices. Scored across the
#: > > verifier's whole blended population it reached 0.2584 against a
#: > > constant's 0.0813. The coefficients below are the ones that were scored,
#: > > not a refit of them.
#: > BLEND_SHARE_BASE = 0.5807
#: > BLEND_SHARE_SLOPE = 0.0800

#: The cells the lateral plane x = 0 actually divides — `partition`'s two end
#: pairs, `{1, 2}` at the rear and `{4, 5}` at the front. The roof cells `{6,
#: 7}` blend with the cell beneath them and the section cells `{0, 3}` blend
#: with nothing; those are the three cases `_blend_partner` states.
LATERAL_CELLS = (1, 2, 4, 5)
ROOF_CELLS = (6, 7)

#: How far past a plane to step to read the cell on its other side. **The
#: number has to be smaller than the thinnest cell**, which is zone 0's 0.40
#: along z (the roof band is 0.48 along y), and this is four orders of
#: magnitude under it. That is the property the 0.5 in `_step` lacks — on the
#: **z** axis, which is the only one that carries more than two bands and so
#: the only one where the two steps can differ at all. See `_across` for the
#: reproducer and for why that makes this insurance rather than the reason the
#: rule's partners are face neighbors today.
ACROSS_STEP = 1e-4


class BuildRefused(ValueError):
    """A vehicle this module will not assemble, carrying the reason."""


#: One authored mesh. `texture_index` selects the material slot
#: (`bgvmodel.TEXTURE_SLOTS`); `triangles` index into the three parallel
#: arrays and are in the winding the console should draw.
#:
#: **`role` and `opacity` were added 2026-08-24 and the reason is the point.**
#: `CB4VehicleMesh` has eight fields and this tuple could express **two** of
#: the six non-pointer ones, so the two it could not — `mx16MeshFlags` and
#: `mu8SourceOpacity` — were *invented* downstream by `_mesh_flags` and a
#: literal 128. That is not a writer being careless: **a writer that cannot
#: express a field will silently invent it**, and no amount of care in
#: `carbuild` could have recovered a role the representation had no slot for.
#: Preservation has to be possible before it can be correct.
#:
#: `role` is a key of `MESH_ROLES`, or `None` for "not declared". `None` is a
#: real answer and is treated as one: `_mesh_flags` falls back to the old
#: ordinal **and says so in the report**, rather than pretending it knew.
#:
#: `opacity` is `mu8SourceOpacity` / `mu8CurrentOpacity`, which are the same
#: value on **16,206 of 16,206** non-glass meshes across three titles — that
#: half of the old rule is confirmed format-wide. `None` means "derive it from
#: the role", which is what every existing caller gets.
MeshSpec = collections.namedtuple(
    "MeshSpec",
    "name vertices normals uvs triangles texture_index alpha role opacity "
    "part_weights body_weights body_words")
#: `alpha` defaults to `ALPHA_DRAWN`, so every caller that predates the
#: motion-blur disc keeps writing exactly what it wrote before; `role` and
#: `opacity` default to `None` for the same reason.
#:
#: `part_weights` is a body part's stated share of its chain's first bone,
#: one entry per vertex, each a share in [0, 1] or `None` for "take the
#: default"; `None` for the whole mesh takes the default everywhere. See
#: `part_influence`. Ignored on body and wheel meshes, which have rules of
#: their own.
#:
#: `body_weights` (RC24, audit F7) is the body's counterpart: one entry per
#: vertex, each `None` ("take the default") or the vertex's weights on the
#: deformation zones as `[(zone, weight), ...]`, painted in Blender
#: (`model.vehiclebodyweights`). `body_words` is one entry per vertex, each
#: `None` or the `(word A, word B)` pair a named source file already stores
#: for a vertex at exactly this position -- a clone's own lanes, carried
#: verbatim (`tools.carauthor._carry_clone_body`). A stated weight outranks a
#: carried word, and both outrank the rule. Both are ignored on body-part and
#: wheel meshes; `None` for the whole mesh is the RC23 behavior exactly.
MeshSpec.__new__.__defaults__ = (ALPHA_DRAWN, None, None, None, None, None)

#: One authored object. `role` is `body`, `bodypart` or `wheel`; `slot` is its
#: index within that role's slot range.
ObjectSpec = collections.namedtuple("ObjectSpec",
                                    "role slot meshes variant")
#: **`variant` is `mapWheelObject`'s index and `slot` is the corner.** They
#: were one number, which is how a four-wheel car came to ship its front-right
#: wheel as the 25 m/s blur variant. Defaulted so every caller written before
#: the split keeps its meaning: no variant stated, one wheel at every speed.
ObjectSpec.__new__.__defaults__ = (None,)

#: One authored level of detail.
LodSpec = collections.namedtuple("LodSpec", "level objects")

#: The whole vehicle. Every matrix is `(r0..r2, u0..u2, a0..a2, t0..t2)`, the
#: twelve floats an `RwMatrixTag` carries in its first three rows and its
#: fourth; the sixteen padding bytes are written as the donor leaves them.
#: How far outside its own bodywork an authored tag point may sit, in meters.
#:
#: **The bound is here to catch a coordinate frame, not to police an artist.**
#: Measured over the 67 retail Burnout 3 PS2 vehicles — 1,647 tag points, as
#: the distance each sits outside the axis-aligned box of its own car's body
#: geometry — `ExhaustPoints` reaches **0.0359 m** on its worst of 179,
#: `FrontLights` 0.0946 on its worst of 187, and no kind passes 0.1013. The
#: one exception is a bus, `HEVY/CAR10`, whose lamps hang off body parts the
#: body box does not cover.
#:
#: So 0.25 is four times the corpus and still an order of magnitude under the
#: mistake it exists for: a caller who hands this writer Blender's own
#: `(x, y, z)` instead of the vehicle's is out by half the length of the car.
TAG_PLACEMENT_MARGIN = 0.25

#: The worst any retail tag point sits outside its car's body box. Quoted in
#: the refusal, so a caller sees what the bound is measured against.
TAG_PLACEMENT_WORST_RETAIL = 0.1013

#: How far, in meters on any axis, an anchor must move from where its
#: carrier had it before its skin is re-derived (RC24, audit F13). A
#: carrier's float32 position that travelled through JSON comes back within
#: 1e-7, so an adopted, unmoved anchor never crosses this; the smallest real
#: edit a modeler makes in Blender is millimeters.
TAG_MOVED = 1e-5

VehicleSpec = collections.namedtuple(
    "VehicleSpec",
    "lods wheel_matrices body_part_matrices body_part_types hinge_axes "
    "hinge_max_angles wheel_scales num_wheels num_body_parts tag_positions "
    "glass_opacity tags raster_name bone_rig")
#: **Three optional fields, and `tags` supersedes `tag_positions`.**
#:
#: * `tag_positions=None` and `tags=None` — carry the tail carrier's tag
#:   points exactly. This is what every caller written before 2026-08-24 gets
#:   and its bytes are unchanged.
#: * `tag_positions={kind: [xyz, ...]}` — *move* the anchors that carrier
#:   already declares, and nothing else. `_place_tags` says what it will not
#:   do and why each refusal is a layout fact.
#: * `tags={kind: [row, ...]}` — **author the whole eighteen-slot table**.
#:   Kinds the carrier lacks, counts it does not have, zero of a kind it does:
#:   the writer emits the region itself and the carrier supplies only the
#:   shadow half of the tail. `model.vehicletagauthor` owns the records.
#:
#: Stating both is refused rather than ordered: one of them would silently win.
#: * `raster_name="mycar"` — **generate** the raster's 200-byte record rather
#:   than carrying the texture carrier's. `model.vehicleraster` rebuilds 182 of
#:   182 shipped records byte for byte from a profile, so the only field still
#:   inherited is `+164`, and the domain report says so by name. Omitting it
#:   carries the record exactly as before, so no existing build's bytes move.
#: * `bone_rig=(bones, lengths)` — **state the twenty-bone main rig** instead
#:   of carrying the header carrier's. There is no derivation to offer:
#:   fitting each bone against the box and the axles, held out on half the
#:   corpus, leaves 0 of 20 bones inside tolerance, and the corpus carries **66
#:   distinct rigs among 67 cars**. So it is an authored parameter and this is
#:   how it is authored; omitting it carries, exactly as before.
VehicleSpec.__new__.__defaults__ = (None, None, None, None, None)


# --------------------------------------------------------------- deformation

def _vertex_noise(position):
    """Two uniforms in [0, 1) that are a pure function of `position`.

    `position` is the vertex in the car's own space, rounded to a hundredth
    of a millimeter so two vertices a float apart draw the same value. A
    BLAKE2b digest rather than `hash()`, because that one is salted per
    process and a rebuild must be byte-identical.
    """
    key = struct.pack("<3q", *(int(round(v * 1e5)) for v in position))
    digest = hashlib.blake2b(key, digest_size=8).digest()
    a, b = struct.unpack("<2I", digest)
    return a / 4294967296.0, b / 4294967296.0


def _quantise(weight):
    """A lane weight in [0, 1] as the byte Burnout 3 stores: fact 4."""
    return min(WEIGHT_LEVELS - 1, max(0, int(weight * WEIGHT_LEVELS))) \
        * vehicledeform.WEIGHT_STEP


assert _quantise(BLEND_TOTAL_MIN) == WEIGHT_FLOOR
assert _quantise(BLEND_TOTAL_MIN + BLEND_TOTAL_RANGE) == WEIGHT_FULL


def body_influence(position, box):
    """The two influence words one body vertex carries.

    `vehicledeform.partition` decides the primary zone from where the vertex
    is — the rule that reproduces 88.4% of Burnout 3's own authored labels
    over 190,214 vertices (`tools/deformconvert.py --fit`, and re-measured
    here as 348,757 of 405,997 body lanes, 85.90%, over the 67 retail PS2
    cars: a different denominator, not a correction). `_blend_partner` names
    the second lane by the band the zone is in, and the two weights are the
    measured total and split — see the block above `BLEND_LATERAL_HALF_WIDTH`
    for every figure.

    Returns `(word_a, word_b)`, lane A always the larger weight. Where the
    band gives no partner the second lane is the inert `(zone 0, weight 0)`
    pad Burnout 3 itself writes.

    Against retail's own decision over 405,997 body vertices: right on
    0.9755 (MCC +0.9451), the unordered pair retail's on 91.95% of the
    vertices where both blend, and every pair it emits is one Burnout 3
    authors. It blends 32.16% against retail's 33.65%.
    """
    p = vehicledeform.normalise(position, box)
    zone = vehicledeform.partition(p)
    other, t = _blend_partner(p, zone)
    u_total, u_split = _vertex_noise(position)
    total = BLEND_TOTAL_MIN + BLEND_TOTAL_RANGE * u_total
    if other is None:
        return (_quantise(total) << 8) | (zone * vehicledeform.INDEX_STEP), 0
    if t is None:
        mean, sd = ROOF_SECONDARY_MEAN, ROOF_SECONDARY_SD
    else:
        mean = LATERAL_SECONDARY_AT_CENTRE + t * (
            LATERAL_SECONDARY_AT_EDGE - LATERAL_SECONDARY_AT_CENTRE)
        sd = LATERAL_SECONDARY_SD_AT_CENTRE + t * (
            LATERAL_SECONDARY_SD_AT_EDGE - LATERAL_SECONDARY_SD_AT_CENTRE)
    # A uniform of the measured standard deviation spans sd * sqrt(12).
    fraction = mean + sd * (u_split - 0.5) * 3.4641016151377544
    fraction = max(SECONDARY_FLOOR, min(0.5, fraction))
    wb = _quantise(total * fraction)
    wa = _quantise(total * (1.0 - fraction))
    # The floor of a 2% share of 0.8 is one level, so the guard below is
    # unreachable under the constants above and exists so the property
    # "both lanes live, A the larger" is stated where it is relied on.
    wb = max(vehicledeform.WEIGHT_STEP, wb)
    wa = max(wb, wa)
    return ((wa << 8) | (zone * vehicledeform.INDEX_STEP),
            (wb << 8) | (other * vehicledeform.INDEX_STEP))


def _blend_partner(p, zone):
    """`(second zone, t)` for a normalized position in `zone`, or
    `(None, None)`.

    Three cases and nothing else, which is the measurement (fact 1):

    * a roof cell blends with **the cell beneath it** — `partition` of the
      same position pushed below the roof plane, so a roof vertex over the
      rear end names 1 or 2 and one over the middle names 0 or 3; `t` is
      `None` because the roof split has no spatial term;
    * an end cell blends with the **opposite side** iff `|x|` is inside the
      slab, and `t` is how far into the slab it sits, 0 at the centerline;
    * a section cell (0, 3) blends with nothing.
    """
    if zone in ROOF_CELLS:
        below = (p[0], min(p[1], vehicledeform.ZONE_PLANE_ROOF - ACROSS_STEP),
                 p[2])
        return vehicledeform.partition(below), None
    if zone in LATERAL_CELLS and abs(p[0]) < BLEND_LATERAL_HALF_WIDTH:
        # `partition` puts x = 0 itself in the right-hand cell, so the
        # opposite of the plane is a step to the left, +x.
        moved = (-p[0] if p[0] != 0.0 else ACROSS_STEP, p[1], p[2])
        return vehicledeform.partition(moved), \
            abs(p[0]) / BLEND_LATERAL_HALF_WIDTH
    return None, None


def _across(p, axis, plane):
    """The zone immediately on the other side of `plane` — the face neighbor.

    Steps `ACROSS_STEP` past the plane rather than a fixed distance, so the
    cell read is the one that shares the face and never one behind it. The
    zone it returns always differs from `partition(p)`: crossing x = 0 flips
    the end pairs by construction and crossing the roof line flips
    `partition`'s first test.

    **It is insurance and not, today, the thing that earns the 100%**, and the
    mutation that would have let that pass unnoticed is worth writing down: on
    the two planes the blend actually fires on, replacing this with
    `_step`'s 0.5 changes nothing at all. The x axis and the y axis each carry
    exactly **two** bands, so any step that crosses the plane lands in the one
    cell on the other side. The z axis carries four, and that is where the
    difference lives: `_across((0.5, 0.0, -0.55), 2, ZONE_PLANE_REAR)` is 0,
    zone 1's face neighbor, where the 0.5 step reaches z = 0.00 and returns 3.
    So this is the primitive that keeps the rule correct if a longitudinal
    margin ever stops being zero, and `test_the_across_step_lands_in_the_
    neighbouring_cell_not_past_it` is the only test that can see it.
    """
    moved = list(p)
    moved[axis] = (plane + ACROSS_STEP if p[axis] <= plane
                   else plane - ACROSS_STEP)
    return vehicledeform.partition(tuple(moved))


def _nearest_other_zone(p, zone):
    """The nearest zone across a plane that actually separates it, and how far.

    **Not simply the nearest plane.** Four of the five planes do not divide
    every cell — the lateral one splits only the two end zones and the roof
    line only the top — so taking the closest plane returns the vertex's own
    zone most of the time and the blend never fires. Measured on the first car
    authored here: the naive form produced 6,694 body vertices of 6,694 with an
    inert partner.

    Returns `(None, inf)` for a vertex no plane separates from a neighbor,
    which is the honest answer for the interior of a cell.

    **It has no live caller as of 2026-09-03, and that is the finding rather
    than an oversight.** Its last one was `vehicletagauthor.derive_skin`,
    which used it for a tag's second bone; the whole tag skin now comes from
    the nearest emitted body vertex's own two influence lanes, which scores
    1,633 of 1,647 retail tags on that bone against this helper's **535
    (32.5%)**. It is kept, exercised and documented because it is the
    superseded rule's other half and somebody will re-run the comparison; it
    is not a default anything writes. This used to name the
    body writer's blend partner too, and `_step`'s literal 0.5 overshoots any
    cell thinner than that — zone 0 spans 0.40 along z — so the partner it
    names is **not** a face neighbor of the vertex's own cell on 81,028 of
    405,997 retail body vertices (19.96%), where retail's own blended pairs
    are face-adjacent on 135,788 of 136,616 (99.39%). Reproducer:
    `partition((0.5, 0.0, -0.55))` is 1, `_step` returns +0.55, the moved
    point lands at z = 0.00 and so in zone 3, but zone 1's face neighbor
    across REAR is zone 0. That is why `body_influence` uses `_across`, though
    the 19.96% is entirely on the three longitudinal planes and `_across`
    therefore changes no partner the live margins can reach; `_across` says
    which of those two facts is which.

    **It is not a defect for a tag**, and the same measurement says so. A
    retail tag's own `(bone0, bone1)` pair is face-adjacent on only 1,032 of
    1,647 (62.7%) — a lamp sits at a corner, not on a seam — and against those
    1,647 authored second bones this helper scores **535 (32.5%)**, a
    face-neighbor step scores 436 (26.5%), and naming the vertex's own zone
    scores 241 (14.6%). So the overshoot is kept here, where it measures
    better, and dropped where it measures worse.

    > *And that comparison was between three losers.* Re-measured 2026-09-03:
    > all three are refuted by the nearest emitted body vertex's own second
    > influence lane, which scores **1,633 of 1,647 (99.1%)**, with the
    > residual entirely exact ties. 32.5% was the best of a field that did not
    > contain the answer, and "both numbers are weak so this is which default
    > to write" was the sentence that let it stand for a week.
    > `vehicletagauthor` now classes `mau8BoneIndices[1]` as DERIVED.

    > *Superseded 2026-09-03.* The paragraph above used to end "…against
    > Burnout 3's own bodies, whose three commonest zone pairs are (7,3),
    > (3,0) and (3,5)." Of those three only (7,3) is real: over 136,616 retail
    > blends, (3,0) occurs 9 times and (3,5) zero. The commonest are (6,0)
    > 18.504%, (7,3) 18.204% and (1,2) 14.072%. The sentence's *point* — that
    > a naive nearest-plane rule never fires — is unaffected and stands.
    """
    x, y, z = p
    best = (None, float("inf"))
    for moved, distance in (
            ((x, y + _step(y, vehicledeform.ZONE_PLANE_ROOF), z),
             abs(y - vehicledeform.ZONE_PLANE_ROOF)),
            ((x, y, z + _step(z, vehicledeform.ZONE_PLANE_FRONT)),
             abs(z - vehicledeform.ZONE_PLANE_FRONT)),
            ((x, y, z + _step(z, vehicledeform.ZONE_PLANE_MID)),
             abs(z - vehicledeform.ZONE_PLANE_MID)),
            ((x, y, z + _step(z, vehicledeform.ZONE_PLANE_REAR)),
             abs(z - vehicledeform.ZONE_PLANE_REAR)),
            ((x + _step(x, 0.0), y, z), abs(x))):
        other = vehicledeform.partition(moved)
        if other != zone and distance < best[1]:
            best = (other, distance)
    return best


def _step(value, plane):
    """Enough to cross `plane` from `value`, in the direction that crosses it.

    **A fixed 0.5, which overshoots a thinner cell.** `_nearest_other_zone`
    carries the measurement and the reason it is still spelled this way for
    the one consumer that is left; `_across` is what a caller that needs the
    face neighbor uses.
    """
    return (plane - value) + (0.5 if value <= plane else -0.5)


#: **SUPERSEDED 2026-10-04 and kept for what it cost.** This was every body
#: part vertex's influence: index 0 with its whole weight, *"a stated loss
#: rather than a mapping: an authored part carries no internal deformation."*
#: The loss was real and nobody saw it — an authored car's parts detached and
#: swung on their hinges and never dented, because the chain the engine bends
#: on impact had every vertex on its first bone. Retail writes this exact pair
#: on **0 of 116,887** best-LOD part vertices. `part_influence` replaced it;
#: the name stays because a chain whose two heads coincide still produces it.
PART_INFLUENCE = ((WEIGHT_FULL << 8) | 0, 0)


def part_influence(position, share):
    """The two influence words one body-part vertex carries.

    `share` is the vertex's share of its part chain's first bone (index 0),
    from `vehiclepartweights` — the default ramp, or what the author stated.
    **The encoding is the body's, because Burnout 3's exporter used one for
    both**, measured over the 216,069 part vertices of the 67 retail cars
    (`vehiclepartweights` has every figure): the pair total is the same
    per-vertex draw on [0.8, 1.0), each lane is `floor(64 * w) * 4`, lane A
    is the larger weight, and a vertex whose smaller lane quantizes to
    nothing keeps that lane as the zero-weight pad naming the **other**
    index — `0x0` or `0x4` — which is how retail writes all 15,739 of its
    single-lane part vertices.

    Deterministic: the total comes from `_vertex_noise`, so a rebuild is
    byte-identical.
    """
    u_total, _u_split = _vertex_noise(position)
    total = BLEND_TOTAL_MIN + BLEND_TOTAL_RANGE * u_total
    share = max(0.0, min(1.0, float(share)))
    # Ties go to index 0, as retail's do: its 1,641 equal pairs are all
    # written index 0 first.
    major, minor = (0, 1) if share >= 0.5 else (1, 0)
    big = share if major == 0 else 1.0 - share
    wa = _quantise(total * big)
    wb = _quantise(total * (1.0 - big))
    step = vehicledeform.INDEX_STEP
    return ((wa << 8) | (major * step), (wb << 8) | (minor * step))


def stated_body_influence(position, stated):
    """The two influence words of a body vertex whose zones were painted.

    `stated` is a `vehiclebodyweights.Stated`: the two zones in lane order
    and lane A's share. **Only the zones and the split are the modeler's**;
    the pair total is the same per-vertex draw on [0.8, 1.0) the default
    uses (`_vertex_noise`, fact 2 above `BLEND_LATERAL_HALF_WIDTH`), and each
    lane is `floor(64 * w) * 4` (fact 4). A single zone, or a second lane
    that quantizes to nothing, writes lane B as the inert word 0 -- zone 0,
    weight 0 -- which is how retail writes all 269,381 of its single-lane
    body vertices.
    """
    u_total, _u_split = _vertex_noise(position)
    total = BLEND_TOTAL_MIN + BLEND_TOTAL_RANGE * u_total
    step = vehicledeform.INDEX_STEP
    if stated.zone_b is None:
        return (_quantise(total) << 8) | (stated.zone_a * step), 0
    share = max(0.5, min(1.0, float(stated.share_a)))
    wa = _quantise(total * share)
    wb = _quantise(total * (1.0 - share))
    if not wb:
        return (wa << 8) | (stated.zone_a * step), 0
    return ((wa << 8) | (stated.zone_a * step),
            (wb << 8) | (stated.zone_b * step))


def body_influences(mesh, box, counts=None):
    """`[(word A, word B)]` for every vertex of one body mesh, as emitted.

    **One function, so the lanes a tag is skinned to are the lanes the file
    carries** (`vehicletagauthor.BodySkin`). Per vertex, in this order: the
    weights the modeler painted (`MeshSpec.body_weights`), the lanes a named
    source file stores for a vertex at this exact position
    (`MeshSpec.body_words`), and the rule (`body_influence`). `counts`, when
    given, collects how many vertices took each and how many painted
    vertices lost a third zone or state a zone pair retail never writes.
    """
    painted = getattr(mesh, "body_weights", None)
    carried = getattr(mesh, "body_words", None)
    for name, values in (("body weights", painted),
                         ("carried body lanes", carried)):
        if values is not None and len(values) != len(mesh.vertices):
            raise BuildRefused(
                "mesh %s: %d vertices and %d %s; they are per vertex"
                % (mesh.name, len(mesh.vertices), len(values), name))
    out = []
    for i, p in enumerate(mesh.vertices):
        stated = None
        if painted is not None and painted[i] is not None:
            prefer = vehicledeform.partition(vehicledeform.normalise(p, box))
            try:
                stated = vehiclebodyweights.resolve(painted[i], prefer)
            except ValueError as exc:
                raise BuildRefused("mesh %s vertex %d: %s"
                                   % (mesh.name, i, exc))
        if stated is not None and carried is not None \
                and carried[i] is not None \
                and _same_statement(stated, carried[i], prefer):
            # **An imported body exported unchanged** (RC24): the import
            # wrote the clone's own lanes into the groups, so the painting
            # states exactly what the carried words state. Re-encoding would
            # redraw the total from the position hash; the file's own words
            # are kept instead, total and all.
            out.append(tuple(int(w) for w in carried[i]))
            if counts is not None:
                counts["carried"] += 1
            continue
        if stated is not None:
            out.append(stated_body_influence(p, stated))
            if counts is not None:
                counts["stated"] += 1
                counts["dropped"] += 1 if stated.dropped else 0
                if stated.zone_b is not None and (
                        stated.zone_a, stated.zone_b) \
                        not in vehiclebodyweights.RETAIL_PAIRS:
                    counts["unusual_pairs"] += 1
            continue
        if carried is not None and carried[i] is not None:
            wa, wb = (int(w) for w in carried[i])
            out.append((wa, wb))
            if counts is not None:
                counts["carried"] += 1
            continue
        out.append(body_influence(p, box))
        if counts is not None:
            counts["default"] += 1
    return out


#: How far a painted split may sit from a carried one and still be the same
#: statement: the import writes the weight byte over 252 at six decimals and
#: Blender keeps it as a float32, so an untouched vertex lands within 1e-6;
#: a repainted one is at least a brush stroke away.
SAME_SPLIT = 1e-4


def _same_statement(stated, words, prefer):
    """Whether painted zones and split say what two stored lanes say."""
    try:
        other = vehiclebodyweights.resolve(
            vehiclebodyweights.lanes_to_weights(*words), prefer)
    except ValueError:
        return False
    if other is None:
        return False
    return ((stated.zone_a, stated.zone_b) == (other.zone_a, other.zone_b)
            and abs(stated.share_a - other.share_a) <= SAME_SPLIT)


def body_counts():
    """A fresh tally for `body_influences`."""
    return collections.Counter(stated=0, carried=0, default=0, dropped=0,
                               unusual_pairs=0)


# ------------------------------------------------------------------ geometry

def _mesh_batches(mesh, box, role, chain=None, counts=None,
                  body_tally=None):
    """One authored mesh as a list of `carencode.Batch`.

    The strip is built and **checked against its own triangle set** before a
    byte is encoded, so a stripification that would draw a different surface
    is a build failure rather than a picture.

    `chain` is the part slot's `(head A, head B)` from
    `vehiclepartweights.chains_from_header`, and a body part without one is
    written rigid on index 0 — the shape `PART_INFLUENCE` always had.
    `counts`, when given, collects how many part vertices took the default
    and how many were stated; `body_tally` (`body_counts`) the same for the
    body's own lanes.
    """
    indices, adc = carencode.strip_and_check(mesh.triangles)
    with_influence = role in ("body", "bodypart")
    if role == "body":
        influence = body_influences(mesh, box, body_tally)
    elif role == "bodypart" and chain is not None:
        try:
            shares, stated = vehiclepartweights.shares(
                mesh.vertices, chain, getattr(mesh, "part_weights", None))
        except ValueError as exc:
            raise BuildRefused("mesh %s: %s" % (mesh.name, exc))
        influence = [part_influence(p, s)
                     for p, s in zip(mesh.vertices, shares)]
        if counts is not None:
            counts["stated"] += stated
            counts["default"] += len(shares) - stated
    else:
        influence = [PART_INFLUENCE] * len(mesh.vertices)
    out = []
    for start, stop in carencode.split(len(indices)):
        run = indices[start:stop]
        out.append(carencode.Batch(
            positions=[mesh.vertices[i] for i in run],
            adc=adc[start:stop],
            normals=[mesh.normals[i] for i in run],
            uvs=[mesh.uvs[i] for i in run],
            influence_a=[influence[i][0] for i in run] if with_influence else [],
            influence_b=[influence[i][1] for i in run] if with_influence else [],
        ))
    return out


def _mesh_flags(index, glass_index, meshes=(), role=None, synthesised=None):
    """`mx16MeshFlags` for one mesh of an object.

    **The field is a ROLE and this function used to synthesize it from an
    ordinal.** `MESH_ROLES` carries the vocabulary and the measurements; the
    superseded rule is kept below because somebody will re-derive it.

    > *Superseded 2026-08-24.* "A single bit, in order, with the glass mesh on
    > `GLASS_FLAG`. Measured: every one of 6,077 non-glass meshes carries a
    > power of two, every one of 816 glass meshes carries exactly 0x100, and
    > the bit indices are non-decreasing across an object on 96.5%."
    >
    > Every number in that is correct and the conclusion drawn from it is not.
    > **The 96.5% is an ordering convention and the 3.5% is the semantics**:
    > a body's meshes happen to be *authored* in role order, so an ordinal
    > agrees with the role most of the time on the object type that was
    > measured. It disagrees on **1,893 of 6,893 meshes (27.5%)** overall, and
    > the case that kills it outright is the single-mesh wheel — `0x0002` on
    > 216 objects, where an ordinal writes `0x0001`.

    When `role` is declared it is used, and nothing is invented. When it is
    not, the ordinal is used **and the mesh's name is appended to
    `synthesised`** so the caller can report it: an authoring rule the writer
    guessed at must say that it guessed (doctrine §20). Passing `None` for
    `synthesised` means the caller does not want to know, which is the
    behavior every pre-existing caller had.
    """
    if role is not None:
        try:
            return MESH_ROLES[role]
        except KeyError:
            raise BuildRefused(
                "mesh role %r is not one this format has a bit for; the "
                "vocabulary is %s"
                % (role, ", ".join(sorted(set(MESH_ROLES)))))
    if index == glass_index:
        return GLASS_FLAG
    if synthesised is not None:
        name = getattr(meshes[index], "name", "mesh %d" % index) \
            if index < len(meshes) else "mesh %d" % index
        synthesised.append(name)
    alphas = [getattr(m, "alpha", ALPHA_DRAWN) for m in meshes]
    if alphas and alphas[index] == BLUR_ALPHA and index > 0:
        return _mesh_flags(index - 1, glass_index, meshes)
    if alphas:
        ordinal = sum(1 for i in range(index)
                      if i != glass_index and alphas[i] != BLUR_ALPHA)
    else:
        ordinal = index if glass_index < 0 or index < glass_index else index - 1
    if ordinal >= MAX_NON_GLASS_MESHES:
        raise BuildRefused(
            "an object holds at most %d non-glass meshes -- each takes one "
            "bit below the glass bit -- and this one holds %d"
            % (MAX_NON_GLASS_MESHES, ordinal + 1))
    return 1 << ordinal


def _mesh_opacity(mesh, index, glass_index, glass_opacity, declared=False):
    """`mu8SourceOpacity` / `mu8CurrentOpacity` for one mesh.

    **Two verdicts, kept apart because the corpus separates them.**

    * *Writing one value into both bytes*: **CONFIRMED FORMAT-WIDE.** Equal on
      16,206 of 16,206 non-glass meshes across Burnout 3, Revenge and
      Dominator, 0 exceptions.
    * *`= 128` for every non-glass mesh*: **REFUTED.** 149 carry something
      else — B3 37 (82, 77, 72), Revenge 67 (eight values), Dominator 45
      (all 4) — and by doctrine §4 that 0.6-1.5% is the semantics rather than
      the noise. Every one of the 149 is a `TRANSLUCENT_FLAG` mesh.

    So the byte follows the role, and a declared `opacity` overrides. The pair
    is checked in `verify`, not merely written here.

    **Who owns the glass mesh's byte: `GlassOpacity`, and this consumes it
    (RC-A1).** `declared` is `GlassOpacity.declared` — the author stated
    `spec.glass_opacity` — and that statement wins on the glass mesh even
    when its material carries a per-mesh `opacity`, because it is a sentence
    about this car and the material's number is one about a surface. That is
    what `GlassOpacity` has always documented and what `verify` has always
    checked; this function read the per-mesh value first and never reached
    it, so the two sites disagreed and the bytes followed the wrong one.
    **Measured on the shipped reference vehicle 2026-09-07**, which carries
    `opacity_of_material = {"Body:1": 96}`: authoring 40 through either
    shell's *Glass opacity* control moved **0 bytes** of the built car, and
    the same edit with the material entry removed moved 8 (four LODs, one
    glass mesh each, the source/current pair). The control drew a value the
    build ignored (lane 5-3 finding G-1).

    An INHERITED car-wide value — the texture carrier's own glass, which is
    a fact about somebody else's car — does not win, so every project that
    states no opacity builds exactly the bytes it built before. Neither does
    a declared value reach a `translucent` mesh: retail varies those per mesh
    (149 of 149), and `glass_opacity` is not a sentence about them.
    """
    role = getattr(mesh, "role", None)
    is_glass = role == "glass" or (role is None and index == glass_index)
    if is_glass and declared:
        return int(glass_opacity)
    stated = getattr(mesh, "opacity", None)
    if stated is not None:
        return int(stated)
    if is_glass:
        return glass_opacity
    if role == "translucent":
        raise BuildRefused(
            "%s declares the translucent role, which is the only non-glass "
            "role whose opacity retail varies -- 149 of 149 such meshes carry "
            "a value other than %d -- so the mesh must state its own opacity "
            "rather than have one chosen for it"
            % (getattr(mesh, "name", "a mesh"), OPAQUE_OPACITY))
    return OPAQUE_OPACITY


def _glass_index(meshes):
    """Which mesh an object's `mn8GlassMeshIndex` names, or -1.

    The field names **one** mesh, so an object carrying two glass meshes is
    refused rather than having one of them chosen for it — deciding which
    pane cracks is an authoring decision and not this module's.
    """
    #: **A declared role outranks the texture slot**, because the two disagree
    #: on exactly the mesh that matters. A `translucent` mesh is *also* on
    #: texture slot 2 — all 37 of Burnout 3's carry `tex=2` — so selecting
    #: the glass mesh by slot alone finds two candidates on every car that has
    #: one and refuses a vehicle retail ships. `mn8GlassMeshIndex` names the
    #: `0x0100` mesh; the `0x0200` mesh is not it.
    declared = [i for i, m in enumerate(meshes)
                if getattr(m, "role", None) == "glass"]
    if declared:
        if len(declared) > 1:
            raise BuildRefused(
                "mn8GlassMeshIndex names one mesh and %d declare the glass "
                "role (%s); one of them is the cracked pane or a translucent "
                "mesh, and deciding which is not this module's to choose"
                % (len(declared), ", ".join(meshes[i].name for i in declared)))
        return declared[0]
    if any(getattr(m, "role", None) is not None for m in meshes):
        # Roles are declared on this object and none of them is glass. That
        # is an answer, not a gap — do not fall through to the slot rule and
        # nominate a translucent mesh.
        return -1
    glass = [i for i, m in enumerate(meshes)
             if m.texture_index == TEXTURE_GLASS]
    if not glass:
        return -1
    if len(glass) > 1:
        raise BuildRefused(
            "mn8GlassMeshIndex names one mesh and this object has %d meshes "
            "on the glass slot (%s); merge them or move one to the paint slot"
            % (len(glass), ", ".join(meshes[i].name for i in glass)))
    return glass[0]


# -------------------------------------------------------------------- layout

class _Region(object):
    """One placed run of bytes, and where the writer put it."""

    __slots__ = ("name", "offset", "data")

    def __init__(self, name, offset, data):
        self.name = name
        self.offset = offset
        self.data = data


class _Writer(object):
    """An append-only payload with quadword placement."""

    def __init__(self, prefix):
        self.buf = bytearray(prefix)
        self.regions = []

    def align(self, unit=QUADWORD):
        over = len(self.buf) % unit
        if over:
            self.buf += b"\0" * (unit - over)
        return len(self.buf)

    def put(self, name, data, unit=QUADWORD):
        at = self.align(unit)
        self.buf += data
        self.regions.append(_Region(name, at, data))
        return at


def _refuse_non_ps2(role, carrier):
    """Refuse a carrier whose render payload is not a PS2 DMA chain.

    **Version and byte order do not separate Burnout 3's two platforms.**
    Measured over the whole corpus on 2026-08-25: every Burnout 3 Xbox `.bgv`
    is version `0x17`, family `gen2` and **little-endian** — exactly what its
    PS2 sibling is — so `family != GEN2` and `big_endian` both pass it
    through. Only the payload tells them apart, and `bgvmodel.render_blocks`
    already asks the file rather than the platform: an Xbox
    `mpRenderDataFirst` resolves to bytes that are not a DMA chain, and the
    walk yields nothing.

    **What a missing guard costs is not a refusal, it is a build.** The PS2
    player-vehicle pool is six slots of `SLOT_BYTES`; Burnout 3's Xbox
    vehicles run **161,792 to 643,072 bytes with a median of 534,528**, so the
    median Xbox car is 67,584 bytes past the entire PS2 slot and the largest is
    176,128 past it. Most would be refused for the wrong reason — and the
    small ones would **pass**, and be emitted as a PS2 file wearing an Xbox
    carrier's header.

    The Atlas files this under "what we don't know", which is a category
    error: the *tool* has no Xbox writer, and applying the PS2 budget to an
    Xbox target is a defect rather than an unknown.
    """
    if any(True for _ in bgvmodel.render_blocks(carrier)):
        return
    raise BuildRefused(
        "the %s carrier declares no walkable PS2 render chain, so its payload "
        "is not a PS2 one. Version and byte order do not separate Burnout 3's "
        "platforms -- every Xbox .bgv is version 0x17, gen2 and "
        "little-endian, exactly like its PS2 sibling -- so this is the only "
        "test that does. This builder emits a PS2 DMA chain and a PS2 slot "
        "budget of %d bytes; Burnout 3's Xbox vehicles run 161,792 to 643,072 "
        "bytes and have no such pool." % (role, SLOT_BYTES))


def carried_regions(donor):
    """The donor regions an authored vehicle carries, as contiguous blobs.

    Two of them, and each is contiguous **because the corpus says so** rather
    than because it is convenient: the texture record with its pixels and CLUT
    runs from `mpTexture` to the first byte of the next claimed region, and the
    shadow objects and tag arrays occupy the payload's whole tail.

    Returns `(texture_blob, texture_at, tail_blob, tail_at)`.
    """
    payload = donor.payload
    texture_at = donor.object_pointers[0] if donor.object_pointers else 0
    if not texture_at:
        raise BuildRefused("the donor declares no mpTexture, so an authored "
                           "vehicle would have no raster to draw with")
    shadows = bgvmodel.shadow_objects(donor)
    tail_at = min([o.offset for o in shadows.values()] or [len(payload)])
    tag_ptrs = list(struct.unpack_from(
        donor.endian + "18I", payload, bgvmodel.GEN2_TAG_POINTS))
    for ptr in tag_ptrs:
        if ptr:
            tail_at = min(tail_at, ptr)
    if not tail_at or tail_at <= texture_at:
        raise BuildRefused(
            "the donor's shadow and tag region begins at 0x%X, which is not "
            "after its texture at 0x%X; this payload is not the layout the "
            "builder knows" % (tail_at, texture_at))
    # The texture runs to the start of whatever geometry follows it. Its own
    # end is not stated anywhere, so the bound is the next thing the file
    # declares — and the only claimant between them is render data, which the
    # authored vehicle replaces.
    texture_end = _next_claimed(donor, texture_at, tail_at)
    return (payload[texture_at:texture_end], texture_at,
            payload[tail_at:], tail_at)


def _raster_header(texture_blob, spec):
    """Regenerate the raster's own record when the spec names the texture.

    Returns `(blob, note)`. `note` is None when nothing was generated, which
    is the case for a spec that does not state `raster_name` — the record is
    then carried exactly as before, so this cannot change any existing build's
    bytes.

    The palette count and the `+164` address come from the carrier's own
    record: the first because the paint contract already decides it and this
    is not the place to overrule it, the second because **nothing derives it**
    -- 17 distinct values over 182 shipped records and no field that fixes
    them. Carrying one field and saying so is a smaller claim than carrying
    two hundred and not saying so.
    """
    name = getattr(spec, "raster_name", None)
    if not name:
        return texture_blob, None
    if len(texture_blob) < vehicleraster.RECORD_BYTES:
        raise BuildRefused(
            "the texture carrier's raster region is %d bytes and a "
            "`CGtTexture` record is %d, so there is nothing to regenerate"
            % (len(texture_blob), vehicleraster.RECORD_BYTES))
    source = texture_blob[:vehicleraster.RECORD_BYTES]
    palettes = vehicleraster.palettes_of(source)
    if palettes is None:
        raise BuildRefused(
            "the texture carrier's palette-bank table is none of the %d "
            "shapes the corpus ships, so its palette count cannot be read and "
            "a generated record would be guessing at it"
            % len(vehicleraster.SHAPES))
    # **The carrier's own shape, not a 256x256 assumption (defect A-19).**
    # This called `build` with three arguments and got a 256x256 record over
    # whatever it was given: on the two 512x256 skins the corpus ships, the
    # emitted record described half the pixels at the wrong stride and moved
    # the CLUT pointer 65,536 bytes into raw index data, so all 256 palette
    # entries decoded to (0,0,0,0). `verify()` never read the raster record
    # and `problems()` was never called here, so nothing refused and the car
    # shipped black.
    width, height = vehicleraster.shape_of(source)
    try:
        record = vehicleraster.build(name, palettes,
                                     vehicleraster.carry_from(source),
                                     width, height)
    except vehicleraster.RasterRefused as exc:
        raise BuildRefused("the raster record cannot be generated: %s" % exc)
    # And now it IS called, so a carrier the generator cannot describe is a
    # refusal at build rather than a black car at runtime.
    # `refusals`, not `problems`: the latter deliberately includes the +164
    # residue OBSERVATION, whose own sentence says it is a report and not a
    # refusal, and whose bound is the sample maximum with no headroom.
    said = vehicleraster.refusals(record)
    if said:
        raise BuildRefused(
            "the generated raster record does not describe the carrier:\n"
            + "\n".join("    " + line for line in said))
    note = ("name %r, %dx%d, %d palette(s) from the carrier's own bank "
            "table, and +164 carried (0x%08X)"
            % (name, width, height, palettes,
               vehicleraster.carry_from(source)))
    return record + texture_blob[vehicleraster.RECORD_BYTES:], note


def write_main_rig(header_bytes, endian, bones, lengths=None, skins=None):
    """Write the twenty-bone main rig into a header prefix. Returns bytes.

    **The rig is an authored parameter, and this is what makes it one.** It was
    `CARRIED` — taken whole from whichever file `deformation_profile` named --
    and the row that tracked it asked whether it could be *derived* instead.
    Measured and refused: fitting each bone's three components against the body
    box, the front axle, the rear axle and the axle mean, **fitted on 33 cars
    and scored on the other 34**, leaves **0 of 20 bones inside 0.05 world
    units on all three axes**, and most axes do not beat the residual of simply
    predicting the training mean. The corpus says the same thing from the other
    side: **66 distinct rigs among 67 Burnout 3 cars**, and the one repeat is a
    pair of variants of one vehicle.

    So there is no derivation to implement and the capability an author needs
    is the ability to *state* it. `bones` is twenty 4x3 transforms in the same
    `(right, up, at, pos)` shape `bgvmodel._rw_matrix` returns.

    **`maMainSkinToBoneMatrices` is derived, not asked for.** It is the exact
    inverse of `maMainBoneMatrices` on **4,800 of 4,800** Generation 2 pairs --
    which is why that generation's rig has no hierarchy to walk — so asking a
    caller for it would be asking for a fact the format already determines, and
    letting the two disagree is a way to build a car whose skin does not match
    its bones.

    **And the derivation is numerically exact and not bit-for-bit.** Feeding
    every shipped bone array back through it reproduces the file's own skin
    matrices to a worst component difference of **4.768e-07 over 67 of 67
    cars** — one float32 ULP at that magnitude — while matching **0 of 67**
    byte for byte, because the inverse is computed in double and rounded back
    to float32 by a different route than Criterion's exporter took. Carrying
    the originals instead reproduces the whole rig region byte for byte on
    **67 of 67**. That is a real difference and it is stated rather than smoothed over:
    a caller re-emitting a file it read may pass `skins` to carry the original
    bytes and keep identity, and a caller authoring a new rig has none to pass
    and takes the derivation.
    """
    from ..codecs import bgvmodel as bm
    from . import mesh as mesh_mod
    n = bm.GEN2_NUM_MAIN_BONES
    if len(bones) != n:
        raise BuildRefused(
            "the main rig is %d bones and %d were given; a rig with a "
            "different count is not a Generation 2 rig" % (n, len(bones)))
    need = bm.GEN2_MAIN_BONE_LENGTHS + 4 * n
    if len(header_bytes) < need:
        raise BuildRefused(
            "the header prefix is %d bytes and the rig ends at %d, so this "
            "carrier's header does not hold a Generation 2 main rig"
            % (len(header_bytes), need))
    out = bytearray(header_bytes)
    for k, m in enumerate(bones):
        if m is None or len(m) < 12:
            raise BuildRefused(
                "bone %d is not a 4x3 transform; every one of the twenty is a "
                "real matrix on 240 of 240 shipped files, so a missing one is "
                "a spec defect rather than an unused slot" % k)
        inv = skins[k] if skins is not None else mesh_mod.invert(m)
        if inv is None:
            raise BuildRefused(
                "bone %d's transform is not invertible, so its "
                "`maMainSkinToBoneMatrices` entry cannot be derived -- and "
                "that entry is the exact inverse on 4,800 of 4,800 shipped "
                "pairs, so there is nothing else it could be" % k)
        _pack_rw_matrix(out, endian, bm.GEN2_MAIN_BONE_MATRICES
                        + bm.SIZEOF_MATRIX * k, m)
        _pack_rw_matrix(out, endian, bm.GEN2_MAIN_SKIN_TO_BONE
                        + bm.SIZEOF_MATRIX * k, inv)
    if skins is not None and len(skins) != n:
        raise BuildRefused(
            "the rig carries one skin-to-bone matrix per bone: %d given, %d "
            "needed" % (len(skins), n))
    if lengths is not None:
        if len(lengths) != n:
            raise BuildRefused(
                "the rig carries one length per bone: %d given, %d needed"
                % (len(lengths), n))
        struct.pack_into(endian + "%df" % n, out,
                         bm.GEN2_MAIN_BONE_LENGTHS, *[float(x)
                                                      for x in lengths])
    return bytes(out)


def _pack_rw_matrix(out, endian, at, m):
    """One `RwMatrixTag`: three basis rows and a position, each qword-aligned.

    The three padding words between the rows are left exactly as the carrier
    had them rather than zeroed — they are not this writer's to decide, and a
    reader that has never looked at them cannot say a zero is right.
    """
    struct.pack_into(endian + "3f", out, at, *m[0:3])
    struct.pack_into(endian + "3f", out, at + 16, *m[3:6])
    struct.pack_into(endian + "3f", out, at + 32, *m[6:9])
    struct.pack_into(endian + "3f", out, at + 48, *m[9:12])


def tag_region(carrier):
    """`(lo, hi)` — where a carrier keeps its `CB4VehicleTag` records.

    Measured over the 67 retail Burnout 3 PS2 vehicles: the arrays are
    **contiguous with no gap on 67 of 67** and laid out **in kind order on 67
    of 67**, so the region is one block and its bounds are the least and
    greatest byte any populated slot occupies.

    Returns `None` where the carrier declares no tags at all, which is an
    ordinary case rather than a decode failure — two of the 67 have none.
    """
    payload, e = carrier.payload, carrier.endian
    ptrs = struct.unpack_from(e + "%dI" % bgvmodel.NUM_TAG_KINDS, payload,
                              bgvmodel.GEN2_TAG_POINTS)
    counts = payload[bgvmodel.GEN2_TAG_POINT_COUNTS:
                     bgvmodel.GEN2_TAG_POINT_COUNTS + bgvmodel.NUM_TAG_KINDS]
    live = [(ptrs[k], counts[k]) for k in range(bgvmodel.NUM_TAG_KINDS)
            if ptrs[k] and counts[k]]
    if not live:
        return None
    return (min(a for a, _n in live),
            max(a + bgvmodel.SIZEOF_TAG * n for a, n in live))


def split_tail(carrier, tail_at):
    """`(before, after, tag_lo, tag_hi)` — the tail with its tag block cut out.

    **The tail is four regions in one order, and the tag block is the second.**
    Measured over the 67 retail Burnout 3 PS2 vehicles:

        shadow objects -> tag arrays -> tail structure 1 -> tail structure 2

    on **65 of 67**, with the two exceptions putting their shadow objects last.
    Two adjacencies are exact on all 67: the first tail structure begins at the
    **byte after the last tag record**, and the second sits 0x1C10 = 7,184
    after the first — which is `model.soundesm.SPAN`, reached independently on
    168 corpus files across three titles, so the two are one measurement.

    So a writer that authors its own tag arrays cannot simply truncate: the two
    structures live *after* them, and `bgvmodel.GEN2_TAIL_STRUCT_POINTERS` --
    the pair whose unrelocated carry cost a stack smash and hung every authored
    car up to TEST-0095 — address exactly those bytes. `before` is the shadow
    half, `after` is everything from the end of the tag block on, and the two
    are emitted with the authored arrays between them.

    Refuses the two cars whose shadow objects sit after their tags, because
    cutting there would take the shadows with it.
    """
    region = tag_region(carrier)
    if region is None:
        raise BuildRefused(
            "the tail carrier declares no tag points at all, so there is no "
            "tag block to replace and nothing states where an authored one "
            "would go")
    lo, hi = region
    if lo < tail_at:
        raise BuildRefused(
            "the tail carrier's first tag record is at 0x%06x and its tail "
            "begins at 0x%06x" % (lo, tail_at))
    for role, obj in sorted(bgvmodel.shadow_objects(carrier).items()):
        if obj.offset >= lo:
            raise BuildRefused(
                "the tail carrier's %s sits at 0x%06x, after its tag block at "
                "0x%06x. 65 of the 67 retail vehicles lay the tail out as "
                "shadow, then tags, then the two tail structures; this one "
                "does not, and cutting the tag block out would take the "
                "shadow with it. Name a different tail carrier."
                % (role, obj.offset, lo))
    payload = carrier.payload
    if hi > len(payload):
        raise BuildRefused(
            "the tail carrier's last tag record ends at 0x%06x, past its "
            "%d-byte payload" % (hi, len(payload)))
    return payload[tail_at:lo], payload[hi:], lo, hi


def _next_claimed(donor, after, limit):
    """The first offset past `after` that some declared structure occupies."""
    best = limit
    for lod in donor.populated_lods:
        if after < lod.offset < best:
            best = lod.offset
        for obj in lod.objects():
            if obj is None:
                continue
            if after < obj.offset < best:
                best = obj.offset
            for mesh in obj.meshes:
                for off in (mesh.render_first, mesh.render_rest):
                    if off and after < off < best:
                        best = off
    return best


# --------------------------------------------------------------------- build

def donor_glass_opacity(donor):
    """The donor's own glass opacity, or the corpus fallback.

    Glass is the one mesh whose opacity the corpus does not fix, so it is
    carried by name like the raster rather than invented — and reported, so a
    reader can see that the authored car's windows are the donor's windows.

    **This is the car-wide fallback and it is not the whole answer.** It
    returns the first glass mesh found while walking, which is right for the
    58 of 67 retail Burnout 3 PS2 vehicles that carry one value and wrong for
    the 7 that carry two. Use `donor_glass_opacities` where the object is
    known; this stays because a car with no matching object still needs an
    answer.
    """
    for lod in donor.populated_lods:
        for obj in (lod.objects() if callable(lod.objects) else lod.objects):
            for mesh in obj.meshes:
                if mesh.flags == GLASS_FLAG:
                    return mesh.source_opacity
    return GLASS_OPACITY_FALLBACK


def donor_glass_opacities(donor):
    """`{(role, slot): opacity}` for every object of `donor` carrying glass.

    **A car does not have one glass opacity, and assuming it did lost a value
    and then refused the loss.** Measured 2026-09-02 over every Burnout 3
    build in the corpus — 13 builds, 741 vehicles, 1,634 glass-bearing
    objects:

    * **0 of 1,634 objects carry more than one glass opacity**, so
      `(role, slot)` is the key the format uses;
    * **7 of 67** SLUS-21050 vehicles carry **two** distinct values across
      their objects — CUPECAR3 (4, 77), HEVYCAR3 (4, 77), MSCLCAR4 (27, 77),
      MSCLCAR5 (85, 100), MSCLCAR9 (27, 77), SUPRCAR1 (4, 77), SUPRCAR6
      (4, 77) — always the body's glass differing from one body part's.

    Before this the writer flattened the second value onto the first and
    `verify` then refused its own output, so those 7 cars could not be
    re-authored at all. They were exactly the 7 that failed.
    """
    out = {}
    for lod in donor.populated_lods:
        for obj in (lod.objects() if callable(lod.objects) else lod.objects):
            if obj is None:
                continue
            for mesh in obj.meshes:
                if mesh.flags == GLASS_FLAG:
                    out.setdefault((obj.role, obj.slot), mesh.source_opacity)
    return out


class GlassOpacity(object):
    """What a glass mesh's opacity is, asked per object.

    A declared `spec.glass_opacity` overrides everything and applies to the
    whole car, because that is a statement the author made about the car. A
    carried one is per object, because that is how the carrier stores it.

    **This is the owner of that rule and `_mesh_opacity` is its consumer
    (RC-A1).** `declared` travels with the value into `_mesh_opacity`, which
    used to prefer a per-mesh `opacity` over it and left the control inert on
    the SDK's own shipped example — see that function for the measurement.
    `verify` reads this class the same way, so the writer and the check now
    agree with the sentence above instead of only two of the three.
    """

    __slots__ = ("default", "per_object", "declared")

    def __init__(self, default, per_object=None, declared=False):
        self.default = int(default)
        self.per_object = dict(per_object or {})
        self.declared = bool(declared)

    def for_object(self, role, slot):
        if self.declared:
            return self.default
        return self.per_object.get((role, slot), self.default)

    def values(self):
        return sorted(set([self.default]) | set(self.per_object.values()))


#: **Three carriers, not one donor.** Each names the file a region's bytes
#: come from, and they are independent by construction: choosing a different
#: `tail` cannot change a single byte of the texture, and choosing a different
#: `texture` cannot move a tag point.
#:
#: This replaced a single `donor` argument, and the difference is the whole of
#: the 2026-08-25 donorless work. A monolithic donor made every unauthored
#: value come from *whichever car happened to be named*, so a modder picking a
#: car for its rig also inherited its windows, its shadow and its exhaust
#: anchors, and nothing said so. Naming the regions separately does not by
#: itself author any of them — what it does is make each one a **declared
#: choice** with its own name in the report.
#:
#: `donor=X` is still accepted and means `Carriers(X, X, X)`, so every caller
#: written before this keeps working and gets exactly the bytes it got before.
Carriers = collections.namedtuple("Carriers", "header texture tail")


def carriers_of(donor=None, header=None, texture=None, tail=None):
    """Build a `Carriers`, defaulting every unset slot to `donor`."""
    header = header or donor
    texture = texture or donor
    tail = tail or donor
    if header is None or texture is None or tail is None:
        raise BuildRefused(
            "every carried region needs a source: header (the rig, the "
            "bounding boxes and the hull), texture (the raster, its pixels "
            "and its CLUT) and tail (the shadow objects and the tag arrays). "
            "Name a file for each, or pass one donor for all three.")
    return Carriers(header, texture, tail)


def _header_prefix_size(model):
    """Actual header boundary, including vehicles with no LOD 0.

    `bgvmodel.header_size` is the literal LOD 0 pointer and is zero when that
    slot is absent. Later LODs can remain far beyond the fixed-size Gen2
    header; never slice at the zero pointer or at their first offset.
    """
    offsets = [int(o) for o in model.lod_offsets if o]
    if not offsets:
        raise BuildRefused("the header carrier has no populated LOD, so its "
                           "header boundary cannot be established")
    first = min(offsets)
    if model.header_size:
        if model.header_size != first or first > len(model.payload):
            raise BuildRefused("the header carrier's LOD 0 pointer %d is not "
                               "its first valid LOD within %d bytes" %
                               (model.header_size, len(model.payload)))
        return first
    expected = model.expected_header_size
    # LOD 0 can be disabled without relocating the remaining LOD records.
    # The first *populated* pointer can therefore be far past the prefix.
    if (expected is None or expected > first
            or expected > len(model.payload)):
        raise BuildRefused("the header carrier's first LOD begins at %d; "
                           "version 0x%X requires a %s-byte header before it "
                           "within its %d-byte payload" %
                           (first, model.version, expected, len(model.payload)))
    return expected


def _agree(carriers):
    """Refuse three carriers that cannot be mixed, naming which disagrees.

    The regions are relocated by arithmetic on offsets the header declares, so
    a mixture only means anything when all three describe one layout. Version,
    family, byte order and header size are the four that decide it; a mismatch
    is a refusal rather than a silent reinterpretation, because the failure
    mode is a file that parses and loads a stranger's pointer.
    """
    ref = carriers.header
    prefix = _header_prefix_size(ref)

    def refuse(name, what, a, b):
        return BuildRefused(
            "the %s carrier disagrees with the header carrier about "
            "%s (%r against %r). Regions are relocated by arithmetic "
            "on offsets the header declares, so three carriers have "
            "to describe one layout." % (name, what, b, a))

    for name, got in zip(Carriers._fields, carriers):
        # **Identity before layout.** Family, version and byte order are
        # compared first, so a carrier of another kind is refused by name.
        # From 2026-10-25 the header boundary was measured first, which read
        # layout fields a foreign carrier need not have and blamed "the
        # header carrier" for whatever it found there (found 2026-11-13,
        # `test_donorless`).
        for what, a, b in (("family", ref.family, got.family),
                           ("version", ref.version, got.version),
                           ("byte order", ref.big_endian, got.big_endian)):
            if a != b:
                raise refuse(name, what, a, b)
        got_prefix = prefix if got is ref else _header_prefix_size(got)
        if got_prefix != prefix:
            raise refuse(name, "header size", prefix, got_prefix)


def build(donor=None, spec=None, carriers=None):
    """Assemble a payload. Returns `(payload, report)` and writes nothing.

    `donor` is a parsed Generation 2 `bgvmodel.VehicleModel` and fills all
    three carriers; `carriers` names them separately. `spec` is a
    `VehicleSpec`. The report names every carried region **with the file it
    came from**, every authored region, the emitted size and the headroom
    against the console's slot.
    """
    carriers = carriers or carriers_of(donor)
    _agree(carriers)
    header, texture_src, tail_src = carriers
    if header.family != bgvmodel.GEN2:
        raise BuildRefused(
            "the header carrier is %s and this builder emits Generation 2 "
            "only -- the LOD record's twelve slot words divide 1 + 6 + 5 "
            "there and 1 + 8 + 3 in Generation 3" % header.family)
    if header.big_endian:
        raise BuildRefused("the header carrier is big-endian; its render "
                           "payload is not a DMA chain and this builder emits "
                           "one")
    for role, carrier in (("header", header), ("texture", texture_src),
                          ("tail", tail_src)):
        _refuse_non_ps2(role, carrier)
    e = header.endian
    texture_blob, _tex_from, _unused_tail, _unused_from = \
        carried_regions(texture_src)
    _unused_tex, _unused_at, tail_blob, tail_from = carried_regions(tail_src)
    # **The raster's 200-byte record is generated, not carried, when the spec
    # names the texture.** 168 of its 200 bytes are byte-identical on every
    # vehicle raster of three titles, and the 32 that vary are a name, a
    # palette-bank shape, two fields that shape determines, and one GS address
    # nothing derives. `model.vehicleraster` rebuilds **182 of 182** shipped
    # records byte for byte from that profile, so the only thing carried here
    # is that address — and it is carried on purpose and said so, rather than
    # a whole header being inherited because nobody had measured it.
    texture_blob, raster_note = _raster_header(texture_blob, spec)

    # **The main rig, where the spec states one.** Carried otherwise, so this
    # cannot move an existing build's bytes; see `write_main_rig` for why
    # there is nothing to derive here and `VehicleSpec.bone_rig` for the
    # measurement that settled it.
    prefix_size = _header_prefix_size(header)
    header_prefix = header.payload[:prefix_size]
    rig_note = None
    if spec.bone_rig is not None:
        bones, rig_lengths = (spec.bone_rig if len(spec.bone_rig) == 2
                              else (spec.bone_rig, None))
        header_prefix = write_main_rig(header_prefix, e, bones, rig_lengths)
        rig_note = ("%d bone(s) authored; `maMainSkinToBoneMatrices` derived "
                    "as their inverses, which is what the format is"
                    % len(bones))
    writer = _Writer(header_prefix)
    box = _body_box(spec)
    # **Glass opacity is a declared field now, and the carrier is the
    # fallback.** It is one byte in 0..128 and there has never been a reason
    # for it to be inherited: a modder who wants darker windows was made to go
    # and find a car that had them. `spec.glass_opacity` is `None` for every
    # caller written before 2026-08-25, which keeps their bytes identical.
    declared = getattr(spec, "glass_opacity", None)
    if declared is None:
        per_object = donor_glass_opacities(texture_src)
        glass = GlassOpacity(donor_glass_opacity(texture_src), per_object)
        seen = glass.values()
        glass_from = (
            "the texture carrier's own glass, per object: %s of %d"
            % (", ".join(str(v) for v in seen), GLASS_OPACITY_MAX))
        if len(seen) > 1:
            glass_from += (" -- this carrier's windows are not all the same, "
                           "and each object keeps its own")
    else:
        value = int(declared)
        if not 0 <= value <= GLASS_OPACITY_MAX:
            raise BuildRefused(
                "glass_opacity is %d; the field is one byte and every retail "
                "value measured is in 0..%d, where %d is fully opaque"
                % (value, GLASS_OPACITY_MAX, GLASS_OPACITY_MAX))
        glass = GlassOpacity(value, declared=True)
        glass_from = "declared: %d of %d" % (value, GLASS_OPACITY_MAX)
    report = {"carried": [], "authored": [], "lods": []}

    # **A part vertex's share is relative to the bones this file will
    # carry**, so the chains are read back from the header prefix after
    # `write_main_rig` — authored or carried, whichever the game will bend.
    chains = vehiclepartweights.chains_from_header(header_prefix, e)
    part_counts = {"default": 0, "stated": 0}
    body_tally = body_counts()
    lod_offsets = [0] * bgvmodel.NUM_LOD_SLOTS
    for lod in sorted(spec.lods, key=lambda l: l.level):
        lod_offsets[lod.level] = _emit_lod(writer, lod, box, e, report,
                                          glass, chains, part_counts,
                                          body_tally)
    # **Whose body crumple this is** (RC24, audit F7). Reported only where
    # something other than the rule wrote a lane, so a build with nothing
    # painted and nothing carried reports exactly what RC23 reported.
    if body_tally["stated"] or body_tally["carried"]:
        report["authored"].append(
            {"region": "body influence lanes", "domain": "body_weights",
             "default": body_tally["default"],
             "stated": body_tally["stated"],
             "carried": body_tally["carried"],
             "dropped": body_tally["dropped"],
             "unusual_pairs": body_tally["unusual_pairs"],
             "from": ("%d body vertex/vertices take the painted zone weights "
                      "(zones and split the modeler's, the total the game's "
                      "own per-vertex draw), %d keep the source car's own "
                      "lanes at an unmoved position, and %d take the "
                      "generated default; %d painted vertex/vertices named "
                      "more than two zones and kept the two heaviest, and %d "
                      "pair zones no retail car pairs"
                      % (body_tally["stated"], body_tally["carried"],
                         body_tally["default"], body_tally["dropped"],
                         body_tally["unusual_pairs"]))})
    if part_counts["default"] or part_counts["stated"]:
        report["authored"].append(
            {"region": "body-part influence lanes", "domain": "part_weights",
             "default": part_counts["default"],
             "stated": part_counts["stated"],
             "from": ("%d part vertex/vertices take the generated default "
                      "(a ramp along each part's own two-bone chain) and %d "
                      "the share the author stated, so every detachable "
                      "part bends when the game bends its chain"
                      % (part_counts["default"], part_counts["stated"]))})

    # **Authored tags replace the carried half of the tail.** With
    # `spec.tags` set, the carrier supplies its shadow objects and nothing
    # else: the tag block is emitted from the specification immediately after
    # them, and every one of the eighteen pointers addresses the new bytes.
    # Without it, the whole tail is carried and the emitted bytes are exactly
    # what every caller written before this got.
    authored_tags = None
    tail_after = tag_lo = tag_hi = None
    if spec.tags is not None:
        if spec.tag_positions:
            raise BuildRefused(
                "the spec states both `tags` and `tag_positions`. The first "
                "authors the whole table and the second moves anchors the "
                "carrier already has; one of them would silently win, so "
                "state one")
        tail_blob, tail_after, tag_lo, tag_hi = split_tail(tail_src, tail_from)

    texture_at = writer.put("texture", texture_blob)
    tail_at = writer.put("shadow objects and tag points"
                         if spec.tags is None else "shadow objects",
                         tail_blob)
    tag_pointers = tag_counts = None
    struct_shift = None
    if spec.tags is not None:
        # **The skin is the body this build just emitted, at the level it was
        # emitted from, through the box it was emitted with.** A tag inherits
        # the influence lanes of the body vertex nearest it — 1,637 of 1,647
        # retail tags on bone 0, 1,633 on bone 1 — so the words it copies have
        # to be the words in the file.
        #
        # > *Corrected 2026-09-03.* This used to build its own box here, over
        # > the body vertices of **every** LOD, while `_emit_lod` above wrote
        # > influence words against `_body_box(spec)`, the densest level's. The
        # > two disagree on any car whose lower levels reach further, and under
        # > the superseded partition rule the disagreement was invisible: it
        # > only moved a tag between zones near a plane. Under the rule that
        # > actually reproduces retail it would skin a tag to a lane the file
        # > does not carry, so the boxes are now one box by construction.
        skin = _emitted_skin(spec, box)
        authored_tags = vehicletagauthor.authored_tags(spec.tags, skin)
        blob, tag_pointers, tag_counts = vehicletagauthor.encode(
            authored_tags, writer.align(), e)
        if blob:
            writer.put("tag points", blob)
        # **The two tail structures live after the tag block and move with
        # it.** Their pointers are relocated by their own shift, which is not
        # the shadow half's: the authored table is a different size from the
        # carried one it replaces, so the two halves move by different amounts.
        after_at = writer.put("tail structures", tail_after)
        struct_shift = after_at - tag_hi
        report["tags"] = vehicletagauthor.report(authored_tags)
        report["tags"]["complaints"] = vehicletagauthor.validate(
            authored_tags, _body_bounds(spec), spec.wheel_matrices,
            _wheel_radius(spec))

    def _named(model):
        return getattr(model, "source_name", None) or \
            getattr(model, "name", None) or "the named carrier"

    report["carriers"] = {
        "header": _named(header), "texture": _named(texture_src),
        "tail": _named(tail_src),
    }
    report["carried"] = [
        {"region": ("texture (pixels, CLUT)" if raster_note
                    else "texture (raster, pixels, CLUT)"),
         "bytes": len(texture_blob),
         "domain": ("texture_pixels, paint_palette" if raster_note
                    else "raster_structure, texture_pixels, paint_palette"),
         "from": "the texture carrier's mpTexture (%s)%s"
                 % (_named(texture_src),
                    "; its 200-byte record is GENERATED -- %s" % raster_note
                    if raster_note else "")},
        {"region": ("shadow objects and tag points" if spec.tags is None
                    else "shadow objects"),
         "bytes": len(tail_blob),
         "domain": "shadow, tag_arrays" if spec.tags is None else "shadow",
         "from": "the tail carrier's payload tail (%s)" % _named(tail_src)},
        # **The `domain` follows the `region` (2026-09-03).** The region text
        # already dropped the bone rig when the spec states one — `rig_note`
        # is set exactly when `write_main_rig` has overwritten those bytes —
        # and the domain list beside it went on naming `main_rig` anyway, so
        # one row said both that the rig was authored and that it was carried.
        # RC23 audit F8: the vehicle box, the hull, the part boxes and the
        # part and wheel bindings are generated now; what the prefix still
        # carries is the constants (version, rig type, part radii, the
        # constant runs at +5728 and +5822, one value on 67 of 67).
        {"region": ("header prefix (constants)" if rig_note
                    else "header prefix (bone rig, constants)"),
         "bytes": prefix_size,
         "domain": ("header_constants" if rig_note
                    else "main_rig, header_constants"),
         "from": "the header carrier (%s)" % _named(header)},
        {"region": "glass opacity", "bytes": 1, "domain": "glass_opacity",
         "from": glass_from},
    ]

    out = writer.buf
    over = len(out) % SECTOR
    if over:
        out += b"\0" * (SECTOR - over)

    _patch_header(out, header, spec, e, lod_offsets, texture_at,
                  tail_at - tail_from, tail_src=tail_src,
                  tag_pointers=tag_pointers, tag_counts=tag_counts,
                  struct_shift=struct_shift, report=report)
    # **Every carried tag kind is measured against this car's own geometry, or
    # the build is refused.** `_place_tags` is opt-in and always was, so a spec
    # declaring no `tag_positions` shipped the carrier's anchors untouched --
    # which is how TEST-0108's MT1 came to fire its boost flames 23.6-34.3 cm
    # outboard of pipes it had authored somewhere else (V-7). The check runs
    # here rather than inside `_place_tags` precisely because the defect is the
    # case where that function returns at its first line.
    #
    # `spec.tags` authors the whole eighteen-slot table and carries no anchor
    # byte at all, so there is nothing for this to be about.
    if spec.tags is None:
        placed, tag_report = vehicletagcheck.resolve(spec, tail_src)
        spec = spec._replace(tag_positions=placed)
        report["carried_tags"] = tag_report
        # **The resolved spec has to travel, because `verify` reads
        # `spec.tag_positions` to decide which anchors were meant to move.**
        # Without this the caller hands `verify` the spec it wrote, the derived
        # axle centers are not in it, and the emitted file is refused for
        # moving a tag "that was not placed" — by the two lines above, which
        # placed it. A resolution that is invisible to the checker is a
        # resolution the checker reports as a defect.
        report["resolved_spec"] = spec
    _place_tags(out, tail_src, spec, e, report)
    _bind_parts(out, e, report)

    if len(out) > SLOT_BYTES:
        # **A refusal owes the reader the operation that clears it.** This
        # said the size and stopped, and the first car authored from nothing
        # met it 176 bytes over — 0.04% — with no way to learn that three of
        # the four regions are carried and only the geometry is the author's,
        # nor that a ladder is the control. The carried figures come out of
        # the report this function has already filled in.
        carried = sum(int(row.get("bytes") or 0)
                      for row in (report.get("carried") or ()))
        raise BuildRefused(
            "the payload is %d bytes and Burnout 3's player vehicle slot is "
            "%d; a record larger than its slot overwrites its neighbour."
            "\n\nOver by %d byte(s) -- %.2f%%. Of the whole payload, "
            "%d bytes are CARRIED regions -- the texture, the shadow and the "
            "header prefix -- and are not yours to shrink; the other %d are "
            "your geometry.\n\nThe control is the detail ladder: state a "
            "lod_ladder for this car and decimate its finest level. "
            "Decimating the wheel alone is usually enough and is the least "
            "visible, because the same object is drawn at every corner and "
            "again for each of the three speed variants -- so a triangle "
            "taken off it is taken off twelve times."
            % (len(out), SLOT_BYTES, len(out) - SLOT_BYTES,
               100.0 * (len(out) - SLOT_BYTES) / float(SLOT_BYTES),
               carried, len(out) - carried))
    if authored_tags:
        report.setdefault("authored", []).append(
            {"region": "tag points", "domain": "tag_arrays",
             "records": report["tags"]["records"],
             "bytes": report["tags"]["bytes"],
             "from": "authored -- the eighteen-slot table is emitted from the "
                     "spec and no carrier tag byte is in this file"})
    report["bytes"] = len(out)
    report["slot_headroom"] = SLOT_BYTES - len(out)
    return bytes(out), report


#: `maau8BodyPartBoneIndices` u8[6][2], `maau8WheelBoneIndices` u8[6][2],
#: `maarBodyPartBoneWeights` f32[6][2], `maarWheelBoneWeights` f32[6][2],
#: `maBodyPartBBoxes` SRCBBox[6] (32 B: max corner, a word, min corner, a
#: word). Offsets in the Generation 2 header (RC23 audit F1/F4).
OFF_PART_ZONES = 2786
OFF_WHEEL_ZONES = 2798
OFF_PART_ZONE_WEIGHTS = 2836
OFF_WHEEL_ZONE_WEIGHTS = 2884
OFF_PART_BOXES = 3744
#: The word after each part box's maximum corner, and the word after its
#: minimum corner: 0x00112450 in both on 375 of 375 retail slots (NTSC-U),
#: the same word `BBOX_SUP_W` the vehicle box carries.
PART_BOX_SUP_W = 0x00112450


def _bind_parts(out, e, report=None):
    """Each body part's and wheel's deformation-zone binding and each part's
    box, from this car's own emitted geometry (RC23 audit F1, F4).

    **These used to be the header carrier's**: an authored car's boot bound
    to another car's front zones, its part boxes 0.06-1.58 m off its parts.
    Retail's own rules, measured over the 67 NTSC-U cars and the PAL export
    (*rc23/research/audit/evidence/b3_joinnearest2*.json*, *b3_rigtables*):

    * a **part** binds to the two zones (and weights over 256) of the body
      vertex nearest its hinge origin at the finest level: 374 of 375 slots
      (primary zone; the second where the vertex has one), weights within
      1/64 on 372;
    * a **wheel** has no exact rule; the body vertex nearest the hub raised by
      one wheel radius gives retail's primary zone on 225 of 274 and a zone of
      its stored pair on 271 of 274, the best of the anchors measured;
    * a **part box** is the part-local AABB of the part's objects over every
      level: exact (1 mm) on 349 of 375, within 1 cm on 358.

    A single-influence vertex's second weight is written 0.0 (retail leaves an
    uninitialised denormal there, 274 of 274 such slots)."""
    from ..codecs import bgv as bgv_codec
    from ..codecs import base as codec_base
    from . import vehicledeform
    codec = codec_base.get_codec("bgv")
    # The car this module just emitted: a parse failure here is a defect in
    # the writer and is raised, never skipped (a skipped derivation leaves
    # the carrier's bindings in place, which is the defect this fixes).
    model = codec.model_of(codec.parse(bytes(out),
                                       codec_base.Context(source="built")))
    levels = [l.level for l in model.populated_lods]
    if not levels:
        return
    sites = vehicledeform.sites(model, lods=[max(levels)])
    if not sites:
        return
    pay = model.payload
    words = [(struct.unpack_from(e + "H", pay, s.offset_a)[0],
              struct.unpack_from(e + "H", pay, s.offset_b)[0]) for s in sites]

    def nearest(at):
        i = min(range(len(sites)), key=lambda j: (
            (at[0] - sites[j].position[0]) ** 2
            + (at[1] - sites[j].position[1]) ** 2
            + (at[2] - sites[j].position[2]) ** 2, j))
        return words[i]

    def write(zones_at, weights_at, k, pair):
        wa, wb = pair
        za, zb = vehicledeform.zone_of(wa), vehicledeform.zone_of(wb)
        qa = vehicledeform.weight_of(wa) / 256.0
        qb = vehicledeform.weight_of(wb) / 256.0
        struct.pack_into("2B", out, zones_at + 2 * k, za, zb)
        struct.pack_into(e + "2f", out, weights_at + 8 * k, qa, qb)
        return [za, zb, round(qa, 4), round(qb, 4)]

    def translation(m):
        if m is None:
            return None
        flat = [float(v) for row in m for v in row] if \
            isinstance(m[0], (tuple, list)) else [float(v) for v in m]
        return tuple(flat[9:12]) if len(flat) >= 12 else None
    parts, wheels, boxes = [], [], []
    for k in range(model.num_body_parts):
        mats = model.body_part_matrices
        at = translation(mats[k]) if k < len(mats) else None
        if at is None:
            continue
        parts.append(write(OFF_PART_ZONES, OFF_PART_ZONE_WEIGHTS, k,
                           nearest(at)))
        pts = []
        for lod in model.populated_lods:
            obj = lod.body_parts[k] if k < len(lod.body_parts) else None
            if obj is not None:
                pts += _object_points(model, obj)
        if pts:
            sup = [max(p[i] for p in pts) for i in range(3)]
            inf = [min(p[i] for p in pts) for i in range(3)]
            base = OFF_PART_BOXES + 32 * k
            struct.pack_into(e + "3f", out, base, *sup)
            struct.pack_into(e + "I", out, base + 12, PART_BOX_SUP_W)
            struct.pack_into(e + "3f", out, base + 16, *inf)
            # The minimum corner's word carries the same constant (375 of
            # 375 retail slots; independent verifier V-B3-REGRESSION-RC23
            # found the first RC23 build writing the maximum's z here).
            struct.pack_into(e + "I", out, base + 28, PART_BOX_SUP_W)
            boxes.append([[round(v, 4) for v in sup],
                          [round(v, 4) for v in inf]])
    radius = float(getattr(model, "wheel_radius", 0.0) or 0.0)
    for k in range(model.num_wheels):
        mats = model.wheel_matrices
        hub = translation(mats[k]) if k < len(mats) else None
        if hub is None:
            continue
        wheels.append(write(OFF_WHEEL_ZONES, OFF_WHEEL_ZONE_WEIGHTS, k,
                            nearest((hub[0], hub[1] + radius, hub[2]))))
    if report is not None:
        report.setdefault("authored", []).append(
            {"region": "part and wheel deformation bindings, part boxes",
             "domain": "part_bindings",
             "parts": parts, "wheels": wheels, "part_boxes": boxes,
             "from": "derived from this car's own body: a part binds to the "
                     "zones of the body vertex nearest its hinge (retail's "
                     "rule on 374 of 375 slots), a wheel to the vertex above "
                     "its hub (retail's pair on 271 of 274), a part box is its "
                     "own local bounds over every level (349 of 375 exact). "
                     "These were the header carrier's until RC23."})


def _body_bounds(spec):
    """The axis-aligned box of the authored body geometry, or None.

    Body objects only, because theirs are the vertices already in the
    vehicle's own space — a body part's are relative to its hinge origin and
    a wheel's to its hub. It is also the box `TAG_PLACEMENT_MARGIN` was
    measured against, so the constant and the check are about one thing.
    """
    points = [v for lod in spec.lods for obj in lod.objects
              if obj.role == "body" for mesh in obj.meshes
              for v in mesh.vertices]
    if not points:
        return None
    return ([min(p[i] for p in points) for i in range(3)],
            [max(p[i] for p in points) for i in range(3)])


def _place_tags(out, donor, spec, e, report):
    """Move the anchors of a tag kind the donor already declares.

    **A flame comes out of a `CB4VehicleTag`, not out of the geometry.** The
    pipe is modeled in the body mesh and the emitter is a record in
    `mpaTagPoints`, so an authored car whose exhaust is somewhere new draws
    its own pipe correctly and still burns at the donor's. Nothing downstream
    notices, because nothing downstream reads both.

    **What this will not do, and each refusal is a layout fact.**

    * *Create a kind the donor lacks.* The arrays live in the payload tail,
      which this writer carries as one blob and re-points; a nineteenth record
      needs space inside that blob, and `model.vehicletags._free_region` is
      the module that knows how to find it and when to refuse. Two writers
      taking the same decision by different rules is how they drift apart.
    * *Change a count.* The same reason, one step smaller.
    * *Move an anchor across the center line.* A tag is skinned
      (`bgvmodel.TAG_BONES`) and Generation 2 binds its rear kinds to bones
      {1, 2}, the two rear corners. `SPRT/CAR1` binds its right exhaust to
      (2, 1) and its left to (1, 2), so the pair is not interchangeable, and
      an array stated in the wrong order leaves each flame driven by the far
      side's bone. Refusing beats silently rebinding: the caller's list is
      what is wrong, and only the caller can say so.

    Everything else about each record — normal, size, cone and color — stays
    the donor's. That is the point: a position was asked for and a position
    is what changes.

    **Except the skin, which belongs to the position (RC24, audit F13).** A
    tag rides the body vertex nearest it: retail's own bones are that
    vertex's two lane zones on 1,637 and 1,633 of 1,647 tags, its weights
    that vertex's weight bytes on 1,628 and 1,631 (SLUS-21050, densest
    level; `vehicletagauthor` has the table and the rotated control). An
    anchor moved more than `TAG_MOVED` from the carrier's is therefore
    re-skinned by that rule against the body this build emitted
    (`_emitted_skin`), and the report names the old and new pair. An anchor
    left where the carrier had it keeps the carrier's skin byte for byte.

    > *Superseded 2026-10-06 (RC24).* "Everything else about each record —
    > normal, size, cone, color, bone indices and blend weights — stays the
    > donor's." A moved exhaust kept the bones of the place it was moved
    > FROM, so after a crash its flame followed another corner of the car.
    """
    if not spec.tag_positions:
        return
    skin = []
    bounds = _body_bounds(spec)
    ptrs = struct.unpack_from(e + "%dI" % bgvmodel.NUM_TAG_KINDS, out,
                              bgvmodel.GEN2_TAG_POINTS)
    counts = out[bgvmodel.GEN2_TAG_POINT_COUNTS:
                 bgvmodel.GEN2_TAG_POINT_COUNTS + bgvmodel.NUM_TAG_KINDS]
    carried = collections.defaultdict(list)
    for tag in bgvmodel.tag_points(donor):
        carried[tag.kind].append(tag)

    placed = []
    for name in sorted(spec.tag_positions):
        if name not in bgvmodel.TAG_KINDS:
            raise BuildRefused(
                "tag_positions names %r and EB4VehicleTags declares %s"
                % (name, ", ".join(bgvmodel.TAG_KINDS)))
        kind = bgvmodel.TAG_KINDS.index(name)
        want = [tuple(float(c) for c in p) for p in spec.tag_positions[name]]
        have = carried.get(kind, [])
        if any(len(p) != 3 for p in want):
            raise BuildRefused(
                "a %s position is three floats in the vehicle's own space, "
                "and the spec holds %s" % (name, want))
        if not have:
            raise BuildRefused(
                "the spec places %d %s anchor(s) and the donor declares none. "
                "This writer moves the tag points a donor carries; it does "
                "not create them, because a new record needs space inside the "
                "carried tail and `model.vehicletags` is what decides that"
                % (len(want), name))
        if len(want) != len(have):
            raise BuildRefused(
                "the spec places %d %s anchor(s) and the donor carries %d; "
                "changing a count would move the array"
                % (len(want), name, len(have)))
        if not ptrs[kind] or counts[kind] != len(have):
            raise BuildRefused(
                "the emitted %s array reads pointer 0x%06x count %d against "
                "the donor's %d records, so the tail was not relocated the "
                "way this placement assumes"
                % (name, ptrs[kind], counts[kind], len(have)))
        for index, (tag, pos) in enumerate(zip(have, want)):
            was = tag.position
            if was[0] and pos[0] and (pos[0] > 0) != (was[0] > 0):
                raise BuildRefused(
                    "%s[%d] is the donor's x %+.4f anchor and the spec puts "
                    "it at %+.4f, across the centre line. The record is "
                    "skinned to bones %s and the two are the car's two sides, "
                    "so this array has to be stated in the donor's own order"
                    % (name, index, was[0], pos[0], tag.bones))
            if bounds is not None:
                lo, hi = bounds
                outside = max(max(lo[i] - pos[i], pos[i] - hi[i])
                              for i in range(3))
                if outside > TAG_PLACEMENT_MARGIN:
                    raise BuildRefused(
                        "%s[%d] at (%.4f, %.4f, %.4f) is %.3f m outside this "
                        "vehicle's own body, and the worst of retail's 1,647 "
                        "tag points is %.4f -- check the coordinate frame"
                        % ((name, index) + pos
                           + (outside, TAG_PLACEMENT_WORST_RETAIL)))
            record = ptrs[kind] + bgvmodel.SIZEOF_TAG * index
            at = record + bgvmodel.TAG_POSITION
            struct.pack_into(e + "3f", out, at, *pos)
            row = {
                "kind": name, "index": index,
                "from": [round(c, 5) for c in was],
                "to": [round(c, 5) for c in pos],
                "moved": round(sum((a - b) ** 2 for a, b in zip(was, pos))
                               ** 0.5, 5),
                "carried": "normal, size, cone, colour, bones %s, weights"
                           % (tag.bones,)}
            if max(abs(a - b) for a, b in zip(was, pos)) > TAG_MOVED:
                if not skin:
                    # A spec with no body geometry has nothing to skin to.
                    # `build` refuses such a car before it gets here; a
                    # direct caller keeps the carrier's skin and is told.
                    try:
                        skin.append(_emitted_skin(spec, _body_box(spec)))
                    except BuildRefused:
                        skin.append(None)
                if skin[0] is None:
                    row["skin"] = {"kept": "the carrier's: this spec states "
                                           "no body to skin a moved anchor "
                                           "to"}
                    placed.append(row)
                    continue
                got = skin[0].skin(pos)
                struct.pack_into(e + "2f", out,
                                 record + bgvmodel.TAG_WEIGHTS, *got.weights)
                out[record + bgvmodel.TAG_BONES] = got.bones[0]
                out[record + bgvmodel.TAG_BONES + 1] = got.bones[1]
                row["carried"] = "normal, size, cone, colour"
                row["skin"] = {
                    "was": {"bones": list(tag.bones),
                            "weights": [round(w, 4) for w in tag.weights]},
                    "now": {"bones": list(got.bones),
                            "weights": [round(w, 4) for w in got.weights]},
                    "tied": got.tied,
                    "rule": "the nearest emitted body vertex's two lanes at "
                            "the densest level (retail: 1,637 / 1,633 of "
                            "1,647 tags)"}
            placed.append(row)
    if placed:
        report["tag_positions"] = placed


#: `mBBox`, the vehicle's axis-aligned bounds — **the physics collision box,
#: not a render hint.**
#:
#: Read by `CB4VehiclePhysics::Prepare` at `0x001cf2b0` (`lq $v0,3712($v1)`
#: into the live body at `+0x1D0`, `lq $v0,3728($v1)` into `+0x1E0`,
#: immediately before it copies `mHull` from `+4192`), by the
#: camera-in-vehicle test, by the near-miss detector, by the ambient and
#: front-end shadow bounds, and by `0x00143ce0`, which stores `sup.z - inf.z`
#: and `sup.x - inf.x` as the vehicle's LENGTH and WIDTH. Twenty-three
#: functions touch the pair.
#:
#: **THE RULE, and it is bit-exact.** The box is the axis-aligned bounds of
#: every decoded vertex of **every populated LOD's** body and body-part
#: objects, each body part placed by its own `maBodyPartMatrices[slot]`, with
#: **wheels excluded**. Measured over the 67 retail Generation 2 vehicles:
#: **402 of 402 planes equal at float32, 67 of 67 cars on all six** — not a
#: tolerance, bit equality. Each clause is load-bearing: finest LOD only gives
#: 39 of 67, body objects only 3 of 67, and including the wheels gives 0.
#:
#: **Until now this writer wrote nothing here**, so an authored car inherited
#: the header carrier's box. Over the 4,422 ordered donor pairs that is a
#: median plane error of 0.32 m, p90 2.24 m and worst 3.53 m — a car driving
#: another car's collision volume, a camera that thinks it is inside the
#: bodywork somewhere it is not, and a shadow the wrong size.
OFF_BBOX_SUP = 3712
OFF_BBOX_INF = 3728
#: The two `w` lanes. `sup.w` is the constant `0x001124c0` on 67 of 67 cars --
#: identical across every class, not a payload offset in any of them, so it is
#: a build-time constant and not a pointer to carry. `inf.w` holds a second
#: copy of `sup.z` on 67 of 67.
BBOX_SUP_W = 0x001124C0
BBOX_SUP_W_AT = 3724
BBOX_INF_W_AT = 3740


def _bounding_box(spec):
    """`(sup, inf)` by Burnout 3's own rule. See `OFF_BBOX_SUP`."""
    mats = list(spec.body_part_matrices or ())
    points = []
    for lod in spec.lods:
        for obj in lod.objects:
            if obj.role == "wheel":
                continue
            place = None
            if obj.role == "bodypart" and obj.slot < len(mats):
                place = mats[obj.slot]
            for mesh in obj.meshes:
                if place is None:
                    points.extend(mesh.vertices)
                    continue
                b, t = place[:9], place[9:12]
                for v in mesh.vertices:
                    points.append((b[0] * v[0] + b[3] * v[1] + b[6] * v[2]
                                   + t[0],
                                   b[1] * v[0] + b[4] * v[1] + b[7] * v[2]
                                   + t[1],
                                   b[2] * v[0] + b[5] * v[1] + b[8] * v[2]
                                   + t[2]))
    if not points:
        raise BuildRefused(
            "the vehicle declares no body or body-part geometry, so it has no "
            "bounding box -- and `mBBox` is what the physics collides with")
    return (tuple(max(p[i] for p in points) for i in range(3)),
            tuple(min(p[i] for p in points) for i in range(3)))


def _densest_body(spec):
    """`(points, level)` — the body vertices of the densest body LOD.

    `vehicledeform.box_lod` picks the **densest** body LOD on a decoded file
    and the same reasoning applies here: one box is applied at every level, so
    it comes from the level that represents the body best. Ties go to the
    higher level number, matching `box_lod`.

    Two consumers, and they must agree or the second is measuring a body the
    file does not contain: `_body_box` normalizes every influence word against
    this level, and `vehicletagauthor.BodySkin` skins every derived tag to a
    vertex of it. That the tag rule wants *the densest level* is measured —
    scored at every level over the 67 retail cars, bone 0 lands 1,637 of 1,647
    at L3 against 1,251 / 1,304 / 1,358 at L0 / L1 / L2.
    """
    best, best_n, best_level = None, -1, None
    for lod in spec.lods:
        points = [v for obj in lod.objects if obj.role == "body"
                  for mesh in obj.meshes for v in mesh.vertices]
        if len(points) > best_n or (len(points) == best_n
                                    and lod.level > best_level):
            best, best_n, best_level = points, len(points), lod.level
    if not best:
        raise BuildRefused("the vehicle declares no body geometry, so there "
                           "is no box to derive its deformation zones from")
    return best, best_level


def _body_box(spec):
    """The box the deformation rule normalizes against."""
    return vehicledeform.box_of(_densest_body(spec)[0])


def _emitted_skin(spec, box):
    """`vehicletagauthor.BodySkin` over the densest body level's lanes **as
    this build emits them**.

    Retail's tag rule is *the nearest body vertex's own two lanes* (1,637 /
    1,633 of 1,647 retail tags on the two bones). Until RC24 the skin was
    rebuilt here from `body_influence` alone, which was the emitted lanes
    because the rule was the only writer. With painted and carried body lanes
    (audit F7) the rule is no longer the only writer, so the skin reads the
    lanes through `body_influences`, the function `_mesh_batches` emits with,
    and a tag can never be skinned to a word the file does not carry. On a
    body with nothing painted and nothing carried the vertices, their order
    and their words are RC23's exactly.
    """
    _points, level = _densest_body(spec)
    vertices = []
    for lod in spec.lods:
        if lod.level != level:
            continue
        for obj in lod.objects:
            if obj.role != "body":
                continue
            for mesh in obj.meshes:
                for p, (wa, wb) in zip(mesh.vertices,
                                       body_influences(mesh, box)):
                    vertices.append(vehicletagauthor.BodyVertex(
                        tuple(p), wa, wb))
        break
    return vehicletagauthor.BodySkin(vertices, level)


def _emit_lod(writer, lod, box, e, report, glass_opacity, chains=None,
              part_counts=None, body_tally=None):
    # `glass_opacity` is a `GlassOpacity`, asked per object — see
    # `donor_glass_opacities` for why a scalar was wrong here.
    """One LOD: its record, its object block, then its render chains."""
    parts, wheels = bgvmodel.lod_slot_split(bgvmodel.GEN2)
    record_at = writer.align()
    writer.buf += b"\0" * bgvmodel.LOD_OBJECT_BASE[bgvmodel.GEN2]

    ordered = _slot_order(lod, parts, wheels)
    block_at = len(writer.buf)
    sizes = [bgvmodel.SIZEOF_OBJECT
             + bgvmodel.SIZEOF_MESH * len(o.meshes) for _s, o in ordered]
    writer.buf += b"\0" * sum(sizes)

    slots = [0] * 12
    at = block_at
    placed = []
    for (word, obj), size in zip(ordered, sizes):
        slots[word] = at - record_at
        placed.append((at, obj))
        at += size

    for i, word in enumerate(slots):
        struct.pack_into(e + "I", writer.buf, record_at + 4 * i, word)

    n_v = n_t = 0
    for obj_at, obj in placed:
        glass = _glass_index(obj.meshes)
        struct.pack_into("b", writer.buf, obj_at, len(obj.meshes))
        struct.pack_into("b", writer.buf, obj_at + 1, glass)
        struct.pack_into(e + "I", writer.buf, obj_at + 4,
                         bgvmodel.SIZEOF_OBJECT)
        struct.pack_into(e + "I", writer.buf, obj_at + 8, NORMAL_SHIFT)
        for index, mesh in enumerate(obj.meshes):
            mesh_at = obj_at + bgvmodel.SIZEOF_OBJECT \
                + bgvmodel.SIZEOF_MESH * index
            chain = ((chains or {}).get(obj.slot)
                     if obj.role == "bodypart" else None)
            batches = _mesh_batches(mesh, box, obj.role, chain, part_counts,
                                    body_tally)
            first = writer.put("%s[%d]/mesh%d first" % (obj.role, obj.slot,
                                                        index),
                               carencode.encode_block(batches[:1], True))
            rest = 0
            if len(batches) > 1:
                rest = writer.put(
                    "%s[%d]/mesh%d rest" % (obj.role, obj.slot, index),
                    carencode.encode_block(batches[1:], False))
            struct.pack_into(e + "I", writer.buf, mesh_at, first - mesh_at)
            struct.pack_into(e + "I", writer.buf, mesh_at + 4,
                             (rest - mesh_at) if rest else 0)
            role = getattr(mesh, "role", None)
            if role is not None and role not in ROLES_FOR.get(obj.role, ()):
                raise BuildRefused(
                    "mesh %s declares role %r on a %s object, and Burnout 3's "
                    "own %s objects carry only %s"
                    % (mesh.name, role, obj.role, obj.role,
                       ", ".join(ROLES_FOR.get(obj.role, ()))))
            struct.pack_into(e + "H", writer.buf, mesh_at + 8,
                             _mesh_flags(index, glass, obj.meshes, role,
                                         report.setdefault("synthesised_flags",
                                                           [])))
            opacity = _mesh_opacity(mesh, index, glass,
                                    glass_opacity.for_object(obj.role,
                                                             obj.slot),
                                    glass_opacity.declared)
            alpha = getattr(mesh, "alpha", ALPHA_DRAWN)
            if alpha not in ALPHA_VALUES:
                raise BuildRefused(
                    "mesh %s asks for mu8Alpha %d and Burnout 3's own meshes "
                    "carry only %s" % (mesh.name, alpha, str(ALPHA_VALUES)))
            struct.pack_into("5B", writer.buf, mesh_at + 10,
                             alpha, mesh.texture_index,
                             opacity, opacity, 0)
            n_v += len(mesh.vertices)
            n_t += len(mesh.triangles)
    report["lods"].append({"level": lod.level, "objects": len(placed),
                           "meshes": sum(len(o.meshes) for _a, o in placed),
                           "vertices": n_v, "triangles": n_t,
                           "offset": record_at})
    return record_at


def _slot_order(lod, parts, wheels):
    """`[(slot word, object)]` in the order the corpus tiles them.

    Body, then body parts in slot order, then wheel objects — contiguous, with
    no gap, on 727 of 727 measured LOD blocks, and the address order **is** the
    slot order.
    """
    body = [o for o in lod.objects if o.role == "body"]
    if len(body) != 1:
        raise BuildRefused("a LOD holds exactly one body object and level %d "
                           "declares %d" % (lod.level, len(body)))
    out = [(0, body[0])]
    for k in range(parts):
        found = [o for o in lod.objects
                 if o.role == "bodypart" and o.slot == k]
        if len(found) > 1:
            raise BuildRefused("two objects claim body-part slot %d" % k)
        if found:
            out.append((1 + k, found[0]))
    for k in range(wheels):
        found = [o for o in lod.objects if o.role == "wheel" and o.slot == k]
        if len(found) > 1:
            raise BuildRefused("two objects claim wheel slot %d" % k)
        if found:
            out.append((1 + parts + k, found[0]))
    return out


def _patch_header(out, donor, spec, e, lod_offsets, texture_at, tail_shift,
                  tail_src=None, tag_pointers=None, tag_counts=None,
                  struct_shift=None, report=None):
    """Write every header field an authored vehicle owns.

    **The pointers into the tail belong to whoever supplied the tail.** They
    were read straight out of `out` — the header carrier's own prefix — and
    then shifted, which is correct when one file supplies both and silently
    wrong the moment they differ: the shift is computed against the *tail*
    carrier's offsets and would be applied to the *header* carrier's pointers.
    `tail_src` is that file; with three carriers equal it is the same
    arithmetic and the same bytes as before.
    """
    tail_src = tail_src or donor
    struct.pack_into(e + "I", out, OFF_DATA_SIZE, len(out))
    struct.pack_into("b", out, OFF_NUM_BODY_PARTS, spec.num_body_parts)
    struct.pack_into("b", out, OFF_NUM_WHEELS, spec.num_wheels)
    struct.pack_into("b", out, OFF_MIN_LOD, 0)
    struct.pack_into(e + "I", out, OFF_MAX_LOD,
                     max(l.level for l in spec.lods))

    for i, off in enumerate(lod_offsets):
        struct.pack_into(e + "I", out, bgvmodel.OFF_LOD_TABLE + 4 * i, off)

    # The four object pointers: the texture moves to where it was placed, the
    # two shadows move with the tail, and the fourth is null on every 0x17
    # file measured and is carried.
    # The shadow slots address the TAIL, so they are the tail carrier's own
    # pointers; the texture slot is written outright and the fourth is null on
    # every 0x17 file measured and is the header carrier's.
    pointers = list(donor.object_pointers)
    tail_pointers = list(tail_src.object_pointers)
    pointers[0] = texture_at
    for slot in bgvmodel.SHADOW_SLOTS.get(donor.version, ()):
        if slot < len(pointers) and slot < len(tail_pointers)                 and tail_pointers[slot]:
            pointers[slot] = tail_pointers[slot] + tail_shift
    for i, ptr in enumerate(pointers[:4]):
        struct.pack_into(e + "I", out, bgvmodel.OFF_OBJECT_POINTERS + 4 * i,
                         ptr)

    # The eighteen tag pointers and the counts beside them describe the tail's
    # own arrays, so both come from the tail carrier — **unless the build
    # authored its own table**, in which case they address the bytes the
    # writer just emitted and the carrier's are not in this file at all.
    counts_at = bgvmodel.GEN2_TAG_POINT_COUNTS
    if tag_pointers is not None:
        struct.pack_into(e + "18I", out, bgvmodel.GEN2_TAG_POINTS,
                         *tag_pointers)
        out[counts_at:counts_at + bgvmodel.NUM_TAG_KINDS] = bytes(
            bytearray(tag_counts))
    else:
        tags = list(struct.unpack_from(e + "18I", tail_src.payload,
                                       bgvmodel.GEN2_TAG_POINTS))
        tags = [t + tail_shift if t else 0 for t in tags]
        struct.pack_into(e + "18I", out, bgvmodel.GEN2_TAG_POINTS, *tags)
        out[counts_at:counts_at + bgvmodel.NUM_TAG_KINDS] =             tail_src.payload[counts_at:counts_at + bgvmodel.NUM_TAG_KINDS]

    # **The eighteen tag pointers are not the whole set — there are twenty.**
    # This module's own docstring said "four object pointers and eighteen tag
    # pointers", and the two at `bgvmodel.GEN2_TAIL_STRUCT_POINTERS` were never
    # counted, so they kept the donor's offsets while the blob they address
    # moved. They belong to the same blob and move by the same constant, which
    # is measured rather than assumed: on `MSCL/CAR1` the tags move 0x48b0, and
    # 0x067b90 → 0x06c440 and 0x0697a0 → 0x06e050 are that same 0x48b0.
    #
    # **This is what hung and then crashed every authored car up to TEST-0095.**
    # The engine reads a record count from a byte inside the structure these
    # address. Left pointing at the donor's layout it read a rebuilt file's
    # geometry instead — 95 on one build, 163 on another, against a consumer
    # with room for twelve — and the resulting stack smash presented as a load
    # hang on one build and a jump to 0x3f800000 on the next.
    for at in bgvmodel.GEN2_TAIL_STRUCT_POINTERS:
        ptr = struct.unpack_from(e + "I", tail_src.payload, at)[0]
        if ptr:
            shift = tail_shift if struct_shift is None else struct_shift
            struct.pack_into(e + "I", out, at, ptr + shift)

    # **`mrObjectRadius` is AUTHORED: no derivation reproduces it.** Five
    # closed forms were tested against the declared value at 1 mm over the 67
    # player `.BGV` of `SLUS-21050` — the `mBBox` half-diagonal, `|sup|`, the
    # farthest `mBBox` corner, the greatest **placed** vertex distance and the
    # greatest **unplaced** (lumped) one. **0 of 67 on each of the five.** The
    # field therefore stays `AUTHORED` (unmeasured origin) and this writer
    # derives a floor for it rather than claiming to reproduce it.
    #
    # **CORRECTED 2026-09-03 — the denominator was four cars and the rule is
    # not universal.** Superseded wording, kept whole because somebody will
    # re-run its search:
    #
    #     "The carrier is the closest measured statement available, and
    #      retail's value is **larger** than the derived one on 4 of 4, so
    #      the larger of the two is taken: a radius that is too large culls
    #      late, one that is too small pops the car out of the frame."
    #
    # The four cars it names are true as written — `MSCL/CAR1` declares 2.8802
    # against a derived 2.5319, `CAR2` 2.8402/2.4554, `CAR4` 2.5284/2.2956,
    # `CAR10` 2.8334/2.6158 — and the generalisation from them is false. Its
    # other number does not reproduce either: the half-diagonal of
    # `MSCL/CAR1`'s own declared `mBBox` is **2.7089**, not the 2.688 cited.
    #
    # **Measured over all 67 player `.BGV` on every one of the six retail PS2
    # discs — `SLUS-21050`, `SLPM-65719`, `SLAJ-25053`, `SLKA-25206`,
    # `SLES-52584` and `SLES-52585`, so 390 of 402 file instances — retail's
    # declared radius is at least its own car's greatest placed vertex
    # distance on 65 of 67, not 67 of 67.** Six discs are **two** witnesses
    # and the count says so: by MD5 over the 67 player cars the four
    # NTSC-U-family discs are byte-identical to each other, the PAL pair is
    # byte-identical to each other, and PAL differs from NTSC-U on 67 of 67 —
    # two distinct exports, 134 distinct files, and the same two cars break
    # the rule in both. `HSPC/CAR24` and `HSPC/CAR25` both declare
    # **2.211516** while their own placed rear wing reaches **2.576435** —
    # short by 0.3649 m, **14.16%**. Retail's number there clears the body
    # (2.0603) and bounds neither that part nor even the placed wheels
    # (2.2344). **Retail is not a safe upper bound and must not be described
    # as one.**
    #
    # The larger of the two is still taken, but the reason is the
    # construction and not the 4-of-4: `max()` is `>=` the derived value by
    # definition, so it can only ever cull LATE. A clone of `CAR24` ships
    # `max(2.576435, 2.211516)` = 2.576435 — 0.3649 m larger than retail, and
    # it cannot pop out of frame. Over all 67 self-donor clones of the NTSC-U
    # build the rule ships larger than retail on 2, equal on 65 and smaller
    # on **0**. A car genuinely bigger than its carrier still gets its own
    # number, because that one is the larger. **Nothing here says the max is
    # what Criterion would have authored** — it is a floor that is safe in the
    # direction that matters, and the field's origin remains unmeasured.
    #
    # That argument holds only while `_object_radius` really is an upper bound
    # on the car's own geometry, and until 2026-09-03 it was not — it read one
    # LOD, and a coarser level reaches further on 28 of 67. See its docstring;
    # the fix is there rather than here because the defect is in the
    # derivation, not in the choice between the two numbers.
    struct.pack_into(e + "f", out, OFF_OBJECT_RADIUS,
                     max(_object_radius(spec),
                         float(getattr(donor, "object_radius", 0.0) or 0.0)))
    struct.pack_into(e + "f", out, OFF_WHEEL_RADIUS, _wheel_radius(spec))
    # **Six slots, not four.** `RenderVehicle`'s wheel loop runs to
    # `mn8NumWheels - 1`, which is 5 on the three six-wheeled retail cars, and
    # `marWheelScales` therefore spans +28..+51. Measured over all 67 retail
    # Generation 2 vehicles reading six floats at +28: the count of non-zero
    # entries equals `mn8NumWheels` on **67 of 67** — 64 four-wheelers give
    # `1,1,1,1,0,0` and `HEVY/CAR7`, `CAR8` and `CAR10` give six. Writing four
    # left a six-wheeler's rear pair as whatever the header carrier had.
    scales = list(spec.wheel_scales) + [0.0] * bgvmodel.NUM_WHEEL_SCALES
    struct.pack_into(e + "%df" % bgvmodel.NUM_WHEEL_SCALES, out,
                     OFF_WHEEL_SCALES, *scales[:bgvmodel.NUM_WHEEL_SCALES])

    # **The physics collision box.** See `OFF_BBOX_SUP` for the rule and for
    # what reads it. This is generated rather than carried because it is
    # bit-exact on 67 of 67 retail cars and because carrying it hands an
    # authored car another car's collision volume.
    sup, inf = _bounding_box(spec)
    struct.pack_into(e + "3f", out, OFF_BBOX_SUP, *sup)
    struct.pack_into(e + "3f", out, OFF_BBOX_INF, *inf)
    struct.pack_into(e + "I", out, BBOX_SUP_W_AT, BBOX_SUP_W)
    struct.pack_into(e + "f", out, BBOX_INF_W_AT, sup[2])
    if report is not None:
        report.setdefault("authored", []).append(
            {"region": "bounding box", "domain": "bounding_boxes",
             "sup": [round(v, 5) for v in sup],
             "inf": [round(v, 5) for v in inf],
             "from": "generated -- the axis-aligned bounds of this car's own "
                     "body and body-part geometry over every level, parts "
                     "placed by their own matrices, wheels excluded. This is "
                     "the box the physics collides with, and it used to be "
                     "the header carrier's."})
    # **`marBodyPartRadii` is a field the target family does not author, so it
    # is carried rather than computed** — `bgvmodel.BODY_PART_RADII_AUTHORED`
    # states the rule and this writer used to ignore it. Measured over the 67
    # retail Generation 2 vehicles of the NTSC-U build: **64 ship the array
    # exactly zero** and the other three — `HEVY/CAR7`, `HEVY/CAR8`,
    # `HEVY/CAR10` — ship a flat `1.0, 1.0` on the first two slots. Not one
    # carries a radius that varies with its own geometry, which is what
    # `_body_part_radii` produces. Writing six real numbers into a slot the
    # family has only ever seen as zero is the same mistake as writing the
    # source's rig; what the target does not author, the target keeps.
    #
    # CORRECTED 2026-08-31: the array is at **+52 with six slots**, not +44
    # with eight. `marWheelScales` occupies +28..+51 (six floats, above), so
    # the radii run +52..+75 and end exactly where `mapLODData` begins at +76.
    # Reading six floats at +52 over all 67 retail vehicles gives **zero on
    # 67 of 67**, and the "flat 1.0, 1.0 on HEVY/CAR7, CAR8 and CAR10"
    # recorded above was `marWheelScales[4]` and `[5]` read through the old
    # offset — those three cars are exactly the six-wheelers. The conclusion
    # the anomaly supported was right and its evidence was an off-by-eight.
    if bgvmodel.BODY_PART_RADII_AUTHORED.get(donor.family):
        struct.pack_into(e + "%df" % bgvmodel.NUM_BODY_PART_RADII, out,
                         OFF_BODY_PART_RADII,
                         *_body_part_radii(spec)[
                             :bgvmodel.NUM_BODY_PART_RADII])

    # **Every array below is fixed at the family's slot count, and
    # `struct.pack_into` bounds only against the whole header.** So an
    # over-long spec used to write straight through the next field and raise
    # nothing: `maBodyPartMatrices[6]` lands on the bounding box at +3712,
    # `mau8HingeAxes[6]` on `maau8BodyPartBoneIndices[0][0]`, and
    # `marHingeMaxAngles[6]` on `maarBodyPartBoneWeights[0][0]` — a weight
    # this module measures as always in [0, 1], overwritten with an angle in
    # degrees. `tools.carauthor` refuses this earlier and in a modeler's
    # words; the writer refuses it too, because a hand-written spec reaches
    # `build()` without passing through that function.
    _refuse_overrun("wheel_matrices", spec.wheel_matrices,
                    bgvmodel.NUM_WHEEL_MATRIX_SLOTS, "maWheelMatrices")
    parts = bgvmodel.lod_slot_split(bgvmodel.GEN2)[0]
    _refuse_overrun("body_part_matrices", spec.body_part_matrices, parts,
                    "maBodyPartMatrices, and the vehicle's bounding box "
                    "follows it")
    _refuse_overrun("body_part_types", spec.body_part_types, parts,
                    "maeBodyPartType")
    _refuse_overrun("hinge_axes", spec.hinge_axes, parts,
                    "mau8HingeAxes, and maau8BodyPartBoneIndices follows it")
    _refuse_overrun("hinge_max_angles", spec.hinge_max_angles, parts,
                    "marHingeMaxAngles, and maarBodyPartBoneWeights follows "
                    "it")

    for k, mat in enumerate(spec.wheel_matrices):
        _put_matrix(out, e, bgvmodel._HEADER_GEN2["maWheelMatrices"]
                    + bgvmodel.SIZEOF_MATRIX * k, mat)
    for k, mat in enumerate(spec.body_part_matrices):
        _put_matrix(out, e, bgvmodel._HEADER_GEN2["maBodyPartMatrices"]
                    + bgvmodel.SIZEOF_MATRIX * k, mat)

    # **`maeBodyPartType` is `int32[6]`, not a byte array.** The name reads
    # like a small enum and `bgvmodel` unpacks it `"%di"`; writing bytes left
    # the first two slots reading 50462976 and 1284, which is four bytes of
    # this array seen as one.
    struct.pack_into(e + "%di" % len(spec.body_part_types), out,
                     bgvmodel.GEN2_BODY_PART_TYPE, *spec.body_part_types)
    for k, axis in enumerate(spec.hinge_axes):
        struct.pack_into("B", out, bgvmodel.GEN2_HINGE_AXES + k, axis)
    struct.pack_into(e + "%df" % len(spec.hinge_max_angles), out,
                     bgvmodel.GEN2_HINGE_MAX_ANGLES, *spec.hinge_max_angles)


def _refuse_overrun(field, values, capacity, what):
    """Refuse a spec array longer than the header slot it is written into."""
    if values is not None and len(values) > capacity:
        raise BuildRefused(
            "%s states %d entries and the header has %d slots for it. Writing "
            "the extra one would overwrite %s, so this is refused before any "
            "byte is placed."
            % (field, len(values), capacity, what))


def _put_matrix(out, e, at, matrix):
    """One `RwMatrixTag`. The four padding words are left as the donor's."""
    if matrix is None:
        struct.pack_into(e + "12f", out, at, *([0.0] * 12))
        return
    r = matrix[0:3]
    u = matrix[3:6]
    a = matrix[6:9]
    t = matrix[9:12]
    struct.pack_into(e + "3f", out, at, *r)
    struct.pack_into(e + "3f", out, at + 16, *u)
    struct.pack_into(e + "3f", out, at + 32, *a)
    struct.pack_into(e + "3f", out, at + 48, *t)


def _densest(spec):
    best, best_n = None, -1
    for lod in spec.lods:
        n = sum(len(m.vertices) for o in lod.objects for m in o.meshes)
        if n > best_n:
            best, best_n = lod, n
    return best


def _object_radius(spec):
    """`mrObjectRadius`: the greatest distance from the origin to any vertex.

    **Over every populated level, not the densest one. Corrected 2026-09-03.**
    This read `_densest(spec)` alone, and a coarser level reaches further than
    the densest on **28 of 67** retail vehicles — measured over all 67 player
    `.BGV` of `SLUS-21050`, worst `MSCL/CAR5` and `MSCL/CAR10` at **+0.1010
    m**, and reproduced identically on `SLES-52584` and `SLES-52585`. (A 29th,
    `SPRT/CAR4`, differs by 1.2e-9 m, which is float noise and not a level
    reaching further.) A decimated level is not a subset of the finest one:
    the strip that survives can sit outside the hull the finer strip drew, and
    `HSPC/CAR24` is the case that matters — its rear wing reaches 2.5764 at
    LOD 0 and 2.5584 at LODs 1, 2 and 3.

    So the one-level rule was **not an upper bound on the car's own
    geometry**, which is the only property the caller's `max()` argument rests
    on. `_bounding_box` had already been corrected the same way and for the
    same reason (finest-LOD-only reproduces retail's `mBBox` on 39 of 67, all
    levels on 67 of 67); this is that correction applied to the radius.

    The change can only ever raise the value — it maximises over a superset —
    so it moves in the safe direction by construction. Over the 67 self-donor
    clones of `SLUS-21050` it moves the shipped number on **2**, both by
    +0.017999 m, and those two are exactly `HSPC/CAR24` and `HSPC/CAR25`,
    the only retail cars whose own declared radius does not bound them.

    **The shortcut in here is measured, not assumed.** Body parts are offset
    by their matrix TRANSLATION only and wheels are left at their local
    origin, where the engine applies the full 4x3 and repeats each wheel at
    every `maWheelMatrices` slot. Against `bgvmodel.placements_for` over every
    level, the two agree to a worst signed difference of **0.0** on **67 of
    67** cars on each of the three retail discs — 201 of 201 file instances,
    0 under-estimates and 0 over-estimates. It would only diverge on a car
    whose extremity is a placed wheel or a rotated part, and no retail car is
    one.
    """
    far = 0.0
    for lod in spec.lods:
        for obj in lod.objects:
            offset = (0.0, 0.0, 0.0)
            if obj.role == "bodypart":
                offset = spec.body_part_matrices[obj.slot][9:12]
            for mesh in obj.meshes:
                for v in mesh.vertices:
                    p = [v[i] + offset[i] for i in range(3)]
                    far = max(far, (p[0] ** 2 + p[1] ** 2 + p[2] ** 2) ** 0.5)
    return far


def _wheel_radius(spec):
    """`mrWheelRadius`: the wheel's greatest reach along the vehicle's up axis.

    **CORRECTED 2026-09-03 — the denominator was five cars, and the rule is
    not universal.** Superseded wording, kept whole because its five numbers
    are true as written and somebody will re-run its search:

        "**Measured against Burnout 3's own field, not chosen.** Over the
         first five `MSCL` cars the declared value equals `max(|local y|)`
         over the wheel meshes to four decimals on 5 of 5 — 0.3489 / 0.3502
         / 0.3397 / 0.3495 / 0.3318 — while a bounding sphere reads high
         wherever a tire is not round in section, which on the first car
         authored here was 13%."

    Five cars is not sixty-seven. Re-measured through `bgvmodel.parse` →
    `render_blocks(model, [level])` → `ps2mesh.build_mesh` — the SDK's own
    decode path, no second decoder — over all 67 player `.BGV` of
    `SLUS-21050`, `SLES-52584` and `SLES-52585`, and then re-run by
    `test_carbuild.TheWheelRadiusTests` over every retail Burnout 3 PS2 disc
    held: the declared value equals this derivation to 1e-4 on **62 of 67**
    on each of the six, **372 of 402** file instances, and the exceptions are
    the same five cars every time. Six discs are **two** witnesses and the
    count says so — by MD5 over these 67 files the NTSC-U, NTSC-J, Asia and
    Korea discs are byte-identical to each other, the PAL pair is
    byte-identical to each other, and PAL differs from NTSC-U on 67 of 67, so
    134 distinct files and two independent exports:

        SUPR/CAR7  declares 0.351000, its wheel reaches 0.352638  (+0.467%)
        SUPR/CAR3  declares 0.335119, its wheel reaches 0.334505  (-0.183%)
        SPRT/CAR2  declares 0.325358, its wheel reaches 0.324762  (-0.183%)
        SPRT/CAR7  declares 0.325358, its wheel reaches 0.324762  (-0.183%)
        SUPR/CAR8  declares 0.335119, its wheel reaches 0.334974  (-0.043%)

    The worst miss is 1.64e-3 m, and `SUPR/CAR7` is the only retail car whose
    own densest wheel stands taller than the radius it declares. The five
    `MSCL` cars the superseded wording names are still exact — what was wrong
    with it was the population it generalised from, not its arithmetic.

    **WHICH LOD SELECTION, because that difference is the whole point.** The
    number above is `_densest(spec)` — the single level with the most decoded
    vertices, which is what this function reads and which on 67 of 67 retail
    cars is the *finest* level, 3. Retail's field tracks that level and
    nothing else. Every alternative selection, same instrument, same 67 cars
    of `SLUS-21050`, exact to 1e-4:

        densest level (this function)            62 of 67
        max over every populated level           54 of 67
        level 2 alone                            39 of 67
        level 1 alone                            34 of 67
        level 0 alone (the coarsest)             31 of 67

    So **do not "fix" this the way `_object_radius` was fixed on the same
    day.** That one had to be widened to every level because its caller's
    `max()` argument needs an upper bound on the whole car; this one is a
    wheel *dimension* the runtime uses for placement, and maximising it over
    the ladder makes it agree with retail on eight fewer cars, not more.

    A pass recorded as `GE-006` reported **50 of 67** with a worst miss of
    4.89% (`HSPC/CAR24` derived 0.345088 against a declared 0.362842). That
    is a coarser-level reading: 0.345088 is `HSPC/CAR24`'s wheel at levels 1
    and 2 and 0.362842 is its wheel at level 3, and the other cars it names
    reproduce the same way (`MSCL/CAR1` 0.340292 at levels 0–2, `COMP/CAR5`
    0.318139 at level 2, `CUPE/CAR2` 0.327806 at levels 1–2). None of the
    eight selections tried here returns exactly 50 — a fixed level 2, which
    reproduces all four of those numbers, scores 39 — so that denominator is
    recorded as unreproduced rather than adopted.

    The explanation both passes tested and **refuted** is `marWheelScales`.
    Three of the five above declare `[1,1,1,1,0,0]`, and `SUPR/CAR3` and
    `SUPR/CAR8` declare `[1,1,1.07,1.07,0,0]` — 0.334505 × 1.07 = 0.35792,
    not the declared 0.335119, so the scale does not close the gap; the
    coarse-level pass found all 17 of its misses at `[1,1,1,1,0,0]` with
    three cars declaring *less* than their own geometry. No single scale
    factor explains a residual that changes sign.

    The bounding sphere the superseded wording rejected now has a population
    behind it rather than one car: `max(|v|)` over the same wheel meshes at
    the same level is exact on **0 of 67** and reads high by 5.64% to 18.37%,
    median 9.15%. That is the control which makes `max(|local y|)` a
    measurement rather than an availability.
    """
    lod = _densest(spec)
    far = 0.0
    for obj in lod.objects:
        if obj.role != "wheel":
            continue
        for mesh in obj.meshes:
            for v in mesh.vertices:
                far = max(far, abs(v[1]))
    return far


def _body_part_radii(spec):
    #: Six slots, not eight (A-6): Generation 2 holds six of every per-part
    #: array, and +44..+51 — where slots 6 and 7 would have gone — is
    #: `marWheelScales[4..5]`.
    n = bgvmodel.NUM_BODY_PART_RADII
    lod = _densest(spec)
    radii = [0.0] * n
    for obj in lod.objects:
        if obj.role != "bodypart" or obj.slot >= n:
            continue
        far = 0.0
        for mesh in obj.meshes:
            for v in mesh.vertices:
                far = max(far, (v[0] ** 2 + v[1] ** 2 + v[2] ** 2) ** 0.5)
        radii[obj.slot] = far
    return radii


# ------------------------------------------------------------------ the gate


def _hub_diagnosis(model, centre):
    """A sentence naming WHY a wheel is off its hub, or `""`.

    The offset alone cannot tell a badly modeled wheel from a correctly
    modeled one that was measured against the wrong corner. The emitted
    file's own `maWheelMatrices` can: if the offset is close to the distance
    between two corners, the geometry was re-origined about a corner it is not
    standing at, and the mesh is innocent.
    """
    try:
        places = [tuple(float(v) for v in m[9:12])
                  for m in (model.wheel_matrices or ()) if m]
    except Exception:                                        # noqa: BLE001
        return ""
    if len(places) < 2:
        return ""
    gaps = []
    for i, a in enumerate(places):
        for b in places[i + 1:]:
            gaps.append((((a[0] - b[0]) ** 2 + (a[2] - b[2]) ** 2) ** 0.5,
                         a, b))
    plan = (centre[0] ** 2 + centre[2] ** 2) ** 0.5
    near = [g for g in gaps if abs(g[0] - plan) <= 0.15]
    if not near:
        return ""
    gap = min(near, key=lambda g: abs(g[0] - plan))
    return (". That distance is %.3f m, which is the gap between two of this "
            "car's own wheel corners (%+.3f,%+.3f) and (%+.3f,%+.3f) -- so "
            "the geometry is standing at one corner and was measured against "
            "another. The corners were numbered in the wrong order; the mesh "
            "itself is not the problem"
            % (gap[0], gap[1][0], gap[1][2], gap[2][0], gap[2][2]))


def verify(payload, spec, donor, texture_carrier=None,
           tail_carrier=None):
    """Re-parse an emitted payload and check it against what was asked for.

    **The producer is not consulted.** Everything below is read back out of the
    bytes by the ordinary decoder, so a writer that agrees with itself and not
    with the format fails here. Returns a list of complaints; empty is a pass.

    `texture_carrier` is where an *inherited* glass opacity would come from
    and `tail_carrier` is where the shadow-and-tag blob came from. Both
    default to `donor`, which is what every caller written before
    2026-08-25 means. **A check that assumes one file is a check that
    pins the donor architecture**: the tail-pointer test below compared
    the emitted bytes against the *header* carrier's tail and therefore
    refused every build whose rig and tail came from different cars --
    correctly detecting that the bytes differed, and wrong about which
    file they should have matched. The check itself asks the **spec** first: this used to
    compare against `donor_glass_opacity(donor)` unconditionally, so declaring
    an opacity made the verifier reject the very value it had been asked for
    -- a check that pinned inheritance as a law rather than as a default.
    """
    problems = []
    model = bgvmodel.parse(payload, donor.endian)
    if model.objects_refused:
        return [_F("PAYLOAD_DECODE",
                   "the emitted payload does not decode: %s"
                   % model.objects_refused)]
    built_prefix = _header_prefix_size(model)
    donor_prefix = _header_prefix_size(donor)
    if built_prefix != donor_prefix:
        problems.append(_F("HEADER_SIZE", "header size %d, donor %d"
                        % (built_prefix, donor_prefix)))
    if len(model.populated_lods) != len(spec.lods):
        problems.append(_F("LOD_COUNT", "%d populated LODs, %d authored"
                        % (len(model.populated_lods), len(spec.lods))))
    for lod in spec.lods:
        got = model.lods[lod.level]
        if got is None:
            problems.append(_F("LOD_DECODE", "LOD %d did not decode" % lod.level))
            continue
        objs = [o for o in got.objects() if o is not None]
        if len(objs) != len(lod.objects):
            problems.append(_F("LOD_OBJECTS", "LOD %d decodes %d objects, %d authored"
                            % (lod.level, len(objs), len(lod.objects))))
    walked = dropped = 0
    drops = []
    for _l, _o, _m, _w, _b in bgvmodel.render_blocks(model, dropped=drops):
        walked += 1
    dropped = len(drops)
    if dropped:
        problems.append(_F("RENDER_CHAIN_DEAD", "%d render chain(s) do not walk: %s"
                        % (dropped, drops[:3])))
    expected = sum(sum(1 + (1 if len(_mesh_batches_count(m)) > 1 else 0)
                       for o in lod.objects for m in o.meshes)
                   for lod in spec.lods)
    if walked != expected:
        problems.append(_F("RENDER_CHAIN_COUNT", "%d render chains walk, %d were authored"
                        % (walked, expected)))
    # **The render state, checked against the corpus and not against the
    # producer.** `mu8Alpha` and `mu8SourceOpacity` are different fields on
    # different scales, and writing one into the other drew the first authored
    # car see-through over its whole body while every count stayed right.
    #
    # **Corrected 2026-08-24 and the superseded rule is stated because it was
    # a real measurement.** This demanded `128` on every non-glass mesh, which
    # is what 6,040 of 6,077 Burnout 3 meshes carry — and the 37 that do not
    # are the `TRANSLUCENT_FLAG` meshes, so the check refused a combination
    # retail ships. What is exceptionless is the *pair*: the two bytes are
    # equal on 16,206 of 16,206 non-glass meshes across three titles, and
    # `0x0200` holds if and only if the value is not 128 (149 of 149, both
    # directions). Those are the two things asserted now.
    declared = getattr(spec, "glass_opacity", None)
    # **Per object, because that is where the carrier keeps it.** Comparing
    # every glass mesh against one car-wide value refused 7 of 67 retail
    # vehicles for carrying the two opacities Criterion shipped them with.
    carrier = texture_carrier or donor
    if declared is not None:
        glass = GlassOpacity(int(declared), declared=True)
    else:
        glass = GlassOpacity(donor_glass_opacity(carrier),
                             donor_glass_opacities(carrier))
    for lod in model.populated_lods:
        for obj in (lod.objects() if callable(lod.objects) else lod.objects):
            if obj is None:
                continue
            glass_opacity = glass.for_object(obj.role, obj.slot)
            for mesh in obj.meshes:
                if mesh.source_opacity != mesh.current_opacity:
                    problems.append(_F("OPACITY_PAIR", 
                        "LOD %d %s mesh %d has mu8SourceOpacity %d and "
                        "mu8CurrentOpacity %d; retail writes one value into "
                        "both on 16,206 of 16,206 non-glass meshes"
                        % (lod.level, obj.label, mesh.index,
                           mesh.source_opacity, mesh.current_opacity)))
                    break
                if mesh.flags == GLASS_FLAG:
                    want = glass_opacity
                elif mesh.flags == TRANSLUCENT_FLAG:
                    # Its opacity is the authored quantity; only the fact that
                    # it is *not* opaque is a rule.
                    if mesh.source_opacity == OPAQUE_OPACITY:
                        problems.append(_F("TRANSLUCENT_OPAQUE", 
                            "LOD %d %s mesh %d carries the translucent flag "
                            "0x0200 and opacity %d; every one of 149 such "
                            "meshes in three titles is less than %d"
                            % (lod.level, obj.label, mesh.index,
                               mesh.source_opacity, OPAQUE_OPACITY)))
                        break
                    continue
                else:
                    want = OPAQUE_OPACITY
                    if mesh.source_opacity != OPAQUE_OPACITY:
                        problems.append(_F("OPAQUE_TRANSLUCENT", 
                            "LOD %d %s mesh %d has opacity %d without the "
                            "translucent flag; retail pairs the two on 149 of "
                            "149 meshes and ships no other combination"
                            % (lod.level, obj.label, mesh.index,
                               mesh.source_opacity)))
                        break
                if mesh.source_opacity != want:
                    problems.append(_F("GLASS_OPACITY", 
                        "LOD %d %s mesh %d has opacity %d, expected %d (%s)"
                        % (lod.level, obj.label, mesh.index,
                           mesh.source_opacity, want,
                           ("the declared glass opacity" if declared
                            is not None else "the texture carrier's glass")
                           if mesh.flags == GLASS_FLAG
                           else "opaque")))
                    break
    # `mu8Alpha`, on the same terms. The only two values Burnout 3 authors
    # are 100 and the blur disc's 68, and the blur disc belongs to the speed
    # variants — a standing wheel that carries one would smear at rest.
    for lod in model.populated_lods:
        for obj in (lod.objects() if callable(lod.objects) else lod.objects):
            if obj is None:
                continue
            for mesh in obj.meshes:
                if mesh.alpha not in ALPHA_VALUES:
                    problems.append(_F("ALPHA", 
                        "LOD %d %s mesh %d has mu8Alpha %d, and the corpus "
                        "carries only %s" % (lod.level, obj.label, mesh.index,
                                             mesh.alpha, str(ALPHA_VALUES))))
                    break
                if mesh.alpha == BLUR_ALPHA and obj.role != "wheel":
                    problems.append(_F("BLUR_DISC", 
                        "LOD %d %s mesh %d is a motion-blur disc and only a "
                        "wheel carries one -- 3,784 of 3,784 in the corpus"
                        % (lod.level, obj.label, mesh.index)))
                    break
    # **A wheel is authored about its hub.** Read back out of the emitted
    # payload, because this is exactly the class of defect a producer-side
    # check cannot see: the wheel it wrote is the wheel it meant to write, and
    # it is still in the wrong place.
    for lod in model.populated_lods:
        for slot, obj in enumerate(lod.wheels):
            if obj is None:
                continue
            points = _object_points(model, obj)
            if not points:
                continue
            centre = [(min(p[i] for p in points) + max(p[i] for p in points))
                      / 2.0 for i in range(3)]
            off = max(abs(c) for c in centre)
            if off > WHEEL_HUB_TOLERANCE:
                # **Name the mismatch, do not blame the mesh.** This check
                # holds BOTH numbers — where the geometry stands and where
                # the corner matrices put the corners — and for a long time
                # it reported only the first, so a modder whose wheel mesh was
                # retail's own untouched was told their mesh was 1.6 m out of
                # place. When the offset is close to a whole track width, the
                # corners were numbered mirrored and the wheel was re-origined
                # about the opposite one; say so, because the remedy is
                # completely different from moving a mesh.
                problems.append(_F("WHEEL_HUB",
                    "LOD %d wheel slot %d sits %.3f m from its own hub "
                    "(%+.3f, %+.3f, %+.3f) and the worst of 6,432 retail "
                    "wheel objects is %.3f m -- the corner matrix would add "
                    "this to the placement%s"
                    % (lod.level, slot, off, centre[0], centre[1], centre[2],
                       0.133, _hub_diagnosis(model, centre))))
                break
    if not bgvmodel.BODY_PART_RADII_AUTHORED.get(donor.family) \
            and model.body_part_radii != donor.body_part_radii:
        problems.append(_F("BODY_PART_RADII", 
            "marBodyPartRadii reads %s and the donor's is %s -- %s does not "
            "author this field, so it must be carried"
            % (["%.3f" % v for v in model.body_part_radii],
               ["%.3f" % v for v in donor.body_part_radii], donor.family)))
    # **A carried pointer must still reach the bytes it reached.** Stated in
    # that general form on purpose: it needs no theory about what the structure
    # means, only that moving a blob may not change what a pointer into it
    # addresses — so it catches the next missed relocation as well as this one.
    #
    # It is checked twice over, because each half fails differently. The bytes
    # test catches a pointer left behind; the count test catches a pointer that
    # lands on plausible-looking data anyway, which is exactly what happened:
    # the stale offset addressed geometry whose byte at +0x40 read 95 against a
    # consumer with room for twelve, and nothing else in the file looked wrong.
    tail_src = tail_carrier or donor
    for at in bgvmodel.GEN2_TAIL_STRUCT_POINTERS:
        was = struct.unpack_from(tail_src.endian + "I",
                                 tail_src.payload, at)[0]
        now = struct.unpack_from(donor.endian + "I", payload, at)[0]
        if not was:
            continue
        if not now or now + bgvmodel.GEN2_TAIL_STRUCT_COUNT >= len(payload):
            problems.append(_F("TAIL_POINTER_INVALID", 
                "the tail structure pointer at +%d reads 0x%06x, which is not "
                "an offset in a %d-byte payload" % (at, now, len(payload))))
            continue
        span = bgvmodel.GEN2_TAIL_STRUCT_COUNT + 1
        if payload[now:now + span] != tail_src.payload[was:was + span]:
            problems.append(_F("TAIL_POINTER_STALE", 
                "the tail structure pointer at +%d moved 0x%06x -> 0x%06x "
                "and no longer addresses the tail carrier's bytes -- it "
                "was carried, not relocated" % (at, was, now)))
            continue
        count = payload[now + bgvmodel.GEN2_TAIL_STRUCT_COUNT]
        if count > bgvmodel.GEN2_TAIL_STRUCT_CAPACITY:
            problems.append(_F("TAIL_RECORD_OVERFLOW", 
                "the tail structure at +%d (0x%06x) declares %d records and "
                "its consumer builds them into a stack array of %d"
                % (at, now, count, bgvmodel.GEN2_TAIL_STRUCT_CAPACITY)))
    if bgv.vehicle_texture(model) is None:
        problems.append(_F("TEXTURE_DECODE", "the emitted payload's texture does not decode"))
    # **Against the carrier, never against zero.** This asked whether the
    # emitted payload declares any shadow objects at all, and **two of the 67
    # retail SLUS-21050 cars declare none** — `COMPCAR5` and `CUPECAR1` --
    # so the check refused a shape Criterion ships and the game runs. It
    # refused the first from-scratch car built here, whose tail carrier was
    # `CUPECAR1`. What is worth protecting is not a count but a loss: if the
    # carrier had them and the emitted payload does not, the tail was not
    # relocated properly.
    emitted_shadows = len(bgvmodel.shadow_objects(model))
    carried_shadows = len(bgvmodel.shadow_objects(tail_src))
    if carried_shadows and not emitted_shadows:
        problems.append(_F("SHADOW_LOST", 
            "the tail carrier declares %d shadow object(s) and the emitted "
            "payload declares none, so they were lost rather than carried"
            % carried_shadows))
    authored = getattr(spec, "tags", None)
    if authored is None:
        if len(bgvmodel.tag_points(model)) != len(bgvmodel.tag_points(tail_src)):
            problems.append(_F("TAG_COUNT", "tag points: %d emitted, %d in the donor"
                            % (len(bgvmodel.tag_points(model)),
                               len(bgvmodel.tag_points(tail_src)))))
        problems += _verify_tags(model, spec, tail_src)
    else:
        problems += _verify_authored_tags(model, spec)
    return problems


def _verify_authored_tags(model, spec):
    """Read the authored table back out of the emitted payload.

    **The whole table, not the placed part of it.** An authored build has no
    carrier bytes to fall back on, so a pointer written one array short does
    not leave a stale-but-plausible record behind — it leaves whatever the
    next kind's bytes happen to be, decoded as a tag. That reads as a position
    somewhere inside the car and would pass a bounds check, which is why this
    compares field for field rather than counting.
    """
    problems = []
    emitted = collections.defaultdict(list)
    for tag in bgvmodel.tag_points(model):
        emitted[tag.kind_name].append(tag)
    wanted = {k: v for k, v in (spec.tags or {}).items() if v}
    extra = sorted(set(emitted) - set(wanted))
    if extra:
        problems.append(_F("TAG_UNAUTHORED", "the payload declares %s and the spec authored no "
                        "such kind" % ", ".join(extra)))
    for name in sorted(wanted):
        got = emitted.get(name, [])
        want = wanted[name]
        if len(got) != len(want):
            problems.append("%s: %d anchor(s) emitted, %d authored"
                            % (name, len(got), len(want)))
            continue
        for i, (tag, row) in enumerate(zip(got, want)):
            pos = row["position"] if isinstance(row, dict) else row
            pos = tuple(float(c) for c in pos)
            if max(abs(a - b) for a, b in zip(tag.position, pos)) > 1e-4:
                problems.append(
                    "%s[%d] reads back (%.4f, %.4f, %.4f) and was authored "
                    "at (%.4f, %.4f, %.4f)"
                    % ((name, i) + tuple(tag.position) + pos))
    return problems


def _verify_tags(model, spec, tail_src):
    """Read every anchor back: the placed ones moved, the rest did not.

    **Both halves matter and they fail differently.** A placement written at
    the donor's offset instead of the emitted one leaves the first half
    silently unchanged; a placement written at the right offset but with the
    wrong stride clobbers the *next* kind, which only the second half sees.
    The tag arrays sit end to end in one carried blob, so the neighbor of a
    misplaced write is always another kind's records.
    """
    problems = []
    emitted = collections.defaultdict(list)
    for tag in bgvmodel.tag_points(model):
        emitted[tag.kind_name].append(tag)
    carried = collections.defaultdict(list)
    # **The tail carrier, not `donor`.** A tag that the spec did not
    # place keeps the value of whichever file supplied the tag arrays,
    # and comparing it against the header carrier's refused every build
    # whose rig and tail came from different cars — correctly seeing
    # that the bytes differed and wrong about which file they should
    # have matched. Third instance in this module of a check written
    # against *the donor* pinning the donor architecture; the other two
    # were the glass opacity and the tail-structure pointer.
    for tag in bgvmodel.tag_points(tail_src):
        carried[tag.kind_name].append(tag)

    wanted = getattr(spec, "tag_positions", None) or {}
    for name in sorted(wanted):
        got, want = emitted.get(name, []), wanted[name]
        if len(got) != len(want):
            problems.append("%s: %d anchor(s) emitted, %d placed"
                            % (name, len(got), len(want)))
            continue
        for index, (tag, pos) in enumerate(zip(got, want)):
            pos = tuple(float(c) for c in pos)
            if max(abs(a - b) for a, b in zip(tag.position, pos)) > 1e-4:
                problems.append(
                    "%s[%d] reads (%.4f, %.4f, %.4f) and was placed at "
                    "(%.4f, %.4f, %.4f)" % ((name, index) + tag.position
                                            + pos))
    for name in sorted(emitted):
        if name in wanted:
            continue
        was, now = carried.get(name, []), emitted[name]
        if len(was) != len(now):
            continue                    # the count check above owns this
        for index, (a, b) in enumerate(zip(now, was)):
            if max(abs(p - q) for p, q in zip(a.position, b.position)) > 1e-6:
                problems.append(
                    "%s[%d] was not placed and moved from (%.4f, %.4f, %.4f) "
                    "to (%.4f, %.4f, %.4f)"
                    % ((name, index) + b.position + a.position))
    return problems


def _object_points(model, obj):
    """Every decoded vertex of one object, in the object's own space.

    Walks the emitted DMA chains rather than the caller's triangle lists, so
    what this measures is what the console would draw.
    """
    points = []
    for mesh in obj.meshes:
        for off in (mesh.render_first, mesh.render_rest):
            if not off or off >= len(model.payload):
                continue
            span = min(bgvmodel.MAX_RENDER_SPAN, len(model.payload) - off)
            try:
                block = ps2dma.walk(model.payload, off, span, path="carbuild")
                if not block.terminated:
                    continue
                geo = ps2mesh.build_mesh(model.payload, block, model.endian,
                                         name="hub")
            except (OutOfBounds, BinaryError):
                continue
            points += [tuple(v) for v in geo.vertices]
    return points


def _mesh_batches_count(mesh):
    """How many batches a mesh's strip needs, without encoding it."""
    indices, _adc = carencode.strip_and_check(mesh.triangles)
    return carencode.split(len(indices))
