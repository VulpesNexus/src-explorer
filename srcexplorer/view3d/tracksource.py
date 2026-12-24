"""EXPLORE surface. Explicit finite source-track triangles composed with owned
GS material state."""
import struct
from dataclasses import dataclass
from srcexplorer.adapter.nativegraphics import clip_track_triangle, clip_normal_track_triangle
from .gstriangle import TrianglePacket
from .gsfragment import FragmentState
from .gssampler import TextureState

@dataclass(frozen=True)
class TrackSourcePass:
    packets: tuple


def track_source_pass(positions, texture_uvs, rgba_words, camera_vectors, *,
                      source_program, source_flags, accepted, primitive,
                      camera_state, fragment, texture, tex0,
                      normal_alpha=None, light_direction=None, eye=None,
                      glossiness=None, specularity=None, minimum=None,
                      bypass_normal_alpha=False):
    """Compose one explicitly accepted source triangle and its clipped strip.

    Caller must resolve incoming ADC, culling and visibility before calling;
    accepted is a required boolean, never an inferred PVS. Supply consecutive
    original strip order (i-2,i-1,i) to clipping, including odd triangles.
    Resolve parity separately for culling; swapping input vertices changes
    source clipping interpolation and output order.
    The four measured original programs support finite flags10, zero source
    UV offset and XYZF2 output. This adapter owns no scene, material lookup,
    camera selection, framebuffer allocation or texture acquisition.
    PRIM4C/5C retains source IIP/ABE with fog disabled. Camera FRAME/ZBUF must
    agree with the explicit FragmentState. Owned decoded indexed images are
    allowed: TEX0 dimensions/TFX/TCC apply after the caller's CLUT decode.
    TEX1/filter/CLAMP are explicit in TextureState; no sampler bias inferred.
    Explicit bypass_normal_alpha carries the original headerZ branch for
    normal programs, without unused lighting inputs or phase inference.
    Generated alpha wraps only here, after source clipping. Native weighted
    interpolation/reciprocal-sqrt residuals remain; no full-frame equivalence.
    """
    if type(accepted) is not bool or type(primitive) is not int or primitive not in (0x4c,0x5c):
        raise ValueError('Track requires explicit acceptance and source PRIM4C/5C')
    if not isinstance(fragment,FragmentState) or not fragment.abe:
        raise ValueError('Track requires explicit source ABE fragment state')
    try:camera=memoryview(camera_state).tobytes()
    except (TypeError,ValueError) as error:raise ValueError('Track requires explicit64byte camera GS state') from error
    if len(camera)!=64:raise ValueError('Track requires explicit64byte camera GS state')
    frame,zbuf,offset,scissor=(struct.unpack_from('<Q',camera,i)[0] for i in (0,16,32,48))
    depth_format=(zbuf>>24)&15
    if (frame>>24)&63 or depth_format not in (0,1):
        raise ValueError('Track requires PSMCT32 with PSMZ32/24')
    if (fragment.depth_bits,fragment.z_mask,fragment.framebuffer_mask)!=(24 if depth_format else 32,bool(zbuf&(1<<32)),(frame>>32)&0xffffffff):
        raise ValueError('Track camera and explicit fragment masks/depth must agree')
    if type(tex0) is not int or not 0<=tex0<1<<64:
        raise ValueError('Track requires an explicit unsigned TEX0 word')
    if primitive&16:
        if not isinstance(texture,TextureState):raise ValueError('Track requires an owned decoded source texture')
        if (texture.width,texture.height)!=(1<<((tex0>>26)&15),1<<((tex0>>30)&15)):
            raise ValueError('Track image dimensions must match source TEX0')
        function=(tex0>>35)&3;tcc=bool(tex0&(1<<34))
    else:
        if texture is not None or tex0!=0:raise ValueError('Untextured track requires no binding')
        # Identity modulation represents PRIM.TME=0 in the shared textured
        # packet renderer. This is an internal identity, not authored pixels.
        texture=TextureState(1,1,bytes((128,128,128,128)),5,False)
        function=0;tcc=False
    if type(bypass_normal_alpha) is not bool:
        raise ValueError('Normal alpha bypass requires an explicit boolean')
    lighting=(normal_alpha,light_direction,eye,glossiness,specularity,minimum)
    if type(source_program) is int and source_program in (0x46a800,0x46ee80):
        if not bypass_normal_alpha and any(value is None for value in lighting):raise ValueError('Normal track program requires all explicit lighting inputs')
        strip=clip_normal_track_triangle(positions,texture_uvs,rgba_words,normal_alpha,camera_vectors,source_program=source_program,source_flags=source_flags,light_direction=light_direction,eye=eye,glossiness=glossiness,specularity=specularity,minimum=minimum,bypass_normal_alpha=bypass_normal_alpha)
    else:
        if bypass_normal_alpha:raise ValueError('Prelit track program has no normal alpha bypass')
        if any(value is not None for value in lighting):raise ValueError('Prelit track program cannot consume normal-lighting inputs')
        strip=clip_track_triangle(positions,texture_uvs,rgba_words,camera_vectors,source_program=source_program,source_flags=source_flags)
    xyoffset=(offset&65535,(offset>>32)&65535)
    clip=(scissor&2047,(scissor>>32)&2047,(scissor>>16)&2047,(scissor>>48)&2047)
    packets=[]
    for triangle in strip.triangles if accepted else ():
        packets.append(TrianglePacket(
            tuple(tuple(word&65535 for word in v.xyz_words[:2]) for v in triangle),
            xyoffset,clip,tuple(tuple(word&255 for word in v.rgba_words) for v in triangle),
            tuple((v.xyz_words[2]>>4)&0xffffff for v in triangle),(0,0,0),
            tuple(v.stq for v in triangle),False,True,texture,fragment,function,tcc,(0,0,0),False))
    return TrackSourcePass(tuple(packets))
