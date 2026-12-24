"""The PSP vehicle's per-LOD render object, and how a body edit reaches it.

Legends prototype `BOOT.BIN`'s per-LOD fixup (VA 0x52d98) relocates the 18 object
slots of a LOD directory and then runs the object fixup (0x52c88) on an object
header embedded in the directory itself, at LOD + 0x50: a count byte, a glass
index and a pointer, relative to that header, to `count` mesh records of the
file's usual width. Those records carry no weighted batches (the fixup reads
+0x30/+0x3C/+0x40 only per batch, so their uninitialized values are never used)
and draw one static GE stream each.

Measured on Legends NTSC-U `COMP/Car1` by booting it (runtime lane, frontier-
expansion sprint): the game draws the undamaged car from this object, not from
the body object the source-stream writer edits. Its vertices are the same
surface on the same lattice: every body vertex, static or weighted, reappears
at exactly its stored integer position (for a weighted vertex that is its
unweighted local position, not the weight-scaled one the source-stream scene
shows); body parts reappear placed into car space, approximately; and each
copy carries its own UVs and normals where the bytes differ.

So a position edit to the body object is carried into this object vertex by
vertex, and refused wherever the drawn twin cannot be named without guessing:
an edited body vertex with no drawn twin, a drawn vertex whose twins received
different edits, a body-part edit (its drawn twin is approximate), a UV edit
whose drawn copy does not share the edited bytes, and an authored normal or
material on a body or body part. This is a read adapter plus a propagation
rule; it authors nothing the body edit did not state.
"""
import collections
import struct

EMBEDDED = 0x50


class RenderError(ValueError):
    pass


def _u(p, at):
    if at < 0 or at + 4 > len(p):
        raise RenderError('PSP render object field outside the payload')
    return struct.unpack_from('<I', p, at)[0]


def objects(model, owned=()):
    """[(level, header offset, [record dict])] for every LOD; [] records when absent.

    Raises RenderError when a present render object does not validate; a writer
    must not edit a file whose drawn copy it cannot read.
    """
    p = model.payload
    stride = model.platform_vehicle['mesh_stride'] or 96
    flags_off = 92 if stride == 96 else 96
    owned = set(owned)
    out = []
    for level, lod in enumerate(model.lod_offsets):
        if not lod:
            continue
        at = lod + EMBEDDED
        count = struct.unpack_from('<b', p, at)[0]
        rel = _u(p, at + 4)
        if count <= 0 or not rel:
            out.append((level, at, []))
            continue
        records = []
        for k in range(count):
            mo = at + rel + k * stride
            if mo + stride > len(p):
                raise RenderError('PSP render record outside the payload')
            if _u(p, mo + 12):
                raise RenderError('PSP render record declares weighted batches')
            n, prims = _u(p, mo + 56), _u(p, mo + 72)
            vertices, commands = mo + _u(p, mo + 52), mo + _u(p, mo + 68)
            if vertices + 14 * n > len(p) or commands + 4 * prims > len(p):
                raise RenderError('PSP render stream outside the payload')
            words = [_u(p, commands + 4 * i) for i in range(prims)]
            # Six superseded Legends `SUPR/OLD/Car13` copies hold vertex arrays with
            # no strip list (0 primitives); their draw form is not measured, but the
            # array is still a copy of the body and is carried like any other.
            if prims and (words[-1] != 0x0B000000 or any(w >> 16 != 0x0404 for w in words[:-1])
                          or sum(w & 0xffff for w in words[:-1]) != n):
                raise RenderError('PSP render record does not declare bounded strips covering its vertices')
            span = set(range(vertices, vertices + 14 * n)) | set(range(mo, mo + stride)) | \
                set(range(commands, commands + 4 * prims))
            if span & owned:
                raise RenderError('PSP render object overlaps an owned source byte')
            records.append({'offset': mo, 'vertex_offset': vertices, 'count': n,
                            'origin': struct.unpack_from('<3f', p, mo + 16),
                            'scale': struct.unpack_from('<3f', p, mo + 32),
                            'texture_index': p[mo + flags_off + 2], 'commands': words[:-1],
                            'strips': bool(prims)})
        out.append((level, at, records))
    return out


def protected(model, render):
    """Every byte a render object occupies (records, strips, vertices)."""
    stride = model.platform_vehicle['mesh_stride'] or 96
    out = set()
    for _level, at, records in render:
        out.update(range(at, at + 8))
        for r in records:
            out.update(range(r['offset'], r['offset'] + stride))
            out.update(range(r['vertex_offset'], r['vertex_offset'] + 14 * r['count']))
            out.update(range(r['offset'] + struct.unpack_from('<I', model.payload, r['offset'] + 68)[0],
                             r['offset'] + struct.unpack_from('<I', model.payload, r['offset'] + 68)[0]
                             + 4 * (len(r['commands']) + 1)))
    return out


def _lattice(record, pos):
    s, o = record['scale'], record['origin']
    return tuple(int(round((pos[c] - o[c]) * 32768.0 / s[c])) if s[c] else 0 for c in range(3))


def propagate(model, source, vertices, author, unreached=None):
    """Writes carrying body edits into the render objects, and a receipt.

    `vertices`: one row per owned source vertex, dict with level, role,
    weighted (bool), before/after unweighted local position (stored integer x
    scale / 32768 + origin), before/after 14-byte
    attribute record, and `edited_uv`, `edited_position`, `edited_normal`,
    `edited_material` flags.
    """
    render = objects(model)
    writes = {}
    stats = collections.Counter()
    by_level = collections.defaultdict(list)
    for row in vertices:
        by_level[row['level']].append(row)
    render_levels = {level for level, _at, records in render if records}
    for row in vertices:
        if row['level'] not in render_levels:
            continue
        if row['role'] == 'bodypart' and (row['edited_position'] or row['edited_uv']):
            raise RenderError('PSP body-part edit would not reach the undamaged render object at LOD %d: '
                              'its drawn twin is approximate, so the edit is refused.' % row['level'])
        if row['role'] in ('body', 'bodypart') and (row['edited_normal'] or row['edited_material']):
            raise RenderError('PSP authored normal/material on a body or body part is not carried into the '
                              'render object at LOD %d (each copy owns its own attributes).' % row['level'])
    for level, _at, records in render:
        if not records:
            continue
        body = [r for r in by_level.get(level, ()) if r['role'] == 'body']
        reached = set()
        for rec in records:
            exact = collections.defaultdict(list)
            for idx, row in enumerate(body):
                exact[_lattice(rec, row['before_position'])].append(idx)
            for v in range(rec['count']):
                at = rec['vertex_offset'] + 14 * v
                raw = struct.unpack_from('<3h', source, at + 8)
                twins, kind = exact.get(raw, []), 'exact'
                if not twins:
                    stats['render_vertices_unmapped'] += 1
                    continue
                stats['render_vertices_mapped_' + kind] += 1
                edited = [i for i in twins if body[i]['edited_position'] or body[i]['edited_uv']]
                if not edited:
                    continue
                if len(edited) != len(twins):
                    raise RenderError('PSP render vertex at LOD %d has body twins that received different edits '
                                      '(%d of %d edited); edit the coincident vertices together.'
                                      % (level, len(edited), len(twins)))
                targets = {_lattice(rec, body[i]['after_position']) for i in twins}
                if len(targets) != 1:
                    raise RenderError('PSP render vertex at LOD %d: its body twins moved to different points; '
                                      'the drawn copy has one vertex there.' % level)
                target = targets.pop()
                if any(not -32768 <= t <= 32767 for t in target):
                    raise RenderError('PSP render vertex target exceeds its fixed-width quantized representation.')
                data = bytearray(source[at:at + 14])
                struct.pack_into('<3h', data, 8, *target)
                uv_edited = [i for i in twins if body[i]['edited_uv']]
                if uv_edited:
                    copies = [i for i in uv_edited if body[i]['before_record'] == bytes(source[at:at + 14])]
                    uvs = {body[i]['after_record'][:4] for i in uv_edited}
                    if not copies or len(uvs) != 1:
                        raise RenderError('PSP UV edit at LOD %d: the drawn copy carries its own UVs here, '
                                          'so the edit cannot be carried.' % level)
                    data[0:4] = uvs.pop()
                for k, byte in enumerate(bytes(data)):
                    if source[at + k] != byte:
                        writes[at + k] = byte
                reached.update(twins)
                stats['render_vertices_written'] += 1
        for idx, row in enumerate(body):
            if (row['edited_position'] or row['edited_uv']) and idx not in reached:
                if unreached is not None:
                    unreached.append((level, row))
                    continue
                raise RenderError('PSP body edit at LOD %d has no drawn twin in the render object; '
                                  'the game would not draw it.' % level)
    stats['render_objects'] = sum(1 for _l, _a, r in render if r)
    stats['render_records'] = sum(len(r) for _l, _a, r in render)
    return writes, dict(stats)


def readback(model_after, source_after, expected):
    """True when every expected render byte is what the reparsed file holds."""
    objects(model_after)
    return all(source_after[a] == b for a, b in expected.items())
