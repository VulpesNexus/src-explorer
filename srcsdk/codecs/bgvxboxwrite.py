"""Bounded native Xbox B3/Revenge vertex edits; topology and runtime data carried.

Authoring representation addresses original mesh identity and triangle corners.
Repeated/shared vertex claims must agree. Intact and damage representations stay
separate; their index identities, shader streams and collision are never guessed.
"""
import hashlib
import math
import struct

from . import bgvmodel, bgvxbox


class NotWritable(ValueError):
    pass


def writable(model):
    if getattr(model, 'render_encoding', None) != 'xbox-indexed24':
        return False, 'This bounded writer requires the measured Xbox indexed24 vehicle layout.'
    if getattr(model, 'compressed', False):
        return False, 'Compressed Xbox containers are outside the measured native fixed-size route.'
    if bgvxbox.read_lods(model) is None:
        return False, 'The Xbox object/vertex layout failed its structural or finite-value gate.'
    return True, ''


def _key(lod, obj, mesh):
    return (lod.level, obj.role, obj.slot, mesh.index)


class Plan:
    """Source-stamped position/UV writes; all other source bytes are immutable."""
    def __init__(self, model):
        ok, why = writable(model)
        if not ok:
            raise NotWritable(why)
        self.model = model
        self.sha256 = hashlib.sha256(model.payload).hexdigest()
        self.requests = {}
        self.changed = []
        self.meshes = {}
        self.bounds = {}
        for lod in model.populated_lods:
            objects = lod.objects() + ([lod.intact] if lod.intact is not None else [])
            for obj in objects:
                if obj.role == 'debris':
                    continue
                vertices = []
                for mesh in obj.meshes:
                    geo = bgvxbox.geometry(model, lod, obj, mesh)
                    indices = struct.unpack_from('<%dH' % mesh.index_count, model.payload, mesh.index_offset)
                    used = sorted(set(indices))
                    self.meshes[_key(lod, obj, mesh)] = (lod, obj, mesh, geo, used)
                    vertices.extend(geo.vertices)
                self.bounds[(lod.level, obj.role, obj.slot)] = (
                    tuple(min(p[i] for p in vertices) for i in range(3)),
                    tuple(max(p[i] for p in vertices) for i in range(3)),
                    max(math.sqrt(sum(c * c for c in p)) for p in vertices))

    def set_corners(self, identity, corners, uvs=None):
        identity = (int(identity[0]), str(identity[1]), int(identity[2]), int(identity[3]))
        if identity not in self.meshes:
            raise NotWritable('The edited mesh does not identify an original Xbox vehicle draw.')
        if identity in self.requests:
            raise NotWritable('The edited mesh is claimed twice.')
        lod, obj, mesh, geo, used = self.meshes[identity]
        if len(corners) != len(geo.triangles) * 3:
            raise NotWritable('Xbox topology is fixed: the source triangle-corner count changed.')
        if uvs is not None and len(uvs) != len(corners):
            raise NotWritable('Xbox UV corner count does not match the source topology.')
        lo, hi, reach = self.bounds[identity[:3]]
        requests = []
        for index, (tri, position) in enumerate(zip(
                [corner for t in geo.triangles for corner in (t.a, t.b, t.c)], corners)):
            if len(position) != 3 or not all(math.isfinite(float(x)) for x in position):
                raise NotWritable('An edited Xbox position is not a finite 3-vector.')
            position = tuple(float(x) for x in position)
            if any(x < lo[i] - 1e-5 or x > hi[i] + 1e-5 for i, x in enumerate(position)):
                raise NotWritable('An edited Xbox position expands the original object bounds; collision regeneration is unavailable.')
            # mrObjectRadius bounds every body vertex on 1,008/1,008 held Xbox cars, but the box corner
            # exceeds it on 289 (lanes/x360/xbox-radius-backprop.json); the carried radius needs this too.
            if math.sqrt(sum(c * c for c in position)) > reach + 1e-5:
                raise NotWritable("An edited Xbox position exceeds its object's original origin distance; the carried object radius cannot be regenerated.")
            offset = lod.vertex_offset + used[tri] * bgvxbox.VERTEX_STRIDE
            # Blender float transports preserve these float32 values; quantize
            # once and compare stored bytes, rather than repacking untouched data.
            packed = struct.pack('<3f', *position)
            requests.append((offset, packed))
            if uvs is not None:
                uv = uvs[index]
                if len(uv) != 2 or not all(math.isfinite(float(x)) for x in uv):
                    raise NotWritable('An edited Xbox UV is not a finite 2-vector.')
                try:
                    packed_uv = struct.pack('<2f', *map(float, uv))
                except (OverflowError, struct.error) as exc:
                    raise NotWritable('An edited Xbox UV exceeds float32 representation.') from exc
                requests.append((offset + 16, packed_uv))
        self.requests[identity] = requests

    def apply(self):
        if hashlib.sha256(self.model.payload).hexdigest() != self.sha256:
            raise NotWritable('The source bytes changed after this edit plan was created.')
        self.changed = []
        writes = {}
        for identity, requests in self.requests.items():
            moved = False
            for offset, packed in requests:
                if offset in writes and writes[offset] != packed:
                    raise NotWritable('Several triangle corners or meshes give conflicting edits to one shared Xbox vertex.')
                writes[offset] = packed
                moved |= self.model.payload[offset:offset + len(packed)] != packed
            if moved:
                self.changed.append(identity)
        out = bytearray(self.model.payload)
        allowed = set()
        for offset, packed in writes.items():
            out[offset:offset + len(packed)] = packed
            allowed.update(range(offset, offset + len(packed)))
        out = bytes(out)
        if len(out) != len(self.model.payload):
            raise NotWritable('The bounded Xbox writer changed the source file size.')
        changed_bytes = [i for i, (a, b) in enumerate(zip(self.model.payload, out)) if a != b]
        if any(i not in allowed for i in changed_bytes):
            raise NotWritable('A byte outside the requested position/UV lanes changed.')
        affected = []
        changed_offsets = {offset for offset, packed in writes.items()
                           if self.model.payload[offset:offset + len(packed)] != packed}
        for identity, (lod, obj, mesh, geo, used) in self.meshes.items():
            if any(lod.vertex_offset + index * bgvxbox.VERTEX_STRIDE + lane in changed_offsets
                   for index in used for lane in (0, 16)):
                affected.append(identity)
        reparsed = bgvmodel.parse(out)
        if bgvxbox.read_lods(reparsed) is None:
            raise NotWritable('The edited Xbox output did not reparse under the original layout.')
        return out, {'source_sha256': self.sha256,
                     'output_sha256': hashlib.sha256(out).hexdigest(),
                     'bytes': len(out), 'changed_bytes': len(changed_bytes),
                     'changed_meshes': len(self.changed),
                     'affected_meshes': [list(k) for k in affected],
                     'affected_mesh_count': len(affected),
                     'runtime_verified': False,
                     'carried': ['topology', 'indices', 'shader streams', 'deformation',
                                 'textures', 'collision', 'physics', 'audio', 'roster']}
