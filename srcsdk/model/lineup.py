"""srcsdk.model.lineup — the vehicles of one file, side by side.

A traffic library (`codecs.tra`) holds every vehicle a game puts on the road
and states no place for any of them, because the game spawns them. Each is
modeled around its own origin, so drawn as they are stored they are a pile
with an airliner over it.

`side_by_side` parks them. The rule is about sizes and nothing else, so it
holds for any file of vehicles:

* they stand in the order of the file, from left to right as seen from the
  front (+z, `srcexplorer.view3d.camera`), nose to one line, on the ground;
* there is `ROOM` between two of them;
* what is far longer or wider than the rest (a train, an airliner) stands in
  rows of its own behind them, and hides nothing.

**A place is one more translation of a placement and no vertex moves.** Where
each vehicle was put is kept in `Scene.lineup` and the placements as the file
has them in `Scene.stored`, so that whoever wants one of them alone can have it
back around its own origin (`alone`).
"""
import collections
import copy
import math

from . import mesh as mesh_mod

#: The meters between two vehicles, and between two rows on top of the length
#: of the front one's longest.
ROOM = 1.5
#: How many times the usual length makes a vehicle stand behind the others.
#: Burnout 2's trains are 4 times as long as its usual vehicle and its airliner
#: 8 times; its light aircraft and its buses are 1.3 times.
OVERSIZE = 2.5
#: How much wider than deep the rows of the usual vehicles are, about.
SPREAD = 2.5
#: Farther from its own origin, in meters, than a vehicle has a point. A damaged
#: file can say any number, and one such vertex must neither send the others out
#: of sight nor cost its own vehicle the place.
LIMIT = 500.0
#: Which vehicle a mesh is of, as the producers state it.
MODEL = "srcsdk.model"


def vehicle_of(scene, instance):
    """The vehicle placement `instance` belongs to: what its producer says,
    else the head of its label."""
    stated = (scene.mesh_extras_for(instance) or {}).get(MODEL)
    return stated or scene.placements()[instance][2].split("/", 1)[0]


def members(scene):
    """`{vehicle: [placement]}` in the order of the file."""
    out = collections.OrderedDict()
    for k in range(len(scene.placements())):
        out.setdefault(vehicle_of(scene, k), []).append(k)
    return out


def _box(scene, held):
    """The box of one vehicle around its own origin, by the points a vehicle
    can have, or None where it has none of them."""
    placed = scene.placements()
    points = [v for k in held for v in scene.world_vertices(placed[k])
              if all(-LIMIT <= c <= LIMIT for c in v)]
    if not points:
        return None
    axes = list(zip(*points))
    return [min(a) for a in axes], [max(a) for a in axes]


def _rows(names, boxes, limit, most=0):
    """`names` cut into rows no wider than `limit`, but one a row at least. With
    `most` rows made, the last takes what is left."""
    rows, wide = [[]], 0.0
    for name in names:
        lo, hi = boxes[name]
        more = hi[0] - lo[0] + ROOM
        if rows[-1] and wide + more > limit + ROOM and len(rows) != most:
            rows.append([])
            wide = 0.0
        rows[-1].append(name)
        wide += more
    return [row for row in rows if row]


def places(boxes):
    """`{name: (dx, dy, dz)}` for `{name: (lo, hi)}`, in that order."""
    if not boxes:
        return {}
    long = {n: max(hi[0] - lo[0], hi[2] - lo[2]) for n, (lo, hi) in boxes.items()}
    usual = sorted(long.values())[(len(long) - 1) // 2]
    near = [n for n in boxes if long[n] <= usual * OVERSIZE]
    total = sum(boxes[n][1][0] - boxes[n][0][0] + ROOM for n in near)
    deep = sum(boxes[n][1][2] - boxes[n][0][2] + 2 * ROOM for n in near) / len(near)
    count = max(1, int(round(math.sqrt(total / (SPREAD * deep)))))
    widest = max(boxes[n][1][0] - boxes[n][0][0] for n in boxes)
    rows = _rows(near, boxes, total / count, count) + _rows(
        [n for n in boxes if n not in near], boxes, max(widest, total / count))
    out, front = {}, 0.0
    for row in rows:
        wide = sum(boxes[n][1][0] - boxes[n][0][0] + ROOM for n in row) - ROOM
        left, back = -wide / 2.0, 0.0
        for n in row:
            lo, hi = boxes[n]
            out[n] = (left - lo[0], -lo[1], front - hi[2])
            left += hi[0] - lo[0] + ROOM
            back = max(back, hi[2] - lo[2])
        front -= back + 2 * ROOM
    return {name: out[name] for name in boxes}


def _moved(transform, by):
    m = tuple(transform or mesh_mod.IDENTITY)
    return m[:9] + tuple(m[9 + k] + by[k] for k in range(3))


def side_by_side(scene):
    """`scene`, with its vehicles parked; it is changed in place.

    A file of one vehicle is left as it is, and so is a vehicle without one
    point that a vehicle can have: it keeps its origin.
    """
    held = members(scene)
    boxes = collections.OrderedDict()
    for name, instances in held.items():
        box = _box(scene, instances)
        if box is not None:
            boxes[name] = box
    if len(boxes) < 2:
        return scene
    scene.lineup = places(boxes)
    scene.stored = list(scene.placements())
    scene.instances = [
        (index, _moved(transform, scene.lineup.get(vehicle_of(scene, k),
                                                   (0.0, 0.0, 0.0))), label)
        for k, (index, transform, label) in enumerate(scene.stored)]
    scene._bounds = None
    return scene


def place_of(scene, instance):
    """Where the vehicle of this placement was put, or None in a scene that is
    no line-up."""
    lineup = getattr(scene, "lineup", None)
    return lineup.get(vehicle_of(scene, instance)) if lineup else None


def alone(scene, name):
    """A copy of a line-up in which `name` is back around its own origin, as
    the file has it."""
    if name not in (getattr(scene, "lineup", None) or ()):
        return scene
    out = copy.copy(scene)
    out.lineup = dict(scene.lineup)
    out.lineup[name] = (0.0, 0.0, 0.0)
    out.instances = [scene.stored[k] if vehicle_of(scene, k) == name else row
                     for k, row in enumerate(scene.instances)]
    out._bounds = None
    return out
