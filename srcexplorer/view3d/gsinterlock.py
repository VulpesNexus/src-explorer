'''EXPLORE surface. Batched explicit native triangles with ordered per-pixel
integer storage.

Requires GL4.3, fp64 and ARB_fragment_shader_interlock. Uses the same
finite triangle/sampler/fragment functions as the serial packet backend.
No source providers, native stage selection or viewport integration.
A failed submission invalidates the target until clear; no rollback is promised.
'''
from array import array
import ctypes
from PySide6.QtGui import QOpenGLContext
from PySide6.QtOpenGL import QOpenGLBuffer,QOpenGLFramebufferObject,QOpenGLFramebufferObjectFormat
from .gstriangle import TriangleProgram,TrianglePacket,TRIANGLE_FRAGMENT,_integers
from .gsbuffer import DESTINATION_FUNCTIONS,native_write_baseline,native_clip_control

BATCH_VERTEX=r'''
#version 430 core
uniform isamplerBuffer u_packet_i;
uniform samplerBuffer u_packet_f;
uniform ivec2 u_size;
uniform int u_first;
flat out ivec4 u_ab,u_c_offset,u_clip,u_z01,u_z2_fog01,u_fog2_flags;
flat out vec4 u_color0,u_color1,u_color2;
flat out vec3 u_coord0,u_coord1,u_coord2;
void main(){
 int i=(gl_InstanceID+u_first)*7;int j=(gl_InstanceID+u_first)*6;
 u_ab=texelFetch(u_packet_i,i);u_c_offset=texelFetch(u_packet_i,i+1);
 u_clip=texelFetch(u_packet_i,i+2);u_z01=texelFetch(u_packet_i,i+3);
 u_z2_fog01=texelFetch(u_packet_i,i+4);u_fog2_flags=texelFetch(u_packet_i,i+5);
 ivec4 bounds=texelFetch(u_packet_i,i+6);
 u_color0=texelFetch(u_packet_f,j);u_color1=texelFetch(u_packet_f,j+1);u_color2=texelFetch(u_packet_f,j+2);
 u_coord0=texelFetch(u_packet_f,j+3).xyz;u_coord1=texelFetch(u_packet_f,j+4).xyz;u_coord2=texelFetch(u_packet_f,j+5).xyz;
 if(bounds.x>=bounds.z || bounds.y>=bounds.w){gl_Position=vec4(2,2,0,1);return;}
 const ivec2 corner[6]=ivec2[6](ivec2(0,0),ivec2(1,0),ivec2(0,1),ivec2(0,1),ivec2(1,0),ivec2(1,1));
 vec2 p=mix(vec2(bounds.xy),vec2(bounds.zw),vec2(corner[gl_VertexID]));
 gl_Position=vec4(p*2.0/vec2(u_size)-1.0,0,1);
}
'''

def _replace(source,old,new):
 if source.count(old)!=1:raise RuntimeError('Native triangle shader composition contract changed')
 return source.replace(old,new)

def _fragment():
 source=_replace(TRIANGLE_FRAGMENT,'#version 330 core','#version 430 core\n#extension GL_ARB_fragment_shader_interlock : require')
 source=_replace(source,DESTINATION_FUNCTIONS,'''
layout(pixel_interlock_ordered) in;
layout(rgba32ui,binding=0) coherent uniform uimage2D u_color_image;
layout(r32ui,binding=1) coherent uniform uimage2D u_depth_image;
''')
 for old,new in (('uniform ivec4 u_ab,u_c_offset,u_clip;','flat in ivec4 u_ab,u_c_offset,u_clip;'),
   ('uniform vec4 u_color0,u_color1,u_color2;','flat in vec4 u_color0,u_color1,u_color2;'),
   ('uniform vec3 u_coord0,u_coord1,u_coord2;','flat in vec3 u_coord0,u_coord1,u_coord2;'),
   ('uniform ivec4 u_z01,u_z2_fog01,u_fog2_flags;','flat in ivec4 u_z01,u_z2_fog01,u_fog2_flags;'),
   ('out vec4 frag;',''),('ivec2 point=gs_destination_point();','ivec2 point=ivec2(gl_FragCoord.xy);'),
   ('GSResult result=gs_fragment(color,gs_previous_color(),z,gs_previous_depth(),','beginInvocationInterlockARB();\n    GSResult result=gs_fragment(color,imageLoad(u_color_image,point),z,imageLoad(u_depth_image,point).r,'),
   ('frag=gs_store_result(result);','imageStore(u_color_image,point,result.rgba);\n    imageStore(u_depth_image,point,uvec4(result.depth,0,0,0));\n    endInvocationInterlockARB();')):
  source=_replace(source,old,new)
 return source

BATCH_FRAGMENT=_fragment()

def _proc(context,name,restype,*arguments):
 pointer=context.getProcAddress(name)
 if not pointer:raise RuntimeError('Native batch requires '+name.decode('ascii'))
 return ctypes.WINFUNCTYPE(restype,*arguments)(int(pointer))

def _context():
 context=QOpenGLContext.currentContext()
 if context is None:raise RuntimeError('Native batch requires current owning GL context')
 if (context.format().majorVersion(),context.format().minorVersion())<(4,3):
  raise RuntimeError('Native batch requires GL4.3')
 if not context.hasExtension(b'GL_ARB_fragment_shader_interlock'):
  raise RuntimeError('Native batch requires ordered fragment interlocks')
 return context

class _IntegerImage:
 def __init__(self,context,width,height,format,external):
  self.context=context;self._texture=ctypes.c_uint();self._fbo=ctypes.c_uint()
  self.gl=ctypes.WinDLL('opengl32')
  self.gl.glGenTextures.argtypes=[ctypes.c_int,ctypes.c_void_p]
  self.gl.glDeleteTextures.argtypes=[ctypes.c_int,ctypes.c_void_p]
  self.gl.glBindTexture.argtypes=[ctypes.c_uint,ctypes.c_uint]
  self.gl.glTexParameteri.argtypes=[ctypes.c_uint,ctypes.c_uint,ctypes.c_int]
  self.gl.glTexImage2D.argtypes=[ctypes.c_uint,ctypes.c_int,ctypes.c_int,ctypes.c_int,ctypes.c_int,ctypes.c_int,ctypes.c_uint,ctypes.c_uint,ctypes.c_void_p]
  self._gen=_proc(context,b'glGenFramebuffers',None,ctypes.c_int,ctypes.c_void_p)
  self._delete=_proc(context,b'glDeleteFramebuffers',None,ctypes.c_int,ctypes.c_void_p)
  attach=_proc(context,b'glFramebufferTexture2D',None,ctypes.c_uint,ctypes.c_uint,ctypes.c_uint,ctypes.c_uint,ctypes.c_int)
  check=_proc(context,b'glCheckFramebufferStatus',ctypes.c_uint,ctypes.c_uint)
  try:
   self.gl.glGenTextures(1,ctypes.byref(self._texture))
   if not self._texture.value:raise RuntimeError('Native integer image allocation failed')
   self.gl.glBindTexture(0x0DE1,self._texture.value);f=context.functions();f.glBindBuffer(0x88EC,0)
   self.gl.glTexParameteri(0x0DE1,0x2801,0x2600);self.gl.glTexParameteri(0x0DE1,0x2800,0x2600)
   self.gl.glTexImage2D(0x0DE1,0,format,width,height,0,external,0x1405,None)
   self._gen(1,ctypes.byref(self._fbo))
   if not self._fbo.value:raise RuntimeError('Native integer framebuffer allocation failed')
   f.glBindFramebuffer(0x8D40,self._fbo.value);attach(0x8D40,0x8CE0,0x0DE1,self._texture.value,0)
   if check(0x8D40)!=0x8CD5:raise RuntimeError('Native integer framebuffer is incomplete')
   error=f.glGetError()
   if error:raise RuntimeError('Native integer allocation GL error '+hex(error))
  except BaseException:self.close();raise

 def texture(self):return self._texture.value
 def handle(self):return self._fbo.value
 def close(self):
  if self._fbo.value:self._delete(1,ctypes.byref(self._fbo));self._fbo.value=0
  if self._texture.value:self.gl.glDeleteTextures(1,ctypes.byref(self._texture));self._texture.value=0

class InterlockedTarget:
 def __init__(self,width,height):
  if any(type(v) is not int or not 1<=v<=2048 for v in (width,height)):
   raise ValueError('Native batch target dimensions require1..2048 integers')
  self.context=_context();self.width=width;self.height=height;self._initialized=False
  self._polygon=_proc(self.context,b'glPolygonMode',None,ctypes.c_uint,ctypes.c_uint)
  self._clip_control=native_clip_control(self.context)
  self._clear=_proc(self.context,b'glClearBufferuiv',None,ctypes.c_uint,ctypes.c_int,ctypes.c_void_p)
  self._barrier=_proc(self.context,b'glMemoryBarrier',None,ctypes.c_uint)
  self._images=_proc(self.context,b'glBindImageTexture',None,ctypes.c_uint,ctypes.c_uint,ctypes.c_int,ctypes.c_ubyte,ctypes.c_int,ctypes.c_uint,ctypes.c_uint)
  self.color=self.depth=self.raster=None
  try:
   def fbo(format):
    fmt=QOpenGLFramebufferObjectFormat();fmt.setSamples(0);fmt.setInternalTextureFormat(format)
    result=QOpenGLFramebufferObject(width,height,fmt)
    if not result.isValid():raise RuntimeError('Native batch integer target allocation failed')
    return result
   self.color=_IntegerImage(self.context,width,height,0x8D70,0x8D99)
   self.depth=_IntegerImage(self.context,width,height,0x8236,0x8D94)
   self.raster=fbo(0x8058)
  except BaseException:self.close();raise

 def _functions(self):
  if QOpenGLContext.currentContext()!=self.context:raise RuntimeError('Native target requires owning context')
  if self.color is None:raise RuntimeError('Native batch target is closed')
  return self.context.functions()

 def clear(self,rgba,depth):
  rgba=_integers(rgba,4,255,'Native clear RGBA')
  if type(depth) is not int or not 0<=depth<=0xffffffff:raise ValueError('Native clear depth requires uint32')
  f=self._functions();self._initialized=False;self._barrier(0x420);native_write_baseline(f,self._polygon,self._clip_control);f.glDisable(0x0C11)
  for target,value in ((self.color,rgba),(self.depth,(depth,0,0,0))):
   f.glBindFramebuffer(0x8D40,target.handle());raw=(ctypes.c_uint*4)(*value)
   self._clear(0x1800,0,ctypes.addressof(raw))
  self._barrier(0x420)
  error=f.glGetError()
  if error:raise RuntimeError('Native integer clear GL error '+hex(error))
  self._initialized=True

 def bind(self):
  f=self._functions()
  if not self._initialized:raise RuntimeError('Native batch target requires explicit clear after creation/failure')
  native_write_baseline(f,self._polygon,self._clip_control);f.glDisable(0x0C11);f.glColorMask(False,False,False,False)
  f.glBindFramebuffer(0x8D40,self.raster.handle());f.glViewport(0,0,self.width,self.height)
  self._images(0,self.color.texture(),0,False,0,0x88BA,0x8D70)
  self._images(1,self.depth.texture(),0,False,0,0x88BA,0x8236)
  error=f.glGetError()
  if error:
   self._initialized=False;raise RuntimeError('Native integer bind GL error '+hex(error))

 @property
 def color_handle(self):
  self._functions()
  if not self._initialized:raise RuntimeError('Native integer output is not initialized')
  self._barrier(0x420);return self.color.handle()

 @property
 def depth_handle(self):
  self._functions()
  if not self._initialized:raise RuntimeError('Native integer output is not initialized')
  self._barrier(0x420);return self.depth.handle()

 def read_rgba(self):
  """Return owned native RGBA bytes with scoped pixel-pack state."""
  values=self._read_words(False)
  if any(value>255 for value in values):
   raise RuntimeError('Native integer output exceeds RGBA byte domain')
  return bytes(values)

 def read_depth(self):
  """Return owned little-endian uint32 depths with scoped pixel-pack state."""
  import struct
  values=self._read_words(True)
  return struct.pack('<'+'I'*len(values),*values)

 def _read_words(self,depth):
  self._functions()
  handle=self.depth_handle if depth else self.color_handle
  get=_proc(self.context,b'glGetIntegerv',None,ctypes.c_uint,ctypes.c_void_p)
  bind=_proc(self.context,b'glBindBuffer',None,ctypes.c_uint,ctypes.c_uint)
  pixel=_proc(self.context,b'glPixelStorei',None,ctypes.c_uint,ctypes.c_int)
  read=_proc(self.context,b'glReadPixels',None,ctypes.c_int,ctypes.c_int,
      ctypes.c_int,ctypes.c_int,ctypes.c_uint,ctypes.c_uint,ctypes.c_void_p)
  f=self.context.functions()
  def integer(name):
   value=ctypes.c_int();get(name,ctypes.byref(value));return value.value
  framebuffer=integer(0x8CAA);buffer=integer(0x88ED)
  # PACK_SWAP_BYTES, LSB_FIRST, ROW_LENGTH, SKIP_ROWS, SKIP_PIXELS, ALIGNMENT.
  pack={name:integer(name) for name in (0x0D00,0x0D01,0x0D02,0x0D03,0x0D04,0x0D05)}
  values=(ctypes.c_uint*(self.width*self.height*(1 if depth else 4)))()
  try:
   bind(0x88EB,0)
   for name in pack:pixel(name,4 if name==0x0D05 else 0)
   f.glBindFramebuffer(0x8CA8,handle)
   read(0,0,self.width,self.height,0x8D94 if depth else 0x8D99,0x1405,ctypes.addressof(values))
   error=f.glGetError()
   if error:raise RuntimeError('Native integer read GL error '+hex(error))
   return tuple(values)
  finally:
   for name,value in pack.items():pixel(name,value)
   bind(0x88EB,buffer);f.glBindFramebuffer(0x8CA8,framebuffer)


 def close(self):
  if QOpenGLContext.currentContext()!=self.context:raise RuntimeError('Native batch close requires owning context')
  self._initialized=False;errors=[]
  for name in ('color','depth'):
   image=getattr(self,name)
   if image is not None:
    try:image.close();setattr(self,name,None)
    except BaseException as error:errors.append(error)
  self.raster=None
  if errors:
   for extra in errors[1:]:errors[0].add_note('Additional target cleanup failure: '+repr(extra))
   raise errors[0]

class InterlockedTriangles(TriangleProgram):
 VERTEX_SOURCE=BATCH_VERTEX
 FRAGMENT_SOURCE=BATCH_FRAGMENT

 def __init__(self):
  _context();super().__init__();self._buffers=[];self._views=[]
  try:
   maximum=ctypes.c_int();self.gl.glGetIntegerv.argtypes=[ctypes.c_uint,ctypes.c_void_p]
   self.gl.glGetIntegerv(0x8C2B,ctypes.byref(maximum));self._batch_limit=min(65536,maximum.value//7)
   if self._batch_limit<1:raise RuntimeError('Native packet buffer texture limit is too small')
   self._tex_buffer=_proc(self.context,b'glTexBuffer',None,ctypes.c_uint,ctypes.c_uint,ctypes.c_uint)
   self._instances=_proc(self.context,b'glDrawArraysInstanced',None,ctypes.c_uint,ctypes.c_int,ctypes.c_int,ctypes.c_int)
   for _ in range(2):
    buffer=QOpenGLBuffer(QOpenGLBuffer.Type.VertexBuffer)
    if not buffer.create():raise RuntimeError('Native packet batch buffer allocation failed')
    self._buffers.append(buffer)
    view=ctypes.c_uint();self.gl.glGenTextures(1,ctypes.byref(view))
    if not view.value:raise RuntimeError('Native packet buffer texture allocation failed')
    self._views.append(view)
  except BaseException:self.close();raise

 @staticmethod
 def _state(packet):
  return (id(packet.texture),packet.fragment,packet.texture_function,packet.texture_alpha,packet.fog_color,packet.fog_enabled)

 def draw_many(self,target,packets):
  if not self._views or not self._buffers:raise RuntimeError('Native packet renderer is closed')
  if not isinstance(target,InterlockedTarget):raise ValueError('Native batched draws require an interlocked target')
  if QOpenGLContext.currentContext()!=self.context or target.context!=self.context:
   raise RuntimeError('Native packet batch requires its owning context')
  packets=tuple(packets)
  if any(not isinstance(p,TrianglePacket) for p in packets):raise ValueError('Native packet batch requires validated triangles')
  target.bind()
  if not packets:return
  try:
   start=0
   while start<len(packets):
    end=start+1;state=self._state(packets[start])
    while end<len(packets) and end-start<self._batch_limit and self._state(packets[end])==state:end+=1
    self._draw_group(target,packets[start:end]);start=end
   target._barrier(0x428)
  except BaseException:target._initialized=False;raise

 def _draw_group(self,target,packets):
  p=self.program;f=self.context.functions();first=packets[0]
  if not p.bind():raise RuntimeError('Native packet batch program bind failed')
  ints=array('i');floats=array('f');assert ints.itemsize==floats.itemsize==4
  for packet in packets:
   a,b,c=packet.xy16;z0,z1,z2=packet.z
   xs=[v[0]-packet.xyoffset[0] for v in packet.xy16];ys=[v[1]-packet.xyoffset[1] for v in packet.xy16]
   l,t,r,bottom=packet.scissor
   bounds=(max(0,l,(min(xs)+15)//16),max(0,t,(min(ys)+15)//16),
           min(target.width,r+1,(max(xs)+15)//16),min(target.height,bottom+1,(max(ys)+15)//16))
   ints.extend((*a,*b,*c,*packet.xyoffset,*packet.scissor,z0&65535,z0>>16,z1&65535,z1>>16,
       z2&65535,z2>>16,*packet.fog[:2],packet.fog[2],int(packet.gouraud),int(packet.fst),int(packet.texture.linear),*bounds))
   for color in packet.rgba:floats.extend(color)
   for coord in packet.coordinates:floats.extend((*coord,0))
  try:
   for buffer,view,values,unit,format in zip(self._buffers,self._views,(ints,floats),(8,9),(0x8D82,0x8814)):
    buffer.bind();raw=values.tobytes();buffer.allocate(raw,len(raw))
    if buffer.size()!=len(raw):raise RuntimeError('Native packet buffer storage allocation failed')
    self._bind_sampler(unit,0)
    f.glActiveTexture(0x84C0+unit);self.gl.glBindTexture(0x8C2A,view.value);self._tex_buffer(0x8C2A,format,buffer.bufferId())
   self._submit_bound(target,first,len(packets))
  finally:
   self.vao.release();p.release();f.glActiveTexture(0x84C0);self.gl.glBindTexture(0x0DE1,0)

 def _submit_bound(self,target,first,count,first_packet=0):
  p=self.program;f=self.context.functions()
  def four(name,values):
   values=tuple(v if v<0x80000000 else v-0x100000000 for v in values)
   f.glUniform4i(p.uniformLocation(name),*values)
  four('u_mip',first.texture.mip_uniform)
  state=first.fragment;four('u_fragment',(state.test,*state.alpha_words,state.framebuffer_mask))
  four('u_material',(first.texture_function,int(first.texture_alpha),int(first.fog_enabled),state.controls))
  four('u_fog_color',(*first.fog_color,0));four('u_axis_u',first.texture.axes[0]);four('u_axis_v',first.texture.axes[1])
  f.glUniform2i(p.uniformLocation('u_size'),target.width,target.height)
  f.glUniform1i(p.uniformLocation('u_first'),first_packet)
  for name,unit in (('u_image',0),('u_packet_i',8),('u_packet_f',9)):f.glUniform1i(p.uniformLocation(name),unit)
  self._texture_handle(first.texture);self.vao.bind();self._instances(4,0,6,count);target._barrier(0x428)
  error=f.glGetError()
  if error:raise RuntimeError('Native packet batch GL error '+hex(error))

 def draw_source(self,target,output,first,count,material):
  """Submit a validated generated range without host packet readback/reupload.

  Material is an explicit TrianglePacket state template; its geometry is unused.
  Selection of source batches and context passes remains the caller's contract.
  """
  from .vehiclesource import SourceOutput
  if not isinstance(output,SourceOutput) or not isinstance(material,TrianglePacket):
   raise ValueError('Generated draw requires source output and typed material template')
  if material.texture.tex1 is not None and not material.texture.tex1&1:
   raise ValueError('Generated source buffers do not yet establish the automatic mip Q domain')
  owner=output._validated()
  if not isinstance(target,InterlockedTarget):raise ValueError('Generated draw requires interlocked target')
  if owner.context!=self.context or target.context!=self.context or QOpenGLContext.currentContext()!=self.context:
   raise RuntimeError('Generated draw requires one current owning context')
  if not self._views:raise RuntimeError('Generated renderer is closed')
  if (target.width,target.height)!=owner.size:raise ValueError('Generated target dimensions differ')
  if type(first) is not int or type(count) is not int or first<0 or count<0 or first+count>owner.count:
   raise ValueError('Generated packet range is outside source bundle')
  if material.fst or not material.texture.linear or material.gouraud==output.reflection:
   raise ValueError('Generated material requires matching STQ/linear/color interpretation')
  dimensions=(material.texture.width,material.texture.height)
  for index,(start,length) in enumerate(owner.ranges):
   if max(first,start)<min(first+count,start+length):
    expected=owner.reflection_size if output.reflection else owner._geometry[index].texture_size
    if dimensions!=expected:raise ValueError('Generated texture dimensions differ from source projection')
  target.bind()
  if not count:return
  p=self.program;f=self.context.functions()
  try:
   if not p.bind():raise RuntimeError('Generated draw program bind failed')
   indices=(4,5) if output.reflection else (0,1)
   for index,view,unit,format in zip(indices,self._views,(8,9),(0x8D82,0x8814)):
    self._bind_sampler(unit,0);f.glActiveTexture(0x84C0+unit)
    self.gl.glBindTexture(0x8C2A,view.value);self._tex_buffer(0x8C2A,format,owner.buffers[index].bufferId())
   self._submit_bound(target,material,count,first)
  except BaseException:target._initialized=False;raise
  finally:
   self.vao.release();p.release();f.glActiveTexture(0x84C0);self.gl.glBindTexture(0x0DE1,0)

 def close(self):
  if QOpenGLContext.currentContext()!=self.context:raise RuntimeError('Native batch close requires owning context')
  for buffer in getattr(self,'_buffers',()):buffer.destroy()
  for view in getattr(self,'_views',()):self.gl.glDeleteTextures(1,ctypes.byref(view))
  self._buffers=[];self._views=[];super().close()
