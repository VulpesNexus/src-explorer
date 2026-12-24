"""Bounded DS homogeneous polygon clipping with explicit integer inputs.

This finite reference matches retained emulated DS219 position/UV controls.
It does not acquire matrices, palette state, materials, or a live frame.
Plane order and outside-endpoint integer staging are cross-checked against
melonDS 1.1 GPU3D.cpp; hardware clipping remains separately unqualified.
"""
from dataclasses import dataclass
from itertools import islice


@dataclass(frozen=True)
class DSClipVertex:
    position: tuple
    uv: tuple
    clipped: bool


def _vectors(values,width,limit,label):
    try:result=tuple(tuple(islice(row,width+1)) for row in islice(values,5))
    except TypeError as error:raise ValueError(label+' requires integer vectors') from error
    if any(len(row)!=width or any(type(value) is not int or not -limit<=value<=limit for value in row) for row in result):
        raise ValueError(label+' exceeds the explicit integer domain')
    return result


def _quotient(numerator,denominator):
    return (abs(numerator)//abs(denominator))*(-1 if (numerator<0)!=(denominator<0) else 1)


def clip_projected_polygon(positions,uvs,*,far_clip):
    """Clip one explicit triangle or quad, retaining immutable integer words.

    Positions are signed homogeneous XYZW words bounded to +/-0x7fffff;
    UVs are signed16 words. The bound keeps every staged product within
    signed64 and the denominator within signed32. No overflow is emulated.
    Positive surviving W already fits24 bits; zero W is retained as geometry,
    without a rasterization claim. far_clip is the explicit polygon control.

    Z/Y/X positive then negative planes use an outside-endpoint rational
    intersection, with division truncated toward zero. Color interpolation,
    native ordering/winding, culling, strip reuse, viewport/depth conversion,
    automatic context, framebuffer behavior, and hardware parity are absent.
    """
    points=_vectors(positions,4,0x7fffff,'DS clip positions')
    coordinates=_vectors(uvs,2,32768,'DS clip UVs')
    if len(points) not in (3,4) or len(coordinates)!=len(points):
        raise ValueError('DS clipping requires three or four aligned vertices')
    if any(value>32767 for row in coordinates for value in row):
        raise ValueError('DS clip UVs exceed signed16')
    if type(far_clip) is not bool:raise ValueError('DS far clipping requires an explicit boolean')
    polygon=tuple(DSClipVertex(point,uv,False) for point,uv in zip(points,coordinates))
    if not far_clip and any(vertex.position[2]>vertex.position[3] for vertex in polygon):return ()
    for axis in (2,1,0):
        for side in (1,-1):
            output=[]
            for index,a in enumerate(polygon):
                if side*a.position[axis]<=a.position[3]:
                    output.append(a);continue
                for b in (polygon[index-1],polygon[(index+1)%len(polygon)]):
                    if side*b.position[axis]>b.position[3]:continue
                    da=a.position[3]-side*a.position[axis]
                    db=b.position[3]-side*b.position[axis]
                    denominator=da-db
                    position=[x+_quotient((y-x)*da,denominator) for x,y in zip(a.position,b.position)]
                    position[axis]=side*position[3]
                    uv=tuple(x+_quotient((y-x)*da,denominator) for x,y in zip(a.uv,b.uv))
                    output.append(DSClipVertex(tuple(position),uv,True))
            if len(output)>10:raise ValueError('DS clipped polygon exceeds the finite vertex budget')
            polygon=tuple(output)
            if not polygon:return ()
    return polygon
