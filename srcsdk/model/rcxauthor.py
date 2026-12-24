"""srcsdk.model.rcxauthor — Burnout 2 car objects built from a triangle list.

**What this adds** (RC23). The return route (`tools.rcxreturn`) wrote vertex
*positions* into the source's own strips, so a face added or removed in
Blender was refused, and a body that was not the donor's could not be made.
Every stage such a body needs already existed and was proven elsewhere:

    Blender triangles (positions + texture coordinates per corner)
        -> welded vertices                         `weld`
        -> one strip run, proved to draw exactly
           the triangle set asked for               `model.carencode.strip_and_check`
        -> batches of at most 64 with the seam      `model.vifencode.split_batches`
        -> packed arrays                            `model.vertexpack`
        -> a render-object chain                    `model.vifencode.encode_object`
        -> the container re-laid out around it      `codecs.rcxlayout.relayout`
        -> re-emitted, its verifier passing         `codecs.rcxwrite` / `rcfwrite`

`model.vehicletranscode` joined the same stages for a Burnout 3 car's strips
(the Hotshot bus, runtime-proven in PCSX2); this module joins them for a
triangle list, which is what an editor produces.

**What a rebuilt object carries**

* positions and texture coordinates: the author's, per corner;
* normals: area-weighted vertex normals of the new surface, shared across
  texture seams (the PS2 car pipeline does not shade by them -- `codecs.rcx.
  car_mesh`, +0.203 measured agreement -- but the array is emitted);
* the damage morph (`pXYZ2ADC`, race models only): transferred from the source
  car's own stored field (`DamageField`), sampled where the new vertex was
  before the edit (`model.rcxbody.BodyEdit`, inverted), so a panel that kept
  its place keeps its own damage and a moved one takes the damage of the
  place it came from. The rule and its hold-out calibration against retail are
  in *rc23/evidence/damage* and `DamageField`'s docstring;
* the second morph target's normal deltas: zero, as on all 3,419,512 corpus
  bytes (`ps2mesh.morph_normal_deltas`);
* the record (material colour, mesh flags, pipeline): the source object's of
  the same identity, unchanged.

**What can be removed.** A `main` object, a `flying` object, or a whole
flying slot (the slots after it close up and `mnNumFlying` follows: retail
COPCAR has seven). The wheel and both shadows are required and never removed.
"""
import collections
import math
import struct

from ..codecs import base as codec_base
from ..codecs import rcx as rcx_mod
from ..codecs import rcxlayout
from . import carencode, ps2mesh, rcxbody, vifencode
from . import vertexpack as vp

#: The object kinds whose chain this module rebuilds, by container.
REBUILDABLE = {".rcx": ("main", "flying", "shadow", "wheel"),
               ".rcf": ("main", "shadow", "wheel")}
#: Kinds an author may remove. A car without its wheel or shadow objects is
#: not a car the engine draws: those are refused.
REMOVABLE = ("main", "flying")
#: Corner positions and texture coordinates are welded at this many places.
WELD_PLACES = 6


class AuthorError(ValueError):
    """An authored object this module will not build, with the reason."""


def _parse(blob, path):
    return codec_base.get_codec("rcx").parse(blob,
                                             codec_base.Context(source=path))


# ------------------------------------------------------------ the mesh

Mesh = collections.namedtuple("Mesh", "positions uvs faces")


def weld(corners, uvs=None):
    """`Mesh` from per-face corners.

    `corners` is `[[(x, y, z)] * 3]`, one triple per triangle in the
    object's own space; `uvs` the parallel `[[(u, v)] * 3]` (engine
    convention), or None (a shadow has none). Two corners are one vertex when
    position and texture coordinate agree at `WELD_PLACES`; a degenerate
    triangle is dropped.
    """
    index = {}
    positions, coords, faces = [], [], []
    for f, tri in enumerate(corners):
        if len(tri) != 3:
            raise AuthorError("face %d has %d corners; triangulate first"
                              % (f, len(tri)))
        ids = []
        for c, p in enumerate(tri):
            p = tuple(float(x) for x in p[:3])
            if not all(math.isfinite(x) for x in p):
                raise AuthorError("face %d has a non-finite position" % f)
            uv = (tuple(float(x) for x in uvs[f][c][:2]) if uvs is not None
                  else (0.0, 0.0))
            key = (tuple(round(x, WELD_PLACES) for x in p),
                   tuple(round(x, WELD_PLACES) for x in uv))
            if key not in index:
                index[key] = len(positions)
                positions.append(p)
                coords.append(uv)
            ids.append(index[key])
        a, b, c = ids
        if a == b or b == c or a == c:
            continue
        if positions[a] == positions[b] or positions[b] == positions[c] or \
                positions[a] == positions[c]:
            continue
        faces.append((a, b, c))
    return Mesh(positions, coords, faces)


def vertex_normals(mesh):
    """Area-weighted normals, one per vertex, shared by every vertex at the
    same position (a texture seam does not crease the surface)."""
    acc = collections.defaultdict(lambda: [0.0, 0.0, 0.0])
    keyof = [tuple(round(c, WELD_PLACES) for c in p) for p in mesh.positions]
    for a, b, c in mesh.faces:
        pa, pb, pc = mesh.positions[a], mesh.positions[b], mesh.positions[c]
        u = rcxbody._sub(pb, pa)
        v = rcxbody._sub(pc, pa)
        n = (u[1] * v[2] - u[2] * v[1], u[2] * v[0] - u[0] * v[2],
             u[0] * v[1] - u[1] * v[0])
        for i in (a, b, c):
            s = acc[keyof[i]]
            s[0] += n[0]
            s[1] += n[1]
            s[2] += n[2]
    out = []
    for k in keyof:
        s = acc[k]
        length = math.sqrt(s[0] ** 2 + s[1] ** 2 + s[2] ** 2)
        out.append((0.0, 1.0, 0.0) if length < 1e-12 else
                   (s[0] / length, s[1] / length, s[2] / length))
    return out


# ------------------------------------------------------------ damage

class DamageField(object):
    """A source race model's stored damage (`pXYZ2ADC` deltas), sampled.

    `points` are car-space positions of every main and flying vertex (placed);
    `deltas` the three signed bytes each stores. `sample` returns, for each
    query, the inverse-distance weighted mean (power `POWER`) of its `K`
    nearest stored deltas, rounded and clamped to a signed byte, plus the
    distance to the nearest. Exact k-nearest (`model.rcxbody._Grid`), ties by
    index, so one input gives one output.

    **K and POWER are measured, not chosen** (*rc23/evidence/damage/
    HOLDOUT.json*, `rc23/tools/damage_holdout.py`): over the 22 retail race
    models, one stored position in ten was withheld and predicted from the
    rest, and separately one 10 cm block in ten (the case of a new panel, with
    no vertex millimetres away). Vector error in stored byte units (127 = 1.0),
    block split, 11,000-odd withheld positions:

        zero (no transfer)    median 7.35   p95 29.16   mean 10.72
        K=1                   median 1.00   p95 16.12   mean  3.73
        K=4, power 2          median 1.41   p95 15.03   mean  3.91   <- used
        K=16, power 1         median 2.24   p95 17.09   mean  4.77

    Transfer removes about two thirds of the error a zero morph would leave;
    K=4 at power 2 has the lowest tail on the block split and is within 0.2 of
    the lowest mean on both splits. What it cannot show: how a region far from
    any stored vertex should crumple. That is why queries are mapped back to
    where the vertex was before the edit (`build_chain`'s `to_source`).

    A delta is in the flying part's *local* frame for a flying object (the
    morph is applied to the object's own vertices before its matrix), so the
    field stores local deltas and a caller rotates nothing: every retail
    flying matrix and every one this route writes is a pure translation or a
    proper rotation applied to both targets alike.

    **The object's own envelope** (RC24, `envelope`). The field is the whole
    car's, so a rebuilt panel that now reaches where another object was
    (a new body over the removed bumper) took that object's damage: the
    independent verifier V-B2-AUTHOR-GEOMETRY found 15 of 703 vertices of
    DRIVEED's rebuilt `main[0]` above the largest delta the original
    `main[0]` stores (up to 122 against 38 stored-byte units, the bumper's).
    A sample is therefore shortened, keeping its direction, to the largest
    vector the source object of the same identity stores. The same hold-out
    with the envelope taken from each withheld vertex's own object (its
    training vertices only) is in *rc24/laneA/evidence/damage*.
    """

    K = 4
    POWER = 2.0

    def __init__(self, points, deltas, owners=None):
        if len(points) != len(deltas):
            raise ValueError("points and deltas differ in length")
        self.points = [tuple(float(c) for c in p) for p in points]
        self.deltas = [tuple(int(c) for c in d) for d in deltas]
        #: `(kind, index)` of the object each sample was read from.
        self.owners = list(owners) if owners is not None else \
            [None] * len(self.points)
        self._grid = rcxbody._Grid(self.points) if self.points else None

    @classmethod
    def of(cls, blob, path, car=None):
        car = car or _parse(blob, path)
        pts, dls, owners = [], [], []
        for o in car.objects:
            if o.kind not in ("main", "flying") or o.block is None:
                continue
            trans = car.placements_for(o)
            for bt in ps2mesh.batches(o.block):
                ps = ps2mesh._positions(blob, car.endian, bt.position)
                dl = ps2mesh.morph_deltas(blob, bt, car.endian)
                if len(dl) != len(ps):
                    continue
                for p, d in zip(ps, dl):
                    for t in trans:
                        pts.append(tuple(
                            rcx_mod.mesh_mod.transform_point(t, p)[:3]))
                        dls.append(d)
                        owners.append((o.kind, o.index))
        return cls(pts, dls, owners)

    def envelope(self, key):
        """The longest delta (stored-byte units) object `key` stores, or
        None when the field holds nothing of it."""
        best = None
        for owner, d in zip(self.owners, self.deltas):
            if owner == key:
                m = math.sqrt(d[0] * d[0] + d[1] * d[1] + d[2] * d[2])
                best = m if best is None else max(best, m)
        return best

    def sample(self, queries, k=None, power=None, envelope=None):
        """`(deltas, distance to the nearest)` per query; `envelope` (a
        length, or one per query) shortens a longer delta to it, keeping
        its direction and truncating toward zero so it never ends above."""
        k = k or self.K
        power = self.POWER if power is None else power
        out, dist = [], []
        if not self.points:
            return [(0, 0, 0)] * len(queries), [float("inf")] * len(queries)
        for n, q in enumerate(queries):
            near = self._grid.nearest(q, k)
            dd = [rcxbody._norm(rcxbody._sub(self.points[i], q)) for i in near]
            if dd[0] < 1e-9:
                val = self.deltas[near[0]]
                d0 = 0.0
            else:
                w = [1.0 / max(d, 1e-4) ** power for d in dd]
                s = sum(w)
                val = [sum(self.deltas[i][c] * wi for i, wi in zip(near, w))
                       / s for c in range(3)]
                val = tuple(int(max(-127, min(127, round(v)))) for v in val)
                d0 = dd[0]
            limit = envelope[n] if isinstance(envelope, (list, tuple)) \
                else envelope
            if limit is not None:
                length = math.sqrt(sum(c * c for c in val))
                if length > limit:
                    f = limit / length
                    val = tuple(int(c * f) for c in val)
            out.append(tuple(val))
            dist.append(d0)
        return out, dist


# ------------------------------------------------------------ the chains

def b2_run_triangles(indices, adc):
    """The triangles a run draws under **Generation 1's** rule: a suppressed
    kick ends the winding run, so the first kick after it has parity 0
    (`ps2mesh.adc_ends_strip`, 0.01% reversed over 377,160 `.tra` faces).
    `ps2mesh.build_mesh` applies the same rule when it decodes the chain."""
    out, run = [], 0
    for i in range(2, len(indices)):
        if adc[i]:
            run = 0
            continue
        a, b, c = indices[i - 2], indices[i - 1], indices[i]
        parity = run % 2
        run += 1
        if a == b or b == c or a == c:
            continue
        out.append((a, c, b) if parity else (a, b, c))
    return out


def b2_run(faces):
    """`(indices, adc)`: one strip run drawing exactly `faces`, winding
    included, under Generation 1's rule.

    `model.carencode`'s stripifier, without its pivot (which relies on the
    alternation running *through* a suppressed kick, Generation 2/3's rule).
    Every strip starts after its two suppressed vertices at parity 0, so a
    strip whose first triangle needs parity 1 is reversed when its length is
    odd (reversal flips the winding of an odd strip) and otherwise starts with
    one repeated vertex, a degenerate kick that advances the parity without
    drawing. Proved against `b2_run_triangles`; a mismatch raises.
    """
    strips = carencode.stripify(faces, pivots=False)
    indices, adc = [], []
    for strip, par, _suppressed in strips:
        if len(strip) < 3:
            continue
        strip = list(strip)
        if par and len(strip) % 2:
            strip = list(reversed(strip))
            par = 0
        if par:
            strip = [strip[0]] + strip
        for k, v in enumerate(strip):
            indices.append(v)
            adc.append(k < 2)
    want = collections.Counter(carencode.canonical(t) for t in faces)
    got = collections.Counter(carencode.canonical(t)
                              for t in b2_run_triangles(indices, adc))
    if want != got:
        raise AuthorError(
            "the strip run draws %d triangle(s) the mesh does not have and "
            "misses %d over %d; nothing is emitted"
            % (sum((got - want).values()), sum((want - got).values()),
               len(faces)))
    return indices, adc


def _stream(mesh, normals):
    indices, adc = b2_run(mesh.faces)
    return ([(mesh.positions[i], mesh.uvs[i], normals[i]) for i in indices],
            adc, indices)


#: The length a stored float normal has, by layout (measured RC23 audit
#: F2): **127.0** on every `.rcf` main normal (78,354 of 78,354 over six
#: cars; 283,682 of 283,682 over the corpus), **1.0** on every wheel normal.
#: A `.rcf` rebuilt with unit normals wrote them 127 times too short.
FLOAT_NORMAL_SCALE = {".rcf main": 127.0, "wheel": 1.0}


def pack_float_normals_g3(normals, n, scale=1.0):
    """`V4_32` grouped normals (`.rcf` main and wheel): per four vertices,
    four X, four Y, four Z as floats, each `scale` times the unit normal
    (`FLOAT_NORMAL_SCALE`). `ps2mesh._normals`' own layout."""
    groups = max((n + 3) // 4, 1)
    out = bytearray(groups * 3 * 16)
    for i in range(n):
        g, k = divmod(i, 4)
        for c in range(3):
            struct.pack_into("<f", out, g * 48 + c * 16 + k * 4,
                             float(normals[i][c]) * scale)
    return bytes(out)


def build_chain(ext, kind, mesh, damage=None, to_source=None, placement=None,
                envelope=None):
    """`(chain bytes, report)` for one object built from `mesh`.

    `damage` is the source's `DamageField` (race-model `main`/`flying`
    only); `placement` maps the object's own space to car space and
    `to_source` maps a car-space point of the edited body to where it was in
    the source, which is where its damage is sampled. `envelope` is the
    longest delta the source object of the same identity stores
    (`DamageField.envelope`); no transferred delta is longer.
    """
    ext = ext.lower()
    if kind not in REBUILDABLE.get(ext, ()):
        raise AuthorError("a %s %s object is not rebuilt" % (ext, kind))
    if not mesh.faces:
        raise AuthorError("the object has no triangles")
    normals = vertex_normals(mesh)
    stream, adc, _ix = _stream(mesh, normals)
    report = collections.OrderedDict(
        triangles=len(mesh.faces), vertices=len(mesh.positions),
        stream=len(stream))
    batches = []
    if kind == "shadow":
        for s, e in vifencode.split_batches(len(stream), kind):
            pos = bytearray(vp.pack_positions([v[0] for v in stream[s:e]], 4))
            for i, f in enumerate(adc[s:e]):
                struct.pack_into("<I", pos, i * 16 + 12,
                                 ps2mesh.ADC_BIT if f else 0)
            batches.append({"position": bytes(pos)})
        return vifencode.encode_object(batches, ext, kind), report
    if kind == "wheel":
        for s, e in vifencode.split_batches(len(stream), kind):
            seg = stream[s:e]
            n = len(seg)
            pos = bytearray(vp.pack_positions([v[0] for v in seg], 4))
            for i, f in enumerate(adc[s:e]):
                struct.pack_into("<I", pos, i * 16 + 12,
                                 ps2mesh.ADC_BIT if f else 0)
            batches.append({
                "position": bytes(pos),
                "uv": b"".join(struct.pack("<2f", *v[1]) for v in seg),
                "normal": pack_float_normals_g3(
                    [v[2] for v in seg], n, FLOAT_NORMAL_SCALE["wheel"])})
        report["wheel_vertices"] = len(stream)
        return vifencode.encode_object(batches, ext, kind), report
    deltas = None
    if ext == ".rcx":
        if damage is not None:
            to_car = placement or (lambda p: p)
            back = to_source or (lambda p: p)
            queries = [back(to_car(v[0])) for v in stream]
            deltas, dist = damage.sample(queries, envelope=envelope)
            report["damage_nearest_m"] = _summary(dist)
            if envelope is not None:
                report["damage_envelope"] = round(envelope, 3)
            report["damage_nonzero"] = sum(1 for d in deltas if any(d))
        else:
            deltas = [(0, 0, 0)] * len(stream)
            report["damage"] = "none"
    for s, e in vifencode.split_batches(len(stream), kind):
        seg = stream[s:e]
        n = len(seg)
        b = {"position": vp.pack_positions([v[0] for v in seg], 3),
             "uv": vp.pack_uvs([v[1] for v in seg])}
        if ext == ".rcx":
            b["normal"] = vp.pack_normals([v[2] for v in seg], n)
            b["xyz2adc"] = vp.pack_morph_adc(deltas[s:e], adc[s:e], n)
            b["normal2"] = vp.pack_morph_normals([], n)
        else:
            b["normal"] = pack_float_normals_g3(
                [v[2] for v in seg], n, FLOAT_NORMAL_SCALE[".rcf main"])
            b["adc"] = vp.pack_adc(adc[s:e], n)
        batches.append(b)
    return vifencode.encode_object(batches, ext, kind), report


def _summary(values):
    s = sorted(values)
    if not s:
        return {}

    def pct(p):
        x = (len(s) - 1) * p / 100.0
        lo = int(math.floor(x))
        hi = min(lo + 1, len(s) - 1)
        return round(s[lo] + (s[hi] - s[lo]) * (x - lo), 4)
    return {"median": pct(50), "p95": pct(95), "max": round(s[-1], 4)}


# ------------------------------------------------------------ the container

def _slot(kind, index):
    """`(rcxlayout table key, position in it)` for an object identity."""
    if kind == "main":
        return "main", index
    if kind == "flying":
        return "flying%d" % (index // rcx_mod.FLYING_INDEX_STRIDE), \
            index % rcx_mod.FLYING_INDEX_STRIDE
    if kind == "shadow":
        return "shadow%d" % index, 0
    if kind == "wheel":
        return "wheel", 0
    raise AuthorError("unknown object kind %r" % kind)


def replace_objects(blob, path, chains=None, removed=(), wheel_vertices=None):
    """The car with `chains` substituted and `removed` objects dropped.

    `chains` maps `(kind, index)` (source identities) to chain bytes;
    `removed` names identities to drop. Flying slots left empty close up and
    their matrices, caches and boxes move with them; `mnNumFlying` follows.
    Re-laid out by `codecs.rcxlayout` (in place first, compacted when the
    holes are too small), then re-emitted through the container writer so
    every derived field is recomputed. Raises `rcxwrite.OverBudget` when the
    result does not fit the engine's buffer.
    """
    chains = dict(chains or {})
    removed = set(removed)
    for key in removed:
        if key[0] not in REMOVABLE:
            raise AuthorError("%s[%d] cannot be removed: a Burnout 2 car "
                              "needs its wheel and shadow objects" % key)
    car = _parse(blob, path)
    groups = rcxlayout.read_objects(car, blob)
    for (kind, index), chain in chains.items():
        key, pos = _slot(kind, index)
        objs = groups.get(key) or []
        if pos >= len(objs):
            raise AuthorError("%s[%d] is not an object of this car"
                              % (kind, index))
        objs[pos].payload = chain
        if kind == "wheel":
            # The wheel's record +12 is its vertex count, not a length
            # (`rcxlayout.Object.size_field`); a caller replacing it says.
            if wheel_vertices is None:
                raise AuthorError("a rebuilt wheel needs its vertex count")
            objs[pos].size_field = wheel_vertices
    # Drop removed objects, highest position first so positions stay valid.
    for kind, index in sorted(removed, key=lambda k: _slot(*k), reverse=True):
        key, pos = _slot(kind, index)
        objs = groups.get(key) or []
        if pos < len(objs):
            del objs[pos]
    # Close up flying slots left empty.
    slots = [s for s in range(rcx_mod.MAX_FLYING_SLOTS)
             if groups.get("flying%d" % s)]
    for new, old in enumerate(slots):
        if new != old:
            groups["flying%d" % new] = groups["flying%d" % old]
            groups["flying%d" % old] = []
    return _relayout_and_emit(car, blob, groups, path, slots)


#: Per-slot header arrays that travel with a flying slot when the slots close
#: up: `(offset, stride)`. An unused slot holds zeros in all three, as retail
#: COPCAR's eighth does.
SLOT_ARRAYS = ((rcx_mod.OFF_FLYING_MATRICES, 64),
               (rcx_mod.OFF_FLYING_MATRIX_CACHE, 64),
               (rcx_mod.OFF_FLYING_BBOXES, 32))


def _relayout_and_emit(car, blob, groups, path, slots):
    """`slots` lists the source flying slots that remain, in their new
    order: new slot `i` was source slot `slots[i]`."""
    from ..codecs import rcfwrite, rcxwrite
    # In place first: whatever kept its length keeps its offset, which is
    # what leaves an unedited car byte-identical. A chain that grew past its
    # hole lands at the end of the file, though, so when the in-place layout
    # is larger than the source the compacted one is tried as well and the
    # smaller kept: the budget is the container's, and a rebuilt body near it
    # must not be refused for the sake of a small diff.
    raw = None
    try:
        raw, _plan = rcxlayout.relayout(car, blob, groups=groups, name=path)
    except (rcxlayout.NoRoom, rcxwrite.OverBudget):
        raw = None
    if raw is None or len(raw) > len(blob):
        try:
            packed, _plan = rcxlayout.relayout(car, blob, groups=groups,
                                               name=path, compact=True)
            if raw is None or len(packed) < len(raw):
                raw = packed
        except rcxwrite.OverBudget:
            if raw is None:
                raise
    buf = bytearray(raw)
    num_flying = len(slots) if any(o.kind == "flying" for o in car.objects) \
        else car.num_flying
    if any(o.kind == "flying" for o in car.objects) and \
            slots != list(range(car.num_flying)):
        old = bytes(buf)
        for off, stride in SLOT_ARRAYS:
            buf[off:off + stride * rcx_mod.MAX_FLYING_SLOTS] = \
                bytes(stride * rcx_mod.MAX_FLYING_SLOTS)
            for new, src in enumerate(slots):
                buf[off + stride * new:off + stride * (new + 1)] = \
                    old[off + stride * src:off + stride * (src + 1)]
    regenerated = _parse(bytes(buf), path)
    regenerated.num_flying = num_flying
    regenerated.num_vertices = regenerated.body_vertex_count()
    if path.lower().endswith(".rcf"):
        return rcfwrite.emit(regenerated, name=path, require_front_end=False)
    return rcxwrite.emit(regenerated, name=path)


def replace_chains(blob, path, chains):
    """`replace_objects` with chains only."""
    return replace_objects(blob, path, chains=chains)


# ------------------------------------------------------------ front end

#: `GsPS2RenderObjectCar` +44, the mesh class (measured RC23 over the 44
#: SLUS-20497 models): 1 the reflective paint body (colour 1.1), 2 and 4 the
#: other painted surfaces, 8..128 the lamp lenses, 256 the glass (colour
#: 0,0,0,0.5); a front-end model's main objects carry the same classes with
#: 0x8000 set, and 512, a dark tinted layer (alpha 0.15), which only it has.
REC_MESH_CLASS = 44
FRONT_END_BIT = 0x8000
#: Which front-end class a race-model class lands in: the lamp lenses have
#: no object of their own in a front-end model and join class 4.
FRONT_END_CLASS = {1: 1, 2: 2, 4: 4, 8: 4, 16: 4, 32: 4, 64: 4, 128: 4,
                   256: 256}


def mesh_class(blob, obj):
    return struct.unpack_from("<H", blob, obj.record_offset
                              + REC_MESH_CLASS)[0]


def frontend_from_race(race_blob, race_path, fe_blob, fe_path):
    """The front-end model rebuilt from the race model's body.

    Every race-model `main` and `flying` object (flying ones placed by their
    slot matrix) is grouped by its mesh class (`FRONT_END_CLASS`) into the
    front-end object of that class, rebuilt from those triangles
    (`build_chain`, no damage: a front-end model has one morph target); a
    front-end object no race class reaches (the 512 tint layer, which
    belonged to the old body) is removed. The wheel is the front-end model's
    own. The shadows and tags are then the race model's
    (`model.rcxshadow.sync`). Returns `(blob, facts)`.
    """
    race = _parse(race_blob, race_path)
    fe = _parse(fe_blob, fe_path)
    groups = collections.OrderedDict()
    for obj in race.objects:
        if obj.kind not in ("main", "flying") or obj.block is None:
            continue
        target = FRONT_END_CLASS.get(mesh_class(race_blob, obj))
        if target is None:
            continue
        mesh = rcx_mod.car_mesh(race_blob, obj.block, race.endian)
        if mesh is None:
            continue
        uvs = mesh.uvs[0] if mesh.uvs else [(0.0, 0.0)] * len(mesh.vertices)
        for t in race.placements_for(obj):
            pts = [tuple(rcx_mod.mesh_mod.transform_point(t, v)[:3])
                   for v in mesh.vertices]
            rows = groups.setdefault(target, ([], []))
            for tri in mesh.triangles:
                rows[0].append([pts[tri.a], pts[tri.b], pts[tri.c]])
                rows[1].append([uvs[tri.a], uvs[tri.b], uvs[tri.c]])
    chains, removed, rebuilt = {}, [], []
    for obj in fe.objects:
        if obj.kind != "main" or obj.block is None:
            continue
        cls = mesh_class(fe_blob, obj) & ~FRONT_END_BIT
        if cls in groups:
            corners, uvs = groups.pop(cls)
            chain, _report = build_chain(".rcf", "main",
                                         weld(corners, uvs))
            chains[("main", obj.index)] = chain
            rebuilt.append("main[%d]" % obj.index)
        else:
            removed.append(("main", obj.index))
    if groups:
        raise AuthorError(
            "the race model has surfaces of class %s and the front-end model "
            "has no object of that class to hold them"
            % ", ".join(str(c) for c in sorted(groups)))
    blob = replace_objects(fe_blob, fe_path, chains=chains, removed=removed)
    from . import rcxshadow
    blob, shared = rcxshadow.sync(race_blob, race_path, blob, fe_path)
    from ..tools import rcxreturn
    blob = rcxreturn.rederive_bbox(blob, fe_path)
    car = _parse(blob, fe_path)
    radius = derived_radius(car, car.object_radius)
    if radius != car.object_radius:
        buf = bytearray(blob)
        struct.pack_into(car.endian + "f", buf, rcx_mod.OFF_OBJECT_RADIUS,
                         radius)
        blob = bytes(buf)
    if "body shadow" in shared or "shadow[0]" in shared:
        rebuilt.append("shadow[0]")
    if "shadow[1]" in shared:
        rebuilt.append("shadow[1]")
    return blob, {"applied": [], "rebuilt": rebuilt,
                  "removed": ["%s[%d]" % k for k in removed],
                  "tags_authored": "tags" in shared,
                  "skin_painted": "skin" in shared,
                  "from_race": True}


# ------------------------------------------------------------ the radius

#: Retail `mrObjectRadius` against the farthest placed body vertex: 1.026 to
#: 1.278 over the 44 SLUS-20497 models; against the norm of the bounding
#: box's farthest corner, 0.938 to 1.050 (*rc23/evidence/radius.json*).
RADIUS_MIN_OVER_FARTHEST = 1.026


def derived_radius(car, carried):
    """The bounding sphere for a body that left the source's: the carried
    radius while it still holds the body with retail's own margin, otherwise
    the larger of the box corner's distance and that margin over the
    farthest vertex. An unedited or inward edit keeps the carried value."""
    far = 0.0
    for obj in car.geometry_objects():
        if obj.kind not in ("main", "flying"):
            continue
        mesh = rcx_mod._build_mesh(car, obj)
        if mesh is None:
            continue
        for t in car.placements_for(obj):
            for v in mesh.vertices:
                w = rcx_mod.mesh_mod.transform_point(t, v)
                far = max(far, math.sqrt(sum(c * c for c in w[:3])))
    need = far * RADIUS_MIN_OVER_FARTHEST
    if carried >= need:
        return carried
    corner = 0.0
    if car.bbox:
        lo, hi = car.bbox
        corner = math.sqrt(sum(max(abs(lo[i]), abs(hi[i])) ** 2
                               for i in range(3)))
    return max(need, corner)
