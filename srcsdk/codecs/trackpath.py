"""srcsdk.codecs.trackpath — paths as polylines: scene, OBJ and JSON.

Shared by the codecs that decode a path rather than a surface: the Burnout 1
Xbox ghost (`b1ghost`), the racing lines (`b1tables`, `.eds`), and the
per-unit hulls drawn as outlines. Not a codec; it registers nothing.

**Why its own OBJ writer.** `model.export.obj_bytes` writes faces only; a
`Mesh` carrying `segments` and no triangles comes out as bare `v` lines, which
every OBJ reader imports as loose points. A path is a line, and Wavefront has
the `l` record for exactly that, so this module writes `v` then `l`. The
integration note for the round asks whether `obj_bytes` should learn `l`
records; until it does, a path export goes through `path_obj_bytes`.

Coordinates are the file's own, unchanged (`model.mesh`'s rule): no axis flip,
no recentering, no unit scaling.

Stdlib-only.
"""
import json

from ..model import mesh as mesh_mod

COORD = "%.6f"


def polyline_mesh(name, points, closed=False, material="path"):
    """A line-list `Mesh` through `points` (consecutive segments)."""
    pts = [tuple(float(c) for c in p[:3]) for p in points]
    segs = [(i, i + 1) for i in range(len(pts) - 1)]
    if closed and len(pts) > 2:
        segs.append((len(pts) - 1, 0))
    return mesh_mod.Mesh(name=name, vertices=pts, triangles=[],
                         segments=segs, materials=[material])


def scene_of(name, paths):
    """`paths` is `[(label, points, closed)]`; one placed mesh per path."""
    scene = mesh_mod.Scene(name=name)
    for label, points, closed in paths:
        if len(points) < 2:
            continue
        i = scene.add_mesh(polyline_mesh(label, points, closed))
        scene.place(i, label=label)
    return scene


def path_obj_bytes(paths, source_name="path"):
    """Wavefront OBJ text with one `o` group, `v` lines and an `l` record
    per path. `paths` is `[(label, points, closed)]`."""
    out = ["# srcsdk path export from %s" % source_name,
           "# coordinates are the file's own; l records are polylines"]
    base = 1
    for label, points, closed in paths:
        if len(points) < 2:
            continue
        out.append("o %s" % "".join(ch if ch.isalnum() or ch in "-_."
                                    else "_" for ch in str(label)))
        for p in points:
            out.append("v " + " ".join(COORD % float(c) for c in p[:3]))
        idx = list(range(base, base + len(points)))
        if closed and len(points) > 2:
            idx.append(base)
        # One `l` per path; long lines are legal OBJ but some readers cap
        # line length, so the record is split with shared end vertices.
        for k in range(0, len(idx) - 1, 512):
            chunk = idx[k:k + 513]
            out.append("l " + " ".join(str(i) for i in chunk))
        base += len(points)
    return ("\n".join(out) + "\n").encode("utf-8")


def path_json_bytes(doc):
    return json.dumps(doc, indent=1, sort_keys=False).encode("utf-8")


def parse_obj_lines(data):
    """Read `v` and `l` records back, independently of the writer:
    `[(name, [points], [[1-based global indices]])]`."""
    if isinstance(data, bytes):
        data = data.decode("utf-8")
    verts, objs, cur = [], [], None
    for line in data.splitlines():
        parts = line.split()
        if not parts or parts[0].startswith("#"):
            continue
        if parts[0] == "o":
            cur = [parts[1] if len(parts) > 1 else "", [], []]
            objs.append(cur)
        elif parts[0] == "v":
            p = tuple(float(x) for x in parts[1:4])
            verts.append(p)
            if cur is not None:
                cur[1].append(p)
        elif parts[0] == "l" and cur is not None:
            cur[2].append([int(x) for x in parts[1:]])
    return [tuple(o) for o in objs], verts


def bounds(points):
    xs, ys, zs = zip(*[p[:3] for p in points])
    return ((min(xs), min(ys), min(zs)), (max(xs), max(ys), max(zs)))


def nearest_distance_xz(point, polyline):
    """Shortest XZ-plane distance from `point` to the segments of
    `polyline` (brute force; callers keep the inputs small)."""
    px, pz = point[0], point[2]
    best = None
    for a, b in zip(polyline, polyline[1:]):
        ax, az, bx, bz = a[0], a[2], b[0], b[2]
        dx, dz = bx - ax, bz - az
        ll = dx * dx + dz * dz
        t = 0.0 if ll == 0 else max(0.0, min(1.0, ((px - ax) * dx
                                                   + (pz - az) * dz) / ll))
        qx, qz = ax + t * dx, az + t * dz
        d = ((px - qx) ** 2 + (pz - qz) ** 2) ** 0.5
        if best is None or d < best:
            best = d
    return best
