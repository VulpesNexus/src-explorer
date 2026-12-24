"""Source-bound Xbox360 fixed-size position/UV0 writes; all other inflated bytes carried.

POSITION0 is FLOAT3 (native declaration type 0x002A23B9) at stream 0 +0 in both
PaintRigid 0x406458 and PaintSkinned 0x4063E8; TEXCOORD0 is FLOAT2 at stream 1
+0. Positions are written as big-endian float32 in place. The header bounds
derived from them sit at the PS2 Generation 3 offsets shifted by the native
144-byte header expansion (mBBox +7472, body-part boxes +7504, object radius
+12): over 938/938 held files every source vertex lies inside them
(X360_VEHICLE_WRITE_STATE.md). They are carried, so an edited vertex must stay
inside its own object's original vertex box and original origin distance,
which keeps every measured enclosure true. Packed normals, tangents, UV1,
blend indices/weights, indices, shader and header bytes are carried; normals
are not recomputed from edited positions.
"""
import hashlib,math,struct,zlib
from . import bgv,bgvx360render
class NotWritable(ValueError):pass
#: Absolute tolerance (source units) for the carried-bounds checks; the same
#: constant the Xbox indexed24 writer uses.
BOUND_TOLERANCE=1e-5

def _inflate(source):
 if source[:2]!=bgv.ZLIB_MAGIC:raise NotWritable('Native X360 return requires measured78DA zlib storage.')
 try:
  d=zlib.decompressobj();p=d.decompress(source)+d.flush()
 except zlib.error as e:raise NotWritable('Invalid native zlib source: %s'%e)from e
 if not d.eof or d.unused_data or d.unconsumed_tail:raise NotWritable('Incomplete or trailing native zlib storage is refused.')
 return p

def writable(container):
 try:Plan(container);return True,''
 except (ValueError,TypeError,struct.error)as e:return False,str(e)

def _overlaps(ranges):
 """Distinct ranges that intersect; identical (lo,hi) duplicates are one owner."""
 unique=sorted(set(ranges))
 return any(a[1]>b[0]for a,b in zip(unique,unique[1:]))

class Plan:
 def __init__(self,container,positions=True):
  self.container=container;self.source=container.source;self.positions=bool(positions)
  if container.version!=0x25 or not container.big_endian or not container.compressed:raise NotWritable('The X360 writer requires measured Revenge Xbox360 v25 compressed BE layout.')
  if _inflate(self.source)!=container.payload:raise NotWritable('Container source and inflated payload disagree.')
  self.model=bgv.VehicleContainerCodec().model_of(container)
  self.lods=bgvx360render.read_lods(self.model) if self.model is not None else None
  if self.model is None or self.lods is None:raise NotWritable('Native object and vertex layout failed validation.')
  self.sha256=hashlib.sha256(self.source).hexdigest();self.payload_sha256=hashlib.sha256(self.model.payload).hexdigest()
  self.requests={};self.changed=[];self.meshes={};self.bounds={};shared={};owned=[];positions=[];protected=[(0,min(l.offset for l in self.lods if l is not None))]
  b=self.model.payload
  for lod in self.lods:
   if lod is None:continue
   protected.append((lod.offset,lod.offset+48))
   for obj in lod.objects():
    n=obj.vertex_count;uv=obj.uv_offset;vb=obj.vertex_offset
    for stream,stride in enumerate((16,20,12,4)):
     allocation=struct.unpack_from('>I',b,obj.offset+20+20*stream)[0]
     if allocation!=((n*stride)|2):raise NotWritable('Native resource allocation disagrees with the measured vertex stream span.')
    protected.extend([(obj.offset,obj.offset+obj.extent()),(uv+20*n,uv+36*n)])
    owned.append((uv,uv+20*n));positions.append((vb,vb+16*n))
    every=set()
    for mesh in obj.meshes:
     protected.append((mesh.index_offset,mesh.index_offset+2*mesh.index_count))
     geo=bgvx360render.geometry(self.model,lod,obj,mesh)
     ix=struct.unpack_from('>%dH'%mesh.index_count,b,mesh.index_offset)
     key=(lod.level,obj.role,obj.slot,mesh.index)
     self.meshes[key]=(obj,geo,sorted(set(ix)));every.update(ix)
    points=[struct.unpack_from('>3f',b,vb+16*i)for i in sorted(every)]
    self.bounds[(lod.level,obj.role,obj.slot)]=(tuple(min(p[k]for p in points)for k in range(3)),tuple(max(p[k]for p in points)for k in range(3)),max(math.sqrt(sum(c*c for c in p))for p in points))
    shared.setdefault((vb,n),[]).append((lod.level,obj.role,obj.slot))
  # One vertex buffer named by several objects must satisfy every owner's bounds.
  self.shared_position_streams=sum(len(v)>1 for v in shared.values())
  for keys in shared.values():
   if len(keys)<2:continue
   rows=[self.bounds[k]for k in keys]
   merged=(tuple(max(r[0][k]for r in rows)for k in range(3)),tuple(min(r[1][k]for r in rows)for k in range(3)),min(r[2]for r in rows))
   for k in keys:self.bounds[k]=merged
  # A malicious alias may otherwise reinterpret protected bytes as UV or position lanes.
  for lo,hi in owned:
   if any(lo<b2 and a<hi for a,b2 in protected+positions):raise NotWritable('UV stream aliases a protected native resource.')
  for lo,hi in positions:
   if any(lo<b2 and a<hi for a,b2 in protected+owned):raise NotWritable('Position stream aliases a protected native resource.')
  if _overlaps(owned):raise NotWritable('Partial native UV stream aliases are refused.')
  if _overlaps(positions):raise NotWritable('Partial native position stream aliases are refused.')
 def set_corners(self,identity,corners=None,uvs=None):
  if not isinstance(identity,(tuple,list))or len(identity)!=4:raise NotWritable('Native source mesh identity must have4 fields.')
  key=(int(identity[0]),str(identity[1]),int(identity[2]),int(identity[3]))
  if key not in self.meshes or key in self.requests:raise NotWritable('Native source mesh identity is unknown or repeated.')
  obj,geo,used=self.meshes[key];indices=[v for t in geo.triangles for v in t[:3]]
  if corners is None and uvs is None:raise NotWritable('A native edit row carries neither positions nor UVs.')
  for name,values in (('positions',corners),('UV',uvs)):
   if values is not None and len(values)!=len(indices):raise NotWritable('Fixed topology requires the exact original triangle-corner count of %s.'%name)
  lo,hi,reach=self.bounds[key[:3]];writes=[]
  for corner,v in enumerate(indices):
   if corners is not None:
    p=corners[corner]
    if not isinstance(p,(tuple,list))or len(p)!=3:raise NotWritable('Native position must be a3-vector.')
    try:p=tuple(float(c)for c in p)
    except (ValueError,TypeError)as e:raise NotWritable('Invalid native position.')from e
    if not all(math.isfinite(c)for c in p):raise NotWritable('Native position must be finite.')
    try:pos=struct.pack('>3f',*p)
    except (OverflowError,struct.error)as e:raise NotWritable('Native position exceeds float32.')from e
    at=obj.vertex_offset+16*used[v]
    if pos!=self.model.payload[at:at+12]:
     if not self.positions:raise NotWritable('UV-only native return refuses any position edit.')
     q=struct.unpack('>3f',pos)
     if any(q[k]<lo[k]-BOUND_TOLERANCE or q[k]>hi[k]+BOUND_TOLERANCE for k in range(3)):raise NotWritable('An edited X360 position leaves its object\'s original vertex box; carried header bounds and collision cannot be regenerated.')
     if math.sqrt(sum(c*c for c in q))>reach+BOUND_TOLERANCE:raise NotWritable('An edited X360 position exceeds its object\'s original origin distance; the carried object radius cannot be regenerated.')
     writes.append((at,pos))
   if uvs is not None:
    uv=uvs[corner]
    if not isinstance(uv,(tuple,list))or len(uv)!=2 or not all(math.isfinite(float(c))for c in uv):raise NotWritable('Native UV must be a finite2-vector.')
    try:packed=struct.pack('>2f',*map(float,uv))
    except (OverflowError,struct.error)as e:raise NotWritable('Native UV exceeds float32.')from e
    writes.append((obj.uv_offset+20*used[v],packed))
  self.requests[key]=writes
 def apply(self):
  if hashlib.sha256(self.model.payload).hexdigest()!=self.payload_sha256 or hashlib.sha256(self.container.source).hexdigest()!=self.sha256:raise NotWritable('Native source changed after planning.')
  writes={};self.changed=[];src=self.model.payload
  for key,requests in self.requests.items():
   if any(src[at:at+len(value)]!=value for at,value in requests):self.changed.append(key)
   for at,value in requests:
    if at in writes and writes[at]!=value:raise NotWritable('Conflicting edits claim one shared source vertex.')
    writes[at]=value
  payload=bytearray(src);allowed=set()
  for at,value in writes.items():payload[at:at+len(value)]=value;allowed.update(range(at,at+len(value)))
  payload=bytes(payload);changes=sorted({at+i for at,value in writes.items()for i,c in enumerate(value)if src[at+i]!=c})
  if len(payload)!=len(src)or any(i not in allowed for i in changes):raise NotWritable('An unowned native payload byte changed.')
  out=zlib.compress(payload,9)if changes else self.source
  codec=bgv.VehicleContainerCodec();parsed=codec.parse(out)
  if parsed.payload!=payload or bgvx360render.read_lods(codec.model_of(parsed))is None:raise NotWritable('Native output did not independently inflate and reparse.')
  moved={at for at,value in writes.items()if src[at:at+len(value)]!=value}
  affected=[key for key,(obj,geo,used)in self.meshes.items()if any(obj.uv_offset+20*v in moved or obj.vertex_offset+16*v in moved for v in used)]
  position_bytes=sum(1 for at,value in writes.items()if len(value)==12 for i,c in enumerate(value)if src[at+i]!=c)
  return out,{'source_sha256':self.sha256,'output_sha256':hashlib.sha256(out).hexdigest(),'payload_changed_bytes':len(changes),'position_changed_bytes':position_bytes,'uv_changed_bytes':len(changes)-position_bytes,'payload_byte_changes':changes,'changed_meshes':len(self.changed),'affected_meshes':[list(k)for k in affected],'affected_mesh_count':len(affected),'runtime_verified':False,'carried':['packed normals (not recomputed from edited positions)','UV1','tangents','blend indices/weights','indices','native resources','shader','header bounds and radii (edits confined inside them)','rig','damage','collision','physics','roster'],'storage':'original bytes if unchanged, deterministic zlib9 if edited'}
