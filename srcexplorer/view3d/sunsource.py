"""EXPLORE surface. Explicit experimental source sun packets; no automatic
scene/provider lookup."""
import struct
from dataclasses import dataclass
from srcexplorer.adapter.nativegraphics import sun_envmap_submission,SunEnvmapSubmission
from srcexplorer.adapter.nativegraphics import clip_immediate_triangle
from .gstriangle import TrianglePacket
from .gsfragment import FragmentState
from .gssampler import TextureState

@dataclass(frozen=True)
class SunSourcePass:
    submission: SunEnvmapSubmission
    packets: tuple


def sun_source_pass(prepared,corona_positions,corona_uv,camera_vectors,corona_texture,sun_texture,*,reflection_origin,camera_state,corona_binding,sun_binding,inherited_zbuf,colclamp,pabe,fba):
    """Join explicit source sun producer, finite clipping and owned GS packets.

    Caller supplies camera vectors/state, prepared sun, corona grid, bindings,
    both current level-zero images and inherited ZBUF. Corona emits no ZBUF;
    the disk uses its source camera ZBUF with ZMSK set. PSMCT32 with explicit
    PSMZ32/24 is supported. No texture acquisition, owner visibility, occlusion,
    scene/phase/history selection, target allocation or drawing is inferred.
    Immediate clipping retains its measured interpolation/logicalfan limits;
    these packets are not full-frame or live viewport certification.
    """
    if any(type(v) is not bool for v in (colclamp,pabe,fba)):
        raise ValueError('Sun fragment controls require explicit booleans')
    def depth_state(value):
        if type(value) is not int or not 0<=value<1<<64 or ((value>>24)&15) not in (0,1):
            raise ValueError('Sun requires an explicit PSMZ32 or PSMZ24 depth word')
        return 24 if (value>>24)&15 else 32
    depth_state(inherited_zbuf)
    submission=sun_envmap_submission(prepared,corona_positions,corona_uv,reflection_origin=reflection_origin,camera_state=camera_state,corona_binding=corona_binding,sun_binding=sun_binding)
    camera=bytes(camera_state)
    frame,zbuf,offset,scissor=(struct.unpack_from('<Q',camera,i)[0] for i in (0,16,32,48))
    if (frame>>24)&63:raise ValueError('Sun requires a PSMCT32 framebuffer')
    depth_state(zbuf)
    xyoffset=(offset&65535,(offset>>32)&65535)
    clip=(scissor&2047,(scissor>>32)&2047,(scissor>>16)&2047,(scissor>>48)&2047)
    # Detach caller-owned vectors once so every strip sees the same input.
    try:camera_vectors=tuple(tuple(v) for v in camera_vectors)
    except TypeError as error:raise ValueError('Sun requires explicit camera vectors') from error
    def binding(texture,raw):
        if not isinstance(texture,TextureState) or texture.tex1 is not None:raise ValueError('Sun requires explicit owned native textures')
        tex0=struct.unpack_from('<Q',raw)[0]
        if ((tex0>>20)&63)!=0 or ((tex0>>26)&15)>10 or ((tex0>>30)&15)>10:
            raise ValueError('Sun requires a supported level-zero PSMCT32 source image')
        if (texture.width,texture.height)!=(1<<((tex0>>26)&15),1<<((tex0>>30)&15)) or texture.clamp!=5 or not texture.linear:
            raise ValueError('Sun image dimensions/filter/clamp must match its source binding')
        return (tex0>>35)&3,bool(tex0&(1<<34))
    corona_material=binding(corona_texture,corona_binding)
    # The source hidden disk does not acquire or consume its image.
    sun_material=binding(sun_texture,sun_binding) if not prepared.hidden else None
    packets=[]
    for strip in submission.strips:
        corona=strip.kind=='corona';texture=corona_texture if corona else sun_texture
        function,tcc=corona_material if corona else sun_material
        current_zbuf=inherited_zbuf if corona else zbuf|(1<<32)
        state=FragmentState(0x31001 if corona else 0x33dc1,0x44,((frame|(0xffffff00000000 if corona else 0))>>32)&0xffffffff,bool(current_zbuf&(1<<32)),True,colclamp,pabe,fba,depth_state(current_zbuf))
        for i in range(len(strip.positions)-2):
            indices=(i,i+1,i+2) if i%2==0 else (i+1,i,i+2)
            triangles=clip_immediate_triangle(tuple(strip.positions[j] for j in indices),tuple(strip.uv[j] for j in indices),camera_vectors,rgba=strip.rgba)
            for triangle in triangles:
                packets.append(TrianglePacket(tuple(tuple(v&65535 for v in vertex.xyz_words[:2]) for vertex in triangle),xyoffset,clip,tuple(vertex.rgba for vertex in triangle),tuple((vertex.xyz_words[2]>>4)&0xffffff for vertex in triangle),tuple((vertex.fog_word>>4)&255 for vertex in triangle),tuple(vertex.stq for vertex in triangle),False,True,texture,state,function,tcc,(0,0,0),False))
    return SunSourcePass(submission,tuple(packets))
