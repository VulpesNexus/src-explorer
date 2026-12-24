"""EXPLORE surface. Explicit native packet triangle material pass.

Recovered coverage, owned level-zero texture addressing, TFX/fog and ordered
RGBA32/depth writes compose here. Attribute interpolation is a finite weighted
reference, not the GS software renderer's private lane/rounding model. Caller
supplies already transformed/clipped XY, packed colors, Z, FST UV or STQ and
all register state; source discovery and viewport camera projection are separate.
"""
from dataclasses import dataclass
import ctypes
import struct
from PySide6.QtGui import QOpenGLContext
from PySide6.QtOpenGL import QOpenGLShader,QOpenGLShaderProgram,QOpenGLVertexArrayObject
from .gscoverage import COVERAGE_FUNCTIONS
from .gsfragment import FRAGMENT_FUNCTIONS,FragmentState
from .gssampler import SAMPLER_FUNCTIONS,TextureState
from .gsbuffer import DESTINATION_FUNCTIONS

FULLSCREEN_VERTEX='#version 330 core\nvoid main(){vec2 p=vec2((gl_VertexID<<1)&2,gl_VertexID&2);gl_Position=vec4(p*2.0-1.0,0,1);}'
TRIANGLE_FRAGMENT=('#version 330 core\n#extension GL_ARB_gpu_shader_fp64 : require\n'+
    COVERAGE_FUNCTIONS+FRAGMENT_FUNCTIONS+SAMPLER_FUNCTIONS+DESTINATION_FUNCTIONS+r"""
uniform ivec4 u_ab,u_c_offset,u_clip;
uniform vec4 u_color0,u_color1,u_color2;
uniform vec3 u_coord0,u_coord1,u_coord2;
uniform ivec4 u_z01,u_z2_fog01,u_fog2_flags;
uniform ivec4 u_fog_color,u_axis_u,u_axis_v;
uniform ivec4 u_fragment;
uniform ivec4 u_material,u_mip;
uniform sampler2D u_image;
out vec4 frag;
void main(){
    ivec2 point=gs_destination_point();dvec3 weights;double area;
    if(!gs_triangle_weights(u_ab.xy,u_ab.zw,u_c_offset.xy,u_c_offset.zw,
        u_clip,point,weights,area))discard;
    dvec3 w=weights/area;
    // Preserve fractional Gouraud color through MODULATE; converting to
    // bytes first darkens textured gradients. Weighted setup remains finite.
    uvec4 color7=u_fog2_flags.y!=0 ? uvec4(trunc(
        (dvec4(u_color0)*weights.x+dvec4(u_color1)*weights.y+dvec4(u_color2)*weights.z)*128.0LF/area)) : uvec4(u_color2)*128u;
    uvec4 color=color7>>7u;
    vec3 coordinate=vec3((dvec3(u_coord0)*weights.x+dvec3(u_coord1)*weights.y+dvec3(u_coord2)*weights.z)/area);
    ivec2 uv4;
    if(u_fog2_flags.z!=0)uv4=ivec2(trunc(coordinate.xy));
    else {
        // Per-fragment binary32 ST/Q projection followed by signed UV4.
        // Keep binary32 numerator and quotient; widen only division so GPU
        // reciprocal approximations do not cross integer UV4 boundaries.
        vec2 projected=vec2(dvec2(coordinate.xy*vec2(u_axis_u.w,u_axis_v.w)*65536.0)/double(coordinate.z));
        uv4=ivec2(trunc(projected))>>12;
    }
    uvec4 sampled=u_mip.y<0 ? gs_sample(u_image,uv4,u_axis_u,u_axis_v,u_fog2_flags.w!=0) : gs_sample_mip(u_image,uv4,ivec2(u_axis_u.w,u_axis_v.w),u_mip,coordinate.z);
    color=u_material.x==0 ? gs_modulate_fixed7(color7,sampled,u_material.y!=0) :
        gs_texture(color,sampled,uint(u_material.x),u_material.y!=0);
    uint fog=uint((double(u_z2_fog01.z)*weights.x+double(u_z2_fog01.w)*weights.y+double(u_fog2_flags.x)*weights.z)/area);
    color=gs_fog(color,uvec3(u_fog_color.rgb),fog,u_material.z!=0);
    double z0=double(u_z01.x)+double(u_z01.y)*65536.0;
    double z1=double(u_z01.z)+double(u_z01.w)*65536.0;
    double z2=double(u_z2_fog01.x)+double(u_z2_fog01.y)*65536.0;
    // Constant depth is an exact uint32 attribute, including values above 2^24.
    // Avoid a roundoff below that integer from normalized weights summing to <1.
    uint z=(z0==z1 && z1==z2) ? uint(z0) :
        uint(clamp((z0*weights.x+z1*weights.y+z2*weights.z)/area,0.0,4294967295.0));
    GSResult result=gs_fragment(color,gs_previous_color(),z,gs_previous_depth(),
        uint(u_fragment.x),uvec2(uint(u_fragment.y),uint(u_fragment.z)),
        uint(u_fragment.w),uint(u_material.w));
    frag=gs_store_result(result);
}
""")


def _integers(values,count,maximum,name):
    try:values=tuple(values)
    except TypeError as exc:raise ValueError(name+' requires explicit integers') from exc
    if len(values)!=count or any(type(v) is not int or not 0<=v<=maximum for v in values):
        raise ValueError(name+' is outside its explicit unsigned domain')
    return values


@dataclass(frozen=True)
class TrianglePacket:
    xy16: tuple
    xyoffset: tuple
    scissor: tuple
    rgba: tuple
    z: tuple
    fog: tuple
    coordinates: tuple
    fst: bool
    gouraud: bool
    texture: TextureState
    fragment: FragmentState
    texture_function: int
    texture_alpha: bool
    fog_color: tuple
    fog_enabled: bool

    def __post_init__(self):
        if not isinstance(self.texture,TextureState) or not isinstance(self.fragment,FragmentState):
            raise ValueError('Native triangle requires validated texture and fragment state')
        if any(type(v) is not bool for v in (self.fst,self.gouraud,self.texture_alpha,self.fog_enabled)):
            raise ValueError('Native triangle selectors require explicit booleans')
        if type(self.texture_function) is not int or not 0<=self.texture_function<=3:
            raise ValueError('Native texture function requires selector0..3')
        for name,count,maximum in (('xyoffset',2,65535),('scissor',4,2047),('z',3,0xffffffff),('fog',3,255),('fog_color',3,255)):
            object.__setattr__(self,name,_integers(getattr(self,name),count,maximum,name))
        for name,width,maximum in (('xy16',2,65535),('rgba',4,255)):
            try:rows=tuple(_integers(row,width,maximum,name) for row in getattr(self,name))
            except TypeError as exc:raise ValueError(name+' requires three coordinate rows') from exc
            if len(rows)!=3:raise ValueError(name+' requires three vertices')
            object.__setattr__(self,name,rows)
        try:raw_coordinates=tuple(tuple(row) for row in self.coordinates)
        except TypeError as exc:raise ValueError('Texture coordinates require three explicit rows') from exc
        if self.fst:
            coords=tuple(_integers(row,2,16383,'UV12.4')+(0,) for row in raw_coordinates)
        else:
            from srcexplorer.adapter.nativegraphics import project_stq_uv16
            coords=[]
            for row in raw_coordinates:
                row=tuple(row)
                project_stq_uv16(self.texture.width,self.texture.height,row)
                # Keep the same finite binary32 input domain as projection.
                coords.append(tuple(struct.unpack('<f',struct.pack('<f',float(v)))[0] for v in row))
            coords=tuple(coords)
        if len(coords)!=3:raise ValueError('Texture coordinates require three vertices')
        if self.texture.tex1 is not None and not self.texture.tex1&1:
            if self.fst or any(row[2]<2**-126 for row in coords):
                raise ValueError('Automatic mip LOD requires STQ with positive normal binary32Q')
        object.__setattr__(self,'coordinates',coords)


class TriangleProgram:
    """Current-context explicit packet renderer; owns program/VAO/raw textures."""
    VERTEX_SOURCE=FULLSCREEN_VERTEX
    FRAGMENT_SOURCE=TRIANGLE_FRAGMENT

    def __init__(self):
        self.context=QOpenGLContext.currentContext()
        if self.context is None:raise RuntimeError('Native triangles require current GL context')
        self.program=QOpenGLShaderProgram()
        for stage,source in ((QOpenGLShader.ShaderTypeBit.Vertex,self.VERTEX_SOURCE),
                             (QOpenGLShader.ShaderTypeBit.Fragment,self.FRAGMENT_SOURCE)):
            if not self.program.addShaderFromSourceCode(stage,source):
                raise RuntimeError('Native triangle shader compile failed: '+self.program.log())
        if not self.program.link():raise RuntimeError('Native triangle link failed: '+self.program.log())
        self.vao=QOpenGLVertexArrayObject()
        if not self.vao.create():raise RuntimeError('Native triangle VAO creation failed')
        self.textures={}
        sampler=self.context.getProcAddress(b'glBindSampler')
        if not sampler:raise RuntimeError('Native triangles require sampler binding support')
        self._bind_sampler=ctypes.WINFUNCTYPE(None,ctypes.c_uint,ctypes.c_uint)(int(sampler))
        self.gl=ctypes.WinDLL('opengl32')
        self.gl.glGenTextures.argtypes=[ctypes.c_int,ctypes.POINTER(ctypes.c_uint)]
        self.gl.glBindTexture.argtypes=[ctypes.c_uint,ctypes.c_uint]
        self.gl.glTexParameteri.argtypes=[ctypes.c_uint,ctypes.c_uint,ctypes.c_int]
        self.gl.glTexImage2D.argtypes=[ctypes.c_uint,ctypes.c_int,ctypes.c_int,ctypes.c_int,ctypes.c_int,ctypes.c_int,ctypes.c_uint,ctypes.c_uint,ctypes.c_void_p]
        self.gl.glDeleteTextures.argtypes=[ctypes.c_int,ctypes.POINTER(ctypes.c_uint)]

    def draw(self,target,packet):
        if not isinstance(packet,TrianglePacket):raise ValueError('Native draw requires a validated triangle packet')
        if QOpenGLContext.currentContext()!=self.context:raise RuntimeError('Native triangles require owning context')
        f=self.context.functions();p=self.program
        if not p.bind():raise RuntimeError('Native triangle program bind failed')
        def four(name,values):
            values=tuple(v if v<0x80000000 else v-0x100000000 for v in values)
            f.glUniform4i(p.uniformLocation(name),*values)
        a,b,c=packet.xy16;four('u_ab',(*a,*b));four('u_c_offset',(*c,*packet.xyoffset));four('u_clip',packet.scissor)
        for index,color in enumerate(packet.rgba):f.glUniform4f(p.uniformLocation('u_color'+str(index)),*(float(v) for v in color))
        for index,coord in enumerate(packet.coordinates):f.glUniform3f(p.uniformLocation('u_coord'+str(index)),*(float(v) for v in coord))
        z0,z1,z2=packet.z;four('u_z01',(z0&65535,z0>>16,z1&65535,z1>>16))
        four('u_z2_fog01',(z2&65535,z2>>16,*packet.fog[:2]))
        four('u_fog2_flags',(packet.fog[2],int(packet.gouraud),int(packet.fst),int(packet.texture.linear)))
        four('u_fog_color',(*packet.fog_color,0));four('u_axis_u',packet.texture.axes[0]);four('u_axis_v',packet.texture.axes[1])
        four('u_mip',packet.texture.mip_uniform)
        state=packet.fragment;four('u_fragment',(state.test,*state.alpha_words,state.framebuffer_mask))
        four('u_material',(packet.texture_function,int(packet.texture_alpha),int(packet.fog_enabled),state.controls))
        self._texture_handle(packet.texture)
        f.glUniform1i(p.uniformLocation('u_image'),0);self.vao.bind()
        xs=[v[0]-packet.xyoffset[0] for v in packet.xy16];ys=[v[1]-packet.xyoffset[1] for v in packet.xy16]
        l,t,r,b=packet.scissor
        left=max(0,l,(min(xs)+15)//16);right=min(target.width,r+1,(max(xs)+15)//16)
        bottom=max(0,t,(min(ys)+15)//16);top=min(target.height,b+1,(max(ys)+15)//16)
        try:
            if left<right and bottom<top:target.draw(p,lambda:f.glDrawArrays(4,0,3),bounds=(left,bottom,right,top))
        finally:
            self.vao.release();p.release();f.glActiveTexture(0x84C0);self.gl.glBindTexture(0x0DE1,0)

    def _texture_handle(self,texture):
        """Bind/upload one owned native image with a canonical unpack state."""
        f=self.context.functions()
        self._bind_sampler(0,0)
        f.glActiveTexture(0x84C0)
        key=id(texture)
        if key not in self.textures:
            handle=ctypes.c_uint();self.gl.glGenTextures(1,ctypes.byref(handle))
            if not handle.value:raise RuntimeError('Native texture allocation failed')
            self.gl.glBindTexture(0x0DE1,handle.value)
            self.gl.glTexParameteri(0x0DE1,0x2801,0x2600);self.gl.glTexParameteri(0x0DE1,0x2800,0x2600)
            # Host pointer upload must never inherit a pixel-unpack buffer or
            # foreign row/skip layout from another viewport operation.
            f.glBindBuffer(0x88EC,0)
            for name,value in ((0x0CF5,1),(0x0CF2,0),(0x0CF3,0),
                               (0x0CF4,0),(0x806E,0),(0x806D,0),
                               (0x0CF0,0),(0x0CF1,0)):
                f.glPixelStorei(name,value)
            self.gl.glTexParameteri(0x0DE1,0x813D,len(texture.levels)-1)
            for level,image in enumerate(texture.levels):
                raw=ctypes.create_string_buffer(image)
                self.gl.glTexImage2D(0x0DE1,level,0x8058,max(1,texture.width>>level),max(1,texture.height>>level),0,0x1908,0x1401,ctypes.addressof(raw))
            self.textures[key]=(texture,handle)
        self.gl.glBindTexture(0x0DE1,self.textures[key][1].value)
        return self.textures[key][1].value

    def close(self):
        if QOpenGLContext.currentContext()!=self.context:raise RuntimeError('Native triangles require owning context for close')
        for state,handle in self.textures.values():self.gl.glDeleteTextures(1,ctypes.byref(handle))
        self.textures.clear();self.vao.destroy();self.program.release()


def vehicle_packets(projected, shaded, triangles, *, reflection, fog, xyoffset,
                    scissor, texture, fragment, texture_function, texture_alpha,
                    fog_color, fog_enabled, gouraud):
    '''Join source vehicle stages to this native triangle material backend.

    Inputs are already projected/unclipped SDK vertex results and original
    triangle indices. PACKED XYZF2 keeps XY low16 and Z bits4..27; native
    PACKED RGBA keeps each signed FTOI0 result's low byte. Fog is an explicit
    post-GIF byte stream, not guessed from decoded local position W.
    A selected reflection pass uses source generated/authored reflectionUV
    multiplied by projectedQ. A missing singular coordinate refuses the pass.
    Every GS/material selector is required; no pass order or texture is inferred.
    '''
    from srcexplorer.adapter.nativegraphics import ProjectedVehicleVertex,VehicleVertex
    from srcexplorer.adapter.nativegraphics import project_stq_uv16
    from dataclasses import replace
    import math
    # Validate shared material state even when no triangle is submitted.
    prototype=TrianglePacket(((0,0),)*3,xyoffset,scissor,((0,0,0,0),)*3,
        (0,0,0),(0,0,0),((0.,0.,1.),)*3,False,gouraud,texture,fragment,
        texture_function,texture_alpha,fog_color,fog_enabled)
    try:
        projected=tuple(projected);shaded=tuple(shaded);triangles=tuple(tuple(t) for t in triangles)
    except TypeError as exc:raise ValueError('Vehicle pass requires explicit vertex/index streams') from exc
    if type(reflection) is not bool or len(projected)!=len(shaded):
        raise ValueError('Vehicle pass requires an explicit reflection selector and equal vertex counts')
    fog=_integers(fog,len(projected),255,'Vehicle fog')
    corners=[]
    for p,s in zip(projected,shaded):
        if not isinstance(p,ProjectedVehicleVertex) or not isinstance(s,VehicleVertex):
            raise ValueError('Vehicle pass requires SDK projected and shaded vertex results')
        try:
            xyz=tuple(p.xyz_words);rgba=tuple(s.rgba_words)
            stq=tuple(struct.unpack('<f',struct.pack('<f',float(v)))[0] for v in p.stq)
        except (TypeError,ValueError,OverflowError,struct.error) as exc:
            raise ValueError('Vehicle outputs require finite native attribute streams') from exc
        project_stq_uv16(texture.width,texture.height,stq)
        if len(xyz)!=3 or len(rgba)!=4 or any(type(v) is not int or not -2147483648<=v<2147483648 for v in xyz+rgba):
            raise ValueError('Vehicle packed attributes require signed32 native words')
        if reflection:
            if s.reflection_uv is None:raise ValueError('Singular reflection coordinates cannot be sampled')
            try:uv=tuple(float(v) for v in s.reflection_uv)
            except (TypeError,ValueError,OverflowError) as exc:raise ValueError('Vehicle reflection coordinates require finite UV') from exc
            if len(uv)!=2 or not all(math.isfinite(v) for v in uv):
                raise ValueError('Vehicle reflection coordinates require finite UV')
            stq=tuple(v*stq[2] for v in uv)+(stq[2],)
            project_stq_uv16(texture.width,texture.height,stq)
        corners.append(((xyz[0]&65535,xyz[1]&65535),(xyz[2]>>4)&0xffffff,tuple(v&255 for v in rgba),stq))
    packets=[]
    for tri in triangles:
        tri=_integers(tri,3,len(corners)-1,'Vehicle triangle')
        selected=tuple(corners[i] for i in tri)
        packets.append(replace(prototype,xy16=tuple(v[0] for v in selected),
            rgba=tuple(v[2] for v in selected),z=tuple(v[1] for v in selected),
            fog=tuple(fog[i] for i in tri),coordinates=tuple(v[3] for v in selected)))
    return tuple(packets)
