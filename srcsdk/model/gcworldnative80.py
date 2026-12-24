"""Mechanically retained pure decoder/mapping functions; see EXTRACTION.json.

No fixture I/O, path discovery, registration, or global bytecode setting.
"""
import copy
import hashlib
import math
import struct
from srcsdk.model.mesh import Mesh, Scene, Triangle

def require(condition, reason):
    if not condition:
        raise ValueError(reason)

def digest(data):
    return hashlib.sha256(data).hexdigest()

def decode(blob, unit, size, native):
    require(16 <= unit <= len(blob) - 64 and size >= 96, "invalid unit bounds")
    require(len(blob) >= unit + size, "truncated unit")
    end = unit + size
    u32 = lambda offset: struct.unpack_from(">I", blob, offset)[0]
    # The chunk header layout is independently held by world_chain.py.
    destination, chunk_size, kind, state = struct.unpack_from(">4I", blob, unit - 16)
    require((chunk_size, kind, state) == (size, 4, 0), "unit tag mismatch")
    require(u32(unit + 56) - destination + unit == native, "native pointer")
    require(unit <= native <= end - 96, "native header outside unit")

    def offset(pointer, length):
        off = unit + pointer - destination
        require(unit <= off <= end - length, "pointer outside unit")
        return off

    nrecords = u32(native + 64)
    count_candidate = u32(native + 68)
    require(0 < nrecords <= (end - native - 96) // 80, "record table outside unit or empty")
    require(0 < count_candidate <= size, "unsupported array count")
    require(struct.unpack_from(">H", blob, native + 72)[0] == 3, "unsupported VCD")
    require(blob[native + 76:native + 80] == bytes([6, 0, 3, 4]), "unsupported array stride")
    pointers = [u32(native + x) for x in (80, 88, 92)]
    bases = [offset(p, count_candidate * s) for p, s in zip(pointers, (6, 3, 4))]
    require(bases[0] + count_candidate * 6 <= bases[1], "position/color overlap")
    require(bases[1] + count_candidate * 3 <= bases[2], "color/UV overlap")
    records = []
    used = [set(), set(), set()]
    vertices = {}
    for i in range(nrecords):
        at = native + 96 + 80 * i
        material, dl_size, pointer, redundant_count = struct.unpack_from(">4I", blob, at)
        start = offset(pointer, dl_size)
        require(dl_size > 0 and dl_size % 32 == 0 and pointer % 32 == 0, "DL alignment")
        dl = blob[start:start + dl_size]
        cursor = 0
        stream = []
        commands = []
        nops = 0
        while cursor < len(dl):
            opcode = dl[cursor]
            if opcode == 0:
                nops += 1
                cursor += 1
                continue
            require(opcode == 0x98, "unsupported primitive or VAT")
            require(cursor + 3 <= len(dl), "truncated primitive header")
            count = int.from_bytes(dl[cursor + 1:cursor + 3], "big")
            cursor += 3
            require(cursor + count * 6 <= len(dl), "truncated primitive vertices")
            rows = []
            for _ in range(count):
                indices = tuple(int.from_bytes(dl[cursor + j:cursor + j + 2], "big")
                                for j in (0, 2, 4))
                cursor += 6
                require(all(x < count_candidate for x in indices), "unsupported array index")
                for channel, index in enumerate(indices):
                    used[channel].add(index)
                p, c, t = indices
                pos = tuple(x / 64 for x in struct.unpack_from(">3h", blob, bases[0] + p * 6))
                rgb = tuple(blob[bases[1] + c * 3:bases[1] + c * 3 + 3])
                uv = tuple(x / 1024 for x in struct.unpack_from(">2h", blob, bases[2] + t * 4))
                vertices[indices] = {"indices": indices, "position": pos, "rgb": rgb, "uv": uv}
                rows.append(indices)
            triangles = []
            for j in range(2, len(rows)):
                # Matches GX strip winding, including degenerate join triangles.
                order = (j - 2, j - 1, j) if j % 2 == 0 else (j - 2, j, j - 1)
                triangles.append([rows[k] for k in order])
            commands.append({"opcode": opcode, "vat": 0, "vertex_count": count,
                             "triangles": triangles})
            stream.extend(rows)
        require(len(commands) == 1, "single-strip scope")
        require(len(stream) == redundant_count, "record/count disagreement")
        require(0 <= nops < 32 and 3 + len(stream) * 6 + nops == dl_size, "DL padding")
        # Independent byte-layout oracle: one BE16 count and packed BE16 triples.
        oracle_count = struct.unpack_from(">H", dl, 1)[0]
        oracle = list(struct.iter_unpack(">HHH", dl[3:3 + oracle_count * 6]))
        require(oracle == stream and not any(dl[3 + oracle_count * 6:]), "independent DL oracle")
        triangles = commands[0]["triangles"]
        degenerates = sum(len({tuple(vertices[tuple(v)]["position"]) for v in tri}) < 3
                          for tri in triangles)
        records.append({"record": i, "record_offset": at, "material_pointer": material,
                        "ordinary_world_draw_skips_null_material": material == 0,
                        "display_list_offset": start, "display_list_bytes": dl_size,
                        "display_list_sha256": digest(dl), "vertices": stream,
                        "commands": commands, "padding_nops": nops,
                        "repeated_position_degenerates": degenerates})
    # Scalar oracle does not use struct signed reads, tuple index decoding, or scales from decode.
    for key, vertex in vertices.items():
        def signed16(at):
            n = blob[at] * 256 + blob[at + 1]
            return n - 65536 if n >= 32768 else n
        p, c, t = key
        require(vertex["position"] == tuple(signed16(bases[0] + 6 * p + j) * (2 ** -6)
                                           for j in (0, 2, 4)), "position scalar oracle")
        require(vertex["rgb"] == tuple(blob[bases[1] + 3 * c + j] for j in range(3)),
                "color scalar oracle")
        require(vertex["uv"] == tuple(signed16(bases[2] + 4 * t + j) * (2 ** -10)
                                     for j in (0, 2)), "UV scalar oracle")
    points = [v["position"] for v in vertices.values()]
    require(vertices, "empty geometry")
    return {"unit_offset": unit, "unit_size": size, "native_offset": native,
            "header_count_candidate": count_candidate,
            "header_count_status": "bounds candidate checked against array spacing and indices; producer meaning not traced",
            "array_offsets": bases,
            "used_indices": [{"unique": len(s), "minimum": min(s), "maximum": max(s)} for s in used],
            "local_bounds": [[min(p[i] for p in points), max(p[i] for p in points)] for i in range(3)],
            "attributes": list(vertices.values()), "records": records}


def native_transform(raw):
    """Discard only the four padding/flag words, not any geometric component."""
    require(len(raw) == 64, 'Expected exact native 64-byte matrix')
    out = tuple(struct.unpack_from('>f', raw, row * 16 + col * 4)[0]
                for row in range(4) for col in range(3))
    require(all(math.isfinite(v) for v in out), 'Nonfinite native transform outside scope')
    return out

def map_geometry(geometry, native_raw, material_references, psw_sha):
    transform = native_transform(native_raw)
    attrs = {}
    for value in geometry['attributes']:
        key = tuple(value['indices'])
        require(len(key) == 3 and all(isinstance(v, int) and v >= 0 for v in key), 'Invalid P/C/T identity')
        require(key not in attrs, 'Duplicate P/C/T identity')
        require(len(value['position']) == 3 and len(value['uv']) == 2, 'Invalid attribute shape')
        require(all(math.isfinite(x) for x in value['position'] + value['uv']), 'Nonfinite attribute')
        require(len(value['rgb']) == 3 and all(isinstance(x, int) and 0 <= x <= 255 for x in value['rgb']), 'Invalid raw RGB')
        attrs[key] = value
    refs = {r['record']: r for r in material_references}
    require(len(refs) == len(material_references) == len(geometry['records']), 'Material record population mismatch')
    scene = Scene('B1 GC representative native unit; geometry only')
    ledger = {'scope': 'decoded geometry mapping, not renderer or writer acceptance',
              'source_psw_sha256': psw_sha, 'unit_offset': geometry['unit_offset'],
              'unit_size': geometry['unit_size'], 'native_offset': geometry['native_offset'],
              'native_raw_hex': native_raw.hex(), 'records': [],
              'attributes': copy.deepcopy(geometry['attributes']),
              'color_policy': 'raw RGB retained here; Mesh.colors omitted because current glTF assumes PS2 unity128',
              'writer_supported': False, 'texture_binding_resolved': False,
              'visibility_resolved': False, 'camera_applied': False}
    seen_records = set()
    for record in geometry['records']:
        number = record['record']
        require(number not in seen_records and number in refs, 'Duplicate/missing record identity')
        seen_records.add(number)
        ref = refs[number]
        require(ref['pointer'] == record['material_pointer'], 'Texture pointer attribution mismatch')
        skip = record['material_pointer'] == 0
        require(record['ordinary_world_draw_skips_null_material'] == skip == ref['null_skips_draw'], 'Null draw policy mismatch')
        commands = record['commands']
        require(len(commands) == 1 and commands[0]['opcode'] == 0x98 and commands[0]['vat'] == 0, 'Unsupported topology')
        stream = [tuple(x) for x in record['vertices']]
        require(commands[0]['vertex_count'] == len(stream), 'Vertex count mismatch')
        require(all(key in attrs for key in stream), 'Missing P/C/T identity')
        order = list(dict.fromkeys(stream))
        lookup = {key: i for i, key in enumerate(order)}
        triangles = [tuple(tuple(k) for k in tri) for tri in commands[0]['triangles']]
        # Independent strip expansion: alternate a/b order around newest c.
        expected = [(stream[i-2], stream[i-1], stream[i]) if not i % 2
                    else (stream[i-2], stream[i], stream[i-1]) for i in range(2, len(stream))]
        require(triangles == expected, 'Strip winding/count mismatch')
        row = {'record': copy.deepcopy(record), 'texture_reference': copy.deepcopy(ref),
               'selected_texture_occurrence': None, 'scene_mesh_index': None,
               'scene_instance_index': None, 'vertex_index_triples': order,
               'raw_rgb': [tuple(attrs[k]['rgb']) for k in order]}
        ledger['records'].append(row)
        if skip:
            # Do not leave an unplaced Mesh: Scene treats no instances as
            # implicit identity draws. Its full encoded record stays above.
            continue
        name = 'gc-unit-%d/record-%d' % (geometry['unit_offset'], number)
        mesh = Mesh(name, vertices=[tuple(attrs[k]['position']) for k in order],
                    triangles=[Triangle(*(lookup[k] for k in tri), 0) for tri in triangles],
                    uvs=[[tuple(attrs[k]['uv']) for k in order]], colors=[], normals=[], materials=[])
        index = scene.add_mesh(mesh)
        identity = {'research.source_psw_sha256': psw_sha,
                    'research.unit_offset': geometry['unit_offset'], 'research.record': number,
                    'research.record_offset': record['record_offset'],
                    'research.texture_object_pointer': record['material_pointer'],
                    'research.geometry_only': True}
        row['scene_mesh_index'] = index
        row['scene_instance_index'] = scene.place(index, transform, name, mesh_extras=identity)
    return scene, ledger
