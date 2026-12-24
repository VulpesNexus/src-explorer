"""srcsdk.model.xboxmaterial — what an Xbox Burnout 2 `PSSMaterial` tells the
graphics chip to do with alpha, depth, and back faces.

The Xbox record states no blend or test register. It states `mxProperties`, and
the executable turns that word into Direct3D state. `STATES` is that decision
chain, and `state_for` applies it.

Where it was read [observed, retail NTSC-U `default.xbe`]
--------------------------------------------------------
The world renderer calls 0x0008D1A0 once per material slot. It indexes
`mpMaterials` by 52 bytes, reads `mxProperties` at +16, and tests the masks
below in this order; the first that intersects decides. Each branch writes the
same few render states: ALPHATESTENABLE (0x3C), ALPHAREF (0x3D), ALPHAFUNC
(0x3A, always 0x204 = GREATER), ALPHABLENDENABLE (0x3B), SRCBLEND and DESTBLEND
(always 0x302 SRCALPHA and 0x303 INVSRCALPHA), and the first texture stage's
ALPHAOP with its two arguments. The color operation is MODULATE2X on every
textured branch, which is `xboxmesh.COLOUR_UNITY`.

Independent of the chain, 0x08000000 turns depth writes off and 0x0006B000 turns
back-face culling off.

The alpha operand called *diffuse* is not the vertex color's alpha. The vertex
programs write `oD0.w` from constant c[4] (programs 0x0033E160, 0x0033E300), and
the world pipelines load that constant with the material's float at +4 times
1/128 (0x000C2FAD, 0x000C500E, 0x000C51EE, 0x000C53CF, 0x000C55BD). That float
is `mlAlpha1`'s FIX: paired by texture name and properties with the PlayStation
2 worlds of the same 30 tracks, it equals the FIX byte on 4,425 of 4,429
materials, and the four that differ are one surface, CTYL's and CTYS's `ocean`,
authored at 89.6 here and 64 there [observed]. For a placed object the constant
is the distance fade, 1.0 up close.

How it was checked [decoded]
----------------------------
The function was executed instruction by instruction, outside the console, on
the 46 distinct (properties, alpha) pairs of the 90 held static worlds and on
305 made-up words: the blend, the test and its reference, the alpha operation,
the depth write, and the culling it leaves behind equal this module's on 351 of
351. Against the PlayStation 2 registers of the same tracks, the two platforms
agree on which materials are opaque, cut out, or blended, with one class apart:
a cut-out (0x20000000) whose alpha is below 128 blends on PlayStation 2 and is
only tested on Xbox.

Stdlib-only. Reads no file.
"""
import collections

#: `gain` multiplies the texture's alpha before it is used; 0 means the texture's
#: alpha is not read at all. `diffuse` says whether the material's own alpha
#: (`+4 / 128`) takes part. `reference` is the alpha test's, or None for no test.
AlphaState = collections.namedtuple(
    "AlphaState", "blend reference gain diffuse")

_OPAQUE = AlphaState(False, None, 0, False)

#: The chain, in the executable's order. The last entry blends only when the
#: material's alpha is below unity.
STATES = (
    (0x87000000, _OPAQUE),
    (0x20400000, AlphaState(False, 0x04, 1, False)),
    (0x40800000, AlphaState(True, None, 0, True)),
    (0x10200000, AlphaState(True, 0xC0, 1, True)),
    (0x08004A00, AlphaState(True, 0x04, 1, True)),
    (0x00040000, AlphaState(True, 0xC0, 4, True)),
    (0x00001000, AlphaState(True, None, 2, True)),
    (0x00002000, AlphaState(True, None, 0, True)),
    (0x00008000, AlphaState(True, None, 0, True)),
    (0x00180000, AlphaState(True, None, 0, True)),
)

#: Blends only when the material's alpha is below `ALPHA_UNITY` (0x0008DA0F).
FADED_ONLY = 0x00180000

NO_DEPTH_WRITE = 0x08000000
NO_CULL = 0x0006B000

#: The material's own alpha at +4 is 0..128, the PlayStation 2 scale.
ALPHA_UNITY = 128.0

#: The alpha reference the instance draw replaces 0xC0 with when the object is
#: near: `int(70 * fade) + 70` (0x000C3A82..0x000C3B46), 140 at full fade.
NEAR_INSTANCE_REFERENCE = 140

#: The arrays whose objects are placed and fade with distance.
PLACED_BITS = 0x00043000


def state_for(properties, alpha=ALPHA_UNITY):
    """The `AlphaState` the executable selects, or None when no mask matches."""
    for mask, state in STATES:
        if properties & mask:
            if mask == FADED_ONLY and alpha >= ALPHA_UNITY:
                return _OPAQUE
            return state
    return None


def transparency(properties, alpha=ALPHA_UNITY):
    """`(mode, cutoff)` in glTF's words, or `(None, None)` for no match.

    `mode` is `"OPAQUE"`, `"MASK"`, or `"BLEND"`; `cutoff` is the smallest
    texture alpha drawn, as a 0..1 fraction, or None.

    Two classes blend in name and cut out in effect, and they are reported as
    cut-outs: an instance (0x00040000) reads four times the texture's alpha and
    drops what stays at or under its reference, and a lit instance or prop
    (0x00001000) reads twice the alpha. Both reach full coverage at a quarter
    and a half of the texture's range. The PlayStation 2 twin of every one of
    them is a plain cut-out. The cut-off is the alpha test's where there is one
    and half coverage where there is not.
    """
    state = state_for(properties, alpha)
    if state is None:
        return None, None
    unit = min(1.0, max(0.0, alpha / ALPHA_UNITY)) if state.diffuse else 1.0
    placed = bool(properties & PLACED_BITS)
    if placed:
        unit = 1.0                      # the constant is the fade, 1.0 up close
    cutoff = None
    if state.reference is not None and state.gain:
        reference = (NEAR_INSTANCE_REFERENCE if state.gain == 4
                     else state.reference)
        scale = state.gain * unit
        cutoff = (min(255, int(reference / scale) + 1) / 255.0 if scale
                  else 1.0)
    if not state.blend:
        return ("MASK", cutoff) if cutoff is not None else ("OPAQUE", None)
    if placed:
        if not state.gain:
            return "OPAQUE", None
        return "MASK", cutoff if cutoff is not None else 0.5 / state.gain
    return "BLEND", cutoff


def opacity(properties, alpha=ALPHA_UNITY):
    """The material's own opacity in 0..128, or None where it is unity.

    What makes glass, water, and wet road see-through: their texture carries no
    transparency and the blend reads this one number.
    """
    state = state_for(properties, alpha)
    if (state is None or not state.blend or not state.diffuse
            or properties & PLACED_BITS or not 0.0 <= alpha < ALPHA_UNITY):
        return None
    return float(alpha)


def reads_texture_alpha(properties, alpha=ALPHA_UNITY):
    """Whether the texture's alpha takes part at all; False for glass, whose
    picture is opaque and whose opacity is the material's one number."""
    state = state_for(properties, alpha)
    return state is None or bool(state.gain)


def writes_depth(properties):
    return not properties & NO_DEPTH_WRITE


def culls_back_faces(properties):
    return not properties & NO_CULL
