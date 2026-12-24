"""Relocated RenderWare 3.x GameCube native geometry, independent of vehicle headers.

RpGeometry's native resource owns the arrays and GX lists. Vendor RpGeometry,
RwResEntry and GC pipeline consumers corroborate ownership; independent raw
census covers 1,008 geometries in three B1 GC builds. This compact instance form
has s16 XYZ/4096, s16 normals/16384 and s16 UV/1024. Pitches are declared, not
inferred from the distance to a following allocation. Unknown pitches refuse.
"""
import math
import struct
from . import mesh as mesh_mod
from ..bin.binio import BinaryError

GEOMETRY_SIZE = 112
MATERIAL_LIST = 32
MESH_HEADER = 96
RESOURCE_ENTRY = 100
NATIVE = 0x01000000


def _fail(why, at):
    raise BinaryError(why, offset=at, path='rwgcinstance')


def _span(blob, at, size, low=0, high=None):
    high = len(blob) if high is None else high
    if at is None or at < low or size < 0 or at + size > high:
        _fail('native owner span is outside its declared allocation', at or 0)
    return at


def _u(blob, at):
    _span(blob, at, 4)
    return struct.unpack_from('>I', blob, at)[0]


class Entry:
    def __init__(self, index, data, size, strips, material, positions, normals, uvs):
        self.index, self.data, self.span = index, data, size
        self.strips, self.material = strips, material
        self.positions, self.normals, self.uvs = positions, normals, uvs
        self.commands = []
        self.index_width = 0

    def faces(self):
        """`(keys, faces)`: the GX index tuple of each projected vertex, in
        first-use order, and each triangle as three positions into `keys`.

        A projected vertex is one distinct (position, normal[, UV]) index
        tuple, so two vertices may share a GX position slot. Writers address
        the native arrays through these keys, never through Blender order.
        """
        keys, faces, seen = [], [], {}
        for strip in self.strips:
            for i in range(len(strip) - 2):
                corners = (strip[i], strip[i + 1], strip[i + 2])
                if len({v[0] for v in corners}) < 3:
                    continue
                if i & 1:
                    corners = (corners[0], corners[2], corners[1])
                face = []
                for key in corners:
                    if key not in seen:
                        seen[key] = len(keys)
                        keys.append(key)
                    face.append(seen[key])
                faces.append(face)
        return keys, faces

    def mesh(self, name='', materials=()):
        keys, faces = self.faces()
        verts = [self.positions[k[0]] for k in keys]
        norms = [self.normals[k[1]] for k in keys]
        tex = [self.uvs[k[2]] for k in keys] if self.uvs else []
        triangles = [mesh_mod.Triangle(*face, 0 if materials else None) for face in faces]
        return mesh_mod.Mesh(name=name, vertices=verts, normals=norms,
                             uvs=[tex] if tex else [], triangles=triangles,
                             materials=list(materials))


class Geometry:
    def __init__(self, at, resource, end, entries, arrays):
        self.offset, self.resource, self.end = at, resource, end
        self.entries, self.arrays = entries, arrays
        self.values = []


def read(blob, geometry, address, rel):
    """Read one native geometry; every pointer is checked against its owner."""
    _span(blob, geometry, GEOMETRY_SIZE)
    if blob[geometry] != 8 or not _u(blob, geometry + 8) & NATIVE:
        _fail('not native RpGeometry', geometry)
    count = _u(blob, geometry + 20)
    if not 0 < count <= 65536 or _u(blob, geometry + 24) != 1:
        _fail('unsupported vertex or morph-target arity', geometry + 20)
    header = rel(_u(blob, geometry + MESH_HEADER))
    _span(blob, header, 16)
    meshes = struct.unpack_from('>H', blob, header + 4)[0]
    if not 0 < meshes <= 256:
        _fail('invalid native mesh count', header + 4)
    first = header + 16 + _u(blob, header + 12)
    _span(blob, first, meshes * 12)
    resource = rel(_u(blob, geometry + RESOURCE_ENTRY))
    _span(blob, resource, 104 + meshes * 8)
    native_low = resource + 92 + meshes * 8
    end = resource + 24 + _u(blob, resource + 8)
    _span(blob, resource, end - resource)
    if (_u(blob, resource + 12) != address or
            _u(blob, resource + 16) != address + RESOURCE_ENTRY):
        _fail('native resource does not name this geometry and owner field', resource)
    index_type = struct.unpack_from('>H', blob, resource + 26)[0]
    if index_type not in (2, 3):
        _fail('unsupported GX attribute index type', resource + 26)
    width = index_type - 1
    pitches = blob[resource + 30:resource + 42]
    if pitches[:4] not in (bytes((6, 6, 0, 0)), bytes((6, 6, 0, 4))) or any(pitches[4:]):
        _fail('unsupported compact GX array pitches', resource + 30)
    arrays, values = [], []
    for delta, pitch, components, scale in ((48, 6, 3, 4096.), (52, 6, 3, 16384.),
                                           (60, pitches[3], 2, 1024.)):
        ptr = _u(blob, resource + delta)
        if not pitch:
            if ptr:
                _fail('absent attribute has a non-null array', resource + delta)
            values.append([])
            continue
        at = rel(ptr)
        _span(blob, at, count * pitch, native_low, end)
        arrays.append((at, count * pitch, delta))
        values.append([tuple(v / scale for v in struct.unpack_from('>' + str(components) + 'h',
                                                                   blob, at + i * pitch))
                       for i in range(count)])
    if _u(blob, resource + 56):
        _fail('prelight data is not represented by this compact schema', resource + 56)
    entries = []
    slots = 3 if values[2] else 2
    for i in range(meshes):
        size = _u(blob, resource + 92 + i * 8)
        data = rel(_u(blob, resource + 96 + i * 8))
        _span(blob, data, size, native_low, end)
        if not size:
            _fail('empty native mesh display list', resource + 92 + i * 8)
        q, strips, commands, limit = data, [], [], data + size
        while q < limit:
            command = q
            op = blob[q]; q += 1
            if not op:
                continue
            if op != 0x98 or q + 2 > limit:
                _fail('unsupported or truncated GX primitive', q - 1)
            n = struct.unpack_from('>H', blob, q)[0]; q += 2
            _span(blob, q, n * width * slots, data, limit)
            strip = []
            for _ in range(n):
                indices = struct.unpack_from('>' + ('B' if width == 1 else 'H') * slots, blob, q)
                q += width * slots
                if any(k >= count for k in indices):
                    _fail('GX attribute index is beyond the geometry array', q - width * slots)
                strip.append(indices)
            strips.append(strip)
            commands.append((command, strip))
        material = _u(blob, first + i * 12 + 8)
        entry = Entry(i, data, size, strips, material, *values)
        entry.commands, entry.index_width = commands, width
        entries.append(entry)
    # Lists and arrays are distinct native owners, not aliases into commands.
    spans = [(a, a + n) for a, n, _ in arrays] + [(e.data, e.data + e.span) for e in entries]
    for i, (a, z) in enumerate(spans):
        for b, y in spans[i + 1:]:
            if a < y and b < z:
                _fail('native array/display-list owner overlap', max(a, b))
    result = Geometry(geometry, resource, end, entries, arrays)
    result.values = values
    return result


def frame_transform(blob, atomic, rel, endian='>'):
    """Compose modelling matrices up the real RwFrame parent chain.

    Serialized LTM caches can be identity before the loader updates them.
    RwFrame modelling(+16), parent(+4) are vendor fields; neither is a guess
    from wheel positions. Return Scene's right/up/at/translation convention.
    `endian` is '<' for a PlayStation 2 image, whose frames are the same.
    """
    def _u(blob, at):
        _span(blob, at, 4)
        return struct.unpack_from(endian + 'I', blob, at)[0]
    pointer = _u(blob, atomic + 4)
    frame = rel(pointer)
    if not pointer or frame is None:
        _fail("atomic frame does not resolve", atomic + 4)
    result = [[float(i == j) for j in range(4)] for i in range(4)]
    seen = set()
    while frame is not None:
        _span(blob, frame, 80)
        if frame in seen or len(seen) >= 64:
            _fail('cyclic native frame hierarchy', frame)
        seen.add(frame)
        raw = struct.unpack_from(endian + '16f', blob, frame + 16)
        matrix = [[0.] * 4 for _ in range(4)]
        for col in range(4):
            for row in range(3):
                value = raw[col * 4 + row]
                if not math.isfinite(value):
                    _fail('non-finite modelling matrix', frame + 16)
                matrix[row][col] = value
        matrix[3][3] = 1.
        result = [[sum(matrix[i][k] * result[k][j] for k in range(4)) for j in range(4)]
                  for i in range(4)]
        pointer = _u(blob, frame + 4)
        parent = rel(pointer)
        if pointer and parent is None:
            _fail("frame parent is outside the image", frame + 4)
        frame = parent
    return tuple(result[row][col] for col in range(4) for row in range(3))


def identity_emit(blob, geometries):
    """Re-encode every modeled native array and GX command; carry other owners.

    Identity-only: callers must reject semantic changes before this operation.
    This exercises both compressed attributes and index encoders, so it cannot
    certify a native payload merely by copying the entire source file.
    """
    out = bytearray(blob)
    scales = {48: 4096., 52: 16384., 60: 1024.}
    for geometry in geometries:
        for at, size, kind in geometry.arrays:
            values = geometry.values[{48: 0, 52: 1, 60: 2}[kind]]
            flat = [int(round(v * scales[kind])) for p in values for v in p]
            raw = struct.pack('>' + str(len(flat)) + 'h', *flat)
            if len(raw) != size:
                _fail('identity attribute encoder changed its owner size', at)
            out[at:at + size] = raw
        for entry in geometry.entries:
            for at, strip in entry.commands:
                raw = bytes((0x98,)) + struct.pack('>H', len(strip))
                flat = [v for indices in strip for v in indices]
                raw += struct.pack('>' + ('B' if entry.index_width == 1 else 'H') * len(flat), *flat)
                out[at:at + len(raw)] = raw
    if out != blob:
        _fail('identity native encoder does not reproduce source bytes', 0)
    return bytes(out)
