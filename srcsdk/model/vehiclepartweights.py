r"""
srcsdk.model.vehiclepartweights — how a detachable part bends, on an authored car.

    part vertex  ->  its share of the part's two bones  ->  two influence lanes

**Why this exists.** An authored Burnout 3 car's bonnet, doors, bumpers, boot
and spoiler detached and swung on their hinges and never dented. The rig was
not the reason: `model.vehiclerig` has generated each part slot's two bones
since 2026-08-31, as the two-link chain the engine's IK solver bends on
impact. The reason was one constant. `carbuild` wrote every part vertex
wholly onto the chain's first bone (`PART_INFLUENCE`, *"an authored part
carries no internal deformation"*), so when the chain bent, the whole part
followed one bone as a rigid piece. A ported Revenge car kept some damage
because `vehiclepartdomain.DECLARE` passes Revenge's own lanes through, and
the lanes naming indices 0 and 1 still blend.

What a part vertex's two lanes name
-----------------------------------
**Index `j` of part slot `k` is main bone `8 + 2k + j`** — the chain
`vehiclerig` derives, head A at one end of the part, head B at the other,
meeting at a joint. Not the per-part join `maau8BodyPartBoneIndices`: that
names **body** bones 0..7 on 375 of 375 retail part slots, and says which
deformation zone carries the part as a whole. The per-vertex mapping is
fixed by the fit below, which only works with it: the ramp's mean error of
the share is 0.057 to 0.176 by part, and read with the indices swapped it is
0.377 to 0.716.

Measured 2026-10-04 over the 67 retail SLUS-21050 cars, all four LODs, the
216,069 part vertices:

* **both lanes live on 90.2%** — `(1, 0)` 107,253 and `(0, 1)` 87,692. At
  the best LOD, the share of vertices that take weight from **both** bones:
  front bumper 98.0%, rear bumper 97.7%, boot 96.8%, doors 89.7% and
  89.9%, spoiler 81.2%, bonnet 53.5%;
* **5,385 vertices (2.5%) name index 0 in both lanes**, 100 and 100 — one
  bone, written as two lanes;
* **single-lane on 7.3%** — lane A live, lane B the zero-weight pad naming
  the *other* index (`0x0` or `0x4`), never the authored-car pair
  `(252 << 8 | 0, 0)`, which is on **0 of 116,887** best-LOD vertices;
* the pair total takes the 14 values 200..252, twelve interior bins flat at
  14.1k-15.8k, and the larger weight is lane A on 193,304 of 194,945 blends
  (the rest are ties). **That is the body's exporter, unchanged** — see the
  four facts above `carbuild.BLEND_LATERAL_HALF_WIDTH` — so the encoding
  `carbuild.part_influence` writes is the body's: a per-vertex total on
  [0.8, 1.0) from `carbuild._vertex_noise`, `floor(64 * w) * 4` per lane,
  larger first.

The rule, and the candidates it beat
------------------------------------
**The share on bone A is one minus the vertex's position along the chain**,
projected onto head A -> head B and clamped. Scored against Criterion's own
share at the best LOD, with the bones `vehiclerig` derives from each part's
own geometry (what an author gets), mean absolute error of the share:

    part          ramp    segment-distance ratio    smoothstep    0.5
    LeftDoor     0.058          0.202                  0.079     0.254
    RightDoor    0.057          0.201                  0.077     0.255
    FrontBumper  0.074          0.084                  0.114     0.266
    RearBumper   0.072          0.087                  0.113     0.281
    Bonnet       0.107          0.256                  0.050     0.410
    Boot         0.138          0.109                  0.188     0.167
    Spoiler      0.176          0.166                  0.191     0.344

The ramp is best on four of seven parts (both doors, both bumpers) and
second on the other three, where a different rule wins each: smoothstep on
the bonnet, the segment-distance ratio on the boot and spoiler. No single
other rule comes close everywhere. Its share of vertices taking weight
from both bones is retail's within two points on doors and boot
(90.7/90.8/98.0 against 89.7/89.9/96.8), under on the bumpers (91.0/88.8
against 98.0/97.7) and the spoiler (56.9 against 81.2), and over on the
bonnet (93.9 against 53.5). **Retail's values are not recoverable from position** —
`vehiclepartdomain`'s fourth measurement fits `w0 = clamp(a.q + b)` per
part type and reproduces 4.6% to 39.5% of them exactly — and this module
does not claim to. An authored car needs a part that bends where its
chain bends; it does not need Criterion's noise.

A stated share
--------------
A modeler who wants more states the share per vertex, in Blender, as the
weight of one vertex group (`GROUP`, read by `blender.carexport`). A vertex
outside the group takes the ramp. `blender.partweights` restates the group
name and the ramp so the add-on can fill the group in with exactly this
default; `tests/test_vehiclepartweights.py` asserts the two agree.

Stdlib-only.
"""
import struct

from . import vehiclerig

#: The Blender vertex group that states a part vertex's share of bone A.
#: Weight 1 follows bone A only, 0 follows bone B only.
GROUP = "Burnout Part Bone A"

#: Main bones before the part chains, and two per slot.
FIRST_PART_BONE = vehiclerig.NUM_BODY_BONES
BONES_PER_PART = 2

#: Where bone A's head sits on each part type, in a modeler's words. Read
#: off `vehiclerig.PART_BONES` (+x is left, +y up, +z front) and asserted
#: against it by a test.
END_A = {
    0: "bottom edge",
    1: "bottom edge",
    2: "left end",
    3: "left end",
    4: "rear edge, by the windscreen",
    5: "bottom rear edge",
    6: "left end",
}

#: The offsets `carbuild.write_main_rig` writes, restated so this module
#: imports no codec; a test asserts they agree with `bgvmodel`.
MAIN_BONE_MATRICES = 112
SIZEOF_MATRIX = 64
POSITION_ROW = 48


def bone_indices(slot):
    """`(bone A, bone B)` — the main-rig bones a part slot's lanes name."""
    first = FIRST_PART_BONE + BONES_PER_PART * slot
    return first, first + 1


def chains_from_header(header, endian="<", slots=vehiclerig.NUM_PART_SLOTS):
    """`{slot: (head A, head B)}` from a Generation 2 header's main rig.

    Read from the bytes the file will carry, whether `write_main_rig` wrote
    them or the header carrier brought them, so the default is always
    relative to the bones the game will bend.
    """
    out = {}
    for slot in range(slots):
        heads = []
        for index in bone_indices(slot):
            at = MAIN_BONE_MATRICES + SIZEOF_MATRIX * index + POSITION_ROW
            heads.append(struct.unpack_from(endian + "3f", header, at))
        out[slot] = (heads[0], heads[1])
    return out


def ramp_share(position, chain):
    """The share of bone A a vertex at `position` takes, in [0, 1].

    One minus the vertex's clamped position along head A -> head B. A chain
    whose heads coincide states no direction, and every vertex follows bone
    A, which is the rigid answer the writer gave before this module.
    """
    a, b = chain
    ab = (b[0] - a[0], b[1] - a[1], b[2] - a[2])
    length = ab[0] * ab[0] + ab[1] * ab[1] + ab[2] * ab[2]
    if length <= 0.0:
        return 1.0
    t = ((position[0] - a[0]) * ab[0] + (position[1] - a[1]) * ab[1]
         + (position[2] - a[2]) * ab[2]) / length
    return 1.0 - max(0.0, min(1.0, t))


def shares(positions, chain, stated=None):
    """`(shares, stated count)` — one share of bone A per vertex.

    `stated` is `None` or a list as long as `positions` whose entries are a
    share in [0, 1] or `None` for "take the default". A stated share outside
    [0, 1] is refused: it is a weight, and a value past either bone is not a
    bend the chain can make.
    """
    if stated is not None and len(stated) != len(positions):
        raise ValueError(
            "%d vertices and %d stated part weights; the weights are per "
            "vertex" % (len(positions), len(stated)))
    out, n = [], 0
    for i, p in enumerate(positions):
        value = None if stated is None else stated[i]
        if value is None:
            out.append(ramp_share(p, chain))
            continue
        value = float(value)
        if not 0.0 <= value <= 1.0:
            raise ValueError(
                "vertex %d states a part weight of %g; a share of bone A is "
                "0 to 1" % (i, value))
        out.append(value)
        n += 1
    return out, n


def lane_share(word_a, word_b):
    """The share of index 0 (bone A) two stored lanes give, or `None`.

    Each lane is `(weight << 8) | (index * 4)`; the share is index 0's weight
    over the pair's total. `None` when both weights are zero, which states no
    share at all.
    """
    for word in (word_a, word_b):
        if (word & 0xFF) not in (0, 4):
            raise ValueError("a two-bone share cannot represent influence index %d"
                             % ((word & 0xFF) // 4))
    w0 = w1 = 0
    for word in (word_a, word_b):
        weight, index = (word >> 8) & 0xFF, (word & 0xFF) // 4
        if index == 0:
            w0 += weight
        elif index == 1:
            w1 += weight
    total = w0 + w1
    return None if total == 0 else w0 / float(total)


def retail_shares(model, lods=None):
    """The shares a car's own file states, per drawn body-part mesh.

        [{"lod", "slot", "mesh_index", "which", "label", "shares",
          "corner_shares"}]

    **Why an import needs this (RC22).** Before it, a car opened from the
    game and brought into Blender got this module's ramp, so a clone of a
    retail car bent like an authored one and not like itself. `shares` is
    aligned with the vertex list `codecs.bgvmodel.model_scene` builds for
    the same block (the same batches, and the same two-vertex step back over
    a repeated strip seam as `model.ps2mesh.build_mesh`). `corner_shares`
    is the same per triangle corner, in face order, three per face, and it
    is what the add-on reads: Blender's glTF importer drops vertices no face
    uses and renumbers the rest (measured on retail HEVY/CAR9: 93 decoded
    vertices arrive as 91), but it keeps faces and their corner order
    (`blender.sceneread._corners`). A vertex whose lanes are both zero gets
    `None`. A block whose own walk does not reproduce the mesh's positions
    is left out rather than guessed.
    """
    from ..codecs import bgvmodel
    from . import ps2mesh, vehicledeform

    if model is None or model.family != bgvmodel.GEN2:
        return []
    return _retail_rows(model, lods, palette=False)


def lane_influences(word_a, word_b, arity):
    """All per-part bone shares, preserving index2 and the stored lane bytes.

    Shares are normalized for a read-only Blender view; the original weight
    magnitudes and order remain in `lanes`. No matrix identity is inferred
    from proximity and no out-of-domain index is clamped.
    """
    weights = {}
    for word in (word_a, word_b):
        low, weight = word & 0xFF, (word >> 8) & 0xFF
        if low % 4 or not 0 <= low // 4 < arity:
            raise ValueError("influence 0x%04x is outside %d-bone palette"
                             % (word, arity))
        index = low // 4
        weights[index] = weights.get(index, 0) + weight
    total = sum(weights.values())
    return {"lanes": [int(word_a), int(word_b)],
            "shares": ([[i, w / float(total)] for i, w in sorted(weights.items())
                        if w] if total else [])}


def retail_influences(model, lods=None):
    """Read-only full 2/3-bone part palettes, joined by face corner.

    Native platform GPU influence encodings require their own consumer oracle.
    This reader only accepts the measured PS2 VIF per-part stream.
    """
    from ..codecs import bgvmodel
    if model is None or getattr(model, "render_encoding", "") != "ps2-dma":
        return []
    return _retail_rows(model, lods, palette=True)


def _retail_rows(model, lods, palette):
    from ..codecs import bgvmodel
    from . import ps2mesh, vehicledeform
    arity = (bgvmodel.GEN2_NUM_PART_BONES if model.family == bgvmodel.GEN2
             else bgvmodel.NUM_PART_BONES)
    out = []
    for lod, obj, mesh, which, block in bgvmodel.render_blocks(model, lods):
        if obj.role != "bodypart":
            continue
        payload, endian = model.payload, model.endian
        verts, values = [], []
        for index, group in enumerate(vehicledeform._batches(block)):
            position = group[0]
            pts = [struct.unpack_from(endian + "3f", payload,
                                      position.payload_offset + 16 * j)
                   for j in range(position.num)]
            skip = (ps2mesh.STRIP_OVERLAP
                    if index and len(verts) >= ps2mesh.STRIP_OVERLAP
                    and verts[-ps2mesh.STRIP_OVERLAP:]
                    == pts[:ps2mesh.STRIP_OVERLAP] else 0)
            influence = vehicledeform._influence_array(group)
            for j in range(skip, position.num):
                share = None
                if influence is not None:
                    quad, lane = divmod(j, vehicledeform.GROUP)
                    qa = vehicledeform.GROUP * quad + vehicledeform.PHASE_A
                    qb = vehicledeform.GROUP * quad + vehicledeform.PHASE_B
                    if qb < influence.num:
                        a = struct.unpack_from(
                            endian + "H", payload,
                            influence.payload_offset + 8 * qa + 2 * lane)[0]
                        b = struct.unpack_from(
                            endian + "H", payload,
                            influence.payload_offset + 8 * qb + 2 * lane)[0]
                        share = (lane_influences(a, b, arity) if palette
                                 else lane_share(a, b))
                values.append(share)
            verts.extend(pts[skip:])
        try:
            geo = ps2mesh.build_mesh(payload, block, endian, name="shares")
        except Exception:                                     # noqa: BLE001
            continue
        if [tuple(v) for v in geo.vertices] != [tuple(v) for v in verts]:
            continue
        rounded = (values if palette else
                   [None if s is None else round(s, 6) for s in values])
        out.append({"lod": int(lod.level), "slot": int(obj.slot),
                    "mesh_index": int(mesh.index), "which": which,
                    "label": "lod%d/%s/mesh%d%s" % (
                        lod.level, obj.label, mesh.index,
                        "" if which == "first" else "+rest"),
                    ("influences" if palette else "shares"): rounded,
                    ("corner_influences" if palette else "corner_shares"):
                    [rounded[i] for t in geo.triangles
                                      for i in (t.a, t.b, t.c)]})
    return out


def contract_chains():
    """`[{"value", "a", "b", "a_end"}]` for the Blender contract.

    The two head positions as fractions of the part's own box, so the
    add-on can fill `GROUP` in with exactly the default this writes.
    """
    out = []
    for value in sorted(vehiclerig.PART_BONES):
        fa, fb = vehiclerig.PART_BONES[value][:2]
        out.append({"value": value, "a": list(fa), "b": list(fb),
                    "a_end": END_A.get(value, "")})
    return out
