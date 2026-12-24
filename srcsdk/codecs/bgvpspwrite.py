"""Measured PSP GE position/UV encoder over source-bound shared Mesh/Scene.

Legends and Dominator share 14-byte static and six-weight/20-byte streams.
Legacy eight-weight streams require the decoder's independent raw attribute
witness. Static/weighted representations are separate identities: their UVs and
normals need not agree. No topology, palette, material, tag, rig, or collision
synthesis occurs. Weighted vertices project unweighted (their stored integers), which is where
the drawn render object holds them; unknown bytes are carried. Zero-scale
coordinates are explicitly carried when unchanged, because their stored integer
cannot be inferred from the scene.
"""
import hashlib
import math
import struct
from . import bgvmodel, bgvpsp, bgvpsprender
from ..model import mesh as geometry


class NotWritable(ValueError):
    pass


def writable(model):
    if getattr(model, 'render_encoding', None) != 'psp-ge':
        return False, 'PSP writer requires the measured version0x17 little-endian GE layout.'
    if getattr(model, 'compressed', False):
        return False, 'PSP compressed storage has no measured fixed-size encoding.'
    try:
        stride, objects = bgvpsp._layout(model)
    except (ValueError, IndexError, struct.error) as exc:
        return False, 'PSP stream gate failed: %s' % exc
    return True, ''


def _streams(model):
    """All source streams, retaining static and weighted identities separately."""
    for obj in model.platform_vehicle['objects']:
        for mi, rec in enumerate(obj['meshes']):
            key = (obj['level'], obj['role'], obj['slot'], mi)
            if rec['count']:
                yield key + ('static', -1), rec, rec['vertex_offset'], rec['count'], 0, rec['commands']
            for batch in range(rec['batch_count']):
                start = rec['offset'] + bgvpsp._u(model.payload, rec['batch_vertices'] + 4 * batch)
                n = struct.unpack_from('<H', model.payload, rec['batch_counts'] + 2 * batch)[0]
                yield key + ('weighted', batch), rec, start, n, rec['weight_count'], [0x04040000 | n]


def _geometry(model, key, rec, start, n, arity, commands):
    p = model.payload
    vertices, normals, uvs, weights = [], [], [], []
    for i in range(n):
        at = start + i * (14 + arity)
        pos, uv, normal = bgvpsp._vertex(p, at, rec['scale'], rec['origin'], arity)
        # Weighted vertices project at their stored integers, unweighted: the
        # game draws the undamaged car from the LOD + 0x50 render object, whose
        # copy of every weighted body vertex is exactly that stored lattice point
        # (frontier-expansion sprint: 100 % of sampled weighted body vertices on
        # Legends and Dominator; a weight-scaled projection matched 45 %). So
        # coincident static and weighted copies coincide in the scene too.
        weight = 1.0
        vertices.append(tuple(pos))
        normals.append(tuple(normal))
        uvs.append(uv)
        weights.append(weight)
    if not all(math.isfinite(v) for row in vertices + normals + uvs for v in row):
        raise NotWritable('PSP authoring stream contains a nonfinite attribute.')
    triangles, cursor = [], 0
    for command in commands:
        count = command & 0xffff
        for i in range(2, count):
            a, b, c = cursor + i - 2, cursor + i - 1, cursor + i
            triangles.append(geometry.Triangle(b, a, c, 0) if i & 1 else geometry.Triangle(a, b, c, 0))
        cursor += count
    return geometry.Mesh('/'.join(map(str, key)), vertices, triangles, normals=normals,
                         uvs=[uvs], materials=[bgvmodel.texture_slot_name(rec['texture_index'])]), weights


#: What `encode` may author. Positions and UVs are the default contract.
#: `normal` and `material` are opt-in: both formats are consumer-read (GE NRM
#: s8x3 / 128, measured exactly invertible on every weighted and static
#: vertex sampled; the draw consumer's `lbu` of the mesh texture-index byte,
#: +94 on 96-byte Legends records and +98 on 112-byte Dominator records, then
#: `lw 0x1C(owner + 4 x index)`). Normals are never recomputed here: shipped
#: normals are not the strips' geometric normals (median 13.5 degrees apart).
AUTHORABLE = ('position', 'uv', 'normal', 'material')
DEFAULT_AUTHOR = ('position', 'uv')
#: Texture registers a PSP mesh is observed to name. Others are refused: their
#: fill on PSP is not measured.
MATERIAL_SLOTS = {bgvmodel.texture_slot_name(i): i for i in (0, 1, 2)}


def _texture_byte(model, rec):
    """Absolute offset of the record's texture-index byte, or None if ambiguous."""
    stride = model.platform_vehicle['mesh_stride']
    if not stride:
        return None
    return rec['offset'] + (92 if stride == 96 else 96) + 2


def carried_fields_of(author):
    fields = ['triangles', 'colors', 'morph_targets', 'segments']
    if 'normal' not in author:
        fields.append('normals')
    if 'material' not in author:
        fields.append('materials')
    return fields


def _hard_bytes(model, descriptors):
    """Bytes an authored normal may never write (see `_protected_bytes`)."""
    return _protected_bytes(model, descriptors, normal_lanes=False)


def _protected_bytes(model, descriptors, normal_lanes=True):
    """Do not let a malformed pointer turn a vertex lane into header ownership.

    With `normal_lanes=False` the result is what an authored normal may never
    touch: everything protected for any reason other than being a carried
    normal lane (header, records, commands, batch directories, palettes,
    weights, and the pad byte after each normal).
    """
    protected = set(range(model.header_size))
    stride = model.platform_vehicle['mesh_stride']
    p = model.payload
    for obj in model.platform_vehicle['objects']:
        lod = model.lod_offsets[obj['level']]
        protected.update(range(lod, lod + 304))
        # Both widths fit an ambiguous single-mesh directory. Carry the
        # entire possible record tail; its flags remain semantically unknown.
        protected.update(range(obj['offset'], obj['offset'] + 16 + (stride or 112) * len(obj['meshes'])))
        for rec in obj['meshes']:
            commands = bgvpsp._pointer(p, rec['offset'], 68)
            primitive_count = bgvpsp._u(p, rec['offset'] + 72)
            protected.update(range(commands, commands + primitive_count * 4))
            for start, size in ((rec['batch_vertices'], rec['batch_count'] * 4),
                                (rec['batch_counts'], rec['batch_count'] * 2),
                                (rec['batch_bones'], rec['batch_count'] * rec['weight_count'])):
                protected.update(range(start, start + size))
    for key, rec, start, n, arity, commands in descriptors:
        for i in range(n):
            at = start + i * (14 + arity)
            protected.update(range(at, at + arity))
            protected.update(range(at + arity + (4 if normal_lanes else 7), at + arity + 8))
    return protected


def authoring_scene(model):
    """Local independent GE streams, not an assembled/damage-pose preview."""
    ok, why = writable(model)
    if not ok:
        raise NotWritable(why)
    out = geometry.Scene('PSP source streams: independent static and weighted draws')
    sha = hashlib.sha256(model.payload).hexdigest()
    for key, rec, start, n, arity, commands in _streams(model):
        geo, _ = _geometry(model, key, rec, start, n, arity, commands)
        index = out.add_mesh(geo)
        out.place(index, label=geo.name,
                  extras={'srcsdk.kind': 'psp-source-stream', 'srcsdk.read_only': False},
                  mesh_extras={'srcsdk.psp_stream': list(key), 'srcsdk.source_sha256': sha,
                               'srcsdk.render_encoding': 'psp-ge', 'srcsdk.platform': 'psp'})
    return out


def _int(value, lo, hi, field):
    if not math.isfinite(value):
        raise NotWritable('PSP %s is nonfinite.' % field)
    rounded = int(round(value))
    if not lo <= rounded <= hi:
        raise NotWritable('PSP %s exceeds its fixed-width quantized representation.' % field)
    return rounded


def encode(model, scene, author=DEFAULT_AUTHOR):
    """Reencode positions/UVs (and opt-in normals/materials), reparse, and
    explain every byte change.

    Full authoring stream inventory is required, including unrendered static
    witnesses and weighted alternatives. Bounds cannot expand because collision,
    part radii and shadow support are carried. No alias gets a silent last writer.
    """
    author = tuple(author)
    if not set(author) <= set(AUTHORABLE) or not {'position', 'uv'} <= set(author):
        raise NotWritable('PSP authoring set must contain position and uv and only %s.'
                          % ', '.join(AUTHORABLE))
    source = bytes(model.payload)
    reference = authoring_scene(model)
    if (len(scene.meshes) != len(reference.meshes) or scene.instances != reference.instances
            or scene.instance_extras != reference.instance_extras
            or scene.instance_mesh_extras != reference.instance_mesh_extras
            or scene.environment != reference.environment):
        raise NotWritable('PSP source identity, stream inventory, placement or source stamp changed.')
    writes, allowed, carried = {}, set(), 0
    descriptors = list(_streams(model))
    protected = _protected_bytes(model, descriptors)
    hard = _hard_bytes(model, descriptors) if 'normal' in author else set()
    # The drawn undamaged copy (LOD + 0x50 render object) must decode, must not
    # overlap an owned byte, and is never written by an owned lane.
    owned_all = set(protected)
    for _key, _rec, _start, _n, _arity, _commands in descriptors:
        owned_all.update(range(_start, _start + (14 + _arity) * _n))
    try:
        render = bgvpsprender.objects(model, owned_all)
    except bgvpsprender.RenderError as exc:
        raise NotWritable(str(exc))
    render_bytes = bgvpsprender.protected(model, render)
    vertex_rows = []
    owned_fields = ['GE vertex UVu16x2', 'GE vertex positioni16x3']
    if 'normal' in author:
        owned_fields.append('GE vertex normal s8x3')
    if 'material' in author:
        owned_fields.append('mesh texture-index byte')
    material_claims, saturated = {}, set()
    for geo, old, descriptor in zip(scene.meshes, reference.meshes, descriptors):
        key, rec, start, n, arity, commands = descriptor
        material_changed = 'material' in author and geo.materials != old.materials
        if len(geo.vertices) != n or len(geo.uvs) != 1 or len(geo.uvs[0]) != n:
            raise NotWritable('PSP topology/UV population is fixed.')
        for field in carried_fields_of(author):
            if getattr(geo, field) != getattr(old, field):
                raise NotWritable('PSP %s authoring is outside the position/UV contract.' % field)
        _, weights = _geometry(model, key, rec, start, n, arity, commands)
        if 'material' in author and geo.materials != old.materials:
            if len(geo.materials) != 1 or geo.materials[0] not in MATERIAL_SLOTS:
                raise NotWritable('PSP mesh material must name one observed texture register: %s.'
                                  % ', '.join(sorted(MATERIAL_SLOTS)))
            at = _texture_byte(model, rec)
            if at is None:
                raise NotWritable('PSP ambiguous-width record: its texture-index byte is not established.')
            value = MATERIAL_SLOTS[geo.materials[0]]
            if material_claims.get(at, value) != value:
                raise NotWritable('PSP static and weighted streams of one record name different materials.')
            material_claims[at] = value
        if 'normal' in author and len(geo.normals) != n:
            raise NotWritable('PSP normal population is fixed.')
        lo, hi = old.bounds()
        for i, (position, uv) in enumerate(zip(geo.vertices, geo.uvs[0])):
            if len(position) != 3 or len(uv) != 2 or not all(math.isfinite(float(v)) for v in tuple(position) + tuple(uv)):
                raise NotWritable('PSP edited position/UV is not a finite vector.')
            at = start + (14 + arity) * i + arity
            original_q = struct.unpack_from('<3h', source, at + 8)
            q = []
            for k in range(3):
                value = float(position[k])
                if value < lo[k] - 1e-9 or value > hi[k] + 1e-9:
                    raise NotWritable('PSP position expands carried bounds; collision/shadow regeneration is unavailable.')
                divisor = rec['scale'][k] * weights[i]
                if divisor == 0:
                    if value != old.vertices[i][k]:
                        raise NotWritable('PSP zero scale/weight position has no invertible encoding.')
                    q.append(original_q[k]); carried += 1
                else:
                    q.append(_int((value - rec['origin'][k]) * 32768.0 / divisor, -32768, 32767, 'position'))
            encoded = [(at, struct.pack('<2H', *[_int(float(v) * 32768.0, 0, 65535, 'UV') for v in uv])),
                       (at + 8, struct.pack('<3h', *q))]
            if 'normal' in author and tuple(geo.normals[i]) != tuple(old.normals[i]):
                normal = geo.normals[i]
                if len(normal) != 3:
                    raise NotWritable('PSP edited normal is not a 3-vector.')
                if weights[i] == 0:
                    raise NotWritable('PSP zero-weight normal has no invertible encoding.')
                raw = []
                for v in normal:
                    value = float(v) * 128.0 / weights[i]
                    # s8 / 128 tops out at 127/128: a unit component saturates.
                    if 127.0 < value <= 128.0 + 1e-6:
                        value = 127.0
                        saturated.add((at + 4, len(raw)))
                    raw.append(_int(value, -128, 127, 'normal'))
                encoded.append((at + 4, struct.pack('3b', *raw)))
            after_record = bytearray(source[at:at + 14])
            for offset, data in encoded:
                after_record[offset - at:offset - at + len(data)] = data
            vertex_rows.append({
                'level': key[0], 'role': key[1], 'weighted': bool(arity),
                # Unweighted local positions: the render object stores weighted
                # vertices at their stored integers (measured, 100 % of sampled).
                'before_position': tuple(original_q[k] / 32768.0 * rec['scale'][k] + rec['origin'][k] for k in range(3)),
                'after_position': tuple(q[k] / 32768.0 * rec['scale'][k] + rec['origin'][k] for k in range(3)),
                'before_record': bytes(source[at:at + 14]), 'after_record': bytes(after_record),
                'edited_position': tuple(q) != tuple(original_q),
                'edited_uv': bytes(after_record[0:4]) != bytes(source[at:at + 4]),
                'edited_normal': bytes(after_record[4:7]) != bytes(source[at + 4:at + 7]),
                'edited_material': material_changed})
            for offset, data in encoded:
                for lane, byte in enumerate(data):
                    address = offset + lane
                    if address in render_bytes:
                        raise NotWritable('PSP vertex pointer overlaps the LOD render object.')
                    # A normal lane is protected only as a carried lane; when normals
                    # are authored it is owned, unless it would land in a record.
                    normal_lane = offset == at + 4 and 'normal' in author
                    if address in protected and not (normal_lane and address not in hard):
                        raise NotWritable('PSP vertex pointer overlaps carried header/record/normal/weight bytes.')
                    if address in writes and writes[address] != byte:
                        raise NotWritable('PSP independent streams give conflicting writes to shared source bytes.')
                    writes[address] = byte
                    allowed.add(address)
    if material_claims:
        for geo, descriptor in zip(scene.meshes, descriptors):
            at = _texture_byte(model, descriptor[1])
            if at in material_claims and geo.materials != [
                    bgvmodel.texture_slot_name(material_claims[at])]:
                raise NotWritable('PSP static and weighted streams of one record name different '
                                  'materials; rename every stream of that record together.')
    for address, value in material_claims.items():
        if address in writes:
            raise NotWritable('PSP texture-index byte overlaps a vertex lane.')
        writes[address] = value
        allowed.add(address)
    try:
        render_writes, render_stats = bgvpsprender.propagate(model, source, vertex_rows, author)
    except bgvpsprender.RenderError as exc:
        raise NotWritable(str(exc))
    for address, byte in render_writes.items():
        if address in writes or address not in render_bytes:
            raise NotWritable('PSP render propagation collided with an owned write.')
        writes[address] = byte
        allowed.add(address)
    out = bytearray(source)
    for address, byte in writes.items():
        out[address] = byte
    out = bytes(out)
    changed = [i for i, (a, b) in enumerate(zip(source, out)) if a != b]
    if len(out) != len(source) or any(i not in allowed for i in changed):
        raise NotWritable('PSP encoder changed an unowned byte or file length.')
    rebuilt = bgvmodel.parse(out)
    try:
        if not bgvpsprender.readback(rebuilt, out, render_writes):
            raise NotWritable('PSP render object read-back disagrees with the propagated edit.')
    except bgvpsprender.RenderError as exc:
        raise NotWritable('PSP render object no longer decodes after the edit: %s' % exc)
    if rebuilt.render_encoding != 'psp-ge':
        raise NotWritable('PSP encoded output did not reparse as the measured GE layout.')
    readback = authoring_scene(rebuilt)
    if len(readback.meshes) != len(scene.meshes):
        raise NotWritable('PSP reparse lost a semantic stream.')
    maximum_position_error = maximum_uv_error = 0.0
    for got, want, old, descriptor in zip(readback.meshes, scene.meshes, reference.meshes, descriptors):
        key, rec, start, n, arity, commands = descriptor
        _, weights = _geometry(model, key, rec, start, n, arity, commands)
        for field in carried_fields_of(author):
            if getattr(got, field) != getattr(old, field):
                raise NotWritable('PSP reparse changed carried %s.' % field)
        if 'material' in author and got.materials != want.materials:
            raise NotWritable('PSP material reparse disagrees with the request.')
        if 'normal' in author:
            for i, (nv, target) in enumerate(zip(got.normals, want.normals)):
                quantum = abs(weights[i]) / 128.0
                vertex_at = start + (14 + arity) * i + arity + 4
                limit = [quantum * (1.000001 if (vertex_at, k) in saturated else 0.500001) + 1e-9
                         for k in range(3)]
                if any(abs(nv[k] - float(target[k])) > limit[k] for k in range(3)):
                    raise NotWritable('PSP normal reparse exceeds half its quantization step.')
        for i, (p, target) in enumerate(zip(got.vertices, want.vertices)):
            for k in range(3):
                error = abs(p[k] - float(target[k]))
                maximum_position_error = max(maximum_position_error, error)
                quantum = abs(rec['scale'][k] * weights[i]) / 32768.0
                if error > quantum * 0.500001 + 1e-9:
                    raise NotWritable('PSP position reparse exceeds half its quantization step.')
        for uv, target in zip(got.uvs[0], want.uvs[0]):
            error = max(abs(uv[k] - float(target[k])) for k in range(2))
            maximum_uv_error = max(maximum_uv_error, error)
            if error > 0.5 / 32768.0 + 1e-12:
                raise NotWritable('PSP UV reparse exceeds half its quantization step.')
    return out, {'source_sha256': hashlib.sha256(source).hexdigest(),
                 'output_sha256': hashlib.sha256(out).hexdigest(), 'bytes': len(out),
                 'streams': len(descriptors), 'vertices_reencoded': sum(d[3] for d in descriptors),
                 'position_components_carried_zero_scale_or_weight': carried,
                 'changed_bytes': len(changed), 'byte_changes': changed,
                 'owned_fields': owned_fields, 'materials_written': len(material_claims),
                 'normal_components_saturated': len(saturated),
                 'render': render_stats, 'render_bytes_written': len(render_writes),
                 'maximum_position_error': maximum_position_error,
                 'maximum_uv_error': maximum_uv_error, 'runtime_verified': False}
