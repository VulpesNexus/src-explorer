"""EXPLORE surface. Explicit finite unskinned vehicle source-to-packet GPU
stage.

No source discovery, clipping, mip selection, skinning or automatic native mode.
Input snapshots own their data. Outputs belong to one context and input epoch;
failed dispatches and uniform changes invalidate every earlier output.
"""
import ctypes
import math
from array import array
from dataclasses import dataclass
from PySide6.QtGui import QOpenGLContext
from PySide6.QtOpenGL import QOpenGLBuffer, QOpenGLShader, QOpenGLShaderProgram
from srcexplorer.adapter.nativegraphics import finite_binary32
from srcexplorer.adapter.nativegraphics import ObjectVehicleUniforms, MaterialUniforms
from .gsinterlock import _context, _proc

MAX_TRIANGLES=65536
MAX_MESHES=256
MAX_STORAGE_BYTES=64*1024*1024


def _vector(values, count, label, *, binary32=False):
    try:
        values=tuple(values)
        if len(values)!=count or any(type(v) not in (int,float) for v in values):
            raise ValueError(label+' requires finite numeric components')
        result=tuple(finite_binary32(float(v)) if binary32 else float(v) for v in values)
    except (TypeError, ValueError, OverflowError) as error:
        raise ValueError(label+' requires finite numeric components') from error
    if not all(math.isfinite(v) for v in result):
        raise ValueError(label+' requires finite numeric components')
    if binary32 and any(0<abs(v)<2**-126 for v in result):
        raise ValueError(label+' requires normal binary32 components or zero')
    return result


def _ints(values,count,low,high,label):
    try: result=tuple(values)
    except TypeError as error: raise ValueError(label+' requires integers') from error
    if len(result)!=count or any(type(v) is not int or not low<=v<=high for v in result):
        raise ValueError(label+' requires bounded integers')
    return result


@dataclass(frozen=True)
class SourceGeometry:
    positions: tuple
    normals: tuple
    uvs: tuple
    triangles: tuple
    texture_size: tuple
    fog: tuple=()
    secondary_uvs: tuple=()

    def __post_init__(self):
        try:
            positions=tuple(_vector(v,3,'Position',binary32=True) for v in self.positions)
            normals=tuple(_vector(v,3,'Normal',binary32=True) for v in self.normals)
            uvs=tuple(_vector(v,2,'UV',binary32=True) for v in self.uvs)
            secondary=tuple(_vector(v,2,'Secondary UV',binary32=True) for v in self.secondary_uvs)
            count=len(positions)
            if not 1<=count<=3*MAX_TRIANGLES or len(normals)!=count or len(uvs)!=count:
                raise ValueError('Source geometry requires aligned bounded vertex arrays')
            if secondary and len(secondary)!=count:
                raise ValueError('Secondary UV array must align with vertices')
            triangles=tuple(_ints(t,3,0,count-1,'Triangle') for t in self.triangles)
            if not 1<=len(triangles)<=MAX_TRIANGLES:
                raise ValueError('Source geometry requires1..65536 triangles')
            fog=_ints(self.fog,count,0,255,'Fog') if self.fog else (0,)*count
            dimensions=_ints(self.texture_size,2,1,1024,'Texture dimensions')
            if any(v&(v-1) for v in dimensions):
                raise ValueError('Source texture dimensions require powers of two')
        except TypeError as error:
            raise ValueError('Source geometry requires explicit sequences') from error
        for name,value in (('positions',positions),('normals',normals),('uvs',uvs),
                           ('triangles',triangles),('texture_size',dimensions),
                           ('fog',fog),('secondary_uvs',secondary)):
            object.__setattr__(self,name,value)


@dataclass(frozen=True)
class SourceUniforms:
    object: ObjectVehicleUniforms
    material: MaterialUniforms
    projection_columns: tuple

    def __post_init__(self):
        obj=self.object;material=self.material
        if not isinstance(obj,ObjectVehicleUniforms) or not isinstance(material,MaterialUniforms):
            raise ValueError('Source uniforms require typed object and material values')
        try:
            matrix=tuple(_vector(v,4,'Coefficient matrix') for v in obj.coefficient_matrix)
            reflection=tuple(_vector(v,3,'Reflection columns') for v in obj.reflection_columns)
            columns=tuple(_vector(v,4,'Projection columns',binary32=True) for v in self.projection_columns)
        except TypeError as error:
            raise ValueError('Source uniforms require explicit matrix rows and columns') from error
        if len(matrix)!=4 or len(reflection)!=3 or len(columns)!=4:
            raise ValueError('Source matrix dimensions are invalid')
        detached=ObjectVehicleUniforms(matrix,reflection,_vector(obj.object_eye,3,'Object eye'),
                                      _vector(obj.lighting_eye_direction,3,'Lighting eye'))
        rgba=_ints(material.reflection_rgba,4,-2147483648,2147483647,'Reflection color')
        packet=_ints(material.alpha1_packet,4,0,0xffffffff,'ALPHA1 packet')
        if type(material.native_flags) is not int or not 0<=material.native_flags<=3:
            raise ValueError('Source material flags require0..3')
        if type(material.alpha2) is not int or not 0<=material.alpha2<=0xffffffffffffffff:
            raise ValueError('Source ALPHA2 requires uint64')
        detached_material=MaterialUniforms(_vector(material.color0,4,'Color0'),
            _vector(material.color1,4,'Color1'),rgba,packet,material.native_flags,material.alpha2)
        object.__setattr__(self,'object',detached)
        object.__setattr__(self,'material',detached_material)
        object.__setattr__(self,'projection_columns',columns)

    def prefix(self,bias,dimensions):
        obj=self.object;material=self.material
        return tuple(v for row in obj.coefficient_matrix for v in row)+tuple(
            v for column in obj.reflection_columns for v in column)+obj.object_eye+obj.lighting_eye_direction+material.color0+material.color1+material.reflection_rgba+tuple(
            v for column in self.projection_columns for v in column)+bias+dimensions


@dataclass(frozen=True)
class SourceOutput:
    _owner: object
    _epoch: int
    reflection: bool
    _serial: int

    def __post_init__(self):
        if (not isinstance(self._owner,VehicleSource) or type(self.reflection) is not bool
                or type(self._epoch) is not int or self._epoch<0
                or type(self._serial) is not int or self._serial<0):
            raise ValueError('Source output requires an owned typed handle')

    def _validated(self):
        owner=self._owner;owner._functions()
        if (self._epoch!=owner._epoch or self._serial!=owner._serial[int(self.reflection)]
                or not owner._valid[int(self.reflection)]):
            raise RuntimeError('Source output is stale or failed')
        return owner

    def words(self):
        return self._validated()._words(self.reflection)


COMPUTE=r'''
#version 430 core
#extension GL_ARB_gpu_shader_fp64 : require
layout(local_size_x=96) in;
layout(std430,binding=0) writeonly buffer Integers {ivec4 oi[];};
layout(std430,binding=1) writeonly buffer Floats {vec4 of[];};
layout(std430,binding=2) readonly buffer Inputs {double src[];};
layout(std430,binding=3) buffer Errors {uint errors;};
uniform int u_count,u_reflection,u_authored,u_gouraud,u_geometry_base;
uniform ivec2 u_size,u_offset,u_texture_size;
uniform ivec4 u_scissor;
// Prefix: matrix16,reflection9,eye3,lightingEye3,color0/1=8,
// reflectionRGBA4,projection16,bias3 =>62 doubles.
// Each corner: localP3,localN3,primaryUV2,secondaryUV2,fog1 =>11.
double at(int base,int i){return src[base+i];}
dvec3 v3(int base){return dvec3(src[base],src[base+1],src[base+2]);}
float rtz(double value){
 float nearest=float(value);
 if(abs(double(nearest))>abs(value))nearest=uintBitsToFloat(floatBitsToUint(nearest)-1u);
 return nearest;
}
bool finite(double x){return !isnan(x)&&!isinf(x);}
// Compensated finite sum matches the shared Python3.14 reference at exact
// cancellation boundaries; never add an epsilon before native FTOI conversion.
dvec2 add_sum(dvec2 total,double x){
 precise double t=total.x+x;
 precise double error=abs(total.x)>=abs(x) ? (total.x-t)+x : (x-t)+total.x;
 precise double low=total.y+error;
 return dvec2(t,low);
}
bool corner(int base,int uniform_base,out ivec3 xyz,out vec4 color,out vec3 coord,out int fog){
 dvec3 p=v3(base),n=v3(base+3);dvec4 h=dvec4(n,1.0);
 precise double value=0.0;
 value=value+(h[0]*src[uniform_base+0])*h[0];
 value=value+(h[0]*src[uniform_base+1])*h[1];
 value=value+(h[0]*src[uniform_base+2])*h[2];
 value=value+(h[0]*src[uniform_base+3])*h[3];
 value=value+(h[1]*src[uniform_base+4])*h[0];
 value=value+(h[1]*src[uniform_base+5])*h[1];
 value=value+(h[1]*src[uniform_base+6])*h[2];
 value=value+(h[1]*src[uniform_base+7])*h[3];
 value=value+(h[2]*src[uniform_base+8])*h[0];
 value=value+(h[2]*src[uniform_base+9])*h[1];
 value=value+(h[2]*src[uniform_base+10])*h[2];
 value=value+(h[2]*src[uniform_base+11])*h[3];
 value=value+(h[3]*src[uniform_base+12])*h[0];
 value=value+(h[3]*src[uniform_base+13])*h[1];
 value=value+(h[3]*src[uniform_base+14])*h[2];
 value=value+(h[3]*src[uniform_base+15])*h[3];
 dvec2 angle_sum=dvec2(0.0);
 {precise double term=n[0]*src[uniform_base+28];angle_sum=add_sum(angle_sum,term);}
 {precise double term=n[1]*src[uniform_base+29];angle_sum=add_sum(angle_sum,term);}
 {precise double term=n[2]*src[uniform_base+30];angle_sum=add_sum(angle_sum,term);}
 precise double angle=angle_sum.x+angle_sum.y;
 angle=abs(angle);precise double angular=2.0*angle-angle*angle;
 precise double c[4];
 c[0]=src[uniform_base+31]+(src[uniform_base+35]-src[uniform_base+31])*value;
 c[1]=src[uniform_base+32]+(src[uniform_base+36]-src[uniform_base+32])*value;
 c[2]=src[uniform_base+33]+(src[uniform_base+37]-src[uniform_base+33])*value;
 c[3]=max(0.0,src[uniform_base+38])-(src[uniform_base+38]-src[uniform_base+34])*angular;
 if(u_reflection!=0){c[0]=src[uniform_base+39];c[1]=src[uniform_base+40];c[2]=src[uniform_base+41];c[3]=src[uniform_base+42];}
 if(!finite(c[0])||c[0]<-2147483648.0||c[0]>=2147483648.0)return false;
 if(!finite(c[1])||c[1]<-2147483648.0||c[1]>=2147483648.0)return false;
 if(!finite(c[2])||c[2]<-2147483648.0||c[2]>=2147483648.0)return false;
 if(!finite(c[3])||c[3]<-2147483648.0||c[3]>=2147483648.0)return false;
 color=vec4(ivec4(trunc(dvec4(c[0],c[1],c[2],c[3])))&ivec4(255));
 double clip[4];
 {precise double acc=src[uniform_base+55];acc=double(rtz(acc+src[uniform_base+43]*p[0]));acc=double(rtz(acc+src[uniform_base+47]*p[1]));acc=double(rtz(acc+src[uniform_base+51]*p[2]));clip[0]=acc;}
 {precise double acc=src[uniform_base+56];acc=double(rtz(acc+src[uniform_base+44]*p[0]));acc=double(rtz(acc+src[uniform_base+48]*p[1]));acc=double(rtz(acc+src[uniform_base+52]*p[2]));clip[1]=acc;}
 {precise double acc=src[uniform_base+57];acc=double(rtz(acc+src[uniform_base+53]*p[2]));clip[2]=acc;}
 {precise double acc=src[uniform_base+58];acc=double(rtz(acc+src[uniform_base+46]*p[0]));acc=double(rtz(acc+src[uniform_base+50]*p[1]));acc=double(rtz(acc+src[uniform_base+54]*p[2]));clip[3]=acc;}
 if(!finite(clip[3])||clip[3]<=0.0)return false;
 double q=double(rtz(1.0/clip[3]));
 {double x=double(rtz(double(rtz(src[uniform_base+59]+clip[0]*q))*16.0));if(!finite(x)||x<-2147483648.0||x>=2147483648.0)return false;xyz[0]=int(x);}
 {double x=double(rtz(double(rtz(src[uniform_base+60]+clip[1]*q))*16.0));if(!finite(x)||x<-2147483648.0||x>=2147483648.0)return false;xyz[1]=int(x);}
 {double x=double(rtz(double(rtz(src[uniform_base+61]+clip[2]*q))*16.0));if(!finite(x)||x<-2147483648.0||x>=2147483648.0)return false;xyz[2]=int(x);}
 coord=vec3(rtz(src[base+6]*q),rtz(src[base+7]*q),float(q));
 if(u_reflection!=0){
  dvec2 uv;
  if(u_authored!=0)uv=dvec2(src[base+8],src[base+9]);
  else{
   dvec3 vector=p-v3(uniform_base+25);precise double dotn=0.0;
   dotn=dotn+vector[0]*n[0];
   dotn=dotn+vector[1]*n[1];
   dotn=dotn+vector[2]*n[2];
   dvec3 reflected=vector-2.0*dotn*n;double transformed[3];
   {precise double acc=0.0;acc=acc+src[uniform_base+16]*reflected[0];acc=acc+src[uniform_base+19]*reflected[1];acc=acc+src[uniform_base+22]*reflected[2];transformed[0]=acc;}
   {precise double acc=0.0;acc=acc+src[uniform_base+17]*reflected[0];acc=acc+src[uniform_base+20]*reflected[1];acc=acc+src[uniform_base+23]*reflected[2];transformed[1]=acc;}
   {precise double acc=0.0;acc=acc+src[uniform_base+18]*reflected[0];acc=acc+src[uniform_base+21]*reflected[1];acc=acc+src[uniform_base+24]*reflected[2];transformed[2]=acc;}
   transformed[2]+=sqrt(dot(vector,vector));
   dvec3 mapped=dvec3(transformed[0],transformed[1],transformed[2]);
   double denominator=sqrt(dot(mapped,mapped));
   if(!finite(denominator)||denominator<=0.0)return false;
   uv=dvec2(0.5)+0.5*mapped.xy/denominator;
  }
  coord=vec3(vec2(uv*q),float(q));
 }
 if(any(isnan(coord))||any(isinf(coord))||coord.z<=0.0)return false;
 dvec2 dimensions=u_reflection!=0 ? dvec2(u_texture_size) : dvec2(src[uniform_base+62],src[uniform_base+63]);
 dvec2 tex=dvec2(coord.xy)*dimensions/double(coord.z);
 if(any(lessThan(tex,dvec2(-16384.0)))||any(greaterThanEqual(tex,dvec2(16384.0))))return false;
 fog=int(src[base+10]);return true;
}
shared ivec3 sx[96];shared vec4 sc[96];shared vec3 st[96];shared int sf[96];shared uint sv[96];
void main(){
 int local=int(gl_LocalInvocationID.x),t=int(gl_WorkGroupID.x)*32+local/3,corner_index=local%3;
 ivec3 xyz;vec4 color;vec3 coord;int fog;
 bool valid=false;
 if(t<u_count){int uniform_base=int(src[u_geometry_base+t*34+33])*64;valid=corner(u_geometry_base+t*34+corner_index*11,uniform_base,xyz,color,coord,fog);}
 sx[local]=xyz;sc[local]=color;st[local]=coord;sf[local]=fog;sv[local]=valid?1u:0u;
 barrier();
 if(corner_index!=0||t>=u_count)return;
 if(sv[local]*sv[local+1]*sv[local+2]==0u){atomicAdd(errors,1u);return;}
 ivec2 a=sx[local].xy&ivec2(65535),b=sx[local+1].xy&ivec2(65535),c=sx[local+2].xy&ivec2(65535);
 uint z0=uint(sx[local].z>>4)&0xffffffu,z1=uint(sx[local+1].z>>4)&0xffffffu,z2=uint(sx[local+2].z>>4)&0xffffffu;
 ivec2 lo=min(a,min(b,c))-u_offset,hi=max(a,max(b,c))-u_offset;
 ivec2 low=ivec2(ceil(dvec2(lo)/16.0)),high=ivec2(ceil(dvec2(hi)/16.0));
 ivec4 bounds=ivec4(max(max(ivec2(0),u_scissor.xy),low),min(min(u_size,u_scissor.zw+1),high));
 int i=t*7,j=t*6;
 oi[i]=ivec4(a,b);oi[i+1]=ivec4(c,u_offset);oi[i+2]=u_scissor;
 oi[i+3]=ivec4(int(z0&65535u),int(z0>>16),int(z1&65535u),int(z1>>16));
 oi[i+4]=ivec4(int(z2&65535u),int(z2>>16),sf[local],sf[local+1]);
 oi[i+5]=ivec4(sf[local+2],u_gouraud,0,1);oi[i+6]=bounds;
 of[j+0]=sc[local+0];of[j+3]=vec4(st[local+0],0.0);
 of[j+1]=sc[local+1];of[j+4]=vec4(st[local+1],0.0);
 of[j+2]=sc[local+2];of[j+5]=vec4(st[local+2],0.0);
}

'''

class VehicleSource:
    """Owned explicit source bundle; generation completes before output is exposed.

    Output packets use STQ and linear level-zero sampling. Every mesh shares the
    explicit framebuffer size, GS offset, scissor, bias and reflection dimensions.
    Per-mesh base texture dimensions and source vertex fog remain distinct.
    """
    def __init__(self, *, size, xyoffset, scissor, bias, reflection_size,
                 authored_reflection=False):
        self.size=_ints(size,2,1,2048,'Target dimensions')
        self.xyoffset=_ints(xyoffset,2,0,65535,'XY offset')
        self.scissor=_ints(scissor,4,0,2047,'Scissor')
        if self.scissor[0]>self.scissor[2] or self.scissor[1]>self.scissor[3]:
            raise ValueError('Source scissor bounds are reversed')
        self.bias=_vector(bias,3,'Projection bias',binary32=True)
        self.reflection_size=_ints(reflection_size,2,1,1024,'Reflection dimensions')
        if any(v&(v-1) for v in self.reflection_size):
            raise ValueError('Reflection dimensions require powers of two')
        if type(authored_reflection) is not bool:
            raise ValueError('Authored reflection requires an explicit boolean')
        self.authored_reflection=authored_reflection
        self.context=_context();self.program=None;self.buffers=[];self._closed=False
        self._epoch=0;self._serial=[0,0];self._valid=[False,False];self._geometry=();self.ranges=()
        self.count=0;self._sizes=();self._uniforms=()
        try:
            self.bind_base=_proc(self.context,b'glBindBufferBase',None,ctypes.c_uint,ctypes.c_uint,ctypes.c_uint)
            self.dispatch=_proc(self.context,b'glDispatchCompute',None,ctypes.c_uint,ctypes.c_uint,ctypes.c_uint)
            self.barrier=_proc(self.context,b'glMemoryBarrier',None,ctypes.c_uint)
            self.read=_proc(self.context,b'glGetBufferSubData',None,ctypes.c_uint,ctypes.c_ssize_t,ctypes.c_ssize_t,ctypes.c_void_p)
            get_int=_proc(self.context,b'glGetIntegerv',None,ctypes.c_uint,ctypes.c_void_p)
            maximum=ctypes.c_int();get_int(0x8C2B,ctypes.byref(maximum))
            self._limit=min(MAX_TRIANGLES,maximum.value//7)
            if self._limit<1:raise RuntimeError('Source packet texture buffer capacity is too small')
            self.program=QOpenGLShaderProgram()
            if not self.program.addShaderFromSourceCode(QOpenGLShader.ShaderTypeBit.Compute,COMPUTE):
                raise RuntimeError(self.program.log())
            if not self.program.link():raise RuntimeError(self.program.log())
            for _ in range(6):
                buffer=QOpenGLBuffer(QOpenGLBuffer.Type.VertexBuffer)
                if not buffer.create():raise RuntimeError('Source compute buffer creation failed')
                self.buffers.append(buffer)
            self._check('Source constructor')
        except BaseException as error:
            try:self.close()
            except BaseException as cleanup_error:error.add_note('Source constructor cleanup: '+repr(cleanup_error))
            raise

    def _functions(self):
        if QOpenGLContext.currentContext()!=self.context:
            raise RuntimeError('Source compute requires its current owning context')
        if self._closed:raise RuntimeError('Source compute is closed')
        return self.context.functions()

    def _invalidate(self):
        self._epoch+=1;self._valid=[False,False]

    def _check(self,label):
        error=self.context.functions().glGetError()
        if error:raise RuntimeError(label+' GL error '+hex(error))

    @staticmethod
    def _bind(buffer):
        if not buffer.bind():raise RuntimeError('Source buffer bind failed')

    def _allocate(self,index,size,data=None):
        buffer=self.buffers[index];self._bind(buffer)
        if data is None:buffer.allocate(size)
        else:buffer.allocate(data,size)
        if buffer.size()!=size:raise RuntimeError('Source storage allocation failed')
        self._check('Source allocation')

    def prepare(self,geometry,uniforms):
        self._functions();self._invalidate()
        try:
            try:geometry=tuple(geometry);uniforms=tuple(uniforms)
            except TypeError as error:raise ValueError('Source bundle requires explicit sequences') from error
            if not 1<=len(geometry)<=MAX_MESHES or len(geometry)!=len(uniforms):
                raise ValueError('Source bundle requires1..256 aligned meshes/uniforms')
            if any(not isinstance(g,SourceGeometry) for g in geometry) or any(
                    not isinstance(u,SourceUniforms) for u in uniforms):
                raise ValueError('Source bundle requires typed snapshots')
            count=sum(len(g.triangles) for g in geometry)
            if count>self._limit:raise ValueError('Source bundle exceeds GPU packet capacity')
            if self.authored_reflection and any(not g.secondary_uvs for g in geometry):
                raise ValueError('Authored reflection requires secondary UVs for every mesh')
            input_size=(len(geometry)*64+count*34)*8
            sizes=(count*7*16,count*6*16,input_size,4,count*7*16,count*6*16)
            if sum(sizes)>MAX_STORAGE_BYTES:raise ValueError('Source bundle exceeds storage budget')
            values=array('d');ranges=[];start=0
            for g,u in zip(geometry,uniforms):
                values.extend(u.prefix(self.bias,g.texture_size))
                ranges.append((start,len(g.triangles)));start+=len(g.triangles)
            geometry_base=len(values)
            for index,g in enumerate(geometry):
                for triangle in g.triangles:
                    for vertex in triangle:
                        secondary=g.secondary_uvs[vertex] if g.secondary_uvs else (0.,0.)
                        values.extend((*g.positions[vertex],*g.normals[vertex],*g.uvs[vertex],*secondary,g.fog[vertex]))
                    values.append(index)
            if values.itemsize!=8 or len(values)*8!=input_size:
                raise RuntimeError('Source storage layout mismatch')
            self.barrier(0x2208)
            for index,size in enumerate(sizes):
                self._allocate(index,size,values.tobytes() if index==2 else None)
            self._geometry=geometry;self._uniforms=uniforms;self.ranges=tuple(ranges)
            self._geometry_base=geometry_base;self.count=count;self._sizes=sizes
        except BaseException:
            self._geometry=();self._uniforms=();self.ranges=();self.count=0;self._sizes=()
            raise

    def update_uniforms(self,uniforms):
        self._functions();self._invalidate()
        if not self._geometry:raise RuntimeError('Source uniforms require prepared geometry')
        try:
            try:uniforms=tuple(uniforms)
            except TypeError as error:raise ValueError('Source uniforms require explicit sequence') from error
            if len(uniforms)!=len(self._geometry) or any(not isinstance(u,SourceUniforms) for u in uniforms):
                raise ValueError('Source uniform update requires aligned typed snapshots')
            values=array('d')
            for g,u in zip(self._geometry,uniforms):values.extend(u.prefix(self.bias,g.texture_size))
            self.barrier(0x2208);buffer=self.buffers[2];self._bind(buffer)
            raw=values.tobytes();buffer.write(0,raw,len(raw));self._check('Source uniform update')
            self._uniforms=uniforms
        except BaseException:
            # GPU writes are not transactional. Never generate from an uncertain
            # prefix; successful prepare is the sole recovery boundary.
            self._geometry=();self._uniforms=();self.ranges=();self.count=0;self._sizes=()
            raise

    def generate(self,*,reflection):
        f=self._functions();self._invalidate_generation(reflection)
        if not self._geometry:raise RuntimeError('Source generation requires prepared geometry')
        p=self.program;indices=(4,5) if reflection else (0,1)
        try:
            self.barrier(0x2208)
            for binding,index in enumerate((*indices,2,3)):
                self.bind_base(0x90D2,binding,self.buffers[index].bufferId())
            buffer=self.buffers[3];self._bind(buffer);buffer.write(0,bytes(4),4)
            if not p.bind():raise RuntimeError('Source program bind failed')
            try:
                for name,value in (('u_count',self.count),('u_reflection',int(reflection)),
                    ('u_authored',int(self.authored_reflection)),('u_gouraud',int(not reflection)),
                    ('u_geometry_base',self._geometry_base)):
                    f.glUniform1i(p.uniformLocation(name),value)
                for name,values in (('u_size',self.size),('u_offset',self.xyoffset),('u_texture_size',self.reflection_size)):
                    f.glUniform2i(p.uniformLocation(name),*values)
                f.glUniform4i(p.uniformLocation('u_scissor'),*self.scissor)
                self.dispatch((self.count+31)//32,1,1);self.barrier(0x2208)
            finally:p.release()
            self._bind(buffer);errors=(ctypes.c_uint*1)()
            self.read(0x8892,0,4,ctypes.addressof(errors));self._check('Source dispatch')
            if errors[0]:raise ValueError('Source compute refused '+str(errors[0])+' triangles')
            self._valid[int(reflection)]=True
            return SourceOutput(self,self._epoch,reflection,self._serial[int(reflection)])
        except BaseException:
            self._invalidate();raise

    def _invalidate_generation(self,reflection):
        if type(reflection) is not bool:raise ValueError('Source reflection selector requires boolean')
        # A repeated pass overwrites its buffers; invalidate handles of that pass
        # with a per-pass serial while retaining the other pass for interleaving.
        self._valid[int(reflection)]=False
        self._serial[int(reflection)]+=1

    def _words(self,reflection):
        self._functions();self.barrier(0x2208);out=[]
        for index in ((4,5) if reflection else (0,1)):
            buffer=self.buffers[index];self._bind(buffer);size=self._sizes[index]
            if buffer.size()!=size:raise RuntimeError('Source readback allocation changed')
            raw=(ctypes.c_ubyte*size)();self.read(0x8892,0,size,ctypes.addressof(raw));out.append(bytes(raw))
        self._check('Source readback');return out

    def close(self):
        if QOpenGLContext.currentContext()!=self.context:
            raise RuntimeError('Source close requires its current owning context')
        if self._closed and not self.buffers and self.program is None:return
        self._invalidate();self._closed=True
        errors=[];retained=[]
        for buffer in self.buffers:
            try:buffer.destroy()
            except BaseException as error:errors.append(error);retained.append(buffer)
        self.buffers=retained;self._geometry=();self._uniforms=();self.ranges=();self.count=0
        if self.program is not None:
            try:self.program.removeAllShaders();self.program=None
            except BaseException as error:errors.append(error)
        if errors:
            failure=RuntimeError('Source cleanup failed: '+'; '.join(repr(error) for error in errors))
            raise failure from errors[0]
