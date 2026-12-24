"""srcsdk.model.dstrack — the parts of a Burnout Legends DS track that are not
display lists, and the one frame they all stand in.

A track folder (`game_data/tracks/<name>/`, 12 of them, byte-identical in both
regional builds) is read by the game like this [decoded from the NTSC-U ARM9;
the addresses below are RAM addresses of that build]:

    l1.4x4            texture pages                       02036A1C, 020086DC
    l1.lst            the drawn world, one list per cell  02036B34, 02035BAC
    l1.rgd            which list each map cell draws      02036C98, 02034290
    l2.nob            the ground: collision per cell      02036A74, 02036680
    l2.rgd            which ground each map cell has      02036CE8, 02036680
    l1.mut            texture coordinates that change     02036BAC, 02033DA4
    <name>_0/_1.nbg   the sky, upper and lower half       0200BF74, 02013A3C
    <name>.ngp        four race layouts (`codecs.dsdata`) 020380F8

`l2.nob` is not a far level of detail: nothing draws it. It is what
`02036680` asks for the height under a wheel and for the kind of surface there.

**One frame.** The world position of a car and every `.ngp` point is a signed
integer triple. The game draws a list under `MTX_TRANS(0x3FFF8, 0, -0x3FFF8)`
and `MTX_SCALE(8, 8, 8)` (020343C0..020343D0) and everything else at `-x`, so

    x = -(8 * list_x + 0x3FFF8)     y = 8 * list_y     z = 8 * list_z - 0x3FFF8

[decoded], and the ground's vertices use the lists' numbers. Checked on the 12
tracks: each of the 8,345 world cells and 3,684 ground cells touches the map
cell its grid gives it, and 84% of the world vertices that stand over a ground
vertex have its height.

The three clip matrices of `ds_world_context_native_witness.json` show the
game's screen to be a right-handed view of these `x, y, z`, and a mirrored one
of the numbers in the list [observed, 3 of 3]. A viewer that draws the list as
it is shows the signs backward. A second witness: in the order the lists give
them, 6,480 of 6,487 road triangles of three tracks face up in this frame, and
all 46 quads of the *Checkpoint* and *Finish* signs read from left to right on
their front face. The frame is worked into the vertices, because a mirrored
placement would turn every face over again.

**The unit** is 128 to a meter [inferred]. The points of a race route stand 10
meters apart on that reading (1,280 units, within 2% on 12,850 of 12,850
steps of the 24 routes). The 68 player cars are then 4.4 to 10.1 meters long,
5.0 at the median, and 2.2 wide, and the bus of the traffic is 9.8 long.

**Ground records** (`l2.nob`) [decoded, 3,684 records, 70,263 faces]::

    u32 count, count x {u32 offset, u32 0}
    record: u16 vertices, u16 faces, u32 0xCDCDCDCD, u32 16, u32 faces offset
            vertices x {s16 x, y, z, u16 BGR555}     the baked light of the road
            faces x {u16 kind, u16 a, b, c}

The kind's bits, by what the ARM9 does with them (it reads `kind >> 4`): 0x0200
is the road (a bonus asks for all four wheels on it, 0203D838); 0x0800 and 0x4000 stop a car (020400C0); 0x2000 is ground with a
second level over or under it, whose nearer height is taken (020410B4); 0x1000
raises a flag read at 0203E9FC. The other bits occur on `silverlake`,
`airport`, `bigsurf`, and `interstate` and no reader of them was found.

**Texture coordinate changes** (`l1.mut`) [decoded, 12 files, 88 rows]::

    u32 count, 28 bytes of 0xCD, count x u32 offset
    row: s16 material, s16 kind, s32 page size, s16 0, s16 n, n x u32 offset

An offset is a TEXCOORD word of `l1.lst`, on 18,146 of 18,146. The game writes
to those words in its own copy: it scrolls them, or sets them to zero. The
pages of every row it sets to zero have a transparent texel there, which makes
the polygon vanish.
"""
import collections
import math
import struct

from . import mesh as mesh_mod

UNITS_PER_METER = 128.0
#: The scale and the offset the game draws a list with, in world units.
LIST_SCALE = 8
LIST_ORIGIN = 0x3FFF8
#: One map cell, in world units: the 0x91A2B3C5 multiply at 0203669C.
CELL = 7200

_S = 4096.0 * LIST_SCALE / UNITS_PER_METER
_T = LIST_ORIGIN / UNITS_PER_METER


def from_world(x, y, z):
    """A world position (a car, an `.ngp` point) in the scene, in meters."""
    return (x / UNITS_PER_METER, y / UNITS_PER_METER, z / UNITS_PER_METER)


def from_list(x, y, z):
    """A list or ground vertex, as its three integers, in the scene."""
    return from_world(-(LIST_SCALE * x + LIST_ORIGIN), LIST_SCALE * y,
                      LIST_SCALE * z - LIST_ORIGIN)


def from_decoded(vertex):
    """The same for a vertex of `dslistgeometry.decode_directory`, which gives a
    list's numbers over 4,096."""
    x, y, z = vertex
    return (-(_S * x + _T), _S * y, _S * z - _T)


# --------------------------------------------------------------- the ground --
ROAD, BLOCKING, BLOCKING_2, TWO_LEVELS, FLAGGED = (
    0x0200, 0x0800, 0x4000, 0x2000, 0x1000)

GroundFace = collections.namedtuple("GroundFace", "kind a b c")


class GroundRecord(object):
    """The collision of one map cell."""

    __slots__ = ("index", "offset", "size", "vertices", "light", "faces")

    def __init__(self, index, offset, size, vertices, light, faces):
        self.index = index
        self.offset = offset
        self.size = size
        self.vertices = vertices          # [(x, y, z)] list integers
        self.light = light                # [BGR555]
        self.faces = faces                # [GroundFace]


def parse_ground(data):
    """`[GroundRecord]` of a decompressed `.nob`, or `ValueError` saying why
    these bytes are not one."""
    data = bytes(data)
    size = len(data)
    if size < 4:
        raise ValueError("a DS ground file begins with a count; this is %d "
                         "bytes" % size)
    count, = struct.unpack_from("<I", data)
    if not 1 <= count <= 65536 or 4 + 8 * count > size:
        raise ValueError("%d ground records cannot fit in %d bytes"
                         % (count, size))
    out = []
    end = 4 + 8 * count
    for index in range(count):
        at, zero = struct.unpack_from("<II", data, 4 + 8 * index)
        if zero or at != end or at + 16 > size:
            raise ValueError("ground record %d is at %d; the one before it "
                             "ends at %d" % (index, at, end))
        n, n_faces, _fill, verts_at, faces_at = struct.unpack_from(
            "<HHIII", data, at)
        end = at + faces_at + 8 * n_faces
        if verts_at != 16 or faces_at != 16 + 8 * n or end > size:
            raise ValueError("ground record %d holds %d vertices and %d faces "
                             "that do not fit its offsets" % (index, n, n_faces))
        rows = [struct.unpack_from("<3hH", data, at + 16 + 8 * i)
                for i in range(n)]
        faces = [GroundFace(*struct.unpack_from("<4H", data,
                                                at + faces_at + 8 * i))
                 for i in range(n_faces)]
        if any(max(f.a, f.b, f.c) >= n for f in faces):
            raise ValueError("ground record %d has a face outside its %d "
                             "vertices" % (index, n))
        out.append(GroundRecord(index, at, end - at, [r[:3] for r in rows],
                                [r[3] for r in rows], faces))
    return out


def kind_name(kind):
    """The material of one surface kind, the spelling `view3d.palette` colors."""
    return "collision_tag_0x%04X" % kind


def kind_text(kind):
    """What the game does on this kind of ground, for a person."""
    said = [text for bit, text in (
        (ROAD, "road"), (BLOCKING, "stops a car"),
        (BLOCKING_2, "stops a car (second bit)"),
        (TWO_LEVELS, "two levels"), (FLAGGED, "flagged"))
        if kind & bit]
    return ", ".join(said) or "off the road"


def ground_mesh(record, name=""):
    """One cell's ground in the scene, one material per surface kind."""
    kinds = sorted({f.kind for f in record.faces})
    slot = {kind: i for i, kind in enumerate(kinds)}
    # With x mirrored, the file's own order puts the upper side up on 69,854
    # of the 70,263 faces.
    return mesh_mod.Mesh(
        name=name or "ground %d" % record.index,
        vertices=[from_list(*v) for v in record.vertices],
        triangles=[mesh_mod.Triangle(f.a, f.b, f.c, slot[f.kind])
                   for f in record.faces if len({f.a, f.b, f.c}) == 3],
        materials=[kind_name(kind) for kind in kinds])


def unlit(mesh):
    """`mesh` at full brightness: the game shows it in its picture's own
    colors, and a viewer would shade a mesh that states no light."""
    mesh.colors = [(255, 255, 255, 255)] * len(mesh.vertices)
    mesh.color_unity = 255.0
    return mesh


def cells_of(grid):
    """`{record: (column, row)}` of an `.rgd`: a cell's number is its record's
    index. Row 0 is the row with the largest z (020366F8)."""
    return {value: (i % grid.width, i // grid.width)
            for i, value in enumerate(grid.cells) if value != grid.empty}


# -------------------------------------------------- changing coordinates ----
SCROLL_U, SCROLL_V, NOT_IN_CRASH, NOT_LAST_LAP, LAST_LAP = 0, 1, 3, 4, 5

CHANGE_TEXT = {
    SCROLL_U: "scrolls across (lit arrows)",
    SCROLL_V: "scrolls along (water)",
    NOT_IN_CRASH: "hidden in Crash mode",
    NOT_LAST_LAP: "hidden on the last lap (the Checkpoint sign)",
    LAST_LAP: "shown on the last lap only (the Finish sign)",
}

Change = collections.namedtuple("Change", "material kind page_size words "
                                          "offset")


def parse_changes(data):
    """`[Change]` of a decompressed `.mut`, or `ValueError`."""
    data = bytes(data)
    size = len(data)
    if size < 32:
        raise ValueError("a DS change table's head is 32 bytes; this is %d"
                         % size)
    count, = struct.unpack_from("<I", data)
    if count > 1024 or 32 + 4 * count > size:
        raise ValueError("%d change rows cannot fit in %d bytes"
                         % (count, size))
    out = []
    for i in range(count):
        at, = struct.unpack_from("<I", data, 32 + 4 * i)
        if at % 4 or not 32 + 4 * count <= at <= size - 12:
            raise ValueError("change row %d is at %d, outside the file"
                             % (i, at))
        material, kind, page, _zero, n = struct.unpack_from("<hhihh", data, at)
        if n < 0 or at + 12 + 4 * n > size:
            raise ValueError("change row %d names %d words past the end of "
                             "the file" % (i, n))
        out.append(Change(material, kind, page,
                          struct.unpack_from("<%dI" % n, data, at + 12), at))
    return out


# ------------------------------------------------------------------ the sky --
#: The panorama is 256 pixels around and 128 high. `02013A3C` puts its two
#: halves at screen rows -24 and 40 as sixteen 64 x 64 sprites behind the 3D
#: layer, repeats it every 256 pixels, and moves it by `yaw >> 6`: 1,024 pixels
#: a turn, so it goes around four times.
SKY_WIDTH, SKY_HEIGHT = 256, 128
SKY_REPEATS = 4
#: The row on the horizon. The panorama starts 24 rows above the screen, and
#: the camera looks level in 3 of 3 native frames, which puts the horizon on
#: screen row 96.
SKY_HORIZON = 24 + 96
#: The column straight ahead when the camera's yaw is zero: the screen's middle.
SKY_AHEAD = 128

SKY_PANORAMA, SKY_CAP, SKY_BACKDROP = ("sky panorama", "sky above the panorama",
                                       "sky backdrop")
CAP_ROWS = 32
_SEGMENTS = 64
_CAP_RINGS = 6
_TURN = 2.0 * math.pi / (SKY_WIDTH * SKY_REPEATS)
#: Everything lies inside a unit sphere around the eye, like `model.skydome`'s.
_RADIUS = 1.0 / math.hypot(1.0, SKY_HORIZON * _TURN)


def _ring(height, radius):
    """One ring of the dome: `(x, y, z)` and the panorama's u per segment."""
    out = []
    for i in range(_SEGMENTS + 1):
        u = SKY_REPEATS * i / _SEGMENTS
        # A camera at yaw `a` looks along (-sin a, 0, cos a) (02039B04).
        a = (u * SKY_WIDTH - SKY_AHEAD) * _TURN
        out.append(((-math.sin(a) * radius, height, math.cos(a) * radius), u))
    return out


def _band(name, material, rows):
    """Quads between consecutive `(height, radius, v)` rings, facing the eye."""
    vertices, uvs, triangles = [], [], []
    for height, radius, v in rows:
        for point, u in _ring(height, radius):
            vertices.append(point)
            uvs.append((u, v))
    stride = _SEGMENTS + 1
    for r in range(len(rows) - 1):
        for i in range(_SEGMENTS):
            a, b = r * stride + i, (r + 1) * stride + i
            for t in ((a, b, a + 1), (a + 1, b, b + 1)):
                if len({vertices[k] for k in t}) == 3:
                    triangles.append(mesh_mod.Triangle(*t, 0))
    return unlit(mesh_mod.Mesh(name=name, vertices=vertices, uvs=[uvs],
                               triangles=triangles, materials=[material]))


def sky_meshes():
    """The panorama around the eye, closed above and below.

    The band is the game's own picture at the game's own bearing, with square
    pixels. The game's backdrop slides at 1,024 pixels a turn where its lens
    would need 1,657, so its picture stands 1.6 times taller here than on the
    console's screen [decoded: `tan(20 degrees)` over 96 rows at 02039670].

    **The rest is not in the game's sky.** Its camera never looks up past the
    panorama, and below it the screen shows the backdrop color, which is what
    the floor here wears. The cap over the top row runs from that row's own
    colors to their mean, only so that a free camera finds no hole.
    """
    def height(row):
        return (SKY_HORIZON - row) * _TURN * _RADIUS

    top, bottom = height(0), height(SKY_HEIGHT)
    lift = math.atan2(top, _RADIUS)
    cap = []
    for i in range(_CAP_RINGS + 1):
        angle = lift + (math.pi / 2 - lift) * i / _CAP_RINGS
        cap.append((math.sin(angle), max(0.0, math.cos(angle)),
                    (0.5 + (CAP_ROWS - 1) * i / _CAP_RINGS) / CAP_ROWS))
    cap[-1] = (1.0, 0.0, cap[-1][2])
    edge = 0.5 / SKY_HEIGHT
    return [
        _band("panorama", SKY_PANORAMA, [(top, _RADIUS, edge),
                                         (bottom, _RADIUS, 1.0 - edge)]),
        _band("cap", SKY_CAP, cap[::-1]),
        _band("floor", SKY_BACKDROP, [(bottom, _RADIUS, 0.5),
                                      (bottom, 0.0, 0.5)]),
    ]


def sky_cap_pixels(panorama):
    """The `CAP_ROWS` rows over the panorama: its top row, fading to its mean."""
    row = [panorama[4 * x:4 * x + 3] for x in range(SKY_WIDTH)]
    mean = [sum(p[k] for p in row) / float(SKY_WIDTH) for k in range(3)]
    out = bytearray()
    for y in range(CAP_ROWS):
        t = y / float(CAP_ROWS - 1)
        for p in row:
            out += bytes(int(p[k] + (mean[k] - p[k]) * t + 0.5)
                         for k in range(3)) + b"\xff"
    return bytes(out)


# ------------------------------------------------------------- road objects --
#: `02030EDC` draws list `kind` of `effects/objects.eff` at a quarter of its
#: size with `effects/objects.4x4` as a 128 x 128 page, after writing a full
#: white to the color register; no list of that file writes another.
OBJECT_SCALE = 0x400 / 4096.0


def object_vertex(vertex):
    """A road object's vertex (over 4,096) about its own place, in meters."""
    s = 4096.0 * OBJECT_SCALE / UNITS_PER_METER
    return (-s * vertex[0], s * vertex[1], s * vertex[2])


def list_table(data):
    """The offset of each display list a `.eff` head names.

    The head's word at +0x14 is the table, its byte at +1 the count, and a
    list's commands follow a 32-byte header with their size at +0x18
    (02030F64..02030F98).
    """
    data = bytes(data)
    if len(data) < 0x18:
        raise ValueError("a DS effect head is 24 bytes; this file is %d"
                         % len(data))
    count, table = data[1], struct.unpack_from("<I", data, 0x14)[0]
    if table + 4 * count > len(data):
        raise ValueError("%d list offsets at %d run past the %d-byte file"
                         % (count, table, len(data)))
    return [at + 32 for at in struct.unpack_from("<%dI" % count, data, table)]


# --------------------------------------------------------------- start grid --
#: Where the four opponents line up, `[track][layout]`: how far each stands to
#: the side of the route, in world units (0207FC7C, the same 96 words in both
#: builds). Along the route they stand at points 4, 4.5, 5, and 5.5, and the
#: player at point 1 (0203851C, 02038C30).
GRID_SIDES = {
    "riviera": ((0, -600, 1000, -1000), (0, -600, 1000, -1000)),
    "silverlake": ((0, -600, 1000, -1000), (0, -600, 1000, -1000)),
    "palmbay": ((0, -600, 1000, -1000), (0, -600, 1000, -1000)),
    "downtown": ((0, 400, 800, 1200), (0, -400, -800, -1200)),
    "paradise": ((0, -600, 1000, -1000), (0, -600, 1000, -1000)),
    "golden": ((1700, 1300, 900, 500), (1300, 1700, 900, 500)),
    "airport": ((0, 300, 700, 450), (0, -200, -500, -400)),
    "interstate": ((0, -600, 1000, -1000), (-1000, 500, 500, 1000)),
    "vineyard": ((0, -600, 1000, -1000), (1500, 1200, 900, 600)),
    "harbour": ((0, 200, 600, 400), (-200, -400, -600, -500)),
    "bigsurf": ((0, -600, 1000, -1000), (-600, 1000, -1000, 0)),
    "dockside": ((0, -600, 1000, -1000), (0, -600, 1000, -1000)),
}
GRID_PLAYER = 1.0
GRID_OPPONENTS = (4.0, 4.5, 5.0, 5.5)


def along(points, at, side=0.0):
    """`(position, direction)` at `at` points along a route, `side` world units
    to its side: the interpolation at 02037DF8."""
    i = min(int(at), len(points) - 2)
    t = at - i
    a, b = points[i], points[i + 1]
    dx, dz = b[0] - a[0], b[2] - a[2]
    length = math.hypot(dx, dz) or 1.0
    return ((a[0] + dx * t - dz / length * side,
             a[1] + (b[1] - a[1]) * t,
             a[2] + dz * t + dx / length * side),
            (dx / length, 0.0, dz / length))


def road_edges(points, widths):
    """`(left, right)` world points of a route's road, from its two widths.

    The first width lies to the left of the direction of travel: 150 units
    inside the edges that gives, the ground can be driven on at 8,176 of 8,592
    points of the 24 routes, against 6,511 the other way around [observed].
    """
    left, right = [], []
    n = len(points)
    for i, (first, second) in enumerate(widths[:n]):
        a, b = points[max(0, i - 1)], points[min(n - 1, i + 1)]
        dx, dz = b[0] - a[0], b[2] - a[2]
        length = math.hypot(dx, dz) or 1.0
        x, y, z = points[i]
        for out, side in ((left, -first), (right, second)):
            out.append((x - dz / length * side, y, z + dx / length * side))
    return left, right
