"""Finite all-inside projection for the source prelit track VU program."""
import math,struct
from dataclasses import dataclass
from srcsdk.model.skylighting import _f32,_rtz32,_byte
from srcsdk.model.immediate import project_immediate_vertices

@dataclass(frozen=True)
class ProjectedTrackVertex:
    xyz_words: tuple
    stq: tuple
    rgba_words: tuple

def project_prelit_vertices(positions, texture_uvs, rgba_words, camera_vectors, *, source_flags):
    """Project explicit all-inside track streams with source camera vectors.

    The original 683-instruction prelit VU matches XYZ/STQ and packed color
    for 72 controls (576 vertices), crossing flags 0, 2 and 10 with rotated,
    translated and varying-depth cameras. Packed colors pass through; the
    native controls use one constant color. This helper shares the finite
    immediate projection arithmetic and its conservative numeric guards.
    The source UV offset must already be zero. No fog, ADC/cull metadata,
    clipping, material, source visibility or scene selection is inferred.
    In particular the source track clipper is not the immediate clipper.
    """
    if type(source_flags) is not int or source_flags not in (0, 2, 10):
        raise ValueError('Prelit projection requires source flags 0, 2 or 10')
    try:
        points=tuple(positions); uvs=tuple(texture_uvs)
        colors=tuple(tuple(row) for row in rgba_words)
    except TypeError as error:
        raise ValueError('Prelit projection requires explicit vertex streams') from error
    if len(points)!=len(uvs) or len(points)!=len(colors):
        raise ValueError('Prelit projection requires equal vertex streams')
    if any(len(row)!=4 or any(type(c) is not int or not 0<=c<=255 for c in row) for row in colors):
        raise ValueError('Prelit projection requires packed RGBA8 words')
    projected=project_immediate_vertices(points,uvs,camera_vectors)
    return tuple(ProjectedTrackVertex(v.xyz_words,v.stq,c) for v,c in zip(projected,colors))


@dataclass(frozen=True)
class ClippedTrackStrip:
    """Finite ordered vertices; no native ADC, fog or visibility metadata."""
    vertices: tuple

    @property
    def triangles(self):
        v=self.vertices
        return tuple((v[i],v[i+1],v[i+2]) if i%2==0 else (v[i+1],v[i],v[i+2]) for i in range(len(v)-2))

def _clip_prelit_triangle(positions,texture_uvs,rgba_words,camera_vectors,*,source_flags,raw_alpha=False):
    """Experimental finite prelit clipping with reconstructed UV/packed colors.

    Requires three explicit vertices, packed RGBA8 rows, ten source camera
    vectors, zero source UV offset and measured source dispatch flags10.
    Barycentric weights survive source-ordered near/far/Y-/Y+/X-/X+ clipping;
    UV follows FTOI12/ITOF12 before weighted reconstruction and colors follow
    FTOI0 lowbyte conversion. Near output refreshes clip dispatch flags; later
    planes retain that dispatch even if their polygon is already inside.
    Near-plane traversal
    differs from the later ring-buffer planes. Vertices alternate polygon
    ends for the source emitted strip; all-inside inputs retain source order.
    Forty-eight original VU controls match 186 complete XYZ/STQ/packed-color
    vertices and their emitted order, including cyclic inputs/rotated camera.
    Fifteen additional original46C150 near controls match54 ordered vertices;
    five full source prefixes match42 retained triangles. Near denominators
    use the original W difference before rounded near distances.
    This is a finite geometric reference. It excludes native ADC/culling/fog,
    original visibility, texture/material/provider selection and hardware or
    whole-frame equivalence. Callers must supply visibility separately.
    Native interpolation residuals remain even when vertex attributes match.
    """
    if type(source_flags) is not int or source_flags!=10:
        raise ValueError('Prelit clipping requires explicit source flags10')
    rgba=rgba_words
    def r(value):
        result=_rtz32(value)
        if value!=0 and (result==0 or abs(result)<2**-126):raise ValueError('Prelit clipping exceeds normal binary32 domain')
        return result
    def vec(values,count):
        try:values=tuple(values)
        except TypeError as error:raise ValueError('Explicit finite vectors required') from error
        if len(values)!=count or any(type(v) not in (int,float) for v in values):raise ValueError('Explicit finite vectors required')
        out=tuple(_f32(v) for v in values)
        if any(a!=0 and (b==0 or abs(b)<2**-126) for a,b in zip(values,out)):raise ValueError('Outside normal finite domain')
        return out
    try:
        points=tuple(vec(p,3) for p in positions);uvs=tuple(vec(p,2) for p in texture_uvs);v=tuple(vec(p,4) for p in camera_vectors);rgba=tuple(tuple(row) for row in rgba)
    except TypeError as error:raise ValueError('Explicittriangle/camera/color inputs required') from error
    if len(points)!=3 or len(uvs)!=3 or len(v)!=10:raise ValueError('Explicittriangle/10camera vectors required')
    alpha_max=0xffffff if raw_alpha else 255
    if len(rgba)!=3 or any(len(row)!=4 or any(type(c) is not int or not 0<=c<=255 for c in row[:3]) or type(row[3]) is not int or not 0<=row[3]<=alpha_max for row in rgba):raise ValueError('Explicit3sourceRGB/alpha rows required')
    if any(v[i][j]<=0 for i,j in ((6,0),(6,1),(7,0),(7,1))) or not 0<v[7][3]<v[6][3]:raise ValueError('Prelit clipping requires positive source guards andrange')
    scaled_uv=tuple(tuple(r(x*4096.) for x in uv) for uv in uvs)
    if any(not -2147483648<=x<2147483648 for uv in scaled_uv for x in uv):raise ValueError('Prelit FTOI12 exceeds signed32')
    uvs=tuple(tuple(math.trunc(x)/4096. for x in uv) for uv in scaled_uv)
    scale=v[4];bias=v[5]
    columns=tuple((r(r(c[0]-r(c[3]*.5))*scale[0]),r(r(c[1]-r(c[3]*.5))*scale[1]),c[3]) for c in v[:4])
    transformed=[]
    for point in points:
        output=[]
        for axis in range(3):
            acc=columns[3][axis]
            for j in range(3):acc=r(acc+r(columns[j][axis]*point[j]))
            output.append(acc)
        transformed.append(tuple(output))
    def flags(p):
        x=r(p[0]*v[6][1]);y=r(p[1]*v[7][1]);z=r(v[6][2]+r(v[7][2]*p[2]));w=p[2]
        return (z < -w,z > w,y < -w,y > w,x < -w,x > w)
    original=tuple(flags(p) for p in transformed)
    if any(all(f[plane] for f in original) for plane in range(6)):return ClippedTrackStrip(())
    planes=(lambda p:r(p[2]-v[7][3]),lambda p:r(v[6][3]-p[2]),lambda p:r(p[2]+r(v[7][1]*p[1])),lambda p:r(p[2]-r(v[7][1]*p[1])),lambda p:r(p[2]+r(v[6][1]*p[0])),lambda p:r(p[2]-r(v[6][1]*p[0])))
    polygon=[(p,tuple(float(i==j) for j in range(3))) for i,p in enumerate(transformed)]
    clipped=False
    for index,plane in enumerate(planes):
        if not polygon:break
        current=tuple(flags(p[0])[index] for p in polygon)
        if all(current):polygon=[];break
        if not any(f[index] for f in original):continue
        if clipped:polygon=polygon[-1:]+polygon[:-1]
        clipped=True
        output=[];a=polygon[0];da=plane(a[0])
        for b in polygon[1:]+polygon[:1]:
            db=plane(b[0]);ina=da>=0;inb=db>=0
            if index!=0 and ina:output.append(a)
            if ina!=inb:
                # The near stage subtracts original W before the separately
                # rounded near distances; far/lateral stages subtract distances.
                delta=r(b[0][2]-a[0][2]) if index==0 else r(db-da)
                inverse=r(1/delta)
                def blend(aa,bb):return tuple(r(r(r(x*db)-r(y*da))*inverse) for x,y in zip(aa,bb))
                output.append((blend(a[0],b[0]),blend(a[1],b[1])))
            if index==0 and inb:output.append(b)
            a=b;da=db
        polygon=output
        # Near output updates CLIP history; later planes keep that dispatch.
        # The far/lateral loops do not refresh it after each pass.
        if index==0:original=tuple(flags(p[0]) for p in polygon)
    projected=[]
    for p,attributes in polygon:
        if p[2]<=0:raise ValueError('Clipped prelit W requires positive')
        q=r(1/p[2]);xyz=(r(bias[0]+r(p[0]*q)),r(bias[1]+r(p[1]*q)),r(bias[2]+r(scale[2]*q)))
        def weighted(values):
            return r(r(r(values[0]*attributes[0])+r(values[1]*attributes[1]))+r(values[2]*attributes[2]))
        uv=tuple(weighted(tuple(row[j] for row in uvs)) for j in range(2));color=tuple(_byte(weighted(tuple(float(row[j]) for row in rgba))) for j in range(3))
        alpha=weighted(tuple(float(row[3]) for row in rgba))
        if raw_alpha:
            if not -2147483648<=alpha<2147483648:raise ValueError('Track alpha clipping FTOI0 exceeds signed32')
            color+=(math.trunc(alpha)&0xffffffff,)
        else:color+=(_byte(alpha),)
        scaled=tuple(r(c*16.) for c in xyz)
        if any(not -2147483648<=c<2147483648 for c in scaled):raise ValueError('Prelit FTOI4 exceeds signed32')
        projected.append(ProjectedTrackVertex(tuple(math.trunc(c) for c in scaled),tuple(r(t*q) for t in uv)+(q,),color))
    if not clipped:return ClippedTrackStrip(tuple(projected))
    strip=[];lo=0;hi=len(projected)-1
    while lo<=hi:
        strip.append(projected[lo]);lo+=1
        if lo<=hi:strip.append(projected[hi]);hi-=1
    return ClippedTrackStrip(tuple(strip))



def clip_prelit_triangle(positions,texture_uvs,rgba_words,camera_vectors,*,source_flags):
    """Finite RGBA8 source clipping; excludes ADC, culling, fog and visibility.

    Retains the measured48-control/186-vertex ordered-strip contract,
    zero source UV offset and strictflags10. Raw generated alpha has a
    separate joined API; this entry keeps its packed-RGBA8 input domain.
    """
    return _clip_prelit_triangle(positions,texture_uvs,rgba_words,camera_vectors,source_flags=source_flags)


def prelit_backface(positions,camera_vectors,*,source_flags):
    """Finite source determinant sign for flag10 and zero input metadata.

    Matches the source preclip UV.w cull bit for 96 original prelit VU
    controls: both windings, cyclic orders, clipped inputs and a rotated,
    translated camera. Cross products and dot products stage separately
    in binary32, with source Z+X then Y accumulation order.
    This classifies one explicit triangle only. It does not decode or
    override incoming ADC metadata, strip parity, source flagZ, PVS or
    inherited visibility. Callers must establish those independently.
    Zero determinants and exceptional/subnormal arithmetic are refused.
    """
    if type(source_flags) is not int or source_flags!=10:
        raise ValueError('Prelit culling requires explicit source flags10')
    def vec(values,count):
        try:values=tuple(values)
        except TypeError as error:raise ValueError('Prelit culling requires finite vectors') from error
        if len(values)!=count or any(type(v) not in (int,float) for v in values):raise ValueError('Prelit culling requires finite vectors')
        result=tuple(_f32(v) for v in values)
        if any(a!=0 and (b==0 or abs(b)<2**-126) for a,b in zip(values,result)):raise ValueError('Prelit culling exceeds normal binary32 input domain')
        return result
    try:points=tuple(vec(p,3) for p in positions);camera=tuple(vec(v,4) for v in camera_vectors)
    except TypeError as error:raise ValueError('Prelit culling requires explicit triangle/camera') from error
    if len(points)!=3 or len(camera)!=10:raise ValueError('Prelit culling requires triangle/ten source camera vectors')
    def r(value):
        result=_rtz32(value)
        if value!=0 and (result==0 or abs(result)<2**-126):raise ValueError('Prelit culling exceeds normal binary32 result domain')
        return result
    scale=camera[4]
    columns=tuple((r(r(c[0]-r(c[3]*.5))*scale[0]),r(r(c[1]-r(c[3]*.5))*scale[1]),c[3]) for c in camera[:4])
    transformed=[]
    for point in points:
        output=[]
        for axis in range(3):
            acc=columns[3][axis]
            for j in range(3):acc=r(acc+r(columns[j][axis]*point[j]))
            output.append(acc)
        transformed.append(tuple(output))
    a,b,c=transformed
    cross=tuple(r(r(c[(j+1)%3]*b[(j+2)%3])-r(b[(j+1)%3]*c[(j+2)%3])) for j in range(3))
    products=tuple(r(cross[j]*a[j]) for j in range(3))
    determinant=r(r(products[2]+products[0])+products[1])
    if determinant==0:raise ValueError('Degenerate source culling determinant is outside measured domain')
    return determinant<0


def _track_program(source_program):
    if type(source_program) is not int or source_program not in (0x467670,0x46c150):
        raise ValueError('Track geometry requires a measured original prelit or position-ADC program')

def project_track_vertices(positions,texture_uvs,rgba_words,camera_vectors,*,source_program,source_flags):
    """Finite all-inside geometry for observed programs467670 and46C150.

    Each original program matches 72 controls/576 XYZ/STQ/packed-color
    vertices for source flags0/2/10. Program46C150 carries position ADC
    differently, but the exposed all-inside geometry agrees. This explicit
    selector does not verify an executable or infer a shader/material.
    Caller owns the exact-build join; no specular-alpha/normal lighting,
    incoming ADC/culling/fog/visibility/provider or universal hardware claim.
    """
    _track_program(source_program)
    return project_prelit_vertices(positions,texture_uvs,rgba_words,camera_vectors,source_flags=source_flags)

def clip_track_triangle(positions,texture_uvs,rgba_words,camera_vectors,*,source_program,source_flags):
    """Experimental geometric strip for either measured source program.

    The original46C150 program independently matches the same48controls/
    186vertices and emitted order as467670. Requires zero source UV offset,
    strictflags10 and independently established visibility. Position ADC
    and prelit culling differ and are deliberately not inferred here.
    The finite clipping/interpolation qualifications remain unchanged.
    """
    _track_program(source_program)
    return clip_prelit_triangle(positions,texture_uvs,rgba_words,camera_vectors,source_flags=source_flags)


def track_alpha_words(positions,normal_alpha,*,light_direction,eye,glossiness,specularity,minimum):
    """Finite original46A800 normal-based alpha stage, before projection.

    Signed normal components remain original quantized integers; no normal
    normalization is inferred. Four-vertex SoA source packing is a separate
    boundary. The literal binary32 bit-exponent approximation is retained,
    not replaced with pow(). Returns complete FTOI0 alpha words, including
    values above255: wrapping before source clipping would change results.
    432 original804instructionVU controls/3456 words match exactly across
    six parameter rows, camera/depth inputs and source flags0/2/10.
    Reciprocal square root uses the finite mathematical reference; these
    controls do not establish universal ERSQRT/RSQRT or hardware precision.
    Requires explicit positive glossiness/specularity and nonnegative minimum.
    No material/eye/light/provider/phase/visibility selection is inferred.
    Existing RGBA8 clipping entry points cannot carry above-byte input alpha
    words.
    """
    def r(value):
        result=_rtz32(value)
        if value!=0 and (result==0 or abs(result)<2**-126):raise ValueError("Track alpha exceeds normal binary32 result domain")
        return result
    def vec(values,count):
        try:values=tuple(values)
        except TypeError as error:raise ValueError("Track alpha requires explicit finite vectors") from error
        if len(values)!=count or any(type(v) not in (int,float) for v in values):raise ValueError("Track alpha requires explicit finite vectors")
        result=tuple(_f32(v) for v in values)
        if any(a!=0 and (b==0 or abs(b)<2**-126) for a,b in zip(values,result)):raise ValueError("Track alpha exceeds normal binary32 input domain")
        return result
    try:points=tuple(vec(p,3) for p in positions);normals=tuple(tuple(n) for n in normal_alpha)
    except TypeError as error:raise ValueError("Track alpha requires explicit equal streams") from error
    if len(points)!=len(normals):raise ValueError("Track alpha requires equal position/normal-alpha streams")
    if any(len(n)!=4 or any(type(v) is not int or not -127<=v<=127 for v in n[:3]) or type(n[3]) is not int or not 0<=n[3]<=255 for n in normals):raise ValueError("Track alpha requires signed quantized XYZ normals and unsigned alpha bytes")
    light=vec(light_direction,3);eye=vec(eye,3);gloss,spec,minimum=vec((glossiness,specularity,minimum),3)
    if gloss<=0 or spec<=0 or minimum<0:raise ValueError("Track alpha requires positive gloss/specularity and nonnegative minimum")
    def bits(value):return struct.unpack("<i",struct.pack("<f",value))[0]
    def decoded(word):
        if not -2147483648<=word<2147483648:raise ValueError("Track alpha bit-exponent conversion exceeds signed32")
        value=struct.unpack("<f",struct.pack("<i",word))[0]
        if not math.isfinite(value) or (value!=0 and abs(value)<2**-126):raise ValueError("Track alpha bit-exponent word exceeds finite normal domain")
        return value
    multiplier=struct.unpack("<f",struct.pack("<I",0x39020610))[0];lower=struct.unpack("<f",struct.pack("<I",0x3c23d70a))[0]
    factors=tuple(r(v*multiplier) for v in light);bias=r(r(bits(r(spec+spec)))-r(gloss*r(bits(1.))))
    output=[]
    for point,normal in zip(points,normals):
        dot=r(r(r(normal[0]*factors[0])+r(normal[1]*factors[1]))+r(normal[2]*factors[2]))
        reflected=tuple(r(-light[j]+r(dot*normal[j])) for j in range(3));view=tuple(r(point[j]-eye[j]) for j in range(3))
        squared=r(r(r(view[1]*view[1])+r(view[0]*view[0]))+r(view[2]*view[2]))
        if squared<=0:raise ValueError("Track alpha eye-to-vertex length must be positive")
        inverse=r(1/math.sqrt(squared));cosine=r(r(r(r(reflected[0]*view[0])+r(reflected[1]*view[1]))+r(reflected[2]*view[2]))*inverse);cosine=max(cosine,r(gloss*lower))
        encoded=math.trunc(r(bias+r(r(bits(cosine))*gloss)));alpha=math.trunc(max(r(normal[3]*decoded(encoded)),minimum))
        if not 0<=alpha<2147483648:raise ValueError("Track alpha FTOI0 exceeds positive signed32")
        output.append(alpha)
    return tuple(output)


def clip_normal_track_triangle(positions,texture_uvs,rgba_words,normal_alpha,camera_vectors,*,source_program,source_flags,light_direction=None,eye=None,glossiness=None,specularity=None,minimum=None,bypass_normal_alpha=False):
    """Join measured46A800/46EE80 alpha generation and finite geometric clipping.

    Each original804/734instructionVU matches48 controls/186 complete ordered
    XYZ/STQ/raw-RGBA vertices with generated alpha up to905. RGB stays packed
    byte input; source normal-alpha records replace authored A before clip.
    Raw alpha is preserved through weighted reconstruction/FTOI0. Consumers
    extract low bytes only at the actual packed GS fragment boundary.
    Source program, flags10, zero UV offset and explicit lighting/camera
    inputs remain caller-owned. No incoming ADC/culling/PVS/visibility or
    provider inference. Raw alpha above24-bit exact integer range refuses;
    mathematical reciprocal-sqrt and native interpolation limits remain.
    Explicit bypass_normal_alpha represents the original nonzero headerZ
    branch: set all alpha words to zero and skip normal/lighting inputs.
    The caller supplies that state; no reflection phase is inferred.
    """
    if type(source_program) is not int or source_program not in (0x46a800,0x46ee80):raise ValueError('Normal-alpha clipping requires measured source program46A800/46EE80')
    if type(source_flags) is not int or source_flags!=10:raise ValueError('Normal-alpha clipping requires explicit source flags10')
    try:points=tuple(tuple(p) for p in positions);uvs=tuple(tuple(p) for p in texture_uvs);colors=tuple(tuple(row) for row in rgba_words)
    except TypeError as error:raise ValueError('Normal-alpha clipping requires explicit triangle streams') from error
    if len(points)!=3 or len(uvs)!=3 or len(colors)!=3 or any(len(row)!=4 or any(type(c) is not int or not 0<=c<=255 for c in row) for row in colors):raise ValueError('Normal-alpha clipping requires triangle/UV/packedRGBA8 streams')
    if type(bypass_normal_alpha) is not bool:
        raise ValueError('Normal alpha bypass requires an explicit boolean')
    lighting=(normal_alpha,light_direction,eye,glossiness,specularity,minimum)
    if bypass_normal_alpha:
        if any(value is not None for value in lighting):
            raise ValueError('Bypassed normal alpha must not supply unused lighting inputs')
        alpha=(0,)*len(points)
    else:
        if any(value is None for value in lighting):
            raise ValueError('Enabled normal alpha requires all explicit lighting inputs')
        alpha=track_alpha_words(points,normal_alpha,light_direction=light_direction,eye=eye,glossiness=glossiness,specularity=specularity,minimum=minimum)
    raw_colors=tuple(row[:3]+(word,) for row,word in zip(colors,alpha))
    return _clip_prelit_triangle(points,uvs,raw_colors,camera_vectors,source_flags=source_flags,raw_alpha=True)


@dataclass(frozen=True)
class TrackLightingUniforms:
    light_direction: tuple
    eye: tuple
    glossiness: float
    specularity: float
    minimum: float


def track_lighting_uniforms(selected_direction,camera_position,*,glossiness,specularity):
    """Finite explicit source142458/142AA8 normal-track uniform producer.

    Renderer preparation negates the selected prepared sun direction and
    offsets the main camera Y by10. Material setup replaces gloss/spec and
    submits minimum4 in the separate1009 row. Reflection cameras retain the
    main-camera lighting eye; do not substitute the reflection-map origin.
    Caller supplies the selected player/environment state and main camera.
    This performs no trigger, scene, phase, camera or material discovery.
    Exact captured prototype rows validate the authored untriggered S7 join;
    other contexts and exceptional VU arithmetic are not inferred.
    """
    def vector(values,count):
        try:values=tuple(values)
        except TypeError as error:raise ValueError('Track lighting requires explicit finite vectors') from error
        if len(values)!=count or any(type(v) not in (int,float) for v in values):raise ValueError('Track lighting requires explicit finite vectors')
        result=tuple(_f32(v) for v in values)
        if any(a!=0 and (b==0 or abs(b)<2**-126) for a,b in zip(values,result)):raise ValueError('Track lighting exceeds normal binary32 domain')
        return result
    direction=vector(selected_direction,3);position=vector(camera_position,3);gloss,spec=vector((glossiness,specularity),2)
    if gloss<=0 or spec<=0:raise ValueError('Track lighting requires positive material gloss/specularity')
    y=_rtz32(position[1]+10.)
    if not math.isfinite(y) or (y!=0 and abs(y)<2**-126):raise ValueError('Track lighting eye exceeds normal finite domain')
    return TrackLightingUniforms(tuple(_rtz32(0.0+_rtz32(0.0-v)) for v in direction),
                                 (_rtz32(0.0+position[0]),y,_rtz32(0.0+position[2])),gloss,spec,4.)
