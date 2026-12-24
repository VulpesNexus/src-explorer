"""Source-stamped PSP vehicle stream return: bounded position, UV, normal, and material edits."""
import hashlib
import json
import os
import struct
from ..codecs import bgv,bgvpsp,bgvpspwrite
from ..core import atomicwrite,openable
from ..model import bundle as bundle_mod
RECORD='vehicle_geometry.json'
ROUTE='psp-ge-fixed-position-uv-2'
EXTENSIONS=('.bgv','.btv')

class PspReturnError(ValueError): pass
class NoRecord(PspReturnError): pass

def writable(path,blob=None):
    if os.path.splitext(path)[1].lower() not in EXTENSIONS:return False,'This is not a PSP vehicle container.'
    try:
        codec=bgv.VehicleContainerCodec();car=codec.parse(blob if blob is not None else openable.read_bytes(path));model=codec.model_of(car)
        ok,why=bgvpspwrite.writable(model)
        if not ok:return ok,why
        if any(r['weighted_only'] for o in model.platform_vehicle['objects'] for r in o['meshes']):
            return False,'Legacy PSP weighted-only streams require the complete raw static witness. The SDK scene encoder supports it; this Blender triangle-corner return cannot edit that witness yet.'
        return True,''
    except (ValueError,OSError) as exc:return False,str(exc)

class Plan:
    def __init__(self,model):
        self.model=model;self.scene=bgvpsp.authoring_scene(model);self.requests={};self.changed=[];self.preview_normals_carried=[]
        self.author={"position","uv"};self.material_claims={}
        self.streams={tuple(self.scene.mesh_extras_for(i)['srcsdk.psp_stream']):(i,geo) for i,geo in enumerate(self.scene.meshes)}
    def set_corners(self,identity,corners,uvs=None,normals=None,material=None):
        identity=tuple(identity)
        if identity not in self.streams or identity in self.requests:raise PspReturnError('PSP source stream identity is unknown or repeated.')
        index,geo=self.streams[identity]
        indices=[v for triangle in geo.triangles for v in triangle[:3]]
        if any(values is not None and len(values)!=len(indices) for values in (corners,uvs,normals)):
            raise PspReturnError('PSP source triangle-corner count changed.')
        if normals is not None:self.author.add('normal')
        if material is not None:self.author.add('material')
        descriptor=next(d for d in bgvpspwrite._streams(self.model) if d[0]==identity)
        key,rec,start,n,arity,commands=descriptor
        if material is not None:
            if material not in bgvpspwrite.MATERIAL_SLOTS:
                raise PspReturnError('PSP material must name one observed texture register.')
            owner=rec['offset']
            if self.material_claims.get(owner,material)!=material:
                raise PspReturnError('PSP linked streams name conflicting materials.')
            self.material_claims[owner]=material
            for other_key,other_rec,*_rest in bgvpspwrite._streams(self.model):
                if other_rec['offset']==owner:
                    other_index,other_geo=self.streams[other_key]
                    other_geo.materials=[material]
        claims={}
        for corner,vertex in enumerate(indices):
            position=tuple(corners[corner]) if corners is not None else geo.vertices[vertex]
            if corners is not None:
                # Blender transports decoded doubles as float32. Coordinates that
                # quantize to the unchanged source integer keep their exact scene
                # value before the encoder's carried-boundary check.
                at=start+(14+arity)*vertex
                weight=1.  # unweighted projection (bgvpspwrite._geometry)
                original=struct.unpack_from('<3h',self.model.payload,at+arity+8)
                normalized=[]
                for axis,value in enumerate(position):
                    divisor=rec['scale'][axis]*weight
                    if divisor and round((float(value)-rec['origin'][axis])*32768./divisor)==original[axis]:
                        normalized.append(geo.vertices[vertex][axis])
                    else:normalized.append(value)
                position=tuple(normalized)
            value=(tuple(position),
                   tuple(uvs[corner]) if uvs is not None else tuple(geo.uvs[0][vertex]),
                   tuple(normals[corner]) if normals is not None else tuple(geo.normals[vertex]))
            if vertex in claims and claims[vertex]!=value:raise PspReturnError('PSP repeated triangle corners give conflicting source vertex edits.')
            claims[vertex]=value
        for vertex,(position,uv,normal) in claims.items():
            geo.vertices[vertex]=position;geo.uvs[0][vertex]=uv;geo.normals[vertex]=normal
        self.requests[identity]=claims
    def apply(self):
        output,report=bgvpspwrite.encode(self.model,self.scene,author=tuple(sorted(self.author)))
        changes=set(report['byte_changes']);self.changed=[]
        for key,rec,start,n,arity,commands in bgvpspwrite._streams(self.model):
            if (any(start+(14+arity)*i+arity+lane in changes for i in range(n)
                    for lane in (0,1,2,3,4,5,6,8,9,10,11,12,13))
                    or bgvpspwrite._texture_byte(self.model,rec) in changes):
                self.changed.append(key)
        report['changed_meshes']=len(self.changed)
        report['preview_normals_carried_streams']=[list(k) for k in self.preview_normals_carried]
        return output,report

def plan(bundle,source):
    doc=bundle_mod.read(bundle)
    refusal=(doc.get('unavailable') or {}).get('vehicle-geometry-writeback')
    if refusal:raise PspReturnError(str(refusal))
    if doc.get('geometry_return')!=ROUTE:raise PspReturnError('This bundle is an assembled/read-only PSP view, not a source-stream authoring projection.')
    blob=openable.read_bytes(source);digest=hashlib.sha256(blob).hexdigest();ref=doc.get('source_ref') or {}
    if ref.get('sha256')!=digest or ref.get('bytes')!=len(blob):raise PspReturnError('The source is not the exact car this PSP bundle was made from.')
    ok,why=writable(source,blob)
    if not ok:raise PspReturnError(why)
    codec=bgv.VehicleContainerCodec();result=Plan(codec.model_of(codec.parse(blob)))
    record_path=os.path.join(bundle,RECORD)
    if not os.path.isfile(record_path):raise NoRecord('No edited PSP source stream is recorded in this bundle.')
    with open(record_path,encoding='utf8') as fh:record=json.load(fh)
    if record.get('route')!=ROUTE or record.get('sha256')!=digest:raise PspReturnError('This is not a source-bound PSP stream edit record.')
    try:
        for row in record.get('meshes') or ():
            result.set_corners(row['identity'],row.get('corners'),row.get('uvs'),
                               row.get('normals'),row.get('material'))
            if row.get('preview_normals_carried'):
                result.preview_normals_carried.append(tuple(row['identity']))
    except (KeyError,TypeError,ValueError) as exc:raise PspReturnError(str(exc)) from exc
    result.apply()
    return result

def build(bundle,source,outdir):
    target=os.path.join(outdir,os.path.basename(source));why=atomicwrite.destination_refusal(source,target)
    if why:raise PspReturnError(why)
    if os.path.exists(target):raise PspReturnError('The output exists; choose a new folder.')
    planned=plan(bundle,source);output,report=planned.apply();os.makedirs(outdir,exist_ok=True);atomicwrite.write_bytes(target,output)
    if openable.read_bytes(target)!=output:raise PspReturnError('The written PSP output did not read back exactly.')
    return {'wrote':target,'bytes':len(output),'identical':output==planned.model.payload,'applied':['/'.join(map(str,k)) for k in planned.changed],
            'checked':len(planned.requests),'target_sha256':hashlib.sha256(output).hexdigest(),'readback':report}

def main(argv=None):
    import argparse
    ap=argparse.ArgumentParser(description=__doc__);ap.add_argument('bundle');ap.add_argument('source');ap.add_argument('--out',required=True);args=ap.parse_args(argv)
    try:print(json.dumps(build(args.bundle,args.source,args.out),indent=2))
    except (PspReturnError,bgvpspwrite.NotWritable,OSError) as exc:print(str(exc));return 1
    return 0
if __name__=='__main__':raise SystemExit(main())
