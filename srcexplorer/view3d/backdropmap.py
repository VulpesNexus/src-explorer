"""EXPLORE surface. Explicit finite procedural64x32 sky sprite composition for
integer targets."""
from srcexplorer.adapter.nativegraphics import backdrop_sprite_plan
from srcexplorer.view3d.gstriangle import TrianglePacket
from srcexplorer.view3d.gsfragment import FragmentState
from srcexplorer.view3d.gssampler import TextureState

def backdrop_packets(parameters,texture,*,rgba,colclamp,pabe,fba):
    """Compose source mode3/7/4 rectangles into logical triangle packets.

    Explicit owned32square PSMCT32 source image, source2DpackedRGBA and
    global fragment controls are required. Sampler is sourcelevel0linear,
    repeatU/V,MODULATETCCtrue; no texture/provider/mode/phase acquisition.
    Outputlogical64x32uses TEST31001/ALPHA2A,6A,54 and source frame masks,
    with Zmasked. No physicalVRAMaliases/PSMZ24stores or nativeSPRITE opcode
    reproduction is implied; finite triangle interpolation stays qualified.
    """
    if any(type(value) is not bool for value in (colclamp,pabe,fba)):
        raise ValueError('Backdrop fragment controls require explicit booleans')
    if not isinstance(texture,TextureState) or texture.tex1 is not None or (texture.width,texture.height,texture.clamp,texture.linear)!=(32,32,0,True):
        raise ValueError('Backdrop requires owned32square nativeRGBA/linear/repeat source image')
    try:rgba=tuple(rgba)
    except TypeError as error:raise ValueError('Backdrop requires explicit packedRGBA8') from error
    if len(rgba)!=4 or any(type(value) is not int or not 0<=value<=255 for value in rgba):
        raise ValueError('Backdrop requires explicit packedRGBA8')
    try:parameters=tuple(parameters)
    except TypeError as error:raise ValueError("Backdrop parameters require20finite numeric fields") from error
    if len(parameters)!=20 or any(type(value) not in (int,float) for value in parameters):
        raise ValueError("Backdrop parameters require20finite numeric fields")
    output=[]
    try:plan=backdrop_sprite_plan(parameters)
    except (OverflowError,TypeError) as error:
        raise ValueError('Backdrop parameters must produce finite source sprites') from error
    for batch in plan:
        if batch.blend_mode not in (3,7,4):raise ValueError('Unsupported source backdrop mode')
        state=FragmentState(0x31001,{3:0x2a,7:0x6a,4:0x54}[batch.blend_mode],0 if batch.blend_mode==7 else 0xff000000,True,True,colclamp,pabe,fba)
        for pair,uv_pair in zip(batch.corners,batch.uv):
            (x0,y0),(x1,y1)=pair;(u0,v0),(u1,v1)=uv_pair
            points=((int(x0*16),int(y0*16)),(int(x1*16),int(y0*16)),(int(x0*16),int(y1*16)),(int(x1*16),int(y1*16)))
            coordinates=((u0,v0,1.),(u1,v0,1.),(u0,v1,1.),(u1,v1,1.))
            for indices in ((0,1,2),(2,1,3)):
                output.append(TrianglePacket(tuple(points[i] for i in indices),(0,0),(0,0,63,31),(rgba,)*3,(0,)*3,(0,)*3,tuple(coordinates[i] for i in indices),False,False,texture,state,0,True,(0,0,0),False))
    return tuple(output)
