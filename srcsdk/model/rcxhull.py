"""srcsdk.model.rcxhull — a Burnout 2 car's collision cage follows its reshaped body.

**What the cage is** (`codecs.rcx._bounding_hull`, measured RC22 over the 22
SLUS-20497 race models, *rc22/research/b2-hull*): `mBoundingHull` at +5440,
784 bytes — 24 vertex slots `(x, y, z, w)`, 20 plane slots `(nx, ny, nz, d)`
with the normal outward and a point inside when `n·v <= d`, 32 one-byte edge
pairs, then the three counts and four bytes of padding. Used: 16, 19 or 21
vertices, 10-15 planes. The game collides the car with the world, other cars
and traffic through it (`GEOMETRY_ROLE_DATABASE.md` R8; `CCollidingBody`
`DoHullHullCollision` and its siblings).

**It cannot be derived from the body.** It is a hand-made low-poly cage: 0 of
390 cage vertices are render vertices, no convex-hull, box or k-DOP rule
reproduces it (best median overlap 0.84), three topologies recur with
coordinates fitted per car. So a writer that rebuilt it from the geometry
would replace Criterion's cage with a guess, and one that carries it leaves
the cage where the old body was: after a 0.20 m roof raise the cage top sits
0.20 m inside the new roof on every car.

**The rule here: each face keeps its clearance over the body it covers.**
Every source body position (main and flying, placed) belongs to the cage
face it lies most outward of, which partitions the body among the faces.
A face moves along its own normal by the change of its body's outermost
extent (`face_shifts`). Each used cage vertex then moves by the least-squares
solution of its faces' moves (every face it defines or lies on), with the
nearby body's
own move (inverse-distance weighted over its `NEAREST` closest positions;
where coincident shells moved differently, the move farthest outward counts)
as a weak tie-break for a direction no face pins (`vertex_move`). Topology,
edges, counts, padding and unused slots are carried byte for byte. Each plane
whose three defining vertices moved is re-derived through the same three
vertices, oriented away from the cage's centroid; a plane none of whose
vertices moved keeps its bytes. A retail plane passes through exactly three
of its face's vertices (re-derivation matches retail within 1e-4 on 202 of
254 planes, 2.7e-3 at worst), so the three are chosen from the source cage:
the vertices within `ON_PLANE` of the plane spanning the largest triangle.

**Measured** (*rc22c2/evidence/cage-rules*): over the 22 race models and five
edits through the generator (a 0.20 m roof raise, the same on one of two
coincident shells, a 1.3 x widening with the doors left in place, a 0.10 m
shift, a 0.9 x narrowing), the cage's clearance in each of six directions
stays within 0.112 m of retail's at worst (carried: 0.365) and the share of
body positions outside it rises by at most 8.2 points (carried: 45.3). Two
simpler rules were measured and dropped: inverse-distance weighting alone
(worst 0.263 m; it follows the nearest surface, so a widened body beside
unmoved doors left the cage inside it) and a move along each vertex's
normal (worst 0.227 m; corner normals are diagonal).

**Measured limits** (V-B2-HULL; *rc22c2/evidence/cage-rules/RESULT2.json*):
a cage vertex shared by more faces than it has degrees of freedom cannot
follow every face's shift, so some vertices end up outside a face of their
own cage by a median 0.05 m more than retail's own worst (0.15 m at worst;
retail cages already hold vertices up to 0.19 m outside their planes), and a
symmetric edit can leave the cage up to 0.10 m lopsided where the retail
partition is not mirror-symmetric. Solving against only the faces a vertex
defines (the first form of this rule) also let the cage drift 0.05 m in
directions the edit did not move; using every face it lies on brought that
to 0.009 m. Writing each moved plane as its own translation instead of
through three vertices was measured and changes neither.

**RC24: two rules, symmetric, and the one that keeps retail's slack**
(`cage_moves`). The rule above moves every face parallel to itself. The
independent verifier replayed the A4 journey's 0.35 m roof raise on DRIVEED
(V-B2-RESHAPE-FOLLOW-A4): the windscreen face's body is the hood (unmoved) and
the roof (raised), so the face rose whole and dragged its hood end up 0.29 m,
while the roof vertices, shared with faces whose body did not rise, fell
short; 167 of 421 raised body vertices were outside the cage against 8
before. A second rule (`_solve_tilted`) lets each face tilt with the body
under it (`face_fields`) before keeping its clearance (`face_clearance`), and
a third (`_solve_boxed`) carries the cage with the body's box first, for a
body replaced whole. And V-B2-AUTHOR-GEOMETRY found a symmetric new body
(x +-0.943) given a cage of x -1.122..1.046: retail cages pair vertex for
vertex across the car's plane of symmetry but not face for face, so the rules
are made mirror-consistent (`symmetric`), and a body that is its own mirror
image gets a cage that is one (`mirrored_positions`). No rule wins every edit
(measured over the 22 race models and six edits, each of the three kept on
some), so the product computes each and keeps the cage whose fit on the
edited body (`fit`: 95th percentile and largest distance of body vertices
outside it, share outside, extent beyond the body in six directions) is
nearest the retail cage's fit on the source body (`slack_change`). Over those
132 cases the summed departure from retail's slack fell from a mean 0.102
(worst 0.562) under the rule above to 0.071 (worst 0.291), and the lopsidedness
a symmetric edit adds from up to 0.137 m to 0.007 m
(*rc24/laneA/REPORT.md*).

**Flying-part boxes** (`mFlyingBBoxes`, eight floats per slot: the maximum
corner, a pad, the minimum corner, a pad) are the local-space bounding box of
the slot's flying objects (exact on 169 of 175 retail slots, within 2.5 cm on
all). A box whose slot's geometry moved is shifted face by face by the move
of its local bounding box, which keeps Criterion's slack on the six inexact
slots.

**Front-end models** (`.rcf`) hold no cage (the flag and counts are
uninitialized on 22 of 22) and no flying objects; they are returned unchanged.
An untouched car is returned unchanged too: nothing is written when no body
vertex moved.
"""
import math
import struct

from ..codecs import base as codec_base
from ..codecs import rcx as rcx_mod
from . import rcxbody

#: How many source body vertices sample the displacement at a cage vertex.
#: The body edit and its sampler live in `model.rcxbody` (RC23), the one owner
#: the shadow and the tags read as well; restated here for older callers.
NEAREST = rcxbody.NEAREST
#: A source cage vertex within this distance of a plane lies on it.
ON_PLANE = 2e-3
#: A displacement smaller than this is no move (float32 round trip noise).
MOVED = rcxbody.MOVED
#: How strongly the nearby body's own move holds a cage vertex where its
#: faces leave a direction free (`vertex_move`); the faces' shifts dominate.
WEAK = 0.05

HULL = rcx_mod.OFF_BOUNDING_HULL
VERTS, PLANES, EDGES, COUNTS = 0, 384, 704, 768
VERT_SLOTS, PLANE_SLOTS, EDGE_SLOTS = 24, 20, 32


def _parse(blob, path):
    codec = codec_base.get_codec("rcx")
    return codec.parse(blob, codec_base.Context(source=path))


def has_cage(car):
    """True when the car carries a usable cage (every retail race model)."""
    h = car.bounding_hull
    return bool(h) and car.bounding_hull_flag == 1 and \
        0 < h["num_verts"] <= VERT_SLOTS and \
        0 < h["num_planes"] <= PLANE_SLOTS and \
        0 < h["num_edges"] <= EDGE_SLOTS


def cage(blob, car):
    """`(vertices, planes)` of the used slots, as float tuples."""
    e = car.endian
    h = car.bounding_hull
    verts = [struct.unpack_from(e + "4f", blob, HULL + VERTS + 16 * i)
             for i in range(h["num_verts"])]
    planes = [struct.unpack_from(e + "4f", blob, HULL + PLANES + 16 * i)
              for i in range(h["num_planes"])]
    return verts, planes


def _body(car, blob):
    """`{(kind, index, placement): [placed (x, y, z)]}` of main and flying.
    `model.rcxbody.placed_body`, kept under its old name."""
    return rcxbody.placed_body(car, blob)


def _local_flying(car):
    """`{slot: [(x, y, z)]}`: each flying slot's vertices in local space."""
    out = {}
    for obj in car.geometry_objects():
        if obj.kind != "flying":
            continue
        mesh = rcx_mod._build_mesh(car, obj)
        if mesh is not None:
            out.setdefault(obj.index // 100, []).extend(
                tuple(v[:3]) for v in mesh.vertices)
    return out


def _sub(a, b):
    return (a[0] - b[0], a[1] - b[1], a[2] - b[2])


def _cross(a, b):
    return (a[1] * b[2] - a[2] * b[1], a[2] * b[0] - a[0] * b[2],
            a[0] * b[1] - a[1] * b[0])


def _dot(a, b):
    return a[0] * b[0] + a[1] * b[1] + a[2] * b[2]


def _norm(a):
    return math.sqrt(_dot(a, a))


def defining_vertices(verts, plane):
    """The three cage vertices a plane passes through: those within
    `ON_PLANE` of it (at least the three nearest) spanning the largest
    triangle. Index order is ascending, ties broken by the first found."""
    n, d = plane[:3], plane[3]
    dist = sorted(range(len(verts)),
                  key=lambda i: (abs(_dot(verts[i][:3], n) - d), i))
    on = [i for i in dist if abs(_dot(verts[i][:3], n) - d) < ON_PLANE]
    if len(on) < 3:
        on = dist[:3]
    best = None
    for x in range(len(on)):
        for y in range(x + 1, len(on)):
            for z in range(y + 1, len(on)):
                a, b, c = (verts[on[x]][:3], verts[on[y]][:3],
                           verts[on[z]][:3])
                area = _norm(_cross(_sub(b, a), _sub(c, a)))
                if best is None or area > best[0]:
                    best = (area, tuple(sorted((on[x], on[y], on[z]))))
    return best[1]


def plane_through(verts, triple, centroid):
    """The outward plane `(nx, ny, nz, d)` through three cage vertices."""
    a, b, c = (verts[i][:3] for i in triple)
    n = _cross(_sub(b, a), _sub(c, a))
    length = _norm(n)
    if length == 0.0:
        return None
    n = (n[0] / length, n[1] / length, n[2] / length)
    d = _dot(n, a)
    if _dot(n, centroid) - d > 0:
        n, d = (-n[0], -n[1], -n[2]), -d
    return (n[0], n[1], n[2], d)


#: The shell rule and the displacement sampler, now owned by `model.rcxbody`
#: (RC23) so the shadow and the tags read the same field the cage does.
shells = rcxbody.shells
displacement = rcxbody.displacement


def vertex_normal(verts, planes, i, middle):
    """The outward direction of cage vertex `i`: the mean normal of the
    planes it lies on (within `ON_PLANE`), or, for a vertex on none of them
    (retail cages have some), the direction from the cage's centre."""
    v = verts[i][:3]
    n = [0.0, 0.0, 0.0]
    for plane in planes:
        if abs(_dot(v, plane[:3]) - plane[3]) < ON_PLANE:
            for k in range(3):
                n[k] += plane[k]
    if _norm(n) < 1e-6:
        n = list(_sub(v, middle))
    length = _norm(n) or 1.0
    return tuple(c / length for c in n)


def face_shifts(points, moves, planes):
    """Per plane, how far the body's outer surface under that face moved
    along its normal. Each body position belongs to the face it lies most
    outward of (the largest `n·p - d`), which partitions the body among the
    faces; a face's shift is the change of its largest `n·p` over its own
    positions. `None` for a face no position belongs to."""
    best = [None] * len(planes)
    after = [None] * len(planes)
    for p, m in zip(points, moves):
        j = max(range(len(planes)),
                key=lambda k: (_dot(p, planes[k][:3]) - planes[k][3], -k))
        n = planes[j][:3]
        a = _dot(p, n)
        b = a + _dot(m, n)
        best[j] = a if best[j] is None else max(best[j], a)
        after[j] = b if after[j] is None else max(after[j], b)
    return [None if best[j] is None else after[j] - best[j]
            for j in range(len(planes))]


def face_shifts_sets(points, after_points, planes):
    """`face_shifts` for a body whose topology changed (RC23): the source
    and the edited body are read as two sets, each partitioned among the
    source cage's faces by where its own positions lie, so geometry that was
    added (a spoiler, a raised cabin built new) lifts the face it lies
    under even though no source vertex moved there. `None` for a face
    neither set reaches; a face only the edited body reaches shifts from the
    face's own plane."""
    def outer(pts):
        best = [None] * len(planes)
        for p in pts:
            j = max(range(len(planes)),
                    key=lambda k: (_dot(p, planes[k][:3]) - planes[k][3], -k))
            a = _dot(p, planes[j][:3])
            best[j] = a if best[j] is None else max(best[j], a)
        return best
    before, after = outer(points), outer(after_points)
    out = []
    for j, plane in enumerate(planes):
        if after[j] is None:
            out.append(None)
        elif before[j] is None:
            out.append(max(0.0, after[j] - plane[3]))
        else:
            out.append(after[j] - before[j])
    return out


def _solve3(a, b):
    """`x` with `a x = b` for a 3x3 `a` (Gaussian elimination, pivoted)."""
    m = [list(a[i]) + [b[i]] for i in range(3)]
    for c in range(3):
        r = max(range(c, 3), key=lambda i: abs(m[i][c]))
        m[c], m[r] = m[r], m[c]
        if abs(m[c][c]) < 1e-12:
            return None
        for i in range(3):
            if i != c:
                f = m[i][c] / m[c][c]
                m[i] = [m[i][k] - f * m[c][k] for k in range(4)]
    return tuple(m[i][3] / m[i][i] for i in range(3))


def vertex_move(normals_shifts, sideways):
    """The move of a cage vertex: least squares over its faces' shifts
    (`n·dv = shift`), with `WEAK` times the nearby body's own move as the
    tie-break where the faces do not pin a direction."""
    a = [[WEAK if i == k else 0.0 for k in range(3)] for i in range(3)]
    b = [WEAK * sideways[i] for i in range(3)]
    for n, shift in normals_shifts:
        for i in range(3):
            b[i] += n[i] * shift
            for k in range(3):
                a[i][k] += n[i] * n[k]
    return _solve3(a, b) or sideways


def _centroid(verts):
    return tuple(sum(v[k] for v in verts) / len(verts) for k in range(3))


def _owner(p, planes):
    """The face body position `p` lies most outward of (ties: lowest)."""
    return max(range(len(planes)),
               key=lambda k: (_dot(p, planes[k][:3]) - planes[k][3], -k))


def face_clearance(points, moves, before, after):
    """Per face, how much farther the body's outermost point under it now
    sits beyond it: `max(n'·p' - d')` over the face's own body positions
    against the tilted plane, minus `max(n·p - d)` before (RC24). The body
    is partitioned among the faces once, on the source cage (`_owner`). A
    face whose clearance is kept shifts by 0; `None` for a face no body
    position belongs to."""
    lo = [None] * len(before)
    hi = [None] * len(before)
    for p, m in zip(points, moves):
        j = _owner(p, before)
        a = _dot(p, before[j][:3]) - before[j][3]
        q = (p[0] + m[0], p[1] + m[1], p[2] + m[2])
        b = _dot(q, after[j][:3]) - after[j][3]
        lo[j] = a if lo[j] is None else max(lo[j], a)
        hi[j] = b if hi[j] is None else max(hi[j], b)
    return [None if lo[j] is None else hi[j] - lo[j]
            for j in range(len(before))]


def face_clearance_sets(points, after_points, before, after):
    """`face_clearance` for a body whose topology changed: the source and
    the edited body read as two sets, each partitioned by its own cage (the
    source's, the tilted one), so geometry built new under a face lifts it
    though no source vertex moved there. A face only the edited body reaches
    shifts only as far as the body pokes beyond it; one it does not reach
    keeps its tilted place (`None`)."""
    def outer(pts, planes):
        best = [None] * len(planes)
        for p in pts:
            j = _owner(p, planes)
            a = _dot(p, planes[j][:3]) - planes[j][3]
            best[j] = a if best[j] is None else max(best[j], a)
        return best
    lo, hi = outer(points, before), outer(after_points, after)
    out = []
    for j in range(len(before)):
        if hi[j] is None:
            out.append(None)
        elif lo[j] is None:
            out.append(max(0.0, hi[j]))
        else:
            out.append(hi[j] - lo[j])
    return out


def _axes(n):
    """Two unit vectors spanning the plane with normal `n`."""
    e = min(((1.0, 0.0, 0.0), (0.0, 1.0, 0.0), (0.0, 0.0, 1.0)),
            key=lambda a: abs(_dot(a, n)))
    u = _cross(n, e)
    lu = _norm(u) or 1.0
    u = (u[0] / lu, u[1] / lu, u[2] / lu)
    return u, _cross(n, u)


def face_fields(points, moves, planes):
    """Per face, how far the body under it moved along its normal, as a
    plane-linear field `shift(at)` fitted to the face's own body positions
    (RC24), or None for a face no position belongs to.

    A face's positions are the body's that lie most outward of it on the
    source cage (`_owner`); each counts by how near the face it lies before
    or after its move, whichever is nearer (`exp((g - g_max) /
    FIELD_DEPTH)`, `g = n·p - d`), so the surface under the face speaks --
    including a panel the edit pushed out through it -- and the interior
    behind it barely does. The fit is `a + b·x` over the face's own plane
    coordinates (least squares, weighted); a field that cannot be fitted
    (fewer than three positions, or all on a line) is its weighted mean.
    Evaluated at a cage vertex it is clamped to the range of the moves it was
    fitted to, so no vertex moves farther than any of the body under it."""
    rows = [[] for _ in planes]
    for p, m in zip(points, moves):
        j = _owner(p, planes)
        g = _dot(p, planes[j][:3]) - planes[j][3]
        s = _dot(m, planes[j][:3])
        rows[j].append((p, s, max(g, g + s)))
    out = []
    for j, plane in enumerate(planes):
        if not rows[j]:
            out.append(None)
            continue
        n = plane[:3]
        u, w = _axes(n)
        top = max(r[2] for r in rows[j])
        lo = min(r[1] for r in rows[j])
        hi = max(r[1] for r in rows[j])
        # Weighted normal equations for s = a + bu*x + bw*y.
        m3 = [[0.0] * 3 for _ in range(3)]
        rhs = [0.0] * 3
        sw = ss = 0.0
        for p, s, g in rows[j]:
            wt = math.exp((g - top) / FIELD_DEPTH)
            f = (1.0, _dot(p, u), _dot(p, w))
            for r in range(3):
                rhs[r] += wt * f[r] * s
                for c in range(3):
                    m3[r][c] += wt * f[r] * f[c]
            sw += wt
            ss += wt * s
        coef = _solve3(m3, rhs) if len(rows[j]) >= 3 else None
        mean = ss / sw if sw else 0.0

        def field(at, coef=coef, mean=mean, u=u, w=w, lo=lo, hi=hi):
            if coef is None:
                return mean
            s = coef[0] + coef[1] * _dot(at, u) + coef[2] * _dot(at, w)
            return max(lo, min(hi, s))
        out.append(field)
    return out


def _faces_at(verts, planes, triples):
    """Per cage vertex, the faces it defines or lies on."""
    return [[j for j, plane in enumerate(planes)
             if i in triples[j]
             or abs(_dot(v[:3], plane[:3]) - plane[3]) < ON_PLANE]
            for i, v in enumerate(verts)]


def _solve_parallel(verts, planes, triples, edit):
    """RC22 Candidate 2's rule, unchanged: each face moves parallel by the
    change of its body's outermost extent (`face_shifts`, or
    `face_shifts_sets` for a rebuilt body), each vertex by least squares
    over its faces, the nearby body's own move (`model.rcxbody`'s
    inverse-distance field) breaking the tie where no face pins a
    direction."""
    middle = _centroid(verts)
    if edit.corresponded:
        shifts = face_shifts(edit.points, edit.moves, planes)
    else:
        shifts = face_shifts_sets(edit.points, edit.after_points, planes)
    faces_at = _faces_at(verts, planes, triples)
    out = []
    for i, v in enumerate(verts):
        near = edit.displacement(v[:3], vertex_normal(verts, planes, i,
                                                      middle))
        faces = []
        for j in faces_at[i]:
            shift = shifts[j]
            if shift is None:
                shift = _dot(near, planes[j][:3])
            faces.append((planes[j][:3], shift))
        out.append(vertex_move(faces, near))
    return out


def _keep_clearance(verts, planes, triples, edit, first):
    """`first` (one move per cage vertex) corrected so that each face, tilted
    through its moved vertices, keeps its clearance over the body it covers
    (`face_clearance`, or `face_clearance_sets` for a rebuilt body), solved
    per vertex by least squares with `first`'s place as the tie-break."""
    middle = _centroid(verts)
    faces_at = _faces_at(verts, planes, triples)
    warped = [tuple(v[k] + first[i][k] for k in range(3))
              for i, v in enumerate(verts)]
    c1 = _centroid(warped)
    before, after = [], []
    for j, plane in enumerate(planes):
        triple = triples[j]
        if max(max(abs(c) for c in first[i]) for i in triple) <= MOVED:
            before.append(plane)
            after.append(plane)
            continue
        # The source plane re-derived through the same three vertices, so
        # a translation shifts no face (retail planes pass through their
        # three within 2.7e-3, not exactly).
        b = plane_through(verts, triple, middle) or plane
        before.append(b)
        after.append(plane_through(warped, triple, c1) or b)
    if edit.corresponded:
        shifts = face_clearance(edit.points, edit.moves, before, after)
    else:
        shifts = face_clearance_sets(edit.points, edit.after_points, before,
                                     after)
    out = []
    for i in range(len(verts)):
        rows = [(after[j][:3], shifts[j]) for j in faces_at[i]
                if shifts[j] is not None]
        dv = vertex_move(rows, (0.0, 0.0, 0.0)) if rows else (0.0, 0.0, 0.0)
        out.append(tuple(first[i][k] + dv[k] for k in range(3)))
    return out


def _solve_tilted(verts, planes, triples, edit):
    """RC24's rule: each face first moves with the body under it as a
    plane-linear field (`face_fields`), so it tilts where that body moved
    unevenly, each vertex solving its faces' fields at its own place (the
    nearby body's own move breaking the tie); then each tilted face keeps
    its clearance (`_keep_clearance`)."""
    middle = _centroid(verts)
    faces_at = _faces_at(verts, planes, triples)
    fields = face_fields(edit.points, edit.moves, planes)
    first = []
    for i, v in enumerate(verts):
        near = edit.displacement(v[:3], vertex_normal(verts, planes, i,
                                                      middle))
        rows = [(planes[j][:3], fields[j](v[:3])) for j in faces_at[i]
                if fields[j] is not None]
        first.append(vertex_move(rows, near) if rows else near)
    return _keep_clearance(verts, planes, triples, edit, first)


def _solve_boxed(verts, planes, triples, edit):
    """RC24's rule for a body that changed as a whole: the cage is first
    carried by the per-axis map of the source body's box onto the edited
    body's (`model.rcxbody._box_map`, the rule a rebuilt object's positions
    already follow), which keeps retail's slack in proportion; then each
    face keeps its clearance (`_keep_clearance`). For a new body the moves
    a correspondence would give do not exist (`model.rcxbody`'s are the
    nearest new vertex after the same box map), and V-B2-AUTHOR-GEOMETRY's
    replaced DRIVEED body got a cage 0.10-0.18 m wider than the body on
    each side, against retail's 0.02."""
    mapping = rcxbody._box_map(rcxbody._box(edit.points),
                               rcxbody._box(edit.after_points))
    first = [_sub(mapping(v[:3]), v[:3]) for v in verts]
    return _keep_clearance(verts, planes, triples, edit, first)


def _support(points, n, q):
    """The `q` quantile of `n·p` over `points` (the body's reach along `n`,
    with its outermost `1 - q` share left out)."""
    s = sorted(_dot(p, n) for p in points)
    return s[min(len(s) - 1, int(q * (len(s) - 1) + 0.5))]


def _solve_refit(verts, planes, triples, edit):
    """RC24's rule for a body replaced whole (Lane P): each face is re-fitted
    to the new outline. It stays parallel to itself, and its offset becomes
    the new body's reach along its normal plus the clearance it had over the
    source body's (`_support`, the `REFIT_QUANTILE` quantile over every body
    position, so a mirror or an aerial on either body does not set a face);
    each vertex is the least-squares meet of its faces, the box-mapped place
    (`_solve_boxed`'s first move) holding what its faces leave free.

    The other rules read a face's body through a partition made on the
    source cage, which a different outline does not respect: on the
    author-disc journey's replaced DRIVEED body the cage stood 0.44 m above
    the new roof and 0.39 m beyond its nose (retail 0.03 and 0.0), with 29%
    of the body outside it. Measured (*rc24/laneP/REPORT.md*): kept by
    `cage_moves` where it fits best, it lowers the summed departure from
    retail slack on 462 retail bodies swapped into each other's slots and
    on the author-disc and box bodies, and the departure from the donor
    car's own retail cage on the same bodies; a cage over a boxy body can
    be wider in x than the other rules' (its chamfer faces clear the box's
    corners)."""
    before = [_support(edit.points, p[:3], REFIT_QUANTILE) for p in planes]
    after = [_support(edit.after_points, p[:3], REFIT_QUANTILE)
             for p in planes]
    mapping = rcxbody._box_map(rcxbody._box(edit.points),
                               rcxbody._box(edit.after_points))
    faces_at = _faces_at(verts, planes, triples)
    out = []
    for i, v in enumerate(verts):
        held = _sub(mapping(v[:3]), v[:3])
        rows = [(planes[j][:3], after[j] - before[j]) for j in faces_at[i]]
        out.append(vertex_move(rows, held))
    return out


#: The share of a body's reach `_solve_refit` reads (`_support`): 0.98
#: (*rc24/laneP/evidence*; 0.95, 0.99, 0.995, and 1.0 measured).
REFIT_QUANTILE = 0.98
#: How fast a body position's say in its face's move falls with its depth
#: behind the face's outermost position (`face_fields`), metres.
FIELD_DEPTH = 0.05
#: A cage vertex pairs with the mirror image of another (x -> -x) within
#: this distance, metres. Retail: worst 0.0113 m over the 22 race models,
#: every cage pairs completely (*rc24/laneA/evidence/cage-mirror.txt*).
MIRROR_TOL = 0.02
#: A body position outside its cage by more than this counts as outside
#: (`fit`), metres.
OUTSIDE = 1e-3
#: The six box directions `fit` reads the cage's extent beyond the body in.
DIRECTIONS = ((0, 1), (0, -1), (1, 1), (1, -1), (2, 1), (2, -1))


def mirror_pairs(verts):
    """`[partner index]`: each cage vertex's mirror twin (itself on the
    axis), matched closest first and one to one, or None when some vertex
    has no twin within `MIRROR_TOL`."""
    n = len(verts)
    rows = sorted((_norm(_sub(verts[i][:3], (-verts[k][0], verts[k][1],
                                             verts[k][2]))), i, k)
                  for i in range(n) for k in range(i, n))
    partner = [None] * n
    for d, i, k in rows:
        if d > MIRROR_TOL:
            break
        if partner[i] is None and partner[k] is None:
            partner[i], partner[k] = k, i
    return None if None in partner else partner


def symmetric(solve, verts, planes, triples, edit):
    """`solve`'s moves made mirror-consistent (RC24).

    Retail cages are mirror images vertex for vertex (`mirror_pairs`) but
    not face for face: a vertex and its twin lie on different numbers of
    faces, so one rule moved them differently (V-B2-AUTHOR-GEOMETRY: a new
    body of x +-0.943 got a cage of x -1.122..1.046; RC22's own measured
    limit, a symmetric edit up to 0.10 m lopsided). Each move is the mean of
    the rule's answer for the vertex and the mirror image of its answer for
    the twin under the mirrored edit (`model.rcxbody.BodyEdit.mirrored`): an
    asymmetric edit keeps its asymmetry, since the mirrored edit moves the
    twin as the edit moves the vertex, and a symmetric one gives
    mirror-image moves. A cage without a complete pairing keeps the single
    answer."""
    moves = solve(verts, planes, triples, edit)
    partner = mirror_pairs(verts)
    if partner is None:
        return moves
    twin = solve(verts, planes, triples, edit.mirrored())
    return [((m[0] - twin[partner[i]][0]) / 2.0,
             (m[1] + twin[partner[i]][1]) / 2.0,
             (m[2] + twin[partner[i]][2]) / 2.0)
            for i, m in enumerate(moves)]


def written(verts, planes, moves):
    """`(vertices, planes, moved)`: the cage `follow` writes for `moves`.
    A plane whose three defining vertices include a moved one is re-derived
    through them, oriented away from the new centroid; the others keep
    their own values."""
    moved = set(i for i, dv in enumerate(moves)
                if max(abs(c) for c in dv) > MOVED)
    warped = [(v[0] + dv[0], v[1] + dv[1], v[2] + dv[2], v[3])
              if i in moved else v
              for i, (v, dv) in enumerate(zip(verts, moves))]
    centroid = _centroid(warped)
    out = []
    for plane in planes:
        triple = defining_vertices(verts, plane)
        new = None
        if moved.intersection(triple):
            new = plane_through(warped, triple, centroid)
        out.append(new if new is not None else plane)
    return warped, out, moved


def fit(verts, planes, body):
    """How a cage sits on a body: per body position its signed distance
    outside the cage (`max(n·p - d)`), summarised as the 95th percentile,
    the largest and the share outside (`OUTSIDE`), and the cage's extent
    beyond the body in each of `DIRECTIONS`."""
    g = sorted(max(_dot(p, pl[:3]) - pl[3] for pl in planes) for p in body)
    ext = [max(s * v[a] for v in verts) - max(s * p[a] for p in body)
           for a, s in DIRECTIONS]
    return {"p95": g[int(0.95 * (len(g) - 1) + 0.5)], "max": g[-1],
            "outside": sum(1 for x in g if x > OUTSIDE) / float(len(g)),
            "extent": ext}


def slack_change(before, after):
    """How far a cage's fit on the edited body is from the retail cage's
    fit on the source body: the change of the 95th percentile, of the
    largest and of the share outside, plus the worst change of extent (RC22
    Candidate 2's measure), summed (metres and shares alike)."""
    return (abs(after["p95"] - before["p95"])
            + abs(after["max"] - before["max"])
            + abs(after["outside"] - before["outside"])
            + max(abs(a - b) for a, b in zip(before["extent"],
                                             after["extent"])))


#: The rules `cage_moves` chooses between, in the order a tie keeps.
RULES = (("parallel", _solve_parallel), ("tilted", _solve_tilted),
         ("boxed", _solve_boxed))
#: Added to `RULES` when no object kept its topology's correspondence (a
#: body rebuilt or replaced): `_solve_refit` reads the two bodies as
#: outlines, which a correspondence makes unnecessary.
REPLACED_RULES = (("refit", _solve_refit),)
#: A body is its own mirror image when every position has a twin (x -> -x)
#: this near, meters. No retail body is (`rc24/laneA/evidence`: 267 to
#: 1,245 positions per car without one, exhausts and fuel caps); a body an
#: author builds symmetric in Blender is, to float precision.
MIRROR_BODY_TOL = 1e-3


def mirror_symmetric(points):
    """True when every position in `points` has a mirror twin (x -> -x)
    within `MIRROR_BODY_TOL`."""
    if not points:
        return False
    grid = rcxbody._Grid(points, cell=0.1)
    for p in points:
        twin = (-p[0], p[1], p[2])
        if _norm(_sub(points[grid.nearest(twin, 1)[0]], twin)) > \
                MIRROR_BODY_TOL:
            return False
    return True


def mirrored_positions(verts, moves, partner):
    """`moves` such that each cage vertex lands at the mean of its own
    place and its twin's mirrored: an exactly symmetric cage."""
    out = []
    for i, (v, m) in enumerate(zip(verts, moves)):
        k = partner[i]
        w = (v[0] + m[0], v[1] + m[1], v[2] + m[2])
        t = (-(verts[k][0] + moves[k][0]), verts[k][1] + moves[k][1],
             verts[k][2] + moves[k][2])
        out.append(tuple((w[c] + t[c]) / 2.0 - v[c] for c in range(3)))
    return out


def cage_moves(verts, planes, edit, report=None):
    """Each used cage vertex's move under `edit` (RC24).

    **Three rules, and the cage that fits as retail's fits.** RC22
    Candidate 2's rule (`_solve_parallel`) moves every face parallel to
    itself by the change of the outermost body under it. A face whose body
    moved only in part cannot follow that way: under the A4 journey's 0.35 m
    roof raise the windscreen face's body is the hood (unmoved) and the roof
    (raised), so the face rose whole, dragging its hood end up 0.29 m, while
    the roof vertices, shared with faces whose body did not rise, fell short
    of it; 167 of the 421 raised body vertices ended outside the cage
    against 8 before (V-B2-RESHAPE-FOLLOW-A4). `_solve_tilted` lets a face
    tilt with the body under it before keeping its clearance, and
    `_solve_boxed` carries the cage with the body's box (a body replaced
    whole, whose moves no correspondence gives). None is better on every
    edit (*rc24/laneA/REPORT.md*), so each is computed and the cage that
    sits on the edited body as the retail cage sits on the source body
    (`fit`, `slack_change`) is kept; a tie keeps the earlier rule. That is
    the brief's measure of a cage -- retail's own slack -- applied to the
    candidates the product can make. For a body rebuilt or replaced a
    fourth candidate, `_solve_refit`, re-fits each face to the new outline
    (`REPLACED_RULES`, RC24 Lane P).

    **Symmetry.** With every object's topology kept, each rule's moves are
    made mirror-consistent (`symmetric`). A body replaced whole has no such
    correspondence (its moves are the box rule's nearest vertex, and the
    source body behind them is not a mirror image either), so there the
    rule's own answer stands. Either way, when the edited body is its own
    mirror image (`mirror_symmetric`) the cage is made one too
    (`mirrored_positions`): V-B2-AUTHOR-GEOMETRY's symmetric new body
    (x +-0.943) had a cage of x -1.122..1.046.

    `report`, when given, is told which rule won and every score.
    """
    triples = [defining_vertices(verts, plane) for plane in planes]
    base = fit(verts, planes, edit.points)
    partner = mirror_pairs(verts)
    exact = partner is not None and mirror_symmetric(edit.after_points)
    best = None
    rules = tuple(RULES) + (() if edit.corresponded else REPLACED_RULES)
    for name, solve in rules:
        if edit.corresponded:
            moves = symmetric(solve, verts, planes, triples, edit)
        else:
            moves = solve(verts, planes, triples, edit)
        if exact:
            moves = mirrored_positions(verts, moves, partner)
        new_verts, new_planes, _moved = written(verts, planes, moves)
        score = slack_change(base, fit(new_verts, new_planes,
                                       edit.after_points))
        if report is not None:
            report.setdefault("cage_scores", {})[name] = round(score, 4)
        if best is None or score < best[0]:
            best = (score, name, moves)
    if report is not None:
        report["cage_rule"] = best[1]
        report["cage_mirrored"] = exact
    return best[2]


def follow(source_blob, out_blob, path, edit=None):
    """`out_blob` with its cage and flying boxes moved with the edit.

    `source_blob` is the car the edit started from and `out_blob` the
    regenerated one. `edit` is the `model.rcxbody.BodyEdit` between them,
    computed when not given. The cage vertices move by `cage_moves` (RC24):
    the RC22 Candidate 2 rule or the tilted one, each mirror-consistent,
    whichever cage keeps retail's slack on the edited body; a face's shift
    is read through each vertex's own move with every object's topology kept
    and off the two bodies as sets when an object was rebuilt. Returns
    `(blob, report)`; the report says what moved: `{"cage_vertices": n,
    "planes": n, "flying_boxes": [slots]}`, and for a moved body which rule
    the cage took (`cage_rule`) and both scores (`cage_scores`).
    """
    report = {"cage_vertices": 0, "planes": 0, "flying_boxes": []}
    if not path.lower().endswith(".rcx"):
        return out_blob, report
    src, out = _parse(source_blob, path), _parse(out_blob, path)
    e = out.endian
    blob = bytearray(out_blob)

    if has_cage(src):
        if edit is None:
            edit = rcxbody.BodyEdit.between_cars(src, source_blob, out,
                                                 out_blob)
        if edit.moved:
            verts, planes = cage(source_blob, src)
            moves = cage_moves(verts, planes, edit, report)
            warped, new_planes, moved = written(verts, planes, moves)
            for i in sorted(moved):
                struct.pack_into(e + "4f", blob, HULL + VERTS + 16 * i,
                                 *warped[i])
            report["cage_vertices"] = len(moved)
            for j, (plane, new) in enumerate(zip(planes, new_planes)):
                if new is plane:
                    continue
                struct.pack_into(e + "4f", blob, HULL + PLANES + 16 * j, *new)
                report["planes"] += 1

    old_local, new_local = _local_flying(src), _local_flying(out)
    for slot, pts in sorted(old_local.items()):
        new_pts = new_local.get(slot, pts)
        if pts == new_pts or slot >= len(src.flying_bboxes):
            continue
        lo0 = [min(p[i] for p in pts) for i in range(3)]
        hi0 = [max(p[i] for p in pts) for i in range(3)]
        lo1 = [min(p[i] for p in new_pts) for i in range(3)]
        hi1 = [max(p[i] for p in new_pts) for i in range(3)]
        box = list(src.flying_bboxes[slot])
        changed = False
        for i in range(3):
            if abs(hi1[i] - hi0[i]) > MOVED:
                box[i] += hi1[i] - hi0[i]
                changed = True
            if abs(lo1[i] - lo0[i]) > MOVED:
                box[4 + i] += lo1[i] - lo0[i]
                changed = True
        if changed:
            struct.pack_into(e + "8f", blob,
                             rcx_mod.OFF_FLYING_BBOXES + 32 * slot, *box)
            report["flying_boxes"].append(slot)
    return bytes(blob), report


def allowed_ranges(source_blob, path):
    """Byte ranges `follow` may change: the used cage vertex and plane slots
    and every used flying box. Everything else in the cage is carried."""
    if not path.lower().endswith(".rcx"):
        return []
    car = _parse(source_blob, path)
    out = []
    if has_cage(car):
        h = car.bounding_hull
        out.append((HULL + VERTS, HULL + VERTS + 16 * h["num_verts"]))
        out.append((HULL + PLANES, HULL + PLANES + 16 * h["num_planes"]))
    for slot in sorted(_local_flying(car)):
        if slot < len(car.flying_bboxes):
            start = rcx_mod.OFF_FLYING_BBOXES + 32 * slot
            out.append((start, start + 32))
    return out
