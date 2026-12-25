"""Bounded Revenge Xenon source-stream geometry, with read-only local frames.

PDB/PE consumers independently establish object+84/88 backing streams,
16/20-byte strides, POSITION0 and TEXCOORD0 declaration offsets, mesh+32
mesh-relative BE16 indices and mesh+36 strip primitive count. Signed normalized
10-bit normal components follow the held shader declaration and native SDK
fetch patcher (rf_mode0, exponent0). Tangents,
additional UV set, tangent and blend palettes are not decoded here.

What a mesh is drawn with (2026-12-23)
--------------------------------------
Read from the held prototype's own code (`B4Extern.pe` with its PDB names).
The six retail programs hold the same functions and constants, word for word
(2026-12-24, `tools.x360rules`):

* `CB4VehicleData::FixUp` relocates a table of 17 textures at header +104.
  `VEHICLE_TEXTURES` names each entry by what the shaders and the records' own
  names call it.
* `CB4VehicleRenderer::Prepare` fills `mapGenericTextures[59]` by name from
  `Data/Global.txd` (`GENERIC_TEXTURES`, the executable's own list).
* A mesh record holds two tables of eight sampler entries: +48 indexes the
  generic textures and +80 the vehicle's, -1 where unused. Every
  `CompileVehicleMeshList` that samples a colour map (`...LitRigid`,
  `...ShinyPalettisedRigid`, and the rest) binds sampler 0 to the generic
  entry when there is one and to the vehicle's entry otherwise, and a second
  sampler to the palette the vehicle's entry 1 names.
* A palette is a 256 x 8 (or 256 x 1) picture, one row per paint color:
  `PaintRigid` samples it at v = color / 8 + 1/16, with the color taken from
  `CB4VehicleEssentialParams::mn8ColourPalette`.
* A painted mesh (flag 0x100) whose byte +0x70 is set wears a livery and no
  palette: `RegisterRigidShader` gives it `CB4ShaderVehiclePaintMultiUV`,
  which binds the vehicle's texture 3 (`Special`) whatever the record's own
  tables say, and samples it at the second texture coordinates (TEXCOORD1,
  +8 in the 20-byte stream; the first are a constant there). Its sampler 0
  entry is -1, which is why these cars were white (2026-12-23). The byte
  picks the second coordinates for `ShinyPalettisedMultiUV` (0x2000) too.
* `RenderMesh` draws unbroken glass (mesh flag 0x4000 or 0x8000 with texture
  register 2) through `CB4ShaderVehicleGlassUntextured`, which samples no
  colour map: its color is the mesh's own bytes +7, +6 and +5 over 255, its
  alpha 0.9 for a window and 0.3 for the other glass. The mesh's generic
  entry 0 (`Glasscrack_A`) is what it is drawn with once it cracks.

* `RegisterVehicleMesh` lists a mesh by the word at +0x28: 0 is drawn by
  `RenderBeginOpaqueObjects` (blend state ONE, ZERO and no alpha test), and
  any other by `RenderBeginTransparentObjects` (SRCALPHA, INVSRCALPHA, alpha
  above 0x40). The alpha of an opaque mesh's picture is its gloss: an engine's
  is near 0 on four texels of five.

How a vehicle is put together
-----------------------------
`FixUp` reads the hull, the tag points and the value database exactly 144
bytes after their PS2 places, which is the growth of the texture table. So the
counts, the wheel and body part matrices and the part types are read there,
and they confirm it: over 74 vehicles sampled across the seven builds every
file holds as many wheel and part matrices as it declares. `placements_for`
is the PS2 rule, whose render loop the prototype shares.
"""
import json
import hashlib
import math
import struct
from . import bgvmodel as shared, bgvx360
from ..model import drawstate, gen23raster, mesh as mesh_mod, pixels, xboxmesh
ENCODING='x360-source-streams'
#: How far the rest of the vehicle header sits after its PS2 place.
HEADER_GROWTH=shared.X360_HEADER_SHIFT
#: The 17 textures from header +104, by what they are; '' where no file holds one.
VEHICLE_TEXTURES=('DiffuseMap','DiffuseMap palette','DiffuseAlpha','Special',
 'CrumpleNormalMap','ScratchMap','DirtMap','ScorchMap','LODSpecial',
 'Bonnet_Backside','Boot_Backside','Wheel_DiffuseMap','Wheel_DiffuseMap palette',
 '','LODSpecial palette','Bonnet_Backside palette','Boot_Backside palette')
TEXTURE_TABLE=104
#: `mapGenericTextures`, in the executable's order (prototype .rdata 0x41B798).
GENERIC_TEXTURES=('Glasscrack_A','Glasscrack_normal_A','Glasscrack_B',
 'Glasscrack_normal_B','Glasscrack_C','Glasscrack_normal_C','Glasssmash_A',
 'Glasssmash_normal_A','Glasssmash_B','Glasssmash_normal_B','Glasssmash_C',
 'Glasssmash_normal_C','Generic_Muscle_Interior','Generic_Race_Interior',
 'Generic_Traffic_Interior','Generic_Saloon_Interior','Generic_Old_Interior',
 'Generic_Cspec_Interior','Generic_Wipers','Generic_oldV8_engine',
 'Generic_Straight6_Engine','Generic_V8_Engine','Generic_V6_Engine',
 'Generic_V12_Engine','Generic_Straight4_Engine','Generic_oldV8_engine_Burnt',
 'Generic_Straight6_Engine_Burnt','Generic_V8_Engine_Burnt',
 'Generic_V6_Engine_Burnt','Generic_V12_Engine_Burnt',
 'Generic_Straight4_Engine_Burnt','Generic_Muscle_Underside',
 'Generic_Race_Underside','Generic_4x4_Underside',
 'Generic_ABSpecTyre_DiffuseMap','Generic_ABSpecTyre_NormalMap',
 'Generic_CSpecTyre_DiffuseMap','Generic_CSpecTyre_NormalMap',
 'Generic_4x4SpecTyre_DiffuseMap','Generic_4x4SpecTyre_NormalMap',
 'Generic_TrafficTyre_DiffuseMap','Generic_TrafficTyre_NormalMap',
 'Generic_F1Tyre_DiffuseMap','Generic_F1Tyre_NormalMap',
 'Generic_Bumper_Backside','Generic_Brake_Disc','Generic_Boot',
 'DirtmapSpecularLUT','DirtmapAlphaLUT','Generic_TrafTruck_Tyre_Diffuse',
 'Generic_TrafTruck_Tyre_Normal','Generic_TrafHub_Wheel_Diffuse',
 'Generic_TrafHub_Wheel_NormalMap','Generic_TrafTruck_Wheel_Diffuse',
 'Generic_TrafTruck_Wheel_Normal','Generic_TrafVan_Wheel_Diffuse',
 'Generic_TrafVan_Wheel_NormalMap','Generic_TrafSal_Wheel_Diffuse',
 'Generic_TrafSal_Wheel_NormalMap')
GLASS_FLAGS=0x4000|0x8000
WINDOW_FLAG=0x4000
#: The alphas `CB4ShaderVehicleGlassUntextured` writes for the two.
WINDOW_ALPHA,OTHER_GLASS_ALPHA=0.9,0.3
UNBROKEN_GLASS_REGISTER=2
#: The mesh classes with a shader for the second texture coordinates, chosen by
#: the byte at +0x70, and the texture the painted one binds.
PAINTED_FLAG,PALETTISED_FLAG=0x100,0x2000
SECOND_UV_BYTE=0x70
LIVERY_TEXTURE=VEHICLE_TEXTURES.index('Special')
GLASS_MATERIAL='glass'
SEE_THROUGH_WORD=0x28
#: What the two passes do with the alpha of a mesh's picture.
SOLID=drawstate.DrawState(shader='vehicle',equation='replace',
 evidence='CB4ShaderManagerXenon::RenderBeginOpaqueObjects')
SEE_THROUGH=drawstate.DrawState(shader='vehicle',equation='over',alpha_cutoff=0x41/255.0,
 evidence='CB4ShaderManagerXenon::RenderBeginTransparentObjects')
NORMAL_ENCODING='signed-normalized-10-10-10-rf0'
def unpack_normal(word):
    """Native format7 XYZ, signed, normalized, zero-preserving clamp mode.

    No vector-length renormalization: reproduce GPU component conversion.
    Producer proof: PaintRigid/PaintSkinned declaration0x002A2187, SDK
    PatchVertexShaderToMatchVertexDeclaration0x789BF8, retained fetch rf_mode0.
    """
    values=[]
    for shift in (0,10,20):
        value=(word>>shift)&1023
        if value&512:value-=1024
        values.append(max(-1.0,value/511.0))
    return tuple(values)
class NativeMesh(shared.VehicleMesh):
    __slots__=('index_offset','index_count','raw_record')
    @property
    def glass(self):
        return bool(self.flags&GLASS_FLAGS and self.texture_index==UNBROKEN_GLASS_REGISTER)
    @property
    def draw_state(self):
        """What the game does with the picture's alpha, or None for glass."""
        if self.glass:return None
        return SEE_THROUGH if struct.unpack_from('>I',self.raw_record,SEE_THROUGH_WORD)[0] else SOLID
    @property
    def uv_set(self):
        """Which of the stream's two texture coordinates the color map is read at."""
        return int(bool(self.raw_record[SECOND_UV_BYTE] and self.flags&(PAINTED_FLAG|PALETTISED_FLAG)))
    @property
    def color_map(self):
        """`(table, index)` of what sampler 0 is bound to, or None for glass."""
        if self.glass:return None
        if self.uv_set and self.flags&PAINTED_FLAG:return ('vehicle',LIVERY_TEXTURE)
        generic=struct.unpack_from('>i',self.raw_record,48)[0]
        if generic!=-1:return ('generic',generic)
        own=struct.unpack_from('>i',self.raw_record,80)[0]
        return ('vehicle',own) if own!=-1 else None
    @property
    def color(self):
        """The glass shader's `(r, g, b, a)`, 0..1, or None."""
        if not self.glass:return None
        r,g,b=(self.raw_record[k]/255.0 for k in (7,6,5))
        return (r,g,b,WINDOW_ALPHA if self.flags&WINDOW_FLAG else OTHER_GLASS_ALPHA)

def material_name(mesh):
    """The material a mesh is listed under: the paint, a texture's own role in
    the vehicle, a generic texture's name in `Data/Global.txd`, or the glass."""
    if mesh.glass:return GLASS_MATERIAL
    bound=mesh.color_map
    if bound is None:return ''
    table,index=bound
    names=GENERIC_TEXTURES if table=='generic' else VEHICLE_TEXTURES
    if not 0<=index<len(names) or not names[index]:return '%s texture %d'%bound
    return 'paint' if bound==('vehicle',0) else names[index]
class NativeObject(shared.VehicleObject):
    __slots__=('vertex_count','vertex_offset','uv_offset','raw_resources')
    def extent(self):return 112+124*self.num_meshes

def read_lods(model):
    records=bgvx360.object_records(model)
    if not records:return None
    b=model.payload;lods=[None]*len(model.lod_offsets)
    try:
        for r in records:
            level=r['lod'];base=model.lod_offsets[level];o=r['offset']
            if lods[level]is None:
                lods[level]=shared.VehicleLod(level,base,8,3)
                lods[level].slots=list(struct.unpack_from('>12I',b,base))
            lod=lods[level];obj=NativeObject(r['role'],r['slot'],o)
            obj.num_meshes=r['mesh_count'];obj.glass_mesh_index=r['glass_mesh_index']
            obj.vertex_count=struct.unpack_from('>H',b,o+100)[0]
            ps=struct.unpack_from('>4I',b,o+84)
            if not obj.vertex_count or not all(ps):return None
            stream=[o+p for p in ps];n=obj.vertex_count
            if any(at+n*stride>len(b)for at,stride in zip(stream,(16,20,12,4))):return None
            # Independent whole-population oracle proves packed contiguous runs.
            if stream[1]!=stream[0]+16*n or stream[2]!=stream[1]+20*n or stream[3]!=stream[2]+12*n:return None
            if stream[0]<o+obj.extent():return None
            obj.vertex_offset,obj.uv_offset=stream[:2]
            obj.raw_resources=b[o+4:o+84];obj.normal_shift_raw=None
            for k in range(obj.num_meshes):
                a=o+112+124*k;mesh=NativeMesh(k,a)
                mesh.index_offset=a+struct.unpack_from('>I',b,a+32)[0]
                mesh.index_count=struct.unpack_from('>H',b,a+36)[0]+2
                byte_count=struct.unpack_from('>I',b,a+28)[0]
                if byte_count!=mesh.index_count*2 or mesh.index_offset+byte_count>len(b) or mesh.index_offset<o+obj.extent():return None
                indices=struct.unpack_from('>%dH'%mesh.index_count,b,mesh.index_offset)
                if max(indices)>=n:return None  # includes unsupported restart65535
                for index in set(indices):
                    values=struct.unpack_from('>3f',b,obj.vertex_offset+16*index)+struct.unpack_from('>2f',b,obj.uv_offset+20*index)
                    if not all(math.isfinite(v)for v in values):return None
                mesh.flags=struct.unpack_from('>H',b,a+44)[0];mesh.texture_index=b[a+46]
                mesh.alpha=mesh.source_opacity=mesh.current_opacity=mesh.shininess=None
                mesh.render_first,mesh.render_rest=mesh.index_offset,0
                mesh.raw_record=b[a:a+124];obj.meshes.append(mesh)
                if mesh.uv_set and not all(math.isfinite(v)for i in set(indices)for v in struct.unpack_from('>2f',b,obj.uv_offset+20*i+8)):return None
            if obj.role=='body':lod.body=obj
            elif obj.role=='bodypart':lod.body_parts[obj.slot]=obj
            else:lod.wheels[obj.slot]=obj
    except(struct.error,IndexError):return None
    return lods

def geometry(model,lod,obj,mesh,uv_set=0):
    """One mesh in its object's own frame. `uv_set` 0 is what the native writer
    returns; `vehicle_scene` asks for the set the game samples."""
    b=model.payload;indices=struct.unpack_from('>%dH'%mesh.index_count,b,mesh.index_offset)
    used=sorted(set(indices));remap={old:new for new,old in enumerate(used)}
    vertices=[struct.unpack_from('>3f',b,obj.vertex_offset+16*i)for i in used]
    uv=[struct.unpack_from('>2f',b,obj.uv_offset+20*i+8*uv_set)for i in used]
    normals=[unpack_normal(struct.unpack_from('>I',b,obj.vertex_offset+16*i+12)[0])for i in used]
    tri=xboxmesh.strip_triangles([remap[i]for i in indices],len(used))
    return mesh_mod.Mesh(name='lod%d/%s/mesh%d'%(lod.level,obj.label,mesh.index),vertices=vertices,normals=normals,uvs=[uv],triangles=[mesh_mod.Triangle(*t,0)for t in tri],materials=[material_name(mesh)])

def source_scene(model,lods=None,source_sha256=None):
    """Each source object at its own native local frame; no assembled placements.

    Identity placements transport coordinate arrays only. Metadata explicitly
    says their relation to the assembled vehicle is unread, not a car-space
    placement claim. This scene is inspection/export only.
    """
    decoded=read_lods(model)
    if decoded is None:raise ValueError('Xenon source-stream geometry failed validation')
    scene=mesh_mod.Scene(name='vehicle-native-source-streams')
    source_hash=hashlib.sha256(model.payload).hexdigest()
    for lod in decoded:
        if lod is None or(lods is not None and lod.level not in lods):continue
        for obj in lod.objects():
            for draw in obj.meshes:
                geo=geometry(model,lod,obj,draw);idx=scene.add_mesh(geo)
                scene.place(idx,None,label=geo.name,extras={'srcsdk.platform':'x360','srcsdk.read_only':False,'srcsdk.editable':'position-uv0-within-object-bounds','srcsdk.coordinate_space':'source-object-local','srcsdk.assembled_placement':'unread','srcsdk.source_role':obj.role,'srcsdk.source_slot':obj.slot},mesh_extras={'srcsdk.render_encoding':ENCODING,'srcsdk.x360_mesh':json.dumps([lod.level,obj.role,obj.slot,draw.index],separators=(',',':')),'srcsdk.lod':lod.level,'srcsdk.role':obj.role,'srcsdk.slot':obj.slot,'srcsdk.mesh_index':draw.index,'srcsdk.payload_sha256':source_hash,'srcsdk.source_sha256':source_sha256,'srcsdk.vertex_stream':obj.vertex_offset,'srcsdk.uv_stream':obj.uv_offset,'srcsdk.index_stream':draw.index_offset,'srcsdk.packed_normal':NORMAL_ENCODING,'srcsdk.native_shader':'unread'})
    return scene

class _Rig(object):
    """The header fields `bgvmodel.placements_for` places objects by."""
    def __init__(self,model):
        b=model.payload;h=HEADER_GROWTH;f=shared._HEADER_GEN3
        self.populated_lods=[True]
        self.num_body_parts,self.num_wheels=struct.unpack_from('>2b',b,8)
        self.wheel_matrices=[shared._matrix(b,'>',f['maWheelMatrices']+h+64*k)for k in range(shared.NUM_WHEEL_MATRIX_SLOTS)]
        self.body_part_matrices=[shared._matrix(b,'>',f['maBodyPartMatrices']+h+64*k)for k in range(shared.NUM_BODY_PART_SLOTS)]
        parts=max(0,min(self.num_body_parts,shared.NUM_BODY_PART_SLOTS))
        self.body_part_types=list(struct.unpack_from('>%di'%parts,b,shared.GEN3_BODY_PART_TYPE+h))

def finest(lods):
    """The level with the most triangles; the last of equals, as on PS2."""
    present=[l for l in lods if l is not None]
    return max(present,key=lambda l:(sum(m.index_count for o in l.objects() for m in o.meshes),l.level)) if present else None

def vehicle_scene(model,lods=None):
    """The assembled vehicle, each mesh wearing what the game draws it with.

    `source_scene` stays the local-frame reading the native writer is checked
    against; this is the one a person looks at and exports.
    """
    decoded=read_lods(model)
    if decoded is None:raise ValueError('Xenon source-stream geometry failed validation')
    if lods is None:lods=[finest(decoded).level]
    rig=_Rig(model);scene=mesh_mod.Scene(name='vehicle')
    scene.material_states[GLASS_MATERIAL]='untextured'
    for lod in decoded:
        if lod is None or lod.level not in lods:continue
        for obj in lod.objects():
            places=shared.placements_for(rig,obj)
            if not places:continue
            for draw in obj.meshes:
                geo=geometry(model,lod,obj,draw,draw.uv_set)
                if not geo.triangles:continue
                geo.draw_state=draw.draw_state
                extras={'srcsdk.platform':'x360','srcsdk.lod':lod.level,'srcsdk.object_role':obj.role,'srcsdk.object_slot':obj.slot,'srcsdk.mesh_index':draw.index,'srcsdk.mesh_flags':draw.flags,'srcsdk.texture_index':draw.texture_index}
                if draw.glass:
                    extras['srcsdk.mesh_role']='glass' if draw.flags&WINDOW_FLAG else 'translucent'
                    extras['srcsdk.material_colour']=draw.color;extras['srcsdk.textured']=False
                index=scene.add_mesh(geo)
                for group,slot,transform in places:
                    scene.place(index,transform,label=geo.name,extras=shared._placement_tag(group,slot,rig),mesh_extras=extras)
    return scene

def textures(model):
    """`{table index: record offset}` of the vehicle's own textures."""
    out={}
    for k,at in enumerate(struct.unpack_from('>17I',model.payload,TEXTURE_TABLE)):
        if at and gen23raster.family(model.payload,at,True)==gen23raster.X360:out[k]=at
    return out

#: Index map -> palette, for the maps drawn through one.
PALETTE_OF={0:1,8:14,9:15,10:16,11:12}

def paint_count(model):
    """How many colors the paint comes in: the rows of its palette."""
    own=textures(model)
    return gen23raster.x360_raster(model.payload,own[1]).height if 0 in own and 1 in own else 0

def _level(model,at,palette_at,row,level):
    """One level of a map, looked up in one row of its palette if it has one."""
    rgba,w,h,_l,_f=gen23raster.rgba(model.payload,at,True,None,level)
    if palette_at is None:return rgba
    colours,pw,_ph,_l,_f=gen23raster.rgba(model.payload,palette_at,True)
    table=[tuple(colours[4*(row*pw+i):4*(row*pw+i)+4])for i in range(256)]
    return pixels.indexed_to_rgba(rgba[0::4],table,w,h)

def images(model):
    """Every texture the vehicle holds, a palettised map once per paint color.

    A track's `key` is the material it is drawn on and `paint` the color it
    belongs to; the maps no color map samples (crumple normals, dirt, scratch,
    scorch) are listed under their own role.
    """
    from ..core import preview
    own=textures(model);out=[]
    palettes=set(PALETTE_OF.values())
    colors=paint_count(model)
    for k in sorted(own):
        if k in palettes and any(PALETTE_OF.get(m)==k for m in own):continue
        role=VEHICLE_TEXTURES[k] or 'texture %d'%k
        material='paint' if k==0 else role
        at=own[k];r=gen23raster.x360_raster(model.payload,at)
        through=own.get(PALETTE_OF.get(k,-1))
        rows=gen23raster.x360_raster(model.payload,through).height if through is not None else 1
        try:_r,_n,levels=gen23raster.stored(model.payload,at,True)
        except gen23raster.RasterRefused as exc:
            out.append(preview.ImageTrack(label=material,width=r.width,height=r.height,note=str(exc)));continue
        for row in range(rows):
            varies=rows>1 and rows==colors
            label=('paint colour %d'%row if k==0 else '%s color %d'%(material,row))if row else material
            decode=lambda level,at=at,through=through,row=row:lambda:_level(model,at,through,row,level)
            out.append(preview.ImageTrack(label=label,width=r.width,height=r.height,rgba=decode(0),
                key=label if row else material,material=material,paint=row if varies else None,
                title='' if not varies else 'Color %d'%(row+1) if k==0 else '%s, color %d'%(material,row+1),
                note='Xbox 360 %s, the vehicle\'s own %s (%s)%s.'%(r.format_label,role,r.name,
                    '; color %d of %d, a row of its palette'%(row,rows) if rows>1 else ''),
                levels=[preview.ImageLevel(max(1,r.width>>n),max(1,r.height>>n),decode(n))for n in range(1,levels)]))
    return out
