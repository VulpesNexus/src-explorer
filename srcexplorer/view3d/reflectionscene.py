"""EXPLORE surface. Explicit ordered five-face rendering and recovered
sphere-map assembly.

Inputs are prepared source packets, clear values, and optional explicit prior
map bytes. No saved GS image is discovered or substituted.
Scene/history/material discovery remains separate. Owned readbacks connect
integer source passes to the recovered warp without normalizing native alpha.
"""
from dataclasses import dataclass
from contextlib import contextmanager, nullcontext
from PySide6.QtGui import QOpenGLContext
from .gsinterlock import InterlockedTarget, InterlockedTriangles
from .gstriangle import TrianglePacket
from .gssampler import TextureState
from .reflectionmap import reflection_packets
from .reflectionwarp import _ReflectionWarpTriangles
from .reflectionfaces import _ReflectionFaceTriangles, validate_source_faces
from srcexplorer.adapter.nativegraphics import retain_frontend_reflection_history,frontend_reflection_depth_destination


@dataclass(frozen=True)
class ReflectionFacePasses:
    layers: tuple
    clear_rgba: tuple
    clear_depth: int

    def __post_init__(self):
        try:
            layers=tuple(tuple(layer) for layer in self.layers)
            color=tuple(self.clear_rgba)
        except TypeError as error:
            raise ValueError('Reflection face requires ordered packet layers and clear RGBA') from error
        if any(not isinstance(packet,TrianglePacket) for layer in layers for packet in layer):
            raise ValueError('Reflection layers require validated source triangles')
        if len(color)!=4 or any(type(v) is not int or not 0<=v<=255 for v in color):
            raise ValueError('Reflection face clear requires four byte values')
        if type(self.clear_depth) is not int or not 0<=self.clear_depth<=0xffffffff:
            raise ValueError('Reflection face clear depth requires uint32')
        object.__setattr__(self,'layers',layers)
        object.__setattr__(self,'clear_rgba',color)


@dataclass(frozen=True)
class ReflectionMapImage:
    faces: tuple
    texture: TextureState


@contextmanager
def _temporary_target(width,height):
    target=InterlockedTarget(width,height)
    try:
        yield target
    except BaseException as primary:
        try:target.close()
        except BaseException as cleanup:
            primary.add_note('Reflection target cleanup also failed: '+repr(cleanup))
        raise
    else:
        target.close()



@contextmanager
def _temporary_warp_renderer():
    renderer=_ReflectionWarpTriangles()
    try:
        yield renderer
    except BaseException as primary:
        try:renderer.close()
        except BaseException as cleanup:
            primary.add_note('Reflection warp cleanup also failed: '+repr(cleanup))
        raise
    else:
        renderer.close()


@contextmanager
def _temporary_face_renderer():
    renderer=_ReflectionFaceTriangles()
    try:
        yield renderer
    except BaseException as primary:
        try:renderer.close()
        except BaseException as cleanup:
            primary.add_note('Reflection source cleanup also failed: '+repr(cleanup))
        raise
    else:
        renderer.close()


def render_reflection_map(renderer, plan, face_passes, *, previous_map=None, depth_alias=False, source_setup=False):
    """Render explicit source layers in order, then the recovered five-face warp.

    Requires the current renderer's GL4.3/interlock context. The five faces
    have the measured 128/128/128/64/64 by128 layout. All input validation
    precedes drawing; temporary targets close on success or failure. Results
    contain owned byte textures, so subsequent draws cannot change them.
    An optional owned 256-square previous_map supplies explicit destination
    history outside the recovered warp footprint; inside writes are unchanged.
    With depth_alias=True, the five owned Z24 readbacks initialize the map
    through the recovered depth/map allocation alias. previous_map is required
    to preserve its upper bytes; initial depth/clear choices remain explicit.
    With source_setup=True, an independently owned restricted source-face
    renderer uses the measured row/lane setup. Every packet must match its
    finite material/numeric profile, and all face clears must be zero.
    The default retains the supplied renderer and its general interpolation.
    No captured image, automatic scene, source eligibility or fallback is
    supplied by this operation. Finite rasterization qualifications of the
    constituent source passes and warp remain applicable.
    """
    if not isinstance(renderer,InterlockedTriangles):
        raise ValueError('Reflection composition requires native ordered renderer')
    if QOpenGLContext.currentContext()!=renderer.context or not renderer._views:
        raise RuntimeError('Reflection composition requires current open owning renderer')
    try:passes=tuple(face_passes)
    except TypeError as error:
        raise ValueError('Reflection composition requires five face passes') from error
    if len(passes)!=5 or any(not isinstance(p,ReflectionFacePasses) for p in passes):
        raise ValueError('Reflection composition requires five typed face passes')
    dimensions=tuple((128 if i<3 else 64,128) for i in range(5))
    # Validate the entire source plan before allocating or mutating targets.
    empty=tuple(TextureState(w,h,bytes(w*h*4),5,True) for w,h in dimensions)
    reflection_packets(plan,empty)
    if previous_map is not None and (not isinstance(previous_map,TextureState) or
            (previous_map.width,previous_map.height)!=(256,256)):
        raise ValueError('Reflection history requires an owned 256-square image')
    if type(depth_alias) is not bool:
        raise ValueError('Reflection depth alias requires an explicit boolean')
    if depth_alias:
        if previous_map is None:
            raise ValueError('Reflection depth alias requires explicit initial map bytes')
        if any(face.clear_depth>0xffffff or any(not packet.fragment.z_mask and packet.fragment.depth_bits!=24 for layer in face.layers for packet in layer) for face in passes):
            raise ValueError('Reflection depth alias requires Z24 clears and depth writers')
    if type(source_setup) is not bool:
        raise ValueError('Reflection source setup requires an explicit boolean')
    if source_setup:
        for (width,height),face in zip(dimensions,passes):
            if face.clear_rgba!=(0,0,0,0) or face.clear_depth!=0:
                raise ValueError('Reflection source setup requires measured zero clears')
            validate_source_faces(width,height,(p for layer in face.layers for p in layer))
    faces=[];depths=[]
    with (_temporary_face_renderer() if source_setup else nullcontext(renderer)) as source:
        for (width,height),face in zip(dimensions,passes):
            with _temporary_target(width,height) as target:
                target.clear(face.clear_rgba,face.clear_depth)
                for layer in face.layers:source.draw_many(target,layer)
                faces.append(TextureState(width,height,target.read_rgba(),5,True))
                if depth_alias:depths.append(target.read_depth())
    if depth_alias:
        previous_map=TextureState(256,256,frontend_reflection_depth_destination(depths,initial_map=previous_map.rgba),5,True)
    with _temporary_target(256,256) as target:
        target.clear((0,0,0,0),0)
        with _temporary_warp_renderer() as warp:
            warp.draw_many(target,reflection_packets(plan,faces))
        rgba=target.read_rgba()
        if previous_map is not None:
            rgba=retain_frontend_reflection_history(rgba,previous_map.rgba)
        result=TextureState(256,256,rgba,5,True)
    return ReflectionMapImage(tuple(faces),result)
