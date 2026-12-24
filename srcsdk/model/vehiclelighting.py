"""Finite PS2 vehicle irradiance arithmetic recovered from native programs.

Revenge 2005-07-14: VU0 at0x4624B0 (entry251, coefficient path0..250),
VU1 at0x460FA0 (loads922..925, evaluation173..197, RGB/alpha201..207).
Nine scalar directional coefficients become a homogeneous quadratic. They
are not three RGB triples. Explicit inputs are required; no stock light rig,
track sample, dynamic effect state, reflection image, or material is invented.
This reference preserves algebra, not cycle-accurate VU floating arithmetic.
"""
import math
import struct
from dataclasses import dataclass
from functools import lru_cache

# Exact binary32 literals emitted by the native coefficient program.
C1, C2, C3, C4, C5 = (struct.unpack('<f',struct.pack('<I',v))[0] for v in
    (0x3EDBAB86,0x3F02FC69,0x3F3E3D71,0x3F62DFC6,0x3E7DA72A))


def _finite(values, count, name):
    values = tuple(float(v) for v in values)
    if len(values) != count or not all(math.isfinite(v) for v in values):
        raise ValueError(name + " requires %d finite components" % count)
    return values


def decompress_coefficients(record):
    """Decode exactly one CGtIrradianceMapCompressed, nine signed bytes.

    Native GetIrradiance0x2C07C0..2C0878: scale1.6/128, with factors2,
    .75,.75,.75,.5,.5,.5,.5,.5. Interpolation and collision selection belong
    to the track sampler and are deliberately not inferred from this record.
    """
    if len(record) != 9:
        raise ValueError("An irradiance record requires exactly nine bytes")
    values = struct.unpack('9b',record)
    return tuple(v * factor * 1.6 / 128 for v,factor in
                 zip(values,(2,.75,.75,.75,.5,.5,.5,.5,.5)))


def quadratic_matrix(coefficients):
    """Native identity-rotation matrix in coefficient order0..8.

    Normals and coefficients must use the same space. No implicit orientation
    conversion or coefficient rotation is performed by this function.
    """
    k = _finite(coefficients,9,"Irradiance")
    return ((C1*k[8], C1*k[4], C1*k[7], C2*k[3]),
            (C1*k[4],-C1*k[8], C1*k[5], C2*k[1]),
            (C1*k[7], C1*k[5], C3*k[6], C2*k[2]),
            (C2*k[3], C2*k[1], C2*k[2], C4*k[0]-C5*k[6]))


def rotated_quadratic_matrix(coefficients, rotation_columns):
    """Native coefficient stage with an explicit proper object rotation.

    Columns are the actual uploaded VF1..3 xyz, not Euler angles. The game
    calculation differs from a generic SH tensor rotation for arbitrary axes.
    Ninety native VU0 witnesses establish this bounded algebraic reference;
    VU rounding, sample selection and effect uniforms remain separate.
    """
    from ._vehiclecoeff import matrix
    coefficients = _finite(coefficients,9,"Irradiance")
    columns = tuple(_finite(c,3,"Rotation column") for c in rotation_columns)
    if len(columns) != 3:
        raise ValueError("Rotation requires three columns")
    if any(abs(sum(columns[i][k]*columns[j][k] for k in range(3))-(i==j)) > 1e-5
           for i in range(3) for j in range(3)):
        raise ValueError("Rotation columns must be orthonormal")
    a,b,c = columns
    det = a[0]*(b[1]*c[2]-b[2]*c[1])-b[0]*(a[1]*c[2]-a[2]*c[1])+c[0]*(a[1]*b[2]-a[2]*b[1])
    if abs(det-1) > 1e-5:
        raise ValueError("Rotation must preserve orientation")
    return matrix(coefficients,columns)


def irradiance(coefficients, normal, rotation_columns=None):
    """Evaluate n^T M n, with homogeneous w=1; no output clamp.

    The native shader consumes the supplied normal without normalization in
    this loop. Optional rotation_columns run the recovered coefficient stage;
    omit them only when coefficients and normals already share a space.
    """
    n = _finite(normal,3,"Normal") + (1.0,)
    matrix = (quadratic_matrix(coefficients) if rotation_columns is None else
              rotated_quadratic_matrix(coefficients,rotation_columns))
    return sum(n[i]*matrix[i][j]*n[j] for i in range(4) for j in range(4))


def vertex_rgba(coefficients, normal, eye_direction, color0, color1, rotation_columns=None):
    """Native VU1 pre-packing RGB and framebuffer alpha, in GS byte units.

    color0/color1 are the actual uniforms1010/1011. eye_direction is the
    uploaded926.xyz in the normal's space, already normalized by the producer.
    Optional rotation_columns act on the coefficients, not the eye direction.
    Alpha is independent of irradiance and is not visible coverage. Values
    remain floating and unclamped for the later FTOI0 and GS packing stages.
    """
    n = _finite(normal,3,"Normal")
    eye = _finite(eye_direction,3,"Eye direction")
    a = _finite(color0,4,"Color0")
    b = _finite(color1,4,"Color1")
    matrix = (quadratic_matrix(coefficients) if rotation_columns is None else
              rotated_quadratic_matrix(coefficients,rotation_columns))
    return _vertex_rgba_matrix(matrix,n,eye,a,b)


def _vertex_rgba_matrix(matrix,n,eye,a,b):
    homogeneous = n+(1.0,)
    value = sum(homogeneous[i]*matrix[i][j]*homogeneous[j]
                for i in range(4) for j in range(4))
    dot = abs(sum(n[i]*eye[i] for i in range(3)))
    angular = 2*dot-dot*dot
    return tuple(a[i]+(b[i]-a[i])*value for i in range(3)) + (
        max(0.0,b[3])-(b[3]-a[3])*angular,)


def sphere_map_vector(uv):
    """Native inverse sphere-map core, before face transforms/projection.

    Revenge BuildInGameSphereMapData0x147A34..0x147B00. SQRT.S uses its
    R5900 ft operand (raw460300C4), the explicitly nonnegative radicand.
    Inside the unit disk this is unit length. Outside it, preserve the native
    clamped-root result; clipping and the authored warp mesh remain separate.
    No cube faces, sky images, view window, or rotation defaults are supplied.
    """
    u, v = _finite(uv,2,"Sphere-map coordinates")
    s, t = 2*u-1, 2*v-1
    radius2 = s*s+t*t
    q = math.sqrt(max(0.0,1-radius2))
    return 2*s*q, 2*t*q, 1-2*radius2


def project_sphere_map(uv, view_window, matrix_columns):
    """Project the native sphere vector through one actual generated face.

    BuildInGameSphereMapData0x147B48..0x147BF0. Matrix columns must already
    include native face orientation, projection, and shift. There is no extra
    half-scale or bias after division. A grazing zero-depth point returnsNone
    instead of inventing finite coordinates. No source image/face is chosen.
    """
    window = float(view_window)
    if not math.isfinite(window) or window <= 0:
        raise ValueError("View window must be finite and positive")
    columns = tuple(_finite(column,4,"Face matrix column") for column in matrix_columns)
    if len(columns) != 4:
        raise ValueError("Face projection requires four matrix columns")
    x, y, z = sphere_map_vector(uv)
    point = (2*window*x,2*window*y,-2*window*z,1.0)
    projected = tuple(sum(columns[j][i]*point[j] for j in range(4)) for i in range(4))
    return None if projected[2] == 0 else (projected[0]/projected[2], projected[1]/projected[2])


def interpolate_irradiance(records, coordinates):
    """Native GetIrradiance0x2C0D58..0x2C0DD4 for an actual triangle hit.

    records are the three compressed corner maps in native hit order;
    coordinates are its two barycentric terms. Preserve finite extrapolation
    instead of clamping weights. Collision selection and ray length belong
    to the caller; a mesh centroid is not a substitute for a native hit.
    """
    records = tuple(records)
    if len(records) != 3:
        raise ValueError("An irradiance hit requires three corner records")
    a, b, c = (decompress_coefficients(record) for record in records)
    u, v = _finite(coordinates,2,"Hit coordinates")
    return tuple(a[i]+(b[i]-a[i])*u+(c[i]-a[i])*v for i in range(9))


def irradiance_hit(unit, soup_index, polygon_index, coordinates,
                   second_triangle=False, endian="<", kd_at=144):
    """Read and sample a declared LOD collision polygon's native light bank.

    Revenge GetIrradiance0x2C0780 selects corners0,1,2; the second-hit
    branch0x2C0A74 selects2,1,3. Read the four u16 at polygon+6, not vertex
    indices. The measured bank extent must own its bytes; an alias to the
    tree or an unread table returnsNone, never coefficients from tree bytes.
    This is an explicit-hit service, not a replacement collision engine.
    """
    from . import gen2units, gen2collision
    if endian not in ("<", ">"):
        raise ValueError("Byte order must be explicit little or big endian")
    if not isinstance(soup_index,int) or not isinstance(polygon_index,int):
        raise ValueError("Soup and polygon indices must be integers")
    extent = gen2units.irradiance_extent(unit,endian,kd_at)
    if extent is None or not extent.owned:
        return None
    world = gen2units.collision(unit,endian,kd_at)
    if soup_index < 0 or soup_index >= world.n_soups:
        raise ValueError("Soup index lies outside the declared tree")
    blob = unit.blob
    at = world.at+world.soups_at+soup_index*gen2collision.SOUP_BYTES
    relative, = struct.unpack_from(endian+"i",blob,at)
    size_at = at+(13 if world.is_16bit else 12)
    stride, count = struct.unpack_from(endian+"2B",blob,size_at)
    stride = stride or gen2collision.POLYGON_BYTES
    if polygon_index < 0 or polygon_index >= count or stride < 14:
        raise ValueError("Polygon index or stride lies outside the declared soup")
    at += relative+polygon_index*stride
    if at < 0 or at+14 > len(blob):
        raise ValueError("Polygon extends outside its unit")
    if second_triangle and blob[at+3] == gen2collision.NO_VERTEX:
        raise ValueError("A triangle sentinel has no second triangle")
    indices = struct.unpack_from(endian+"4H",blob,at+6)
    order = (2,1,3) if second_triangle else (0,1,2)
    records = []
    for corner in order:
        start = extent.start+9*indices[corner]
        if start < extent.start or start+9 > extent.start+extent.records:
            raise ValueError("Corner irradiance index lies outside the owned bank")
        records.append(blob[start:start+9])
    return interpolate_irradiance(records,coordinates)


def reflection_uv(position, normal, eye_position, matrix_columns):
    """Native VU1 generated reflection coordinates, flag1013.y == 0 path.

    Revenge program0x460FA0 instructions303..434 reflects position-eye
    about the supplied normal, transforms it through uniform927..929 xyz,
    adds the original eye distance to transformed Z, then maps to the disk.
    Matrix columns and eye are the actual uploaded values in object space.
    No normal renormalization, handedness swap, image flip or stock cubemap
    is introduced. This does not apply to the authored secondary-UV branch.
    A zero denominator returnsNone to keep a singular direction explicit.
    Fifteen isolated VU1 batches (60 coordinates, including mixed vertices)
    validate the algebra; this supplies coordinates, not a reflection target.
    """
    point = _finite(position,3,"Position")
    n = _finite(normal,3,"Normal")
    eye = _finite(eye_position,3,"Eye position")
    columns = tuple(_finite(c,3,"Reflection matrix column") for c in matrix_columns)
    if len(columns) != 3:
        raise ValueError("Reflection matrix requires three columns")
    vector = tuple(point[i]-eye[i] for i in range(3))
    dot = sum(vector[i]*n[i] for i in range(3))
    reflected = tuple(vector[i]-2*dot*n[i] for i in range(3))
    transformed = [sum(columns[j][i]*reflected[j] for j in range(3)) for i in range(3)]
    transformed[2] += math.sqrt(sum(value*value for value in vector))
    denominator = math.sqrt(sum(value*value for value in transformed))
    return None if denominator == 0 else (
        .5+.5*transformed[0]/denominator,.5+.5*transformed[1]/denominator)


_VU1_MAX = 0x7F7FFFFF
_VU1_HALF = 0x3F000000


def _vu1_word(value, label):
    """One finite binary32 value as its word; a value binary32 cannot hold exactly is refused."""
    try:
        value = float(value)
        word = struct.unpack('<I', struct.pack('<f', value))[0]
    except (TypeError, ValueError, OverflowError) as exc:
        raise ValueError(label + ' requires finite binary32 values') from exc
    if (word >> 23) & 0xFF == 0xFF or struct.unpack('<f', struct.pack('<I', word))[0] != value:
        raise ValueError(label + ' requires finite binary32 values')
    return word


def _vu1_words(values, count, label):
    try:
        values = tuple(values)
    except TypeError as exc:
        raise ValueError(label + ' requires %d binary32 components' % count) from exc
    if len(values) != count:
        raise ValueError(label + ' requires %d binary32 components' % count)
    return tuple(_vu1_word(x, label) for x in values)


def _vu1_unpack(word):
    """(negative, mantissa, exponent) with value mantissa * 2**exponent; a zero exponent reads as zero."""
    exponent = (word >> 23) & 0xFF
    if exponent == 0:
        return bool(word >> 31), 0, 0
    return bool(word >> 31), (word & 0x7FFFFF) | 0x800000, exponent - 150


def _vu1_pack(negative, mantissa, exponent):
    """Round toward zero to binary32; below the normal range flush to signed zero; overflow to the largest finite."""
    sign = 0x80000000 if negative else 0
    if mantissa == 0:
        return sign
    shift = mantissa.bit_length() - 24
    mantissa = mantissa >> shift if shift > 0 else mantissa << -shift
    biased = exponent + shift + 150
    if biased <= 0:
        return sign
    if biased >= 255:
        return sign | _VU1_MAX
    return sign | (biased << 23) | (mantissa & 0x7FFFFF)


def _vu1_add(a, b):
    na, ma, ea = _vu1_unpack(a)
    nb, mb, eb = _vu1_unpack(b)
    if ma == 0 and mb == 0:
        return a & b & 0x80000000
    if ma == 0:
        return _vu1_pack(nb, mb, eb)
    if mb == 0:
        return _vu1_pack(na, ma, ea)
    e = min(ea, eb)
    total = (-1 if na else 1) * (ma << (ea - e)) + (-1 if nb else 1) * (mb << (eb - e))
    return 0 if total == 0 else _vu1_pack(total < 0, abs(total), e)


def _vu1_sub(a, b):
    return _vu1_add(a, b ^ 0x80000000)


def _vu1_mul(a, b):
    na, ma, ea = _vu1_unpack(a)
    nb, mb, eb = _vu1_unpack(b)
    return _vu1_pack(na != nb, ma * mb, ea + eb)


def _vu1_div(a, b):
    na, ma, ea = _vu1_unpack(a)
    nb, mb, eb = _vu1_unpack(b)
    if mb == 0:
        return (0x80000000 if na != nb else 0) | _VU1_MAX
    return _vu1_pack(na != nb, (ma << 64) // mb, ea - eb - 64)


def _vu1_sqrt(a):
    _, m, e = _vu1_unpack(a)
    if m == 0:
        return 0
    if e & 1:
        m, e = m << 1, e - 1
    return _vu1_pack(False, math.isqrt(m << 64), (e - 64) // 2)


def _vu1_float(word):
    return struct.unpack('<f', struct.pack('<I', word))[0]


def reflection_uv_vu1(position, normal, eye_position, matrix_columns, *, later_group):
    """Generated reflection coordinates staged as the emulated VU1 computes them.

    Revenge 2005-07-14 prototype, program 0x460FA0 instructions 303..434
    (flag1013.y == 0 path); the same algebra as ``reflection_uv``, staged in
    binary32 the way PCSX2 v2.6.3's VU1 recompiler runs it (round toward
    zero, denormal operands read as zero, results below the normal range
    flushed to signed zero, overflow to the largest finite value). Every
    multiply and add rounds on its own (MULA/MADDA/MADD are not fused); a
    square root rounds once; the reciprocal scale is 0.5 / sqrt(|T|^2) with
    the root rounded first:

      D = P - eye; dot = (Dx*Nx + Dy*Ny) + Dz*Nz; len = sqrt(|D|^2)
      R = D - (dot + dot) * N
      T.x, T.y = (Rx*c0 + Ry*c1) + Rz*c2 for that axis
      T.z = ((len + Rx*c0.z) + Ry*c1.z) + Rz*c2.z
      U, V = 0.5 + T.x * s, 0.5 + T.y * s, s = 0.5 / sqrt((Tx*Tx + Ty*Ty) + Tz*Tz)

    ``later_group`` selects the |D|^2 order. The program handles vertices
    in groups of four: the first group of a VU1 batch adds (Dy*Dy + Dx*Dx)
    + Dz*Dz (instructions 319..321), every later group (Dx*Dx + Dz*Dz) +
    Dy*Dy (the software-pipelined loop body, 360..362 and 407..409). Pass
    ``index_in_batch >= 4``, where the index counts the vertex's position
    among the ITOP vertices of its VU1 batch (one MSCNT upload, at most 48).
    A caller that cannot name the batch cannot claim the later-group words.

    Inputs are finite binary32 values (a value binary32 cannot hold exactly
    is refused): the object-space position, the normal as uploaded minus
    uniform 926.w, uniforms 927..929 w as the eye and xyz as the three
    columns. Returns (U, V) as binary32 values, or None when |T| is zero
    (the emulator would divide by zero; that case is not native-measured).

    Evidence, equal to this emulator and not hardware: 3,774 of 3,774
    kicked reflection STQ words of 81 natural batches and the 120 words of
    15 isolated batches (``tests/test_vehicle_reflection_vu1.py``); staging
    every group with the first group's order leaves 143 words about one ulp
    off. An instruction-level VU1 run reproduces the same words.
    The environment image these coordinates sample is not decoded here.
    """
    if not isinstance(later_group, bool):
        raise ValueError('later_group must be True or False')
    p = _vu1_words(position, 3, 'Position')
    n = _vu1_words(normal, 3, 'Normal')
    eye = _vu1_words(eye_position, 3, 'Eye position')
    try:
        columns = tuple(_vu1_words(c, 3, 'Reflection matrix column') for c in matrix_columns)
    except TypeError as exc:
        raise ValueError('Reflection matrix requires three columns') from exc
    if len(columns) != 3:
        raise ValueError('Reflection matrix requires three columns')
    add, sub, mul = _vu1_add, _vu1_sub, _vu1_mul
    d = tuple(sub(p[i], eye[i]) for i in range(3))
    sq = tuple(mul(x, x) for x in d)
    d2 = add(add(sq[0], sq[2]), sq[1]) if later_group else add(add(sq[1], sq[0]), sq[2])
    dot = add(add(mul(d[0], n[0]), mul(d[1], n[1])), mul(d[2], n[2]))
    length = _vu1_sqrt(d2)
    dot2 = add(dot, dot)
    r = tuple(sub(d[i], mul(dot2, n[i])) for i in range(3))
    t = [add(add(mul(r[0], columns[0][k]), mul(r[1], columns[1][k])), mul(r[2], columns[2][k])) for k in (0, 1)]
    t.append(add(add(add(length, mul(r[0], columns[0][2])), mul(r[1], columns[1][2])), mul(r[2], columns[2][2])))
    root = _vu1_sqrt(add(add(mul(t[0], t[0]), mul(t[1], t[1])), mul(t[2], t[2])))
    if root == 0:
        return None
    s = _vu1_div(_VU1_HALF, root)
    return (_vu1_float(add(_VU1_HALF, mul(t[0], s))), _vu1_float(add(_VU1_HALF, mul(t[1], s))))


def reflection_stq_vu1(uv, q):
    """Reflection-pass STQ of one vertex: (U*Q, V*Q, Q), each product rounded toward zero.

    ``uv`` is ``reflection_uv_vu1``'s result and ``q`` the base pass's Q
    (1/W of the same vertex, a positive finite binary32). One VU1 MULq per
    coordinate (program 0x460FA0); exact on the same 3,774 words.
    """
    u, v_ = _vu1_words(uv, 2, 'Reflection coordinates')
    qw = _vu1_word(q, 'Q')
    if qw >> 31 or (qw >> 23) & 0xFF == 0:
        raise ValueError('Q must be a positive normal binary32 value')
    return (_vu1_float(_vu1_mul(u, qw)), _vu1_float(_vu1_mul(v_, qw)), _vu1_float(qw))


@dataclass(frozen=True)
class MaterialUniforms:
    """Typed VU output; reflection_rgba is integer GS color, not float bits."""
    color0: tuple
    color1: tuple
    reflection_rgba: tuple
    alpha1_packet: tuple
    native_flags: int
    alpha2: int


def material_uniforms(color_a, color_b, color_c, *, scale_x, factor_y,
                      suppression_mask, roles, texture_index, fixed_alpha,
                      alpha_selectors):
    """Revenge VU0 entry362..416: select a mesh's uploaded draw uniforms.

    All colors and controls must come from the actual caller/cache. In
    particular suppression_mask is VI's raw low16 bits of cache48.z, NOT
    int(the floating-point value). The three colors are explicit RGBA
    vectors; no fallback material, role meaning or texture is inferred.
    This is the pure VU stage. RenderMesh's later scale_x<1 flag and optional
    ALPHA2 override are separate (finish_material_uniforms).

    Captured against 16 full-game draws and 48 isolated branch cases.
    Like the lighting reference this preserves algebra, not VU rounding.
    FTOI0 products outside signed32 are refused rather than guessing the
    hardware's exceptional conversion behavior.
    """
    a = _finite(color_a,4,"Color A")
    b = _finite(color_b,4,"Color B")
    c = _finite(color_c,4,"Color C")
    x, y = _finite((scale_x,factor_y),2,"Material scale")
    for name, value, limit in (("Suppression mask",suppression_mask,65535),
                              ("Roles",roles,65535),
                              ("Texture index",texture_index,255),
                              ("Fixed alpha",fixed_alpha,255),
                              ("Alpha selectors",alpha_selectors,255)):
        if type(value) is not int or not 0 <= value <= limit:
            raise ValueError(name+" is outside its native unsigned field")
    def ftoi(value):
        if not math.isfinite(value) or not -2147483648 <= value < 2147483648:
            raise ValueError("Material FTOI0 product is outside signed32")
        return math.trunc(value)
    reflection = [128,128,128,x*y]
    flags = 0
    if suppression_mask & roles & 0xFC:
        out0 = [192.,192.,192.,0.]
        out1 = out0.copy()
        reflection[3] = 0
        flags = 2
    else:
        out0 = list(a if roles & 0x300 else b)
        out1 = list(c)
    if texture_index == 4:
        out0[3] = out1[3] = float(fixed_alpha)
        reflection = [20,20,20,0]
        packet = (0x44,0,0x42,0)
        alpha2 = 0x58
    else:
        packet = (alpha_selectors,ftoi(fixed_alpha*y) & 0xFFFFFFFF,0x42,0)
        selectors = alpha_selectors & 0x30
        if roles & 2:
            alpha2 = 0x6A
            reflection[3] = 0
            out0[3] = out1[3] = 0. if selectors else 128.
            if selectors:
                flags = 2
        elif not selectors:
            reflection[:3] = [20,20,20]
            out0[3] = out1[3] = 128.
            alpha2 = 0x58
        else:
            alpha2 = 0x54
    return MaterialUniforms(tuple(out0),tuple(out1),
                            tuple(ftoi(v) for v in reflection),packet,
                            flags,alpha2)


def finish_material_uniforms(uniforms, *, scale_x, alpha2_override):
    """Apply only RenderMesh's post-VU flags/ALPHA2 caller override.

    alpha2_override represents the explicit nonzero a2 caller argument;
    it must be a bool, not an inferred opacity or visibility condition.
    """
    from dataclasses import replace
    x, = _finite((scale_x,),1,"Material scale X")
    if not isinstance(uniforms,MaterialUniforms) or type(alpha2_override) is not bool:
        raise ValueError("Expected material uniforms and an explicit override bool")
    return replace(uniforms,native_flags=uniforms.native_flags | (1 if x < 1 else 0),
                   alpha2=0x80000000A8 if alpha2_override else uniforms.alpha2)



def vertex_color_words(coefficients, normal, eye_direction, color0, color1,
                       rotation_columns=None):
    """Native unskinned VU1 FTOI0 output words, before GS RGBA packing.

    Normals here are already decoded in the actual uniform's coordinate space.
    Native packed-normal offsets/skin transforms belong to their input stage.
    Ninety isolated batches (360 vertex colors) corroborate this finite domain.
    Preserve signed words: this does not clamp to bytes, interpret alpha as
    coverage, apply texture modulation, or emulate the framebuffer pipeline.
    Exceptional/out-of-range VU conversions remain explicitly unsupported.
    """
    rgba=vertex_rgba(coefficients,normal,eye_direction,color0,color1,rotation_columns)
    if any(not math.isfinite(x) or not -2147483648 <= x < 2147483648 for x in rgba):
        raise ValueError("Vertex FTOI0 output is outside signed32")
    return tuple(math.trunc(x) for x in rgba)


def frontend_warp_xy(uv, matrix_columns):
    """Project one front-end reflection-face vertex into GS XY12.4.

    Revenge2005-07-14 BuildFrontEndSphereMapData0x148B50..0x148C94.
    Four xyz columns are explicit native face transforms; packed W lanes are
    not transform inputs. The normalized face direction is projected with
    the native0x3F10A3D7 scale and256-pixel center, before XYOFFSET subtraction.
    The EE conversion truncates in the witnessed context. A zero direction
    or antipodal singularity returns None; no finite point is invented.
    """
    u, v = _finite(uv,2,"Face coordinates")
    columns = tuple(_finite(c,3,"Face matrix column") for c in matrix_columns)
    if len(columns) != 4:
        raise ValueError("Face transform requires four xyz columns")
    position = (1-2*u,1-2*v,1.0)
    direction = tuple(columns[3][i]+sum(columns[j][i]*position[j] for j in range(3))
                      for i in range(3))
    length = math.hypot(*direction)
    if not length:
        return None
    x,y,z = (c/length for c in direction)
    denominator = math.hypot(x,y,z+1)
    if not denominator:
        return None
    scale = struct.unpack('<f',struct.pack('<I',0x3F10A3D7))[0]
    xy = (math.trunc((256+256*scale*x/denominator)*16),
          math.trunc((256-256*scale*y/denominator)*16))
    if any(not 0 <= c <= 65535 for c in xy):
        raise ValueError("Projected coordinates exceed unsigned GS XY12.4")
    return xy


def frontend_warp_strip(matrix_columns):
    """Generate the native196-vertex front-end reflection strip.

    GetGrid0x147D08 uses a10x10 grid with binary32 i/9 coordinates and two
    degenerate connectors between successive rows. Returns (s,t,x12_4,y12_4)
    vertices in native order. All980 vertices across five actual native face
    matrices match the generated packets exactly in the witnessed VU round-
    toward-zero context (FPUDiv nearest). This does not choose face
    matrices, render source images, or specify triangle rasterization rules.
    """
    columns = tuple(tuple(c) for c in matrix_columns)
    fractions = tuple(struct.unpack('<f',struct.pack('<f',i/9))[0] for i in range(10))
    def chop(value):
        # Bounded nonnegative grid arithmetic: finite binary32 toward zero.
        packed = struct.pack('<f',value)
        rounded = struct.unpack('<f',packed)[0]
        if abs(rounded) > abs(value):
            word = struct.unpack('<I',packed)[0] - 1
            return struct.unpack('<f',struct.pack('<I',word))[0]
        return rounded
    def interpolate(a,b,t):
        return chop(chop(a-chop(a*t))+chop(b*t))
    def vertex(row,column):
        u,t = fractions[column],fractions[row]
        # Preserve the two edge interpolations and subsequent row lerp.
        # A constant one lane can round below one; simplifying it loses ST.
        top = (interpolate(0,1,u),interpolate(0,0,u))
        bottom = (interpolate(0,1,u),interpolate(1,1,u))
        uv = tuple(interpolate(a,b,t) for a,b in zip(top,bottom))
        xy = frontend_warp_xy(uv,columns)
        if xy is None:
            raise ValueError("Face strip contains a singular projected vertex")
        return uv+xy
    result = []
    for row in range(9):
        if row:
            result.append(vertex(row,0))
        for column in range(10):
            result.extend((vertex(row,column),vertex(row+1,column)))
        if row < 8:
            result.append(vertex(row+1,9))
    return tuple(result)


FRONTEND_FACE_WARPS = (((1,0,0),(0,1,0),(0,0,1),(0,0,0)),
             ((1,0,0),(0,0,1),(0,-1,0),(0,0,0)),
             ((1,0,0),(0,0,-1),(0,1,0),(0,0,0)),
             ((0,0,-1),(0,1,0),(1,0,0),(0,0,0)),
             ((0,0,1),(0,1,0),(-1,0,0),(0,0,0)))


@dataclass(frozen=True)
class FrontendReflectionFace:
    width: int
    height: int
    camera_columns: tuple
    warp_columns: tuple


@dataclass(frozen=True)
class FrontendReflectionPlan:
    base_columns: tuple
    faces: tuple
    view_window: tuple = (1.0,1.0)
    target_extent: tuple = (256,256)
    target_xyoffset: tuple = (128,128)


def frontend_reflection_basis(camera_position, camera_up, vehicle_center):
    """Prepare the finite source front-end reflection basis from explicit XYZ.

    Original prototype 0x14D310..14D3E8 normalizes camera-center, up cross
    forward, then forward cross right. All 25 isolated native controls match
    300 XYZ binary32 words. Each square-root result is rounded separately
    before reciprocal; finite RTZ32 operations retain the source ordering.
    No vehicle bounds/frame, camera/phase, face rotations or scene is chosen.
    Exceptional VU arithmetic and physical hardware remain unqualified.
    """
    from .skylighting import _f32, _rtz32
    def scalar(value):
        if type(value) not in (int, float):
            raise ValueError('Reflection basis requires finite binary32 values')
        result = _f32(value)
        if value != 0 and (result == 0 or abs(result) < 2**-126):
            raise ValueError('Reflection basis exceeds normal binary32 domain')
        return result
    def staged(value):
        result = _rtz32(value)
        if value != 0 and (result == 0 or abs(result) < 2**-126):
            raise ValueError('Reflection basis exceeds normal binary32 domain')
        return result
    def vector(values):
        try:
            row = tuple(values)
        except TypeError as error:
            raise ValueError('Reflection basis requires explicit XYZ vectors') from error
        if len(row) != 3:
            raise ValueError('Reflection basis requires explicit XYZ vectors')
        return tuple(scalar(v) for v in row)
    position, up, center = map(vector, (camera_position, camera_up, vehicle_center))
    sub=lambda a,b:tuple(staged(x-y) for x,y in zip(a,b))
    mul=lambda a,b:tuple(staged(x*b) for x in a)
    dot=lambda a:staged(staged(staged(a[0]*a[0])+staged(a[1]*a[1]))+staged(a[2]*a[2]))
    def unit(v):
     length2=dot(v)
     if length2 <= 0:
      raise ValueError('Reflection basis requires nondegenerate camera and up vectors')
     return mul(v,staged(1/staged(math.sqrt(length2))))
    def cross(a,b):return (staged(staged(a[1]*b[2])-staged(a[2]*b[1])),staged(staged(a[2]*b[0])-staged(a[0]*b[2])),staged(staged(a[0]*b[1])-staged(a[1]*b[0])))
    forward=unit(sub(position,center));right=unit(cross(up,forward));up=unit(cross(forward,right))
    return tuple(right),tuple(up),tuple(forward),tuple(center)


def frontend_reflection_plan(camera_position, camera_up, vehicle_center):
    """Native front-end five-camera recipe with explicit scene inputs.

    Revenge2005-07-14 BuildCustomCameraData0x14D310..0x14DF58 points the
    reflection frame from the vehicle center toward the actual camera. It
    orthonormalizes camera-up, then forms forward/down/up/right/left cameras.
    The final two faces are64x128, the first three128x128, all with view
    window(1,1). Warp transforms come from BuildFrontEndSphereMapData.
    The base uses the qualified finite source arithmetic. The five-camera
    recipe matches all 1500 XYZ words in 25 original recipe controls with
    source unit rotation axes. This does not qualify arbitrary rotation
    axes, original caller/phase acquisition or exceptional VU arithmetic.
    No world/backdrop/sky, vehicle center, camera pose or light is selected.
    """
    base = frontend_reflection_basis(camera_position, camera_up, vehicle_center)
    center = base[3]
    warps = FRONTEND_FACE_WARPS
    faces = []
    for index,warp in enumerate(warps):
        # The first source camera copies the basis, retaining its signed zeros.
        camera = base if index == 0 else tuple(
            tuple(sum(base[j][i]*warp[k][j] for j in range(3)) for i in range(3))
            for k in range(3))+(center,)
        faces.append(FrontendReflectionFace(128 if index<3 else 64,128,camera,warp))
    return FrontendReflectionPlan(base,tuple(faces))


def frontend_reflection_plan_from_vehicle(frame_columns, bounds_sup, bounds_inf,
                                          camera_position, camera_up):
    """Compose the explicit selected-vehicle origin and five-camera recipe.

    Caller supplies the actual vehicle frame, BGV bounds, and view pose.
    One original same-update capture joins all 463 defined center, frame,
    frustum, projection, and GS words using these source inputs. Selection,
    active-vehicle gates, light/history acquisition, and opaque camera fields
    remain caller responsibilities; this does not select a scene provider.
    """
    center = frontend_reflection_origin(frame_columns, bounds_sup, bounds_inf)
    return frontend_reflection_plan(camera_position, camera_up, center)


@dataclass(frozen=True)
class ReflectionCameraUniforms:
    view_columns: tuple
    vu: tuple
    gs_registers: tuple
    view_window: tuple
    view_offset: tuple
    next_allocation_offset: int


def reflection_camera_uniforms(camera_columns, width, height, *, frontend,
                               view_window, framebuffer_tbp, depth_tbp,
                               allocation_offset):
    '''Construct explicit finite reflection-camera projection/GS uniforms.

    Revenge prototype ConstructEnvMap14BA48..14C0D4. The four supplied XYZ
    frame columns are already prepared; no camera, garage or environment is
    selected. frontend=True selects native unit window/zero shift; otherwise
    view_window is the explicit renderer scalar at1C2C380. GS TBP inputs and
    allocation_offset are explicit256-byte blocks; output FRAME/ZBUF use
    their native8192-byte units. This supplies the ten VU vectors at288..447
    and four GS pairs, not the camera's separate160-byte frustum planes.
    Twenty-three original-function controls match all920 VU floats and92 GS
    pairs exactly in this bounded domain. next_allocation_offset follows the
    source arithmetic; its return register was not separately captured.
    Finite staged arithmetic is a reference, not universal EE/VU emulation.
    '''
    from .skylighting import _f32, _rtz32
    if type(frontend) is not bool:
        raise ValueError('Front-end branch requires an explicit boolean')
    for label,value in (('Width',width),('Height',height)):
        if type(value) is not int or not 64 <= value <= 1024 or value % 64:
            raise ValueError(label+' requires a multiple of64 in[64,1024]')
    for label,value in (('Framebuffer TBP',framebuffer_tbp),
                        ('Depth TBP',depth_tbp),('Allocation offset',allocation_offset)):
        if type(value) is not int or not 0 <= value < 16384 or value % 32:
            raise ValueError(label+' requires a32-block aligned unsigned TBP')
    blocks = width*height//64
    if any(base+allocation_offset+blocks > 16384 for base in (framebuffer_tbp,depth_tbp)):
        raise ValueError('Reflection camera allocation exceeds GS memory')
    try:
        columns = tuple(tuple(_f32(v) for v in _finite(c,3,'Camera column'))
                        for c in camera_columns)
    except (TypeError, ValueError, OverflowError) as exc:
        raise ValueError('Camera frame requires four finite binary32 XYZ columns') from exc
    if len(columns) != 4:
        raise ValueError('Camera frame requires four XYZ columns')
    try:
        window = _f32(float(view_window))
    except (TypeError,ValueError,OverflowError) as exc:
        raise ValueError('View window requires finite binary32') from exc
    if not 0 < window <= 64:
        raise ValueError('View window must be in(0,64]')
    r = _rtz32
    if frontend:
        window = 1.; inverse = 1.; shift = (0.,0.)
    else:
        inverse = _f32(1/window)
        delta = r(window-1.)
        shift = (-delta,delta)
    scale = r(-.5*inverse)
    bias_x = r(.5-r(scale*shift[0]))
    bias_y = r(.5+r(scale*shift[1]))
    right,up,forward,position = columns
    xyz = tuple((r(r(right[i]*scale)+r(forward[i]*bias_x)),
                 r(r(up[i]*scale)+r(forward[i]*bias_y)),forward[i])
                for i in range(3))
    translation = tuple(r(0.0-r(r(r(position[0]*xyz[0][i])+
                                  r(position[1]*xyz[1][i]))+
                                r(position[2]*xyz[2][i]))) for i in range(3))
    # The source adds the projection bias before subtracting from0.5.
    # Keep that cancellation; simplifying to minus-dot changes native words.
    translation = (r(.5-r(bias_x-translation[0])),
                   r(.5-r(bias_y-translation[1])),r(0.0+translation[2]))
    view = xyz+(translation,)
    near = _f32(.01); far = 100.
    depth_inverse = _f32(1/r(far-near))
    depth_a = r(r(r(far*-2.)*near)*depth_inverse)
    depth_b = r(r(far+near)*depth_inverse)
    guard_x, guard_y = float(width//2+5), float(height//2+5)
    edge = struct.unpack('<f',struct.pack('<I',0x44FFFDFF))[0]
    inner_x, inner_y = r(edge-width//2),r(edge-height//2)
    vectors = tuple(c+(c[2],) for c in view)+(
        (float(width),float(height),
         struct.unpack('<f',struct.pack('<I',0x4823D2D8))[0],r(-255./far)),
        (2048.,2048.,0.,far),
        (guard_x,_f32(1/guard_x),depth_a,far),
        (guard_y,_f32(1/guard_y),depth_b,near),
        (inner_x,_f32(1/inner_x),depth_a,far),
        (inner_y,_f32(1/inner_y),depth_b,near))
    gs = ((0x4C,((framebuffer_tbp+allocation_offset)>>5)|((width//64)<<16)),
          (0x4E,((depth_tbp+allocation_offset)>>5)|(1<<24)),
          (0x18,((2048-width//2)*16)|(((2048-height//2)*16)<<32)),
          (0x40,((width-1)<<16)|((height-1)<<48)))
    return ReflectionCameraUniforms(view,vectors,gs,(window,window),shift,
                                    allocation_offset+blocks)

@dataclass(frozen=True)
class SingleVehicleUniforms:
    color_a: tuple
    color_b: tuple
    color_c: tuple
    scale_x: float
    coefficients: tuple
    eye_delta: tuple


def single_vehicle_uniforms(coefficients, position, camera_position, *, opacity, reflectivity):
    '''Build the explicit native per-vehicle material cache inputs.

    Revenge PS2 prototype BeginRenderingSingleVehicle137FA8..1380EC derives
    three color vectors and a visibility scale, copies nine irradiance
    coefficients and stores vehicle-position minus camera-position. The view
    delta is not normalized here. Material role selection, object-space
    transforms and later VU material/vertex stages remain separate.

    Opacity/reflectivity are explicit caller scalars in[0,1], not mesh opacity,
    sampled texture alpha or an inferred scene state. Input coefficients and
    positions round to finite binary32; nonzero subnormals and overflow are
    refused. Arithmetic follows the explicit finite toward-zero stage. No
    automatic front-end/track/build/camera provider or viewport is selected.
    Coefficient vector W lanes and unrelated cache state are not exposed.
    This is not a cache serializer: a native cache writer must separately clear
    offsets60/1624/1628 and preserve all unrelated bytes.
    '''
    from .skylighting import _f32,_rtz32
    def finite32(value):
        try:
            value=_f32(float(value))
        except (TypeError,ValueError,OverflowError) as exc:
            raise ValueError('Vehicle context requires finite binary32 values') from exc
        if 0<abs(value)<2**-126:
            raise ValueError('Vehicle context subnormal behavior is outside this finite stage')
        return value
    def vector(value,count):
        try:
            values=tuple(finite32(v) for v in value)
        except TypeError as exc:
            raise ValueError('Vehicle context requires explicit vectors') from exc
        if len(values)!=count:
            raise ValueError('Vehicle context requires%d components'%count)
        return values
    coefficients=vector(coefficients,9)
    position=vector(position,3);camera_position=vector(camera_position,3)
    opacity=finite32(opacity);reflectivity=finite32(reflectivity)
    if not 0<=opacity<=1 or not 0<=reflectivity<=1:
        raise ValueError('Vehicle opacity and reflectivity require caller scalars in[0,1]')
    def stage(value):
        return finite32(_rtz32(value))
    scale=struct.unpack('<f',struct.pack('<I',0x4300199A))[0]
    low=struct.unpack('<f',struct.pack('<I',0x4199999A))[0]
    high=struct.unpack('<f',struct.pack('<I',0x4219999A))[0]
    reflection=stage(reflectivity*scale)
    half=stage(reflection*.5)
    return SingleVehicleUniforms(
        (half,half,half,stage(opacity*high)),
        (0.,0.,0.,stage(opacity*low)),
        (reflection,reflection,reflection,stage(opacity*128.)),
        stage(opacity*scale),coefficients,
        tuple(stage(p-c) for p,c in zip(position,camera_position)))

@dataclass(frozen=True)
class ObjectVehicleUniforms:
    coefficient_matrix: tuple
    reflection_columns: tuple
    object_eye: tuple
    lighting_eye_direction: tuple


def object_vehicle_uniforms(coefficients, rotation_columns, translation,
                            camera_position, camera_up, eye_delta, *, mirrored=False, uniform_scale=1.0):
    '''Explicit Revenge VU0 entry251 object lighting/reflection transform.

    Inputs must be native uniformly scaled orthogonal object columns, translation,
    renderer camera position/up and BeginRenderingSingleVehicle eye delta.
    uniform_scale is an explicit positive caller value (default1). The columns
    are checked relative to that scale and passed through without normalizing;
    the native coefficient/reflection stages use their actual magnitudes.
    Mirrored=True requires determinant/scale**3 == -1 (floor pass); the
    caller supplies its already adjusted coefficients. This is the vi3!=0
    irradiance path; deformation/skin and native exceptional
    normalization behavior are outside this finite algebraic reference.
    Thirty-eight original VU0 scaled controls include two source wheel
    placements at scale1.10000002384, plus scales.5/1.1/2 and both orientations.
    No mesh-center, camera-up or coefficients are inferred.
    '''
    from .skylighting import _f32
    def vector(values,count,name):
        try:
            values=tuple(_f32(float(v)) for v in values)
        except (TypeError,ValueError,OverflowError) as exc:
            raise ValueError(name+' requires finite binary32 components') from exc
        if len(values)!=count or any(0<abs(v)<2**-126 for v in values):
            raise ValueError(name+' requires%d normal binary32 components'%count)
        return values
    try:
        columns=tuple(vector(v,3,'Rotation') for v in rotation_columns)
    except TypeError as exc:
        raise ValueError('Rotation requires three explicit columns') from exc
    coefficients=vector(coefficients,9,'Coefficients')
    if type(mirrored) is not bool or len(columns)!=3:
        raise ValueError('Object transform requires three columns and an explicit mirrored boolean')
    scale,=vector((uniform_scale,),1,'Uniform scale')
    if scale<=0:
        raise ValueError('Object uniform scale must be positive')
    if any(abs(sum(columns[i][k]*columns[j][k] for k in range(3))/(scale*scale)-(i==j))>1e-5
           for i in range(3) for j in range(3)):
        raise ValueError('Object rotation columns must be orthonormal')
    a,b,c=columns
    det=a[0]*(b[1]*c[2]-b[2]*c[1])-b[0]*(a[1]*c[2]-a[2]*c[1])+c[0]*(a[1]*b[2]-a[2]*b[1])
    if abs(det/(scale*scale*scale)-(-1 if mirrored else 1))>1e-5:
        raise ValueError('Object transform orientation disagrees with mirrored flag')
    from ._vehiclecoeff import matrix as coefficient_matrix
    matrix=coefficient_matrix(coefficients,columns)
    position=vector(translation,3,'Object translation')
    camera=vector(camera_position,3,'Camera position')
    up=vector(camera_up,3,'Camera up')
    delta=vector(eye_delta,3,'Vehicle eye delta')
    def unit(v):
        squared=sum(x*x for x in v)
        squared32=_f32(squared)
        if squared32==0 or abs(squared32)<2**-126:
            raise ValueError('Native singular/subnormal normalization is outside this finite reference')
        length=math.sqrt(squared)
        if length==0 or not math.isfinite(length):
            raise ValueError('Native singular normalization is outside this finite reference')
        return tuple(x/length for x in v)
    def cross(a,b):
        return (a[1]*b[2]-a[2]*b[1],a[2]*b[0]-a[0]*b[2],a[0]*b[1]-a[1]*b[0])
    forward=unit(tuple(c-p for c,p in zip(camera,position)))
    right=unit(cross(up,forward))
    actual_up=cross(forward,right)
    basis=(right,actual_up,forward)
    reflection=tuple(tuple(sign*sum(b[i]*column[i] for i in range(3))
                           for b,sign in zip(basis,(-1,-1,1))) for column in columns)
    eye=tuple(sum(column[i]*(camera[i]-position[i]) for i in range(3)) for column in columns)
    lighting_eye=unit(tuple(sum(column[i]*delta[i] for i in range(3)) for column in columns))
    # Preserve algebraic values, but refuse results outside finite native f32.
    for value in (tuple(v for row in matrix for v in row)+
                  tuple(v for column in reflection for v in column)+eye+lighting_eye):
        word=_f32(value)
        if value!=0 and (word==0 or abs(word)<2**-126):
            raise ValueError('Derived object uniform is outside the normal binary32 domain')
    return ObjectVehicleUniforms(matrix,reflection,eye,lighting_eye)


def mesh_material_uniforms(vehicle, material, *, factor_y, suppression_mask,
                           alpha2_override):
    '''Join an explicit per-vehicle producer and decoded PS2 mesh material.

    No runtime scale/suppression or pass override is inferred from a mesh's
    source opacity, its name, or its texture. GS state remains the existing
    witnessed material stage and post-VU RenderMesh override.
    '''
    from .drawstate import VehicleMeshMaterial
    if not isinstance(vehicle,SingleVehicleUniforms) or not isinstance(material,VehicleMeshMaterial):
        raise ValueError('Expected explicit per-vehicle uniforms and decoded PS2 mesh controls')
    selected=material_uniforms(vehicle.color_a,vehicle.color_b,vehicle.color_c,
        scale_x=vehicle.scale_x,factor_y=factor_y,suppression_mask=suppression_mask,
        roles=material.roles,texture_index=material.texture_index,
        fixed_alpha=material.current_opacity,alpha_selectors=material.alpha_selectors)
    return finish_material_uniforms(selected,scale_x=vehicle.scale_x,
                                    alpha2_override=alpha2_override)


@dataclass(frozen=True)
class VehicleVertex:
    """Unskinned native vertex outputs before GS packing and rasterization."""
    rgba_words: tuple
    reflection_uv: tuple | None


def shade_vehicle_vertices(positions, normals, object_uniforms, material_uniforms,
                           *, authored_reflection_uvs=None):
    """Join explicit native object/material uniforms with original local vertices.

    Takes finite binary32 local positions/normals without normalizing them. A world-normal
    stream has already lost this information and is not a substitute. The
    object producer accepts both proper and explicitly mirrored transforms;
    evaluating its uploaded coefficient matrix here avoids running a second
    proper-rotation-only coefficient stage.

    None selects the generated reflection-coordinate path. An explicit
    authored UV stream selects the separate secondary-UV path; the caller
    owns that native branch decision. No flag meaning, reflection image,
    opacity-as-coverage, light rig or pass selection is inferred. Singular
    generated reflection coordinates remain None. Signed FTOI0 words are
    retained, with no byte wrap/clamp or texture/framebuffer operations.
    """
    if not isinstance(object_uniforms,ObjectVehicleUniforms):
        raise ValueError('Expected native object uniforms')
    if not isinstance(material_uniforms,MaterialUniforms):
        raise ValueError('Expected native material uniforms')
    try:
        points=tuple(_finite(p,3,'Local position') for p in positions)
        ns=tuple(_finite(n,3,'Local normal') for n in normals)
    except TypeError as exc:
        raise ValueError('Expected explicit local vertex streams') from exc
    if len(points)!=len(ns):
        raise ValueError('Local positions and normals must have equal length')
    # Source VU streams are finite binary32, not arbitrary Python doubles.
    if any(abs(x)>3.4028234663852886e38 for stream in (points,ns) for row in stream for x in row):
        raise ValueError('Local vertex input is outside finite binary32')
    matrix=tuple(_finite(row,4,'Object coefficient matrix')
                 for row in object_uniforms.coefficient_matrix)
    if len(matrix)!=4:
        raise ValueError('Object coefficient matrix requires four rows')
    eye=_finite(object_uniforms.lighting_eye_direction,3,'Object lighting eye')
    a=_finite(material_uniforms.color0,4,'Material color0')
    b=_finite(material_uniforms.color1,4,'Material color1')
    uv=None
    if authored_reflection_uvs is not None:
        try:
            uv=tuple(_finite(p,2,'Authored reflection UV')
                     for p in authored_reflection_uvs)
        except TypeError as exc:
            raise ValueError('Expected explicit authored reflection coordinates') from exc
        if len(uv)!=len(points):
            raise ValueError('Authored reflection coordinates must match the vertex count')
    out=[]
    for index,(point,normal) in enumerate(zip(points,ns)):
        rgba=_vertex_rgba_matrix(matrix,normal,eye,a,b)
        if any(not math.isfinite(x) or not -2147483648<=x<2147483648 for x in rgba):
            raise ValueError('Vertex FTOI0 output is outside signed32')
        coords=(uv[index] if uv is not None else reflection_uv(
            point,normal,object_uniforms.object_eye,object_uniforms.reflection_columns))
        if coords is not None and not all(math.isfinite(x) for x in coords):
            raise ValueError('Generated reflection coordinates are not finite')
        out.append(VehicleVertex(tuple(math.trunc(x) for x in rgba),coords))
    return tuple(out)

@dataclass(frozen=True)
class ProjectedVehicleVertex:
    xyz_words: tuple
    stq: tuple


def project_vehicle_vertices(positions, texture_uvs, projection_columns, viewport_bias):
    '''Explicit unclipped native VU1 vehicle projection/STQ stage.

    The four supplied vec4 columns are already composed object/camera
    transforms corresponding to uploaded vf28..31; bias is uploaded vf2 XYZ.
    Original VU1 instructions457..489 transform local XYZ (Z uses only
    column3.z + column2.z * localZ), divide by clipW,
    add the GS viewport bias and FTOI4 allXYZ. TextureSTQ is (u/W,v/W,1/W).
    Requires caller-proven unclipped triangles and positive finite W; no
    automatic camera, clipping, signed-to-packed GIF conversion or source
    material/pass selection is supplied. Signed FTOI4 words are retained.
    Original controls:256vertices with power-of-two W match all768signed
    XYZ words and768 STQ components exactly, including maskedZ columns.
    Reciprocal precision beyond that domain is not independently native
    proven. Finite binary32 staged reference, not exceptional VU arithmetic.
    '''
    from .skylighting import _f32, _rtz32
    def vector(values,count,label):
        try:out=tuple(_f32(v) for v in _finite(values,count,label))
        except (TypeError,ValueError,OverflowError) as exc:
            raise ValueError(label+' requires finite binary32 values') from exc
        if any(0<abs(v)<2**-126 for v in out):
            raise ValueError(label+' subnormal input is outside this finite stage')
        return out
    try:
        columns=tuple(vector(c,4,'Projection column') for c in projection_columns)
        points=tuple(vector(p,3,'Local position') for p in positions)
        uvs=tuple(vector(p,2,'Texture UV') for p in texture_uvs)
    except TypeError as exc:raise ValueError('Projection requires explicit vertex streams and columns') from exc
    if len(columns)!=4 or len(points)!=len(uvs):
        raise ValueError('Projection requires four columns and equal position/UV counts')
    bias=vector(viewport_bias,3,'Viewport bias')
    def stage(v):
        try:word=_rtz32(v)
        except (OverflowError,ValueError) as exc:raise ValueError('Projection exceeds finite binary32') from exc
        if not math.isfinite(word) or (v!=0 and (word==0 or abs(word)<2**-126)):
            raise ValueError('Projection exceeds normal binary32 domain')
        return word
    out=[]
    for point,uv in zip(points,uvs):
        clip=[]
        for axis in range(4):
            acc=columns[3][axis]
            for j in ((2,) if axis==2 else range(3)):
                acc=stage(acc+columns[j][axis]*point[j])
            clip.append(acc)
        if clip[3]<=0:raise ValueError('Unclipped projection requires positive W')
        q=stage(1/clip[3])
        xyz=tuple(stage(bias[k]+clip[k]*q) for k in range(3))
        scaled=tuple(stage(v*16.) for v in xyz)
        if any(not -2147483648<=v<2147483648 for v in scaled):
            raise ValueError('Projected FTOI4 is outside signed32')
        out.append(ProjectedVehicleVertex(tuple(math.trunc(v) for v in scaled),
                    tuple(stage(v*q) for v in uv)+(q,)))
    return tuple(out)


def vehicle_draw_plan(uniforms, draw_batches):
    '''Return (GS context, first triangle, triangle count) in native batch order.

    Exact Revenge2005-07-14 unskinned VU1 tail: uploaded1013.y==0 emits
    context1 base followed by context2 reflection for each source batch;
    producer flags1/2/3 emit only context1. RenderMesh433E40 stores vi7 at
    cache1620; retained cache1680 UNPACK6C0803EE uploads eight qwords,
    with cache1616 as VU1013, preserving that flag's Y lane.
    The four isolated original-tail controls validate defined GIF fields;
    XGKICK was suppressed for packet-only readback. This is not GS full-frame
    proof or pass eligibility for another build, skin, clipping or effect.
    Ranges must be retained source batches, not a globally merged triangle run.
    Unknown ranges/flags refuse; reflection alpha is not used to guess a skip.
    '''
    if not isinstance(uniforms,MaterialUniforms) or type(uniforms.native_flags) is not int or not 0<=uniforms.native_flags<=3:
        raise ValueError('Expected material producer flags0..3 for native pass planning')
    try:ranges=tuple(tuple(row) for row in draw_batches)
    except TypeError as exc:raise ValueError('Native pass plan requires source draw ranges') from exc
    if not ranges:raise ValueError('Native source batch boundaries are unavailable')
    end=0;out=[]
    for row in ranges:
        if len(row)!=2 or any(type(v) is not int or v<0 for v in row) or row[0]!=end:
            raise ValueError('Native source draw ranges must be contiguous')
        start,count=row;end+=count
        out.extend((context,start,count) for context in ((1,2) if uniforms.native_flags==0 else (1,)))
    return tuple(out)


def frontend_reflection_origin(frame_columns,bounds_sup,bounds_inf):
    """Recover the explicit selected vehicle origin used by reflection setup.

    Revenge prototype14C1C0..14C208 uses BGV mBBox vectors7328/7344
    (bbox_sup/inf) and the selected vehicle four-column XYZ frame.
    Preserve source half-second-bound subtraction/addition order before
    transforming the midpoint; ordinary averaging can change binary32 words.
    Sixteen isolated original-block controls match all48XYZ words exactly.
    This is a finite normal binary32 reference, not universal VU equivalence.
    The caller owns the actual model/frame identity and active-vehicle gate;
    no source vehicle, scene or A=-1/no-reflections branch is selected here.
    Returns detached XYZ only; native opaque W is deliberately excluded.
    Exceptional/nonzero-underflow/overflow arithmetic refuses withValueError.
    """
    import math,struct
    from .skylighting import _f32,_rtz32
    def normal(value):
        if type(value) not in (int,float):raise ValueError('Reflection origin requires finite normal binary32 inputs')
        try:
            result=_f32(value)
            if not math.isfinite(result) or (value!=0 and abs(result)<2**-126):raise ValueError('Reflection origin exceeds finite normal binary32')
        except (ValueError,OverflowError,struct.error) as error:raise ValueError('Reflection origin exceeds finite normal binary32') from error
        return result
    def vector(value):
        try:value=tuple(value)
        except TypeError as error:raise ValueError('Reflection origin vectors require three components') from error
        if len(value)!=3:raise ValueError('Reflection origin vectors require three components')
        return tuple(normal(v) for v in value)
    try:frame=tuple(vector(column) for column in frame_columns)
    except TypeError as error:raise ValueError('Reflection origin frame requires four XYZ columns') from error
    if len(frame)!=4:raise ValueError('Reflection origin frame requires four XYZ columns')
    sup,inf=vector(bounds_sup),vector(bounds_inf)
    def r(value):
        original=value
        try:
            if not math.isfinite(value):raise ValueError('Reflection origin derived arithmetic nonfinite')
            value=_rtz32(value)
        except (ValueError,OverflowError,struct.error) as error:raise ValueError('Reflection origin derived arithmetic exceeds binary32') from error
        if not math.isfinite(value) or (original!=0 and abs(value)<2**-126):raise ValueError('Reflection origin derived arithmetic exceeds finite normal binary32')
        return value
    # Source initializes ACC from the second bound, then subtracts its half.
    center=tuple(r(r(r(v+0.)-r(v*.5))+r(u*.5)) for u,v in zip(sup,inf))
    result=[]
    for axis in range(3):
        acc=r(frame[0][axis]*center[0]);acc=r(acc+r(frame[1][axis]*center[1]));acc=r(acc+r(frame[2][axis]*center[2]));result.append(r(acc+frame[3][axis]))
    return tuple(result)



@lru_cache(maxsize=1)
def frontend_reflection_write_mask():
    """Owned immutable write footprint of the recovered 256-square front-end warp.

    Every covered fragment writes all RGBA channels with fixed unity blending,
    no alpha/DATE rejection, and an always depth test. The 980 measured
    strip vertices leave 12,011 pixels untouched; this mask does not infer
    their prior contents or recover a different phase or target layout.
    """
    from .gsraster import triangle_coverage
    mask=bytearray(256*256)
    for columns in FRONTEND_FACE_WARPS:
        strip=frontend_warp_strip(columns)
        for i in range(2,len(strip)):
            indices=(i-2,i-1,i) if i%2==0 else (i-1,i-2,i)
            xy=tuple(strip[j][2:] for j in indices)
            for sample in triangle_coverage(xy,xyoffset=(2048,2048),scissor=(0,0,255,255)):
                mask[sample.y*256+sample.x]=1
    return bytes(mask)


def retain_frontend_reflection_history(current_rgba,previous_rgba):
    """Retain explicit previous destination bytes outside the measured warp.

    Both arguments are owned 256-square raw RGBA byte images. The recovered
    warp overwrites covered pixels independently of destination color; this
    merge carries only untouched pixels, without inventing initial history.
    No image lookup, source discovery, or phase selection is performed.
    """
    def image(value):
        if not isinstance(value,(bytes,bytearray,memoryview)):
            raise ValueError('Reflection history requires raw RGBA bytes')
        result=bytes(value)
        if len(result)!=256*256*4:
            raise ValueError('Reflection history requires a 256-square raw RGBA image')
        return result
    current=image(current_rgba);previous=image(previous_rgba)
    output=bytearray(current)
    for i,written in enumerate(frontend_reflection_write_mask()):
        if not written:output[i*4:i*4+4]=previous[i*4:i*4+4]
    return bytes(output)


def frontend_reflection_depth_destination(depth_images, *, initial_map):
    """Repack five explicit face Z24 images into the shared map destination.

    The measured Revenge front-end allocation places five contiguous PSMZ24
    depth images over the 256-square PSMCT32 sphere map. Inputs are owned
    little-endian uint32 depths in the 128/128/128/64/64 by128 face layout.
    Each value must fit24bits. Z24 writes preserve the upper byte from the
    explicit initial_map; no previous image or initialization is inferred.
    This models allocation aliasing, not source discovery or draw eligibility.
    Finite depth interpolation and native resource lifetime remain qualified
    separately from this address permutation.
    """
    from .pixels import PSMCT32_PAGE_BLOCKS
    def owned(value, size, label):
        if not isinstance(value,(bytes,bytearray,memoryview)):
            raise ValueError(label+' requires raw owned bytes')
        extent=value.nbytes if isinstance(value,memoryview) else len(value)
        if extent!=size:
            raise ValueError(label+' has an invalid byte length')
        return bytes(value)
    initial=owned(initial_map,256*256*4,'Reflection destination')
    try:images=tuple(depth_images)
    except TypeError as error:
        raise ValueError('Reflection depth alias requires five images') from error
    if len(images)!=5:
        raise ValueError('Reflection depth alias requires five images')
    dimensions=tuple((128 if i<3 else 64,128) for i in range(5))
    depths=[]
    for image,(width,height) in zip(images,dimensions):
        raw=owned(image,width*height*4,'Reflection face depth')
        values=struct.unpack('<'+'I'*(width*height),raw)
        if any(value>0xffffff for value in values):
            raise ValueError('Reflection face depth exceeds Z24')
        depths.append(values)
    def address(x,y,buffer_width,depth=False):
        page=(y//32)*buffer_width+x//64
        block=PSMCT32_PAGE_BLOCKS[(y&31)//8][(x&63)//8]
        if depth:block^=24
        word=((y&6)<<3)+((y&1)<<1)+(x&1)+((x&6)<<1)
        return page*8192+block*256+word*4
    packed=bytearray(256*256*4);base=0
    for values,(width,height) in zip(depths,dimensions):
        for y in range(height):
            for x in range(width):
                at=base+address(x,y,width//64,True)
                packed[at:at+3]=values[y*width+x].to_bytes(3,'little')
        base+=width*height*4
    result=bytearray(initial)
    for y in range(256):
        for x in range(256):
            at=(y*256+x)*4;source=address(x,y,4)
            result[at:at+3]=packed[source:source+3]
    return bytes(result)


def frontend_reflection_stq(s,t):
    """Normalize explicit unit ST at Q1 for the measured equal-Z warp.

    PCSX2 v2.6.3 GSState::FlushPrim clears low ST mantissa bits using
    min(9+max(expST,expQ)-expST,23) before rasterization. The recovered
    front-end warp has constant Z0/Q1; its Q mask is therefore unchanged.
    This finite software-renderer reference does not alter the literal VU
    producer or claim a general perspective/hardware precision model.
    """
    output=[]
    for value in (s,t):
        if type(value) not in (int,float) or not 0<=value<=1 or not math.isfinite(value):
            raise ValueError('Reflection ST requires finite unit numeric coordinates')
        word=struct.unpack('<I',struct.pack('<f',value))[0]
        exponent=(word>>23)&255
        word&=~((1<<min(9+max(exponent,127)-exponent,23))-1)
        output.append(struct.unpack('<f',struct.pack('<I',word))[0])
    return tuple(output)+(1.,)
