"""EXPLORE surface. Explicit experimental finite sky packets; no automatic
source provider.

The source color and binary32 quotient corrections are integrated in shared
services. A constant-texture control matches original GS images; the patterned
stress retains measured native interpolation/alpha-threshold depth residuals.
"""
import struct
from dataclasses import dataclass
from dataclasses import replace
from srcexplorer.adapter.nativegraphics import (prepare_sky_submission,sky_component_strips,
    clip_sky_strip,initialize_sky_camera_headers,SkySubmission,round_texel_coordinates)
from srcexplorer.view3d.gstriangle import TrianglePacket
from srcexplorer.view3d.gsfragment import FragmentState
from srcexplorer.view3d.gssampler import TextureState


def flush_texel_rounding(packets,*,sprite=False):
    """Apply the emulator's draw-flush STQ rounding to one submission.

    PCSX2 ``GSState::FlushPrim`` rounds every vertex's texel coordinates
    (``gsstate.round_texel_coordinates``) when the draw uses STQ (FST off)
    and is a sprite or all of its vertices share one Z. The rule looks at the
    whole submission, so it is decided here, over every packet, not per
    triangle. Packets that use FST, and submissions whose Z differ, are
    returned unchanged. Measured on the 32 patterned sky controls: 1,324
    color and 7 depth differences against the native bytes before, 2 and 0
    after (parity lane, PARITY404).
    """
    packets=tuple(packets)
    if not packets:return packets
    if not sprite and len({z for packet in packets for z in packet.z})!=1:return packets
    return tuple(packet if packet.fst else replace(packet,coordinates=tuple(
        round_texel_coordinates(row) for row in packet.coordinates)) for packet in packets)


@dataclass(frozen=True)
class SkySourcePass:
    submission: SkySubmission
    packets: tuple


def sky_source_pass(component_packet,parameters,camera,texture,*,component,
                camera_state,material_threshold,colclamp,pabe,fba):
    """Compose explicit source sky geometry/state; no image/provider discovery.

    Supports recovered level-zero PSMCT32 textures and PSMCT32 framebuffer,
    source TEST30000/3140B(always-depth-pass), and PSMZ32/24 source0/1depth.
    TextureState carries explicit current filtering and native RGBA bytes.
    Returned submission retains its material-cache flag for the pass owner.
    This does not acquire texture bindings, infer phase/component order,
    create a target or submit commands. Clipping's measured finite/attribute
    limits remain; no whole-frame native equivalence is implied. In32 explicit high-frequency
    controls, the shared finite CPU/GPU images agreed completely while original
    native GS retained 1,324 differing color pixels (maximum channel error 19) and seven alpha-test
    depth differences; with the flush texel rounding (flush_texel_rounding) the
    CPU loop retains 2 color and 0 depth differences. Not universal bounds.
    Only logical PSMCT32 with PSMZ32/24 state is supported, not VRAM alias/store parity.
    """
    for value in (colclamp,pabe,fba):
        if type(value) is not bool:raise ValueError('Sky fragment controls require explicit booleans')
    submission=prepare_sky_submission(component_packet,parameters,component=component,
        camera_state=camera_state,material_threshold=material_threshold)
    if not submission.dma_packet:return SkySourcePass(submission,())
    if not isinstance(texture,TextureState) or texture.tex1 is not None:raise ValueError('Sky requires an explicit owned native level-zero texture')
    payload=submission.dma_packet[16:208]
    pairs=tuple(struct.unpack_from('<2Q',payload,i) for i in range(64,192,16))
    if tuple(register for value,register in pairs)!=(0x47,0x42,0x08,0x06,0x4c,0x4e,0x18,0x40):
        raise ValueError('Sky requires the source GS state register layout')
    test,alpha,clamp,tex0,frame,zbuf,offset,scissor=(value for value,register in pairs)
    if test not in (0x30000,0x3140b) or ((frame>>24)&63)!=0 or ((zbuf>>24)&15) not in (0,1):
        raise ValueError('Sky target/test exceeds explicit supported source state')
    if ((tex0>>20)&63)!=0 or ((tex0>>26)&15)>10 or ((tex0>>30)&15)>10:
        raise ValueError('Sky requires a supported level-zero PSMCT32 source image')
    if (texture.width,texture.height)!=(1<<((tex0>>26)&15),1<<((tex0>>30)&15)) or texture.clamp!=clamp:
        raise ValueError('Sky texture dimensions/clamp do not match its explicit source binding')
    headers=initialize_sky_camera_headers(bytes(144))[112:]
    tag,registers=struct.unpack_from('<2Q',headers)
    prim=(tag>>47)&2047
    if prim!=0x54 or registers!=0x512:raise ValueError('Unsupported source sky primitive layout')
    fragment=FragmentState(test,alpha,(frame>>32)&0xffffffff,bool(zbuf&(1<<32)),bool(prim&64),colclamp,pabe,fba,24 if ((zbuf>>24)&15)==1 else 32)
    xyoffset=(offset&65535,(offset>>32)&65535)
    clip=(scissor&2047,(scissor>>32)&2047,(scissor>>16)&2047,(scissor>>48)&2047)
    depth=struct.unpack_from('<I',submission.component_packet,12)[0]
    if depth not in (0,1):raise ValueError('Sky source depth requires the measured0/1words')
    packets=[]
    for strip in sky_component_strips(submission.component_packet):
        for triangle in clip_sky_strip(strip,camera,depth_word=depth).triangles:
            packets.append(TrianglePacket(tuple(tuple(value&65535 for value in vertex.xyz[:2]) for vertex in triangle),
                xyoffset,clip,tuple(tuple(value&255 for value in vertex.rgba) for vertex in triangle),
                tuple(vertex.xyz[2] for vertex in triangle),(0,0,0),tuple(vertex.stq for vertex in triangle),
                bool(prim&256),bool(prim&8),texture,fragment,(tex0>>35)&3,bool(tex0&(1<<34)),(0,0,0),bool(prim&32)))
    # Triangles from one strip list, one Z word: the flush rounding applies.
    return SkySourcePass(submission,flush_texel_rounding(packets,sprite=(prim&7)==6))
