"""EXPLORE surface. Explicit recovered front-end sphere-map assembly from five
source images."""
from srcexplorer.adapter.nativegraphics import FrontendReflectionPlan,FrontendReflectionFace,FRONTEND_FACE_WARPS,frontend_warp_strip,frontend_reflection_stq
from srcexplorer.view3d.gstriangle import TrianglePacket
from srcexplorer.view3d.gsfragment import FragmentState
from srcexplorer.view3d.gssampler import TextureState

def reflection_packets(plan,face_textures):
    if not isinstance(plan,FrontendReflectionPlan):
        raise ValueError('Reflection warp requires typed source plan')
    try:faces=tuple(face_textures);plan_faces=tuple(plan.faces)
    except TypeError as error:raise ValueError('Reflection warp requires five source textures') from error
    if (len(plan_faces)!=5 or len(faces)!=5 or plan.target_extent!=(256,256)
            or plan.target_xyoffset!=(128,128) or plan.view_window!=(1.,1.)):
        raise ValueError('Reflection warp requires the measured five-face front-end layout')
    for index,face in enumerate(plan_faces):
        if not isinstance(face,FrontendReflectionFace):
            raise ValueError('Reflection warp requires typed source faces')
        try:
            columns=tuple(tuple(column) for column in face.warp_columns)
        except TypeError as error:
            raise ValueError('Reflection warp requires explicit finite columns') from error
        if (len(columns)!=4 or any(len(column)!=3 or any(type(v) not in (int,float) for v in column) for column in columns)
                or columns!=FRONTEND_FACE_WARPS[index]):
            raise ValueError('Reflection warp requires the recovered front-end face transforms')
        if any(type(v) is not int for v in (face.width,face.height)):
            raise ValueError('Reflection face dimensions require integers')
    if any(type(v) not in (int,float) for v in plan.view_window):
        raise ValueError('Reflection view window requires numeric components')
    packets=[];fragment=FragmentState(0x30000,0x80000000A8,0,True,True,True,False,False)
    for index,(face,texture) in enumerate(zip(plan_faces,faces)):
        dimensions=(128 if index<3 else 64,128)
        if (not isinstance(texture,TextureState) or (texture.width,texture.height)!=dimensions
                or (face.width,face.height)!=dimensions or texture.clamp!=5 or not texture.linear):
            raise ValueError('Reflection face requires measured dimensions and clamped linear sampling')
        strip=frontend_warp_strip(FRONTEND_FACE_WARPS[index])
        for vertex in range(2,len(strip)):
            indices=(vertex-2,vertex-1,vertex)
            corners=tuple(strip[i] for i in indices)
            packets.append(TrianglePacket(tuple(v[2:] for v in corners),(2048,2048),(0,0,255,255),
                ((128,128,128,128),)*3,(0,0,0),(0,0,0),tuple(frontend_reflection_stq(v[0],v[1]) for v in corners),
                False,False,texture,fragment,0,True,(0,0,0),False))
    return tuple(packets)
