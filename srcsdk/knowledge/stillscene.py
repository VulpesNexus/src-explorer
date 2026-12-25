"""srcsdk.knowledge.stillscene — what a game leaves to its draw order and to the
eye, for a file that has neither.

Burnout 1 and 2 draw the sky first, all around the eye, then the track, and
each piece of far scenery only from the units that name it. A viewer does the
same. A glTF file and a Blender scene hold surfaces and nothing else: their sky
is a hidden layer, and every piece is there from everywhere. Two things looked
wrong in them that are right in the view, and each has one answer here:

* a road that blends, with nothing under it, let whatever a reader puts behind
  a scene shine through (:func:`over_the_sky`, :func:`sky_below`);
* the ground of a far piece lay as a sheet over the real road
  (:func:`laid_under`).
"""
import collections
import math

#: The far scenery: Burnout 2's backdrops and Burnout 1's sky stream.
FAR_ROLES = frozenset(("backdrop", "backdrop_alpha", "sky_s"))
#: What stands on the ground, surrounds it, or is not drawn: no ground itself.
NO_GROUND = FAR_ROLES | frozenset((
    "sky", "collision", "reflection", "instance", "lit_instance", "prop",
    "chevron", "logical"))

#: The least height of a level face's normal, and how far above another
#: surface a face still lies on it.
LEVEL, TOUCHING = 0.8, 0.05
#: How much of a see-through material has to be level, and how much of that
#: has to have nothing under it, for it to be the ground. In the 596 Burnout 1
#: and 2 tracks every wet road, runway, and sea is all level, and 0.47 to 1.0
#: of it is bare; sheets of road markings are bare on 0.05 at most. Of the
#: windows, grilles, and pylons that are as bare as a road, none is level on
#: more than 0.72 of its area [measured 2026-12-24].
LEVEL_SHARE, BARE_SHARE = 0.9, 0.4
#: Where the sky behind a road is looked at, in degrees below the horizon.
BELOW = (3.0, 10.0, 30.0)

_CELL = 16.0
_SAMPLES = 400

#: The points one face of the track's floor may lie over, and all of them
#: together (:func:`track_ground`). A damaged file can hold a corner at 1e33,
#: and every point under its face would take all the memory there is. Over
#: eight tracks of Burnout 1, 2, and 3 the widest face lies over 4,806 points,
#: and all of a track's over 785,111 at most [measured 2026-12-25].
FACE_POINTS, ALL_POINTS = 100_000, 2_000_000


def _role(scene, at):
    return str((scene.mesh_extras_for(at) or {}).get("srcsdk.object_role")
               or "")


def _faces(scene, placement):
    """`(triangle, a, b, c)` for each face of one placement, in the world. A
    face with a corner that is no place at all is left out."""
    points = scene.world_vertices(placement)
    for t in scene.meshes[placement[0]].triangles:
        a, b, c = points[t.a], points[t.b], points[t.c]
        if _placed(a, b, c):
            yield t, a, b, c


def _placed(a, b, c):
    """Whether all nine numbers are numbers, and none is without end."""
    total = sum(a) + sum(b) + sum(c)
    return total - total == 0.0


def _normal(a, b, c):
    u = b[0] - a[0], b[1] - a[1], b[2] - a[2]
    v = c[0] - a[0], c[1] - a[1], c[2] - a[2]
    return (u[1] * v[2] - u[2] * v[1], u[2] * v[0] - u[0] * v[2],
            u[0] * v[1] - u[1] * v[0])


def _height(a, b, c, x, z):
    """The height of a face at one place of the plan, or None beside it."""
    d = (b[2] - c[2]) * (a[0] - c[0]) + (c[0] - b[0]) * (a[2] - c[2])
    if abs(d) < 1e-9:
        return None
    u = ((b[2] - c[2]) * (x - c[0]) + (c[0] - b[0]) * (z - c[2])) / d
    v = ((c[2] - a[2]) * (x - c[0]) + (a[0] - c[0]) * (z - c[2])) / d
    if u < -1e-6 or v < -1e-6 or u + v > 1.0 + 1e-6:
        return None
    return u * a[1] + v * b[1] + (1.0 - u - v) * c[1]


def _material(mesh, triangle):
    slot = triangle.material
    return (mesh.materials[slot] if isinstance(slot, int)
            and slot < len(mesh.materials) else "")


def over_the_sky(scene, clear):
    """Those of the `clear` materials that are the ground, with only the sky
    behind them.

    `clear` names the materials that let something through. Burnout 2's
    Airport draws its wet roads and its runway with a blend and has nothing
    under them: what shines through is the lower half of the sky, a dark or a
    mirrored copy of the upper half that `CStaticWorld::UpdateAndRenderSky`
    (0x241EE0 in the prototype of 2002-08-05) draws around the eye before
    `RenderWorld` draws anything else (0x244DCC). Its seas are the same.
    """
    clear = set(clear)
    whole = collections.Counter()
    level = collections.defaultdict(list)
    placed = [(placement, _role(scene, at))
              for at, placement in enumerate(scene.placements())]
    for placement, role in placed:
        mesh = scene.meshes[placement[0]]
        if role not in NO_GROUND - {"backdrop_alpha"} \
                and clear.intersection(mesh.materials or ()):
            for t, a, b, c in _faces(scene, placement):
                name = _material(mesh, t)
                if name in clear:
                    n = _normal(a, b, c)
                    size = math.hypot(*n)
                    whole[name] += size
                    if size and abs(n[1]) > LEVEL * size:
                        level[name].append((size, a, b, c))
    asked = collections.defaultdict(list)
    answers = {}
    for name, faces in level.items():
        total = sum(face[0] for face in faces)
        if total < LEVEL_SHARE * whole[name]:
            continue
        # The middles of faces, spaced evenly over the area.
        step, due, rows = total / _SAMPLES, 0.0, []
        for size, a, b, c in faces:
            due += size
            if due >= step:
                rows.append([(a[0] + b[0] + c[0]) / 3.0,
                             (a[1] + b[1] + c[1]) / 3.0,
                             (a[2] + b[2] + c[2]) / 3.0, name, size, True])
                due = 0.0
        answers[name] = rows
        for row in rows:
            asked[int(row[0] // _CELL), int(row[2] // _CELL)].append(row)
    if not asked:
        return frozenset()
    for placement, role in placed:
        if role in NO_GROUND:
            continue
        mesh = scene.meshes[placement[0]]
        for t, a, b, c in _faces(scene, placement):
            low, high = min(a[0], b[0], c[0]), max(a[0], b[0], c[0])
            near, far = min(a[2], b[2], c[2]), max(a[2], b[2], c[2])
            for rows in _under(asked, range(int(low // _CELL),
                                            int(high // _CELL) + 1),
                               range(int(near // _CELL),
                                     int(far // _CELL) + 1)):
                for row in rows:
                    if row[5] and _material(mesh, t) != row[3]:
                        y = _height(a, b, c, row[0], row[2])
                        if y is not None and y <= row[1] + TOUCHING:
                            row[5] = False
    return frozenset(
        name for name, rows in answers.items() if rows and
        sum(r[4] for r in rows if r[5]) >= BARE_SHARE * sum(r[4] for r in rows))


def _under(cells, across, along):
    """What `cells`, `{(i, j): rows}`, holds in a rectangle of them. A face
    wider than all there is asks each cell once, and not every place under it:
    a damaged corner may be at 1e33."""
    wide = across.stop - across.start, along.stop - along.start
    if wide[0] * wide[1] > len(cells):
        return [rows for (i, j), rows in cells.items()
                if i in across and j in along]
    return [cells[i, j] for i in across for j in along if (i, j) in cells]


def sky_below(scene, picture):
    """The mean color of the sky below the horizon, `(r, g, b)` from 0 to 1 as
    a display shows it, or None where the sky has no such half.

    `picture(name)` is `(width, height, rgba)` or None. The dome is drawn
    around the eye, so its origin is where one looks from.
    """
    faces = []
    for at, placement in enumerate(scene.placements()):
        if _role(scene, at) == "sky":
            mesh = scene.meshes[placement[0]]
            faces.extend((mesh,) + face for face in _faces(scene, placement))
    total, hits, looks = [0.0] * 3, 0, 0
    for below in BELOW if faces else ():
        for k in range(12):
            looks += 1
            turn, down = math.tau * k / 12, math.radians(below)
            sight = (math.cos(turn) * math.cos(down), -math.sin(down),
                     math.sin(turn) * math.cos(down))
            best = None
            for mesh, t, a, b, c in faces:
                hit = _along(sight, a, b, c)
                if hit is not None and (best is None or hit[0] < best[0]):
                    best = hit + (mesh, t)
            if best is not None:
                hits += 1
                for i, value in enumerate(_color(picture, *best[1:])):
                    total[i] += value
    if not looks or hits < looks:
        return None
    return tuple(min(1.0, value / hits) for value in total)


def state_ground(scene, images, blend):
    """Say in `blend` (`materialstates.split`) what lies behind the ground of
    a bundle that lets the sky through: `behind`, a color."""
    clear = {name for name, (mode, _cutoff)
             in (scene.material_alpha or {}).items() if mode == "BLEND"}
    clear.update(name for name, row in blend.items() if row["opacity"] < 1.0)
    clear.difference_update(name for name, row in blend.items()
                            if row["equation"] != "over")
    names = over_the_sky(scene, clear)
    behind = sky_below(scene, lambda name: _held(images.get(name))) \
        if names else None
    for name in sorted(names) if behind else ():
        row = blend.setdefault(name, {
            "picture": name, "equation": "over", "opacity": 1.0,
            "reads_texture_alpha": True,
            "one_sided": name in getattr(scene, "single_sided", ())})
        row["behind"] = [round(value, 4) for value in behind]


def _held(track):
    return (track.width, track.height, track.rgba) \
        if track is not None and track.rgba else None


def _along(sight, a, b, c):
    """`(distance, u, v)` where a line of sight from the origin meets a face."""
    u = b[0] - a[0], b[1] - a[1], b[2] - a[2]
    v = c[0] - a[0], c[1] - a[1], c[2] - a[2]
    p = (sight[1] * v[2] - sight[2] * v[1], sight[2] * v[0] - sight[0] * v[2],
         sight[0] * v[1] - sight[1] * v[0])
    d = u[0] * p[0] + u[1] * p[1] + u[2] * p[2]
    if abs(d) < 1e-12:
        return None
    s = -(a[0] * p[0] + a[1] * p[1] + a[2] * p[2]) / d
    if not 0.0 <= s <= 1.0:
        return None
    q = (-a[1] * u[2] + a[2] * u[1], -a[2] * u[0] + a[0] * u[2],
         -a[0] * u[1] + a[1] * u[0])
    r = (sight[0] * q[0] + sight[1] * q[1] + sight[2] * q[2]) / d
    if r < 0.0 or s + r > 1.0:
        return None
    far = (v[0] * q[0] + v[1] * q[1] + v[2] * q[2]) / d
    return (far, s, r) if far > 0.0 else None


def _color(picture, u, v, mesh, t):
    share = (1.0 - u - v, t.a), (u, t.b), (v, t.c)
    out = [1.0] * 3
    held = picture(_material(mesh, t)) if mesh.uvs and mesh.uvs[0] else None
    if held:
        width, height, rgba = held
        x, y = (sum(s * mesh.uvs[0][i][k] for s, i in share) for k in (0, 1))
        at = 4 * (int(y % 1.0 * height) % height * width
                  + int(x % 1.0 * width) % width)
        out = [value / 255.0 for value in rgba[at:at + 3]]
    if mesh.colors:
        out = [value * sum(s * mesh.colors[i][k] for s, i in share)
               / (mesh.color_unity or 1.0) for k, value in enumerate(out)]
    return out


# ------------------------------------------------- far scenery and the road --
#: The pieces that hide what is under them. A see-through one is a sea.
LAID_ROLES = frozenset(("backdrop", "sky_s"))
#: A far piece gives way to a real surface this far under it, as in the view
#: (`view3d.palette.BACKDROP_REACH`), and to one this far under it inside a
#: unit the game does not show it from.
REACH, REACH_UNSEEN = 2.0, 6.0
#: How far under the real surface its rim goes, and the spacing of the points
#: at which the two are compared: about half the width of a road.
UNDER, SPACING = 0.3, 6.0
_BLOCK = 8


class _Ground(dict):
    """`{block: {(i, j): heights}}` of a track's floors, and in `steep` the
    points that lie under a face too steep for one, such as a cliff."""

    def __init__(self, floors, steep):
        super().__init__(floors)
        self.steep = steep


def track_ground(scene):
    """The track's own floors, for :func:`laid_under`: their heights at points
    `SPACING` apart, by block of points. A face too wide for a floor is none
    (`FACE_POINTS`)."""
    out = collections.defaultdict(lambda: collections.defaultdict(list))
    left, steep = ALL_POINTS, set()
    for at, placement in enumerate(scene.placements()):
        if _role(scene, at) in NO_GROUND | {"water"}:
            continue
        for _t, a, b, c in _faces(scene, placement):
            n = _normal(a, b, c)
            floor = abs(n[1]) > 0.5 * math.hypot(*n)
            across, along = _steps(a[0], b[0], c[0]), _steps(a[2], b[2], c[2])
            # `len` of a range ends at 2 ** 63.
            points = max(0, across.stop - across.start) \
                * max(0, along.stop - along.start)
            if points > min(FACE_POINTS, left):
                continue
            left -= points
            for i in across:
                for j in along:
                    y = _height(a, b, c, i * SPACING, j * SPACING)
                    if y is None:
                        continue
                    if floor:
                        out[i // _BLOCK, j // _BLOCK][i, j].append(y)
                    else:
                        steep.add((i, j))
    return _Ground({block: dict(rows) for block, rows in out.items()}, steep)


def _steps(*values, beside=0):
    """The points between the least and the greatest value, and the nearest
    ones outside with `beside`."""
    return range(math.ceil(min(values) / SPACING) - beside,
                 math.floor(max(values) / SPACING) + 1 + beside)


def _floors(ground, unseen, a, b, c):
    """`{(i, j): (height, above)}` of the real floors a face lies on top of or
    close under, and how far it is above them, at the points it covers and
    beside it. A steep face lies on nothing."""
    n = _normal(a, b, c)
    if abs(n[1]) <= 0.5 * math.hypot(*n):
        return {}
    across, along = _steps(a[0], b[0], c[0], beside=1), \
        _steps(a[2], b[2], c[2], beside=1)
    out = {}
    for block in _under(ground, *(
            range(side.start // _BLOCK, (side.stop - 1) // _BLOCK + 1)
            for side in (across, along))):
        for (i, j), heights in block.items():
            if i not in across or j not in along:
                continue
            x, z = i * SPACING, j * SPACING
            y = a[1] - (n[0] * (x - a[0]) + n[2] * (z - a[2])) / n[1]
            close = [h for h in heights if -REACH <= y - h <= REACH_UNSEEN]
            # The volumes are asked only where their answer counts.
            if close and y - min(close) > REACH and not any(
                    volume.contains((x, y, z)) for volume in unseen):
                close = [h for h in close if y - h <= REACH]
            if close:
                out[i, j] = min(close), y - min(close)
    return out


def _crest(ground, p):
    """Whether a hillside of the track's own ends at a place: one of the four
    points around it has nothing of the track, and the floors up to two points
    away differ in height."""
    x, z = math.floor(p[0] / SPACING), math.floor(p[2] / SPACING)
    steep = REACH_UNSEEN + 2 * SPACING

    def floor(i, j):
        """The height of the floor there that is on this hill, or None."""
        return next((h for h in ground.get(
            (i // _BLOCK, j // _BLOCK), {}).get((i, j), ())
            if abs(p[1] - h) <= steep), None)

    if all(floor(i, j) is not None or (i, j) in ground.steep
           for i in (x, x + 1) for j in (z, z + 1)):
        return False
    heights = [h for i in range(x - 1, x + 3) for j in range(z - 1, z + 3)
               for h in (floor(i, j),) if h is not None]
    return bool(heights) and max(heights) - min(heights) > REACH


def laid_under(mesh, ground, unseen=()):
    """`mesh` without what lies as a sheet over the track, or None where
    nothing does. `mesh` is a far piece, in world space.

    The game never has the two at once. A piece stands for a part of the track
    that is not loaded, and is drawn from the units that name it; `unseen` are
    the volumes of the others (`resolve.set_far_copies_apart`). Crystal Summit
    Lake's far ground lay up to six units over the start line. Large faces are
    cut into small ones there and bent down under the real surface, and those
    a level part of the track covers on all sides go, so what is seen beside
    the track and behind it stays where it was. On a hillside a corner past the
    end of the track's own mesh stays too: bent down there, the piece left a
    slit of sky along the crest it carries on (`Coast`, 2026-12-25).
    """
    from ..model import mesh as mesh_mod
    points = [tuple(p) for p in mesh.vertices]
    split, faces, bent, halved, crest = {}, [], {}, set(), {}

    def middle(i, j):
        key = (i, j) if i < j else (j, i)
        if key not in split:
            split[key] = len(points)
            points.append(tuple((points[i][k] + points[j][k]) / 2.0
                                for k in range(3)))
            halved.add(frozenset((points[i], points[j])))
        return split[key]

    def divide(i, j, k, material, floors):
        a, b, c = points[i], points[j], points[k]
        across, along = _steps(a[0], b[0], c[0], beside=1), \
            _steps(a[2], b[2], c[2], beside=1)
        here = {at: row for at, row in floors.items()
                if at[0] in across and at[1] in along}
        if not any(above >= -UNDER for _height, above in here.values()):
            faces.append(mesh_mod.Triangle(i, j, k, material))
            return
        sides = [math.hypot(q[0] - p[0], q[2] - p[2])
                 for p, q in ((a, b), (b, c), (c, a))]
        longest = max(sides)
        if longest > SPACING:
            while sides[0] != longest:          # turned, not turned over
                i, j, k, sides = j, k, i, sides[1:] + sides[:1]
            m = middle(i, j)
            divide(i, m, k, material, here)
            divide(m, j, k, material, here)
        else:
            heights, above = zip(*here.values())
            level = max(heights) - min(heights) <= REACH
            for p in (a, b, c):
                if p not in crest:
                    crest[p] = _crest(ground, p)
                if not crest[p]:
                    down = p[1] - min(heights) if level else 0.0
                    bent[p] = max(down + UNDER, max(above) + UNDER,
                                  bent.get(p, 0.0))
            # Over a hillside it stays, or sky shows along the crest.
            if not level or len(here) < len(across) * len(along):
                faces.append(mesh_mod.Triangle(i, j, k, material))

    for t in mesh.triangles:
        corners = [points[i] for i in (t.a, t.b, t.c)]
        if _placed(*corners):
            divide(t.a, t.b, t.c, t.material, _floors(ground, unseen, *corners))
        else:
            faces.append(t)
    if not bent:
        return None
    # A face beside a cut one takes the new corners on their common edge, or
    # a slit of sky opens there where they are bent down. The two may hold
    # corners of their own at one place, so places are compared.
    whole, faces = faces[::-1], []
    while whole:
        i, j, k, material = whole.pop()
        for _turn in range(3):
            if frozenset((points[i], points[j])) in halved:
                m = middle(i, j)
                whole += (mesh_mod.Triangle(m, j, k, material),
                          mesh_mod.Triangle(i, m, k, material))
                break
            i, j, k = j, k, i
        else:
            faces.append(mesh_mod.Triangle(i, j, k, material))
    # In the order they were made, each is the middle of two known ones.
    parents = sorted((new, pair) for pair, new in split.items())

    def widened(rows):
        rows = list(rows)
        for _new, (i, j) in parents if rows else ():
            rows.append(tuple((p + q) / 2.0 for p, q in zip(rows[i], rows[j])))
        return rows

    used = sorted({i for t in faces for i in t[:3]})
    at = {old: new for new, old in enumerate(used)}

    def kept(rows):
        rows = widened(rows)
        return [rows[i] for i in used] if rows else []

    return mesh_mod.Mesh(
        mesh.name, [(p[0], p[1] - bent.get(p, 0.0), p[2])
                    for p in (points[v] for v in used)],
        [mesh_mod.Triangle(at[t.a], at[t.b], at[t.c], t.material)
         for t in faces],
        kept(mesh.normals), [kept(uv) for uv in mesh.uvs], kept(mesh.colors),
        list(mesh.materials), color_unity=mesh.color_unity,
        draw_state=mesh.draw_state,
        color_interpolation=mesh.color_interpolation)
