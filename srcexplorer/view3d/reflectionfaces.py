"""EXPLORE surface. Restricted source-face row/lane setup for explicit
reflection composition.

Qualified against isolated official PCSX2 2.6.3 software replays of 2297
source triangles across five faces. This finite material/numeric profile is
not a general GS precision, automatic scene-provider, or hardware contract."""
import math,ctypes,sys
from PySide6.QtGui import QOpenGLContext
import struct
from .gsinterlock import InterlockedTriangles,InterlockedTarget,BATCH_FRAGMENT,_replace
from .gstriangle import TrianglePacket
from .gsfragment import FragmentState

_MEASURED_FRAGMENTS=frozenset((
 FragmentState(0x30000,0x1e000000a8,0,False,True,True,False,False,24),
 FragmentState(0x50003,0x8000000064,0,False,True,True,False,False,24),
 FragmentState(0x5000d,0x8000000064,0,False,True,True,False,False,24),
 FragmentState(0x5000d,0x8000000044,0xff000000,False,True,True,False,False,24),
 FragmentState(200705,68,0xffffff,False,True,True,False,False,24),
 FragmentState(212417,68,0,True,True,True,False,False,24)))

_MEASURED_BACKDROP_TEX1=frozenset((17141214478644,17304423235892,17098264805684,
 17252883628336,17214228922672,17222818857268,17179869184304,
 17257178595636,17214228922676))

def _material_profile(p):
 t=p.texture;shape=(t.width,t.height)
 if not t.linear:return False
 if p.fragment.test==0x30000:
  return shape==(64,32) and t.clamp==4 and t.tex1 is None and not t.mipmaps and not p.gouraud and not p.texture_alpha
 if p.fragment.test in (200705,212417):
  return shape==(32,32) and t.clamp==5 and t.tex1 in (None,0x61) and not t.mipmaps and p.gouraud and p.texture_alpha
 return (shape in ((128,128),(256,256)) and t.clamp==0 and p.gouraud and p.texture_alpha
         and t.tex1 in _MEASURED_BACKDROP_TEX1
         and (t.tex1&0xffffffff)==(0x130 if t.width==128 else 0x134)
         and len(t.mipmaps)==((t.tex1>>2)&7))

def _normal32(value):
 if not -2.0**120<=value<=2.0**120:raise ValueError('Source setup intermediate exceeds normal binary32 profile')
 value=struct.unpack('<f',struct.pack('<f',value))[0]
 if value and abs(value)<2.0**-100:raise ValueError('Source setup does not qualify subnormal intermediates')
 return value

def _setup_bound(packet):
 f=_normal32
 vertices=sorted(((tuple((v[k]-packet.xyoffset[k])/16 for k in range(2)),i) for i,v in enumerate(packet.xy16)),key=lambda row:row[0][1])
 points=[row[0] for row in vertices]
 d0=tuple(f(points[1][k]-points[0][k]) for k in range(2));d1=tuple(f(points[2][k]-points[0][k]) for k in range(2))
 exact_cross=d0[1]*d1[0]-d0[0]*d1[1]
 if not exact_cross:return
 cross=f(f(d0[1]*d1[0])-f(d0[0]*d1[1]))
 if not cross:raise ValueError('Source setup loses a nonzero determinant')
 ratios=tuple(f(v/cross) for v in (d0[1],d1[1],d1[0],d0[0]))
 width=packet.scissor[2]+1;groups=(width+7)//8+1
 def bounds(attributes,scale,channel):
  t=tuple(f(attributes[i][channel]*scale) for _,i in vertices)
  dt0=f(t[1]-t[0]);dt1=f(t[2]-t[0]);dx=f(f(dt1*ratios[0])-f(dt0*ratios[1]));dy=f(f(dt0*ratios[2])-f(dt1*ratios[3]))
  spanx=max(max(abs(p[0]),abs(width-1-p[0])) for p in points)
  spany=max(max(abs(p[1]),abs(127-p[1])) for p in points)
  base=max(abs(v) for v in t)+abs(dy)*spany+abs(dx)*spanx
  total=base+abs(f(dx*7))+groups*abs(f(dx*8))
  f(total)
  # Bound coefficient error against the exact coordinate determinant, then
  # leave256binary32unit roundoffs for row/lane operations and division.
  ideal_dx=((t[2]-t[0])*d0[1]-(t[1]-t[0])*d1[1])/exact_cross
  ideal_dy=((t[1]-t[0])*d1[0]-(t[2]-t[0])*d0[0])/exact_cross
  coefficient=abs(dx-ideal_dx)*spanx+abs(dy-ideal_dy)*spany
  error=coefficient+(total+abs(ideal_dx)*spanx+abs(ideal_dy)*spany)*2.0**-16+2.0**-90
  return total,error
 if packet.gouraud and any(bounds(packet.rgba,128,k)[0]>=2**30 for k in range(4)):
  raise ValueError('Source color setup exceeds signed integer intermediates')
 qmin=min(c[2] for c in packet.coordinates);_,qerror=bounds(packet.coordinates,1,2)
 if qerror*2>=qmin:raise ValueError('Source perspective setup can lose positive Q')
 for channel,scale in ((0,packet.texture.width*65536),(1,packet.texture.height*65536)):
  _,error=bounds(packet.coordinates,scale,channel)
  maximum=max(abs(c[channel]*scale) for c in packet.coordinates)+error
  if maximum/(qmin-qerror)>=2**30:raise ValueError('Source perspective setup exceeds signed UV intermediates')


def validate_source_faces(width,height,packets):
 if (width,height) not in ((128,128),(64,128)):raise ValueError('Source face requires measured target dimensions')
 packets=tuple(packets);offset=(31744 if width==128 else 32256,31744)
 for p in packets:
  if (not isinstance(p,TrianglePacket) or p.xyoffset!=offset or p.scissor!=(0,0,width-1,127)
      or p.fst or p.fog_enabled or p.fog_color!=(0,0,0)
      or p.texture_function!=0 or p.fragment not in _MEASURED_FRAGMENTS or any(z>0xffffff for z in p.z)
      or not _material_profile(p)):
   raise ValueError('Source face requires measured source material and projection profile')
  if any(any(abs(v)>65536 or (v and abs(v)<2.0**-100) for v in c) or not 2.0**-16<=c[2]<=65536 for c in p.coordinates):
   raise ValueError('Source face coordinates exceed normal numeric profile')
  _setup_bound(p)
 return packets

_COLOR_SETUP=r'''
    if(u_fog2_flags.y!=0){

    // Measured admitted source-face row and lane setup.
    vec2 pv[3]=vec2[3](vec2(u_ab.xy-u_c_offset.zw)/16.0,vec2(u_ab.zw-u_c_offset.zw)/16.0,vec2(u_c_offset.xy-u_c_offset.zw)/16.0);
    vec4 tv[3]=vec4[3](u_color0,u_color1,u_color2);
    for(int i=0;i<2;i++)for(int j=0;j<2-i;j++)if(pv[j].y>pv[j+1].y){vec2 p=pv[j];pv[j]=pv[j+1];pv[j+1]=p;vec4 t=tv[j];tv[j]=tv[j+1];tv[j+1]=t;}
    precise vec4 scale=vec4(128.0);
    precise vec4 t0=tv[0]*scale,t1=tv[1]*scale,t2=tv[2]*scale;
    precise vec2 d0=pv[1]-pv[0],d1=pv[2]-pv[0];
    precise float cross=d0.y*d1.x-d0.x*d1.y;
    precise vec4 dt0=t1-t0,dt1=t2-t0;
    precise vec4 dx=dt1*(exact_div32(d0.y,cross))-dt0*(exact_div32(d1.y,cross));
    precise vec4 dy=dt0*(exact_div32(d1.x,cross))-dt1*(exact_div32(d0.x,cross));
    int section=(float(point.y)>=ceil(pv[1].y)&&pv[0].y!=pv[1].y)?1:0;
    bool long_left=cross<0.0;
    precise float upper_slope=long_left?exact_div32(d1.x,d1.y):exact_div32(d0.x,d0.y);
    precise float lower_slope=long_left?exact_div32(d1.x,d1.y):exact_div32(pv[2].x-pv[1].x,pv[2].y-pv[1].y);
    precise float left;
    if(pv[0].y==pv[1].y){
        section=long_left?0:1;
        precise float flat_slope=exact_div32(pv[2].x-pv[section].x,pv[2].y-pv[section].y);
        left=pv[section].x+flat_slope*(float(point.y)-pv[section].y);
    }else if(section==0){
        left=pv[0].x+upper_slope*(float(point.y)-pv[0].y);
    }else{
        precise float lower_edge=pv[0].x+upper_slope*d0.y;
        left=lower_edge+lower_slope*(float(point.y)-pv[1].y);
    }
    int start=max(u_clip.x,int(ceil(left)));
    precise vec4 origin=section==0?t0:t1;
    precise vec4 base=origin+dy*(float(point.y)-pv[section].y)+dx*(float(start)-pv[section].x);
    int lane=point.x%8-start%8,groups=point.x/8-start/8;
    precise vec4 stepped=base+dx*float(lane);
    precise vec4 step8=dx*8.0;
    for(int i=0;i<groups;i++)stepped=stepped+step8;
    ivec4 fixedST=ivec4(trunc(base))+ivec4(trunc(dx*float(lane)))+groups*ivec4(trunc(step8));
    color7=uvec4(clamp(fixedST,ivec4(0),ivec4(32767)));
    }

'''

_COORDINATE_LINE=r'''    vec3 coordinate=vec3((dvec3(u_coord0)*weights.x+dvec3(u_coord1)*weights.y+dvec3(u_coord2)*weights.z)/area);'''

_TEXTURE_SETUP=r'''
    vec3 coordinate;vec3 steppedST;
    bool stagedPerspective=(u_coord0.z!=u_coord1.z || u_coord0.z!=u_coord2.z);
    if(stagedPerspective){
    // Measured admitted source-face row and lane setup.
    vec2 pv[3]=vec2[3](vec2(u_ab.xy-u_c_offset.zw)/16.0,vec2(u_ab.zw-u_c_offset.zw)/16.0,vec2(u_c_offset.xy-u_c_offset.zw)/16.0);
    vec3 tv[3]=vec3[3](u_coord0,u_coord1,u_coord2);
    for(int i=0;i<2;i++)for(int j=0;j<2-i;j++)if(pv[j].y>pv[j+1].y){vec2 p=pv[j];pv[j]=pv[j+1];pv[j+1]=p;vec3 t=tv[j];tv[j]=tv[j+1];tv[j+1]=t;}
    precise vec3 scale=vec3(float(u_axis_u.w)*65536.0,float(u_axis_v.w)*65536.0,1.0);
    precise vec3 t0=tv[0]*scale,t1=tv[1]*scale,t2=tv[2]*scale;
    precise vec2 d0=pv[1]-pv[0],d1=pv[2]-pv[0];
    precise float cross=d0.y*d1.x-d0.x*d1.y;
    precise vec3 dt0=t1-t0,dt1=t2-t0;
    precise vec3 dx=dt1*(exact_div32(d0.y,cross))-dt0*(exact_div32(d1.y,cross));
    precise vec3 dy=dt0*(exact_div32(d1.x,cross))-dt1*(exact_div32(d0.x,cross));
    int section=(float(point.y)>=ceil(pv[1].y)&&pv[0].y!=pv[1].y)?1:0;
    bool long_left=cross<0.0;
    precise float upper_slope=long_left?exact_div32(d1.x,d1.y):exact_div32(d0.x,d0.y);
    precise float lower_slope=long_left?exact_div32(d1.x,d1.y):exact_div32(pv[2].x-pv[1].x,pv[2].y-pv[1].y);
    precise float left;
    if(pv[0].y==pv[1].y){
        section=long_left?0:1;
        precise float flat_slope=exact_div32(pv[2].x-pv[section].x,pv[2].y-pv[section].y);
        left=pv[section].x+flat_slope*(float(point.y)-pv[section].y);
    }else if(section==0){
        left=pv[0].x+upper_slope*(float(point.y)-pv[0].y);
    }else{
        precise float lower_edge=pv[0].x+upper_slope*d0.y;
        left=lower_edge+lower_slope*(float(point.y)-pv[1].y);
    }
    int start=max(u_clip.x,int(ceil(left)));
    precise vec3 origin=section==0?t0:t1;
    precise vec3 base=origin+dy*(float(point.y)-pv[section].y)+dx*(float(start)-pv[section].x);
    int lane=point.x%8-start%8,groups=point.x/8-start/8;
    precise vec3 stepped=base+dx*float(lane);
    precise vec3 step8=dx*8.0;
    for(int i=0;i<groups;i++)stepped=stepped+step8;

    coordinate=stepped/scale;
    steppedST=stepped;
    }else{coordinate=vec3((dvec3(u_coord0)*weights.x+dvec3(u_coord1)*weights.y+dvec3(u_coord2)*weights.z)/area);}
'''

_DEPTH_SETUP=r'''
    if(z0!=z1 || z0!=z2){
    vec2 zp[3]=vec2[3](vec2(u_ab.xy-u_c_offset.zw)/16.0,vec2(u_ab.zw-u_c_offset.zw)/16.0,vec2(u_c_offset.xy-u_c_offset.zw)/16.0);
    double zv[3]=double[3](z0,z1,z2);
    for(int i=0;i<2;i++)for(int j=0;j<2-i;j++)if(zp[j].y>zp[j+1].y){vec2 p=zp[j];zp[j]=zp[j+1];zp[j+1]=p;double t=zv[j];zv[j]=zv[j+1];zv[j+1]=t;}
    precise vec2 zd0=zp[1]-zp[0],zd1=zp[2]-zp[0];
    precise float zcross=zd0.y*zd1.x-zd0.x*zd1.y;
    precise vec4 zr=vec4(exact_div32(zd0.x,zcross),exact_div32(zd0.y,zcross),exact_div32(zd1.x,zcross),exact_div32(zd1.y,zcross));
    precise double zdx=(zv[2]-zv[0])*double(zr.y)-(zv[1]-zv[0])*double(zr.w);
    precise double zdy=(zv[1]-zv[0])*double(zr.z)-(zv[2]-zv[0])*double(zr.x);
    int section=(float(point.y)>=ceil(zp[1].y)&&zp[0].y!=zp[1].y)?1:0;
    bool long_left=zcross<0.0;
    precise float upper_slope=long_left?exact_div32(zd1.x,zd1.y):exact_div32(zd0.x,zd0.y);
    precise float lower_slope=long_left?exact_div32(zd1.x,zd1.y):exact_div32(zp[2].x-zp[1].x,zp[2].y-zp[1].y);
    precise float left;
    if(zp[0].y==zp[1].y){section=long_left?0:1;left=zp[section].x+(exact_div32(zp[2].x-zp[section].x,zp[2].y-zp[section].y))*(float(point.y)-zp[section].y);}
    else if(section==0)left=zp[0].x+upper_slope*(float(point.y)-zp[0].y);
    else left=(zp[0].x+upper_slope*zd0.y)+lower_slope*(float(point.y)-zp[1].y);
    int start=max(u_clip.x,int(ceil(left)));int lane=point.x%8-start%8,groups=point.x/8-start/8;
    precise double base=zv[section]+zdy*double(float(point.y)-zp[section].y)+zdx*double(float(start)-zp[section].x);
    precise float dzf=float(zdx);precise float lane_offset=dzf*float(lane);
    precise double stepped=base+double(lane_offset);precise double step8=zdx*8.0LF;
    for(int i=0;i<groups;i++)stepped=stepped+step8;
    z=uint(clamp(stepped,0.0LF,4294967295.0LF));
    }
'''

class _ReflectionFaceTriangles(InterlockedTriangles):
 """Private admitted source-face row/lane backend; no direct/source-buffer draws."""
 FRAGMENT_SOURCE=_replace(_replace(_replace(_replace(_replace(BATCH_FRAGMENT,
  '    uvec4 color=color7>>7u;',_COLOR_SETUP+'    uvec4 color=color7>>7u;'),
  _COORDINATE_LINE,_TEXTURE_SETUP),
  'uv4=ivec2(trunc(projected))>>12;',
  'uv4=stagedPerspective ? (ivec2(trunc(vec2(dvec2(steppedST.xy)/double(steppedST.z))))>>12) : (ivec2(trunc(projected))>>12);'),
  '    GSResult result=gs_fragment(',_DEPTH_SETUP+'    GSResult result=gs_fragment('),
  'void main(){','float exact_div32(float a,float b){return float(double(a)/double(b));}\nvoid main(){')

 def __init__(self):
  self.context=QOpenGLContext.currentContext();self.program=None;self.vao=None
  self.textures={};self._buffers=[];self._views=[];self._constructing=True;self._cleanup_failures=[]
  try:super().__init__()
  except BaseException as primary:
   try:self.close()
   except BaseException as cleanup:primary.add_note('Source face construction cleanup also failed: '+repr(cleanup))
   # One bounded second pass retains the first cleanup error and retries only
   # resources that the first pass could not retire. No failure is suppressed.
   if self._cleanup_failures:
    try:self.close()
    except BaseException as cleanup:primary.add_note('Source face second cleanup also failed: '+repr(cleanup))
   for note in self._cleanup_failures:primary.add_note(note)
   raise
  finally:self._constructing=False

 def draw(self,*args,**kwargs):
  raise ValueError('Source face setup requires validated ordered packet submission')

 def draw_source(self,*args,**kwargs):
  raise ValueError('Source face setup does not qualify direct generated-buffer submission')

 def draw_many(self,target,packets):
  if not isinstance(target,InterlockedTarget):raise ValueError('Source face requires an owned interlocked target')
  packets=validate_source_faces(target.width,target.height,packets)
  return super().draw_many(target,packets)

 def close(self):
  if QOpenGLContext.currentContext()!=self.context:raise RuntimeError('Source face close requires owning context')
  errors=[]
  def release(name,callback):
   try:callback();return True
   except BaseException as error:errors.append(name+': '+repr(error));return False
  remaining=[]
  for buffer in self._buffers:
   if not release('packet buffer',buffer.destroy):remaining.append(buffer)
  self._buffers=remaining;remaining=[]
  for view in self._views:
   if not release('packet view',lambda value=view:self.gl.glDeleteTextures(1,ctypes.byref(value))):remaining.append(view)
  self._views=remaining;remaining={}
  for key,(state,handle) in self.textures.items():
   if not release('source texture',lambda value=handle:self.gl.glDeleteTextures(1,ctypes.byref(value))):remaining[key]=(state,handle)
  self.textures=remaining
  if self.vao is not None and release('source VAO',self.vao.destroy):self.vao=None
  if self.program is not None:
   released=release('source program release',self.program.release)
   removed=release('source program shaders',self.program.removeAllShaders)
   if released and removed:self.program=None
  if errors:
   message='Source face cleanup failed: '+repr(errors)
   if self._constructing:
    self._cleanup_failures.append(message)
    primary=sys.exc_info()[1]
    if primary is not None:primary.add_note(message)
   else:raise RuntimeError(message)
