"""srcsdk.model.ps2mesh — PS2 render-pipeline vertex arrays → `model.mesh.Mesh`.

`bin.ps2dma` walks a recorded DMA chain and hands back the UNPACK arrays with
their declared component count and width. It deliberately refuses to say what
those arrays *mean*. This module is that missing semantic step, and it lives
here rather than in a codec because three independent formats now need exactly
the same one:

  * `.rcx` / `.rcf` cars      (`codecs.rcx`)   -- eight pipelines, V3-32 + V2-16
  * `.psw` / `.p2w` world     (`codecs.psw`)   -- PRELITWORLD, V3-32 + V2-32
  * `.pss` static world       (`codecs.pss`)   -- backdrops, sky, instances

Three witnesses, one shape. Extracting it is the project's two-witness rule
being satisfied rather than an abstraction invented up front.

**What the hardware does, and therefore what this reads.** The engine builds one
DMA packet per mesh. Inside it, a batch is three UNPACKs to fixed VU1 addresses
followed by `ITOP` (the batch's vertex count) and `MSCNT` (run the
microprogram):

    STCYCL 1,3   UNPACK V3-32 -> addr 0      positions
    STCYCL 1,3   UNPACK V2-32 -> addr 1      texture coordinates
    STCYCL 1,3   UNPACK V4-8  -> addr 2      prelit RGBA (blue bit 0 = ADC)
    ITOP n / MSCNT

A mesh larger than the VU1 batch limit is split, and **each continuation batch
repeats the previous batch's last two vertices**. The engine says why, in the
code that writes these packets: `_PW2InstanceCode` computes its index offset as
`batch * 78` while uploading 80 vertices, and `_RaceCarInstanceCode` does the
same arithmetic with its own batch size. The offset walks *one* index list and
steps back two, so the strip does not restart at a batch boundary — it
continues through the repeated pair, and the two triangles that span the seam
are drawn. Treating each batch as its own strip silently loses those two
triangles per continuation.

**Kick suppression (the ADC bit).** A triangle strip that has to start a new
piece does not have to stitch it on with degenerate triangles: the GS reads an
`ADC` bit from each vertex, and when it is set that vertex's drawing kick is
skipped. RenderWare's `RpADC` plugin — present in this engine, with
`rpADCDegenerateRemovalStructureTag {numVertices, numOrigVertices,
bPreserveWinding, pADC}` — is the tool that converts degenerate stitches into
those bits. `pADC` survives as a named local in all four of the instancing
nodes that build these packets, and each one writes it to a different place:

    _RaceCarInstanceCode        V3-32 xyz + V4-8 pXYZ2ADC   flag = byte 3
    _PW2InstanceCode            V3-32 xyz + V4-8 pRGBA      flag = bit 0 of blue
    _RaceCarShadowInstanceCode  V4-32 pXYZAdc               flag = 0x8000 in w
    _IP2InstanceCode            V4-32 pXYZADC               flag = 0x8000 in w

A car with a single morph target has nothing to put in the first three bytes,
and every `.rcf` main object accordingly unpacks a **V1-8** to the same address
11 — the flag on its own. Which of the nine instancing nodes emits that form
is not established; the reading is the address, a domain of exactly {0, 1}, and
the same collapse in spanning triangles (887 to 4 on four cars).

The last two are the hardware's own encoding: the position qword *is* the
`XYZ2` register write, and bit 15 of its w field is the GS `ADC` bit. The first
two have to smuggle the flag through a companion array, and `_PW2InstanceCode`
pays for it — it masks the low bit of blue off (`and $t1,$t1,-2`) before
or-ing the flag in, so world lighting is one blue level coarse than it looks.

Ignoring the bit does not corrupt vertices; it draws a triangle between two
unrelated pieces of surface. That is the long spike across a car body, and it
is why `.rcx` looked "recognisable but not trustworthy".

Grouping is done in **stream order**, not by array kind. A batch begins at a
position UNPACK and claims the following non-position arrays until the next
one. That is how the packet is laid out, so it cannot mis-pair a color array
with the wrong batch — which index-based pairing can, whenever a pipeline
emits an array the decoder was not expecting.

Coordinates are passed through untouched, per `model.mesh`'s rule.
"""
import collections
import struct

# The VU1 memory address a pipeline unpacks its position array to. Every
# Burnout 2 pipeline examined uses address 0 for positions and higher
# addresses for everything else, which is what `batches()` keys on.
POSITION_VU_ADDRESS = 0

# ---------------------------------------------------------------------------
# VU1 layouts — what a batch's arrays are, keyed on the batch's own shape.
# ---------------------------------------------------------------------------
# **A VU1 address is a property of one build's microprogram, not of a role.**
# The address constants below this block were calibrated on retail and were
# applied to every build, which is the same defect class as `OBJ_SIZE = 48`
# being a PS2 `sizeof` applied to Xbox records. Measured 2026-08-02: Burnout 2
# prototypes tile the car's five arrays at consecutive addresses 0,1,2,3,4
# while retail tiles them at 0,4,8,11,15 — **the ordered sequence of formats
# is identical, only the destinations moved**. Under the retail-keyed rules a
# prototype car's `pNormal` was read as prelit color, its `pXYZ2ADC` was read
# as a normal, and `adc_flags` fell through to what it thought was the color
# array and sampled the low bit of a *normal's* Z byte. Kick suppression
# therefore became noise: strips were joined where they should have restarted
# and triangles were dropped where they should have been drawn.
#
# So the key is the batch's **own declared shape** — `(VU address, components,
# width)` for each UNPACK in stream order. That is what the instancing node
# emitted, it is in the file, and it identifies a pipeline without the decoder
# ever having to know which build the bytes came from.
#
# Roles are positional within the signature. `None` means *measured and
# deliberately not claimed*, which is not the same as unrecognised.
#
# Every entry is backed by a corpus census over 5 PS2 builds (2 retail, 2
# prototype, 1 demo) plus, for each byte array, three independent tests that do
# not assume any ordering carried over:
#
#   * a de-interleaved signed-byte reading returns **unit length** → normal
#     (100.0% on 33,842 retail and 35,041 prototype world samples; 8–10% for
#     the same bytes read interleaved)
#   * the last lane has a domain of exactly two values → the ADC flag
#     (retail {0,1} at 75.8/24.2%, prototype {0,1} at 76.3/23.7%)
#   * one element per vertex, full-range lanes, small alpha domain → color
_P, _U, _C, _A, _N = "position", "uv", "colour", "xyz2adc", "normal"
#: The second morph target's normal **delta**. It was named here and left
#: unclaimed for a stated reason — `Batch` had no slot — and that reason has
#: gone: `Batch` carries `normal2` now and `morph_normal_deltas` reads it.
#: It is a delta, not a normal (`0x001E1798` subtracts `RpMorphTarget[0]
#: .normals` from `[1].normals` before scaling), which is why reading it as a
#: normal scored 0.00% unit length on the whole corpus.
_N2 = "normal2"

#: The second pose's normals, one V4-8 a vertex, with the strip break in the
#: fourth byte. Burnout 1's two-pose vehicles only; see `TWO_POSE_LEADS`.
_S = "strip"

#: **Burnout 1's vehicles send their second pose first.** A race car's body and
#: a traffic vehicle's upload two arrays by DMA reference, to addresses 3 and
#: 4, *before* each batch's positions, so splitting at the position array put
#: them on the batch before and lost the first pair.
#:
#:     3   the dented pose: V3-32 positions (traffic), V4-8 (race car)
#:     4   its normals, V4-8, and the ADC flag in the fourth byte
#:     0   positions    1   UV    2   normals, three signed bytes a vertex
#:
#: Read without this, the strips ran on through every break and the normals
#: arrived as prelit color. Measured 2026-12-23 against the stored normals:
#: 1 of 17,952 traffic faces is reversed with the flag, and 33 of 34 bodies
#: have GameCube's triangle count. On the 18 race cars of each of six builds
#: 4 of 43,670 are (0 of 41,894 on the 2001-09-12 prototype), where 43 to 51%
#: of seven sampled cars were and each carried 880 to 1,145 false faces.
TWO_POSE_LEADS = (((3, 3, 32), (4, 4, 8)), ((3, 4, 8), (4, 4, 8)))

LAYOUTS = {
    # -- Burnout 1 vehicles with two poses (position moved to the front) ----
    ((0, 3, 32), (3, 3, 32), (4, 4, 8), (1, 2, 32), (2, 3, 8)):
        (_P, None, _S, _U, _N),                      # traffic
    ((0, 3, 32), (3, 4, 8), (4, 4, 8), (1, 2, 32), (2, 3, 8)):
        (_P, None, _S, _U, _N),                      # race car
    # -- cars: `_RaceCarInstanceCode`, both eras ---------------------------
    # A car with two morph targets: xyz, uv, pNormal, pXYZ2ADC, pNormal2.
    ((0, 3, 32), (1, 2, 16), (2, 4, 8), (3, 4, 8), (4, 4, 8)):
        (_P, _U, _N, _A, _N2),                       # prototype / demo
    ((0, 3, 32), (4, 2, 16), (8, 4, 8), (11, 4, 8), (15, 4, 8)):
        (_P, _U, _N, _A, _N2),                       # retail
    # A car with a single morph target has nothing to put in the first three
    # bytes, so the flag travels alone as a V1-8. The V4-32 in slot 3 is the
    # array `NORMAL_FORMATS` deliberately refuses (see TODO T41): the same
    # (format, address) is unit-length on `.pss` props and magnitude 127 on
    # `.rcx` wheels, so it stays unclaimed in both eras rather than being
    # decoded as whichever role happens to fit.
    ((0, 3, 32), (1, 2, 16), (2, 4, 32), (3, 1, 8)):
        (_P, _U, None, _A),                          # prototype / demo
    ((0, 3, 32), (4, 2, 16), (8, 4, 32), (11, 1, 8)):
        (_P, _U, None, _A),                          # retail
    # `_RaceCarShadowInstanceCode`: the position qword *is* the XYZ2 register
    # write and bit 15 of its w field is the GS ADC bit, so it needs no
    # companion array. Unchanged across every build measured.
    ((0, 4, 32),): (_P,),
    # -- cars: Generation 2 and 3 ------------------------------------------
    # One signature covers the whole family — body, parts and wheels alike --
    # and it is the only one 18,945 batches across 67 retail Burnout 3 cars
    # declare. The position qword carries its own ADC bit in w, the V3-8 is the
    # **normal** stream, and the V4-16 is UV *and* deformation influence in one
    # array. See `CAR_UV_FORMAT` and `GEN2_NORMAL`.
    #
    # **This slot said `_C` until 2026-08-25 and the comment beside it already
    # said the array was the normal stream.** Address 2 is where the world
    # pipeline's prelit color lives, so the array arrived in `Mesh.colors` --
    # which meant every Generation 2/3 vehicle exported with fabricated vertex
    # colors and **no normals at all**, on the one supported authoring path.
    # Twelfth instance of a fact the SDK holds with no reporting path, and the
    # first where the wrong field was published rather than none.
    ((0, 4, 32), (2, 3, 8), (1, 4, 16)): (_P, _N, _U),

    # -- streamed and static world: `_PW2InstanceCode` family --------------
    # The base pipeline never moved: prelit RGBA at address 2, ADC in bit 0 of
    # blue. All 5 builds.
    ((0, 3, 32), (1, 2, 32), (2, 4, 8)): (_P, _U, _C),
    ((0, 3, 32), (2, 4, 8)): (_P, _C),
    # `_PW2InstanceCodeNormals`. **This one did move**, and in two ways at
    # once: retail narrows the color array to V3-8 and relocates the normals
    # from address 3 to address 216. Address 216 was previously unmodelled, so
    # retail worlds were losing their normals on 2,228 batches — a defect the
    # prototype-facing work uncovered in the retail path.
    ((0, 3, 32), (1, 2, 32), (2, 4, 8), (3, 4, 8)): (_P, _U, _C, _N),
    ((0, 3, 32), (1, 2, 32), (2, 3, 8), (216, 4, 8)): (_P, _U, _C, _N),
    ((0, 3, 32), (1, 2, 32), (2, 3, 8), (3, 4, 8)): (_P, _U, _C, _N),
    # A pipeline with no texture coordinates at all: the normals take the slot
    # the UV array would have had. Present in all 5 builds.
    ((0, 3, 32), (1, 4, 8), (2, 3, 8)): (_P, _N, _C),
    # The same two pipelines from Burnout 3 on, which put the ADC bit in the
    # position. A reflective surface has no coordinates here either: the
    # microprogram works them out from the normal (`model.b2reflection`), and
    # a specular one has moved its normals to 204.
    ((0, 4, 32), (1, 4, 8), (2, 3, 8)): (_P, _N, _C),
    ((0, 4, 32), (1, 2, 16), (2, 3, 8), (204, 4, 8)): (_P, _U, _C, _N),
    # Instanced geometry: position carries its own ADC bit, so no companion.
    ((0, 4, 32), (1, 2, 32)): (_P, _U),
    ((0, 4, 32), (4, 2, 32), (8, 4, 32)): (_P, _U, None),
}


def signature(unpacks):
    """The batch's own declared shape — the key `LAYOUTS` is indexed by."""
    return tuple((u.addr, u.components, u.width) for u in unpacks)


def _split(block):
    """A block's UNPACKs, cut into one list per batch at each position array.

    Stream order, not array kind: a batch begins at a position UNPACK and
    claims everything up to the next one. That is how the packet is laid out,
    so it cannot pair a color array with the wrong batch — which index-based
    pairing can whenever a pipeline emits an array the decoder did not expect.

    The one stream that leads with something else is `TWO_POSE_LEADS`. There a
    batch begins at the lead, and its position array is moved to the front.
    """
    ordered = sorted(block.unpacks, key=lambda u: u.offset)
    if signature(ordered[:2]) in TWO_POSE_LEADS:
        groups = []
        for unpack in ordered:
            if unpack.addr == ordered[0].addr:
                groups.append([])
            groups[-1].append(unpack)
        return [sorted(g, key=lambda u: u.addr != POSITION_VU_ADDRESS)
                for g in groups
                if any(u.addr == POSITION_VU_ADDRESS for u in g)]
    out, current = [], None
    for unpack in ordered:
        if unpack.addr == POSITION_VU_ADDRESS:
            current = [unpack]
            out.append(current)
        elif current is not None:
            current.append(unpack)
    return out

# Two pipelines emit a per-vertex V4-8 array and they are not the same array.
# The addresses are the microprogram's own, and the names are the instancing
# nodes' own — guessing from the format instead is what recorded a car's
# second morph target as prelit color.
COLOUR_VU_ADDRESS = 2           # pRGBA     (_PW2InstanceCode)
XYZ2ADC_VU_ADDRESS = 11         # pXYZ2ADC  (_RaceCarInstanceCode)

# Per-vertex normals. Both writers are known and both quantize to signed bytes:
#
#   _RaceCarInstanceCode      (0x001E0CC0)  pNormal, then pNormal2
#   _PW2InstanceCodeNormals   (0x001C7EE0)  pNormal, EGSPS2PipelineID 2 and 3
#
# Each writes `(char)(int)(component * 127.0)` into a de-interleaved group (see
# `_normals`). The addresses below are the ones the **recorded** chain in an
# asset uses, which is what this module ever sees: the car's five arrays tile an
# 18-qword group of four vertices, so they sit at 0, 4, 8, 11, 15 rather than at
# the consecutive 0..4 the runtime function names.
NORMAL_VU_ADDRESSES = (3, 8)
NORMAL2_VU_ADDRESS = 15

# **V4-8 only, deliberately.** Both writers that have been read quantize to
# signed bytes — `(char)(int)(component * 127.0)` — so reading one back is a
# divide by 127 and nothing else. Not 128; the engine's constant is 127.0.
#
# A V4-32 array also appears at address 8 and it is NOT claimed, because the
# same (format, address) demonstrably means two different things:
#
#   .pss props   15,968 vectors, every one exactly unit length
#   .rcx wheels  294,597 vectors, median magnitude 127.0
#
# One of those is a normal and the other is not, and nothing in the packet
# separates them. Reading the prop pipeline's instancing node would settle it;
# until then the address stays unmodelled rather than being decoded as whichever
# role happens to fit, which is the rule that kept a car's second morph target
# from being recorded as prelit color. See TODO T41.
NORMAL_FORMATS = ((4, 8),)
NORMAL_SCALE = 127.0

#: Generation 2/3 vehicles quantize their normals differently, and the chain
#: says so rather than a table: the block installs `STROW 0x47800000` — the
#: float `65536.0` — and `STMOD 0x11`, VIF offset mode, so an unsigned byte
#: `b` arrives in VU1 as the bit pattern `0x478000bb`, the float
#: `65536 + b/128`. The object header's `mrNormalShift` is `0x47800080`,
#: `65537.0` on 2,572 of 2,572 Burnout 3 objects and 3,511 of 3,511 Revenge
#: ones, and subtracting it gives
#:
#:     n = b / 128 - 1 = (b - 128) / 128
#:
#: `model.carencode` has written that quantizer since the vehicle writer
#: existed; this is the reader learning the same thing.
#:
#: **One element per vertex, not de-interleaved.** The Generation 0/1 arrays
#: pack four vertices' X, then four Y, then four Z (`_normals`); this one is
#: three bytes per vertex in vertex order, which is why it declares exactly
#: the position array's element count and the group arithmetic does not apply.
#:
#: Falsified rather than assumed: `(b - 128) / 128` over **280,898 vectors on
#: 24 retail cars of three titles** gives a median magnitude of **0.995** and
#: **100.00%** inside [0.9, 1.1]. A color has no reason to be unit length
#: under that arithmetic, and this array is unit length on every vector
#: measured.
GEN2_NORMAL_ADDRESS = 2
GEN2_NORMAL_FORMAT = (3, 8)
GEN2_NORMAL_BIAS = 128
GEN2_NORMAL_SCALE = 128.0

# Normals are stored **de-interleaved four vertices at a time**: one group of
# four vertices occupies `4 * components` bytes, holding all four vertices' X,
# then all four Y, then all four Z. The instancing node makes this explicit --
# vertex `i` of a group writes to `base + i`, `base + i + 4`, `base + i + 8`,
# and `base` advances by one qword per group of four.
#
# Two group strides exist because the two pipelines pack a different number of
# components: the world writes a fourth byte (the vertex alpha, clamped to
# 0x7f) and the car does not, which is why a 64-vertex car batch declares 48
# V4-8 elements while a 68-vertex world batch declares 68.
NORMAL_GROUP = 4

# The formats each companion role is known to use. Texture coordinates are the
# only role a format identifies on its own; the byte arrays all look alike and
# are separated by address.
UV_FORMATS = ((2, 32), (2, 16))
COLOUR_FORMATS = ((4, 8), (3, 8))
ADC_FORMATS = ((4, 8), (1, 8))

#: **Generation 2/3 cars carry their texture coordinates in the same array as
#: their deformation influence**, as a `V4-16` at VU1 address 1, and that array
#: is the reason a Burnout 3 or Revenge car decoded with no UVs at all for as
#: long as this module has read one. `UV_FORMATS` cannot see it — four
#: components, not two — so `_role` returned None and `Mesh.uvs` came back
#: empty on **18,945 of 18,945** body, part and wheel batches across the 67
#: retail Burnout 3 PS2 cars, which declare this signature and no other.
CAR_UV_FORMAT = (4, 16)
CAR_UV_VU_ADDRESS = 1

#: The array is grouped **four quadwords per four vertices**, and the four
#: phases are not alike:
#:
#:     phase 0   the UV pairs of the group's **even** vertices, 0 then 2
#:     phase 1   deformation influence A, lane k belonging to vertex k
#:     phase 2   the UV pairs of the group's **odd** vertices, 1 then 3
#:     phase 3   deformation influence B, lane k belonging to vertex k
#:
#: So a strip's two rails are stored apart: the even vertices' coordinates in
#: one quadword and the odd vertices' in another, two `u16` each.
#: `model.vehicledeform` already owned phases 1 and 3 — it converts the zone
#: byte — and named phases 0 and 2 *"a UV pair"* without reading them.
#:
#: **Three independent measurements pick this reading out of the alternatives**
#: (`GEN23_CAR_UV_LAYOUT.md`). Against the two that pair a vertex's `u` and `v`
#: within one quadword (`(q0[0], q0[1])` for vertex 0, vertex 1 in `q0`'s upper
#: lanes) or across the two (`(q0[k], q2[k])`):
#:
#:     reading                          seam exact   anisotropy   below 1.5
#:     u,v from one quadword, 0,1|2,3       16.4%        7.73         6.8%
#:     u from phase 0, v from phase 2       87.2%      149.59         0.6%
#:     **even in phase 0, odd in phase 2**  87.1%        2.03        30.8%
#:
#: *seam exact* is the fraction of the 8,460 batch boundaries where a
#: continuation batch repeats its predecessor's last two vertices and the
#: repeated UVs come back byte-identical; *anisotropy* is the median ratio of
#: the two singular values of each triangle's UV Jacobian over 101,931 body
#: triangles, which is 1.0 for a conformal map and unbounded for a scrambled
#: one. The picture agrees and is the reason to believe the numbers: rendered
#: through its own texture, `HSPCCAR20` comes out as the car its retail icon
#: shows and the other two readings do not.
#: Two group strides exist and the difference is deformation. A body or a body
#: part carries four quadwords per four vertices — UV, influence, UV,
#: influence — and a **wheel carries two**, both of them UV, because a wheel
#: does not deform and has no influence to state. Measured over the 67 retail
#: cars: stride 4 on 9,046 body and 6,174 body-part batches, stride 2 on 3,725
#: wheel batches, and no other value. The phase ranges say the same thing
#: without being told which role they came from — the UV phases run 0..12,288
#: and the influence phases 0..64,532, and a wheel's two phases both run
#: 0..5,111.
#:
#: So the UV quadwords are phase 0 and phase `stride // 2`, and the stride is
#: read from the array's own declared length rather than from the object's
#: role: `num // ceil(count / 4)`. That is the same construction `_normals`
#: uses for the same reason, and it is why one reader covers both.
UV_GROUP = 4
UV_STRIDES = (2, 4)

# A continuation batch repeats this many vertices from the batch before it.
STRIP_OVERLAP = 2

# GS PACKED XYZ2: bit 111 of the qword — bit 15 of the w field — is ADC.
ADC_BIT = 0x8000

# V2-16 texture coordinates are 12.4 fixed point; V2-32 are already float.
UV_FIXED_SCALE = 4096.0

#: **`normal2` was deliberately absent and that is why the damage pose could
#: not be modeled.** The layout table has named this array since the car
#: pipelines were first read, and it stayed unclaimed because `Batch` had no
#: slot — the module said so in a comment beside `_N2`. It has one now: a
#: second normal set is not a decode risk, it is the other half of a morph
#: target the file plainly carries.
Batch = collections.namedtuple("Batch",
                               "position uv colour xyz2adc normal normal2 "
                               "strip")
Batch.__new__.__defaults__ = (None, None)


def _normal_elements(count, components):
    """V4-8 elements a de-interleaved normal array declares for `count` verts.

    Groups of four, `components` qwords each. The rounding up is the engine's:
    `_PW2InstanceCodeNormals` computes its element count as `((n + 3) >> 2)`
    groups and emits `components` qwords per group, so a batch whose vertex
    count is not a multiple of four still pays for a whole final group.
    """
    return ((count + NORMAL_GROUP - 1) // NORMAL_GROUP) * components


def _role(unpack):
    """What one UNPACK is, from where the VIF sends it.

    Byte arrays cannot be told apart by format — a car's V4-8 is its second
    morph target and a world mesh's V4-8 is prelit color — so the address
    decides, and an address nobody has identified stays unmodelled rather than
    being read as whichever role happens to fit. That rule is what stopped a
    world mesh's V4-8 at address 216 and a car's `pXYZ2ADC` from both being
    recorded as color.
    """
    key = (unpack.components, unpack.width)
    if key in UV_FORMATS:
        return "uv"
    if unpack.addr == CAR_UV_VU_ADDRESS and key == CAR_UV_FORMAT:
        # The Generation 2/3 car array. Address *and* format, because a V2-32
        # at the same address is the world pipeline's ordinary UV pair and a
        # V4-16 elsewhere has not been identified.
        return "uv"
    if unpack.addr == COLOUR_VU_ADDRESS and key in COLOUR_FORMATS:
        # V3-8 is the same RGBA array with the alpha word left unwritten --
        # the VIF leaves w alone, and an opaque mesh saves a quarter of the
        # array. Blue still carries the ADC bit either way.
        return "colour"
    if unpack.addr == XYZ2ADC_VU_ADDRESS and key in ADC_FORMATS:
        # V1-8 is the same slot carrying the flag on its own, in the cars that
        # ship a single morph target — every `.rcf` main object.
        return "xyz2adc"
    if unpack.addr in NORMAL_VU_ADDRESSES and key in NORMAL_FORMATS:
        return "normal"
    return None


def batches(block, float_instanced_normals=False):
    """Group a walked `ps2dma.VifBlock`'s UNPACKs into per-batch records.

    **Position arrays are the ones the VIF writes to VU1 address 0.** That is a
    hardware fact rather than a heuristic, and it is what makes one rule cover
    every pipeline the project has met:

        car body     V3-32 -> 0    V2-16 -> 4    V4-8 -> 8, 11, 15
        car wheel    V4-32 -> 0    V2-32 -> 4    V4-32 -> 8
        car shadow   V4-32 -> 0
        world mesh   V3-32 -> 0    V2-32 -> 1    V4-8 -> 2
        instanced    V4-32 -> 0    V2-32 -> 1

    Those addresses are not arbitrary and are not a stride artifact: `STCYCL`
    declares a skipping write, so the car body's five arrays tile an 18-qword
    group holding four vertices (4 xyz + 4 uv + 3 normal + 4 xyz2adc + 3
    normal2), and `_RaceCarInstanceCode` names each destination in the same
    order. The group size is why the wheel's arrays land at 0/4/8 with a
    stride of 11 rather than following one another.

    Selecting positions by *format* instead cannot separate the car's V4-32
    shadow vertices from the V4-32 array at address 8 that is not per-vertex,
    and inflates the count past the file's own `mnNumVerticesInCar`.

    A batch claims the first uv / color / xyz2adc array that follows it before
    the next position array, and only if the element counts agree. A mismatch
    means the array is not one-qword-per-vertex: the car's `pNormal` at address
    8 packs four vertices' three signed bytes into three qwords, so it declares
    48 elements where there are 64 vertices. Those arrays stay unclaimed --
    normals are not decoded yet — and guessing there is how a decoder produces
    confident nonsense.
    """
    out = []
    for group in _split(block):
        current = {"position": group[0], "uv": None, "colour": None,
                   "xyz2adc": None, "normal": None, "normal2": None,
                   "strip": None}
        out.append(current)
        # **The batch's own shape decides, and only falls back to the
        # address-keyed rules for a pipeline the census has not seen.** A
        # layout hit is the strong case: it names every array positionally,
        # the way the instancing node wrote them, so a build that moved its
        # VU1 destinations decodes identically to one that did not.
        shape = signature(group)
        roles = LAYOUTS.get(shape)
        # The same V4-32@8 signature occurs on car wheels with a different
        # scale. Only the PSS lit-instance/prop caller may claim these as
        # float normals; the ordinary decoder keeps the ambiguous slot empty.
        if (float_instanced_normals and
                shape == ((0, 4, 32), (4, 2, 32), (8, 4, 32))):
            roles = (_P, _U, _N)
        for slot, unpack in enumerate(group[1:], start=1):
            role = roles[slot] if roles else _role(unpack)
            if role not in current or current[role] is not None:
                continue                # unclaimed, unknown, or already filled
            count = current["position"].num
            if role == "strip":
                # Sent by reference, so its count is rounded up to the qword.
                if not 0 <= unpack.num - count < 4:
                    continue
            elif role in ("normal", "normal2"):
                # Normals are the one companion array that is *not* one qword
                # per vertex, so they get their own agreement test: the element
                # count has to be a whole number of four-vertex groups of three
                # or four components. Anything else is a different array at the
                # same address and is left unclaimed, which is the rule that
                # kept `pNormal` out of the decode until its layout was known.
                #
                # The check stays even on a layout hit. A layout says what the
                # array *is*; the count says whether this batch's copy of it
                # has the shape the reader can walk, and a decoder that trusts
                # a table over the bytes in front of it is how a stride becomes
                # a constant again.
                if is_gen2_normal(unpack):
                    # One element per vertex; the four-vertex group arithmetic
                    # below is the Generation 0/1 packing and does not apply.
                    if unpack.num != count:
                        continue
                elif unpack.num not in (_normal_elements(count, 3),
                                        _normal_elements(count, 4)):
                    continue
            elif (role == "uv"
                  and (unpack.components, unpack.width) == CAR_UV_FORMAT):
                # The car's UV array is the other companion that is not one
                # element per vertex: four quadwords cover four vertices, so a
                # batch whose count is not a multiple of four still pays for a
                # whole final group. Same rule as the normals and for the same
                # reason — the table says what the array is, the count says
                # whether this copy of it has the shape the reader can walk.
                if car_uv_stride(unpack.num, count) is None:
                    continue
            elif unpack.num != count:
                continue
            current[role] = unpack
    return _drop_incomplete_tail([Batch(**b) for b in out])


def _drop_incomplete_tail(found):
    """Discard a trailing position upload that never became a packet.

    **A batch is what the microprogram draws, and an UNPACK on its own is not
    one.** RenderWare's PS2 pipeline uploads its clusters and then issues
    `ITOP`/`MSCNT`; a `.psw` resource entry is sized by an *allocation* rather
    than by the chain (`RwResEntry.size`, see `model.rwinstance`), so the walk
    can reach the head of a packet whose remaining clusters were never
    written. The result is a position array of plausible size holding whatever
    the arena last had there.

    **This is what the giant spikes were.** `EUM.PSW` unit 172 mesh 0 walks ten
    clean batches inside its unit's prism — x[537,791] y[-29,44] z[1985,2318]
    -- and then an eleventh of 11 vertices at x[-29,545] **y[-27,1548]**
    z[-371,2336], which Blender draws as a plane fanning across the world.

    The test is the block's **own** arithmetic, not a threshold: every other
    batch here carries a uv *and* a color, so one that carries neither is not
    the same kind of thing. Measured: **26 of 19,784 batches on `EUM.PSW`, 6 of
    11,356 on `EU2.PSW`, and 0 of 4,882 on Burnout 2's `APTL.PSW`** — and
    **every single one is the last batch of its block**, which is what a
    truncated tail has to look like.

    Deliberately narrow, because position-only batches are legitimate
    elsewhere: a car's shadow is a lone V4-32 and a single-morph car uploads
    its ADC flag as a lone V1-8. Requiring that the *rest of the block*
    disagrees means this can never fire on a block whose batches are all
    position-only.
    """
    if len(found) < 2:
        return found
    tail = found[-1]
    if tail.uv is not None or tail.colour is not None:
        return found
    if all(b.uv is not None and b.colour is not None for b in found[:-1]):
        return found[:-1]
    return found


def vertex_count(block):
    """Unique vertices the block encodes, after removing the strip overlap."""
    total = 0
    for i, batch in enumerate(batches(block)):
        total += batch.position.num - (STRIP_OVERLAP if i else 0)
    return max(total, 0)


def _floats(blob, endian, unpack):
    n = unpack.num * unpack.components
    return struct.unpack_from(endian + "%df" % n, blob, unpack.payload_offset)


def _positions(blob, endian, unpack):
    flat = _floats(blob, endian, unpack)
    step = unpack.components
    return [tuple(flat[i * step:i * step + 3]) for i in range(unpack.num)]


def car_uv_groups(count):
    """Groups of four vertices `count` vertices occupy, rounded up.

    The same rounding the normals pay: a 51-vertex batch pays for 13 groups.
    """
    return (count + UV_GROUP - 1) // UV_GROUP


def car_uv_stride(elements, count):
    """Quadwords per group this array declares, or None if it declares none.

    Read from the array itself, so a pipeline that carries UVs without
    influence — every wheel — decodes through the same path as one that
    carries both. See `UV_STRIDES`.
    """
    groups = car_uv_groups(count)
    if not groups or elements % groups:
        return None
    stride = elements // groups
    return stride if stride in UV_STRIDES else None


def car_uv_elements(count, stride=UV_GROUP):
    """`V4-16` elements a batch of `count` vertices declares at `stride`."""
    return car_uv_groups(count) * stride


def car_uv_lanes(vertex, stride=UV_GROUP):
    """`(quadword, lane)` where one vertex's UV pair sits in its own array.

    The pair occupies `lane` and `lane + 1` of `quadword`, both counted from
    the array's first element. **This is the whole of the layout arithmetic**
    and it is a pure function, so a writer can address the same two `u16` a
    reader took them from without re-deriving the grouping — which is how
    `model.vehicledeform` addresses the influence lanes beside them.
    """
    group, k = divmod(vertex, UV_GROUP)
    phase = 0 if k % 2 == 0 else stride // 2
    return stride * group + phase, 2 * (k // 2)


def _car_uvs(blob, endian, unpack, count):
    """The Generation 2/3 car array's texture coordinates, `count` of them.

    Unsigned 16-bit with 4096 = 1.0 — the same 12.4 fixed point the V2-16
    carries, and the `usn` bit on the UNPACK says so. Measured over the whole
    retail roster the words run 0..4096 inclusive on both lanes, which is what
    says the scale is right and not merely plausible.
    """
    stride = car_uv_stride(unpack.num, count)
    if stride is None:
        return []
    words = struct.unpack_from(endian + "%dH" % (4 * unpack.num), blob,
                               unpack.payload_offset)
    out = []
    for vertex in range(count):
        quad, lane = car_uv_lanes(vertex, stride)
        base = quad * 4 + lane
        if base + 1 >= len(words):
            # Cannot happen on the corpus — the array is `car_uv_elements`
            # quadwords by construction and `batches` checks it — and reading
            # past the array would invent a coordinate rather than report one.
            out.append((0.0, 0.0))
            continue
        out.append((words[base] / UV_FIXED_SCALE,
                    words[base + 1] / UV_FIXED_SCALE))
    return out


def _uvs(blob, endian, unpack, count=None):
    if (unpack.components, unpack.width) == CAR_UV_FORMAT:
        return _car_uvs(blob, endian, unpack,
                        unpack.num if count is None else count)
    if unpack.width == 32:
        flat = _floats(blob, endian, unpack)
        return [(flat[i * 2], flat[i * 2 + 1]) for i in range(unpack.num)]
    flat = struct.unpack_from(endian + "%dh" % (2 * unpack.num), blob,
                              unpack.payload_offset)
    return [(flat[i * 2] / UV_FIXED_SCALE, flat[i * 2 + 1] / UV_FIXED_SCALE)
            for i in range(unpack.num)]


#: The colour-decode convention `colour_array_carries_adc` states, by name.
#: `tools.trackexport` writes it into a track bundle's manifest
#: (`model.bundle.COLOUR_DECODE`) so the return path can tell a bundle whose
#: colors were decoded under this rule from one exported before it, when
#: blue's low bit was masked on every array (2026-12-12).
COLOUR_DECODE_CONVENTION = "blue-bit0-masked-on-adc-carrier-only"


def colour_array_carries_adc(batch, colour_carries_adc):
    """Whether `batch`'s color array holds the ADC flag in blue's low bit.

    **The one statement of the rule, for the decoder and the writer.**
    `build_mesh` masks blue's low bit only where this is True, and
    `model.dmaencode` carries the source bit only where this is True, so the
    writer carries exactly the bit the decode masks and authors every bit it
    reports. True needs all of: the world's pipeline packs ADC in its color
    arrays (`colour_carries_adc`, the caller's fact; see `adc_flags`), the
    array covers every vertex of the batch, and neither a V4-32 position nor
    a full `xyz2adc` companion carries the flag instead.
    """
    position, colour = batch.position, batch.colour
    if colour is None or not colour_carries_adc:
        return False
    if colour.num != position.num:
        return False
    if position.components == 4 and position.width == 32:
        return False
    companion = getattr(batch, "xyz2adc", None)
    return not (companion is not None and companion.num == position.num)


def _colours(blob, unpack, *, carries_adc=True):
    """Prelit RGBA. A V3-8 array carries no alpha; 0x80 is RenderWare's full.

    When this array carries ADC, blue's low bit is a flag rather than
    lighting data. Preserve it when another stream carries ADC or the caller
    explicitly declares that colors do not carry it.
    """
    n = unpack.components
    raw = blob[unpack.payload_offset:unpack.payload_offset + n * unpack.num]
    out = []
    for i in range(unpack.num):
        px = list(raw[i * n:i * n + n])
        if carries_adc and len(px) > 2:
            px[2] &= ~1
        while len(px) < 4:
            px.append(0x80)
        out.append(tuple(px))
    return out


def is_gen2_normal(unpack):
    """Is this UNPACK the Generation 2/3 vehicle's biased normal array?

    Address **and** format, the same rule `CAR_UV_FORMAT` uses one address
    along: address 2 alone is the world pipeline's prelit color and would
    claim it.
    """
    return (unpack.addr == GEN2_NORMAL_ADDRESS
            and (unpack.components, unpack.width) == GEN2_NORMAL_FORMAT)


def _normals(blob, unpack, count, endian="<"):
    """De-interleaved signed-byte normals → `count` unit vectors.

    The layout is `_PW2InstanceCodeNormals`'s own, read straight off its write
    loop (Aug 5 `0x001C7EE0`): for each group of four vertices it takes a base
    pointer, writes vertex `i`'s three components at `base + i`, `base + i + 4`
    and `base + i + 8`, then advances the base by one qword. So a group is four
    vertices' X, then four Y, then four Z — and, in the world pipeline only, a
    fourth run holding the vertex alpha.

    The component stride is therefore always 4 bytes and the *group* stride is
    what distinguishes the two pipelines. It is derived from the array's own
    declared size rather than from which address it arrived at, so a pipeline
    nobody has read yet decodes correctly if it uses either packing.

    Scale is `/ 127.0` because the engine writes `(char)(int)(x * 127.0)`.
    Values are **not** re-normalized: a normal that does not come back to unit
    length is evidence about the decode, and dividing by its own magnitude
    would destroy exactly that evidence.
    """
    if is_gen2_normal(unpack):
        # Three bytes per vertex, in vertex order, biased. See
        # `GEN2_NORMAL_ADDRESS`.
        out = []
        for i in range(count):
            o = unpack.payload_offset + i * 3
            out.append(tuple((blob[o + c] - GEN2_NORMAL_BIAS)
                             / GEN2_NORMAL_SCALE for c in range(3)))
        return out
    groups = max((count + NORMAL_GROUP - 1) // NORMAL_GROUP, 1)
    element = unpack.components * unpack.width // 8     # 4 (V4-8), 16 (V4-32)
    stride = (unpack.num * element) // groups           # bytes per group
    out = []
    for group in range(groups):
        base = unpack.payload_offset + group * stride
        if unpack.width == 32:
            rows = [struct.unpack_from(endian + "4f", blob, base + c * element) for c in range(3)]
        else:
            rows = [[_BYTE_NORMAL[b] for b in blob[base + c * element:base + c * element + NORMAL_GROUP]]
                    for c in range(3)]
        out.extend(zip(*rows))
    return out[:count]


def _signed(byte):
    return byte - 256 if byte > 127 else byte


#: `_signed(byte) / NORMAL_SCALE` for every byte. A track decodes them by the
#: hundred thousand.
_BYTE_NORMAL = tuple(_signed(byte) / NORMAL_SCALE for byte in range(256))


def _signed_normals(blob, unpack, count):
    """Three signed bytes a vertex, in vertex order: Burnout 1's vehicles.

    Unit length under `/ 127` within 0.05 on every vector of the race cars of
    seven PS2 builds, and no color has a reason to be.
    """
    flat = struct.unpack_from("%db" % (3 * count), blob, unpack.payload_offset)
    return [tuple(v / NORMAL_SCALE for v in flat[i:i + 3])
            for i in range(0, 3 * count, 3)]


#: The engine's own quantizer for both byte-packed arrays, and the *only*
#: float constants in `_RaceCarInstanceCode` besides the UV scale: `lui 0x42FE`
#: at `0x001E15EC` (and `0xC2FE` for the negative clamp). Not 128 — the same
#: 127.0 the normals use, and it is a clamp bound as well as a multiplier.
MORPH_SCALE = 127.0
MORPH_CLAMP = 127


def morph_deltas(blob, batch, endian="<"):
    """The second morph target's per-vertex position delta, as signed bytes.

    **This is the damage model, and `adc_flags` was reading one byte of it.**
    `pXYZ2ADC` is four bytes per vertex: three signed components of
    `(target2 - target1) * 127.0`, truncated and clamped, then the ADC
    kick-suppression flag. `_RaceCarInstanceCode` at `0x001E1624` subtracts
    `RpMorphTarget[0].verts` from `[1].verts` (both at member `+20`), scales,
    clamps against `+-127.0` and stores three `sb`.

    Returns `[]` for a batch whose `xyz2adc` array is the V1-8 form — a car
    with a single morph target has nothing to put in the first three bytes, so
    the flag travels alone and there is no delta to read. **That is an absence
    of damage data, not a decode failure**, and every `.rcf` main object is in
    that state.
    """
    u = batch.xyz2adc
    if u is None or u.components != 4 or u.num != batch.position.num:
        return []
    off = u.payload_offset
    raw = blob[off:off + 4 * u.num]
    if len(raw) < 4 * u.num:
        return []
    return [tuple(_signed(raw[i * 4 + c]) for c in range(3))
            for i in range(u.num)]


def morph_normal_deltas(blob, batch, unpack, endian="<"):
    """The second morph target's per-vertex NORMAL delta, as signed bytes.

    Same arithmetic one member along: `0x001E1798` reads `RpMorphTarget` `+24`
    (`normals`) from both targets, subtracts, scales by 127.0 and stores
    de-interleaved exactly like `pNormal`.

    **Zero on all 3,419,512 bytes of the PS2 corpus** — Criterion's exporter
    emitted no normal deltas on any shipped car. Read anyway, because "the
    array is always zero" is a fact about the content and a writer still has to
    emit it, at a length the format fixes at `ceil(n/4) * 3` elements.
    """
    if unpack is None:
        return []
    count = batch.position.num
    out = []
    groups = max((count + NORMAL_GROUP - 1) // NORMAL_GROUP, 1)
    element = unpack.components * unpack.width // 8
    stride = (unpack.num * element) // groups
    for i in range(count):
        group, k = divmod(i, NORMAL_GROUP)
        base = unpack.payload_offset + group * stride
        out.append(tuple(_signed(blob[base + c * element + k])
                         for c in range(3)))
    return out


def adc_flags(blob, batch, endian="<", colour_carries_adc=True):
    """Per-vertex kick suppression for one batch: True = do not draw.

    Where the flag lives depends on which array the pipeline had spare, and
    every case here is named by the function that writes it (see the module
    docstring). The order matters: a V4-32 position carries the bit itself, so
    it is asked first and a companion array is never consulted for a pipeline
    that does not need one.

    A pipeline with no known carrier returns all-False rather than guessing.
    That is the honest answer — such a mesh still stitches its strips with
    degenerate triangles, which `build_mesh` drops on its own.

    **`colour_carries_adc` is a fact about the instancing pipeline, and the
    caller is the only one who knows it.** Packing the flag into the color
    array's third byte is *Criterion's* convention, written by
    `_PW2InstanceCode*`; the builds state which of them does it. Burnout 2's
    DWARF declares five such functions (`_PW2InstanceCode`, `...Glass`,
    `...Water`, `...Normals`, `...LineList`) and **Burnout 1's declares none** --
    Generation 0's world geometry is instanced by RenderWare's stock
    `RpMeshPS2AllInstanceCallBack`, which both builds also carry.

    Reading a color array that does not carry the flag is not a small error:
    the low bit of a blue channel is very close to a coin toss, and it measured
    **53.8% set** on Generation 0 against Burnout 2's real 19.8%, discarding
    two thirds of the triangles. The tell was the number itself — an ADC rate
    near one half is noise, not geometry.

    So this is not a title branch. It is the same shape as
    `model.collision`'s `pointer_base`: one parameter naming a property of the
    data, defaulted to the case that was measured first.
    """
    u = batch.position
    if u.components == 4 and u.width == 32:
        words = struct.unpack_from(endian + "%dI" % (u.num * 4), blob,
                                   u.payload_offset)
        return [bool(words[i * 4 + 3] & ADC_BIT) for i in range(u.num)]
    if batch.strip is not None:
        at = batch.strip.payload_offset + 3
        return [bool(f) for f in blob[at:at + 4 * u.num:4]]
    if batch.xyz2adc is not None and batch.xyz2adc.num == u.num:
        step = batch.xyz2adc.components
        off = batch.xyz2adc.payload_offset
        raw = blob[off:off + step * u.num]
        return [bool(raw[i * step + step - 1]) for i in range(u.num)]
    if (colour_carries_adc and batch.colour is not None
            and batch.colour.num == u.num):
        # The stride is the array's own component count, not four. Two of the
        # five PrelitWorld2 instancing nodes emit a *three*-byte color array --
        # the Aug 5 DWARF names their destination `pRGB` rather than `pRGBA`
        # (`_PW2InstanceCodeGlass` 0x001C6B90, `_PW2InstanceCodeWater`
        # 0x001C74A0) — and 23.7% of `.psw` color batches are V3-8. At a fixed
        # stride of four, a V3-8 array's flag read lands on a *different*
        # vertex's red or green byte, so restarts are both missed and invented.
        # `_colours()` in this module already indexes by `components`; this used
        # to be the one place that disagreed with it about the same array.
        step = batch.colour.components
        off = batch.colour.payload_offset
        raw = blob[off:off + step * u.num]
        if len(raw) < step * u.num or step < 3:
            return [False] * u.num
        return [bool(raw[i * step + 2] & 1) for i in range(u.num)]
    return [False] * u.num


#: The Generation 2/3 vehicle batch, by the three arrays it declares:
#: `V4-32` to VU 0, `V3-8` to VU 2, `V4-16` to VU 1. 18,945 of 18,945 batches
#: across the 67 retail Burnout 3 vehicles, and the same on Revenge and
#: Dominator.
CAR_BATCH_SIGNATURE = ((0, 4, 32), (2, 3, 8), (1, 4, 16))


def adc_ends_strip(block):
    """Whether a suppressed kick ends the winding run in this pipeline.

    **It does in Generation 0/1 and it does not in Generation 2/3, and the
    difference is measured on each family's own normals rather than assumed.**

    `.tra` settled the first: over every LOD-0 body, flying piece and wheel of
    the twelve PS2 Burnout 2 libraries, 377,160 faces, the rule that restarts
    the parity at a suppressed kick reverses **0.01%** and the rule that
    alternates on the vertex's index reverses 47.68%.

    The Generation 2/3 vehicle is the other way round, on its own oracle — the
    `V3-8` at VU address 2, which is a **per-vertex normal** (unit length under
    `(b - 128) / 128` on 6,088 of 6,088 vectors, and agreeing with the face
    normal at a median dot of 0.971). Over 85,858 faces of twelve retail
    Burnout 3 vehicles:

        restart at a suppressed kick   **49.72% reversed** — chance
        alternate on the index          27.93%

    So the strip runs *through* a suppressed kick here: the ADC bit suppresses
    the draw and the alternation continues. Selected by the batch signature,
    which is the pipeline the file declares, and never by which title the bytes
    came from.
    """
    # **Ask the BATCHES, not the block.** This used to compute
    # `signature(block.unpacks)` — the whole block's UNPACKs concatenated --
    # and compare it against a three-element batch signature, so it could only
    # ever match a block that happened to hold exactly one batch. Every
    # multi-batch Generation 2/3 vehicle block therefore took the Generation
    # 0/1 answer, silently, while the docstring above described the correct
    # one. A predicate that can only fire on the degenerate case is a
    # predicate that never fires.
    for group in _split(block):
        if signature(group) == CAR_BATCH_SIGNATURE:
            return False
    return True


def _batch_phase(verts, norms, pending):
    """Which of the two alternating phases this batch starts on: 0 or 1.

    **The parity within a batch is settled and its starting phase is not.**
    Alternation on the face's index inside the batch leaves **99.2% of 1,528
    Generation 2/3 vehicle batches internally consistent** with their own
    stored normals — so the strip is read correctly — while the phase itself
    splits 1,154 even against 374 odd. No field predicts it: `always even`
    scores 75.5%, carrying the previous batch's phase 85.8%, cumulative kicks
    74.2%, the vertex count 51.0%, and none of those is a rule.

    That is the shape of a quantity **nothing reads**. The PlayStation 2's GS
    performs no facing test, so a backface cull must be VU-side, and no VU
    microprogram in any PlayStation 2 Burnout executable computes a triangle's
    geometric normal: `OPMULA`/`OPMSUB` — the only cross product VU has --
    occurs **0 times in 77,298 instructions across the 163 Generation 2/3
    programs of six builds**, against **2 hits in Generation 0/1's 135
    programs with the same scanner**, which is what says the scan can find one.
    Zero instruction slots are undecoded in any of the nine builds, so the
    absence is not an absence inside bytes nobody read. A facing nothing consumes is a
    facing the exporter had no reason to be consistent about.

    *Note of 2026-12-11.* That argument is about the Generation 2/3
    **vehicle**, and the scan bounds `OPMULA`/`OPMSUB` only. An external
    native port reports a facing test in the Burnout 3 track programs (VU1
    `0x0046F0D0`) that needs neither opcode; it is not re-derived here. What
    is measured is that the *world's* faces are consistent under the
    run-through rule (`build_mesh`), which a facing nothing reads would not
    predict.

    So the phase is **derived from the file** rather than guessed: the normals
    are in the file, they are what the renderer lights with, and the phase that
    agrees with more of them is the one that draws this surface the right way
    out. A batch with no normals keeps phase 0, which is what it did before,
    so every Generation 0/1 pipeline is untouched.

    This is a decode decision and it changes no file's bytes: nothing in this
    SDK re-encodes `Mesh.triangles` into a chain, and `model.carencode` emits
    even-length batches at phase 0 by construction, so an authored car does not
    depend on it.
    """
    if not pending or len(norms) < len(verts):
        return 0
    agree = disagree = 0
    half = len(pending) // 2
    for a, b, c, parity in pending:
        pa, pb, pc = verts[a], verts[b], verts[c]
        ux, uy, uz = pb[0] - pa[0], pb[1] - pa[1], pb[2] - pa[2]
        wx, wy, wz = pc[0] - pa[0], pc[1] - pa[1], pc[2] - pa[2]
        gx = uy * wz - uz * wy
        gy = uz * wx - ux * wz
        gz = ux * wy - uy * wx
        na, nb, nc = norms[a], norms[b], norms[c]
        sx, sy, sz = (na[0] + nb[0] + nc[0], na[1] + nb[1] + nc[1],
                      na[2] + nb[2] + nc[2])
        d = gx * sx + gy * sy + gz * sz
        if d == 0.0:
            continue
        # parity 1 reverses the face, so it agrees when the raw dot is negative
        if (d < 0) == bool(parity):
            agree += 1
            if agree > half:
                return 0
        else:
            disagree += 1
            if disagree > half:
                return 1
    return 1 if disagree > agree else 0


def build_mesh(blob, block, endian="<", name="mesh", materials=(),
               colour_carries_adc=True, float_instanced_normals=False,
               ends_strip=None, lit=False):
    """A walked DMA block → one `mesh.Mesh`, triangulating the strips.

    `lit` is the caller's word that this is a Burnout 1 vehicle, whose V3-8 at
    address 2 is a normal in signed bytes. The world pipelines put prelit
    color there, and nothing in a one-pose packet tells the two apart.

    The whole block is **one** strip. A continuation batch's first two
    vertices are the previous batch's last two, so they are addressed rather
    than appended — which both keeps the vertex count the file states and
    emits the two triangles that span the seam.

    Two things stop a triangle being drawn, and the engine uses both. A vertex
    with its `ADC` flag set suppresses the kick (`adc_flags`); and a strip that
    was stitched the old way repeats a vertex, leaving a zero-area triangle
    that is dropped rather than exported as a face.

    **Winding parity restarts where the strip does, and the strip restarts
    inside a batch.** This used to alternate on `i`, the vertex's position
    within its batch, on the reasoning that the microprogram restarts the
    primitive at every `MSCNT`. Half of that is right — a batch which does not
    repeat its predecessor's last pair genuinely begins a new strip — and the
    other half missed the cut Criterion's exporter actually uses: **a suppressed
    kick ends a sub-strip**, and the triangle after it is the first of the next
    one, so its parity is even again whatever `i` happens to be.

    `.tra` is where this was measurable, because a traffic vehicle is *lit* and
    therefore carries per-vertex normals — an oracle the prelit worlds and cars
    do not have. Comparing each decoded face's winding against the average of
    its own three stored normals, over every LOD-0 body, flying piece and wheel
    of the twelve PS2 Burnout 2 libraries:

        alternating on `i` (the old rule)     47.68% of 377,160 faces reversed
        parity restarts at a suppressed kick   3.96%
        ... and carried across a repeated seam 0.01%   (2 of 31,370 on retail)

    So the rule is: parity counts kicks since the last suppressed one; a batch
    that repeats its predecessor's last pair continues that count, and one that
    does not resets it. Nothing else changed, and the run/reset variants that
    also reset on a *degenerate* stitch score 21.58% — the measure discriminates
    in both directions, which is what says it is the strip and not a fudge.

    **Generation 2/3 world meshes run through, and the caller says so**
    (2026-12-11). `ends_strip` overrides the batch-signature answer of
    `adc_ends_strip`, which recognizes the Generation 2/3 *vehicle* only.
    `gen2track` passes False: on its world meshes the restart rule leaves
    near-horizontal faces pointing up at chance, and running the parity
    through a suppressed kick does not. Share of faces within 18 degrees of
    horizontal whose oriented normal points up, every held route of one retail
    PS2 build each (*observed*):

        Burnout 3  SLUS-21050  36 routes  2,376,062 faces  50.27% / 87.15%
        Revenge    SLUS-21242  37 routes  1,698,892 faces  50.36% / 82.57%
        Dominator  SLUS-21596  26 routes  1,046,907 faces  45.80% / 85.45%

    Alternating on the vertex's index inside its batch scores the same to the
    fourth digit (the two differ on 7,328 of 5,735,475 Burnout 3 triangles),
    so this oracle does not separate those two; run-through is kept because it
    is the rule the Generation 2/3 vehicle already measured. First reported
    by an external native port's documentation and re-measured here on held
    bytes.

    The Generation 0/1 `.psw` world does not separate the rules at all: on
    every held world of Burnout 2 retail (30 files, 1,332,378 ground faces,
    1,089,566 suppressed kicks) and Burnout 1 retail (16 files, 671,998 faces,
    no suppressed kick) the three rules give the same triangles, 87.07% and
    82.43% up. So its worlds were never affected, and the restart rule there
    rests on the `.tra` normals alone.

    Winding is export-only: no writer in this SDK re-encodes `Mesh.triangles`
    into a chain, so this changes what Blender and glTF see and no file's bytes.
    """
    from . import mesh as mesh_mod

    if ends_strip is None:
        ends_strip = adc_ends_strip(block)
    verts, uvs, colours, norms, tris = [], [], [], [], []
    # The damaged pose, accumulated in the same order and with the same seam
    # skipping as `verts`. Kept as the stored signed bytes as well as an
    # absolute pose — see `model.mesh.MorphTarget`.
    deltas, ndeltas = [], []
    # Kicks since the strip last restarted. `run % 2` is the winding parity;
    # see the docstring for why it is not `i % 2`.
    run = 0
    draw_batches=[]
    for index, batch in enumerate(
            batches(block, float_instanced_normals=float_instanced_normals)):
        triangle_start=len(tris)
        if (lit and batch.normal is None and batch.colour is not None
                and batch.colour.components == 3):
            batch = batch._replace(normal=batch.colour, colour=None)
        pts = _positions(blob, endian, batch.position)
        # Whether a continuation batch repeats its predecessor's last two
        # vertices is a property of the *exporter*, not of the hardware:
        # `_PW2InstanceCode` advances `indexOffset` by 78 while uploading 80
        # (Aug 5 0x001C8954/0x001C89D4), and the GS restarts the strip at every
        # `MSCNT` regardless — so a batch that does not repeat simply begins a
        # new strip, and the engine draws it correctly either way. 164 of the
        # corpus's 49,285 `.psw` seams do not repeat; stepping back over a pair
        # that is not there merges two unrelated vertices and fabricates faces.
        # So test the repeat instead of assuming it.
        skip = (STRIP_OVERLAP
                if index and len(verts) >= STRIP_OVERLAP
                and verts[-STRIP_OVERLAP:] == list(pts[:STRIP_OVERLAP])
                else 0)
        adc = adc_flags(blob, batch, endian, colour_carries_adc)
        # The repeated pair is already in `verts`; `base` steps back over it so
        # the strip's indices stay continuous across the seam.
        base = len(verts) - skip
        verts.extend(pts[skip:])
        if batch.uv is not None:
            uvs.extend(_uvs(blob, endian, batch.uv,
                            batch.position.num)[skip:])
        if batch.colour is not None:
            colours.extend(_colours(
                blob, batch.colour,
                carries_adc=colour_array_carries_adc(
                    batch, colour_carries_adc))[skip:])
        if batch.normal is not None:
            norms.extend((_signed_normals(blob, batch.normal, len(pts))
                          if batch.strip is not None or lit else
                          _normals(blob, batch.normal, len(pts),
                                   endian))[skip:])
        d = morph_deltas(blob, batch, endian)
        if d:
            deltas.extend(d[skip:])
            ndeltas.extend(morph_normal_deltas(blob, batch, batch.normal2,
                                               endian)[skip:])
        # A batch that repeats its predecessor's last pair continues that
        # strip, so it continues its parity; one that does not begins a new
        # strip at even parity.
        if not skip:
            run = 0
        pending = []
        for i in range(len(pts) - 2):
            if adc[i + 2]:
                if ends_strip:
                    run = 0                 # kick suppressed: the strip ends
                else:
                    run += 1                # … or it runs through; see
                                            # `adc_ends_strip`
                continue
            a, b, c = base + i, base + i + 1, base + i + 2
            parity = run % 2
            # A degenerate stitch still consumes a kick, so the parity advances
            # through it. Resetting here instead scores 21.58% reversed against
            # this rule's 0.01%, which is the falsifier for that variant.
            run += 1
            if verts[a] == verts[b] or verts[b] == verts[c] \
                    or verts[a] == verts[c]:
                continue                    # degenerate stitch, not a face
            pending.append((a, b, c, parity))
        # **The phase is derived from the normals where the file carries
        # them.** See `_batch_phase`: within a batch the alternation is
        # settled, and which of the two phases the batch starts on is a
        # quantity nothing in the engine reads.
        flip = (_batch_phase(verts, norms, pending)
                if batch.normal is not None else 0)
        for a, b, c, parity in pending:
            if parity ^ flip:
                tris.append(mesh_mod.Triangle(a, c, b, 0))
            else:
                tris.append(mesh_mod.Triangle(a, b, c, 0))
        draw_batches.append((triangle_start,len(tris)-triangle_start))
    # A mesh only carries normals if *every* batch supplied them: a partial
    # array would silently misalign against the vertex list, and half a normal
    # set is worse than none in a file that exists to be a reference.
    normals = norms if len(norms) == len(verts) else []
    return mesh_mod.Mesh(name=name, vertices=verts, triangles=tris,
                         normals=normals,
                         uvs=[uvs] if uvs else [],
                         colors=colours, color_unity=128.0, color_interpolation="screen",
                         draw_batches=draw_batches,
                         materials=list(materials),
                         morph_targets=_morph_targets(verts, normals,
                                                      deltas, ndeltas))


def _morph_targets(verts, normals, deltas, ndeltas):
    """`[base, damaged]`, or `[]` when this mesh has a single pose.

    The same all-or-nothing rule the normals follow: a delta list that does not
    cover every vertex would misalign silently, and half a damage pose is worse
    than none. **A car with one morph target legitimately produces `[]`** --
    every `.rcf` main object, every wheel, every shadow — so an empty list
    here says *"one pose"*, not *"the decode failed"*.

    Index 0 mirrors `vertices` by `model.mesh`'s convention. Index 1 carries
    both forms: the absolute pose every consumer can read, and the stored
    signed bytes a writer must re-emit.
    """
    from . import mesh as mesh_mod
    if not deltas or len(deltas) != len(verts):
        return []
    damaged = [(verts[i][0] + deltas[i][0] / MORPH_SCALE,
                verts[i][1] + deltas[i][1] / MORPH_SCALE,
                verts[i][2] + deltas[i][2] / MORPH_SCALE)
               for i in range(len(verts))]
    if normals and len(ndeltas) == len(normals):
        dn = [(normals[i][0] + ndeltas[i][0] / MORPH_SCALE,
               normals[i][1] + ndeltas[i][1] / MORPH_SCALE,
               normals[i][2] + ndeltas[i][2] / MORPH_SCALE)
              for i in range(len(normals))]
    else:
        dn, ndeltas = [], []
    return [mesh_mod.MorphTarget(None, verts, normals),
            mesh_mod.MorphTarget(None, damaged, dn, tuple(deltas),
                                 tuple(ndeltas))]


def describe(block):
    """One line naming what a block's arrays are, for outlines and dumps."""
    seen = collections.OrderedDict()
    for group in _split(block):
        roles = LAYOUTS.get(signature(group))
        for slot, unpack in enumerate(group):
            role = roles[slot] if roles else (
                "position" if unpack.addr == POSITION_VU_ADDRESS
                else _role(unpack))
            key = "V%d-%d" % (unpack.components, unpack.width)
            label = "%s %s@%d" % (key, role or "unmodelled", unpack.addr)
            seen[label] = seen.get(label, 0) + unpack.num
    return ", ".join("%s x%d" % (k, v) for k, v in seen.items())
