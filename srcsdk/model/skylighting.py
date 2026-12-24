"""Explicit PS2 solid-sky uniforms recovered from the Revenge prototype.

RenderComponent0x139F88..13A228 consumes one 80-byte sky parameter row.
Solid uniforms cover components 0/1/3/4 only; sun helpers provide explicit
corona and disk geometry. sky_bloom_update advances an explicit previous row
using declared slice records or the observed null-bank fallback. This module does not choose an environment, infer
coverage, rasterize clouds/sun, or generate a frame.
"Solid" identifies the source color/FIX branch. These components still bind
a procedural gradient texture; returned RGB is a vertex uniform before
texture modulation, not the final sky fragment color.
"""
import math
import struct
from dataclasses import dataclass


@dataclass(frozen=True)
class SolidSkyUniforms:
    component: int
    rgba: tuple
    alpha1: int


def _row(parameters):
    try:
        values = tuple(float(v) for v in parameters)
    except (TypeError, ValueError, OverflowError) as exc:
        raise ValueError("Sky parameters require 20 finite binary32 values") from exc
    if len(values) != 20 or not all(math.isfinite(v) for v in values):
        raise ValueError("Sky parameters require 20 finite binary32 values")
    try:
        values = struct.unpack('<20f', struct.pack('<20f', *values))
    except (struct.error, OverflowError) as exc:
        raise ValueError("Sky parameters exceed binary32") from exc
    if not all(math.isfinite(v) for v in values):
        raise ValueError("Sky parameters exceed finite binary32")
    return values


def _byte(value):
    # Native CVT.W.S followed by ANDI 0xff; finite signed32 domain only.
    if not -(1 << 31) <= value < (1 << 31):
        raise ValueError("Sky color conversion requires finite signed32 input")
    return math.trunc(value) & 255


def solid_component_uniforms(parameters, component):
    """Return native RGB/ALPHA1 from one explicit sky row and solid component.

    Exact prototype 0x13A120..174 truncates first RGB at row+24/28/32,
    retaining each low byte, with alpha 0. Components0/1 use row+36 for
    FIX, while 3/4 use row+56; its low byte is shifted right one. The
    source emits ALPHA selector 0xA8: Cs*FIX/128 with no destination term.
    Cs is the fragment color after the separately required texture stage.
    Native primitive coverage, enabled state and accepted-fragment tests
    remain the caller's responsibility. Components 2/5 are separate textured
    paths and are refused rather than approximated.
    """
    if type(component) is not int or component not in (0, 1, 3, 4):
        raise ValueError("Only declared solid sky components 0/1/3/4 are supported")
    row = _row(parameters)
    rgba = tuple(_byte(v) for v in row[6:9]) + (0,)
    fixed = _byte(row[9 if component < 2 else 14]) >> 1
    return SolidSkyUniforms(component, rgba, (fixed << 32) | 0xA8)


def finite_binary32(value):
    """Round a finite source geometry value to IEEE binary32 or refuse it."""
    try:
        result = struct.unpack('<f', struct.pack('<f', value))[0]
    except (OverflowError, struct.error) as exc:
        raise ValueError('Sun geometry exceeds finite binary32') from exc
    if not math.isfinite(result):
        raise ValueError('Sun geometry exceeds finite binary32')
    return result


# Internal source preparation retains its existing spelling.
_f32 = finite_binary32

def _vector3(values):
    try:
        values = tuple(float(v) for v in values)
    except (TypeError, ValueError, OverflowError) as exc:
        raise ValueError('Sun geometry requires three finite values') from exc
    if len(values) != 3:
        raise ValueError('Sun geometry requires three finite values')
    return tuple(_f32(v) for v in values)


def reflection_sun_direction(selected_direction):
    '''Prepare the explicit selected-player reflection sun direction.

    Revenge prototype2A7340 adds binary32 0.3 to the prepared player's Y;
    SetSun13A880 normalizes XYZ with the VU square-sum/reciprocal-root path.
    The input is the selected environment's prepared direction, not the
    authored ENVIRO direction (which Prepare negates separately). This finite
    binary32 reference does not select a player, negate an authored vector,
    infer enabled/visibility flags, or emulate VU reciprocal-root rounding.
    '''
    x, y, z = _vector3(selected_direction)
    y = _f32(y+_f32(.3))
    squares = tuple(_f32(v*v) for v in (x,y,z))
    length2 = _f32(_f32(squares[0]+squares[1])+squares[2])
    if length2 <= 0:
        raise ValueError('Reflection sun direction must be nondegenerate after bias')
    inverse = _f32(1/math.sqrt(length2))
    return tuple(_f32(v*inverse) for v in (x,y,z))


def _sun_billboard_corners(direction, center, radius):
    direction = _vector3(direction)
    center = _vector3(center)
    def add(a, b):
        return tuple(_f32(x+y) for x, y in zip(a, b))
    def sub(a, b):
        return tuple(_f32(x-y) for x, y in zip(a, b))
    def scale(a, b):
        return tuple(_f32(x*b) for x in a)
    def cross(a, b):
        return tuple(_f32(_f32(a[j]*b[k])-_f32(a[k]*b[j]))
                     for j, k in ((1, 2), (2, 0), (0, 1)))
    def length_squared(a):
        squares = tuple(_f32(x*x) for x in a)
        return _f32(_f32(squares[0]+squares[1])+squares[2])
    def normalized(a):
        length2 = length_squared(a)
        if length2 <= 0:
            raise ValueError('Sun direction is parallel to the billboard up axis')
        return scale(a, _f32(1/math.sqrt(length2)))
    if abs(length_squared(direction)-1) > 1e-5:
        raise ValueError('Sun direction must already be normalized')
    right = normalized(cross(direction, (0., 1., 0.)))
    up = scale(normalized(cross(right, direction)), radius)
    right = scale(right, radius)
    origin = add(center, scale(direction, 50.))
    first = add(sub(origin, right), up)
    second = add(add(origin, right), up)
    third = sub(sub(origin, right), up)
    fourth = sub(add(origin, right), up)
    return first, second, third, fourth


def sun_corona_grid(direction, center):
    '''Build the explicit 4x4 reflection-corona position/UV grid.

    Revenge prototype PrepareEnvmapSunCoronaData0x13C348 constructs a
    billboard at center+50*direction with two normalized cross-product axes
    of radius25. Source0x13C108/230 interpolates edges, then rows, at
    binary32 one-third increments. Direction is the caller's already
    normalized reflection input; this function does not add the caller's
    y offset, select an environment, infer visibility, or emit GS state.
    Binary32 algebra is a reference, not a bit-exact VU rsqrt emulator.
    '''
    corners = _sun_billboard_corners(direction, center, 25.)
    positions = [None]*16
    for index, point in zip((0, 3, 12, 15), corners):
        positions[index] = point
    third = _f32(1/3)
    def interpolate(a, b, t):
        # VADDA start; VMSUBA start*t; VMADD end*t.
        return tuple(_f32(_f32(x-_f32(x*t))+_f32(y*t))
                     for x, y in zip(a, b))
    for k in (1, 2):
        t = _f32(k*third)
        positions[k*4] = interpolate(positions[0], positions[12], t)
        positions[k*4+3] = interpolate(positions[3], positions[15], t)
    for row in range(4):
        for k in (1, 2):
            positions[row*4+k] = interpolate(positions[row*4],
                                             positions[row*4+3], _f32(k*third))
    uv = tuple((_f32(col*third) if col < 3 else 1.,
                _f32(row*third) if row < 3 else 1.)
               for row in range(4) for col in range(4))
    return tuple(positions), uv


def sun_disk_quad(direction, center):
    '''Return the explicit reflection sun disk positions and UVs.

    Source0x13C888 uses the same normalized direction/center construction as
    the corona, with radius1.5 and corner order (top-left, top-right,
    bottom-left, bottom-right). Native camera visibility, colors, alpha,
    texture and GS state remain separate caller inputs. Binary32 algebra
    does not emulate VU rsqrt bit for bit.
    '''
    return (_sun_billboard_corners(direction, center, 1.5),
            ((0.,0.), (1.,0.), (0.,1.), (1.,1.)))


@dataclass(frozen=True)
class BackdropSpriteBatch:
    blend_mode: int
    corners: tuple
    uv: tuple


def backdrop_sprite_plan(parameters):
    '''Return the three explicit procedural backdrop sprite batches.

    Revenge prototype RenderBackdropTexture0x2A75B8 uses a64x32 target,
    two full rectangles and13 fog-gradient strips. Rows16/17/18 control
    gradient lookup coordinates. Source2D color scaling, texture pixels,
    GS alpha/frame/write state, coverage and rasterization remain separate.
    Mode IDs3/7/4 are the source Gt2dRenderer selectors, not GUI defaults.
    '''
    row = _row(parameters)
    x = _f32(-row[16]+15.5)
    x2 = _f32(x+1.)
    base = (((0.,0.),(64.,32.)),)
    base_uv = (((row[18],1/64), (row[18],1+1/64)),)
    corners, uv = [], []
    def intensity(height):
        root = _f32(math.sqrt(_f32(height*_f32(1/24))))
        value = _f32(_f32(1.-root)-row[17])
        value = _f32(_f32(.5-value)*24.)
        return min(24., value)
    last = intensity(0)
    for height in range(0,24,2):
        following = intensity(height+2)
        corners.append(((0.,float(height)),(64.,float(height+2))))
        uv.append(((x,_f32(last/32)),(x2,_f32(following/32))))
        last = following
    corners.append(((0.,24.),(64.,32.)))
    uv.append(((x,.765625),(x2,1.015625)))
    final_u = _f32(row[18]+.5)
    final_uv = (((final_u,1/64),(final_u,1+1/64)),)
    return (BackdropSpriteBatch(3,base,base_uv),
            BackdropSpriteBatch(7,tuple(corners),tuple(uv)),
            BackdropSpriteBatch(4,base,final_uv))


def sky_bloom_update(previous, slice_records, selected_slice, *,
                     environment_specular, environment_intensity,
                     bloom_defaults, debug_override):
    '''Advance one explicit Revenge-prototype sky-bloom update.

    Source1596F8 consumes the previous20-float row, a packed little-endian
    array of declared24-byte CB4SliceEnvironmentStruct records, and an
    explicit unsigned16 selected slice. For strictly increasing record
    indices, its interior interpolation numerator is zero: select the left
    entry, with the terminal entry an unconditional fallback. This function
    preserves that source behavior rather than inventing distance blending.

    Environment specular RGB/current-player intensity and the two global
    bloom defaults are explicit finite inputs. The debug-override path is
    refused unless explicitly disabled. Native scene selection, trigger
    overrides, EE exceptional/denormal arithmetic and frame rendering are
    not inferred. Arithmetic is a finite binary32 reference.
    '''
    if type(debug_override) is not bool or debug_override:
        raise ValueError('Sky bloom requires an explicitly disabled debug override')
    if type(selected_slice) is not int or not 0 <= selected_slice <= 65535:
        raise ValueError('Sky bloom selected slice requires an unsigned16 integer')
    prior = _row(previous)
    if not isinstance(slice_records, (bytes, bytearray, memoryview)):
        raise TypeError('Sky bloom slice records require packed bytes')
    records = bytes(slice_records)
    if len(records) % 24 or len(records) > 65536*24:
        raise ValueError('Sky bloom records require a bounded24-byte array')
    specular = _vector3(environment_specular)
    try:
        intensity = _f32(float(environment_intensity))
        defaults = tuple(_f32(float(v)) for v in bloom_defaults)
    except (TypeError, ValueError, OverflowError) as exc:
        raise ValueError('Sky bloom environment/defaults require finite binary32') from exc
    if len(defaults) != 2:
        raise ValueError('Sky bloom requires threshold and world-bloom defaults')
    starts = tuple(struct.unpack_from('<i', records, at)[0]
                   for at in range(0, len(records), 24))
    if any(a >= b for a, b in zip(starts, starts[1:])):
        raise ValueError('Sky bloom slice indices must strictly increase')
    targets = list(prior)
    for index in (0,1,2,4,5):
        targets[index] = _f32(prior[index]*255.)
    for index in range(6,15):
        targets[index] = float(_byte(prior[index]))
    if starts:
        chosen = len(starts)-1
        for index in range(len(starts)-1):
            if starts[index] <= selected_slice < starts[index+1]:
                chosen = index
                break
        at = chosen*24
        flags = records[at+20]
        targets[6:10] = map(float, records[at+4:at+8])
        targets[10:13] = map(float, records[at+12:at+15])
        targets[13] = float(records[at+19])
        targets[14] = float(records[at+18])
        targets[5] = float(records[at+15])
        if flags & 1:
            targets[0:3] = tuple(_f32(v*255.) for v in specular)
            targets[4] = _f32(intensity*255.)
        else:
            targets[0:3] = map(float, records[at+8:at+11])
            targets[4] = float(records[at+11])
        if flags & 2:
            targets[15:17] = tuple(_f32(v*255.) for v in defaults)
        else:
            targets[15:17] = map(float, records[at+16:at+18])
    for index in (0,1,2,4,5):
        targets[index] = _f32(targets[index]*(1/256))
    for index in (15,16):
        targets[index] = _f32(targets[index]/255.)
    out = list(prior)
    for index in (0,1,2,4,5,15,16):
        out[index] = _f32(_f32(prior[index]*_f32(.97)) +
                          _f32(targets[index]*_f32(.03)))
    for index in range(6,15):
        out[index] = _f32(_f32(prior[index]*_f32(.94)) +
                          _f32(targets[index]*_f32(.06)))
    return tuple(out)


def prepare_sky_bloom(previous, *, environment_specular, bloom_defaults):
    '''Initialize the native sky-bloom row with explicit retained state.

    Revenge prototype159678 copies environment specular RGBA and initializes
    fields4..16. Fields17..19 remain from the supplied previous row, as in
    the source; this API does not assume an uninitialized object's contents.
    The two defaults are threshold and world-bloom intensity. Environment
    selection and subsequent per-frame updates remain separate operations.
    '''
    prior = _row(previous)
    try:
        specular = tuple(_f32(float(v)) for v in environment_specular)
        defaults = tuple(_f32(float(v)) for v in bloom_defaults)
    except (TypeError, ValueError, OverflowError) as exc:
        raise ValueError('Sky bloom initialization requires finite binary32 inputs') from exc
    if len(specular) != 4 or len(defaults) != 2:
        raise ValueError('Sky bloom initialization requires specular RGBA and two defaults')
    return (specular + (1., struct.unpack('<f', bytes.fromhex('8180003f'))[0]) +
            (128.,)*8 + (64.,) + defaults + prior[17:20])


def sky_lookup_coordinates(prepared_direction):
    '''Compute explicit player-row sky-gradient coordinates from direction.

    Revenge prototype2A7998 writes row fields16/17 from the selected prepared
    sun direction. Horizontal phase preserves the native octant branches and
    binary32 1/(2*pi) literal; vertical lookup is the signed square-root warp
    of Y. This finite reference uses host atan2/sqrt with binary32 staging;
    it does not emulate the original EE math library bit for bit. Direction
    selection, local overrides and animated phase field18 remain separate.
    '''
    x,y,z = _vector3(prepared_direction)
    if not -1. <= y <= 1. or (x == 0. and z == 0.):
        raise ValueError('Sky lookup requires Y in [-1,1] and a horizontal direction')
    k = struct.unpack('<f',struct.pack('<I',0x3E22F983))[0]
    def angle(a,b):
        return _f32(_f32(math.atan2(a,b))*k)
    if z >= 0.:
        if x >= 0.:
            u = angle(z,x) if z < x else _f32(.25-angle(x,z))
        else:
            u = _f32(.25+angle(-x,z)) if -x < z else _f32(.5-angle(z,-x))
    elif x < 0.:
        u = _f32(.5+angle(-z,-x)) if x < z else _f32(.75-angle(-x,-z))
    else:
        u = _f32(.75+angle(x,-z)) if x < -z else _f32(1.-angle(-z,x))
    v = (_f32(1.-_f32(math.sqrt(_f32(1.-y)))) if y >= 0. else
         _f32(_f32(math.sqrt(_f32(1.+y)))-1.))
    return u,v


def _rtz32(value):
    # Finite binary32 toward zero; this is an arithmetic reference, not the
    # VU exceptional-value/denormal pipeline. Every operation is staged.
    rounded = _f32(value)
    if abs(rounded) > abs(value):
        bits = struct.unpack('<I', struct.pack('<f', rounded))[0]
        rounded = struct.unpack('<f', struct.pack('<I', bits-1))[0]
    return rounded


def local_environment_blend(previous, start, end, factor):
    '''Apply the explicit local sun-angle/intensity blend to one player row.

    Revenge prototype2A81A0..2A83C4 clamps only the blend's endpoint choice,
    interpolates three authored floats, converts degrees using3C8EFA35, then
    evaluates the original folded VU polynomial. Writes row7 (environment
    intensity) and row12..14 (prepared sun XYZ); all other fields, including
    row15/W, are retained. Angles are explicitly bounded to[-360,360]degrees.
    No track/player/position, local override enablement, or table is selected.

    Thirty-six isolated original-function controls match all108 direction
    components bit for bit; intensity differs by at most one binary32 step.
    This finite arithmetic reference does not promise universal EE/VU bit
    equivalence, exceptional values, or complete environment preparation.
    '''
    row = list(_row(previous))
    a, b = _vector3(start), _vector3(end)
    try:
        f = _f32(float(factor))
    except (TypeError, ValueError, OverflowError) as exc:
        raise ValueError('Local environment factor requires finite binary32') from exc
    if any(abs(v) > 360 for vector in (a,b) for v in vector[:2]):
        raise ValueError('Local environment angles must be within[-360,360]degrees')
    r = _rtz32
    values = a if f <= 0 else b if f >= 1 else tuple(
        r(x+r(r(y-x)*f)) for x,y in zip(a,b))
    def word(bits):
        return struct.unpack('<f', struct.pack('<I', bits))[0]
    def polynomial(angle):
        x = abs(angle)
        acc = r(x*word(0xBE22F983))
        acc = r(acc-word(0x4B400000))
        acc = r(acc+word(0x4B400000))
        acc = r(acc-r(x*word(0xBE22F983)))
        x = r(abs(r(acc-.5))-.25)
        x2 = r(x*x); x4 = r(x2*x2); x8 = r(x4*x4)
        cubic = r(r(x*word(0xC2992661))*x2)
        acc = r(r(x*word(0xC2255DE0))*x2)
        acc = r(acc+r(cubic*x4))
        acc = r(acc+r(r(x*word(0x42A33457))*x4))
        acc = r(acc+r(x*word(0x40C90FDA)))
        return r(acc+r(r(x*word(0x421ED7B7))*x8))
    phi, theta = (r(v*word(0x3C8EFA35)) for v in values[:2])
    sin_phi, cos_phi, sin_theta, cos_theta = (
        polynomial(r(phi-word(0x3FC90FDB))), polynomial(phi),
        polynomial(r(theta-word(0x3FC90FDB))), polynomial(theta))
    row[7] = values[2]
    row[12:15] = (r(cos_theta*cos_phi), sin_theta, r(cos_theta*sin_phi))
    return tuple(row)


def initial_player_environment(environment_info, source_sun_direction, *,
                               animated_phase, retained_field19):
    """Assemble an explicit source environment/player row, not a bloom row.

    Revenge2A6ED0..2A6EE8 copies the selected48-byte CB4EnvironmentInfo;
    loading at2A6D10..2A6D20 negates source sunXYZ and retains its opaqueW.
    The per-player update computes gradient lookup coordinates at2A7998.
    Animated field18 and retained field19 are explicit caller inputs: the
    null-GT2D branch uses1/64, but selecting that branch/history is not this
    function's job. Local angle/intensity overrides and environment/time/player
    selection remain separate. This is not the20-float sky-bloom structure.

    One held original source/captured environment control is byte-exact; the
    shared lookup arithmetic has its separately documented native bound.
    """
    def group(values,count,name):
        try:
            values=tuple(_f32(float(v)) for v in values)
        except (TypeError,ValueError,OverflowError) as exc:
            raise ValueError(name+' requires finite binary32 components') from exc
        if len(values)!=count:
            raise ValueError(name+' requires%d components'%count)
        return values
    info=group(environment_info,12,'Selected environment info')
    direction=group(source_sun_direction,4,'Source sun direction')
    phase,retained=group((animated_phase,retained_field19),2,'Explicit player state')
    prepared=tuple(0.0-v for v in direction[:3])+direction[3:]
    return info+prepared+sky_lookup_coordinates(prepared[:3])+(phase,retained)


@dataclass(frozen=True)
class SkyCameraUniforms:
    vectors: tuple
    phase_residual: float

def sky_camera_uniforms(projection_columns,viewport_scale,viewport_bias,
                        guard_x,guard_y,*,phase,height):
    """Construct the seven sky camera vectors written by SetupCamera139C58.

    The explicit three XYZ projection columns correspond to selected-camera
    bytes224..271; this is not the vehicle/track ten-vector upload. Scale,
    bias and guard pairs are separate selected-camera fields. Phase and height
    are the caller's original F12/F13 controls, not inferred time or position.
    The returned scalar is the source's doubled-phase conversion residual.
    Two trailing packet-header quadwords remain untouched by that function
    and are deliberately absent here. Thirty original function controls
    match840 vector words and30 scalar words exactly in the measured finite
    domain, including packed signed-zero inputs; all960 retained bytes survive and five held sky prefixes match.
    This reference does not emit sky geometry, choose eligibility/history,
    initialize untouched headers or select a scene/player/camera.
    """
    def vector(values,count,name):
        try:
            values=tuple(values)
            if len(values)!=count or any(type(v) not in (int,float) for v in values):
                raise ValueError(name+' requires explicit finite binary32 components')
            result=tuple(_f32(float(v)) for v in values)
        except (TypeError,ValueError,OverflowError) as error:
            raise ValueError(name+' requires explicit finite binary32 components') from error
        if any(0<abs(v)<2**-126 for v in result):
            raise ValueError(name+' subnormal arithmetic is outside the finite reference')
        return result
    try:columns=tuple(vector(c,3,'Sky projection column') for c in projection_columns)
    except TypeError as error:raise ValueError('Sky projection requires three columns') from error
    if len(columns)!=3:raise ValueError('Sky projection requires three columns')
    scale=vector(viewport_scale,2,'Viewport scale');bias=vector(viewport_bias,2,'Viewport bias')
    x=vector(guard_x,2,'Horizontal guard');y=vector(guard_y,2,'Vertical guard')
    phase,height=vector((phase,height),2,'Sky controls')
    r=_rtz32
    doubled=r(phase+phase)
    if not -2147483648<=doubled<2147483648:
        raise ValueError('Sky phase integer conversion exceeds signed32')
    converted=r(float(math.trunc(doubled)))
    residual=r(doubled-r(converted+1.))
    word=lambda value:struct.unpack('<f',struct.pack('<I',value))[0]
    vectors=tuple(tuple(0.0+v for v in c)+(0.0+c[2],) for c in columns)+((0.,0.+(-height),0.,0.),
        scale+bias,x+(word(0xB951B82A),5.),y+(word(0x3F800150),word(0x38D1B717)))
    return SkyCameraUniforms(vectors,residual)


def sky_camera_uniforms_from_state(camera_state, *, phase, height):
    """Read sky camera fields from an explicit 560-byte prototype camera.

    The caller owns selection of the camera, phase and height. Only the
    projection and viewport fields consumed by SetupCamera139C58 are read;
    unrelated opaque camera bytes are retained by the caller and not parsed.
    This does not infer scene history or initialize packet headers.
    """
    raw = _sky_state_bytes(camera_state, 560, 'Sky camera state')
    columns = tuple(struct.unpack_from('<3f', raw, 224 + 16*i)
                    for i in range(3))
    return sky_camera_uniforms(columns,
        struct.unpack_from('<2f', raw, 352),
        struct.unpack_from('<2f', raw, 368),
        struct.unpack_from('<2f', raw, 384),
        struct.unpack_from('<2f', raw, 400), phase=phase, height=height)


def initialize_sky_component(record,*,component,retained_binding):
    """Initialize one explicit native sky component, retaining its texture binding.

    Revenge prototype1393B0 consumes a32-byte source template, component index
    and untouched16-byte texture binding. The returned144 bytes preserve the
    source packet state, opaque integer at template+8 and retained binding.
    This does not discover textures, apply runtime color/blend overrides,
    select component eligibility or render sky geometry.

    Ten original-function controls match359/360 words exactly; six authored
    templates and seven held geometry prefixes match completely. One synthetic
    UV coefficient differs by two binary32 steps. Arithmetic follows source
    order with finite RTZ32 stages and nearest divisions; this is not universal
    EE FPU bit equivalence. Nonfinite/subnormal source floats and zero counts
    or singular UV intervals refuse. Template word8 is opaque, not a float.
    """
    if not isinstance(record,(bytes,bytearray,memoryview)):
        raise ValueError('Sky component requires one32-byte source record')
    if type(component) is not int or not 0<=component<6:
        raise ValueError('Sky component index requires0..5')
    if not isinstance(retained_binding,(bytes,bytearray,memoryview)):
        raise ValueError('Sky component requires explicit retained16-byte binding')
    record=bytes(record);binding=bytes(retained_binding)
    if len(record)!=32 or len(binding)!=16:
        raise ValueError('Sky source record and retained binding require exactly32 and16 bytes')
    values=tuple(struct.unpack_from('<f',record,at)[0] for at in (0,4,12,16,20,24))
    if any(not math.isfinite(v) or 0<abs(v)<2**-126 for v in values):
        raise ValueError('Sky component source floats exceed the finite normal domain')
    start,end,pole,span,top,bottom=values
    horizontal,vertical,mode,blend=record[28:32]
    if not horizontal or not vertical:
        raise ValueError('Sky component counts must be positive')
    r=_rtz32;output=bytearray(144);output[112:128]=binding
    def store(offset,value):struct.pack_into('<f',output,offset,_f32(value))
    store(0,_f32(1./horizontal));store(4,pole)
    struct.pack_into('<2I',output,8,horizontal,struct.unpack_from('<I',record,8)[0])
    store(16,_f32(r(end-start)/vertical));store(20,start)
    struct.pack_into('<2I',output,24,vertical,mode)
    if mode!=1:
        a=r(r(start+start)-r(start*start));b=r(r(end+end)-r(end*end))
        denominator=r(b-a)
        if not denominator:raise ValueError('Sky component UV interval is singular')
        inverse=_f32(1./denominator)
        store(36,_f32(span/horizontal))
        store(40,r(r(r(top*b)-r(bottom*a))*inverse))
        store(44,r(r(bottom-top)*inverse))
    if blend:
        color=(64,)*4;test=0x3140B;alpha=0x44;mask=0xFF00000000000000
    else:
        color=(128,128,128,32 if component==0 else 0);test=0x30000;alpha=0x88;mask=0
    struct.pack_into('<4I',output,48,*color)
    for offset,pair in ((64,(test,0x47)),(80,(alpha,0x42)),(96,(4,8)),(128,(mask,0))):
        struct.pack_into('<2Q',output,offset,*pair)
    return bytes(output)


@dataclass(frozen=True)
class SkyGeometryStrip:
    positions: tuple
    uv: tuple
    rgba: tuple
    angular_group: int
    quarter: int
    camera_xz_columns: tuple
    y_scale: float

def sky_component_strips(component):
    """Recover meaningful source sky strips before camera/projection/clipping.

    Revenge prototype VU4631D0 instructions0..272 generate vertical ring pairs
    using the source polynomial and sequential UV operations. Returned XYZ
    stays in the unrotated source basis. Each strip declares which selected
    camera X/Z columns and signs to use, plus the source pole's Y-column scale.
    UV is already quarter-adjusted and must not be rotated again. Texture
    binding, camera preparation, packet padding/fog/ADC, clipping, GS state,
    eligibility and drawing remain separate; no uninitialized padding is
    synthesized. Mode0 uses cylindrical UV; any nonzero mode uses planar UV.

    First-strip and selected-call original-generator witnesses cover87 controls
    and13842 meaningful words,13728 exact, with maximum absolute difference
    2**-24 in the measured domain. Selected-call extraction skips projection
    and does not claim its register-clobber behavior or universal VU precision.
    Explicit supported topology is H8..252 divisible4 and V1..25, preserving
    the original generator's count and nonoverlapping geometry/scratch bounds.
    """
    if not isinstance(component,(bytes,bytearray,memoryview)):
        raise ValueError('Sky component requires a144-byte byte buffer')
    try:
        if memoryview(component).nbytes!=144:
            raise ValueError('Sky component requires144bytes')
        component=bytes(component)
    except (TypeError,ValueError) as error:
        raise ValueError('Sky component requires a144-byte byte buffer') from error
    if len(component)!=144:raise ValueError('Sky component requires144bytes')
    step,pole=struct.unpack_from('<2f',component)
    horizontal=struct.unpack_from('<I',component,8)[0]
    vertical=struct.unpack_from('<I',component,24)[0]
    mode=struct.unpack_from('<I',component,28)[0]
    if horizontal<8 or horizontal%4 or horizontal>252 or not 1<=vertical<=25:
        raise ValueError('Source sky strip topology exceeds explicit supported domain')
    band,start=struct.unpack_from('<2f',component,16)
    u,du,top,slope=struct.unpack_from('<4f',component,32)
    if any(not math.isfinite(v) or 0<abs(v)<2**-126 for v in (step,pole,band,start,u,du,top,slope)):
        raise ValueError('Sky geometry requires finite normal source parameters')
    rgba=struct.unpack_from('<4I',component,48)
    def r(value):
        answer=_rtz32(value)
        if 0<abs(answer)<2**-126:
            raise ValueError('Sky geometry subnormal arithmetic is outside the finite reference')
        return answer
    k=tuple(struct.unpack('<f',struct.pack('<I',v))[0] for v in (0x419DC51D,0x4281C2B8,0x42AAC215,0x4270C264,0x41D337BD))
    def wave(angle):
        x=r(angle*angle);x2=r(x*x);x3=r(x2*x);x4=r(x2*x2);x5=r(x3*x2)
        acc=r(1.-r(x*k[0]));acc=r(acc+r(x2*k[1]));acc=r(acc-r(x3*k[2]));acc=r(acc+r(x4*k[3]));return r(acc-r(x5*k[4]))
    quarter=r(r(du*.25)*horizontal);half=r(horizontal*r(du*.5));threequarter=r(r(du*.75)*horizontal)
    strips=[];angle=0.
    for group in range(horizontal//4):
        following=r(angle+step)
        ca,sa=(1.,0.) if group==0 else (wave(angle),wave(r(angle-.25)))
        cb,sb=(0.,1.) if group==horizontal//4-1 else (wave(following),wave(r(following-.25)))
        ring=[];t=start
        for row in range(vertical+1):
            square=r(t*t);radius=r(1.-square);y=r(r(t+t)-square)
            pair=((r(ca*radius),y,r(sa*radius)),(r(cb*radius),y,r(sb*radius)))
            ring.append(pair);t=r(t+band)
        nextu=r(u+du)
        for rotation,offset in enumerate((0.,half,quarter,threequarter)):
            ua,ub=(u,nextu) if rotation==0 else (r(r(nextu+offset)-du),r(nextu+offset))
            positions=[];coordinates=[]
            for pair in ring:
                for side,point in enumerate(pair):
                    if mode:
                        uv=(r(.5+r(.5*point[0])),r(.5+r(.5*point[2])))
                        if rotation>=1:uv=tuple(r(1.-v) for v in uv)
                        if rotation>=2:uv=(uv[1],r(1.-uv[0]))
                        if rotation==3:uv=tuple(r(1.-v) for v in uv)
                    else:uv=((ua,ub)[side],r(top+r(point[1]*slope)))
                    positions.append(point);coordinates.append(uv)
            columns=(((0,1),(2,1)),((0,-1),(2,-1)),((2,1),(0,-1)),((2,-1),(0,1)))[rotation]
            strips.append(SkyGeometryStrip(tuple(positions),tuple(coordinates),rgba,group,rotation,columns,pole))
        u=nextu;angle=following
    return tuple(strips)


@dataclass(frozen=True)
class ProjectedSkyVertex:
    xyz: tuple
    stq: tuple

def _sky_projection_inputs(strip,camera,depth_word):
    if not isinstance(strip,SkyGeometryStrip) or not isinstance(camera,SkyCameraUniforms):
        raise ValueError('Sky projection requires typed source strip and camera')
    if type(depth_word) is not int or depth_word not in (0,1):
        raise ValueError('Sky depth word requires explicit observed0or1')
    def vector(values,count,label):
        try:
            values=tuple(values)
            if len(values)!=count or any(type(v) not in (int,float) for v in values):
                raise ValueError(label+' requires finite binary32 components')
            result=tuple(_f32(float(v)) for v in values)
        except (TypeError,ValueError,OverflowError) as error:
            raise ValueError(label+' requires finite binary32 components') from error
        if any(0<abs(v)<2**-126 or (v==0 and original!=0) for v,original in zip(result,values)):
            raise ValueError(label+' subnormal/underflow input is outside the finite reference')
        return result
    try:
        points=tuple(vector(p,3,'Sky position') for p in strip.positions)
        uvs=tuple(vector(p,2,'Sky UV') for p in strip.uv)
        values=tuple(vector(v,4,'Sky camera vector') for v in camera.vectors)
        rgba=tuple(strip.rgba);basis=tuple(tuple(row) for row in strip.camera_xz_columns)
    except TypeError as error:
        raise ValueError('Sky projection requires aligned explicit source fields') from error
    if len(values)!=7 or not 4<=len(points)<=52 or len(points)%2 or len(points)!=len(uvs):
        raise ValueError('Sky projection requires seven camera vectors and aligned bounded ring pairs')
    if len(rgba)!=4 or any(type(v) is not int or not 0<=v<=0xFFFFFFFF for v in rgba):
        raise ValueError('Sky source color requires four opaque uint32 words')
    if type(strip.angular_group) is not int or not 0<=strip.angular_group<=62 or type(strip.quarter) is not int or not 0<=strip.quarter<=3:
        raise ValueError('Sky strip group/quarter is outside source topology')
    canonical=(((0,1),(2,1)),((0,-1),(2,-1)),((2,1),(0,-1)),((2,-1),(0,1)))[strip.quarter]
    if basis!=canonical or any(type(v) is not int for row in basis for v in row):
        raise ValueError('Sky strip camera quarter basis is not canonical')
    pole=vector((strip.y_scale,),1,'Sky pole')[0]
    word=lambda v:struct.unpack('<f',struct.pack('<I',v))[0]
    if (any(v[2]!=v[3] for v in values[:3]) or any(values[3][i]!=0 for i in (0,2,3)) or
        values[5][2:]!=(word(0xB951B82A),5.) or values[6][2:]!=(word(0x3F800150),word(0x38D1B717))):
        raise ValueError('Sky camera is outside the source seven-vector layout')
    if any(v<=0 for v in values[4][:2]+values[5][:2]+values[6][:2]):
        raise ValueError('Sky viewport scale and guard pairs must be positive')
    def r(value):
        answer=_rtz32(value)
        if value!=0 and (answer==0 or abs(answer)<2**-126):
            raise ValueError('Sky projection arithmetic is outside normal binary32')
        return answer
    return points,uvs,values,pole,basis,rgba,r


def _sky_projection_columns(values,pole,basis,r):
    scale=values[4][:2]
    columns=[]
    for col in values[:4]:
        half=r(col[3]*.5)
        columns.append((r(r(col[0]-half)*scale[0]),r(r(col[1]-half)*scale[1]),0.,col[3]))
    columns[1]=tuple(r(v*pole) for v in columns[1])
    x,z=basis
    selected=(tuple(r(v*x[1]) for v in columns[x[0]]),columns[1],tuple(r(v*z[1]) for v in columns[z[0]]),columns[3])
    return selected


def project_sky_strip(strip,camera,*,depth_word):
    """Project one explicit source sky strip that is entirely inside all guards.

    Revenge sky VU4631D0 preconditions the seven camera vectors, applies the
    declared source quarter basis and pole Y scale, then stages native XY/W,
    reciprocal, GS viewport bias and signed FTOI4 XYZ. Constant depth_word is
    the observed opaque component header word0/1, not inferred distance.
    UV has already been quarter-adjusted by sky_component_strips.

    Original first/selected-return controls retain intervening native projection
    clobbers:2448 vertices match7344 XYZ and7344 STQ words exactly in144 finite
    controls. This is a measured unclipped stage, not universal VU precision,
    full packet state or drawing. Any vertex outside any of the six source
    guard planes refuses; clipping is deliberately absent. Padding/fog/ADC,
    texture/eligibility/history, camera selection and GS submission are separate.
    """
    points,uvs,values,pole,basis,rgba,r=_sky_projection_inputs(strip,camera,depth_word)
    bias=values[4][2:]
    selected=_sky_projection_columns(values,pole,basis,r)
    output=[]
    for point,uv in zip(points,uvs):
        clip=[]
        for axis in (0,1,3):
            acc=selected[3][axis]
            for i in range(3):acc=r(acc+r(selected[i][axis]*point[i]))
            clip.append(acc)
        px,py,pw=clip
        if pw<=0:raise ValueError('Sky projection requires positive W')
        proxy=(r(px*values[5][1]),r(py*values[6][1]),r(values[5][2]+r(values[6][2]*pw)))
        if any(abs(v)>pw for v in proxy):raise ValueError('Sky projection requires all strip vertices inside guard planes')
        q=r(1./pw)
        xy=tuple(math.trunc(r(r(b+r(v*q))*16.)) for v,b in zip((px,py),bias))
        if any(not -2147483648<=v<2147483648 for v in xy):
            raise ValueError('Sky projected FTOI4 is outside signed32')
        output.append(ProjectedSkyVertex(xy+(depth_word,),tuple(r(v*q) for v in uv)+(q,)))
    return tuple(output)


@dataclass(frozen=True)
class ClippedSkyVertex:
    xyz: tuple
    stq: tuple
    rgba: tuple


@dataclass(frozen=True)
class SkyClippedStrip:
    triangles: tuple
    plane_intersections: tuple


def _sky_polygon_triangles(projected,strip_index):
    """Expand source endpoint traversal while preserving input-strip winding."""
    # The source consumes alternating front/back endpoints (VU 569–620).
    # Start with the exchanged pair, then alternate the remaining ends.
    ordered=list(projected[1:2])+list(projected[:1])
    low=2;high=len(projected)-1;front=True
    while low<=high:
        if front:ordered.append(projected[low]);low+=1
        else:ordered.append(projected[high]);high-=1
        front=not front
    triangles=[]
    for index in range(2,len(ordered)):
        a,b,c=ordered[index-2:index+1]
        triangles.append((b,a,c) if (strip_index+index)%2==0 else (a,b,c))
    return tuple(triangles)


def clip_sky_strip(strip,camera,*,depth_word):
    """Clip explicit source sky triangles against six recovered camera planes.

    Returns immutable projected triangle vertices and intersection counts in
    source order:near,far,Ynegative,Ypositive,Xnegative,Xpositive. The literal
    near/far controls differ from the conservative Z dispatch proxy used by
    the unclipped path. Each multiply is rounded before its following ADD/SUB, as in the measured
    sky VU stages. Conservative proxy dispatch/culling and per-plane gating precede literal
    clipping, preserving the source threshold bands. Endpoint-strip expansion
    preserves source strip winding parity. Weighted cross-intersections retain source barycentric UV
    attributes; source color channels here must be explicit8-bit words and
    remain unchanged, matching the original packed color stores.

    One hundred eight original two-triangle controls match exact sample coverage in
    two declared128/148pixel diagnostic windows. Measured nearest-vertex
    positions match signed FTOI4 words; original packed colors match exactly.
    Degenerate geometry does not establish STQ vertex correspondence; sample
    coverage alone is not attribute or GS interpolation equivalence. These are
    workload diagnostics, not universal error bounds.
    Seventy additional single-kick controls match all 436 full XYZ/STQ/RGBA
    records and 196 triangle multiplicities exactly, including literal far-plane
    crossings, with winding and cyclic order normalized. SDK strip orientation
    is tested separately; native orientation and raster interpolation remain
    separately qualified.
    Logical triangles omit native ADC packet stitching. Constant source colors remove provoking-vertex color ambiguity.
    Padding/fog/ADC, GS submission,
    arbitrary exceptional VU arithmetic and whole-frame equivalence are absent.
    """
    points,uvs,v,pole,basis,rgba,r=_sky_projection_inputs(strip,camera,depth_word)
    if any(channel>255 for channel in rgba):
        raise ValueError('Sky clipping requires explicit8-bit source color words')
    bias=v[4][2:];columns=_sky_projection_columns(v,pole,basis,r)
    transformed=[]
    for p in points:
        out=[]
        for axis in (0,1,3):
            acc=columns[3][axis]
            for j in range(3):acc=r(acc+r(columns[j][axis]*p[j]))
            out.append(acc)
        transformed.append(tuple(out))
    def proxy_flags(p):
        px=r(p[0]*v[5][1]);py=r(p[1]*v[6][1]);pz=r(v[5][2]+r(v[6][2]*p[2]));w=p[2]
        return (pz < -w,pz > w,py < -w,py > w,px < -w,px > w)
    initial_flags=tuple(proxy_flags(p) for p in transformed)
    if any(all(flags[plane] for flags in initial_flags) for plane in range(6)):
        return SkyClippedStrip((),(0,)*6)
    if not any(any(flags) for flags in initial_flags):
        prepared=project_sky_strip(strip,camera,depth_word=depth_word)
        vertices=tuple(ClippedSkyVertex(p.xyz,p.stq,rgba) for p in prepared)
        triangles=[]
        for i in range(2,len(vertices)):
            indices=(i-2,i-1,i) if i%2==0 else (i-1,i-2,i)
            triangles.append(tuple(vertices[j] for j in indices))
        return SkyClippedStrip(tuple(triangles),(0,)*6)
    # Source clipping's exactnear/far controls differ from the conservative
    # Zdispatch proxy; preserve native ordernear/far/Y-/Y+/X-/X+.
    planes=(lambda p:r(p[2]-v[6][3]),lambda p:r(v[5][3]-p[2]),
        lambda p:r(p[2]+r(v[6][1]*p[1])),lambda p:r(p[2]-r(v[6][1]*p[1])),
        lambda p:r(p[2]+r(v[5][1]*p[0])),lambda p:r(p[2]-r(v[5][1]*p[0])))
    intersections=[0]*6;output=[]
    for i in range(2,len(transformed)):
        indices=(i-2,i-1,i)
        if any(all(initial_flags[index][plane] for index in indices) for plane in range(6)):continue
        polygon=[(transformed[index],tuple(float(j==k) for j in range(3))) for k,index in enumerate(indices)]
        for plane_index,plane in enumerate(planes):
            if not polygon:break
            flags=tuple(proxy_flags(p[0])[plane_index] for p in polygon)
            if all(flags):polygon=[];break
            if not any(flags):continue
            clipped=[];a=polygon[-1];da=plane(a[0])
            for b in polygon:
                db=plane(b[0]);ina=da>=0;inb=db>=0
                if ina!=inb:
                    # Original near/far VU stages form the W delta before the
                    # plane bias (instructions 400/405 and 432/436). Subtracting
                    # rounded biased distances changes binary32 intersections.
                    denominator=(r(b[0][2]-a[0][2]) if plane_index==0 else
                        r(a[0][2]-b[0][2]) if plane_index==1 else r(db-da))
                    q=r(1./denominator)
                    def blend(aa,bb):return tuple(r(r(r(x*db)-r(y*da))*q) for x,y in zip(aa,bb))
                    clipped.append((blend(a[0],b[0]),blend(a[1],b[1])));intersections[plane_index]+=1
                if inb:clipped.append(b)
                a=b;da=db
            polygon=clipped
        projected=[]
        for p,weights in polygon:
            if p[2]<=0:raise ValueError('Clipped sky projection requires positive W')
            q=r(1./p[2]);xy=tuple(math.trunc(r(r(b+r(t*q))*16.)) for b,t in zip(bias,p[:2]))
            def weighted(values):
                acc=r(values[0]*weights[0]);acc=r(acc+r(values[1]*weights[1]));return r(acc+r(values[2]*weights[2]))
            uv=tuple(weighted(tuple(uvs[index][axis] for index in indices)) for axis in range(2))
            # Original clipped output stores packed vf09, not computed vf13.
            # Every source sky vertex owns the same component color.
            color=rgba
            if any(not -2147483648<=value<2147483648 for value in xy):
                raise ValueError('Clipped sky FTOI4 is outside signed32')
            projected.append(ClippedSkyVertex(xy+(depth_word,),tuple(r(t*q) for t in uv)+(q,),color))
        output.extend(_sky_polygon_triangles(projected,i))
    return SkyClippedStrip(tuple(output),tuple(intersections))


@dataclass(frozen=True)
class SkySubmission:
    component_packet: bytes
    dma_packet: bytes
    material_flag: int | None


def prepare_sky_submission(component_packet,parameters,*,component,camera_state,material_threshold):
    """Recover explicit RenderComponent139F88 state and its240-byte command packet.

    Caller supplies the144-byte initialized component (including retained
    texture binding),20-float runtime sky row, component index0..5,64-byte
    active camera state and material threshold. Zero TEX0 binding preserves
    the input and emits no commands/material flag. No texture acquisition,
    component selection, command-buffer allocation, DMA/GS submission or
    phase/environment history is performed. The component result mutates only
    RGBA; solid ALPHA overrides exist only in the emitted command packet.
    """
    def packet(value,size,label):
        if not isinstance(value,(bytes,bytearray,memoryview)):
            raise ValueError(label+' requires a byte buffer')
        value=bytes(value)
        if len(value)!=size:raise ValueError(label+' has wrong byte extent')
        return value
    source=packet(component_packet,144,'Sky component')
    camera=packet(camera_state,64,'Sky camera state')
    if type(component) is not int or not 0<=component<6:raise ValueError('Sky component index requires0..5')
    def normal(value):
        if type(value) not in (float,int):raise ValueError('Sky state requires finite normal binary32 numbers')
        try:
            if not math.isfinite(value):raise ValueError('Sky state requires finite normal binary32 numbers')
            result=_f32(value)
        except (ValueError,OverflowError,struct.error) as error:
            raise ValueError('Sky state exceeds finite normal binary32') from error
        if not math.isfinite(result) or (value!=0 and abs(result)<2**-126):
            raise ValueError('Sky state exceeds finite normal binary32')
        return result
    try:values=tuple(parameters)
    except TypeError as error:raise ValueError('Sky runtime row requires20 finite normal floats') from error
    if len(values)!=20:raise ValueError('Sky runtime row requires20 finite normal floats')
    values=tuple(normal(value) for value in values)
    threshold=normal(material_threshold)
    if struct.unpack_from('<Q',source,120)[0]==0:return SkySubmission(source,b'',None)
    r=_rtz32
    def stage(value,rounder):
        result=rounder(value)
        if not math.isfinite(result) or (value!=0 and abs(result)<2**-126):
            raise ValueError('Sky material arithmetic exceeds finite normal binary32')
        return result
    normalized_alpha=stage(values[9]/255.,_f32)
    normalized_rgb=tuple(stage(channel/255.,_f32) for channel in values[6:9])
    products=tuple(stage(channel*normalized_alpha,r) for channel in normalized_rgb)
    material_flag=int(not any(threshold<value for value in products))
    output=bytearray(source);cloud=component in (2,5)
    rgba=tuple(_byte(v) for v in (values[10:13] if cloud else values[6:9]))
    struct.pack_into('<4I',output,48,*rgba,_byte(values[13])>>1 if cloud else 0)
    component_output=bytes(output)
    if not cloud:
        fix=_byte(values[9 if component<2 else 14])>>1
        struct.pack_into('<2Q',output,80,0xa8|(fix<<32),0x42)
    mask64=(1<<64)-1
    def quad(low,high):return struct.pack('<2Q',low&mask64,high&mask64)
    vif=((((0xd818<<21)|0xfac0)<<17)|0x8000)<<9|0x0101
    frame=struct.unpack_from('<I',camera,0)[0]|struct.unpack_from('<Q',source,128)[0]
    zbuf=(struct.unpack_from('<Q',camera,16)[0]&~(1<<32))|struct.unpack_from('<Q',source,136)[0]
    gif=((0xa800<<34)|0x8000)<<11
    end=((0x8800<<32)|0x8800)<<13
    dma=quad(0x1000000d,vif)+bytes(output[:128])+quad(frame,0x4c)+quad(zbuf,0x4e)+camera[32:64]+quad(gif,0)+quad(0x10000000,end)
    assert len(dma)==240
    return SkySubmission(component_output,dma,material_flag)


@dataclass(frozen=True)
class SkyWrapperPlan:
    source_function: int
    component_indices: tuple
    player_row: int
    camera_phase: float | None
    camera_height: float | None
    component_parameter: float | None
    upload_camera: bool
    restore_state: bool


def sky_wrapper_plan(wrapper_address,*,enabled,phase,front_flags,player_row):
    """Plan one explicit original sky wrapper, without selecting a scene/pass.

    Supported prototype wrappers are2A71A8(components0/1),2A72F8(component2)
    and2A73E0(components4/5). The middle wrapper uploads the existing camera
    and never recomputes phase. The first wrapper applies front flag bit11's
    quarter-cycle adjustment at the native.75 boundary. The last uses the
    unadjusted phase. A disabled owner gate emits nothing. Binding eligibility
    remains per component; this does not infer global order, cloud textures,
    camera projection, player ownership, sun visibility or rendering.
    Source F12 component_parameter0/1 is retained as call metadata; the
    measured RenderComponent overwrites it before use.
    """
    if type(wrapper_address) is not int or wrapper_address not in (0x2A71A8,0x2A72F8,0x2A73E0):
        raise ValueError('Sky wrapper requires one of three explicit source addresses')
    if type(enabled) is not bool:raise ValueError('Sky wrapper enabled gate requires a boolean')
    if type(front_flags) is not int or not 0<=front_flags<2**64:raise ValueError('Sky front flags require uint64')
    if type(player_row) is not int or not 0<=player_row<2**32:raise ValueError('Sky player row requires uint32')
    if type(phase) not in (float,int):raise ValueError('Sky wrapper phase requires finite binary32 in0..1')
    try:
        if not math.isfinite(phase) or not 0<=phase<=1:raise ValueError('Sky wrapper phase requires finite binary32 in0..1')
        prepared=_f32(phase)
    except (OverflowError,ValueError,struct.error) as error:raise ValueError('Sky wrapper phase requires finite binary32 in0..1') from error
    if phase!=0 and abs(prepared)<2**-126:raise ValueError('Sky wrapper phase underflows the normal binary32 domain')
    if not enabled:return SkyWrapperPlan(wrapper_address,(),player_row,None,None,None,False,False)
    if wrapper_address==0x2A72F8:
        return SkyWrapperPlan(wrapper_address,(2,),player_row,None,None,0.,True,True)
    if wrapper_address==0x2A71A8:
        if front_flags&(1<<11):prepared=_rtz32(prepared-.75 if prepared>=.75 else prepared+.25)
        components=(0,1);parameter=0.
    else:components=(4,5);parameter=1.
    return SkyWrapperPlan(wrapper_address,components,player_row,prepared,0.,parameter,True,True)


def _sky_state_bytes(value,size,label):
    if not isinstance(value,(bytes,bytearray,memoryview)):
        raise ValueError(label+' requires a byte buffer')
    value=bytes(value)
    if len(value)!=size:raise ValueError(label+' has wrong byte extent')
    return value


def initialize_sky_camera_headers(retained_camera):
    """Initialize the two source sky camera headers, preserving first112 bytes.

    Original1395A0 writes only offsets112..143 of the144-byte sky camera.
    This helper recovers those constant headers; it does not initialize the
    six source components or reset renderer mode/prepared flags. The retained
    camera words are opaque and are never interpreted as finite floats here.
    """
    camera=_sky_state_bytes(retained_camera,144,'Sky camera packet')
    mask=(1<<64)-1
    headers=struct.pack('<4Q',(0xc0a9<<46)&mask,0x512,(0x8000<<45)|8,0xe)
    return camera[:112]+headers


@dataclass(frozen=True)
class SkyGradientState:
    component_packets: tuple
    framebuffer_pair: bytes


def bind_sky_gradient(component_packets,*,texture_descriptor):
    """Apply one explicit raw source gradient descriptor to solid components.

    Original139678 zero-extends the32-bit graphics descriptor, constructs its
    TEX0 pair and binds components0/1/3/4. Cloud slots2/5 and all other bytes
    remain retained. The returned source FRAME pair is separate shared state.
    Descriptor is opaque source bits, not an inferred address or a request to
    acquire/upload/generate a texture. No mode/eligibility/phase is selected.
    """
    if type(texture_descriptor) is not int or not 0<=texture_descriptor<2**32:
        raise ValueError('Sky gradient descriptor requires uint32')
    try:packets=tuple(component_packets)
    except TypeError as error:raise ValueError('Sky gradient requires six component packets') from error
    if len(packets)!=6:raise ValueError('Sky gradient requires six component packets')
    packets=tuple(_sky_state_bytes(value,144,'Sky component packet') for value in packets)
    binding=struct.pack('<2Q',texture_descriptor|(0xac00<<17)|0x4000,6)
    output=tuple(value[:112]+binding+value[128:] if i in (0,1,3,4) else value for i,value in enumerate(packets))
    framebuffer=struct.pack('<2Q',(texture_descriptor>>5)|0x10000,0x4c)
    return SkyGradientState(output,framebuffer)


@dataclass(frozen=True)
class PreparedSunState:
    graphics_state: bytes
    scalar_state: bytes
    hidden: bool

def prepare_sun_state(direction,color,camera_state,*,camera_index,reflection_origin,
                      radius,strength,retained_graphics,retained_scalars,direction_w_word=None):
    """Prepare explicit source sun graphics/scalar state without rendering.

    Revenge prototype13A880..13AB50 consumes caller-owned direction/color,
    a560-byte selected camera, explicit camera index0..5/reflection origin,
    radius/strength and retained96-byte graphics/44-byte scalar state.
    Positive indices use reflection_origin; index0 uses camera position208.
    ViewZ<=binary32(.01) sets hidden while preserving all other outputs
    except normalized direction. No owner gate, scene/player selection,
    occlusion policy, texture acquisition or GS submission is inferred.

    Sixty original-function controls match complete states exactly,32hidden
    and28visible. Index0 uses an explicit synthetic main-index camera input.
    Arithmetic is a finite normal binary32 reference, including source
    operation order and nearest divisions; these measured controls do not
    establish universal VU reciprocal-square-root/hardware equivalence.
    Dimensions are restricted to integer1..2048; exceptional/subnormal/
    overflow and nonzero underflow inputs or derived arithmetic refuse.
    Retained bytes are opaque and returned state is detached/immutable.
    An explicit uint32 direction_w_word preserves the source row's opaque W
    lane without interpreting its bits as a floating-point operand. In that
    form the numeric direction W must be zero; XYZ guards stay unchanged.
    """
    def packet(value,size,label):
        if not isinstance(value,(bytes,bytearray,memoryview)):
            raise ValueError(label+' requires an owned byte buffer')
        value=bytes(value)
        if len(value)!=size:raise ValueError(label+' has wrong byte extent')
        return value
    def normal(value):
        if type(value) not in (int,float):raise ValueError('Sun controls require finite normal binary32 numbers')
        try:
            converted=_f32(value)
            if not math.isfinite(converted) or (value!=0 and abs(converted)<2**-126):raise ValueError('Sun controls exceed finite normal binary32')
        except (TypeError,ValueError,OverflowError,struct.error) as error:raise ValueError('Sun controls exceed finite normal binary32') from error
        return converted
    def vector(value):
        try:value=tuple(value)
        except TypeError as error:raise ValueError('Sun vectors require four components') from error
        if len(value)!=4:raise ValueError('Sun vectors require four components')
        return tuple(normal(v) for v in value)
    if type(camera_index) is not int or not 0<=camera_index<=5:raise ValueError('Sun camera index requires0..5')
    camera=packet(camera_state,560,'Sun camera');graphics=bytearray(packet(retained_graphics,96,'Sun retained graphics'));scalars=bytearray(packet(retained_scalars,44,'Sun retained scalars'))
    direction=vector(direction);color=vector(color);origin=vector(reflection_origin);radius,strength=normal(radius),normal(strength)
    if direction_w_word is not None:
        if type(direction_w_word) is not int or not 0<=direction_w_word<1<<32 or direction[3]!=0.:raise ValueError('Opaque sun direction W requires uint32 and zero numeric W')
    r=_rtz32
    def stage(value,rounder=r):
        original=value
        try:
            if not math.isfinite(original):raise ValueError('Derived sun arithmetic is nonfinite')
            value=rounder(original)
        except (ValueError,OverflowError,struct.error) as error:raise ValueError('Derived sun arithmetic exceeds finite normal binary32') from error
        if not math.isfinite(value) or (original!=0 and abs(value)<2**-126):raise ValueError('Derived sun arithmetic exceeds finite normal binary32')
        return value
    rows=tuple(tuple(normal(v) for v in struct.unpack_from('<3f',camera,224+16*i)) for i in range(4))
    # Source13A938 adds origin XYZ only; the stored W lane is opaque.
    camera_origin=tuple(normal(v) for v in struct.unpack_from('<3f',camera,208))
    scale512,scale520,scale524=(normal(struct.unpack_from('<f',camera,offset)[0]) for offset in (512,520,524))
    width,height=(normal(struct.unpack_from('<f',camera,offset)[0]) for offset in (536,540))
    if not 1<=width<=2048 or not 1<=height<=2048 or width!=math.trunc(width) or height!=math.trunc(height):raise ValueError('Sun camera dimensions require integer1..2048')
    biases=tuple(normal(v) for v in struct.unpack_from('<2f',camera,544))
    squared=tuple(stage(v*v) for v in direction[:3]);length2=stage(stage(squared[0]+squared[1])+squared[2])
    if length2<=0:raise ValueError('Sun direction must have positive finite length')
    inverse=stage(1./math.sqrt(length2),_f32);normalized=tuple(stage(v*inverse) for v in direction[:3])+(direction[3],)
    struct.pack_into('<4f',graphics,0,*normalized)
    if direction_w_word is not None:struct.pack_into('<I',graphics,12,direction_w_word)
    selected=origin if camera_index else camera_origin
    world=tuple(stage(selected[i]+stage(normalized[i]*50.)) for i in range(3))
    projected=[]
    for axis in range(3):
        acc=stage(rows[0][axis]*world[0]);acc=stage(acc+stage(rows[1][axis]*world[1]));acc=stage(acc+stage(rows[2][axis]*world[2]));acc=stage(acc+rows[3][axis]);projected.append(acc)
    if projected[2]<=_f32(.01):
        scalars[0]=1;return PreparedSunState(bytes(graphics),bytes(scalars),True)
    q=stage(1./projected[2],_f32)
    struct.pack_into('<2f',graphics,16,*(stage(v*q) for v in projected[:2]))
    struct.pack_into('<2f',graphics,24,width,height);graphics[32:40]=camera[544:552]
    struct.pack_into('<4f',graphics,48,*(stage(v*128.) for v in color))
    struct.pack_into('<4f',graphics,64,*(stage(stage(v*color[3])*128.) for v in color))
    offset=struct.unpack_from('<Q',camera,480)[0];ox=offset&65535;oy=(offset>>32)&65535
    bias_int=tuple(math.trunc(stage(v*16.)) for v in biases)
    if any(not -2147483648<=v<2147483648 for v in bias_int):raise ValueError('Sun bias conversion exceeds signed32')
    scalars[0]=0
    ratio=stage(stage(stage(height/width,_f32)*scale524)*scale512)
    struct.pack_into('<2I3f4If',scalars,4,(bias_int[0]+ox)&0xffffffff,(bias_int[1]+oy)&0xffffffff,ratio,stage(radius*scale520),strength,int(width),int(height),ox,oy,scale520)
    return PreparedSunState(bytes(graphics),bytes(scalars),False)



@dataclass(frozen=True)
class SunEnvmapStrip:
    kind: str
    positions: tuple
    uv: tuple
    rgba: tuple
@dataclass(frozen=True)
class SunEnvmapSubmission:
    commands: bytes
    strips: tuple

def sun_envmap_submission(prepared,corona_positions,corona_uv,*,reflection_origin,camera_state,corona_binding,sun_binding):
    """Compose source13C620/888/BA8 commands and defined vertex attributes.

    Caller owns prepared state,16position/UV corona grid,source frame/ZBUF
    camera pairs and TEX0 bindings. Corona's three8vertex strips always
    emit; only disk observes prepared.hidden. Source masks RGB for corona,
    then disk uses originalFRAME and maskedZBUF. This is not projection,
    clipping, texture acquisition or submission. Trailing immediate vertex
    padding is not returned; typed attributes are detached and immutable.
    Existing finite billboard algebra retains its VUrsqrt qualification.
    """
    if not isinstance(prepared,PreparedSunState) or type(prepared.hidden) is not bool:
        raise ValueError('Sun draw requires explicit prepared sun state')
    graphics=_sky_state_bytes(prepared.graphics_state,96,'Sun graphics')
    scalars=_sky_state_bytes(prepared.scalar_state,44,'Sun scalars')
    if bool(scalars[0])!=prepared.hidden:raise ValueError('Sun hidden state must agree with source scalar')
    camera=_sky_state_bytes(camera_state,64,'Sun camera state')
    corona=_sky_state_bytes(corona_binding,16,'Sun corona binding');disk=_sky_state_bytes(sun_binding,16,'Sun disk binding')
    if tuple(struct.unpack_from('<Q',camera,i)[0] for i in (8,24,40,56))!=(0x4c,0x4e,0x18,0x40) or any(struct.unpack_from('<Q',b,8)[0]!=6 for b in (corona,disk)):
        raise ValueError('Sun draw requires original source camera and TEX0 register layout')
    def vector(values,count):
        try:values=tuple(values)
        except TypeError as error:raise ValueError('Sun attributes require explicit finite numeric vectors') from error
        if len(values)!=count or any(type(v) not in (int,float) for v in values):
            raise ValueError('Sun attributes require explicit finite numeric vectors')
        return tuple(_f32(v) for v in values)
    try:
        positions=tuple(tuple(_f32(0.0+v) for v in vector(p,3)) for p in corona_positions)
        uv=tuple(vector(point,2) for point in corona_uv)
    except (TypeError,OverflowError) as error:raise ValueError('Sun corona requires finite16position/UV grid') from error
    if len(positions)!=16 or len(uv)!=16 or any(len(p)!=2 for p in uv):raise ValueError('Sun corona requires finite16position/UV grid')
    color=struct.unpack_from('<3f',graphics,48)
    rgb=tuple(_byte(v) for v in color)
    frame,zbuf=struct.unpack_from('<Q',camera)[0],struct.unpack_from('<Q',camera,16)[0]
    def packet(rows):return struct.pack('<2Q',(1<<60)|(1<<15)|len(rows),14)+b''.join(struct.pack('<2Q',v,r) for v,r in rows)
    commands=packet(((0x31001,0x47),(0x44,0x42),(frame|0xffffff00000000,0x4c),struct.unpack('<2Q',corona),(0x61,0x14),(5,8)))
    strips=[]
    for row in range(3):
        indices=tuple((row+side)*4+column for column in range(4) for side in range(2))
        strips.append(SunEnvmapStrip('corona',tuple(positions[i] for i in indices),tuple(uv[i] for i in indices),rgb+(220,)))
    if not prepared.hidden:
        points,coords=sun_disk_quad(struct.unpack_from('<3f',graphics),vector(reflection_origin,3))
        commands+=packet(((0x33dc1,0x47),(0x44,0x42),(frame,0x4c),(zbuf|(1<<32),0x4e),struct.unpack('<2Q',disk),(0x61,0x14),(5,8)))
        strips.append(SunEnvmapStrip('sun',points,coords,rgb+(255,)))
    return SunEnvmapSubmission(commands,tuple(strips))

