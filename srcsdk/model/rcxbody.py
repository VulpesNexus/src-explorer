"""srcsdk.model.rcxbody — how a Burnout 2 car's body edit moves what depends on it.

**One owner for the body edit** (RC23). Until RC23 the collision cage was the
only thing that followed a reshaped body, and `model.rcxhull` held its own copy
of the body, its own shell rule and its own displacement sampler. The shadow
and the tag points need the same answer to the same question -- *where did the
body near this point go?* -- so the question lives here once, and every
geometry-dependent part of `RaceCarStreamStructure` is listed in `DEPENDENTS`
with the consumer that answers for it or the reason nothing does.

**The edit as a field.** A `BodyEdit` holds the placed (car-space) positions of
the source body -- every `main` and `flying` render vertex, through its
placement -- and the move each one made. `displacement(at, outward)` samples it
anywhere: inverse-distance weighted (power 2) over the `NEAREST` closest body
positions; where coincident shells moved differently (retail bodies hold them:
CLASSIC `main[0]` and `main[1]` share their vertices), the move farthest along
`outward` counts, because what depends on the body sits on its outer surface.
That is `rcxhull`'s rule (RC22 Candidate 2), moved here unchanged; its
nearest-neighbor search is now exact over a uniform grid instead of a sort of
the whole body per query, with the same `(distance, index)` order, so the cage
it produces is byte-identical (`tests/test_rcxbody.py` holds the two equal).

**Topology changes** (RC23, Lane C). A rebuilt object has no vertex-to-vertex
correspondence with its source. Its source positions are given the move to the
nearest rebuilt position after the object's own box is mapped onto the new
box (`_box_map`), which is exact for a box-preserving retopology, follows a
stretched or shifted panel, and is stated as a rule rather than a recovery.
What depends on the body *outline* rather than on a correspondence -- the
cage's face clearances -- reads the two bodies as sets (`after_points`).

**On the surface, not near the vertices** (RC24, `surface_displacement`). The
inverse-distance field above is what the shadow and the tags read in RC23, and
the independent verifier measured what it does to them (V-B2-RESHAPE-FOLLOW-A4,
DRIVEED, the journey's 0.35 m roof raise): the shadow's roof rose a graded 0
to 0.35 m (highest points least), the roof light 0.26 m, and glass points that
sit on the window's unmoved lower edge rose 0.05-0.07 m. Inferred: the eight
body vertices nearest a point mix the surface it sits on with neighbouring
ones that moved differently (on DRIVEED the roof panel is a flying part the
edit left in place, over a main roof it raised), and the weighting blends
them. A dependent belongs to the body *surface* it sits on, so it now moves
by the move of the closest point of the source body's triangles (`_Faces`),
interpolated across that triangle from its corners' own moves (barycentric).
Coincident shells are the same question as before at a surface: every
triangle within `SHELL_BAND` of the closest one is a candidate, and the move
farthest along `outward` counts. Replayed on the A4 edit the roof light rises
0.35 m and the glass points stay; the numbers over the 22 race models and
four edits are in *rc24/laneA/REPORT.md*. A `BodyEdit` built without
triangles (a caller's own point set) keeps the inverse-distance field.
"""
import collections
import math

from ..codecs import base as codec_base
from ..codecs import rcx as rcx_mod

#: How many source body vertices sample the displacement at a point.
NEAREST = 8
#: A displacement smaller than this is no move (float32 round trip noise).
MOVED = 1e-6
#: Grid cell for the exact nearest search, meters. Only prunes.
CELL = 0.25
#: Body triangles within this distance of the closest one are candidates for
#: a dependent's move (coincident shells: retail's share their vertices
#: exactly); the one moving farthest along `outward` counts. Meters. Measured
#: (*rc24/laneA/REPORT.md*, 22 race models, four edits): 0.02 and 0.05, which
#: also take a door over the panel behind it, follow worse on every edit.
SHELL_BAND = 0.001

#: Every geometry-dependent member of `RaceCarStreamStructure` and what keeps
#: it true after a body edit. `consumer` is the module function that re-derives
#: or moves it; `None` means it is not derived, and `why` says so. A new
#: dependent must be added here: `tests/test_rcxbody.DependentLedgerTests`
#: compares this table with the codec's own span owners in both directions.
Dependent = collections.namedtuple("Dependent", "member consumer why")
DEPENDENTS = (
    Dependent("mBoundingHull", "model.rcxhull.follow",
              "the collision cage: each face keeps its clearance over the "
              "body it covers"),
    Dependent("mFlyingBBoxes", "model.rcxhull.follow",
              "each flying slot's local box shifts with its geometry"),
    Dependent("mBBox", "tools.rcxreturn.rederive_bbox",
              "the AABB of the placed main and flying objects (exact on 44 of "
              "44 retail PS2 models)"),
    Dependent("mpMainShadowObject", "model.rcxshadow.follow",
              "the body shadow: a low-poly copy of the body, moved with it; "
              "regenerated from the body for a replacement body"),
    Dependent("maTags", "model.rcxtags.follow",
              "light, glass, exhaust, steam, fire and siren points move with "
              "the body near them, keeping their direction"),
    Dependent("mnNumVerticesInCar", "codecs.rcxwrite.emit",
              "derived from the emitted body objects"),
    Dependent("mpWheelShadowObject", None,
              "follows the wheel, not the body: a body edit leaves the "
              "wheels and their shadow where they are"),
    Dependent("mWheelMatrices", None,
              "wheel placement is its own authored value (wheel edits), "
              "never moved because the body moved"),
    Dependent("mrWheelRadii", None,
              "physics: carried, never scaled because the body moved"),
    Dependent("mrObjectRadius", None,
              "carried; not derivable (no fixed relation to the geometry). "
              "An edit beyond it is refused (`rcxreturn._beyond_radius`); a "
              "replacement body gets the rule in `model.rcxauthor`"),
)


#: Every header span the codec names (`codecs.rcx.RcxCodec.spans`, owner
#: `rcx/header/<member>`), and whether a body edit reaches it: a `DEPENDENTS`
#: member it is kept by, or `None` with the reason nothing does. The test
#: holds this equal to the codec's own list in both directions, so a member
#: the codec learns tomorrow fails until somebody says which it is.
HEADER_MEMBERS = {
    "mBBox": "mBBox",
    "mBoundingHull": "mBoundingHull",
    "mFlyingBBoxes": "mFlyingBBoxes",
    "maTags": "maTags",
    "tag_classes": "maTags",
    "mnNumVerticesInCar": "mnNumVerticesInCar",
    "scalars": "mrObjectRadius",
    "hierarchy": None,          # object pointers and counts: codecs.rcxlayout
    "texture_ref": None,        # skin pointer: codecs.rcxlayout
    "mpUniqueRevCounter": None,  # rev-counter texture pointer: rcxlayout
    "mFlyingMatrices": None,    # slot placement: authored value; slots close
                                # up with model.rcxauthor.replace_objects
    "mFlyingMatrixCache": None,  # copy of the above, travels with it
    "mWheelMatrices": None,     # wheel placement: never moved by the body
    "mWheelMatrixCache": None,  # copy of the above
    "mMainMatrix": None,        # runtime state, zero in every file
    "mbBoundingHull": None,     # the cage flag: carried
    "mapBSMTrees": None,        # three pointers nothing decodes: carried
    "mPad16": None,             # padding
    "mnPad32_3": None,          # padding
}


def _parse(blob, path):
    return codec_base.get_codec("rcx").parse(blob,
                                             codec_base.Context(source=path))


def placed_body(car, blob=None, kinds=("main", "flying")):
    """`{(kind, index, placement): [placed (x, y, z)]}` of the body objects."""
    out = collections.OrderedDict()
    for obj in car.geometry_objects():
        if obj.kind not in kinds:
            continue
        mesh = rcx_mod._build_mesh(car, obj)
        if mesh is None:
            continue
        for k, t in enumerate(car.placements_for(obj)):
            out[(obj.kind, obj.index, k)] = [
                tuple(rcx_mod.mesh_mod.transform_point(t, v)[:3])
                for v in mesh.vertices]
    return out


def placed_faces(car, kinds=("main", "flying")):
    """`{(kind, index, placement): [(a, b, c)]}`: each body object's
    triangles, indexing the same object's list in `placed_body`."""
    out = collections.OrderedDict()
    for obj in car.geometry_objects():
        if obj.kind not in kinds:
            continue
        mesh = rcx_mod._build_mesh(car, obj)
        if mesh is None:
            continue
        tris = [(t.a, t.b, t.c) for t in mesh.triangles]
        for k, _t in enumerate(car.placements_for(obj)):
            out[(obj.kind, obj.index, k)] = tris
    return out


def _sub(a, b):
    return (a[0] - b[0], a[1] - b[1], a[2] - b[2])


def _dot(a, b):
    return a[0] * b[0] + a[1] * b[1] + a[2] * b[2]


def _norm(a):
    return math.sqrt(_dot(a, a))


def shells(points, moves):
    """`[(position, [moves])]`: the body's positions with every move made
    from each. Retail bodies hold coincident shells (CLASSIC `main[0]` and
    `main[1]` share their vertices), and an edit may move one and not the
    other, so a position can carry several moves."""
    out = {}
    order = []
    for p, m in zip(points, moves):
        key = tuple(round(c, 5) for c in p)
        if key not in out:
            out[key] = (p, [])
            order.append(key)
        out[key][1].append(m)
    return [out[k] for k in order]


class _Grid(object):
    """Exact k-nearest over a uniform grid, ordered by `(distance, index)`
    exactly as a full sort of the population would order it."""

    def __init__(self, positions, cell=CELL):
        self.cell = cell
        self.positions = positions
        self.cells = collections.defaultdict(list)
        for i, p in enumerate(positions):
            self.cells[self._key(p)].append(i)

    def _key(self, p):
        c = self.cell
        return (int(math.floor(p[0] / c)), int(math.floor(p[1] / c)),
                int(math.floor(p[2] / c)))

    def nearest(self, at, k):
        total = len(self.positions)
        if total <= k:
            return sorted(range(total),
                          key=lambda i: (_norm(_sub(self.positions[i], at)), i))
        cx, cy, cz = self._key(at)
        found = []
        r = 0
        while True:
            for dx in range(-r, r + 1):
                for dy in range(-r, r + 1):
                    for dz in range(-r, r + 1):
                        if max(abs(dx), abs(dy), abs(dz)) != r:
                            continue
                        for i in self.cells.get((cx + dx, cy + dy, cz + dz), ()):
                            found.append(
                                (_norm(_sub(self.positions[i], at)), i))
            found.sort()
            # Everything not yet visited is at least r * cell away; once the
            # k-th found is nearer than that, no unvisited point can displace
            # it, and a tie at that distance is impossible to miss because
            # the bound is strict.
            if len(found) >= k and found[k - 1][0] < r * self.cell:
                return [i for _d, i in found[:k]]
            if len(found) >= total:
                return [i for _d, i in found[:k]]
            r += 1


def displacement(body, at, outward, grid=None):
    """The body's displacement at `at`: inverse-distance weighted (power 2)
    over the `NEAREST` closest positions of `body` (from `shells`). At a
    position several shells share, the move that goes farthest along
    `outward` counts, because the cage encloses the outer surface: a raised
    shell lifts it and a sunken one under an unmoved twin does not."""
    if grid is not None:
        near = grid.nearest(at, NEAREST)
    else:
        near = sorted(range(len(body)),
                      key=lambda i: (_norm(_sub(body[i][0], at)), i))[:NEAREST]
    total = [0.0, 0.0, 0.0]
    weight = 0.0
    for i in near:
        position, moves = body[i]
        move = max(moves, key=lambda m: _dot(m, outward))
        w = 1.0 / (_norm(_sub(position, at)) + 1e-6) ** 2
        weight += w
        for k in range(3):
            total[k] += w * move[k]
    return tuple(t / weight for t in total)


def closest_on_triangle(p, a, b, c):
    """`(distance, (u, v, w))`: the closest point of triangle `abc` to `p`
    as barycentric weights (Ericson, *Real-Time Collision Detection* 5.1.5,
    by Voronoi region). None for a triangle with no area."""
    ab, ac, ap = _sub(b, a), _sub(c, a), _sub(p, a)
    cross = (ab[1] * ac[2] - ab[2] * ac[1], ab[2] * ac[0] - ab[0] * ac[2],
             ab[0] * ac[1] - ab[1] * ac[0])
    if _dot(cross, cross) < 1e-20:
        return None
    d1, d2 = _dot(ab, ap), _dot(ac, ap)
    if d1 <= 0 and d2 <= 0:
        w = (1.0, 0.0, 0.0)
    else:
        bp = _sub(p, b)
        d3, d4 = _dot(ab, bp), _dot(ac, bp)
        cp = _sub(p, c)
        d5, d6 = _dot(ab, cp), _dot(ac, cp)
        vc = d1 * d4 - d3 * d2
        vb = d5 * d2 - d1 * d6
        va = d3 * d6 - d5 * d4
        if d3 >= 0 and d4 <= d3:
            w = (0.0, 1.0, 0.0)
        elif vc <= 0 and d1 >= 0 and d3 <= 0:
            t = d1 / (d1 - d3)
            w = (1.0 - t, t, 0.0)
        elif d6 >= 0 and d5 <= d6:
            w = (0.0, 0.0, 1.0)
        elif vb <= 0 and d2 >= 0 and d6 <= 0:
            t = d2 / (d2 - d6)
            w = (1.0 - t, 0.0, t)
        elif va <= 0 and (d4 - d3) >= 0 and (d5 - d6) >= 0:
            t = (d4 - d3) / ((d4 - d3) + (d5 - d6))
            w = (0.0, 1.0 - t, t)
        else:
            s = 1.0 / (va + vb + vc)
            w = (1.0 - (vb + vc) * s, vb * s, vc * s)
    q = tuple(w[0] * a[i] + w[1] * b[i] + w[2] * c[i] for i in range(3))
    return _norm(_sub(p, q)), w


class _Faces(object):
    """The source body's triangles on a uniform grid of their boxes: the
    closest point of the body surface to a point, exactly (every triangle
    that could be closer is visited), and the triangles within a band of it,
    ordered by `(distance, triangle index)`."""

    def __init__(self, points, triangles, cell=CELL):
        self.points, self.triangles, self.cell = points, triangles, cell
        self.cells = collections.defaultdict(list)
        for k, tri in enumerate(triangles):
            pa, pb, pc = (points[i] for i in tri)
            lo = [int(math.floor(min(pa[i], pb[i], pc[i]) / cell))
                  for i in range(3)]
            hi = [int(math.floor(max(pa[i], pb[i], pc[i]) / cell))
                  for i in range(3)]
            for x in range(lo[0], hi[0] + 1):
                for y in range(lo[1], hi[1] + 1):
                    for z in range(lo[2], hi[2] + 1):
                        self.cells[(x, y, z)].append(k)
        if self.cells:
            keys = list(self.cells)
            self.lo = [min(k[i] for k in keys) for i in range(3)]
            self.hi = [max(k[i] for k in keys) for i in range(3)]

    def near(self, at, band):
        """`[(distance, triangle, weights)]` within `band` of the closest."""
        if not self.cells:
            return []
        c = self.cell
        key = tuple(int(math.floor(at[i] / c)) for i in range(3))
        # Beyond this ring every cell holding a triangle has been visited.
        last = max(max(abs(key[i] - self.lo[i]), abs(key[i] - self.hi[i]))
                   for i in range(3))
        found, seen = [], set()
        r = 0
        while True:
            for dx in range(-r, r + 1):
                for dy in range(-r, r + 1):
                    for dz in range(-r, r + 1):
                        if max(abs(dx), abs(dy), abs(dz)) != r:
                            continue
                        for k in self.cells.get((key[0] + dx, key[1] + dy,
                                                 key[2] + dz), ()):
                            if k in seen:
                                continue
                            seen.add(k)
                            got = closest_on_triangle(
                                at, *(self.points[i]
                                      for i in self.triangles[k]))
                            if got is not None:
                                found.append((got[0], k, got[1]))
            # A triangle not yet visited lies in no visited cell, so it is
            # at least r cells away; once the band around the closest found
            # is nearer than that, no unvisited triangle can join it.
            if found:
                best = min(f[0] for f in found)
                if best + band < r * c or r >= last:
                    return sorted(f for f in found if f[0] <= best + band)
            elif r >= last:
                return []
            r += 1
            if r > self.RINGS:
                return self._everything(at, band)

    #: Rings searched before the remaining triangles are simply all asked
    #: (a point far from the body; dependents sit within centimetres of it).
    RINGS = 6

    def _everything(self, at, band):
        found = []
        for k, tri in enumerate(self.triangles):
            got = closest_on_triangle(at, *(self.points[i] for i in tri))
            if got is not None:
                found.append((got[0], k, got[1]))
        if not found:
            return []
        best = min(f[0] for f in found)
        return sorted(f for f in found if f[0] <= best + band)


def _box(points):
    return ([min(p[i] for p in points) for i in range(3)],
            [max(p[i] for p in points) for i in range(3)])


def _box_map(src, dst):
    """The per-axis affine map taking box `src` onto box `dst`."""
    (slo, shi), (dlo, dhi) = src, dst

    def apply(p):
        out = []
        for i in range(3):
            span = shi[i] - slo[i]
            if span <= 1e-9:
                out.append(p[i] - slo[i] + dlo[i])
            else:
                out.append(dlo[i] + (p[i] - slo[i]) * (dhi[i] - dlo[i]) / span)
        return tuple(out)
    return apply


class BodyEdit(object):
    """A body edit as a displacement field. See the module docstring.

    `points` and `moves` are parallel lists of car-space source positions and
    their moves; `after_points` is the edited body as a set (what the cage's
    face clearances read when a rebuilt object has no correspondence).
    `rebuilt` names the `(kind, index)` objects whose moves came from the box
    rule rather than from a vertex correspondence. `triangles` indexes
    `points` (the source body's own faces); without them
    `surface_displacement` is the inverse-distance field.
    """

    def __init__(self, points, moves, after_points=None, rebuilt=(),
                 triangles=None):
        self.points = list(points)
        self.moves = list(moves)
        self.after_points = (list(after_points) if after_points is not None
                             else [_add(p, m) for p, m in zip(points, moves)])
        self.rebuilt = tuple(sorted(rebuilt))
        self.triangles = list(triangles or ())
        self.body = shells(self.points, self.moves)
        self._grid = None
        self._faces = None

    @property
    def moved(self):
        return any(max(abs(c) for c in m) > MOVED for m in self.moves) or \
            bool(self.rebuilt)

    @property
    def corresponded(self):
        """True when every object kept its topology (every move is a vertex's
        own); the RC22 Candidate 2 rules then apply unchanged."""
        return not self.rebuilt

    def displacement(self, at, outward):
        if self._grid is None:
            self._grid = _Grid([b[0] for b in self.body])
        return displacement(self.body, at, outward, grid=self._grid)

    def surface_displacement(self, at, outward):
        """The move of the body surface a dependent at `at` sits on: the
        closest point of the source body's triangles, its move interpolated
        from the triangle's corners; among the triangles within
        `SHELL_BAND` of the closest, the move farthest along `outward` (the
        first, by distance then triangle, on a tie). The inverse-distance
        `displacement` when the edit carries no triangles."""
        if not self.triangles:
            return self.displacement(at, outward)
        if self._faces is None:
            self._faces = _Faces(self.points, self.triangles)
        best = None
        for _d, k, w in self._faces.near(at, SHELL_BAND):
            a, b, c = (self.moves[i] for i in self.triangles[k])
            move = tuple(w[0] * a[i] + w[1] * b[i] + w[2] * c[i]
                         for i in range(3))
            score = _dot(move, outward)
            if best is None or score > best[0]:
                best = (score, move)
        if best is None:
            return self.displacement(at, outward)
        return best[1]

    def mirrored(self):
        """The same edit reflected through the car's plane of symmetry
        (x = 0): what `model.rcxhull` reads to treat a symmetric body
        symmetrically whatever its cage's own topology."""
        def flip(p):
            return (-p[0], p[1], p[2])
        return BodyEdit([flip(p) for p in self.points],
                        [flip(m) for m in self.moves],
                        after_points=[flip(p) for p in self.after_points],
                        rebuilt=self.rebuilt, triangles=self.triangles)

    @classmethod
    def between(cls, source_blob, out_blob, path, ids=None):
        """The edit that took `source_blob`'s body to `out_blob`'s."""
        return cls.between_cars(_parse(source_blob, path), source_blob,
                                _parse(out_blob, path), out_blob, ids=ids)

    @classmethod
    def between_cars(cls, src, source_blob, out, out_blob, ids=None):
        """`ids` maps a source `(kind, index)` to the output's (None for a
        removed object); inferred by `object_ids` when not given, because
        removing `main[5]` makes the source's `main[6]` the output's
        `main[5]`, and pairing by index would compare two different
        objects."""
        if ids is None:
            ids = object_ids(src, source_blob, out, out_blob)
        before = placed_body(src, source_blob)
        faces = placed_faces(src)
        after_by_out = placed_body(out, out_blob)
        after = {}
        for (kind, index, k), pts in before.items():
            target = ids.get((kind, index), (kind, index))
            if target is not None and (target[0], target[1], k) in \
                    after_by_out:
                after[(kind, index, k)] = after_by_out[(target[0], target[1],
                                                        k)]
        claimed = set((t[0], t[1]) for t in ids.values() if t is not None)
        points, moves, after_points, rebuilt = [], [], [], set()
        triangles = []
        for key, pts in before.items():
            # Every branch below appends this object's source positions in
            # order, so its own triangles index them from here.
            base = len(points)
            triangles += [(a + base, b + base, c + base)
                          for a, b, c in faces.get(key, ())]
            new = after.get(key)
            if new is None:
                # A removed object: its positions move nowhere (a removed
                # panel does not drag the cage or the shadow with it), and
                # the outline reads it as gone.
                points += pts
                moves += [(0.0, 0.0, 0.0)] * len(pts)
                rebuilt.add(key[:2])
                continue
            after_points += new
            if len(new) == len(pts):
                for p, q in zip(pts, new):
                    points.append(p)
                    moves.append(_sub(q, p))
                continue
            rebuilt.add(key[:2])
            mapping = _box_map(_box(pts), _box(new))
            grid = _Grid(new)
            for p in pts:
                guess = mapping(p)
                q = new[grid.nearest(guess, 1)[0]]
                points.append(p)
                moves.append(_sub(q, p))
        for key, new in after_by_out.items():
            if key[:2] not in claimed:
                after_points += new
                rebuilt.add(key[:2])
        return cls(points, moves, after_points=after_points, rebuilt=rebuilt,
                   triangles=triangles)


def _add(a, b):
    return (a[0] + b[0], a[1] + b[1], a[2] + b[2])


def _positions(car, obj):
    mesh = rcx_mod._build_mesh(car, obj)
    return None if mesh is None else tuple(tuple(v[:3])
                                           for v in mesh.vertices)


def object_ids(src, source_blob, out, out_blob):
    """`{source (kind, index): output (kind, index) or None}` for the body
    objects, inferred from the two files.

    Exact geometry first (an object nobody touched decodes identically, at
    whatever index removals moved it to), same index preferred; the objects
    left then pair in index order, which is what a removal or a slot
    close-up does to the rest. A source object left over has no output and
    maps to None. A caller that knows what it removed passes its own map.
    """
    out_ids = {}
    for kind in ("main", "flying"):
        s = [o for o in src.objects if o.kind == kind and o.block is not None]
        t = [o for o in out.objects if o.kind == kind and o.block is not None]
        sp = dict((o.index, _positions(src, o)) for o in s)
        tp = dict((o.index, _positions(out, o)) for o in t)
        used = set()
        for o in s:
            if o.index in tp and o.index not in used and \
                    tp[o.index] == sp[o.index]:
                out_ids[(kind, o.index)] = (kind, o.index)
                used.add(o.index)
        for o in s:
            if (kind, o.index) in out_ids:
                continue
            for i in sorted(tp):
                if i not in used and tp[i] == sp[o.index]:
                    out_ids[(kind, o.index)] = (kind, i)
                    used.add(i)
                    break
        rest_s = [o.index for o in s if (kind, o.index) not in out_ids]
        rest_t = [i for i in sorted(tp) if i not in used]
        if len(rest_s) == len(rest_t):
            for a, b in zip(rest_s, rest_t):
                out_ids[(kind, a)] = (kind, b)
        else:
            for a in rest_s:
                if a in rest_t:
                    out_ids[(kind, a)] = (kind, a)
                    rest_t.remove(a)
            left = [a for a in rest_s if (kind, a) not in out_ids]
            for a, b in zip(left, rest_t):
                out_ids[(kind, a)] = (kind, b)
            for a in left[len(rest_t):]:
                out_ids[(kind, a)] = None
    return out_ids


def ids_after_removal(car, removed):
    """`{source (kind, index): output (kind, index) or None}` when `removed`
    objects were dropped and the rest renumbered: main objects close up, and
    so do flying slots left empty (`model.rcxauthor.replace_objects`)."""
    out = {}
    removed = set(removed or ())
    mains = sorted(o.index for o in car.objects if o.kind == "main")
    kept = [i for i in mains if ("main", i) not in removed]
    for i in mains:
        out[("main", i)] = (("main", kept.index(i)) if i in kept else None)
    slots = {}
    for o in car.objects:
        if o.kind == "flying":
            slots.setdefault(o.index // 100, []).append(o.index)
    new_slot = 0
    for slot in sorted(slots):
        members = sorted(slots[slot])
        alive = [i for i in members if ("flying", i) not in removed]
        for i in members:
            out[("flying", i)] = (("flying", new_slot * 100 + alive.index(i))
                                  if i in alive else None)
        if alive:
            new_slot += 1
    return out
