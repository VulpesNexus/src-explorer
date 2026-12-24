r"""
srcsdk.model.vehicletagauthor — authoring `mpaTagPoints` from nothing.

**What this is for.** A `CB4VehicleTag` is where a headlight glows, where an
exhaust flame comes out, where steam escapes a cracked radiator and where the
game believes each axle center is. Until 2026-08-25 this project could *move*
the anchors a carrier already had and nothing else: a car with no exhaust, or
two, or a police lightbar, could not be built, and `model.carbuild._place_tags`
refused every such case by name.

The refusal was honest and it was about layout, not semantics — the arrays
live in the payload tail, which the writer carried as one blob and re-pointed,
so a nineteenth record had nowhere to go. This module supplies the missing
half: it **encodes the whole eighteen-slot table from a specification**, and
`carbuild` carries only the shadow half of the tail and emits this after it.

The layout this depends on, measured on the 67 retail Burnout 3 PS2 vehicles
-----------------------------------------------------------------------------
* The tag arrays are **contiguous with no gap on 67 of 67** and laid out **in
  kind order on 67 of 67**. So the region is one block and its internal order
  is not a free choice: it is what retail does, and a reader that assumed it
  would not be wrong about any shipped car.
* The block begins at or after the end of every shadow structure on **66 of
  67** — the exception is one car whose shadow mesh carries an out-of-range
  `mpRenderDataRest`, which is a decode question and not a layout one. So the
  tail splits cleanly into *shadow, then tags*, and only the second half has
  to be authored.
* `mpaTagPoints[k]` is an offset **from the start of the payload**, which is
  the reading that puts every one of 5,810 populated Generation 3 slots inside
  its own car's `mBBox` against 981 and 803 for the two record-relative
  readings (`codecs.bgvmodel.TAG_POINTER_BASE`).

What a record holds, and where each field comes from
-----------------------------------------------------------------------------
`CB4VehicleTag` is 48 bytes and both Generation 3 witnesses declare it member
for member (`codecs.bgvmodel.TAG_POSITION` and its neighbors). Per field, over
the **1,647 tag points** on the 67 retail Burnout 3 PS2 cars:

    mPosAndSize.xyz       AUTHORED    -- the whole point of the record
    mPosAndSize.w         CONSTANT    1.0 on 1,647 of 1,647
    mNormalAndConeAngle   AUTHORED    with a measured per-kind default
    mNormalAndConeAngle.w CONSTANT    1.0 on 1,647 of 1,647
    mColour               CONSTANT    (128,128,128,128) on 1,647 of 1,647
    marWeights[0]         DERIVED     the nearest body vertex's lane A weight
    marWeights[1]         DERIVED     the same vertex's lane B weight
    mau8BoneIndices[0]    DERIVED     the nearest body vertex's lane A zone
    mau8BoneIndices[1]    DERIVED     the same vertex's lane B zone

**`mColour` is a constant and not a color.** Every tag on every retail
Burnout 3 car carries `(128, 128, 128, 128)`, including the ones under a red
brake lamp and a white reverse lamp, so the lamp's color is not here. It is
`RwRGBA` in the type and it is 128-gray in the data, which is unity on this
hardware: whatever samples it multiplies by one. Nothing to author.

A tag is skinned to the nearest body vertex — Generation 2 only
-----------------------------------------------------------------------------
**All four skin fields come from one place: the body vertex nearest the tag,
at the densest emitted level.** The tag inherits that vertex's two influence
words whole — `zone_of(word_a)`, `zone_of(word_b)` are the two bones, and the
two weight bytes are the two weights. This is a measurement, taken over the
same 1,647 retail tag points, with `bgvmodel.tag_points` for the truth and
`vehicledeform.sites` at `body_box`'s own level for the candidate:

| field | rule | SLUS-21050 | SLES-52584 | rotated-position control |
|---|---|--:|--:|--:|
| `mau8BoneIndices[0]` | zone of the vertex's word A | **1,637 / 1,647** | 1,639 | 183 / 1,647 |
| `mau8BoneIndices[1]` | zone of the vertex's word B | **1,633 / 1,647** | 1,635 | 266 / 1,647 |
| `marWeights[0]` | `floor(w*256) & 0xFC` == word A's weight byte | **1,628 / 1,647** | 1,628 | — |
| `marWeights[1]` | the same on word B | **1,631 / 1,647** | 1,632 | — |

Per kind, and this is where the rule it replaced fell apart — the second
column is the superseded `partition` rule, the third this one, both for
`mau8BoneIndices[0]` on SLUS-21050:

    GlassPoints    329   53.8% -> 99.4%    ReverseLights  114   95.6% -> 100.0%
    FrontLights    187   97.3% -> 100.0%   SteamPoints     81   67.9% ->  98.8%
    ExhaustPoints  179   73.7% -> 100.0%   FirePoints      67   52.2% -> 100.0%
    BrakeLights    143   94.4% -> 100.0%   FrontAxleCentre 66   37.9% ->  98.5%
    LeftIndicators 133   99.2% -> 100.0%   RearAxleCentre  66   33.3% ->  90.9%
    RightIndicators 133  97.7% -> 100.0%   RunningLights   27   92.6% -> 100.0%
    RearLights     122   97.5% -> 100.0%

**Per car, nothing paid for the aggregate gain.** A pooled figure and a
per-kind table can both hide a rule that gained 359 tags overall and lost a
whole vehicle's worth, which is the shape of MT1's flames firing 24–34 cm
outboard — a value carried onto geometry it was never measured against. So
the same census was taken with the car as the unit, over the same 67 files:
**0 of 67 cars is worse on either lane**, on SLUS-21050 and on SLES-52584,
and 67 of 67 are *strictly* better on both lanes on SLUS-21050 (66 on bone 0
on SLES-52584, where one car ties). 55 of 67 are exact on both lanes; the
worst single cars are MSCL/CAR8 at 19 of 20 on bone 0 and CUPE/CAR3 at 26 of
28 on bone 1, and every one of those residual tags is an exact distance tie.
The rule this replaced has no such floor: its worst car is SPRT/CAR5 at 2 of
22 on bone 0 on SLUS-21050 and **0 of 22 on SLES-52584** — one vehicle whose
every tag the shipped rule skinned to the wrong zone. The per-car floor is
asserted by `TheRuleIsNotWorseOnAnySingleCar` in `test_vehicletagauthor`, and
shown to discriminate: a floor the superseded rule also clears cannot fail.

**The level is the densest one and the coarser levels are refuted by a factor
of ten.** Scoring the same rule at every level of every car (bone 0 / bone 1 /
weight 0 of 1,647): L0 1,251 / 617 / 81; L1 1,304 / 693 / 105; L2 1,358 /
739 / 120; **L3 1,637 / 1,633 / 1,628**. `vehicledeform.box_lod` picks level 3
on 67 of 67, so the level the exporter skinned tags against is the one the
normalization box already comes from.

**The residual is ties, not error.** Under a first-wins tie order over
`vehicledeform.sites`' own file order, 14 of 1,647 tags miss on one bone or
the other; on **14 of 14** the equally-nearest set — 2 to 8 vertices mirrored
across `x = 0`, the tag at `x = -0.0` — contains a vertex carrying the truth
in *both* lanes. So 1,647 of 1,647 are explained by "the nearest body vertex
at the densest level, with ties broken by an order the file does not
preserve". `BodySkin.skin` reports the tie count so a build can say where its
own order made the choice.

**The weight byte is a truncation of the float the tag keeps.** The tag's
`marWeights[0]` (e.g. 0.8079) and the vertex's weight byte (204) are related
by `byte = floor(w * 256) & 0xFC` on 1,628 of 1,647. The vertex stores the
exporter's float quantized to `vehicledeform.WEIGHT_STEP`; the tag keeps it
unquantized. A writer has only the byte, so it emits `byte / 256.0`, which
re-quantizes to the same byte and is the closest value it can honestly state.

**Generation 3 does not use this vocabulary at all.** Its tags name bone
indices 10, 13 and 14, which Burnout 3's eight-zone rig has no room for. The
scope is stated in the code: `derive_skin` raises for anything that is not
Generation 2.

> *Superseded 2026-09-03, and this is the correction.* Until this date the
> module stated **`mau8BoneIndices[0]` is `vehicledeform.partition` of the
> tag's own position** and called the agreement "a measurement rather than an
> analogy": **77.6%** (1,278 of 1,647) against a 16.8% shuffled control and
> 12.5% uniform chance, with `carbuild._nearest_other_zone` for the second
> bone at **32.5%** (535 of 1,647) and both weights the constant `(1.0, 0.0)`,
> which no retail tag carries (0 of 1,647 — retail's `marWeights[0]` runs
> 0.406..1.000). Both figures re-measured 2026-09-03 and both reproduce
> exactly. The partition rule was never wrong about the lamps and that is
> precisely how it survived: it scored 92–99% on the seven lamp kinds, which
> are 859 of the 1,647, and 33–68% on the glass, fire, steam, exhaust and axle
> tags, which are the ones that sit off the body's own hull. A self-donor
> clone through it shipped a wrong first bone on **369 of 1,647** tags
> (22.4%), and the bone decides which deformation zone drags the effect after
> a crash. The pooled 77.6% was never scored per kind, and the second bone's
> 32.5% was never asserted by a regression at all — a census that checks only
> the first bone cannot see a bad second one, so `TheRetailTagSkinCensus`
> asserts **both**. Falsification and per-kind tables:
> `Reversing/Documentation/CLAIM_FALSIFICATION_AUDIT.md` section 3.0.

What the caller still states, and what it costs not to
-----------------------------------------------------------------------------
`bones` and `weights` on a row are honored exactly as given and reported as
`AUTHORED`. What changed on 2026-09-03 is what happens when a row states
neither: the answer now needs the **body the writer is emitting**, because the
rule is about that body's own vertices. `authored_tags` therefore takes a
`BodySkin` rather than a box, and **refuses rather than falling back** when it
has none — a 77.6%/32.5% guess written silently into a shipped car is worse
than a refusal that names what to supply.

Stdlib-only.
"""
import collections
import struct

from ..codecs import bgvmodel
from . import vehicledeform

#: `mColour`, on 1,647 of 1,647 retail Burnout 3 tag points. Not a color.
TAG_COLOUR = (128, 128, 128, 128)

#: `mPosAndSize.w` and `mNormalAndConeAngle.w`, both 1.0 on 1,647 of 1,647.
TAG_SIZE = 1.0
TAG_CONE = 1.0

#: The default direction per kind, and how many of that kind carry it. A
#: default is the corpus's modal normal, and the denominator is quoted so a
#: caller can see how strong each one is. Kinds retail never authors have no
#: entry and must be given a normal explicitly.
#:
#:     FrontLights     (0,0,+1)  183/187      RearLights     (0,0,-1)  122/122
#:     BrakeLights     (0,0,-1)  143/143      RunningLights  (0,0,+1)   27/27
#:     ReverseLights   (0,0,-1)  114/114      ExhaustPoints  (0,0,-1)  106/179
#:     SteamPoints     (0,0,+1)   62/81       FirePoints     (0,+1,0)   31/67
#:     FrontAxleCentre (0,0,+1)   66/66       RearAxleCentre (0,0,+1)   66/66
#:
#: **The indicators have no modal normal and deliberately get none**: they
#: split 65 rearward against 61 forward on each side, because a car has
#: indicators at both ends. A default there would be right about half the
#: anchors and wrong about the other half, so this module asks.
KIND_NORMAL = {
    "FrontLights":     (0.0, 0.0, 1.0),
    "RearLights":      (0.0, 0.0, -1.0),
    "BrakeLights":     (0.0, 0.0, -1.0),
    "RunningLights":   (0.0, 0.0, 1.0),
    "ReverseLights":   (0.0, 0.0, -1.0),
    "ExhaustPoints":   (0.0, 0.0, -1.0),
    "SteamPoints":     (0.0, 0.0, 1.0),
    "FirePoints":      (0.0, 1.0, 0.0),
    "FrontAxleCentre": (0.0, 0.0, 1.0),
    "RearAxleCentre":  (0.0, 0.0, 1.0),
}

#: How many of each kind retail ships, as `(cars carrying it, commonest
#: count)`. Used only to report an unusual count, never to refuse one: a car
#: with three exhausts is a design decision and not an error.
KIND_TYPICAL = {
    "FrontLights": (65, 2), "RearLights": (59, 2), "BrakeLights": (67, 2),
    "RunningLights": (14, 2), "ReverseLights": (56, 2),
    "LeftIndicators": (65, 2), "RightIndicators": (65, 2),
    "ExhaustPoints": (65, 2), "GlassPoints": (65, 4), "SteamPoints": (66, 1),
    "FirePoints": (65, 1), "FrontAxleCentre": (66, 1),
    "RearAxleCentre": (66, 1),
}

#: `EB4VehicleTags` values no Burnout 3 PS2 car authors, with what was counted.
#: A writer may still emit them — the format has the slot and the engine reads
#: the array by count — but the build report says the corpus has no example.
#: **What the ENGINE can use, per kind** — recovered from the consumers in
#: `SLUS_210.50`, 2026-08-31, not from what retail happens to ship.
#:
#: The distinction this table exists to draw: a count retail never exceeds may
#: be a styling convention or a hard bound, and only the reader can say which.
#: Fourteen of the eighteen kinds have a reader in the executable; these six
#: are the ones whose reader BOUNDS the count.
#:
#: * `SteamPoints` and `FirePoints` share **one `u8` bitmask** at instance-FX
#:   `+0x1016`. Steam walks it from `0x01`, fire from `0x10`, both `andi
#:   ..., 0x00ff`, and the dispatcher enters the steam pass on `mask & 0x0F`
#:   and the fire pass on `mask & 0xF0`. So steam 5..8 collide with the fire
#:   nibble, steam 9+ can never emit, and fire 5+ can never emit. Nothing
#:   faults — the loop runs and never reaches the emit branch, which is
#:   exactly the shape of defect a count check exists to prevent.
#: * the two axle centers and the two articulation points are read as element
#:   `[0]` and nothing walks them.
#:
#: Every other kind is genuinely free to 255: the seven lamp blocks and the
#: exhaust flame write into a shared per-frame sprite pool and test the cursor
#: against the limit **before every write**, and the glass shatter divides its
#: debris budget by the count. That is not tolerance, it is a design for a
#: variable count — so six headlights are as legitimate as four.
KIND_CAPACITY = {
    "SteamPoints": 4,
    "FirePoints": 4,
    "FrontAxleCentre": 1,
    "RearAxleCentre": 1,
    "FrontArticulationPoint": 1,
    "RearArticulationPoint": 1,
}

#: What the executable half of a `KIND_NO_DIRECT_READER` entry actually
#: searched. Stated once, and quoted wherever this module publishes one of
#: those negatives, because a negative without its search space is a statement
#: about somebody's grep.
#:
#: **This is a direct-displacement instrument and its blind spot is measured,
#: not supposed.** Reproduced 2026-09-03 with `archaeology/ps2dis.py`.
READER_SEARCH = (
    "SEARCH SPACE: a paired count+pointer displacement scan of the whole "
    "PT_LOAD of SLUS_210.50 (0x00100000..0x004E2680, 4,073,088 bytes, "
    "1,018,272 candidate words, 278,402 memory accesses decoded) -- an lbu of "
    "count[k] at 5804+k and an lw of pointer[k] at 5732+4k off the same "
    "non-$sp base within 0x100 bytes. It finds 20 paired sites covering 14 of "
    "the 18 kinds, which is the positive control, and none for this one. "
    "BLIND SPOT: the scan cannot see an indexed read, and this executable "
    "holds two. 0x00220CB0 walks all 18 slots through the single "
    "displacement 5732 under a literal `slti $v0, $a0, 18`. 0x00257080 is "
    "kind-PARAMETERIZED -- `sll $t0,$a2,2 / addu $a3,$a2,$t2 / addu "
    "$a2,$t0,$t2 / lbu $t2,5804($a3) / lw $a2,5732($a2)` -- and its only two "
    "callers, 0x00256F68 and 0x00256FA0, pass 5 and 6, i.e. Left and "
    "RightIndicators. Those two kinds are in the positive list only because a "
    "second, direct read of them also exists at 0x00256A30 and 0x00256B48, so "
    "the false negative is instantiated rather than hypothetical: had the "
    "indicators been served only through that helper, this same scan would "
    "have called them unread. VIRTUALITY IS NOT THE GAP -- a PT_LOAD sweep "
    "sees a virtual function's body whatever calls it, and none of the known "
    "consumers is a vtable entry (0 aligned data words equal to 0x00256690, "
    "0x00257080, 0x0025FE64 or 0x0025FB58). So the claim these entries carry "
    "is NO DIRECT-DISPLACEMENT READER FOUND, and an indexed reader is not "
    "excluded. Only a runtime watchpoint on the relocated array closes it.")

#: **A kind whose reader this instrument cannot find.** Emitted if asked, and
#: reported. *Not* a kind proven unread — see `READER_SEARCH` for the
#: difference and for what the scan is blind to.
#:
#: CORRECTED 2026-09-03, on both of its axes. The superseded text was:
#:
#:     "A kind the engine never reads. **Emitted if asked, and reported.**
#:      Measured two ways and they agree: 0 of the 107 retail Burnout 3 PS2
#:      vehicles author `StrobePoints`, `BluesAndTwos` or `RedsAndTwos`, and a
#:      scan of every load whose displacement lands in the tag pointer and
#:      count blocks finds no consumer for those three -- nor for
#:      `RunningLights`, which **21 cars do author**, 41 records with nothing
#:      to read them."
#:
#: and the `RunningLights` entry read *"21 retail cars author 41 of these and
#: no code in SLUS_210.50 reads the array. It is written and it draws
#: nothing."*
#:
#: **1. A traffic-inclusive count was wearing a player-car noun.** Re-measured
#: with `bgvmodel.parse` + `bgvmodel.tag_points` over `PVEH/`: 107 files
#: found, 107 parsed, 0 failed, `family=gen2` on all 107. `RunningLights` is
#: **27 records on 14 of the 67 player `.BGV`**, plus 14 records on 7 of the
#: 40 traffic `.BTV` — `COMP/CAR11,12,13,19` and `HEVY/CAR12,14,15`, two each
#: — for **41 records on 21 of the 107 vehicles**. Both numbers in "21 retail
#: cars author 41" are right and the noun is wrong: 21 *vehicles*, of which 14
#: are cars. Identical on all six retail PS2 builds (SLUS-21050, SLES-52584,
#: SLES-52585, SLPM-65719, SLAJ-25053, SLKA-25206), 107/107 each — and the two
#: PAL discs are a byte-different export of every player `.BGV`, so they are a
#: second witness rather than a copy. This file already said so twice and
#: disagreed with itself: `KIND_TYPICAL` has `("RunningLights", (14, 2))`, the
#: `KIND_NORMAL` docstring has `27/27`, and `model.vehicletags` has "27 tags
#: on 14 Burnout 3 cars". Those three were right. It is the same defect the
#: `KIND_UNSHIPPED` correction of 2026-08-31 records one dict below — a
#: measurement whose population was not the population it was stated about.
#:
#: **2. The negative was published as proven and the instrument cannot prove
#: it.** The direct-displacement result is real and clean: `count[3]` at
#: displacement 5807 has **0 sites of any opcode anywhere in the segment**,
#: and `pointer[3]` at 5744 has 4, of which three are `($sp)` and the fourth
#: is at 0x004D45C0, past the highest `jal` target (0x0048501C) and therefore
#: in the data tail. But "no site with this displacement" is not "no reader",
#: because an indexed read carries the kind in a register and the displacement
#: of slot 0 — which is exactly how 0x00257080 serves the indicators. So these
#: entries state a **searched-and-not-found**, with the space searched, and
#: not a proven negative. The 0-of-107 authoring halves are unaffected: those
#: are measured zeros with positive controls in the same pass.
#:
#: **3. The unpaired form of this scan is unusable, and that is recorded here
#: so nobody re-runs it and believes it.** Displacement 5816 —
#: `count[BluesAndTwos]` — has 14 non-`$sp` sites, every one a 4-byte `lw`/`sw`
#: in a different, 60-byte-strided structure around 0x0037B768. An unfiltered
#: scan would have handed `BluesAndTwos` a "consumer".
KIND_NO_DIRECT_READER = {
    "RunningLights":
        "27 records on 14 of the 67 retail player cars, and 41 on 21 of the "
        "107 PS2 vehicles once the 40 traffic .BTV are counted -- the seven "
        "extra are traffic and are COMP/CAR11.BTV, COMP/CAR12.BTV, "
        "COMP/CAR13.BTV, COMP/CAR19.BTV, HEVY/CAR12.BTV, HEVY/CAR14.BTV and "
        "HEVY/CAR15.BTV, two records each. No direct-displacement reader in "
        "SLUS_210.50: count[3] at displacement "
        "5807 has 0 sites of any opcode and pointer[3] at 5744 has 4, three "
        "off $sp and one at 0x004D45C0 in the data tail. Whether an indexed "
        "read serves it is UNMEASURED.",
    "StrobePoints":
        "0 records on 107 of 107 retail Burnout 3 PS2 vehicles, and no "
        "direct-displacement reader (count[7] at 5811: 0 sites of any "
        "opcode). 50 tags on 25 of 31 Revenge cars, so it is a Generation 3 "
        "kind.",
    "BluesAndTwos":
        "0 of 107, and no direct-displacement reader -- an emergency "
        "vehicle's beacons, and no shipped car in either family is one. Its "
        "count[12] at displacement 5816 has 14 non-$sp sites and every one "
        "belongs to a different, 60-byte-strided structure around "
        "0x0037B768, which is why the unpaired form of the scan is unusable.",
    "RedsAndTwos":
        "0 of 107, and no direct-displacement reader (count[13] at 5817: 0 "
        "sites of any opcode).",
}

#: Superseded name, kept because the 2026-08-31 closure document and the
#: build-report key both cite it. It is the same dict: what changed on
#: 2026-09-03 is the strength of the claim, from *"the engine never reads
#: this"* to *"no direct-displacement reader found"*.
KIND_INERT = KIND_NO_DIRECT_READER

# ---- the second instrument: the corona chain, on the symbol-bearing builds --
#: **Which kinds the light-corona path is called with**, from `GE-143`
#: (`Reversing/Documentation/CLAIM_FOLLOWUPS.md`, PROVEN for that path and
#: bounded elsewhere), written here because the claim's own `next_action` asks
#: for `EB4VehicleTags` to reach the SDK's tag vocabulary and because a surface
#: that draws all eighteen kinds alike would present them as equally live.
#:
#: The claim, in its own words:
#:
#:     "The Generation 3 vehicle-tag consumption surface is one chain --
#:      `RenderLightCoronas` -> `RenderCoronaType(..., EB4VehicleTags, ...)`
#:      -> `CalculateSkinnedTagPoint` -- and it is called with exactly SIX of
#:      the eighteen kinds: 0 FrontLights, 1 RearLights, 2 BrakeLights,
#:      4 ReverseLights, 5 LeftIndicators, 6 RightIndicators.
#:      **3 eVT_RunningLights is never passed**, on a build with full
#:      symbols."
#:
#: **It is a different instrument on different executables from
#: `READER_SEARCH`, and neither replaces the other.** This one is a
#: signature-typed search over Revenge (`SLUS_212.42`) and Dominator, the two
#: builds whose symbols name `EB4VehicleTags` and `CB4VehicleTag*`;
#: `READER_SEARCH` is a displacement scan of Burnout 3's `SLUS_210.50`. They
#: agree about `RunningLights` from two directions, which is why the row for
#: that kind is the one the debt register keeps open
#: (`REVERSE_ENGINEERING_DEBT.md`, the `[P2]` RunningLights row).
CORONA_KINDS = ("FrontLights", "RearLights", "BrakeLights", "ReverseLights",
                "LeftIndicators", "RightIndicators")

#: What the corona search covered and, as importantly, what it does not show.
#: Quoted from GE-143's `counterexample_search` rather than paraphrased,
#: because the paraphrase everyone reaches for -- *"twelve kinds are
#: unconsumed"* -- is the sentence this paragraph exists to refuse.
CORONA_SEARCH = (
    "SEARCH SPACE: functions in the two symbol-bearing Generation 3 builds "
    "whose signatures carry `EB4VehicleTags` or `CB4VehicleTag*` -- the two "
    "`CB4EffectsManager::RenderCoronaType` overloads and "
    "`CB4EffectsManager::CalculateSkinnedTagPoint`. Every `jal` into them was "
    "recovered and $a2 read at each site: 2, 1, 5, 6, 4 as immediates and 0 "
    "twice as `daddu $a2,$zero,$zero`. WHAT THIS DOES NOT SHOW, in the "
    "claim's words: \"that nothing anywhere reads kind 3. The search is over "
    "functions whose SIGNATURES carry `EB4VehicleTags` or `CB4VehicleTag*`, "
    "so a consumer reading the tag array through an untyped pointer or an "
    "inlined accessor is invisible to it -- and something must be, because "
    "kinds 8-11 (Exhaust, Glass, Steam, Fire) are known to be used and appear "
    "nowhere in this chain either.\" So a kind absent from CORONA_KINDS is a "
    "kind this chain does not pass, and nothing more.")

#: The two words a consumer status may take. A closed vocabulary, so a surface
#: can check one rather than print whatever a producer felt like writing.
READER_FOUND = "reader found"
NO_DIRECT_READER = "no direct reader found"
CONSUMER_STATES = (READER_FOUND, NO_DIRECT_READER)


def tag_consumers():
    """`{kind name: (status, sentence)}` — what is known about who reads it.

    **Two instruments, two executables, and the row names both**, because
    either one alone would mislead a surface that showed it. `READER_SEARCH`
    is the displacement scan of Burnout 3's `SLUS_210.50` and it decides the
    *status*: it finds paired count+pointer sites for fourteen of the eighteen
    kinds, and `KIND_NO_DIRECT_READER` is the other four. `CORONA_KINDS` is
    GE-143's signature-typed search on the two symbol-bearing Generation 3
    builds and it decides the *second clause*, which is the one that separates
    six lamp kinds that are certainly drawn as coronas from twelve that this
    chain does not touch.

    Neither clause is allowed to become *"nothing reads this"*. Four kinds
    have no reader this instrument can find and one of them, `RunningLights`,
    is authored on 14 of the 67 retail Burnout 3 player cars; the debt
    register keeps that row open and `READER_SEARCH` states the blind spot
    that keeps it open. Twelve kinds are off the corona chain and four of
    those twelve -- Exhaust, Glass, Steam and Fire -- are known to be used.
    """
    corona = set(CORONA_KINDS)
    out = {}
    for name in bgvmodel.TAG_KINDS:
        missing = KIND_NO_DIRECT_READER.get(name)
        if missing is None:
            status = READER_FOUND
            said = ("a paired count+pointer read of this slot is in Burnout "
                    "3's SLUS_210.50; the scan finds 20 such sites covering "
                    "14 of the 18 kinds")
        else:
            status = NO_DIRECT_READER
            said = missing
        said += ("; the Generation 3 corona chain %s this kind"
                 % ("consumes" if name in corona else "does not pass"))
        out[name] = (status, said)
    return out

#: **A kind no PLAYER car ships, and why.** Not the same question as *"does
#: anything read it?"* — see `KIND_INERT` for that one.
#:
#: CORRECTED 2026-08-31. The two articulation points were listed here as "0 on
#: Burnout 3", measured over the 67 `PVEH` player cars. Burnout 3 ships 40
#: more vehicles in `TRAF`, in the same format at the same offsets, and
#: **15 of them author an articulation point**: `HEVY/CAR22,23` a rear one
#: (tractor units, z -2.5 and -3.0), `HEVY/CAR24..30` a front one (trailers,
#: z +4.05), `TSPC/CAR1,6` both (trains, z +/-11.8 and +/-15.5). All 15 sit at
#: x = 0 with normal (0, 0, +1), and the consumer at `0x002504A4` reads this
#: vehicle's front hitch against its partner's rear one. They are a **tow
#: hitch**, and they are traffic-role rather than unshipped.
#:
#: The measurement was right and its population was too small, which is the
#: same defect the wheel-corner tolerance had: a bound calibrated on part of
#: the corpus, stated about all of it.
KIND_UNSHIPPED = {
    "StrobePoints": "0 of 107 Burnout 3 vehicles; 50 tags on 25 of 31 retail "
                    "Revenge cars, so it is a Generation 3 kind",
    "BluesAndTwos": "0 in both families -- an emergency vehicle's beacons, "
                    "and no shipped car in either is one",
    "RedsAndTwos": "0 in both families",
}

#: A kind only a TRAFFIC vehicle ships, with what it is for. Authoring one on
#: a player car is not refused — the format holds it and the fixup relocates
#: it — but nothing on a player car will read it, and an unpaired hitch
#: reaches an unguarded dereference at `0x002504C4`.
KIND_TRAFFIC_ONLY = {
    "FrontArticulationPoint": "a trailer's tow hitch: 9 of the 40 retail "
                              "traffic vehicles, 0 of the 67 player cars",
    "RearArticulationPoint": "a tractor unit's tow hitch: 6 of the 40 retail "
                             "traffic vehicles, 0 of the 67 player cars",
}

#: Why a kind has no default direction, in the words a modeler needs. A
#: refusal that explains the *indicators* reason to somebody authoring glass
#: is a wrong explanation, which is worse than none: it sends them to look in
#: the wrong place.
NO_NORMAL_REASON = {
    "LeftIndicators":
        "Retail splits 65 rearward against 61 forward on each indicator "
        "array, because a car has indicators at both ends, so a default "
        "would be wrong about half of them.",
    "RightIndicators":
        "Retail splits 65 rearward against 61 forward on each indicator "
        "array, because a car has indicators at both ends, so a default "
        "would be wrong about half of them.",
    "GlassPoints":
        "Retail's 329 glass anchors point out of whichever pane they sit "
        "on -- the commonest four directions cover 123 of them and no "
        "direction is modal -- so the normal is a property of the window "
        "and not of the kind.",
}

#: What a kind retail never authors is told. There is no measurement to quote
#: because there is nothing to measure.
NO_NORMAL_UNSHIPPED = ("No Burnout 3 PS2 vehicle authors this kind, so the "
                       "corpus has no direction to default to.")

#: The two indicator arrays and the sign of `x` each holds, from
#: `model.vehicletags`: 133 of 133 on both, over the retail roster, with
#: **+x left**.
INDICATOR_SIGN = {"LeftIndicators": 1, "RightIndicators": -1}


class TagRefused(ValueError):
    """A tag table this module will not encode, carrying the reason."""


#: How far, in meters on any axis, a row's `position` may sit from its
#: `skin_position` before the stated bones and weights are treated as
#: another place's and re-derived (RC24, audit F13). The same bound as
#: `carbuild.TAG_MOVED`: JSON round trips of a float32 stay within 1e-7.
SKIN_MOVED = 1e-5


#: One authored `CB4VehicleTag`. `bones` and `weights` are pairs; `bone_source`
#: records where each came from so the build report can say. `tied` and
#: `skin_distance` are the derivation's own evidence — how many equally-near
#: body vertices named a different pair, and how far the chosen one was — and
#: are 0 / None on a row whose caller stated both fields.
AuthoredTag = collections.namedtuple(
    "AuthoredTag", "kind index position normal size cone colour bones "
                   "weights bone_source tied skin_distance")
AuthoredTag.__new__.__defaults__ = (0, None)

#: One body vertex **as the writer emitted it**: its position in the vehicle's
#: own space and the two influence words that ride with it in the `V4-16`
#: array. `carbuild.body_influence` produces the pair; `vehicledeform.sites`
#: reads the same pair back off a decoded file.
BodyVertex = collections.namedtuple("BodyVertex", "position word_a word_b")

#: What `derive_skin` answers. `tied` is how many equally-nearest body vertices
#: carried a *different* `(zone, zone)` pair from the one chosen — 0 where the
#: nearest vertex is unambiguous, non-zero where the file's own vertex order
#: made the decision (retail does the same thing on 14 of its 1,647 tags).
TagSkin = collections.namedtuple("TagSkin",
                                 "bones weights source tied distance")


class BodySkin(object):
    """The emitted body vertices a tag is skinned against.

    **This is the writer's own body, not retail's.** The contract the
    measurement licenses is *"the influence lanes of the nearest body vertex
    at the densest emitted level"* — and for a car this module is building,
    the lanes that exist are the ones `carbuild.body_influence` just derived.
    Reading them back from the same function is what keeps a tag attached to
    the panel it sits on however those lanes were themselves decided; a rule
    that reproduced *retail's* lanes for a body that is not retail's would be
    an analogy again.

    `from_positions` builds one from the vertices at a single level, with the
    same box the emission used. Passing a different box would skin the tag
    against words the file does not contain, so the box is not optional and
    is not defaulted.
    """

    __slots__ = ("vertices", "level")

    def __init__(self, vertices, level=None):
        self.vertices = tuple(vertices)
        self.level = level

    def __len__(self):
        return len(self.vertices)

    @classmethod
    def from_positions(cls, positions, box, level=None):
        """A skin over `positions`, influences derived exactly as emitted."""
        # Deferred: `carbuild` imports this module, not the other way round at
        # import time, so there is no cycle — but the rule lives there and is
        # not duplicated here.
        from . import carbuild
        return cls([BodyVertex(tuple(p), *carbuild.body_influence(p, box))
                    for p in positions], level)

    def skin(self, position):
        """`TagSkin` for a tag at `position`: the nearest vertex's two lanes.

        Ties are **exact** distance equality and are counted rather than
        resolved cleverly: the first vertex in emission order wins, which is
        the only order the file preserves, and `tied` says how many equally
        near vertices would have named something else. Retail's own residual
        is exactly this case — 14 of 1,647 tags sit equidistant from 2 to 8
        vertices mirrored across `x = 0`.
        """
        if not self.vertices:
            raise TagRefused(
                "the body skin holds no vertices, so there is no nearest one "
                "to skin this tag to")
        best = None
        chosen = None
        tied = 0
        for v in self.vertices:
            d2 = ((v.position[0] - position[0]) ** 2
                  + (v.position[1] - position[1]) ** 2
                  + (v.position[2] - position[2]) ** 2)
            if best is None or d2 < best:
                best, chosen, tied = d2, v, 0
            elif d2 == best and (v.word_a, v.word_b) != (chosen.word_a,
                                                        chosen.word_b):
                tied += 1
        bones = (vehicledeform.zone_of(chosen.word_a),
                 vehicledeform.zone_of(chosen.word_b))
        weights = (vehicledeform.weight_of(chosen.word_a) / 256.0,
                   vehicledeform.weight_of(chosen.word_b) / 256.0)
        return TagSkin(bones, weights, "GENERATED", tied, best ** 0.5)


def derive_skin(position, skin, family=bgvmodel.GEN2):
    """`TagSkin` for a tag at `position`, from the body it is being placed on.

    Both bones and both weights come from **one** body vertex: the nearest one
    at the densest emitted level. Against the 1,647 retail tag points that is
    1,637 / 1,647 on bone 0 and 1,633 / 1,647 on bone 1 (SLUS-21050; 1,639 and
    1,635 on SLES-52584), with the residual entirely ties — see the module
    docstring for the per-kind table, the level sensitivity and the rotated
    control, and for the 77.6% / 32.5% partition rule this replaced.

    > *Replaced 2026-09-03.* The signature took a `(centre, half)` box until
    > this date, because the rule was a partition of the tag's own normalized
    > position and needed nothing else. It now needs the body, and the change
    > of parameter is deliberate: a caller that has not got one cannot be
    > silently given the old answer.

    Raises for any family but Generation 2. Generation 3 tags name bone
    indices this rig has no room for; a silent answer would be worse than a
    refusal.
    """
    if family != bgvmodel.GEN2:
        raise TagRefused(
            "the tag skinning rule is measured on Generation 2 and only "
            "there: Generation 3 tags name bone indices 10, 13 and 14, which "
            "an eight-zone rig has no room for, and this vehicle is %s. Its "
            "tags cannot be skinned to an eight-zone body." % (family,))
    if skin is None:
        raise TagRefused(
            "this tag states neither `bones` nor `weights`, and deriving them "
            "needs the body they are being placed on: the rule is the "
            "influence lanes of the NEAREST BODY VERTEX at the densest "
            "emitted level (1,637 of 1,647 retail tags on bone 0, 1,633 on "
            "bone 1). Pass a `BodySkin`. The partition-of-position rule that "
            "needed only a box was refuted on 2026-09-03 -- it scored 77.6% "
            "on bone 0 and 32.5% on bone 1 -- and is not offered as a "
            "fallback, because writing it silently into a car is worse than "
            "this refusal. State `bones` and `weights` on the row instead if "
            "there is no body to measure against.")
    if not isinstance(skin, BodySkin):
        raise TagRefused(
            "the tag skin argument is %r. Since 2026-09-03 this is a "
            "`BodySkin` over the body being emitted, not the `(centre, half)` "
            "box the superseded partition rule took: build one with "
            "`BodySkin.from_positions(points, box, level)`."
            % (type(skin).__name__,))
    return skin.skin(position)


def _as3(value, what):
    try:
        out = tuple(float(c) for c in value)
    except (TypeError, ValueError):
        raise TagRefused("%s is %r and it has to be three numbers"
                         % (what, value))
    if len(out) != 3:
        raise TagRefused("%s holds %d numbers and a %s is three"
                         % (what, len(out), what))
    return out


def authored_tags(spec_tags, skin, family=bgvmodel.GEN2):
    """Turn a caller's `{kind: [row, ...]}` into complete `AuthoredTag`s.

    A row is either three numbers — a position, with everything else derived
    or defaulted — or a mapping that may state `position`, `normal`, `size`,
    `cone`, `colour`, `bones` and `weights`. Anything a row does not state is
    filled from the measurements in this module, and the record says which.

    `skin` is a `BodySkin` over the body geometry being emitted, at the
    densest body level and with the box the emission itself used, because a
    tag inherits the influence lanes of the body vertex nearest it. It was a
    `(centre, half)` box until 2026-09-03, when the partition rule that needed
    only a box was refuted; `derive_skin` says what happened and refuses a box
    by name rather than mis-reading one as a skin.
    """
    out = collections.OrderedDict()
    for name in sorted(spec_tags):
        if name not in bgvmodel.TAG_KINDS:
            raise TagRefused(
                "tags names %r and EB4VehicleTags declares %s"
                % (name, ", ".join(bgvmodel.TAG_KINDS)))
        kind = bgvmodel.TAG_KINDS.index(name)
        rows = spec_tags[name]
        if rows is None:
            continue
        records = []
        for index, row in enumerate(rows):
            label = "%s[%d]" % (name, index)
            if isinstance(row, dict):
                if "position" not in row:
                    raise TagRefused("%s states no position" % label)
                position = _as3(row["position"], "%s position" % label)
                normal = row.get("normal")
                bones = row.get("bones")
                weights = row.get("weights")
                size = float(row.get("size", TAG_SIZE))
                cone = float(row.get("cone", TAG_CONE))
                colour = tuple(int(c) for c in row.get("colour", TAG_COLOUR))
                # **A stated skin belongs to where it was measured** (RC24,
                # audit F13). An imported anchor states the bones and weights
                # its file gave it, and `skin_position` says where the anchor
                # stood when they were true. Moved off that point, the stated
                # skin describes another place on the car, so it is dropped
                # and the retail rule below re-derives it at the new
                # position; unmoved, the file's own values stand.
                at = row.get("skin_position")
                if at is not None and (bones is not None
                                       or weights is not None):
                    at = _as3(at, "%s skin_position" % label)
                    if max(abs(a - b) for a, b in zip(at, position)) \
                            > SKIN_MOVED:
                        bones = weights = None
            else:
                position = _as3(row, label)
                normal = bones = weights = None
                size, cone, colour = TAG_SIZE, TAG_CONE, TAG_COLOUR

            if normal is None:
                if name not in KIND_NORMAL:
                    raise TagRefused(
                        "%s states no normal and %s has no measured default. "
                        "%s State one." % (label, name,
                                           NO_NORMAL_REASON.get(
                                               name, NO_NORMAL_UNSHIPPED)))
                normal = KIND_NORMAL[name]
            else:
                normal = _as3(normal, "%s normal" % label)

            tied, skin_distance = 0, None
            if bones is None or weights is None:
                derived = derive_skin(position, skin, family)
                source = derived.source
                tied, skin_distance = derived.tied, derived.distance
                if bones is None:
                    bones = derived.bones
                else:
                    source = "AUTHORED"
                if weights is None:
                    weights = derived.weights
                else:
                    source = "AUTHORED"
            else:
                source = "AUTHORED"
            bones = tuple(int(b) for b in bones)
            weights = tuple(float(w) for w in weights)
            if len(bones) != 2 or len(weights) != 2:
                raise TagRefused(
                    "%s states %d bones and %d weights; a CB4VehicleTag has "
                    "two of each" % (label, len(bones), len(weights)))
            for b in bones:
                if not 0 <= b < vehicledeform.NUM_ZONES:
                    raise TagRefused(
                        "%s names bone %d and Burnout 3's main rig has %d, "
                        "0..%d -- %s" % (label, b, vehicledeform.NUM_ZONES,
                                         vehicledeform.NUM_ZONES - 1,
                                         ", ".join(vehicledeform.ZONE_NAMES)))
            if len(colour) != 4 or any(not 0 <= c <= 255 for c in colour):
                raise TagRefused("%s states colour %r and mColour is four "
                                 "bytes" % (label, colour))
            records.append(AuthoredTag(
                kind=kind, index=index, position=position, normal=normal,
                size=size, cone=cone, colour=colour, bones=bones,
                weights=weights, bone_source=source, tied=tied,
                skin_distance=skin_distance))
        if records:
            out[kind] = records
    return out


def encode(records_by_kind, base, endian="<"):
    """`(blob, pointers, counts)` for the whole eighteen-slot table.

    `base` is the payload offset the blob will be written at, because
    `mpaTagPoints[k]` is payload-relative. The arrays are emitted **in kind
    order, contiguous, with no gap**, which is what all 67 retail cars do.

    A kind with no records gets pointer 0 and count 0 — the pair
    `codecs.bgvmodel.tag_points` requires to agree, and it agrees about
    presence on 2,160 of 2,160 sampled Generation 2 slots.

    **`base` must be 16-byte aligned, and this refuses one that is not.**
    Every consumer reads a tag record with `lq`/`lqc2`, and the R5900's `lq`
    **silently masks the low four bits of the address** — a misaligned array
    does not fault, it reads the wrong bytes. All 1,149 live tag pointers
    across the 107 retail Burnout 3 PS2 vehicles are congruent to 0 mod 16,
    with no exception. The record is 48 bytes, itself a multiple of 16, so an
    aligned base aligns every array in the table; nothing but the base can get
    this wrong, and until now nothing checked it.
    """
    if base % bgvmodel.TAG_ALIGNMENT:
        raise TagRefused(
            "the tag table would be written at payload offset 0x%06x, which "
            "is not a multiple of %d. Every consumer reads a tag record with "
            "`lq`, and the R5900 masks the low four bits of an `lq` address "
            "rather than faulting -- so a misaligned table reads the wrong "
            "bytes silently. 1,149 of 1,149 retail tag pointers are aligned."
            % (base, bgvmodel.TAG_ALIGNMENT))
    pointers = [0] * bgvmodel.NUM_TAG_KINDS
    counts = [0] * bgvmodel.NUM_TAG_KINDS
    blob = bytearray()
    for kind in range(bgvmodel.NUM_TAG_KINDS):
        records = records_by_kind.get(kind) or []
        if not records:
            continue
        name = bgvmodel.TAG_KINDS[kind]
        if len(records) > 255:
            raise TagRefused(
                "%s holds %d records and `mauTagPointCounts` is one byte per "
                "kind" % (name, len(records)))
        cap = KIND_CAPACITY.get(name)
        if cap is not None and len(records) > cap:
            raise TagRefused(
                "%s holds %d records and Burnout 3's own reader uses %d. "
                "Writing the rest is not a crash and it is not geometry "
                "either -- the engine never reaches them, so they would be "
                "bytes in the file that nothing draws." % (name,
                                                           len(records), cap))
        pointers[kind] = base + len(blob)
        counts[kind] = len(records)
        for r in records:
            rec = bytearray(bgvmodel.SIZEOF_TAG)
            struct.pack_into(endian + "3f", rec, bgvmodel.TAG_POSITION,
                             *r.position)
            struct.pack_into(endian + "f", rec, bgvmodel.TAG_SIZE, r.size)
            struct.pack_into(endian + "3f", rec, bgvmodel.TAG_NORMAL,
                             *r.normal)
            struct.pack_into(endian + "f", rec, bgvmodel.TAG_CONE, r.cone)
            rec[bgvmodel.TAG_COLOUR:bgvmodel.TAG_COLOUR + 4] = bytes(
                bytearray(r.colour))
            struct.pack_into(endian + "2f", rec, bgvmodel.TAG_WEIGHTS,
                             *r.weights)
            rec[bgvmodel.TAG_BONES] = r.bones[0]
            rec[bgvmodel.TAG_BONES + 1] = r.bones[1]
            blob += rec
    return bytes(blob), pointers, counts


# ------------------------------------------------------------------ validate

def validate(records_by_kind, body_bounds=None, wheel_matrices=None,
             wheel_radius=None):
    """Complaints about an authored tag table, as a list of strings.

    **This validates and does not rewrite.** Explicit authored intent wins:
    every item below is something a modeler could mean, and several of them
    describe real retail cars. The one thing that is *refused* rather than
    reported is a value the format cannot represent, and that happens in
    `authored_tags` and `encode`, not here.

    Each check quotes what it is measured against, so a modeler can decide
    whether their car is the exception.
    """
    out = []
    by_name = {bgvmodel.TAG_KINDS[k]: v for k, v in records_by_kind.items()}

    # --- indicator sign: 133 of 133 on both arrays, over the retail roster
    for name, sign in sorted(INDICATOR_SIGN.items()):
        for r in by_name.get(name, []):
            if r.position[0] and (r.position[0] > 0) != (sign > 0):
                out.append(
                    "%s[%d] sits at x %+.4f. Every one of retail's 133 %s has "
                    "x %s 0 -- with +x left -- so this anchor is in the other "
                    "side's array. Nothing rebinds it: a tag is skinned, and "
                    "moving it between arrays is the caller's decision."
                    % (name, r.index, r.position[0], name,
                       ">" if sign > 0 else "<"))
    left = len(by_name.get("LeftIndicators", []))
    right = len(by_name.get("RightIndicators", []))
    if left != right:
        out.append(
            "%d LeftIndicators against %d RightIndicators. No retail Burnout 3 "
            "car has a different number on the two sides: (2,2) on 56 cars, "
            "(3,3) on 4, (1,1) on 4, (0,0) on 2 and (5,5) on 1."
            % (left, right))

    # --- a kind the corpus has no example of
    for name in sorted(by_name):
        if name in KIND_UNSHIPPED and by_name[name]:
            out.append(
                "%s carries %d anchor(s) and the corpus has no example: %s. "
                "The format has the slot and the engine reads the array by "
                "count, so this is emitted -- but nothing measured says what "
                "reads it." % (name, len(by_name[name]), KIND_UNSHIPPED[name]))
        if name in KIND_NO_DIRECT_READER and by_name[name]:
            out.append(
                "%s carries %d anchor(s) and NO READER FOR IT HAS BEEN FOUND "
                "in SLUS_210.50. %s It is written because the format holds "
                "it; whether anything draws from it is not established, and "
                "this scan could not tell an unread array from an indexed "
                "one. %s"
                % (name, len(by_name[name]), KIND_NO_DIRECT_READER[name],
                   READER_SEARCH))
        if name in KIND_TRAFFIC_ONLY and by_name[name]:
            out.append(
                "%s carries %d anchor(s), and it is a traffic vehicle's "
                "field: %s. On a player car nothing reads it, and a hitch "
                "with no paired partner reaches a dereference the engine "
                "does not guard." % (name, len(by_name[name]),
                                     KIND_TRAFFIC_ONLY[name]))

    # --- an unusual count for a kind retail does ship
    for name, records in sorted(by_name.items()):
        typical = KIND_TYPICAL.get(name)
        if typical and records and len(records) != typical[1]:
            out.append(
                "%s carries %d anchor(s); %d of 67 retail cars carry this "
                "kind and %d is the commonest count. Not an error -- stated "
                "so an accidental duplicate is visible."
                % (name, len(records), typical[0], typical[1]))

    # --- lamps at the wrong end of the car
    if body_bounds is not None:
        lo, hi = body_bounds
        mid_z = (lo[2] + hi[2]) / 2.0
        for name, want_front in (("FrontLights", True), ("RunningLights", True),
                                 ("RearLights", False), ("BrakeLights", False),
                                 ("ReverseLights", False),
                                 ("ExhaustPoints", False)):
            for r in by_name.get(name, []):
                is_front = r.position[2] > mid_z
                if is_front != want_front:
                    out.append(
                        "%s[%d] is at z %+.4f, which is the %s half of this "
                        "body (mid z %+.4f). Retail puts this kind at the %s."
                        % (name, r.index, r.position[2],
                           "front" if is_front else "rear", mid_z,
                           "front" if want_front else "rear"))
        for name, records in sorted(by_name.items()):
            for r in records:
                outside = max(max(lo[i] - r.position[i], r.position[i] - hi[i])
                              for i in range(3))
                if outside > 0.1013:
                    out.append(
                        "%s[%d] at (%.4f, %.4f, %.4f) is %.3f m outside this "
                        "vehicle's own body, and the worst of retail's 1,647 "
                        "tag points is 0.1013 -- check the coordinate frame."
                        % ((name, r.index) + tuple(r.position) + (outside,)))

    # --- axle centers against the wheels that are actually there
    if wheel_matrices:
        # A `RwMatrixTag` is right, up, at, translation — twelve floats, so
        # the translation's z is index 11. An empty slot is `None` and is not
        # a wheel; `_put_matrix` writes twelve zeros for it.
        zs = sorted(m[11] for m in wheel_matrices
                    if m is not None and len(m) >= 12)
        if zs:
            front_z = zs[-1]
            rear_z = zs[0]
            for name, want in (("FrontAxleCentre", front_z),
                               ("RearAxleCentre", rear_z)):
                for r in by_name.get(name, []):
                    if abs(r.position[2] - want) > 0.25:
                        out.append(
                            "%s[%d] is at z %+.4f and the %s wheels are at "
                            "z %+.4f, %.3f m away. An axle centre that does "
                            "not sit on its own axle is what the physics reads."
                            % (name, r.index, r.position[2],
                               "front" if want == front_z else "rear",
                               want, abs(r.position[2] - want)))
                    if abs(r.position[0]) > 0.05:
                        out.append(
                            "%s[%d] is at x %+.4f. An axle *centre* sits on "
                            "the centre line, and all 66 retail ones do."
                            % (name, r.index, r.position[0]))
    return out


def report(records_by_kind):
    """What the build report says about the tag table it just wrote."""
    rows = []
    for kind in sorted(records_by_kind):
        records = records_by_kind[kind]
        sources = collections.Counter(r.bone_source for r in records)
        rows.append({
            "kind": bgvmodel.TAG_KINDS[kind],
            "count": len(records),
            "bones": dict(sources),
            "unshipped": bgvmodel.TAG_KINDS[kind] in KIND_UNSHIPPED,
            # Was `"inert"` until 2026-09-03. The scan behind it is
            # displacement-only and cannot see an indexed read, so what it
            # establishes is that no DIRECT reader was found -- not that the
            # array is inert. `READER_SEARCH` states the space.
            "no_direct_reader": bgvmodel.TAG_KINDS[kind]
                                in KIND_NO_DIRECT_READER,
            "traffic_only": bgvmodel.TAG_KINDS[kind] in KIND_TRAFFIC_ONLY,
            "capacity": KIND_CAPACITY.get(bgvmodel.TAG_KINDS[kind], 255),
        })
    every = [r for records in records_by_kind.values() for r in records]
    derived = [r for r in every if r.bone_source == "GENERATED"]
    ties = [r for r in derived if r.tied]
    far = max((r.skin_distance for r in derived
               if r.skin_distance is not None), default=None)
    out = {
        "kinds": rows,
        "records": len(every),
        "bytes": len(every) * bgvmodel.SIZEOF_TAG,
        "colour": "constant (128,128,128,128) -- 1,647 of 1,647 retail tags",
        "weights": "both bones and both weights are the influence lanes of "
                   "the nearest body vertex at the densest emitted level, "
                   "with each weight the lane's byte over 256. Against "
                   "retail: bone 0 on 1,637 of 1,647, bone 1 on 1,633, and "
                   "the weight byte round-trips floor(w*256) & 0xFC on 1,628. "
                   "The superseded rule -- the tag position's own zone, with "
                   "the whole weight on it -- scored 77.6% and 32.5% and no "
                   "retail weight at all.",
        # Ties are the derivation's own residual and retail has them too: 14
        # of its 1,647 tags sit equidistant from vertices in different zones.
        # Reported rather than hidden, because the choice among them is this
        # writer's emission order and nothing in the file records it.
        "tag_ties": len(ties),
        "tag_tie_rows": ["%s[%d]: %d equally near body vertices named a "
                         "different pair; emission order chose %r"
                         % (bgvmodel.TAG_KINDS[r.kind], r.index, r.tied,
                            r.bones)
                         for r in ties],
        "furthest_skin_vertex": far,
    }
    # A negative travels with its search space or it is not auditable. Only
    # attached when a row actually carries one, so an ordinary build report
    # does not grow a paragraph it has no use for.
    if any(r["no_direct_reader"] for r in rows):
        out["reader_search"] = READER_SEARCH
    return out
