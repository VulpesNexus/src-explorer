'''Explicit finite PS2 triangle coverage coverage.

XY are raw post-transform GS16-bit register coordinates. Offset and inclusive
scissor are caller inputs. This module neither projects/clips homogeneous
vertices nor infers primitive/pass/frame state.
'''
from dataclasses import dataclass

@dataclass(frozen=True)
class TriangleSample:
    x: int
    y: int
    weights: tuple
    area: int


def _pairs(values, count, maximum, name):
    try:
        values=tuple(tuple(v) for v in values)
    except TypeError as exc:
        raise ValueError(name+' requires explicit coordinate pairs') from exc
    if len(values)!=count or any(len(v)!=2 or any(type(c) is not int or not 0<=c<=maximum for c in v) for v in values):
        raise ValueError(name+' requires explicit unsigned coordinate pairs')
    return values


def triangle_coverage(xy16, *, xyoffset, scissor):
    '''Yield covered integer GS sample locations and exact edge numerators.

    xy16 is three raw unsigned16 XY12.4 pairs; xyoffset is the raw unsigned16
    XYOFFSET pair. Subtraction remains signed, without unsigned wrapping;
    extreme16-bit wrapping/overflow is not established by the controls.
    scissor=(left,top,right,bottom) is an inclusive unsigned11 rectangle;
    an inverted rectangle or zero-area triangle emits no samples.

    Samples lie at integer pixel locations. Top/left edges are inclusive and
    bottom/right edges exclusive. Returned three integer weights retain the
    caller's original vertex order under either winding and sum to area.
    Texture/fog/color/depth interpolation and framebuffer writes are separate.
    This finite stage does not implement homogeneous clipping, antialiasing,
    sprites/lines, native Gouraud/STQ staging or automatic scene/pass state.
    '''
    points=_pairs(xy16,3,65535,'XY12.4')
    offset=_pairs((xyoffset,),1,65535,'XYOFFSET')[0]
    try:
        scissor=tuple(scissor)
    except TypeError as exc:
        raise ValueError('SCISSOR requires four unsigned11 bounds') from exc
    if len(scissor)!=4 or any(type(v) is not int or not 0<=v<=2047 for v in scissor):
        raise ValueError('SCISSOR requires four unsigned11 bounds')
    left,top,right,bottom=scissor
    points=tuple((p[0]-offset[0],p[1]-offset[1]) for p in points)
    def edge(a,b,p):
        return (b[0]-a[0])*(p[1]-a[1])-(b[1]-a[1])*(p[0]-a[0])
    a,b,c=points;area=edge(a,b,c);order=(0,1,2)
    if not area or left>right or top>bottom:
        return
    if area<0:
        b,c=c,b;area=-area;order=(0,2,1)
    edges=((b,c),(c,a),(a,b))
    inclusive=tuple(v[1]<u[1] or (v[1]==u[1] and v[0]>u[0]) for u,v in edges)
    x0=max(left,(min(a[0],b[0],c[0])+15)//16)
    x1=min(right+1,(max(a[0],b[0],c[0])+15)//16)
    y0=max(top,(min(a[1],b[1],c[1])+15)//16)
    y1=min(bottom+1,(max(a[1],b[1],c[1])+15)//16)
    for y in range(y0,y1):
        for x in range(x0,x1):
            weights=tuple(edge(u,v,(x*16,y*16)) for u,v in edges)
            if all(w>0 or (w==0 and accept) for w,accept in zip(weights,inclusive)):
                original=[0,0,0]
                for index,weight in zip(order,weights):
                    original[index]=weight
                yield TriangleSample(x,y,tuple(original),area)

