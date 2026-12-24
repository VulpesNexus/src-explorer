r"""
srcsdk.model.vehicledeform — the cross-generation deformation-zone rule.

    Generation 3 body render data  ->  Generation 2's eight deformation zones

**What this is for.** A Generation 3 body vertex names its deformation matrix
by index, and Generation 3 has nineteen of them where Generation 2 has eight.
Moving the render data between the families is a byte-exact region move --
`model.vehicleport` does that and interprets nothing — so a ported car arrives
in Burnout 3 still naming matrices 8 to 18, which Burnout 3 does not supply.
That is the attributed cause of the imported car's crash explosion
(`CROSSGEN_VEHICLE_RUNTIME.md` sections 19.7 and 20).

This module is the conversion that fixes it, and it is **one rule chosen out of
three candidates** rather than the first one that produced a healthy car:

* **clamping** the index to 28 keeps the car stable and is *refused here*. It
  is a stability fix and not a conversion: under a per-zone footprint readout
  its rear-left zone renders at the **front** of the car, one zone is empty and
  the roof band is smeared across the whole body (section 22.4).
* a **value correspondence** from Generation 3's nineteen roles onto Burnout
  3's eight passes the same runtime readout, but sits at a 16.8% mix gap from
  the Burnout 3 average when a Burnout 3 car sits at 9.5% (section 22.6).
* the **four-plane spatial partition** implemented here sits at 10.1% — inside
  Burnout 3's own self-similarity band — and needs no correspondence at all.

**The rule: a body vertex's zone is decided by where the vertex is.** Burnout
3's own eight zones are a partition of the body's bounding box, and four planes
reproduce **88.4%** of its authored labels over **190,214 vertices** across 67
files (`tools/deformconvert.py --fit` re-measures exactly that number). So the
conversion does not map nineteen roles onto eight; it re-derives the label the
Burnout 3 artist would have written, from geometry the port already carries.

Where this sits in the pipeline
-------------------------------
**Before the port, on the Generation 3 source**, and not inside it::

    source .bgv -> vehicledeform.convert -> parse -> vehicleport.port(donor)

`vehicleport.port` guarantees that an accepted port changes no byte of the
moved region outside the four LOD records, and that guarantee is worth more
than the convenience of folding this in. So this module produces a new source
payload and the port moves it unchanged. Composition, not a hook.

That ordering is also the only one whose dispatch is sound. See `plan`.

What it touches
---------------
The **low byte of phases 1 and 3** of the `V4-16` array of every **body**
batch, at every LOD. Nothing else — not the weights in the high byte, not the
UVs in phases 0 and 2, not a position, not a normal, not an ADC bit, not a byte
count. Body parts and wheels are left byte-identical; see `ROLE` for why the
part objects are a separate unsolved problem and not an omission.

Stdlib-only.
"""
import collections
import struct

from ..codecs import bgvmodel

#: Which family this converts **from** and **to**. Generation 3 is Burnout
#: Revenge, Dominator and Legends (version 0x1D/0x1F/0x25); Generation 2 is
#: Burnout 3 (0x14/0x15/0x17). Both are read from `bgvmodel` rather than
#: restated, so a version added there cannot leave this module behind.
SOURCE_FAMILY = bgvmodel.GEN3
TARGET_FAMILY = bgvmodel.GEN2

#: The only object role this rule applies to.
#:
#: **The part objects overrun too, and are deliberately not converted.**
#: Burnout 3's parts use `{0, 1}` and blend the two on 87.1% of part vertices;
#: Generation 3's use `{0, 1, 2}` — on 120 of 120 Revenge part objects (34.0%
#: of part influence mass) and 79 of 80 Dominator ones (40.4%). So a converted
#: car still names a part matrix Burnout 3 may not supply. That is a real
#: second domain mismatch, it is **not** the attributed cause of the crash
#: defect, and no mapping is proposed for it here: three lobes onto two is a
#: correspondence problem nothing has measured, and inventing one would be the
#: value-map mistake at a smaller scale. `CROSSGEN_VEHICLE_MAPPING.md` 12.11.5.
ROLE = "body"

#: VU1 destination addresses. These are hardware facts about where the VIF
#: sends each array, not a stride artifact, and they are what makes one rule
#: cover every file: **32,178 of 32,178** body batches across Burnout 3,
#: Revenge and Dominator declare exactly this signature and no other.
#:
#: Written sorted by destination address, which is *not* the order the chain
#: emits them in — every batch measured uploads positions, then the `V3-8`,
#: then the `V4-16`. `census` sorts before comparing so the constant reads as
#: the VU1 layout it describes rather than as a stream transcript.
POSITION_ADDR = 0
INFLUENCE_ADDR = 1
NORMAL_ADDR = 2
BODY_BATCH_SIGNATURE = ((POSITION_ADDR, 4, 32), (INFLUENCE_ADDR, 4, 16),
                        (NORMAL_ADDR, 3, 8))

#: The `V4-16` payload is grouped **four quadwords per four vertices**: a UV
#: pair, influence A, a UV pair, influence B. So for vertex `j` the two
#: influence words are lane `j % 4` of quadwords `4*(j//4) + 1` and `+ 3`.
GROUP = 4
PHASE_A = 1
PHASE_B = 3

#: `(weight << 8) | (zone * 4)` — **two bytes, each quantized to a multiple of
#: four**, and the whole high byte is the weight.
#:
#: `CROSSGEN_VEHICLE_MAPPING.md` 12.11.1 described the weight as *"bits 13..8,
#: 0..63"* with bits 14 and 15 unused. **That is wrong and this is the
#: measurement that corrects it**: over 2,776,558 body lanes across the three
#: builds, the high byte runs 0 to 252, takes 64 distinct values, and is a
#: multiple of four on **100.00%** of them — so the 63 levels are real but
#: they live in bits 15..10, two bits above where the note put them. Bits 14
#: and 15 are set on 63.5% of target lanes and 75.9% of source lanes.
#:
#: The independent witness is the pair sum. Read as a full byte the two
#: influences of a source vertex sum to **252** on 71.6% of Revenge and 73.1%
#: of Dominator body vertices, which is the normalization the corpus census
#: already recorded; masked to six bits that structure disappears.
#:
#: Nothing about the conversion changes — `with_zone` preserves the entire
#: high byte either way — but a reader that masked to `0x3F` silently scored
#: a weight of 64, 128 or 192 as zero, which is what made the corpus fit
#: report 185,157 vertices where the published figure is 190,214.
INDEX_STEP = 4
INDEX_MASK = 0x00FF
WEIGHT_SHIFT = 8
WEIGHT_MASK = 0xFF
#: Both bytes are quantized in steps of four; `weight_of(w) // WEIGHT_STEP` is
#: the 0..63 level the earlier note was reaching for.
WEIGHT_STEP = 4
#: What a source vertex's two weights sum to when the pair is normalized.
WEIGHT_PAIR_NORMAL = 252

#: Burnout 3's eight, and the only values this module may write.
NUM_ZONES = 8
ZONE_NAMES = ("rear section", "rear left", "rear right", "front section",
              "front left", "front right", "roof rear", "roof front")
LEGAL_INDEX_VALUES = tuple(z * INDEX_STEP for z in range(NUM_ZONES))

#: The four planes, in a body box normalized to +-1, with **+x left, +y up and
#: +z front**. The axis roles are not a convention chosen here: the authored
#: body-part types put `LeftDoor` at x +0.95 and `FrontBumper` at z +1.51 in
#: **both** generations, so no axis flip is applied anywhere in this module.
#:
#: Fitted against Burnout 3's own authored labels over a grid, not tuned
#: against the port — `CROSSGEN_VEHICLE_RUNTIME.md` section 21.7.
ZONE_PLANE_FRONT = 0.50         # front end / front section
ZONE_PLANE_MID = -0.10          # front section / rear section, and roof split
ZONE_PLANE_REAR = -0.50         # rear section / rear end
ZONE_PLANE_ROOF = 0.52          # body / roof


class DeformRefused(ValueError):
    """A conversion this module will not perform, carrying the reason."""


# ---------------------------------------------------------------- primitives
#
# Everything in this block is a pure function of its arguments. They are the
# whole of the rule, and they are separated from the decode so that the rule
# can be tested without a file and re-read without a decoder.

def zone_of(word):
    """The deformation zone one influence word names."""
    return (word & INDEX_MASK) // INDEX_STEP


def weight_of(word):
    """The blend weight one influence word carries: the whole high byte.

    0 to 252 in steps of four. See `WEIGHT_MASK` for the measurement that
    corrects the six-bit reading this used to carry.
    """
    return (word >> WEIGHT_SHIFT) & WEIGHT_MASK


def with_zone(word, zone):
    """`word` with its zone replaced and every other bit preserved.

    The high byte is the weight and survives untouched; so do bits 14 and 15,
    which are zero throughout the corpus but are not this module's to clear.
    """
    if not 0 <= zone < NUM_ZONES:
        raise ValueError("not a Burnout 3 zone: %r" % (zone,))
    return (word & ~INDEX_MASK) | (zone * INDEX_STEP)


def partition(p):
    """Burnout 3's zone for a normalized body position `p`.

    **Total by construction** — every position falls in exactly one cell, so
    there is no unmapped case and no fallback. A position exactly on a plane
    takes the `else` branch, deterministically, because the comparisons are
    strict; that is a decision and not an accident, and `boundary_distance`
    exists so a caller can see how many vertices sit near one.
    """
    x, y, z = p
    if y > ZONE_PLANE_ROOF:
        return 7 if z > ZONE_PLANE_MID else 6
    if z > ZONE_PLANE_FRONT:
        return 4 if x > 0 else 5
    if z > ZONE_PLANE_MID:
        return 3
    if z > ZONE_PLANE_REAR:
        return 0
    return 1 if x > 0 else 2


def boundary_distance(p):
    """How far a normalized position is from the nearest zone boundary.

    Not used by the rule. It is what makes a disagreement between two candidate
    rules readable: 69.2% of the lanes where the value map and this rule differ
    lie within 0.10 of a boundary, against 25.1% of the lanes where they agree.
    """
    x, y, z = p
    return min(abs(y - ZONE_PLANE_ROOF), abs(z - ZONE_PLANE_FRONT),
               abs(z - ZONE_PLANE_MID), abs(z - ZONE_PLANE_REAR), abs(x))


def box_of(points):
    """`(centre, half)` of an axis-aligned box over `points`.

    `half` is floored at a tiny epsilon so a degenerate axis — a body that is
    flat in one direction — divides rather than raising. A degenerate axis
    then normalizes to 0, which lands every vertex on the same side of that
    axis's planes, which is the honest answer for a body that has no extent
    there.
    """
    if not points:
        raise DeformRefused("no body vertices, so no box")
    lo = [min(q[i] for q in points) for i in range(3)]
    hi = [max(q[i] for q in points) for i in range(3)]
    centre = tuple((lo[i] + hi[i]) / 2.0 for i in range(3))
    half = tuple(max((hi[i] - lo[i]) / 2.0, 1e-6) for i in range(3))
    return centre, half


def normalise(position, box):
    """A file-space position as a coordinate in `box`, +-1 across the box."""
    centre, half = box
    return tuple((position[i] - centre[i]) / half[i] for i in range(3))


# -------------------------------------------------------------------- decode

#: One body vertex and the two influence words that belong to it. `offset_a`
#: and `offset_b` are absolute byte offsets into the payload.
Site = collections.namedtuple(
    "Site", "level object_label mesh_index which batch vertex position "
            "offset_a offset_b")

#: One byte pair this module would rewrite.
Change = collections.namedtuple("Change", "offset before after")


def _batches(block):
    """A block's UNPACKs cut into batches at each position array.

    Stream order, not array kind. **Position arrays are the ones the VIF writes
    to VU1 address 0**, which is the same rule `model.ps2mesh.batches` states
    and the only one that cannot pair an array with the wrong batch.
    """
    groups = []
    current = None
    for unpack in block.unpacks:
        key = (unpack.addr, unpack.components, unpack.width)
        if key == (POSITION_ADDR, 4, 32):
            current = [unpack]
            groups.append(current)
        elif current is not None:
            current.append(unpack)
    return groups


def _influence_array(group):
    """The `V4-16` at address 1 of one batch, or None."""
    for unpack in group[1:]:
        if (unpack.addr, unpack.components,
                unpack.width) == (INFLUENCE_ADDR, 4, 16):
            return unpack
    return None


def batch_sites(payload, block, endian="<"):
    """`[(batch, vertex, position, offset_a, offset_b)]` for one walked block.

    **The whole of the grouping arithmetic lives here**, so it can be exercised
    against a payload built by hand rather than only against a corpus file. It
    takes a walked `bin.ps2dma.VifBlock` and reads nothing else.

    A batch whose `V4-16` is too short to reach a vertex's phase-3 quadword
    contributes nothing for that vertex rather than reading past the array.
    That never fires on the corpus — the payload is `ceil(n / 4) * 4`
    quadwords by construction — and `census` counts it so the claim stays a
    measurement.
    """
    out = []
    for index, group in enumerate(_batches(block)):
        position = group[0]
        influence = _influence_array(group)
        if influence is None:
            continue
        for j in range(position.num):
            quad, lane = divmod(j, GROUP)
            qa = GROUP * quad + PHASE_A
            qb = GROUP * quad + PHASE_B
            if qb >= influence.num:
                continue
            xyz = struct.unpack_from(endian + "3f", payload,
                                     position.payload_offset + 16 * j)
            out.append((index, j, xyz,
                        influence.payload_offset + 8 * qa + 2 * lane,
                        influence.payload_offset + 8 * qb + 2 * lane))
    return out


def sites(model, role=ROLE, lods=None):
    """Every `Site` of one object role, in file order."""
    out = []
    for lod, obj, mesh, which, block in bgvmodel.render_blocks(model, lods):
        if obj.role != role:
            continue
        for index, j, xyz, oa, ob in batch_sites(model.payload, block,
                                                 model.endian):
            out.append(Site(
                level=lod.level, object_label=obj.label,
                mesh_index=mesh.index, which=which, batch=index, vertex=j,
                position=xyz, offset_a=oa, offset_b=ob))
    return out


def _levels_of(model, role):
    """`{level: labelled vertices}` for one object role.

    **A level is a key here as soon as it carries a render block for the role**,
    even if none of its batches declares an influence array — so the key set is
    exactly the one `top_lod` has always answered from. The *value* counts only
    the vertices the rule can actually label, because a batch with no `V4-16`
    contributes nothing to a box the rule uses and should not vote on which
    level supplies it.
    """
    counts = collections.Counter()
    for lod, obj, _mesh, _which, block in bgvmodel.render_blocks(model):
        if obj.role != role:
            continue
        counts[lod.level] += 0
        for group in _batches(block):
            if _influence_array(group) is not None:
                counts[lod.level] += group[0].num
    return counts


def top_lod(model, role=ROLE):
    """The highest LOD level that carries geometry for `role`.

    The file's own `mn8MaxLOD` names it. **It is no longer the level the
    normalization box is taken from** — see `box_lod`, which supersedes it for
    that job and says what the change was measured against. This remains the
    answer to *"which is the last level of detail?"*, which is a different
    question and still has callers (`model.vehiclelanes`).
    """
    levels = _levels_of(model, role)
    if not levels:
        raise DeformRefused("this vehicle has no %s render data" % role)
    return max(levels)


def box_lod(model, role=ROLE):
    """The level the normalization box is taken from: **the densest one**.

    Ties go to the higher level number, so a vehicle whose levels carry equal
    geometry keeps the answer this used to give.

    **This was `top_lod` until 2026-08-20, and the change is measured.** The
    old definition took the box from the highest-numbered level, on the stated
    reasoning that it "is the level the planes were fitted in". Three things
    were then measured against Burnout 3's own authored labels, over 67 files
    and 379,458 weighted body vertices, scored at **every** level rather than
    only at the top — which is the honest denominator, because one box is
    applied to every level:

    ======== =============== =============== ==========================
    box from agreement       agreement       body vertices outside
             (as shipped)    (planes refit)  the box that labels them
    ======== =============== =============== ==========================
    top LOD  88.12%          88.18%          0.56% B3 / 1.01% Revenge
    densest  **88.15%**      **88.25%**      **0.21% / 0.29%**
    union    87.90%          87.94%          0.00% / 0.00%
    LOD 0    85.24%          --              10.10% / 9.00%
    ======== =============== =============== ==========================

    The "planes refit" column removes the circularity in the old reasoning:
    re-fitting all four planes by coordinate descent for each candidate box
    lands on the same planes to within 0.025 (front 0.500, mid -0.075, rear
    -0.500, roof 0.525) and leaves the ranking unchanged, so *"not the level
    the planes were fitted in"* was not what separated them. **The densest
    level wins the agreement oracle outright and cuts the containment failure
    by a factor of three.** The union of every level guarantees containment and
    is refused here because it loses a quarter of a point on the oracle that
    decides correctness, and containment is a robustness property rather than a
    precondition — Burnout 3 itself leaves 0.56% of its own vertices outside
    its own top-LOD box.

    The defect this repairs has a name and a specimen. `LOWR/US/CAR2B` is a
    pickup whose top level is **23% body** — 551 body vertices against 1,830
    of parts — so the old rule fitted the whole car's box to a fragment of it:
    **675 of 3,644** body vertices fell outside, 18.5%, and 178 of them are
    relabeled by this change. Every other artifact of the seven moves 0
    vertices, so this is a repair with a measured, bounded footprint rather
    than a re-tune.
    """
    levels = _levels_of(model, role)
    if not levels:
        raise DeformRefused("this vehicle has no %s render data" % role)
    return max(levels, key=lambda level: (levels[level], level))


def body_box(model):
    """`((centre, half), level)` — the one normalization box.

    **One box for the whole vehicle, and recomputing it per LOD is a defect.**
    A lower LOD's extremes move by up to 0.55 normalized units, which relabels
    2.2-3.0% of vertices — 12.4% on one LOD of `CAR1A.BGV` — and makes a
    panel change zone between detail levels. There is no threshold to tune
    here: the box is either the vehicle's or it is not.

    Which level it is taken from is `box_lod`, and that is where the choice is
    argued.
    """
    level = box_lod(model)
    points = [s.position for s in sites(model, lods=[level])]
    if not points:
        raise DeformRefused("LOD %d carries no body vertices" % level)
    return box_of(points), level


# ---------------------------------------------------------------------- plan

class DeformPlan(object):
    """What a conversion would do to one vehicle, before anything is written.

    Produced by `plan`, which reads and never writes. `changes` is the whole of
    the edit: a sorted list of `(offset, before, after)` word pairs, one per
    influence word whose zone moves. Everything else on this object is evidence
    about that list.
    """

    __slots__ = ("skipped", "family", "origin", "box", "box_level", "sites",
                 "changes", "before", "after", "per_level", "matrix",
                 "unreachable", "conflicts", "outside_box", "weight_before",
                 "weight_after")

    def __init__(self):
        self.skipped = None         # a reason, or None if the plan is live
        self.family = None
        self.origin = None
        self.box = None
        self.box_level = None
        self.sites = 0
        self.changes = []
        self.before = collections.Counter()
        self.after = collections.Counter()
        self.per_level = collections.defaultdict(collections.Counter)
        self.matrix = collections.Counter()     # (source index, target zone)
        self.unreachable = 0
        self.conflicts = []
        self.outside_box = 0
        self.weight_before = 0
        self.weight_after = 0

    @property
    def lanes(self):
        """Influence words the plan considered, changed or not."""
        return sum(self.before.values())

    def report(self):
        """The plan as plain data, for a JSON artifact or a test."""
        return {
            "skipped": self.skipped,
            "family": self.family,
            "origin": self.origin,
            "box_level": self.box_level,
            "box": None if self.box is None else {
                "centre": list(self.box[0]), "half": list(self.box[1])},
            "vertices": self.sites,
            "lanes": self.lanes,
            "lanes_changed": len(self.changes),
            "index_before": dict(sorted(self.before.items())),
            "index_after": dict(sorted(self.after.items())),
            "per_level": dict((k, dict(sorted(v.items())))
                              for k, v in sorted(self.per_level.items())),
            "unreachable_vertices": self.unreachable,
            "conflicting_offsets": len(self.conflicts),
            "vertices_outside_box": self.outside_box,
            "weight_sum_before": self.weight_before,
            "weight_sum_after": self.weight_after,
        }


def conversion_required(model, origin=None):
    """Does this body's deformation vocabulary need converting?

    `origin` is the **generation the render data came from**, which defaults to
    the container's own family. That default is right for the only ordering
    this module supports — convert the Generation 3 source, then port it --
    and it is wrong for a body that `vehicleport` has *already* moved into a
    Generation 2 container, because such a file declares Generation 2 while its
    render data is still Generation 3's. There is no byte in the container that
    distinguishes the two, so the caller states it; `tools/deformconvert.py`
    requires `--origin` to be spelled out for exactly that case.
    """
    return (origin or model.family) == SOURCE_FAMILY


def plan(model, origin=None):
    """What converting this vehicle would change. Reads only.

    Returns a `DeformPlan`. When `conversion_required` is false the plan is
    empty and carries the reason — a native Burnout 3 vehicle passed here
    comes back with nothing to do, which is how "native assets are inert" is
    enforced rather than promised.
    """
    p = DeformPlan()
    p.family = model.family
    p.origin = origin or model.family
    if model.render_encoding != "ps2-dma":
        p.skipped = "this conversion requires PS2 influence arrays"
        return p
    if model.big_endian:
        p.skipped = ("this payload is big-endian and holds no PS2 DMA chain, "
                     "so there is no influence array to convert")
        return p
    if not conversion_required(model, origin):
        p.skipped = ("the render data is already %s, whose deformation "
                     "vocabulary is the target's" % p.origin)
        return p

    box, level = body_box(model)
    p.box, p.box_level = box, level
    payload = model.payload
    endian = model.endian
    seen = {}

    for site in sites(model):
        p.sites += 1
        q = normalise(site.position, box)
        if max(abs(v) for v in q) > 1.0 + 1e-6:
            p.outside_box += 1
        zone = partition(q)
        for offset in (site.offset_a, site.offset_b):
            word = struct.unpack_from(endian + "H", payload, offset)[0]
            if offset in seen:
                # Two vertices reaching one word. It cannot happen while every
                # batch owns its own arrays, and if it ever does the file is
                # sharing render data in a way this rule has not measured --
                # so it is recorded and the first decision stands, rather than
                # the last writer silently winning.
                if seen[offset] != zone:
                    p.conflicts.append((offset, seen[offset], zone))
                continue
            seen[offset] = zone
            before = word & INDEX_MASK
            after = zone * INDEX_STEP
            p.before[before] += 1
            p.after[after] += 1
            p.per_level[site.level][after] += 1
            p.matrix[(before, after)] += 1
            p.weight_before += weight_of(word)
            p.weight_after += weight_of(word)
            if before != after:
                p.changes.append(Change(offset, word, with_zone(word, zone)))

    # Vertices whose phase-3 quadword the array cannot reach are counted by
    # their absence from `sites`; recover the number so the report can state it.
    total = 0
    for _lod, obj, _mesh, _which, block in bgvmodel.render_blocks(model):
        if obj.role == ROLE:
            for group in _batches(block):
                if _influence_array(group) is not None:
                    total += group[0].num
    p.unreachable = total - p.sites
    p.changes.sort(key=lambda c: c.offset)
    return p


def apply_plan(payload, deform_plan, endian="<"):
    """`payload` with the plan's changes written. Pure; returns new bytes.

    Every write is checked against the word it expects to replace, so a plan
    applied to the wrong payload raises instead of corrupting it.
    """
    if deform_plan.skipped:
        return bytes(payload)
    out = bytearray(payload)
    for change in deform_plan.changes:
        actual = struct.unpack_from(endian + "H", out, change.offset)[0]
        if actual != change.before:
            raise DeformRefused(
                "the plan expects 0x%04X at offset %d and the payload holds "
                "0x%04X: this plan was made for another file"
                % (change.before, change.offset, actual))
        struct.pack_into(endian + "H", out, change.offset, change.after)
    return bytes(out)


def convert(model, origin=None):
    """`(payload, plan)` — the whole conversion, for one decoded vehicle.

    Deterministic and idempotent: the zone comes from a position the transform
    does not touch, so converting twice writes the same bytes as converting
    once. `validate` re-reads the result and is the assertion that belongs
    beside every use of this.
    """
    p = plan(model, origin)
    return apply_plan(model.payload, p, model.endian), p


def validate(model, role=ROLE):
    """Every body influence index of a vehicle, checked against the eight.

    Returns `(ok, offenders)` where `offenders` is `[(offset, value)]` for
    every body influence word whose low byte is not one of Burnout 3's eight.
    Asserted on the parsed field rather than by searching bytes, because a byte
    search cannot tell an index from a UV that happens to hold the same value.
    """
    offenders = []
    for site in sites(model, role):
        for offset in (site.offset_a, site.offset_b):
            word = struct.unpack_from(model.endian + "H", model.payload,
                                      offset)[0]
            if (word & INDEX_MASK) not in LEGAL_INDEX_VALUES:
                offenders.append((offset, word & INDEX_MASK))
    return (not offenders), offenders


def census(model, role=ROLE):
    """Structural facts about one vehicle's body render data. Reads only.

    What a precondition test asks before trusting anything above it: does every
    batch declare the one signature, is every `V4-16` the length the grouping
    implies, and does any vertex fail to reach its phase-3 quadword.
    """
    out = collections.Counter()
    signatures = collections.Counter()
    for _lod, obj, _mesh, _which, block in bgvmodel.render_blocks(model):
        if obj.role != role:
            continue
        for group in _batches(block):
            signatures[tuple(sorted((u.addr, u.components, u.width)
                                    for u in group))] += 1
            out["batches"] += 1
            influence = _influence_array(group)
            if influence is None:
                out["batches_without_influences"] += 1
                continue
            n = group[0].num
            out["vertices"] += n
            expected = -(-n // GROUP) * GROUP
            if influence.num != expected:
                out["influence_arrays_of_unexpected_length"] += 1
            out["unreachable_vertices"] += sum(
                1 for j in range(n)
                if GROUP * (j // GROUP) + PHASE_B >= influence.num)
    return dict(out), dict(signatures)
