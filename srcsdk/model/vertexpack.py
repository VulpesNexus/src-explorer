"""
srcsdk.model.vertexpack — authored floats to the exact PS2 packed arrays.

The last stage of the generating vehicle pipeline, and the one place where a
number changes value. Everything here is the **inverse of a decoder in
`model.ps2mesh`**, and the decoder is the authority: where the engine's own
arithmetic is known, it is reproduced even when a different rounding would give
a smaller error.

    float attribute -> scale -> round/truncate -> clamp -> packed int

Each quantizer below states all four steps and where the rule was measured.

## The rules, and which of them truncate

| attribute | packed | scale | rounding | clamp |
|---|---|--:|---|---|
| position | `V3_32` / `V4_32` | 1 | none (float32) | none |
| uv | `V2_16` | 4096 | **round** | s16 |
| normal | `V4_8` de-interleaved | 127 | **truncate** | +-127 |
| morph delta | `V4_8` `pXYZ2ADC` b0-2 | 127 | **truncate** | +-127 |
| morph normal delta | `V4_8` de-interleaved | 127 | **truncate** | +-127 |
| ADC | last byte of the element | - | - | 0 or 1 |

**Normals and morph deltas truncate because the engine truncates.**
`_RaceCarInstanceCode` writes `(char)(int)(x * 127.0)` — a C cast, which is
truncation toward zero — and clamps against the same `+-127.0`, materialized
as `lui 0x42FE` / `0xC2FE` at `0x001E15EC`. Rounding would halve the error and
would not be what the file says, so it is not used.

**UVs round, and that is the honest reading rather than a preference.** The
decoder divides by 4096 and nothing in the executable performs the *forward*
conversion — the UV scale is applied by an offline exporter this project does
not have. So there is no engine arithmetic to reproduce, and rounding is chosen
because it is the inverse that recovers a decoded value exactly. Recorded as a
choice, not as a measurement.

## The round trip, measured rather than assumed

A byte `b` decodes to `b / 127.0` and re-encodes to `trunc(b / 127.0 * 127.0)`.

**An earlier draft of this docstring said that loses an LSB on 84 of 256
values. That was a guess and it is wrong: measured, it is 1 of 256.** Only
`0x80` (-128) fails to survive, and not because of float error — because the
clamp is `+-127`, so -128 is not a representable morph or normal component at
all. Every value in `[-127, 127]` returns to itself exactly, because a double
holds `b / 127.0` with enough precision that multiplying back and truncating
lands on `b`.

`requantise()` exists so that property is testable rather than assumed, and a
test pins the 1 so the number cannot drift silently.

**One caveat this cannot close.** The engine computes in float32 on the PS2
FPU and this module computes in Python doubles, so the two are not guaranteed
to agree bit-for-bit on a value near a truncation boundary. That matters for
predicting the *runtime's* own arithmetic and not for authoring, because the
offline exporter that produced the shipped arrays did not run on the PS2
either. Stated rather than hidden.

## Refusal

A value that cannot be represented is refused, never sanitized. NaN and
infinity in authored geometry are a bug in the authoring tool, and silently
turning them into zero ships a car with a hole in it.
"""
import math
import struct

from ..bin import ps2dma
from . import ps2mesh

#: Inverses of `ps2mesh`'s decoders. Imported rather than restated so the two
#: cannot drift — a second copy of a scale is how a quantizer comes to disagree
#: with the reader that validates it.
UV_SCALE = ps2mesh.UV_FIXED_SCALE          # 4096.0
NORMAL_SCALE = ps2mesh.NORMAL_SCALE        # 127.0
MORPH_SCALE = ps2mesh.MORPH_SCALE          # 127.0
MORPH_CLAMP = ps2mesh.MORPH_CLAMP          # 127
NORMAL_GROUP = ps2mesh.NORMAL_GROUP        # 4

UV_MIN, UV_MAX = -32768, 32767


class PackError(ValueError):
    """An authored value cannot be represented, with the reason stated."""


def _finite(value, what, index=None):
    if isinstance(value, float) and (math.isnan(value) or math.isinf(value)):
        where = "" if index is None else " at index %d" % index
        raise PackError(
            "%s%s is %r; authored geometry must be finite. Sanitising it to "
            "zero would ship a vehicle with a hole in it rather than a "
            "failure anybody can see" % (what, where, value))
    return value


def quantise_uv(value):
    """float → s16 at 1/4096. **Rounds** — see the module docstring."""
    _finite(value, "a texture coordinate")
    packed = int(round(value * UV_SCALE))
    if packed < UV_MIN or packed > UV_MAX:
        raise PackError(
            "texture coordinate %r scales to %d, outside the s16 range "
            "[%d, %d] the format stores; the mesh needs its UVs brought into "
            "[%.4f, %.4f]" % (value, packed, UV_MIN, UV_MAX,
                              UV_MIN / UV_SCALE, UV_MAX / UV_SCALE))
    return packed


def quantise_signed_byte(value, scale, clamp, what):
    """float → signed byte. **Truncates**, because the engine truncates."""
    _finite(value, what)
    packed = int(value * scale)             # C cast: toward zero
    if packed > clamp:
        packed = clamp
    elif packed < -clamp:
        packed = -clamp
    return packed


def quantise_normal(component):
    return quantise_signed_byte(component, NORMAL_SCALE, MORPH_CLAMP,
                                "a normal component")


def quantise_morph(component):
    return quantise_signed_byte(component, MORPH_SCALE, MORPH_CLAMP,
                                "a morph delta component")


def requantise(packed_byte):
    """What a decoded byte re-encodes to. **Itself, on 255 of 256.**

    Only `0x80` (-128) moves, to -127, because the clamp is `+-127` and -128 is
    not a representable component. Exposed as a function so the property is
    tested rather than assumed — an earlier draft of this docstring claimed 84
    of 256 from an unmeasured worry about float error, and measuring it is what
    showed the round trip is essentially exact.
    """
    return quantise_normal(ps2mesh._signed(packed_byte & 0xFF)
                           / NORMAL_SCALE)


def _byte(value):
    return value & 0xFF


# ---------------------------------------------------------------- arrays

def pack_positions(positions, components, endian="<"):
    """`V3_32` or `V4_32`. Positions are float32 and are not quantized.

    A `V4_32` array's fourth word is the ADC carrier on the pipelines that use
    one, so it is written as zero here and set by `pack_adc_into_w`.
    """
    out = bytearray()
    for i, p in enumerate(positions):
        if len(p) < 3:
            raise PackError("position %d has %d components, needs 3"
                            % (i, len(p)))
        for c in range(3):
            _finite(p[c], "a position component", i)
        out.extend(struct.pack(endian + "3f", p[0], p[1], p[2]))
        if components == 4:
            out.extend(struct.pack(endian + "f", 0.0))
    return bytes(out)


def pack_uvs(uvs, endian="<"):
    """`V2_16` at 1/4096."""
    out = bytearray()
    for u, v in uvs:
        out.extend(struct.pack(endian + "2h", quantise_uv(u), quantise_uv(v)))
    return bytes(out)


#: A Generation 2/3 car's texture coordinates are **unsigned** 16-bit at the
#: same 1/4096 — the UNPACK sets `usn` — so they carry 0 .. 16.0 rather than
#: the V2-16's +-8.0. Measured over the 67 retail Burnout 3 PS2 cars the words
#: reach 12,288 on a body and 5,111 on a wheel, so the range past 1.0 is used
#: and is not slack.
CAR_UV_MIN = 0
CAR_UV_MAX = 0xFFFF


def quantise_car_uv(value):
    """float → u16 at 1/4096. **Rounds**, for `quantise_uv`'s reason."""
    _finite(value, "a texture coordinate")
    packed = int(round(value * UV_SCALE))
    if packed < CAR_UV_MIN or packed > CAR_UV_MAX:
        raise PackError(
            "texture coordinate %r scales to %d, outside the u16 range "
            "[%d, %d] a Generation 2/3 car stores; the mesh needs its UVs "
            "brought into [%.4f, %.4f]"
            % (value, packed, CAR_UV_MIN, CAR_UV_MAX,
               CAR_UV_MIN / UV_SCALE, CAR_UV_MAX / UV_SCALE))
    return packed


def write_car_uvs(payload, offset, uvs, elements, endian="<"):
    """Replace one car batch's texture coordinates **and nothing else**.

    `payload` is a mutable buffer, `offset` the `V4-16` array's first byte and
    `elements` its declared UNPACK count. Every other lane of the array is left
    byte-identical — which matters because the deformation influence lives in
    the same quadwords and belongs to `model.vehicledeform`, not here.

    The grouping is `model.ps2mesh.car_uv_lanes`', read from the array's own
    length, so there is one owner for the layout and this is its inverse.
    """
    from . import ps2mesh
    count = len(uvs)
    stride = ps2mesh.car_uv_stride(elements, count)
    if stride is None:
        raise PackError(
            "a V4-16 of %d elements is not a whole number of %s quadword "
            "groups over %d vertices, so this is not a car UV array"
            % (elements, "/".join(str(x) for x in ps2mesh.UV_STRIDES), count))
    if offset + 8 * elements > len(payload):
        raise PackError("the V4-16 array runs past the payload")
    for vertex, (u, v) in enumerate(uvs):
        quad, lane = ps2mesh.car_uv_lanes(vertex, stride)
        at = offset + 8 * quad + 2 * lane
        struct.pack_into(endian + "2H", payload, at,
                         quantise_car_uv(u), quantise_car_uv(v))
    return payload


def pack_normals(normals, count=None):
    """`V4_8`, **de-interleaved four vertices at a time**.

    A group of four vertices occupies three 4-byte runs: four X, then four Y,
    then four Z. That is `_PW2InstanceCodeNormals`' own write loop, and it is
    why an array for `n` vertices declares `ceil(n/4)*3` elements rather than
    `n`. A trailing partial group is padded with zeros, which is what the
    engine's own rounding-up leaves there.
    """
    n = count if count is not None else len(normals)
    if len(normals) < n:
        raise PackError("%d normals for %d vertices" % (len(normals), n))
    groups = max((n + NORMAL_GROUP - 1) // NORMAL_GROUP, 1)
    out = bytearray(groups * NORMAL_GROUP * 3)
    for i in range(n):
        group, k = divmod(i, NORMAL_GROUP)
        base = group * NORMAL_GROUP * 3
        for c in range(3):
            out[base + c * NORMAL_GROUP + k] = _byte(
                quantise_normal(normals[i][c]))
    return bytes(out)


def pack_morph_normals(deltas, count=None):
    """The second target's normal deltas — same packing, already signed bytes.

    Accepts either floats (quantized) or ints (taken as the stored byte), so a
    re-encoding caller can hand back exactly what it read. **Zero on all
    3,419,512 corpus bytes**, and still emitted, because the array's length is
    fixed by the format whatever it holds.
    """
    n = count if count is not None else len(deltas)
    groups = max((n + NORMAL_GROUP - 1) // NORMAL_GROUP, 1)
    out = bytearray(groups * NORMAL_GROUP * 3)
    for i in range(min(n, len(deltas))):
        group, k = divmod(i, NORMAL_GROUP)
        base = group * NORMAL_GROUP * 3
        for c in range(3):
            v = deltas[i][c]
            packed = v if isinstance(v, int) else quantise_morph(v)
            out[base + c * NORMAL_GROUP + k] = _byte(packed)
    return bytes(out)


def pack_morph_adc(deltas, adc, count):
    """`pXYZ2ADC`: three delta bytes and the ADC flag, per vertex.

    The flag is the element's **last** byte and the reader tests it as
    non-zero, not as a bit — so this writes 1, not a mask. `deltas` may be
    empty, which is a car with one morph target and is not an error.
    """
    out = bytearray(4 * count)
    for i in range(count):
        if deltas:
            if i >= len(deltas):
                raise PackError("%d morph deltas for %d vertices"
                                % (len(deltas), count))
            for c in range(3):
                v = deltas[i][c]
                packed = v if isinstance(v, int) else quantise_morph(v)
                out[i * 4 + c] = _byte(packed)
        out[i * 4 + 3] = 1 if (adc and i < len(adc) and adc[i]) else 0
    return bytes(out)


def pack_adc(adc, count):
    """The `V1_8` form: a car with one morph target carries the flag alone.

    **Padded to a whole word**, because the VIF reads immediate data in 32-bit
    units: `count` elements of one byte occupy `payload_size(1, 8, count)`
    bytes, which for 26 elements is 28. Every other array here is a whole
    number of words per vertex and cannot be ragged; this one can, and
    returning `count` bytes made the encoder refuse a real `.rcf` at batch 67.
    The encoder's length check is what found it.
    """
    out = bytearray(1 if (adc and i < len(adc) and adc[i]) else 0
                    for i in range(count))
    out.extend(bytes(ps2dma.payload_size(1, 8, count) - len(out)))
    return bytes(out)


def pack_adc_into_w(packed_positions, adc, endian="<"):
    """Set the ADC bit in a `V4_32` position array's fourth word.

    The shadow pipeline has no companion array, so the flag rides in `w` --
    `ps2mesh.adc_flags` asks this first and never consults a companion for a
    pipeline that does not need one.

    **The word is `ps2mesh.ADC_BIT` (0x8000), not 1** (corrected RC23).
    Retail shadows and wheels carry 0x8000 on every flagged vertex (7,080 of
    7,080 shadow and 1,256 of 1,256 wheel flags over the 44 SLUS-20497
    models, every other word 0), and `ps2mesh.adc_flags` reads `w & ADC_BIT`,
    so the 1 this wrote before decoded as *draw*. No product path called it.
    """
    out = bytearray(packed_positions)
    n = len(out) // 16
    for i in range(n):
        word = ps2mesh.ADC_BIT if (adc and i < len(adc) and adc[i]) else 0
        struct.pack_into(endian + "I", out, i * 16 + 12, word)
    return bytes(out)
