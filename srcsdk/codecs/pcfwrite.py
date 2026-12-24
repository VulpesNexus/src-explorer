"""Fixed-topology Burnout 1 position edits: PS2 DMA payloads and GameCube GX arrays.

The header and GPU program remain source-owned. Existing model/physics bounds,
wheel placements, damage, normals, materials, tags and pixels are carried.
Changed body positions must stay inside the declared model box. This is a
substituting writer, not a new-car generator or runtime certification.

PS2 and GameCube share one semantic plan: mesh identities, the body/body-LOD
rule, the model box, the face-corner join, and the read-back. Only the native
encoding differs. GameCube (`GcPlan`) writes the compact GX arrays in place:
s16 positions/4096 and s16 UVs/1024, big-endian, addressed through the GX
index tuples `rwgcinstance.Entry.faces()` returns; array sizes, index lists
and commands never change. GameCube texture coordinates are editable too
(any role); PS2's route still carries them.
"""
import math
import struct

from . import pcf
from ..model import dmaencode, gxslots, ps2mesh, rwgcinstance, worldedit

BODY_ROLES = ('body', 'body_lod')


class NotWritable(ValueError):
    pass


def key(item):
    return item.group, item.atomic_index, item.mesh_index


def writable(car):
    if car.platform == 'gc':
        return _gc_writable(car)
    if car.platform != 'ps2' or car.endian != '<':
        return False, 'Burnout 1 GameCube native render data has no position writer.'
    if not car.resolved or not car.decoded():
        return False, 'The car has no resolved PS2 render geometry.'
    if len(car.decoded()) != len(car.meshes) or any(
            not m.block.terminated or m.block.unresolved or m.block.consumed > m.block.size
            for m in car.decoded()):
        return False, 'Every source PS2 resource and DMA reference must resolve completely.'
    return True, ''


def mesh_of(car, item):
    return ps2mesh.build_mesh(car.blob, item.block, car.endian,
                             name=item.label(), colour_carries_adc=False,
                             lit=True)


def _move_stitches(mesh, points):
    """Take every vertex no face uses along with the one it repeats.

    A strip is stitched by sending a vertex twice, and the second copy belongs
    to no face. All 7,860 of them on the cars of seven PlayStation 2 builds sit
    exactly on a vertex that does. Left behind, the empty triangle between the
    two copies would open and the game would draw it.
    """
    used = {i for t in mesh.triangles for i in (t.a, t.b, t.c)}
    copies = {}
    for i in used:
        copies.setdefault(tuple(mesh.vertices[i][:3]), []).append(i)
    for i, vertex in enumerate(mesh.vertices):
        here = copies.get(tuple(vertex[:3])) if i not in used else None
        if here:
            points[i] = points[min(here, key=lambda k: abs(k - i))]
    return points


def _structural_intervals(car):
    """Declared non-GPU owners; an external REF cannot authorize corrupting them."""
    sizes = {'clump': 32, 'clump_lod': 32, 'tags': pcf.POSITION_TAG_SIZE,
             'corona_tags': pcf.CORONA_TAG_SIZE, 'sub_bbox': pcf.BBOX_TAG_SIZE,
             'shiny': pcf.MATERIAL_SIZE, 'shiny_coloured': pcf.MATERIAL_SIZE,
             'glass': pcf.MATERIAL_SIZE}
    out = [(0, pcf.HEADER_SIZE)]
    for name, pointer in car.pointers.items():
        at = car.offset_of(pointer)
        size = 112 if name in pcf.ATOMIC_SLOTS else sizes.get(name, 0)
        if at is not None and size:
            out.append((at, at + size))
    for role, atomic, geometry in car.atomic_roles:
        if geometry is not None:
            out.append((geometry, geometry + 80))
    for at in car.materials:
        out.append((at, at + pcf.MATERIAL_SIZE))
        texture = car.offset_of(struct.unpack_from(car.endian+'I',car.blob,at)[0])
        if texture is None or texture + pcf.TEXTURE_SIZE > len(car.blob):
            continue
        out.append((texture, texture + pcf.TEXTURE_SIZE))
        raster = car.offset_of(struct.unpack_from(car.endian+'I',car.blob,texture)[0])
        if raster is None or raster + 52 > len(car.blob):
            continue
        out.append((raster, raster + 52))
        pixels, palette = struct.unpack_from(car.endian+'2I',car.blob,raster+4)
        w,h,depth = struct.unpack_from(car.endian+'3i',car.blob,raster+12)
        for pointer, size in ((pixels, w*h*depth//8), (palette, (16 if depth==4 else 256)*4)):
            off = car.offset_of(pointer)
            if off is not None and size > 0 and off + size <= len(car.blob):
                out.append((off, off + size))
    return out


class Plan:
    def __new__(cls, car):
        # One entry point for both platforms: callers (pcfreturn, Explorer,
        # emit) ask for a Plan and receive the GameCube encoder for a GC car.
        if cls is Plan and getattr(car, 'platform', None) == 'gc':
            return object.__new__(GcPlan)
        return object.__new__(cls)

    def __init__(self, car):
        ok, why = writable(car)
        if not ok:
            raise NotWritable(why)
        self.car = car
        self.protected = _structural_intervals(car)
        self.payloads = {}
        self.changed = {}
        self.requests = {}

    def set_positions(self, identity, positions):
        identity = tuple(identity)
        found = [m for m in self.car.decoded() if key(m) == identity]
        if len(found) != 1:
            raise NotWritable('The source has no unique render mesh %r.' % (identity,))
        item = found[0]
        mesh = mesh_of(self.car, item)
        if mesh is None:
            raise NotWritable('The mesh could not be decoded.')
        points = [tuple(float(v) for v in p) for p in positions]
        if len(points) != len(mesh.vertices) or any(len(p) != 3 for p in points):
            raise NotWritable('The vertex count is fixed; topology changes are not supported.')
        if any(not math.isfinite(v) for p in points for v in p):
            raise NotWritable('Every authored position must be finite.')
        moved = [i for i, (a, b) in enumerate(zip(mesh.vertices, points))
                 if tuple(a[:3]) != b]
        if moved and item.role not in BODY_ROLES:
            raise NotWritable('Only body and body LOD positions are editable; %s is carried.' % item.role)
        lo, hi = self.car.model_bbox[3:6], self.car.model_bbox[:3]
        for i in moved:
            if any(not lo[k] - 1e-6 <= points[i][k] <= hi[k] + 1e-6 for k in range(3)):
                raise NotWritable('Vertex %d leaves the source model box; collision and bounds are carried.' % i)
        slots = worldedit.verify_map(self.car.blob, item.block, mesh)
        batches = dmaencode.positions(self.car.blob, item.block)
        unpacks = dmaencode.position_unpacks(item.block)
        if len(batches) != len(unpacks) or any(b is None for b in batches):
            raise NotWritable('The position payload encoding is not writable.')
        for i, homes in enumerate(slots):
            for batch, index in homes:
                batches[batch][index] = points[i]
        for unpack, values in zip(unpacks, batches):
            if (unpack.components, unpack.width) == (3, 32):
                data = dmaencode._pack_v3_32(values, unpack)
            elif (unpack.components, unpack.width) == (4, 32):
                data = bytearray(dmaencode._pack_v4_32(values, unpack, self.car.blob))
                # Carry the raw fourth word, including ADC and NaN payload bits.
                for j in range(unpack.num):
                    at = unpack.payload_offset + 16 * j + 12
                    data[16 * j + 12:16 * j + 16] = self.car.blob[at:at + 4]
                data = bytes(data)
            else:
                raise NotWritable('The position payload encoding is not writable.')
            start, end = unpack.payload_offset, unpack.payload_offset + unpack.payload_size
            if len(data) != unpack.payload_size or start < pcf.HEADER_SIZE or end > len(self.car.blob):
                raise NotWritable('The resolved position payload is outside its source allocation.')
            if any(start < z and end > a for a, z in self.protected):
                raise NotWritable('A resolved position payload overlaps a declared structural or texture owner.')
            # Never allow data substitution into any GPU command stream.
            for other in self.car.decoded():
                b = other.block
                if start < b.offset + b.consumed and end > b.offset:
                    # Inline positions are legitimate payload-owned intervals.
                    owned = any(u.payload_offset == start and u.payload_size == len(data)
                                for u in b.unpacks)
                    if not owned:
                        raise NotWritable('A position payload overlaps another command stream.')
            for (a, z), prior in self.payloads.items():
                if start < z and end > a:
                    left, right = max(a, start), min(z, end)
                    if prior[left - a:right - a] != data[left - start:right - start]:
                        raise NotWritable('Aliased source payloads received incompatible positions.')
            self.payloads[(start, end)] = data
        self.requests[identity] = points
        if moved:
            self.changed[identity] = len(moved)
        return self

    def set_corners(self, identity, corners):
        found = [m for m in self.car.decoded() if key(m) == tuple(identity)]
        if len(found) != 1:
            raise NotWritable('The source has no unique render mesh %r.' % (identity,))
        mesh = mesh_of(self.car, found[0])
        points, _moved = worldedit.vertices_from_corners(mesh, corners)
        return self.set_positions(identity, _move_stitches(mesh, points))

    def apply(self):
        out = bytearray(self.car.blob)
        for (start, end), data in sorted(self.payloads.items()):
            out[start:end] = data
        out = bytes(out)
        again = pcf.PcfCodec().parse(out)
        for identity, points in self.requests.items():
            item = next(m for m in again.decoded() if key(m) == identity)
            got = mesh_of(again, item).vertices
            expected = [struct.unpack('<3f', struct.pack('<3f', *p)) for p in points]
            if [tuple(v[:3]) for v in got] != expected:
                raise NotWritable('Reparsed positions disagree with the requested edit.')
        return out, {'changed': [{'group': k[0], 'atomic': k[1], 'mesh': k[2], 'vertices': n}
                                 for k, n in self.changed.items()], 'payloads': len(self.payloads),
                     'bytes_changed': sum(a != b for a, b in zip(self.car.blob, out)),
                     'read_back': len(self.changed), 'of': len(self.changed)}


# -- GameCube: compact GX arrays ----------------------------------------------
GC_POSITION_SCALE = 4096.
GC_UV_SCALE = 1024.
GC_POSITION_ARRAY = 48
GC_UV_ARRAY = 60


def _gc_writable(car):
    if car.endian != '>':
        return False, 'A Burnout 1 GameCube car is big-endian.'
    if not car.resolved or not car.native_geometries or not car.decoded():
        return False, 'The car has no resolved GameCube native geometry.'
    if car.read_refusals:
        return False, car.read_refusals[0]
    if len(car.decoded()) != len(car.meshes) or any(m.native is None for m in car.decoded()):
        return False, 'Every GameCube mesh must be owned by a decoded native geometry.'
    return True, ''


def _array(geometry, delta):
    found = [(at, size) for at, size, kind in geometry.arrays if kind == delta]
    return found[0] if found else (None, 0)


def _to_car(transform, point):
    """A mesh-local point in car space through the atomic's composed frame."""
    if not transform:
        return point
    t = transform
    return tuple(point[0] * t[k] + point[1] * t[3 + k] + point[2] * t[6 + k] + t[9 + k]
                 for k in range(3))


def _uvs_from_corners(mesh, uvs):
    return gxslots.uvs_from_corners(mesh, uvs, NotWritable)


class GcPlan(Plan):
    """GameCube native encoder behind the shared Burnout 1 semantic plan.

    Every written value is a whole GX array slot: three s16 for a position,
    two for a UV. Slots are claimed by absolute offset, so two meshes (or two
    atomics) sharing one native slot must agree, and a mesh nobody asked to
    change is verified unchanged after the write. Normals are carried, exactly
    as the PS2 route carries them. Out-of-range values refuse; nothing clamps.
    """

    def __init__(self, car):
        ok, why = writable(car)
        if not ok:
            raise NotWritable(why)
        self.car = car
        self.writer = gxslots.SlotWriter(car.blob, NotWritable)
        self.claims = self.writer.claims
        self.payloads = self.claims
        self.changed = {}
        self.requests = {}

    def _item(self, identity):
        found = [m for m in self.car.decoded() if key(m) == tuple(identity)]
        if len(found) != 1:
            raise NotWritable('The source has no unique render mesh %r.' % (tuple(identity),))
        return found[0]

    def _claim(self, slot, value, fmt):
        self.writer.claim(slot, value, fmt)

    def request(self, identity, positions=None, uvs=None):
        identity = tuple(identity)
        if identity in self.requests:
            raise NotWritable('A source mesh is edited twice.')
        item = self._item(identity)
        geometry, entry = item.native
        keys, _faces = entry.faces()
        mesh = item.block
        if len(keys) != len(mesh.vertices):
            raise NotWritable('The GameCube vertex map does not match the projected mesh.')
        expected_pos = [tuple(v[:3]) for v in mesh.vertices]
        expected_uv = [tuple(v[:2]) for v in mesh.uvs[0]] if mesh.uvs else None
        edited = set()
        if positions is not None:
            points = [tuple(float(v) for v in p) for p in positions]
            if len(points) != len(keys) or any(len(p) != 3 for p in points):
                raise NotWritable('The vertex count is fixed; topology changes are not supported.')
            if any(not math.isfinite(v) for p in points for v in p):
                raise NotWritable('Every authored position must be finite.')
            base, _size = _array(geometry, GC_POSITION_ARRAY)
            lo, hi = self.car.model_bbox[3:6], self.car.model_bbox[:3]
            transform = self.car.transforms.get(item.atomic_index)
            kind = (gxslots.POSITION[0], GC_POSITION_SCALE)
            for i, (gx, point) in enumerate(zip(keys, points)):
                slot = base + 6 * gx[0]
                if tuple(int(round(v * GC_POSITION_SCALE)) for v in point) != self.writer.raw(slot, kind[0]):
                    if item.role not in BODY_ROLES:
                        raise NotWritable('Only body and body LOD positions are editable; %s is carried.' % item.role)
                q, moved = self.writer.set(slot, point, kind, 'Vertex %d' % i)
                if moved:
                    world = _to_car(transform, tuple(c / GC_POSITION_SCALE for c in q))
                    if any(not lo[k] - 1e-6 <= world[k] <= hi[k] + 1e-6 for k in range(3)):
                        raise NotWritable('Vertex %d leaves the source model box; collision and bounds are carried.' % i)
                    expected_pos[i] = tuple(c / GC_POSITION_SCALE for c in q)
                    edited.add(i)
        if uvs is not None:
            if expected_uv is None:
                raise NotWritable('This GameCube mesh has no UV array; texture coordinates cannot be added.')
            coords = [tuple(float(v) for v in uv) for uv in uvs]
            if len(coords) != len(keys) or any(len(c) != 2 for c in coords):
                raise NotWritable('The UV count is fixed; topology changes are not supported.')
            if any(not math.isfinite(v) for c in coords for v in c):
                raise NotWritable('Every authored texture coordinate must be finite.')
            base, _size = _array(geometry, GC_UV_ARRAY)
            kind = (gxslots.UV[0], GC_UV_SCALE)
            for i, (gx, uv) in enumerate(zip(keys, coords)):
                q, moved = self.writer.set(base + 4 * gx[2], uv, kind, 'UV %d' % i)
                if moved:
                    expected_uv[i] = tuple(c / GC_UV_SCALE for c in q)
                    edited.add(i)
        self.requests[identity] = (expected_pos, expected_uv)
        if edited:
            self.changed[identity] = len(edited)
        return self

    def set_positions(self, identity, positions):
        return self.request(identity, positions=positions)

    def set_uvs(self, identity, uvs):
        return self.request(identity, uvs=uvs)

    def set_corners(self, identity, corners, uvs=None):
        mesh = self._item(identity).block
        points = None
        if corners is not None:
            try:
                points, _moved = worldedit.vertices_from_corners(mesh, corners)
            except worldedit.WorldEditError as exc:
                raise NotWritable(str(exc)) from exc
        vertex_uvs = _uvs_from_corners(mesh, uvs) if uvs is not None else None
        return self.request(identity, positions=points, uvs=vertex_uvs)

    def apply(self):
        out, changed_bytes = self.writer.emit()
        again = pcf.PcfCodec().parse(out)
        if again.read_refusals or len(again.decoded()) != len(self.car.decoded()):
            raise NotWritable('The written GameCube car does not reparse completely.')
        for old, new in zip(self.car.decoded(), again.decoded()):
            identity = key(old)
            if key(new) != identity:
                raise NotWritable('Mesh identities moved after the write.')
            a, b = old.block, new.block
            if a.triangles != b.triangles or a.normals != b.normals or a.materials != b.materials:
                raise NotWritable('%s/%d/mesh%d changed topology, normals or materials.' % identity)
            positions, uvs = self.requests.get(identity, (None, None))
            want_pos = positions if positions is not None else a.vertices
            want_uv = uvs if uvs is not None else (a.uvs[0] if a.uvs else None)
            if [tuple(v[:3]) for v in b.vertices] != [tuple(v[:3]) for v in want_pos]:
                raise NotWritable(('%s/%d/mesh%d positions disagree with the request after the write.'
                                   if positions is not None else
                                   '%s/%d/mesh%d moved although it was not edited '
                                   '(it shares a GX slot with an edited mesh).') % identity)
            if want_uv is not None and [tuple(v[:2]) for v in b.uvs[0]] != [tuple(v[:2]) for v in want_uv]:
                raise NotWritable('%s/%d/mesh%d texture coordinates disagree after the write.' % identity)
        if again.transforms != self.car.transforms or again.model_bbox != self.car.model_bbox:
            raise NotWritable('Frames or bounds changed after the write.')
        # The identity encoder must reproduce the written arrays and GX lists.
        rwgcinstance.identity_emit(out, again.native_geometries)
        return out, {'changed': [{'group': k[0], 'atomic': k[1], 'mesh': k[2], 'vertices': n}
                                 for k, n in self.changed.items()], 'payloads': len(self.claims),
                     'bytes_changed': changed_bytes,
                     'read_back': len(self.changed), 'of': len(self.changed),
                     'platform': 'gc', 'encoding': 'GX s16 position/4096, UV/1024, big-endian'}


def emit(car, positions=None):
    plan = Plan(car)
    for identity, points in (positions or {}).items():
        plan.set_positions(identity, points)
    return plan.apply()[0]
