"""srcsdk.model.dsraces — the race layouts of a Burnout Legends DS track.

`<name>.ngp` [decoded from the NTSC-U ARM9, and held to every byte of the 24
files]::

    u32 layouts                      4 on 24 of 24
    layouts x 1,204-byte record      RACE NORMALE, RACE REVERSE, two crashes
    then the points, with no gap: every byte belongs to a list a record names

    +0x000  char name[128]
    +0x080  s16 traffic, pickups, objects, ends     counts of the lists below
    +0x088  u32 0                                   the game's own cursor
    +0x08C  {u16 0, u16 n, u32 at}  the route       n x {s32 x, y, z}
    +0x094  the same again: a race names one list twice
    +0x09C  {u16 0, u16 n, u32 at}  its road        n x {s32 left, s32 right}
    +0x0A4  24 x {u8 0, u8 vehicle, u16 n, u32 at}  traffic paths, x, y, z
    +0x164  {u16 0, u16 n, u32 at}  the camera's flight before a crash
    +0x16C  the same: a second path, on the ground
    +0x174  10 x {u16 kind << 8, u16 0, s32 x, y, z}          pickups
    +0x214  10 x {u32 0, s32 x, y, z}                         ends of a crash
    +0x2B4  16 x {u16 0, u8 list, u8 0, s32 x, y, z, 16 zeros}  road objects

What reads each part, by RAM address: the loader rebases the lists at
020380F8..02038274. The route places the cars (02039078, 02037DF8) and names
the nearest point (02037734); its two widths are the way to the left and the
right edge of the road (02037930). A traffic path carries the vehicle its byte
names and starts it `i * n / 32` points along (0203878C). The camera flies the
path at +0x164, looking one point ahead (020397B8, 02039994), and the player
who comes within 4,048 units of an end has left the junction (020376A4). Pickups
and road objects are drawn (0203452C, 020345B4). The path at +0x16C is rebased
at 0203823C and no reader of it was found; on 21 of 24 it begins within 6,000
units of the route's own first point.

A race has the route twice, its widths, and no ends; a crash has ends, pickups,
the flight, and one route. `harbour`'s first crash is the exception that also
carries a race's repeated route, widths, and two objects.

Positions are world units; `model.dstrack.from_world` puts them in the scene.
"""
import struct

from . import dstrack
from . import mesh as mesh_mod

RECORD = 1204
TRAFFIC, PICKUPS, ENDS, OBJECTS = 24, 10, 10, 16
#: `(dx >> 4)^2 + (dz >> 4)^2 < 0xFA00` (020376F4).
END_RADIUS = 16 * 0xFA00 ** 0.5


class PathList(object):
    """One run of points (or of road widths) a record names."""

    __slots__ = ("label", "offset", "count", "vehicle", "points")

    def __init__(self, label, offset, count, points, vehicle=0):
        self.label = label
        self.offset = offset
        self.count = count
        self.points = points
        self.vehicle = vehicle


class Layout(object):
    """One race or crash: its lists and its placed things, in world units."""

    __slots__ = ("index", "offset", "name", "route", "repeat", "widths",
                 "traffic", "flight", "second", "pickups", "ends", "objects")

    @property
    def is_race(self):
        return not self.ends

    @property
    def title(self):
        return self.name or "LAYOUT %d" % (self.index + 1)

    def lists(self):
        """Every list the record names, a race's repeated route once."""
        rows = [self.route, self.repeat, self.widths] + self.traffic + [
            self.flight, self.second]
        out, seen = [], set()
        for row in rows:
            if row.count and row.offset not in seen:
                seen.add(row.offset)
                out.append(row)
        return out


def _list(blob, at, label, item="<3i"):
    """The `PathList` a record's eight bytes at `at` name, checked."""
    _zero, vehicle, count, offset = struct.unpack_from("<BBHI", blob, at)
    size = struct.calcsize(item)
    if count and not 4 <= offset <= len(blob) - size * count:
        raise ValueError("%s names %d points at %d, past the end of the "
                         "%d-byte file" % (label, count, offset, len(blob)))
    points = [struct.unpack_from(item, blob, offset + size * i)
              for i in range(count)]
    return PathList(label, offset if count else 0, count, points, vehicle)


def _layout(blob, index):
    at = 4 + RECORD * index
    out = Layout()
    out.index, out.offset = index, at
    out.name = blob[at:at + 128].split(b"\0", 1)[0].decode("latin-1").strip()
    counts = struct.unpack_from("<4h", blob, at + 0x80)
    for n, most, what in zip(counts, (TRAFFIC, PICKUPS, OBJECTS, ENDS),
                             ("traffic paths", "pickups", "objects", "ends")):
        if not 0 <= n <= most:
            raise ValueError("race layout %d says it has %d %s; there is room "
                             "for %d" % (index, n, what, most))
    traffic, pickups, objects, ends = counts
    say = "layout %d, " % index
    out.route = _list(blob, at + 0x8C, say + "route")
    out.repeat = _list(blob, at + 0x94, say + "route (repeated)")
    out.widths = _list(blob, at + 0x9C, say + "road widths", "<2i")
    out.traffic = [_list(blob, at + 0xA4 + 8 * i, say + "traffic path %d" % i)
                   for i in range(traffic)]
    out.flight = _list(blob, at + 0x164, say + "camera flight")
    out.second = _list(blob, at + 0x16C, say + "second path")
    out.pickups = []
    for i in range(pickups):
        kind, _z, x, y, z = struct.unpack_from("<HH3i", blob,
                                               at + 0x174 + 16 * i)
        out.pickups.append((kind >> 8, (x, y, z)))
    out.ends = [struct.unpack_from("<3i", blob, at + 0x218 + 16 * i)
                for i in range(ends)]
    out.objects = []
    for i in range(objects):
        _flags, kind, _z, x, y, z = struct.unpack_from("<HBB3i", blob,
                                                       at + 0x2B4 + 32 * i)
        out.objects.append((kind, (x, y, z)))
    return out


def parse(blob):
    """`[Layout]` of a `.ngp`, or `ValueError` saying why it is not one."""
    blob = bytes(blob)
    size = len(blob)
    if size < 4 + RECORD:
        raise ValueError("a DS track package holds at least one %d-byte race "
                         "layout; this file is %d bytes" % (RECORD, size))
    count, = struct.unpack_from("<I", blob)
    if not 1 <= count <= 64 or 4 + RECORD * count > size:
        raise ValueError("%d race layouts cannot fit in a %d-byte file"
                         % (count, size))
    if blob[4:8] != b"RACE":
        raise ValueError("not a DS track package: the first layout's name "
                         "begins %r, not 'RACE'" % blob[4:8])
    return [_layout(blob, i) for i in range(count)]


# ---------------------------------------------------------------- the scene --
def _lines(name, runs):
    """Polylines as one line mesh, in the scene."""
    vertices, segments = [], []
    for run in runs:
        base = len(vertices)
        vertices.extend(dstrack.from_world(*p) for p in run)
        segments.extend((base + i, base + i + 1) for i in range(len(run) - 1))
    return mesh_mod.Mesh(name=name, vertices=vertices, segments=segments)


def _points(name, points):
    return mesh_mod.Mesh(name=name, vertices=[dstrack.from_world(*p)
                                              for p in points])


def start_grid(track, layout):
    """`[(position, direction)]` in world units: the player, then the four
    opponents of a race. `[]` for a crash or a track the game has no row for."""
    rows = dstrack.GRID_SIDES.get(str(track).lower())
    route = layout.route.points
    if rows is None or not layout.is_race or layout.index > 1 \
            or len(route) < 8:
        return []
    return [dstrack.along(route, dstrack.GRID_PLAYER)] + [
        dstrack.along(route, at, side)
        for at, side in zip(dstrack.GRID_OPPONENTS, rows[layout.index])]


def meshes(track, layouts):
    """`[(layout, mesh)]`: every route, path, and place, as lines and points.

    A place gets no surface: a pickup is a point the game puts a sprite on, and
    the end of a crash is a distance from one.
    """
    out = []
    for layout in layouts:
        title = layout.title
        rows = [_lines(title + ", route", [layout.route.points])]
        if layout.widths.count:
            rows.append(_lines(title + ", road edges", dstrack.road_edges(
                layout.route.points, layout.widths.points)))
        rows.append(_lines(title + ", traffic paths",
                           [p.points for p in layout.traffic]))
        rows.append(_points(title + ", start grid",
                            [p for p, _d in start_grid(track, layout)]))
        rows.append(_lines(title + ", camera flight", [layout.flight.points]))
        rows.append(_lines(title + ", second path", [layout.second.points]))
        rows.append(_points(title + ", pickups",
                            [p for _k, p in layout.pickups]))
        rows.append(_points(title + ", crash ends", layout.ends))
        out.extend((layout, mesh) for mesh in rows if mesh.vertices)
    return out


def scene(track, layouts):
    """Those meshes as a scene in the hidden Logical role, like the points and
    lines of the other titles' gameplay files."""
    out = mesh_mod.Scene(name="race layouts")
    for layout, mesh in meshes(track, layouts):
        out.place(out.add_mesh(mesh), None, mesh.name,
                  extras={"srcsdk.group": layout.title},
                  mesh_extras={"srcsdk.object_role": "logical",
                               "srcsdk.logical_kind": mesh.name.rsplit(", ", 1)[-1],
                               "srcsdk.mesh_role": mesh.name})
    return out
