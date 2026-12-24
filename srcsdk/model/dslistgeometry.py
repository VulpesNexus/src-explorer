"""Bounded local geometry from Legends' contiguous GX record directories.

BEGIN restarts primitive assembly; END is a compatibility command and does
not delimit the containing record. Recorded texture/matrix state is not a
material or placement join. No inherited frame GPU state is inferred.
"""
import struct
from dataclasses import dataclass
from . import dsgeometry as gx
from . import dstrack
from .drawstate import DrawState
from .mesh import Mesh, Scene, Triangle
from ..core import decodecontrol

MAX_BYTES=4*1024*1024
MAX_VERTICES=262144
MAX_GROUPS=16384

def _records(data):
    """Owned bytes and validated contiguous (start, end) record extents."""
    if not isinstance(data,(bytes,bytearray,memoryview)):
        raise ValueError('DS geometry directory requires explicit bytes')
    byte_count = data.nbytes if isinstance(data,memoryview) else len(data)
    if not 4 <= byte_count <= MAX_BYTES:
        raise ValueError('DS geometry directory extent outside bounds')
    data=bytes(data)
    count,=struct.unpack_from('<I',data)
    if not 1 <= count <= 4096 or 4+8*count > len(data):
        raise ValueError('DS geometry directory header invalid')
    records=[];cursor=4+8*count
    for i in range(count):
        off,size=struct.unpack_from('<II',data,4+8*i)
        if off!=cursor or not size or size%4 or off+size>len(data):
            raise ValueError('DS geometry records must be contiguous and bounded')
        records.append((off,off+size));cursor=off+size
    if cursor!=len(data):
        raise ValueError('DS geometry directory has unclaimed trailing bytes')
    return data,records


def _record_matrix_counts(data, records):
    """Matrix commands (0x10-0x1B) per record; a malformed record counts what precedes the fault."""
    out=[]
    for off,end in records:
        at=off;n=0
        while at+4<=end:
            commands=data[at:at+4];at+=4
            if any(c not in gx.PARAMS for c in commands):break
            n+=sum(1 for c in commands if 0x10<=c<=0x1b)
            at+=4*sum(gx.PARAMS[c] for c in commands)
        out.append(n)
    return out


def decode_directory(data, name='DS local list geometry'):
    """Decode an entire validated directory in recorded order, or refuse.

    Positions require an explicit absolute vertex before partial/delta forms
    in each record. Matrices, lighting and texture transforms are retained as
    unqualified context: output is local geometry, without materials. For a
    track world directory, world_context() states which shared frame, page,
    and palette each native primitive uses.
    Primitive-compatible counts are required at each BEGIN and record end.
    """
    data,records=_records(data)
    record_matrix=_record_matrix_counts(data,records)
    scene=Scene(name=name);lists=[];total=0
    for record_index,(off,record_end) in enumerate(records):
        decodecontrol.poll()
        at=off;mode=None;position=None;normal=(0.,0.,1.);uv=(0.,0.);color=(255,255,255,255)
        vertices=[];normals=[];uvs=[];colors=[];has_normal=has_uv=has_color=False
        texture=palette=attr=begun_attr=None;vertex_states=[];vertex_uv=[];group_textures=set();group_start=off;commands_seen=0;next_poll=off
        def flush(end):
            nonlocal vertices,normals,uvs,colors,group_textures,vertex_states,vertex_uv
            if mode is None:
                return
            if not vertices:
                return
            faces=gx._faces(mode,len(vertices))
            if not faces:
                raise ValueError('DS primitive group is incomplete or empty')
            faces=[f for f in faces if len({vertices[i] for i in f})==3]
            triangles=[Triangle(*f,0) for f in faces]
            if triangles:
                if len(lists)>=MAX_GROUPS:
                    raise ValueError('DS primitive group budget exceeded')
                mesh=Mesh(name='GX record %d +%d'%(record_index,group_start),vertices=vertices,triangles=triangles,normals=normals if has_normal else [],uvs=[uvs] if has_uv else [],colors=colors if has_color else [])
                item=gx.DisplayList();item.offset=group_start;item.end=end;item.mode=mode;item.mesh=mesh;item.commands=commands_seen;item.texture=next(iter(group_textures)) if len(group_textures)==1 else None
                item.triangle_texture_states=tuple(vertex_states[gx._completion_vertex(mode,f)] for f in faces)
                item.triangle_uv_written=tuple(all(vertex_uv[i] for i in f) for f in faces)
                item.matrix_commands=record_matrix[record_index];item.polygon_attr=begun_attr;item.record=record_index
                index=scene.add_mesh(mesh);scene.place(index,label=mesh.name,extras={'srcsdk.group':'unplaced DS geometry'})
                lists.append(item)
            vertices=[];normals=[];uvs=[];colors=[];group_textures=set();vertex_states=[];vertex_uv=[]
        while at<record_end:
            if at>=next_poll:
                decodecontrol.poll();next_poll=at+4096
            command_offset=at;commands=data[at:at+4];at+=4
            if len(commands)!=4 or any(c not in gx.PARAMS for c in commands):
                raise ValueError('DS geometry record has unknown commands')
            if at+4*sum(gx.PARAMS[c] for c in commands)>record_end:
                raise ValueError('DS geometry parameters exceed record')
            for command in commands:
                n=gx.PARAMS[command];values=struct.unpack_from('<%dI'%n,data,at) if n else ();at+=4*n
                if not command:
                    continue
                commands_seen+=1
                if command==0x40:
                    if values[0]>3:
                        raise ValueError('DS primitive mode outside supported domain')
                    flush(command_offset)
                    mode=values[0];group_start=command_offset;commands_seen=1;begun_attr=attr
                elif command==0x20:
                    color=tuple(((values[0]>>s)&31)*255//31 for s in (0,5,10))+(255,);has_color=True
                elif command==0x21:
                    normal=gx._triplet(values[0],9);has_normal=True
                elif command==0x22:
                    uv=(gx._signed(values[0],16)/16.,gx._signed(values[0]>>16,16)/16.);has_uv=True
                elif command==0x29:
                    attr=values[0]          # takes effect at the next BEGIN
                elif command==0x2a:
                    texture=values[0]
                elif command==0x2b:
                    palette=values[0]&0x1fff
                elif command in gx.VERTEX_COMMANDS:
                    if mode is None:
                        raise ValueError('DS vertex requires an explicit BEGIN')
                    if command==0x23:
                        position=[gx._signed(values[0],16)/4096.,gx._signed(values[0]>>16,16)/4096.,gx._signed(values[1],16)/4096.]
                    elif command==0x24:
                        position=list(gx._triplet(values[0],6))
                    else:
                        if position is None:
                            raise ValueError('DS partial vertex requires an explicit absolute predecessor')
                        if command in (0x25,0x26,0x27):
                            a,b={0x25:(0,1),0x26:(0,2),0x27:(1,2)}[command]
                            position[a]=gx._signed(values[0],16)/4096.;position[b]=gx._signed(values[0]>>16,16)/4096.
                        else:
                            delta=gx._triplet(values[0],12)
                            position=[gx._signed(round(position[i]*4096)+round(delta[i]*4096),16)/4096. for i in range(3)]
                    total+=1
                    if total>MAX_VERTICES:
                        raise ValueError('DS local geometry vertex budget exceeded')
                    group_textures.add(texture)
                    vertex_states.append((texture,palette));vertex_uv.append(has_uv)
                    vertices.append(tuple(position));normals.append(normal);uvs.append(uv);colors.append(color)
                # END does not reset primitive assembly. Other known commands
                # carry unqualified GX context, not inferred transforms/materials.
        flush(record_end)
    return gx.GeometryPayload(scene,lists,len(data))


# ---------------------------------------------------------------- world context
#
# Provider rule for a Legends DS track world directory (tracks/*/l1.lst),
# measured on the retained NTSC-U DS219 displayed frame and DS198 state:
#
# * Matrix: every world record is drawn in one shared world frame. The 13
#   held .lst files carry no matrix command (0x10-0x1B); ARM9 02034290
#   submits every record through 02035BAC under one position matrix, and
#   DS219 frame 0 reads one hardware clip matrix after all 66 records.
#   Placement is therefore the identity for every record; the camera is a
#   frame input, never a per-record guess.
# * Texture page: the raw TEXIMAGE_PARAM in force when the native polygon
#   completes. Every held record writes it before its first vertex.
# * Palette: the held lists write no PLTT_BASE. The world draw path writes
#   only the literal 0 (02034E88, 02034A70, 020345E0) and the static frame
#   path before it writes 0 at 02035D08; DS219 and DS198 world polygons
#   carry 0. WORLD_PALETTE_BASE is that value. The incoming register at the
#   first record of a frame is inferred, not witnessed on a first frame.
# * UV: authored TEXCOORD words. Texture transform mode is 1 on every held
#   page; the texture matrix was identity in both frames. The game rewrites
#   animated TEXCOORD words in its RAM copy (DS204: 370 words), so a frame
#   that has advanced those words differs from the authored value.
#
# Lighting, polygon attributes other than far clipping and alpha, winding, and
# pixels are not part of this rule.
#
# * Baked light: every world vertex has a COLOR before it in its own record
#   (873,877 of 873,877 on the 12 track lists), and the world draw path enables
#   no light (POLYGON_ATTR light bits 0 at 0200AB3C), so the color multiplies
#   the texel; 31 leaves it as it is.
# * Polygon alpha: seven of the 12 lists write POLYGON_ATTR (191 pairs), always
#   an alpha of 8 or 24 before a run and 31 after it: light cones (airport,
#   harbour, palmbay, silverlake), shop signs (golden), waterfalls (paradise),
#   and water (riviera). A page is drawn with one alpha only, on 7 of 7, so the
#   page raster carries it (page_label, tools.dspages).
# * Faces: the world draw path asks for front faces only (POLYGON_ATTR bits 6
#   and 7 are 2 at 02009C6C), and so does every POLYGON_ATTR in the lists, 382
#   of 382. It shows: the sign over the finish line of the reverse race would
#   otherwise read backward to a driver of the race.

WORLD_PALETTE_BASE = 0
#: A POLYGON_ATTR alpha that hides nothing behind the polygon.
OPAQUE_ALPHA = 31
#: A COLOR component of 31, as decode_directory() spells it.
COLOR_UNITY = 255.0
WORLD_FAR_CLIP = False
_POSITION_COMMANDS = frozenset((0x23, 0x24, 0x25, 0x26, 0x27, 0x28))


def _s(value, bits):
    value &= (1 << bits) - 1
    return value - (1 << bits) if value >> (bits - 1) else value


@dataclass(frozen=True)
class DSPrimitive:
    """One native polygon as the geometry engine assembles it.

    Positions are signed 4.12 integer words, UVs signed 12.4 words, colors
    raw 15-bit `COLOR` (command 0x20) words (None before any authored
    `COLOR` in the record).
    texture and palette are the raw registers at polygon completion; None
    means the record has not written that register. Degenerate polygons are
    retained, because the hardware receives them.
    """
    record: int
    group_offset: int
    mode: int
    index: int
    positions: tuple
    uvs: tuple
    colors: tuple
    texture: object
    palette: object
    normal: bool
    uv_written: bool = True


@dataclass(frozen=True)
class DSWorldPolygon:
    """A world primitive with its provider-selected context."""
    primitive: DSPrimitive
    texture: int
    palette: int
    width: int
    height: int
    address: int


def _assemble(mode, count):
    if mode == 0:
        return [tuple(range(i, i + 3)) for i in range(0, count - 2, 3)]
    if mode == 1:
        return [tuple(range(i, i + 4)) for i in range(0, count - 3, 4)]
    if mode == 2:
        return [(i - 2, i - 1, i) for i in range(2, count)]
    return [(i - 2, i - 1, i + 1, i) for i in range(2, count - 1, 2)]


def directory_primitives(data):
    """Every native polygon of a validated directory, in submission order.

    Uses the same directory, command, BEGIN, and count rules as
    decode_directory(). Matrix commands are refused here: a record that
    changed its own matrix would need a transform this function does not
    model.
    """
    data,records=_records(data)
    out=[];total=0
    for record_index,(off,record_end) in enumerate(records):
        decodecontrol.poll()
        at=off;mode=None;position=None;uv=(0,0);color=None;normal=False;uv_written=False
        texture=palette=None;group=[];group_start=off;next_poll=off

        def flush():
            if mode is None or not group:
                return
            if not gx._faces(mode,len(group)):
                raise ValueError('DS primitive group is incomplete or empty')
            for index,refs in enumerate(_assemble(mode,len(group))):
                last=group[max(refs)]
                out.append(DSPrimitive(record_index,group_start,mode,index,
                                       tuple(group[r][0] for r in refs),
                                       tuple(group[r][1] for r in refs),
                                       tuple(group[r][2] for r in refs),
                                       last[3],last[4],any(group[r][5] for r in refs),
                                       all(group[r][6] for r in refs)))
                if len(out)>MAX_VERTICES:
                    raise ValueError('DS primitive budget exceeded')
        while at<record_end:
            if at>=next_poll:
                decodecontrol.poll();next_poll=at+4096
            command_offset=at;commands=data[at:at+4];at+=4
            if len(commands)!=4 or any(c not in gx.PARAMS for c in commands):
                raise ValueError('DS geometry record has unknown commands')
            if at+4*sum(gx.PARAMS[c] for c in commands)>record_end:
                raise ValueError('DS geometry parameters exceed record')
            for command in commands:
                n=gx.PARAMS[command];values=struct.unpack_from('<%dI'%n,data,at) if n else ();at+=4*n
                if not command:
                    continue
                if 0x10<=command<=0x1b:
                    raise ValueError('DS world record changes its own matrix')
                if command==0x40:
                    if values[0]>3:
                        raise ValueError('DS primitive mode outside supported domain')
                    flush();group=[];mode=values[0];group_start=command_offset
                elif command==0x20:
                    color=values[0]&0x7fff
                elif command==0x21:
                    normal=True
                elif command==0x22:
                    uv=(_s(values[0],16),_s(values[0]>>16,16));uv_written=True
                elif command==0x2a:
                    texture=values[0]
                elif command==0x2b:
                    palette=values[0]&0x1fff
                elif command in _POSITION_COMMANDS:
                    if mode is None:
                        raise ValueError('DS vertex requires an explicit BEGIN')
                    w=values[0]
                    if command==0x23:
                        position=[_s(w,16),_s(w>>16,16),_s(values[1],16)]
                    elif command==0x24:
                        position=[_s(w,10)<<6,_s(w>>10,10)<<6,_s(w>>20,10)<<6]
                    else:
                        if position is None:
                            raise ValueError('DS partial vertex requires an explicit absolute predecessor')
                        if command==0x28:
                            position=[_s(position[i]+_s(w>>(10*i),10),16) for i in range(3)]
                        else:
                            a,b={0x25:(0,1),0x26:(0,2),0x27:(1,2)}[command]
                            position[a]=_s(w,16);position[b]=_s(w>>16,16)
                    total+=1
                    if total>MAX_VERTICES:
                        raise ValueError('DS local geometry vertex budget exceeded')
                    group.append((tuple(position),uv,color,texture,palette,normal,uv_written))
        flush()
    return tuple(out)


def pages_at(data, offsets):
    """`{offset: page label}` of the TEXCOORD words at `offsets` of a directory.

    The page is the one selected when the word is written, with the polygon
    alpha of the run it belongs to, so a label is the material that triangle
    wears. An offset that is no TEXCOORD word is left out.
    """
    wanted=set(offsets);out={}
    data,records=_records(data)
    for off,record_end in records:
        if not any(off<=at<record_end for at in wanted):continue
        at=off;texture=palette=attr=None;alpha=OPAQUE_ALPHA
        while at<record_end:
            commands=data[at:at+4];at+=4
            if any(c not in gx.PARAMS for c in commands) or \
                    at+4*sum(gx.PARAMS[c] for c in commands)>record_end:
                raise ValueError('DS geometry record has unknown commands')
            for command in commands:
                if command==0x22:
                    if at in wanted and texture is not None:
                        width,height,address=_page(texture)
                        out[at]=page_label(address,width,height,palette or 0,alpha)
                elif command==0x29:attr,=struct.unpack_from('<I',data,at)
                elif command==0x2a:texture,=struct.unpack_from('<I',data,at)
                elif command==0x2b:palette=struct.unpack_from('<I',data,at)[0]&0x1fff
                elif command==0x40:alpha=polygon_alpha(attr)
                at+=4*gx.PARAMS[command]
    return out


def _page(texture):
    if (texture>>26)&7!=5:
        raise ValueError('DS world page format is not 4x4 compressed')
    if texture>>30!=1:
        raise ValueError('DS world page texture coordinate mode is not authored-UV mode 1')
    width=8<<((texture>>20)&7);height=8<<((texture>>23)&7)
    return width,height,(texture&0xffff)*8


def world_context(data):
    """Provider-selected context for every native polygon of a world list.

    Returns (polygons, refusals). Each refusal is (DSPrimitive, reason);
    nothing is replaced by a default. The rule and its bounds are stated in
    the module comment above this function.
    """
    polygons=[];refusals=[]
    for primitive in directory_primitives(data):
        if primitive.texture is None:
            refusals.append((primitive,'record has not written TEXIMAGE_PARAM'));continue
        if not primitive.uv_written:
            refusals.append((primitive,'a vertex precedes the record\'s first TEXCOORD'));continue
        if primitive.palette is not None and primitive.palette!=WORLD_PALETTE_BASE:
            refusals.append((primitive,'authored PLTT_BASE differs from the world draw path'));continue
        try:
            width,height,address=_page(primitive.texture)
        except ValueError as error:
            refusals.append((primitive,str(error)));continue
        polygons.append(DSWorldPolygon(primitive,primitive.texture,WORLD_PALETTE_BASE,width,height,address))
    return tuple(polygons),tuple(refusals)


#: Scene attribute naming each page material's wrap per axis:
#: {material: (s_mode, t_mode)}, modes 'repeat', 'mirror' or 'clamp' from the
#: TEXIMAGE_PARAM repeat (bits 16/17) and flip (bits 18/19) flags.
WRAP_ATTRIBUTE = 'material_wrap'


def wrap_modes(texture):
    def axis(repeat, flip):
        return 'clamp' if not (texture >> repeat) & 1 else 'mirror' if (texture >> flip) & 1 else 'repeat'
    return axis(16, 18), axis(17, 19)


def page_label(address, width, height, palette=0, alpha=OPAQUE_ALPHA):
    """The one label a DS page raster and the material that wears it share.

    Pages are keyed on (TEXIMAGE_PARAM, PLTT_BASE): a non-zero palette
    register is part of the label, and so is a polygon alpha that is not full.
    """
    label = 'Texture page 0x%05X — %d×%d' % (address, width, height)
    label += ' · palette 0x%X' % palette if palette else ''
    return label + (' · alpha %d/31' % alpha if alpha != OPAQUE_ALPHA else '')


#: The draw state of a list that shows its front faces only.
FRONT_FACES = DrawState(cull_backfaces=True,
                        evidence='POLYGON_ATTR: front surfaces only')


def front_faces_only(attr):
    """Whether a run under this POLYGON_ATTR hides its back faces; None is the
    world draw path's own setting, which does."""
    return attr is None or (attr >> 6) & 3 == 2


def polygon_alpha(attr):
    """The alpha of a POLYGON_ATTR word, 1 to 31. Zero is wireframe, which no
    held list asks for; None is a list that wrote none, drawn opaque."""
    alpha = OPAQUE_ALPHA if attr is None else (attr >> 16) & 31
    return alpha or OPAQUE_ALPHA


@dataclass(frozen=True)
class WorldPageScene:
    """world_page_scene() result: the scene and what it bound or left."""
    scene: object
    bound: int
    unbound: int
    before_texcoord: int
    world_groups: int
    unplaced_groups: int
    wrap_conflicts: int


def world_page_scene(geometry, name='DS world list', *, world=False):
    """A scene of decode_directory() groups wearing their selected pages.

    Each triangle whose completion state passes world_context()'s rule
    (authored TEXIMAGE_PARAM, no conflicting authored PLTT_BASE, format 5,
    authored-UV mode) and whose three vertices follow a TEXCOORD in their
    record gets the material page_label(...) and UVs divided by that page's
    dimensions. A vertex shared by pages of different sizes is duplicated
    rather than given one wrong normalization. Other triangles keep no
    material. ``material_wrap`` names each material's wrap; a page used with
    two wrap settings is left unbound (counted in wrap_conflicts) rather
    than one setting hiding the other. Placement: with world=True (a track l1.lst), groups of records
    without matrix commands share one frame, the game's own world in meters
    (model.dstrack), worked into the vertices; every other group, and every
    group when world is False, keeps the list's numbers and is labeled unplaced.
    """
    used={}
    for item in geometry.lists:
        for texture,palette in item.triangle_texture_states:
            if texture is None:continue
            try:page=_page(texture)
            except ValueError:continue
            key=page_label(page[2],page[0],page[1],palette or 0,polygon_alpha(getattr(item,'polygon_attr',None)))
            used.setdefault(key,set()).add(wrap_modes(texture))
    conflicts={k for k,v in used.items() if len(v)>1}
    scene=Scene(name=name);bound=unbound=early=placed=loose=0;wraps={}
    for item in geometry.lists:
        mesh=item.mesh;materials=[];material_index={};remap={}
        alpha=polygon_alpha(getattr(item,'polygon_attr',None))
        vertices=[];normals=[];colors=[];uvs=[];triangles=[]
        written=getattr(item,'triangle_uv_written',None) or (True,)*len(mesh.triangles)
        for triangle,(texture,palette),ok in zip(mesh.triangles,item.triangle_texture_states,written):
            page=None
            if mesh.uvs and ok and texture is not None and palette in (None,WORLD_PALETTE_BASE):
                try:page=_page(texture)
                except ValueError:page=None
            if mesh.uvs and texture is not None and not ok:early+=1
            if page and page_label(page[2],page[0],page[1],palette or 0,alpha) in conflicts:page=None
            refs=[]
            for vertex in (triangle.a,triangle.b,triangle.c):
                key=(vertex,page[:2] if page else None)
                if key not in remap:
                    remap[key]=len(vertices);vertices.append(mesh.vertices[vertex])
                    if mesh.normals:normals.append(mesh.normals[vertex])
                    if mesh.colors:colors.append(mesh.colors[vertex])
                    u,v=mesh.uvs[0][vertex] if mesh.uvs else (0.,0.)
                    uvs.append((u/page[0],v/page[1]) if page else (u,v))
                refs.append(remap[key])
            if page:
                label=page_label(page[2],page[0],page[1],palette or 0,alpha)
                wraps.setdefault(label,wrap_modes(texture))
                if label not in material_index:
                    material_index[label]=len(materials);materials.append(label)
                triangles.append(Triangle(*refs,material_index[label]));bound+=1
            else:
                triangles.append(Triangle(*refs,None));unbound+=1
        out=Mesh(name=mesh.name,vertices=vertices,triangles=triangles,normals=normals,
                 uvs=[uvs] if mesh.uvs else [],colors=colors,materials=materials,
                 color_unity=COLOR_UNITY if colors else None)
        shared=world and not getattr(item,'matrix_commands',0)
        if shared:
            out.vertices=[dstrack.from_decoded(v) for v in vertices]
            if front_faces_only(getattr(item,'polygon_attr',None)):out.draw_state=FRONT_FACES
        index=scene.add_mesh(out)
        placed+=shared;loose+=not shared
        scene.place(index,label=mesh.name,extras={'srcsdk.group':'DS shared world frame' if shared else 'unplaced DS geometry'})
    setattr(scene,WRAP_ATTRIBUTE,wraps)
    return WorldPageScene(scene,bound,unbound,early,placed,loose,len(conflicts))


def project_world_polygon(polygon, clip_matrix, *, far_clip=WORLD_FAR_CLIP):
    """Explicit frame matrix to native clip-space words, then DS clipping.

    clip_matrix is the frame's 4x4 hardware clip matrix (rows of signed
    20.12 words). The same matrix applies to every world record. Returns
    model.dsclip vertices; an empty tuple means the polygon is rejected.
    """
    from .dsclip import clip_projected_polygon
    rows=tuple(tuple(row) for row in clip_matrix)
    if len(rows)!=4 or any(len(row)!=4 or any(type(v) is not int for v in row) for row in rows):
        raise ValueError('DS clip matrix requires four rows of four integers')
    primitive=getattr(polygon,'primitive',polygon)
    points=[]
    for x,y,z in primitive.positions:
        raw=(x,y,z,4096)
        points.append(tuple(sum(raw[i]*rows[i][j] for i in range(4))>>12 for j in range(4)))
    return clip_projected_polygon(points,primitive.uvs,far_clip=far_clip)
