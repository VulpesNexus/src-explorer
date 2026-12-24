"""srcsdk.codecs.b1stream — Burnout 1's world stream index (`.sri`, `.si2`,
`.helpsri`) and the GameCube unit shells (`.sr2`).

The census called these "stream indexes" and left them hex. They are not
indexes of offsets; they are **RenderWare streams of the shared track
objects** plus the per-unit placements of those objects, and on GameCube a
per-unit shell of hull, prism and a RenderWare clump.

`.sri` / `.si2` / `.helpsri` (122 files: 64 + 54 + 4)
-----------------------------------------------------
::

    u32  magic 0xAFB10002       little-endian on Xbox, big-endian on GameCube
    u32  numUnits               == the same track's `.xbw` unit count
    u32  numAtomics             == the `.xbw` meshes outside every unit run
    RenderWare ATOMIC chunk x numAtomics   (RW 3.1 on Xbox, 0x0C01FFFF on
                                            GameCube; always little-endian)
    per unit, per atomic:   u32 numLTMs; RwMatrix[numLTMs] (64 bytes);
                            RwRGBA[numLTMs]

The trailing per-unit tables are `InstanceInfo` {numLTMs, pLTM, pRGBA}
(`SRCWorldUnitTag.instanced[15]`, 2001-09-12 DWARF) written out with their
arrays inline: they tile the file to the byte on 122 of 122, in the header's
byte order [observed]. Every atomic's geometry decodes through the SDK's
RenderWare reader (`rwgeometry`) on Xbox. GameCube's native flag
(0x01010005) leads to an embedded GX display list, read by `model.gx`.

The Xbox `.si2` beside each `.sri` carries the same placements but **empty
atomics**: every geometry declares 0 vertices and 0 triangles, flags 0x1D
against the `.sri`'s 0x3D (36 of 36 files) [observed]. Which file the engine
loads when is **unmeasured**. Placements are drawn as markers wherever the
atomics give no geometry on Xbox `.si2`; GameCube uses GX meshes.

**On GameCube both files repeat the world file** [decoded, 16 of 16 tracks of
the prototype that ships them]: a `.si2` places the shared objects exactly
where the `.psw`'s own units do, copy for copy (10,520 of 10,520), and a
`.sr2` holds the triangles of the `.psw`'s units plus the few whose texture is
null, which the game never draws. They are what the world was built from, so a
composed track shows their content once, from the `.psw`.

`.sr2` (18 files, GameCube)
---------------------------
::

    u32 numUnits (big-endian)
    per unit:  SRCFastHullTag (4 x {normal, d}, big-endian floats)
               SRC3DBoxTag    (8 x RwV4d, big-endian floats)
               RenderWare CLUMP chunk (little-endian chunk headers)

The units tile the file to the byte on 18 of 18 [observed]. The clump's
geometry is native GameCube. GX triangle strips and the unit prisms are both
previewed, the latter as recovered extents (`preview.EXTENTS`).

Read-only. Stdlib-only.
"""
import collections
import re
import struct

from .base import Codec, register
from ..bin import rwchunk
from ..core import outline as outline_mod
from ..core import preview, provenance
from ..core import spans as spans_mod
from ..core.outline import OutlineNode
from ..model import mesh as mesh_mod
from ..model import gx
from ..validate.framework import Checker
from . import rwgeometry

MAGIC = 0xAFB10002
MAX_UNITS = 512
MATRIX = 64

CLAIMS = (
    provenance.Claim(
        "b1stream.index",
        "A .sri/.si2/.helpsri is a magic, a unit count, an atomic count, "
        "that many RenderWare atomics, then per unit and atomic an "
        "InstanceInfo (count, matrices, colors).",
        provenance.SUP, ("Burnout 1 Xbox", "Burnout 1 GameCube"),
        "Tiles 122 of 122 files to the byte; atomics decode through "
        "rwgeometry; InstanceInfo from the 2001-09-12 DWARF.",
        "python -m unittest srcsdk.tests.test_b1stream",
        witnesses=(provenance.BURNOUT, provenance.REVERSED)),
    provenance.Claim(
        "b1stream.sr2",
        "A .sr2 is a unit count then, per unit, a hull, a prism and a "
        "RenderWare clump.",
        provenance.SUP, ("Burnout 1 GameCube",),
        "Tiles 18 of 18 files; hull/prism types from the 2001-09-12 DWARF.",
        "python -m unittest srcsdk.tests.test_b1stream",
        witnesses=(provenance.BURNOUT, provenance.REVERSED)),
    provenance.Claim(
        "b1stream.gx",
        "GameCube native 0x0510 geometry contains GX indexed display lists "
        "and separate position, color and UV arrays.",
        provenance.INF, ("Burnout 1 GameCube",),
        "All 1,341 native geometries in 36 held files parse; same-track "
        "Xbox unit boxes and nearest positions independently check the "
        "1/64 position scale and inferred centering. The GX command and "
        "attribute rules follow Nintendo's Graphics Library appendix C.",
        "python -m unittest srcsdk.tests.test_b1gx",
        witnesses=(provenance.OFFICIAL, provenance.REVERSED)),
)


def _walk_atomics(blob, start, count):
    """Top-level atomic extents by their declared sizes."""
    o, out = start, []
    for k in range(count):
        if o + 12 > len(blob):
            raise ValueError("atomic %d's chunk header lies past the end"
                             % k)
        t, s, v = struct.unpack_from("<3I", blob, o)
        if t != rwchunk.ID_ATOMIC:
            raise ValueError("chunk %d is type %#x, not an ATOMIC (0x14)"
                             % (k, t))
        if o + 12 + s > len(blob):
            raise ValueError("atomic %d declares %d bytes past the end"
                             % (k, s))
        out.append((o, 12 + s, v))
        o += 12 + s
    return out, o


class Atom(object):
    __slots__ = ("index", "offset", "size", "version", "chunk", "flags",
                 "num_tris", "num_verts", "mesh", "native", "error")


def _native_geometry(g, name):
    st = g.child(rwchunk.ID_STRUCT)
    header = st.leaf_bytes()
    flags, tris, verts = struct.unpack_from("<3I", header)
    if not flags & rwgeometry.NATIVE:
        return None
    extension = g.child(rwchunk.ID_EXTENSION)
    payload = extension.child(0x0510) if extension is not None else None
    binmesh = extension.child(0x050E) if extension is not None else None
    if payload is None or binmesh is None or len(header) < 40:
        raise gx.GXDecodeError("native geometry lacks GX data, bins, or sphere")
    center = struct.unpack_from("<3f", header, 28)
    radius = (struct.unpack_from("<f", header, 40)[0]
              if len(header) >= 44 else None)
    names = []
    for k, material in enumerate(rwgeometry.decode_materials(g)):
        texture = material.texture if material is not None else None
        names.append(texture.name if texture is not None and texture.name
                     else "material%d" % k)
    return gx.decode_native(payload.leaf_bytes(), binmesh.leaf_bytes(),
                            verts, tris, center, names, name, radius=radius)


#: The name of a material without a texture (`rwgeometry._material_names`).
_NAMELESS = re.compile(r"material\d+\Z")


def _add_mesh(scene, mesh):
    """Add `mesh`, and state that its materials without a texture have none:
    a page would look for a texture called `material0` otherwise."""
    for name in mesh.materials:
        if _NAMELESS.match(name or ""):
            scene.material_states[name] = "untextured"
    return scene.add_mesh(mesh)


def _atom(blob, offset, size, version, index):
    a = Atom()
    a.index, a.offset, a.size, a.version = index, offset, size, version
    a.mesh, a.native, a.error, a.flags = None, None, "", 0
    a.chunk = rwchunk.parse_stream(blob[offset:offset + size])[0]
    g = a.chunk.find(rwchunk.ID_GEOMETRY)
    if g is None:
        a.error = "no GEOMETRY chunk"
        a.num_tris = a.num_verts = 0
        return a
    st = g.child(rwchunk.ID_STRUCT)
    a.flags, a.num_tris, a.num_verts = struct.unpack_from(
        "<3I", st.leaf_bytes())
    try:
        if a.flags & rwgeometry.NATIVE:
            a.native = _native_geometry(g, "atomic%d" % index)
            a.mesh = a.native.mesh
        else:
            a.mesh = rwgeometry.decode_geometry(g, "atomic%d" % index)
    except (rwgeometry.GeometryDecodeError, gx.GXDecodeError) as exc:
        a.error = str(exc)
    return a


class StreamIndex(object):
    def __init__(self):
        self.atoms = []
        self.instances = []     # [unit][atom] -> [(matrix, rgba)]


def parse_index(blob):
    blob = bytes(blob)
    if len(blob) < 12:
        raise ValueError("%d bytes is too short for a stream index"
                         % len(blob))
    for e in ("<", ">"):
        if struct.unpack_from(e + "I", blob)[0] == MAGIC:
            break
    else:
        raise ValueError("no 0xAFB10002 magic in either byte order")
    _m, n, na = struct.unpack_from(e + "3I", blob)
    if not 0 < n <= MAX_UNITS or na > 64:
        raise ValueError("%d units / %d atomics is implausible" % (n, na))
    extents, o = _walk_atomics(blob, 12, na)
    si = StreamIndex()
    si.endian, si.size, si.num_units = e, len(blob), n
    si.atoms = [_atom(blob, off, size, v, k)
                for k, (off, size, v) in enumerate(extents)]
    si.table_offset = o
    for u in range(n):
        row = []
        for a in range(na):
            if o + 4 > len(blob):
                raise ValueError("unit %d atomic %d's count lies past the "
                                 "end" % (u, a))
            c = struct.unpack_from(e + "I", blob, o)[0]
            o += 4
            if c > 4096 or o + (MATRIX + 4) * c > len(blob):
                raise ValueError("unit %d atomic %d declares %d placements; "
                                 "%d bytes remain" % (u, a, c,
                                                      len(blob) - o))
            mats = [struct.unpack_from(e + "16f", blob, o + MATRIX * k)
                    for k in range(c)]
            o += MATRIX * c
            cols = [tuple(blob[o + 4 * k:o + 4 * k + 4]) for k in range(c)]
            o += 4 * c
            row.append(list(zip(mats, cols)))
        si.instances.append(row)
    if o != len(blob):
        raise ValueError("the instance tables end at %d of %d bytes: they do "
                         "not tile the file" % (o, len(blob)))
    return si


def matrix_transform(m):
    return mesh_mod.from_rw_basis(m[0:3], m[4:7], m[8:11], m[12:15])


def index_scene(si, name="stream index"):
    scene = mesh_mod.Scene(name=name)
    ids = {}
    for a in si.atoms:
        if a.mesh is not None and a.mesh.vertices:
            ids[a.index] = _add_mesh(scene, a.mesh)
    for u, row in enumerate(si.instances):
        for ai, placements in enumerate(row):
            if ai not in ids:
                continue
            for k, (m, _c) in enumerate(placements):
                scene.place(ids[ai], matrix_transform(m),
                            label="unit%02d_atomic%d_%d" % (u, ai, k),
                            extras={"srcsdk.group": "unit %02d" % u})
    return scene


# --------------------------------------------------------------- .sr2 -----
class Sr2Unit(object):
    __slots__ = ("index", "offset", "hull", "box", "clump", "size",
                 "geometries", "native", "errors")


def parse_sr2(blob):
    blob = bytes(blob)
    if len(blob) < 4:
        raise ValueError("%d bytes is too short for a .sr2" % len(blob))
    n = struct.unpack_from(">I", blob)[0]
    if not 0 < n <= MAX_UNITS:
        raise ValueError("unit count %d (big-endian) is implausible" % n)
    o, units = 4, []
    for u in range(n):
        if o + 192 + 12 > len(blob):
            raise ValueError("unit %d's shell lies past the end" % u)
        su = Sr2Unit()
        su.index, su.offset = u, o
        su.hull = [struct.unpack_from(">4f", blob, o + 16 * k)
                   for k in range(4)]
        su.box = [struct.unpack_from(">4f", blob, o + 64 + 16 * k)
                  for k in range(8)]
        t, s, _v = struct.unpack_from("<3I", blob, o + 192)
        if t != rwchunk.ID_CLUMP:
            raise ValueError("unit %d: chunk type %#x where a CLUMP (0x10) "
                             "belongs" % (u, t))
        end = o + 192 + 12 + s
        if end > len(blob):
            raise ValueError("unit %d's clump runs past the end" % u)
        su.clump = rwchunk.parse_stream(blob[o + 192:end])[0]
        su.geometries, su.native, su.errors = [], [], []
        for gi, g in enumerate(su.clump.find_all(rwchunk.ID_GEOMETRY)):
            st = g.child(rwchunk.ID_STRUCT)
            if st is not None and not st.is_container:
                su.geometries.append(struct.unpack_from(
                    "<3I", st.leaf_bytes()))
                try:
                    su.native.append(_native_geometry(
                        g, "unit%02d_geometry%d" % (u, gi)))
                    su.errors.append("")
                except gx.GXDecodeError as exc:
                    su.native.append(None)
                    su.errors.append(str(exc))
        su.size = end - o
        units.append(su)
        o = end
    if o != len(blob):
        raise ValueError("%d units end at %d of %d bytes" % (n, o, len(blob)))
    w = collections.namedtuple("Sr2", "units size")(units, len(blob))
    return w


def _chunk_spans(ledger, chunk, offset, owner, vertices=0):
    """Account for chunk headers and the measured native regions in place."""
    ledger.own(offset, 12, owner + "/chunk head", grade=provenance.SUP,
               claim="b1stream.sr2")
    body = offset + 12
    if chunk.type_id == rwchunk.ID_GEOMETRY:
        st = chunk.child(rwchunk.ID_STRUCT)
        if st is not None and not st.is_container:
            vertices = struct.unpack_from("<I", st.leaf_bytes(), 8)[0]
    if chunk.is_container:
        for child in chunk.children:
            _chunk_spans(ledger, child, body, owner, vertices)
            body += child.total_size
        return
    size = len(chunk.leaf_bytes())
    if chunk.type_id == 0x050E:
        ledger.own(body, size, owner + "/bin mesh", grade=provenance.SUP,
                   claim="b1stream.sr2")
    elif chunk.type_id == 0x0510 and size >= 24:
        payload = chunk.leaf_bytes()
        hlen = struct.unpack_from("<I", payload, 16)[0]
        ledger.own(body, 24, owner + "/native wrapper",
                   grade=provenance.SUP, claim="b1stream.sr2")
        if hlen < 68 or hlen > size - 24 or (hlen - 68) % 8:
            return  # Unmeasured native payload remains carried.
        bins = (hlen - 68) // 8
        dlen = size - 24 - hlen
        head = payload[24:24 + hlen]
        ledger.own(body + 24 + 0x44, 8 * bins, owner + "/GX bins",
                   grade=provenance.INF, claim="b1stream.sr2")
        data = body + 24 + hlen
        for k in range(bins):
            length, start = struct.unpack_from(">2I", head, 0x44 + 8 * k)
            if length and start <= dlen and length <= dlen - start:
                # Invalid bin offsets remain carried, not decoded.
                ledger.own(data + start, length, owner + "/GX list %d" % k,
                           grade=provenance.INF, claim="b1stream.sr2")
        offs = struct.unpack_from(">4I", head, 0x18)
        for name, off, stride in (("positions", offs[0], head[6]),
                                  ("colors", offs[2], head[8]),
                                  ("UVs", offs[3], head[9])):
            if off and stride and vertices and off <= dlen and \
                    stride * vertices <= dlen - off:
                ledger.own(data + off, stride * vertices,
                           owner + "/" + name, grade=provenance.INF,
                           claim="b1stream.sr2")
    elif chunk.type_id == rwchunk.ID_STRUCT and size >= 40 and vertices:
        ledger.own(body, 16, owner + "/geometry counts",
                   grade=provenance.SUP, claim="b1stream.sr2")
        ledger.own(body + 28, 12, owner + "/sphere center",
                   grade=provenance.INF, claim="b1stream.sr2")


def sr2_scene(obj, name="GameCube track units"):
    scene = mesh_mod.Scene(name=name)
    for u in obj.units:
        mesh_ids = {}
        for gi, native in enumerate(u.native):
            if native is not None:
                mesh_ids[gi] = _add_mesh(scene, native.mesh)
        frames = rwgeometry.decode_frames(u.clump.child(rwchunk.ID_FRAMELIST))
        placed = set()
        for atomic in (c for c in u.clump.children
                       if c.type_id == rwchunk.ID_ATOMIC):
            st = atomic.child(rwchunk.ID_STRUCT)
            if st is None or len(st.leaf_bytes()) < 8:
                continue
            frame, geom = struct.unpack_from("<2i", st.leaf_bytes())
            if geom in mesh_ids:
                scene.place(mesh_ids[geom],
                            rwgeometry._world_transform(frames, frame),
                            label="unit%02d_geometry%d" % (u.index, geom),
                            extras={"srcsdk.group": "unit %02d" % u.index})
                placed.add(geom)
        for geom, mesh_id in mesh_ids.items():
            if geom not in placed:
                scene.place(mesh_id, label="unit%02d_geometry%d" %
                            (u.index, geom),
                            extras={"srcsdk.group": "unit %02d" % u.index})
    return scene


# ------------------------------------------------------------- codecs -----
@register
class StreamIndexCodec(Codec):
    name = "b1sri"
    ext = (".sri", ".si2", ".helpsri")
    platform = "any"
    title = "World shared objects and placements (stream index)"
    claims = CLAIMS
    schema = "InstanceInfo"

    def parse(self, blob, ctx=None):
        return parse_index(blob)

    def validate(self, obj, ctx=None):
        c = Checker(self.name)
        for a in obj.atoms:
            native = bool(a.flags & rwgeometry.NATIVE)
            c.error(not a.error, "GEOMETRY",
                   "atomic %d: %s" % (a.index, a.error),
                   claim="b1stream.index")
            if native and a.native is not None:
                c.count("GX meshes", 1)
                c.count("GX triangles", len(a.mesh.triangles))
        rep = c.done()
        rep.stats.update(units=obj.num_units, atomics=len(obj.atoms),
                         placements=sum(len(p) for row in obj.instances
                                        for p in row))
        return rep

    def spans(self, obj, blob, ctx=None):
        led = spans_mod.SpanLedger(len(blob), self.name)
        led.own(0, 12, "stream index/head", grade=provenance.SUP,
                claim="b1stream.index")
        for a in obj.atoms:
            _chunk_spans(led, a.chunk, a.offset, "stream index/atomic")
        if obj.table_offset < obj.size:
            led.own(obj.table_offset, obj.size - obj.table_offset,
                    "stream index/InstanceInfo", grade=provenance.SUP,
                    claim="b1stream.index")
        return led.seal()

    def outline(self, obj, ctx=None):
        total = sum(len(p) for row in obj.instances for p in row)
        root = OutlineNode(
            "Shared track objects", kind=outline_mod.CONTAINER, offset=0,
            size=obj.size, grade=provenance.SUP, claim="b1stream.index",
            detail="%d atomics, %d placements over %d units"
                   % (len(obj.atoms), total, obj.num_units),
            fields=[("byte order", "big-endian" if obj.endian == ">"
                     else "little-endian"),
                    ("units", "%d" % obj.num_units),
                    ("atomics", "%d" % len(obj.atoms)),
                    ("placements", "%d [decoded]" % total)], obj=obj)
        for a in obj.atoms:
            root.add(OutlineNode(
                "atomic %d" % a.index, kind=outline_mod.MESH,
                offset=a.offset, size=a.size, grade=provenance.SUP,
                claim="b1stream.index",
                detail="%d vertices, %d triangles, flags %#x%s"
                       % (a.num_verts, a.num_tris, a.flags,
                          " (native)" if a.flags & rwgeometry.NATIVE
                          else "")))
        tab = root.add(OutlineNode(
            "InstanceInfo tables", kind=outline_mod.CONTAINER,
            offset=obj.table_offset, size=obj.size - obj.table_offset,
            grade=provenance.SUP, claim="b1stream.index"))
        for u, row in enumerate(obj.instances):
            n = sum(len(p) for p in row)
            if n:
                tab.add(OutlineNode("unit %02d" % u, grade=provenance.SUP,
                                    detail=", ".join(
                                        "atomic %d x%d" % (k, len(p))
                                        for k, p in enumerate(row) if p)))
        return root

    def previews(self, obj, ctx=None):
        out = {}
        scene = index_scene(obj)
        if scene.meshes:
            out[preview.SCENE] = scene
        marks = [preview.Marker("unit %d atomic %d" % (u, a), m[12:15],
                                m[8:11], kind="atomic %d" % a,
                                role="placement", grade=provenance.SUP)
                 for u, row in enumerate(obj.instances)
                 for a, pl in enumerate(row) for m, _c in pl]
        if marks:
            out[preview.MARKERS] = [preview.MarkersTrack(
                "placements", marks, role="placement", grade=provenance.SUP,
                note="InstanceInfo matrix positions; direction = the at row",
                obj=obj)]
        return out


@register
class GcUnitShellCodec(Codec):
    name = "b1sr2"
    ext = (".sr2",)
    platform = "gc"
    title = "Track unit shells, Burnout 1 GameCube"
    claims = CLAIMS
    needs_whole_file = True

    def parse(self, blob, ctx=None):
        return parse_sr2(blob)

    def validate(self, obj, ctx=None):
        c = Checker(self.name)
        native = sum(1 for u in obj.units for g in u.geometries
                     if g[0] & rwgeometry.NATIVE)
        geoms = sum(len(u.geometries) for u in obj.units)
        for u in obj.units:
            for gi, error in enumerate(u.errors):
                c.error(not error, "GX_GEOMETRY",
                        "unit %d geometry %d: %s" % (u.index, gi, error),
                        claim="b1stream.sr2")
        rep = c.done()
        rep.stats.update(units=len(obj.units), geometries=geoms,
                         native=native,
                         meshes=sum(x is not None for u in obj.units
                                    for x in u.native),
                         vertices=sum(len(x.mesh.vertices) for u in obj.units
                                      for x in u.native if x is not None),
                         triangles=sum(len(x.mesh.triangles) for u in obj.units
                                       for x in u.native if x is not None))
        return rep

    def spans(self, obj, blob, ctx=None):
        led = spans_mod.SpanLedger(len(blob), self.name)
        led.own(0, 4, "GameCube units/count", grade=provenance.SUP,
                claim="b1stream.sr2")
        for u in obj.units:
            led.own(u.offset, 64, "unit %02d/hull" % u.index,
                    grade=provenance.SUP, claim="b1stream.sr2")
            led.own(u.offset + 64, 128, "unit %02d/prism" % u.index,
                    grade=provenance.SUP, claim="b1stream.sr2")
            _chunk_spans(led, u.clump, u.offset + 192,
                         "unit %02d/clump" % u.index)
        return led.seal()

    def outline(self, obj, ctx=None):
        root = OutlineNode(
            "GameCube unit shells", kind=outline_mod.CONTAINER, offset=0,
            size=obj.size, grade=provenance.SUP, claim="b1stream.sr2",
            detail="%d units" % len(obj.units),
            fields=[("units", "%d [decoded]" % len(obj.units))], obj=obj)
        for u in obj.units:
            lo = min(c[1] for c in u.box)
            hi = max(c[1] for c in u.box)
            root.add(OutlineNode(
                "unit %02d" % u.index, offset=u.offset, size=u.size,
                grade=provenance.SUP, claim="b1stream.sr2",
                detail="%d geometries, %d GX meshes, prism %.1f..%.1f"
                       % (len(u.geometries),
                          sum(x is not None for x in u.native), lo, hi),
                fields=[("geometry %d" % k, "flags %#x, %d triangles, %d "
                         "vertices" % g) for k, g in
                        enumerate(u.geometries)]))
        return root

    def previews(self, obj, ctx=None):
        out = {preview.EXTENTS: [preview.VolumeTrack(
            "unit %02d prism" % u.index, [c[:3] for c in u.box],
            preview.VolumeTrack.BOX_EDGES, role="stream unit",
            grade=provenance.SUP, note="SRC3DBoxTag corners, big-endian")
            for u in obj.units]}
        scene = sr2_scene(obj)
        if scene.meshes:
            out[preview.SCENE] = scene
        return out
