"""PSP vehicle render adapter: shared Gen2 semantics, two measured records.

Legends prototype BOOT.BIN's LOD fixup at 0x5185c walks 1+6+3+8
record-relative slots. Object fixup at 0x52c88 walks 96-byte meshes;
retail Dominator's object spacing is 112 bytes. The draw consumer at
0x53bac applies origin/scale and emits VTYPE 0x122 or 0x14322.
This is a read adapter. It does not authorize the PS2 writer on PSP.
"""
import math
import struct
from ..model import mesh as geometry

class PspError(ValueError):
    pass


def _span(p, off, size):
    if off < 0 or size < 0 or off + size > len(p):
        raise PspError("PSP vehicle record or render stream exceeds payload")


def _u(p, off):
    _span(p, off, 4)
    return struct.unpack_from("<I", p, off)[0]


def _pointer(p, base, field, size=1):
    relative = _u(p, base + field)
    if not relative:
        return 0
    off = base + relative
    _span(p, off, size)
    return off


def _layout(model):
    p = model.payload
    if model.endian != "<" or model.version != 0x17:
        raise PspError("PSP vehicle adapter requires little-endian version 0x17")
    scores = []
    for stride in (96, 112):
        try:
            objects = []
            for level, lod in enumerate(model.lod_offsets):
                if not lod:
                    continue
                _span(p, lod, 304)
                slots = struct.unpack_from("<18I", p, lod)
                populated = sorted(set(lod + r for r in slots if r))
                if not populated or populated[0] != lod + 304:
                    raise PspError("PSP LOD first object is not at +304")
                for a, b in zip(populated, populated[1:]):
                    n = p[a]
                    if not 1 <= n <= 64 or a + 16 + stride * n != b:
                        raise PspError("PSP object/mesh records do not tile")
                for slot, rel in enumerate(slots):
                    if not rel:
                        continue
                    off = lod + rel
                    _span(p, off, 16)
                    n = p[off]
                    if not 1 <= n <= 64 or _u(p, off + 4) != 16:
                        raise PspError("PSP object does not declare its inline mesh array")
                    _span(p, off + 16, stride * n)
                    for k in range(n):
                        _read_mesh(p, off+16+k*stride, stride)
                    objects.append((level, slot, off, n))
            if not objects:
                raise PspError("PSP vehicle has no object records")
            scores.append((stride, objects))
        except (PspError, IndexError, struct.error):
            continue
    if len(scores) == 2 and scores[0][1] == scores[1][1] and all(o[3] == 1 for o in scores[0][1]):
        return 0, scores[0][1]
    if len(scores) != 1:
        raise PspError("PSP record layout is absent or ambiguous")
    return scores[0]


def parse_lods(model):
    """Attach a verified PSP directory, returning False on other render layouts."""
    try:
        stride, objects = _layout(model)
        decoded = []
        for level, slot, off, n in objects:
            role = "body" if slot == 0 else "bodypart" if slot < 7 else "wheel" if slot < 10 else "debris"
            index = 0 if slot == 0 else slot - (1 if slot < 7 else 7 if slot < 10 else 10)
            records = []
            for k in range(n):
                m = off + 16 + k * (stride or 96)
                records.append(_read_mesh(model.payload, m, stride))
            decoded.append(dict(level=level, role=role, slot=index, offset=off,
                                glass_index=struct.unpack_from("b", model.payload, off+1)[0], meshes=records))
        model.platform_vehicle = dict(platform="psp", mesh_stride=stride, objects=decoded)
        _publish_lods(model, decoded)
        model.objects_refused = None
        model.render_encoding = "psp-ge"
        return True
    except (PspError, IndexError, struct.error) as exc:
        model.psp_refusal = str(exc)
        return False


def _read_mesh(p, m, stride):
    count, vertices, commands = _u(p,m+56), _pointer(p,m,52), _pointer(p,m,68)
    primcount = _u(p,m+72)
    if (count and not vertices) or (primcount and not commands):
        raise PspError("PSP declared render stream pointer is absent")
    _span(p, vertices, 14 * count)
    _span(p, commands, 4 * primcount)
    prims = [_u(p, commands+4*i) for i in range(primcount)]
    weighted_only = bool(count and not primcount and _u(p,m+12))
    if (count == 0 and primcount == 0) or weighted_only:
        prims = [0x0B000000]
    if not prims or prims[-1] != 0x0B000000 or any(w >> 16 != 0x0404 for w in prims[:-1]):
        raise PspError("PSP mesh does not declare bounded triangle strips and RETURN")
    if not weighted_only and sum(w & 0xffff for w in prims[:-1]) != count:
        raise PspError("PSP primitive vertex counts disagree with the mesh")
    origin = struct.unpack_from("<3f",p,m+16)
    scale = struct.unpack_from("<3f",p,m+32)
    if not all(math.isfinite(v) for v in origin+scale):
        raise PspError("PSP mesh transform is nonfinite")
    batches = _u(p,m+12)
    batch_vertices = _pointer(p,m,48,4*batches)
    batch_counts = _pointer(p,m,60,2*batches)
    if batches > len(p)//20 or (batches and not all((batch_vertices,batch_counts))):
        raise PspError("PSP skin batch directory exceeds payload")
    weight_count = 6
    if weighted_only:
        # Superseded Legends OLD records retain eight-weight GE vertices.
        # The complete static attribute population is an independent byte oracle.
        static_attributes = {p[vertices+14*i:vertices+14*i+14] for i in range(count)}
        candidates = []
        for arity in (6,8):
            try:
                attributes = set()
                for b in range(batches):
                    n=struct.unpack_from("<H",p,batch_counts+2*b)[0]
                    start=m+_u(p,batch_vertices+4*b)
                    _span(p,start,(14+arity)*n)
                    attributes.update(p[start+(14+arity)*i+arity:start+(14+arity)*i+arity+14] for i in range(n))
                if static_attributes <= attributes:
                    candidates.append(arity)
            except PspError:
                continue
        if len(candidates) != 1:
            raise PspError("PSP weighted-only vertex arity lacks a unique static-attribute witness")
        weight_count = candidates[0]
    batch_bones = _pointer(p,m,64,weight_count*batches)
    if batches and not batch_bones:
        raise PspError("PSP skin palette directory is absent")
    for b in range(batches):
        n=struct.unpack_from("<H",p,batch_counts+2*b)[0]
        relative=_u(p,batch_vertices+4*b)
        if n and not relative:
            raise PspError("PSP declared weighted stream pointer is absent")
        start=m+relative
        _span(p,start,(14+weight_count)*n)
        palette=p[batch_bones+weight_count*b:batch_bones+weight_count*b+weight_count]
        if any(k>20 for k in palette):
            raise PspError("PSP skin palette indexes outside the twenty-bone rig")
    flags_off = 92 if stride in (0,96) else 96
    # A vehicle whose every object has one mesh fits both record sizes. The two
    # places its texture index can be in agree on all 136 such records of the
    # retail and demo discs (2026-12-23), so the file does say it.
    texture = p[m+flags_off+2] if stride or p[m+94] == p[m+98] else -1
    return dict(offset=m, origin=origin, scale=scale, vertex_offset=vertices,
                count=count, commands=prims[:-1], weighted_only=weighted_only, flags=struct.unpack_from("<H",p,m+flags_off)[0] if stride else None,
                texture_index=texture, batch_count=batches, batch_vertices=batch_vertices, batch_counts=batch_counts,
                batch_bones=batch_bones, weight_count=weight_count)


def _vertex(p, off, scale, origin, weight_bytes=0):
    uv = struct.unpack_from("<2H", p, off+weight_bytes)
    normal = struct.unpack_from("3b", p, off+weight_bytes+4)
    pos = struct.unpack_from("<3h",p,off+weight_bytes+8)
    return (tuple(pos[i]/32768.0*scale[i]+origin[i] for i in range(3)),
            tuple(v/32768.0 for v in uv), tuple(v/128.0 for v in normal))


def scene(model, lods=None, wheel_variant=0):
    """Decode bind-pose vehicle geometry; preserve PSP source identities as read-only."""
    from . import bgvmodel
    vehicle = getattr(model, "platform_vehicle", None)
    if not vehicle or vehicle.get("platform") != "psp":
        return geometry.Scene("PSP vehicle")
    p = model.payload
    out = geometry.Scene("PSP vehicle")
    levels = set(lods) if lods is not None else {max({o["level"] for o in vehicle["objects"]}, key=lambda level: (triangle_count(model, level), level))}
    if not levels or levels == {None}:
        levels = {min(o["level"] for o in vehicle["objects"])}
    for obj in vehicle["objects"]:
        if obj["role"] == "debris" or (obj["role"] == "wheel" and obj["slot"] != wheel_variant):
            continue
        if obj["level"] not in levels:
            continue
        for mi, record in enumerate(obj["meshes"]):
            vertices, uvs, normals, triangles = [], [], [], []
            for i in range(record["count"]):
                pos, uv, normal = _vertex(p,record["vertex_offset"]+14*i,record["scale"],record["origin"])
                vertices.append(pos); uvs.append(uv); normals.append(normal)
            # Static bind-pose stream is an independent object-space witness.
            # Runtime palettes index deformation matrices, not bind placements.
            # Applying maMainBoneMatrices alone would rotate the body twice.
            cursor=0
            for word in record["commands"]:
                n=word&0xffff
                for i in range(2,n):
                    a,b,c=cursor+i-2,cursor+i-1,cursor+i
                    triangles.append(geometry.Triangle(b,a,c,0) if i&1 else geometry.Triangle(a,b,c,0))
                cursor+=n
            if record["weighted_only"]:
                vertices, uvs, normals, triangles = [], [], [], []
                for b in range(record["batch_count"]):
                    n=struct.unpack_from("<H",p,record["batch_counts"]+2*b)[0]
                    start=record["offset"]+_u(p,record["batch_vertices"]+4*b)
                    cursor=len(vertices)
                    for j in range(n):
                        at=start+j*(14+record["weight_count"])
                        pos,uv,normal=_vertex(p,at,record["scale"],record["origin"],record["weight_count"])
                        weight=sum(p[at:at+record["weight_count"]])/128.0
                        vertices.append(tuple((pos[i]-record["origin"][i])*weight+record["origin"][i] for i in range(3)))
                        uvs.append(uv);normals.append(tuple(v*weight for v in normal))
                    for i in range(2,n):
                        a,bb,c=cursor+i-2,cursor+i-1,cursor+i
                        triangles.append(geometry.Triangle(bb,a,c,0) if i&1 else geometry.Triangle(a,bb,c,0))
            if not all(math.isfinite(v) for row in vertices+normals+uvs for v in row):
                raise PspError("PSP decoded vertex is nonfinite")
            geo=geometry.Mesh("lod%d/%s%d/mesh%d"%(obj["level"],obj["role"],obj["slot"],mi),vertices,triangles,
                              normals=normals,uvs=[uvs])
            geo.materials=[bgvmodel.texture_slot_name(record["texture_index"])]
            mesh_index=out.add_mesh(geo)
            placements=([bgvmodel._matrix(p,"<",2944+64*i) for i in range(model.num_wheels)]
                        if obj["role"]=="wheel" else
                        [model.body_part_matrices[obj["slot"]]] if obj["role"]=="bodypart" and obj["slot"]<len(model.body_part_matrices) else [None])
            for transform in placements:
                if transform is not None and not all(math.isfinite(v) for v in transform):
                    raise PspError("PSP placement matrix is nonfinite")
                out.place(mesh_index,transform,label=geo.name,extras={"srcsdk.platform":"psp","srcsdk.read_only":True})
    return out


def object_scene(model, obj):
    """Read one local object, including auxiliary wheel/debris populations."""
    from types import SimpleNamespace
    directory = getattr(model, "platform_vehicle", {})
    source = next((o for o in directory.get("objects", []) if o["offset"] == obj.offset), None)
    if source is None:
        return geometry.Scene("PSP object")
    local = dict(source, role="body", slot=0)
    view = SimpleNamespace(payload=model.payload, platform_vehicle=dict(platform="psp", objects=[local]),
                           body_part_matrices=[], num_wheels=0)
    out = scene(view, lods=[source["level"]], wheel_variant=None)
    for mesh in out.meshes:
        mesh.name = mesh.name.replace("body0", source["role"]+str(source["slot"]))
    return out


def _publish_lods(model, decoded):
    from . import bgvmodel
    model.lods = [None] * len(model.lod_offsets)
    for source in decoded:
        level = source["level"]
        lod = model.lods[level]
        if lod is None:
            lod = bgvmodel.VehicleLod(level, model.lod_offsets[level], 6, 3, 8)
            lod.slots = list(struct.unpack_from("<18I",model.payload,lod.offset))
            model.lods[level] = lod
        obj = PspObject(source["role"],source["slot"],source["offset"])
        obj.num_meshes=len(source["meshes"])
        obj.glass_mesh_index=source["glass_index"]
        obj.platform_record_size=16
        obj.normal_shift_raw=0
        for i, record in enumerate(source["meshes"]):
            m=PspMesh(i,record["offset"])
            m.flags=record["flags"]; m.texture_index=record["texture_index"]
            m.platform_record_size=model.platform_vehicle["mesh_stride"] or None
            m.psp_record=record
            obj.meshes.append(m)
        if obj.role=="body": lod.body=obj
        elif obj.role=="bodypart": lod.body_parts[obj.slot]=obj
        elif obj.role=="wheel": lod.wheels[obj.slot]=obj
        else: lod.debris[obj.slot]=obj


def triangle_count(model, level):
    return sum(sum(max(0,struct.unpack_from("<H",model.payload,record["batch_counts"]+2*b)[0]-2) for b in range(record["batch_count"])) if record["weighted_only"] else sum(max(0,(w & 0xffff)-2) for w in record["commands"])
               for obj in model.platform_vehicle["objects"] if obj["level"]==level
               for record in obj["meshes"])


from .bgvmodel import VehicleObject, VehicleMesh

class PspObject(VehicleObject):
    __slots__ = ("platform_record_size",)
    def extent(self):
        stride = self.meshes[0].platform_record_size if self.meshes else 0
        return 16 + (stride or 96) * self.num_meshes

class PspMesh(VehicleMesh):
    __slots__ = ("platform_record_size", "psp_record")
    def __init__(self, index, offset):
        super().__init__(index, offset)
        self.render_first=self.render_rest=0
        self.alpha=self.source_opacity=self.current_opacity=None
        self.shininess=None


def authoring_scene(model):
    """Independent source-bound GE streams for bounded position/UV return."""
    from .bgvpspwrite import authoring_scene as build_scene
    return build_scene(model)
