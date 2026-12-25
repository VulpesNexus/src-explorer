"""Burnout 1 GameCube: bounded, read-only traffic container/local geometry.

The measured payload has 35 clumps and 109 atomics. The March 6, 2002
prototype consumer and byte-identical prototype/GBOE/GBOP payloads ground this
reader. Acquisitions are correlated; no frame/world/view, material/texture,
renderer, runtime, or native-writing acceptance is implied.

A payload with other bytes, changed or damaged, is read piece by piece under
the same bounds, and `damaged` names each piece that does not hold them. Until
2026-12-25 it was refused whole: one changed byte of 1,994,736, and a player
saw none of the 17 vehicles, where the PlayStation 2 file shows all of its own.
What is not this structure is refused still, and nothing is ever written.

The Explorer and the exporter do not draw from here. `codecs.b1traffic` reads
the assembled vehicles of the same file, with their materials and textures, and
33 of its 34 models equal the PlayStation 2 ones (2026-12-23).
"""
import hashlib
import struct

PAYLOAD_SHA256 = "6887c8c7080aa44fed34593cff233f5146a6aea9bd47e15d34800466448873af"
CONSUMER_SHA256 = "e603ed0448b67b5898ed6a12d6c3fa4719eba4ebea44cfccfc9d081186f5f604"
CLUMP_SLOTS = (0,) + tuple(range(2,36))
LIMITATIONS = (
    "Atomic-local geometry only; no assembled vehicle or frame/world/view transform",
    "Material and mesh-index pointers are opaque; no texture binding",
    "No rendering, runtime, or native-writing acceptance",
    "Three byte-identical acquisitions are one payload, not independent confirmations",
    "Header counts reconcile with position-index topology on this fixed population",
    "Equal natural attribute indices do not prove the authoring tool's count semantics",
    "codecs.b1traffic reads the assembled vehicles, their materials, and their textures",
)


class Unsupported(ValueError):
    pass

def require(condition, message):
    if not condition:
        raise Unsupported(message)

class View:
    def __init__(self, blob, base):
        self.blob, self.base = blob, base

    def raw(self, pointer, size):
        offset = pointer - self.base
        require(size >= 0 and 0 <= offset <= len(self.blob) - size, "pointer bounds")
        return self.blob[offset:offset + size]

    def u32(self, pointer):
        return struct.unpack(">I", self.raw(pointer, 4))[0]

    def u16(self, pointer):
        return struct.unpack(">H", self.raw(pointer, 2))[0]

def topology(vertices):
    """Keep strip occurrences and local command indices; never content-deduplicate."""
    triangles, repeated, collinear = [], [], []
    for i in range(2, len(vertices)):
        tri = [i - 2, i - 1, i] if i % 2 == 0 else [i - 2, i, i - 1]
        p, q, r = [vertices[j]["position"] for j in tri]
        if len({tuple(p), tuple(q), tuple(r)}) < 3:
            repeated.append(tri)
            continue
        a, b = [q[k] - p[k] for k in range(3)], [r[k] - p[k] for k in range(3)]
        if all(x == 0 for x in (a[1]*b[2]-a[2]*b[1], a[2]*b[0]-a[0]*b[2], a[0]*b[1]-a[1]*b[0])):
            collinear.append(tri)
        # Preserve non-repeated collinear candidates as a separate classification,
        # not an excuse to silently drop a triangle occurrence.
        triangles.append(tri)
    return triangles, repeated, collinear

def read_container(blob, damaged=None):
    """The clumps and their atomics. With a list in `damaged`, up to half of
    the clumps may be missing where their slot says, as in a file cut short,
    and a broken chain ends where it breaks: each is added to the list as
    `(slot, why)`. The base still has the light list of slot 0 as its witness."""
    if len(blob)<0x90: raise ValueError('short header')
    spared=0 if damaged is None else 17
    pointers=struct.unpack_from('>36I',blob)
    # Self-linked empty light list at clump+16 independently constrains base.
    signature=struct.pack('>II',pointers[0]+16,pointers[0]+16)
    candidates=[]; at=blob.find(signature)
    while at>=0:
        off=at-16
        if off>=0 and blob[off]==2:
            base=pointers[0]-off
            if sum(not (0<=pointers[i]-base<=len(blob)-32 and
                        blob[pointers[i]-base]==2)
                   for i in CLUMP_SLOTS)<=spared:
                candidates.append(base)
        at=blob.find(signature,at+1)
    if len(set(candidates))!=1: raise ValueError('no unique clump relocation base')
    base=candidates[0]
    def u32(pointer):
        off=pointer-base
        if not 0<=off<=len(blob)-4: raise ValueError('pointer outside file')
        return struct.unpack_from('>I',blob,off)[0]
    clumps=[]
    for slot in CLUMP_SLOTS:
        ptr=pointers[slot]; head=ptr+8; atomics=[]
        try:
            link=u32(head); previous=head; seen=set()
            while link!=head:
                if link in seen: raise ValueError('atomic list cycle')
                seen.add(link)
                if u32(link+4)!=previous: raise ValueError('atomic list backlink mismatch')
                atomic=link-0x40; off=atomic-base
                if not 0<=off<len(blob) or blob[off]!=1: raise ValueError('not an atomic')
                atomics.append({'pointer':atomic,'offset':off})
                previous=link;link=u32(link)
            if u32(head+4)!=previous: raise ValueError('clump tail mismatch')
        except ValueError as exc:
            if damaged is None: raise
            damaged.append((slot,str(exc)))
        clumps.append({'slot':slot,'pointer':ptr,'offset':ptr-base,'atomics':atomics})
    if not 0<=pointers[1]-base<len(blob):
        if damaged is None: raise ValueError('slot 1 outside file')
        damaged.append((1,'slot 1 outside file'))
    return {'base':base,'pointers':list(pointers),'clumps':clumps,
        'pairs':[[2+i,19+i] for i in range(17)],
        'slot1':{'pointer':pointers[1],'offset':pointers[1]-base,
                 'type_byte':blob[pointers[1]-base] if 0<=pointers[1]-base<len(blob) else None}}

def decode_atomic(blob, base, atomic):
    v = View(blob, base)
    require(v.raw(atomic, 1) == b'\x01', 'atomic type')
    g = v.u32(atomic+0x18)
    require(v.raw(g, 1) == b'\x08', 'geometry type')
    flags = v.u32(g+8)
    require(flags in (0x01000035, 0x01000075), 'native flags')
    require(v.u32(g+0x18) == 1 and v.u32(g+0x1c) == 1, 'morph/UV count')
    count, declared_triangles = v.u32(g+0x14), v.u32(g+0x10)
    require(24 <= count <= 1648, 'censused vertex range')
    mesh, resource, fmt = v.u32(g+0x60), v.u32(g+0x64), v.u32(g+0x6c)
    nmesh = v.u16(mesh+4)
    require(v.u32(mesh) == 1 and 1 <= nmesh <= 5, 'censused strip mesh count')
    require(v.u32(resource+0xc) == g and v.u32(resource+0x10) == g+0x64, 'resource ownership')
    size = v.u32(resource+8)
    end = resource+24+size
    v.raw(resource, 24+size)
    native = resource+24
    descriptor = v.u16(native+2)
    require((flags, descriptor) in ((0x01000035,2),(0x01000035,3),(0x01000075,3)), 'censused flag/index descriptor pair')
    width = {2:1,3:2}[descriptor]
    require(v.raw(native+6,4) == bytes((6,6,0,4)), 'attribute strides')
    require(v.u32(native+32) == 0 and v.u32(native+40) == 0, 'no color or second UV')
    require(v.raw(fmt,3) == bytes((3,3,3)) and v.raw(fmt+12,3) == bytes((12,0,10)), 'signed16 formats/fractions/NBT')
    floor = resource+0x5c+nmesh*8
    require(floor <= end, 'resource header/table extent')
    arrays, ranges = [], []
    for offset, components, stride, divisor in ((24,3,6,4096),(28,3,6,16384),(36,2,4,1024)):
        pointer = v.u32(native+offset)
        require(floor <= pointer and pointer+count*stride <= end, 'attribute resource bounds')
        ranges.append((pointer,pointer+count*stride))
        arrays.append([[x/divisor for x in struct.unpack('>'+components*'h',v.raw(pointer+i*stride,stride))] for i in range(count)])
    records = []
    for ordinal in range(nmesh):
        length, pointer = v.u32(resource+0x5c+ordinal*8), v.u32(resource+0x60+ordinal*8)
        require(length > 0 and floor <= pointer and pointer+length <= end, 'display resource bounds')
        ranges.append((pointer,pointer+length))
        row = mesh+16+ordinal*12
        records.append(dict(ordinal=ordinal,pointer=pointer,size=length,count=v.u32(row+4),
                            mesh_index_pointer=v.u32(row),material_pointer=v.u32(row+8)))
    ordered = sorted(ranges)
    require(all(a[1] <= b[0] for a,b in zip(ordered,ordered[1:])), 'attribute/display overlap')
    for record in records:
        raw = v.raw(record['pointer'],record['size'])
        cursor = nops = 0
        commands = []
        while cursor < len(raw):
            start = cursor
            opcode = raw[cursor]
            cursor += 1
            if opcode == 0:
                nops += 1
                continue
            require(opcode == 0x98, 'triangle-strip VAT0 opcode')
            require(cursor+2 <= len(raw), 'command header bounds')
            vertices = struct.unpack_from('>H',raw,cursor)[0]
            cursor += 2
            require(vertices >= 3 and cursor+vertices*3*width <= len(raw), 'command count/bounds')
            chunk = raw[cursor:cursor+vertices*3*width]
            cursor += len(chunk)
            indices = [list(t) for t in struct.iter_unpack('>3'+('B' if width == 1 else 'H'),chunk)]
            require(all(all(i<count for i in t) for t in indices), 'independent attribute index bounds')
            expanded = [dict(position=arrays[0][p],normal=arrays[1][n],uv=arrays[2][t]) for p,n,t in indices]
            tri, deg, col = topology(expanded)
            index_triangles, repeated_indices, coincident = [], [], []
            for i in range(2,len(indices)):
                order = [i-2,i-1,i] if i%2 == 0 else [i-2,i,i-1]
                if len({indices[j][0] for j in order}) < 3:
                    repeated_indices.append(order)
                else:
                    index_triangles.append(order)
                    if len({tuple(expanded[j]['position']) for j in order}) < 3:
                        coincident.append(order)
            commands.append(dict(offset=start,indices=indices,vertices=expanded,triangles=tri,
                                 repeated_position_degenerates=deg,nonrepeated_zero_area=col,bytes=cursor-start,
                                 position_index_triangles=index_triangles,repeated_index_degenerates=repeated_indices,
                                 coincident_distinct_index_triangles=coincident))
        require(sum(len(c['indices']) for c in commands) == record['count'], 'per-mesh command index total')
        record.update(commands=commands,nop_bytes=nops,visited_bytes=cursor)
    require(sum(r['count'] for r in records) == v.u32(mesh+8), 'total mesh indices')
    require(sum(len(c['position_index_triangles']) for r in records for c in r['commands']) == declared_triangles, 'geometry index-triangle count')
    return dict(atomic=atomic,geometry=g,resource=resource,flags=flags,index_width=width,
                positions=arrays[0],normals=arrays[1],uvs=arrays[2],records=records,
                space='atomic-local; frame/world/view/material state is not decoded')

def parse(blob):
    """The measured traffic population, exactly; or what a payload with other
    bytes still holds of it, with `damaged` as `[(slot, why)]`."""
    digest = hashlib.sha256(blob).hexdigest()
    measured, damaged = digest == PAYLOAD_SHA256, []
    try:
        container = read_container(blob, None if measured else damaged)
    except (ValueError, struct.error) as exc:
        if measured: raise
        raise Unsupported("the table of this GameCube traffic file does not "
                          "lead to its vehicles: %s" % exc)
    atomics = []
    for clump in container['clumps']:
        for ordinal, item in enumerate(clump['atomics']):
            try:
                local = decode_atomic(blob,container['base'],item['pointer'])
            except (ValueError, struct.error) as exc:
                if measured: raise
                damaged.append((clump['slot'],str(exc)))
                continue
            atomics.append(dict(slot=clump['slot'],ordinal=ordinal,local=local))
    if measured:
        require(len(container['clumps']) == 35 and len(atomics) == 109, 'measured population count')
    require(atomics, 'no shape of this GameCube traffic file can be read')
    return dict(container=container,atomics=atomics,payload_sha256=digest,
                measured=measured,damaged=damaged,
                consumer_sha256=CONSUMER_SHA256,limitations=list(LIMITATIONS))


def summary(model):
    """Queryable scope/counts; coordinate and index degeneracies are not additive."""
    local = [a['local'] for a in model['atomics']]
    records = [r for a in local for r in a['records']]
    commands = [c for r in records for c in r['commands']]
    metrics = dict(atomics=len(local),clumps=len(model['container']['clumps']),
                   attribute_vertices=sum(len(a['positions']) for a in local),
                   draw_records=len(records),commands=len(commands),
                   index_triples=sum(len(c['indices']) for c in commands),
                   display_bytes=sum(r['visited_bytes'] for r in records),
                   nop_bytes=sum(r['nop_bytes'] for r in records))
    for key in ('triangles','repeated_position_degenerates','nonrepeated_zero_area',
                'position_index_triangles','repeated_index_degenerates','coincident_distinct_index_triangles'):
        metrics[key] = sum(len(c[key]) for c in commands)
    return dict(metrics=metrics,scope='atomic_local_only',writable=False,
                material_acceptance=False,runtime_acceptance=False,
                payload_sha256=model['payload_sha256'],consumer_sha256=model['consumer_sha256'],
                acquisition_count=3 if model.get('measured',True) else None,
                distinct_payload_count=1,independent_confirmation_count=None,
                limitations=list(LIMITATIONS))
