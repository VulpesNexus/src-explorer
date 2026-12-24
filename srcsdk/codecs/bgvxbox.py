"""Xbox B3/Revenge vehicle render adapter; no PS2 DMA or writer claims.

Measured over all 1008 held Xbox BGV/BTV files (2026-10-08): objects
are 16 bytes plus 28 bytes per mesh; shared vertices are position3f,
NORMPACKED3, UV2f (24 bytes). B3 LODs add a 112-byte prefix and
Revenge a 96-byte prefix. Index pointers are mesh-relative; the shared
vertex pointer is LOD-relative. Untyped GPU/rig fields remain raw.
"""
import hashlib
import math
import struct

from . import bgvmodel as shared
from ..model import mesh as mesh_mod, xboxmesh

OBJECT_SIZE = 16
MESH_SIZE = 28
VERTEX_STRIDE = xboxmesh.WORLD_STRIDE
PREFIXES = {shared.GEN2: (112, 76), shared.GEN3: (96, 52)}


class XboxMesh(shared.VehicleMesh):
    __slots__ = ('index_count', 'index_offset', 'opacity_raw', 'unused_raw')


class XboxObject(shared.VehicleObject):
    __slots__ = ('unused_raw',)

    def extent(self):
        return OBJECT_SIZE + MESH_SIZE * self.num_meshes


class XboxLod(shared.VehicleLod):
    __slots__ = ('vertex_offset', 'render_prefix_raw', 'intact')


def read_lods(model):
    """Return decoded Xbox LODs, or None when this is not the measured layout.

    This is an all-declared-slot structural gate: an unreadable occupied slot
    does not become a quietly absent part. PS2 and PSP are rejected before
    interpreting their payload as Xbox vertices. No platform path hint is used.
    """
    if model.endian != '<' or model.family not in PREFIXES:
        return None
    prefix, vertex_field = PREFIXES[model.family]
    parts, wheels = (6, 3) if model.family == shared.GEN2 else (8, 3)
    slot_count = 18 if model.family == shared.GEN2 else 12
    b = model.payload
    lods = []
    try:
        for level, base in enumerate(model.lod_offsets):
            if not base:
                lods.append(None)
                continue
            if base + prefix > len(b):
                return None
            slots = struct.unpack_from('<%dI' % slot_count, b, base)
            occupied = sorted(set(base + s for s in slots if s))
            if not occupied or occupied[0] != base + prefix:
                return None
            objects = {}
            for offset in occupied:
                if offset + OBJECT_SIZE > len(b):
                    return None
                count, glass = struct.unpack_from('<bb', b, offset)
                relative = struct.unpack_from('<I', b, offset + 4)[0]
                if not 1 <= count <= 64 or not -1 <= glass < count or relative != OBJECT_SIZE:
                    return None
                if offset + OBJECT_SIZE + MESH_SIZE * count > len(b):
                    return None
                objects[offset] = (count, glass)
            if any(a + OBJECT_SIZE + MESH_SIZE * objects[a][0] != c
                   for a, c in zip(occupied, occupied[1:])):
                return None
            vertex_rel = struct.unpack_from('<I', b, base + vertex_field)[0]
            if not vertex_rel or base + vertex_rel + VERTEX_STRIDE > len(b):
                return None
            lod = XboxLod(level, base, parts, wheels, 8 if model.family == shared.GEN2 else 0)
            lod.slots = list(slots)
            lod.vertex_offset = base + vertex_rel
            lod.render_prefix_raw = b[base + 4 * slot_count:base + prefix]
            lod.intact = None
            for ordinal, relative in enumerate(slots):
                if not relative:
                    continue
                offset = base + relative
                role = 'body' if ordinal == 0 else ('bodypart' if ordinal <= parts else ('wheel' if ordinal <= parts + wheels else 'debris'))
                slot = 0 if ordinal == 0 else (ordinal - 1 if ordinal <= parts else (ordinal - 1 - parts if ordinal <= parts + wheels else ordinal - 1 - parts - wheels))
                obj = XboxObject(role, slot, offset)
                obj.num_meshes, obj.glass_mesh_index = objects[offset]
                obj.normal_shift_raw = struct.unpack_from('<I', b, offset + 8)[0]
                obj.unused_raw = b[offset + 2:offset + 4] + b[offset + 12:offset + 16]
                for index in range(obj.num_meshes):
                    at = offset + OBJECT_SIZE + MESH_SIZE * index
                    mesh = XboxMesh(index, at)
                    mesh.opacity_raw = struct.unpack_from('<2f', b, at + 4)
                    mesh.index_offset = at + struct.unpack_from('<I', b, at + 12)[0]
                    mesh.index_count = struct.unpack_from('<H', b, at + 16)[0]
                    if not mesh.index_count or mesh.index_offset + 2 * mesh.index_count > len(b):
                        return None
                    flags = struct.unpack_from('<I', b, at + 24)[0]
                    mesh.flags = flags & 0xffff
                    mesh.texture_index = (flags >> 16) & 0xff
                    # Keep the native float opacity; no guessed byte conversion.
                    mesh.alpha = mesh.source_opacity = mesh.current_opacity = None
                    mesh.shininess = None
                    mesh.unused_raw = b[at:at + 4] + b[at + 18:at + 24] + b[at + 27:at + 28]
                    mesh.render_first = mesh.index_offset
                    mesh.render_rest = 0
                    indices = struct.unpack_from('<%dH' % mesh.index_count, b, mesh.index_offset)
                    if lod.vertex_offset + (max(indices) + 1) * VERTEX_STRIDE > len(b):
                        return None
                    # Accept only finite used positions/UVs; no silent partial scene.
                    for vertex_index in set(indices):
                        vertex_at = lod.vertex_offset + vertex_index * VERTEX_STRIDE
                        values = struct.unpack_from('<3f', b, vertex_at) + struct.unpack_from('<2f', b, vertex_at + 16)
                        if not all(math.isfinite(v) for v in values):
                            return None
                    obj.meshes.append(mesh)
                if role == 'body':
                    lod.body = obj
                elif role == 'bodypart':
                    lod.body_parts[slot] = obj
                elif role == 'wheel':
                    lod.wheels[slot] = obj
                else:
                    lod.debris[slot] = obj
            if model.family == shared.GEN2:
                lod.intact = _intact(model, lod)
                if lod.intact is None:
                    return None
            lods.append(lod)
    except (struct.error, IndexError):
        return None
    return lods if any(l is not None for l in lods) else None


def geometry(model, lod, obj, mesh):
    """One indexed draw with a compact copy of its referenced shared vertices.

    Reuse the proven B2 Xbox normal and strip semantics; material and object
    identity come from the vehicle records. Invalid used positions refuse the
    draw rather than discarding triangles or fabricating coordinates.
    """
    b = model.payload
    indices = struct.unpack_from('<%dH' % mesh.index_count, b, mesh.index_offset)
    used = sorted(set(indices))
    remap = {old: new for new, old in enumerate(used)}
    vertices, normals, uv = [], [], []
    for index in used:
        at = lod.vertex_offset + index * VERTEX_STRIDE
        position = struct.unpack_from('<3f', b, at)
        if not all(math.isfinite(x) for x in position):
            raise ValueError('Xbox draw indexes a non-finite position')
        vertices.append(position)
        normals.append(xboxmesh.unpack_normal(struct.unpack_from('<I', b, at + 12)[0]))
        uv.append(struct.unpack_from('<2f', b, at + 16))
    tri = xboxmesh.strip_triangles([remap[i] for i in indices], len(used))
    name = 'lod%d/%s/mesh%d' % (lod.level, obj.label, mesh.index)
    return mesh_mod.Mesh(name=name, vertices=vertices, normals=normals,
                         uvs=[uv], materials=[shared.texture_slot_name(mesh.texture_index)],
                         triangles=[mesh_mod.Triangle(*t, 0) for t in tri])


def model_scene(model, lods=None):
    """Shared vehicle scene/placements over the Xbox render encoding.

    Damage buffers and native texture decoding are still capability gaps.
    The scene exports base geometry, normals, UVs, mesh roles and placements.
    """
    scene = mesh_mod.Scene(name='vehicle')
    for lod in model.populated_lods:
        if lods is not None and lod.level not in lods:
            continue
        for obj in lod.objects():
            if obj.role == 'debris':
                continue  # aux crash placement consumer is not decoded
            placements = shared.placements_for(model, obj)
            if not placements:
                continue
            for mesh in obj.meshes:
                geo = geometry(model, lod, obj, mesh)
                index = scene.add_mesh(geo)
                identity = shared._mesh_tag(lod.level, obj.role, obj.slot, mesh)
                identity['srcsdk.render_encoding'] = 'xbox-indexed24'
                identity['srcsdk.source_sha256'] = hashlib.sha256(model.payload).hexdigest()
                identity['native_opacity'] = list(mesh.opacity_raw)
                for group, slot, transform in placements:
                    scene.place(index, transform, label=geo.name,
                                extras=shared._placement_tag(group, slot, model),
                                mesh_extras=identity)
    return scene


def _intact(model, lod):
    """Embedded one-piece intact alternative, at B3 LOD+0x60.

    Consumer-traced by reB3 FUN_000303D0/FUN_00031E10; it is a draw
    alternative, not another surface to superimpose on the assembled panels.
    """
    b = model.payload
    offset = lod.offset + 96
    count, glass = struct.unpack_from('<bb', b, offset)
    relative = struct.unpack_from('<I', b, offset + 4)[0]
    if not 1 <= count <= 64 or not -1 <= glass < count:
        return None
    start = offset + relative
    if start + MESH_SIZE * count > len(b):
        return None
    obj = XboxObject('intact', 0, offset)
    obj.num_meshes, obj.glass_mesh_index = count, glass
    obj.normal_shift_raw = struct.unpack_from('<I', b, offset + 8)[0]
    obj.unused_raw = b[offset + 2:offset + 4] + b[offset + 12:offset + 16]
    for index in range(count):
        at = start + MESH_SIZE * index
        mesh = XboxMesh(index, at)
        mesh.opacity_raw = struct.unpack_from('<2f', b, at + 4)
        mesh.index_offset = at + struct.unpack_from('<I', b, at + 12)[0]
        mesh.index_count = struct.unpack_from('<H', b, at + 16)[0]
        if not mesh.index_count or mesh.index_offset + 2 * mesh.index_count > len(b):
            return None
        mesh.flags = struct.unpack_from('<H', b, at + 24)[0]
        mesh.texture_index = b[at + 26]
        mesh.alpha = mesh.source_opacity = mesh.current_opacity = mesh.shininess = None
        mesh.unused_raw = b[at:at + 4] + b[at + 18:at + 24] + b[at + 27:at + 28]
        mesh.render_first, mesh.render_rest = mesh.index_offset, 0
        indices = struct.unpack_from('<%dH' % mesh.index_count, b, mesh.index_offset)
        if lod.vertex_offset + (max(indices) + 1) * VERTEX_STRIDE > len(b):
            return None
        for vertex_index in set(indices):
            at_vertex = lod.vertex_offset + vertex_index * VERTEX_STRIDE
            values = struct.unpack_from('<3f', b, at_vertex) + struct.unpack_from('<2f', b, at_vertex + 16)
            if not all(math.isfinite(v) for v in values):
                return None
        obj.meshes.append(mesh)
    return obj


def intact_scene(model, lods=None):
    """The B3 Xbox undamaged whole-car draw alternative, without panels doubled.

    Wheel placements remain shared; the intact object is drawn at the frame
    identity, exactly as the documented consumer. Debris remains unattached.
    """
    scene = mesh_mod.Scene(name='vehicle-intact')
    for lod in model.populated_lods:
        if lods is not None and lod.level not in lods:
            continue
        if lod.intact is None:
            continue
        objects = [lod.intact] + [o for o in lod.wheels if o is not None]
        for obj in objects:
            placements = ([('intact', 0, None)] if obj.role == 'intact'
                          else shared.placements_for(model, obj))
            for mesh in obj.meshes:
                geo = geometry(model, lod, obj, mesh)
                index = scene.add_mesh(geo)
                for group, slot, transform in placements:
                    scene.place(index, transform, label=geo.name,
                                extras={'srcsdk.draw_variant': 'intact'},
                                mesh_extras=dict(shared._mesh_tag(lod.level, obj.role, obj.slot, mesh),
                                                 **{'srcsdk.render_encoding': 'xbox-indexed24',
                                                    'srcsdk.source_sha256': hashlib.sha256(model.payload).hexdigest()}))
    return scene
