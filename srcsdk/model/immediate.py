"""Finite source immediate VU projection and experimental flat-input clipping."""
import math,struct
from dataclasses import dataclass
from srcsdk.model.skylighting import _f32,_rtz32,_byte
@dataclass(frozen=True)
class ProjectedImmediateVertex:
    xyz_words: tuple
    stq: tuple
    fog_word: int

def project_immediate_vertices(positions,texture_uvs,camera_vectors):
    """Project explicit caller-proven all-inside source immediate vertices.

    Ten source camera vectors are required, not an arbitrary hostMVP.
    Source reconstructed centeredXY columns, constantZscale, UVFTOI12,
    reciprocalW, viewport bias, FTOI4 and fogword are staged in binary32.
    Twenty-four original unmodified1228instructionVU controls match192vertices
    exactly, including nonidentity rotations/translations/cancellation.
    Products round before each ADD; literal and staged proxy planes must
    both prove strictly inside.
    This finite reference does not imply universal VUDIV/exceptional
    arithmetic equivalence. Boundary/clipped inputs refuse; no culling,
    packedGIFconversion, material choice, submission or scene inference.
    """
    def vector(values,count):
        try:values=tuple(values)
        except TypeError as error:raise ValueError('Immediate projection requires numeric vectors') from error
        if len(values)!=count or any(type(v) not in (int,float) for v in values):raise ValueError('Immediate projection requires numeric vectors')
        result=tuple(_f32(v) for v in values)
        if any(original!=0 and (converted==0 or abs(converted)<2**-126) for original,converted in zip(values,result)):raise ValueError('Immediate subnormal input is outside finite domain')
        return result
    try:
        points=tuple(vector(p,3) for p in positions);uvs=tuple(vector(p,2) for p in texture_uvs);camera=tuple(vector(v,4) for v in camera_vectors)
    except TypeError as error:raise ValueError('Immediate projection requires explicit streams') from error
    if len(points)!=len(uvs) or len(camera)!=10:raise ValueError('Immediate projection requires equalstreams and10camera vectors')
    r=_rtz32
    def stage(value):
        result=r(value)
        if value!=0 and (result==0 or 0<abs(result)<2**-126):raise ValueError('Immediate result exceeds normal binary32 domain')
        return result
    scale=camera[4];bias=camera[5];gx,gy=camera[6][0],camera[7][0];near=camera[7][3];far=camera[6][3]
    if gx<=0 or gy<=0 or not 0<near<far:raise ValueError('Immediate camera requires positive source guard and clip range')
    columns=tuple((stage(stage(c[0]-stage(c[3]*.5))*scale[0]),stage(stage(c[1]-stage(c[3]*.5))*scale[1]),c[3]) for c in camera[:4])
    result=[]
    for point,uv in zip(points,uvs):
        transformed=[]
        for axis in range(3):
            acc=columns[3][axis]
            for j in range(3):acc=stage(acc+stage(columns[j][axis]*point[j]))
            transformed.append(acc)
        x,y,w=transformed
        proxy=(stage(x*camera[6][1]),stage(y*camera[7][1]),stage(camera[6][2]+stage(camera[7][2]*w)))
        if not near<w<far or abs(x)>=w*gx or abs(y)>=w*gy or any(not -w<v<w for v in proxy):raise ValueError('Immediate vertices require caller-proven all-inside triangles')
        q=stage(1/w);xyz=(stage(bias[0]+stage(x*q)),stage(bias[1]+stage(y*q)),stage(bias[2]+stage(scale[2]*q)))
        scaled=tuple(stage(v*16.) for v in xyz)
        if any(not -2147483648<=v<2147483648 for v in scaled):raise ValueError('Immediate FTOI4 exceeds signed32')
        quantized=[]
        for v in uv:
            scaleduv=stage(v*4096.)
            if not -2147483648<=scaleduv<2147483648:raise ValueError('Immediate FTOI12 exceeds signed32')
            quantized.append(math.trunc(scaleduv)/4096.)
        fog=stage(stage(-bias[3]*scale[3])+stage(w*scale[3]));fog=max(0.,min(255.,fog));fog_word=math.trunc(stage(fog*16.))
        result.append(ProjectedImmediateVertex(tuple(math.trunc(v) for v in scaled),tuple(stage(v*q) for v in quantized)+(q,),fog_word))
    return tuple(result)


@dataclass(frozen=True)
class ClippedImmediateVertex(ProjectedImmediateVertex):
    rgba: tuple

def clip_immediate_triangle(positions,texture_uvs,camera_vectors,*,rgba):
    """Experimental finite source-ordered clipping for one flat-input triangle.

    Inputs are originalXYZ/UV, ten source camera vectors and packedRGBA8.
    Source proxy dispatch and literalnear/far/Y-/Y+/X-/X+ clipping order
    preserve separatelyroundedproducts and interpolate UV/RGBA attributes.
    UV first follows FTOI12/ITOF12; clipped color follows FTOI0lowbyte.
    Output uses logical fan triangles, not nativeADC packet stitching.
    Eight originalVU/nativeGS constanttexture controls match completeRGBA
    andZ, with one final four-vertex packet's attributes exact. Patterned
    controls retain measured interpolation residuals; this is not universal
    VU/GS/hardware/culling equivalence. No material/texture/scene inference.
    """
    def r(value):
        result=_rtz32(value)
        if value!=0 and (result==0 or abs(result)<2**-126):raise ValueError('Immediate clipping exceeds normal binary32 domain')
        return result
    def vec(values,count):
        try:values=tuple(values)
        except TypeError as error:raise ValueError('Explicit finite vectors required') from error
        if len(values)!=count or any(type(v) not in (int,float) for v in values):raise ValueError('Explicit finite vectors required')
        out=tuple(_f32(v) for v in values)
        if any(a!=0 and (b==0 or abs(b)<2**-126) for a,b in zip(values,out)):raise ValueError('Outside normal finite domain')
        return out
    try:
        points=tuple(vec(p,3) for p in positions);uvs=tuple(vec(p,2) for p in texture_uvs);v=tuple(vec(p,4) for p in camera_vectors);rgba=tuple(rgba)
    except TypeError as error:raise ValueError('Explicittriangle/camera/color inputs required') from error
    if len(points)!=3 or len(uvs)!=3 or len(v)!=10:raise ValueError('Explicittriangle/10camera vectors required')
    if len(rgba)!=4 or any(type(c) is not int or not 0<=c<=255 for c in rgba):raise ValueError('ExplicitpackedRGBA8required')
    if any(v[i][j]<=0 for i,j in ((6,0),(6,1),(7,0),(7,1))) or not 0<v[7][3]<v[6][3]:raise ValueError('Immediate clipping requires positive source guards andrange')
    scaled_uv=tuple(tuple(r(x*4096.) for x in uv) for uv in uvs)
    if any(not -2147483648<=x<2147483648 for uv in scaled_uv for x in uv):raise ValueError('Immediate FTOI12 exceeds signed32')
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
    if any(all(f[plane] for f in original) for plane in range(6)):return ()
    planes=(lambda p:r(p[2]-v[7][3]),lambda p:r(v[6][3]-p[2]),lambda p:r(p[2]+r(v[7][1]*p[1])),lambda p:r(p[2]-r(v[7][1]*p[1])),lambda p:r(p[2]+r(v[6][1]*p[0])),lambda p:r(p[2]-r(v[6][1]*p[0])))
    polygon=[(p,uvs[i]+tuple(float(c) for c in rgba)) for i,p in enumerate(transformed)]
    for index,plane in enumerate(planes):
        if not polygon:break
        current=tuple(flags(p[0])[index] for p in polygon)
        if all(current):polygon=[];break
        if not any(current):continue
        output=[];a=polygon[-1];da=plane(a[0])
        for b in polygon:
            db=plane(b[0]);ina=da>=0;inb=db>=0
            if ina!=inb:
                inverse=r(1/r(db-da))
                def blend(aa,bb):return tuple(r(r(r(x*db)-r(y*da))*inverse) for x,y in zip(aa,bb))
                output.append((blend(a[0],b[0]),blend(a[1],b[1])))
            if inb:output.append(b)
            a=b;da=db
        polygon=output
    projected=[]
    for p,attributes in polygon:
        if p[2]<=0:raise ValueError('Clipped immediate W requires positive')
        q=r(1/p[2]);xyz=(r(bias[0]+r(p[0]*q)),r(bias[1]+r(p[1]*q)),r(bias[2]+r(scale[2]*q)))
        uv=attributes[:2];color=tuple(_byte(c) for c in attributes[2:]);fog=max(0.,min(255.,r(r(-bias[3]*scale[3])+r(p[2]*scale[3]))))
        scaled=tuple(r(c*16.) for c in xyz)
        if any(not -2147483648<=c<2147483648 for c in scaled):raise ValueError('Immediate FTOI4 exceeds signed32')
        projected.append(ClippedImmediateVertex(tuple(math.trunc(c) for c in scaled),tuple(r(t*q) for t in uv)+(q,),math.trunc(r(fog*16.)),color))
    return tuple((projected[0],projected[i],projected[i+1]) for i in range(1,len(projected)-1))

