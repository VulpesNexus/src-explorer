"""Read-only DS GXFIFO geometry inside Legends effect and level payloads.

Nintendo's packed FIFO carries four command bytes followed by their parameter
words. The command values, parameter lengths and fixed-point widths follow
the DS geometry-engine documentation; the surrounding Criterion records are
not yet interpreted. Meshes therefore retain local coordinates and no
placement transform or texture-page identity is claimed.
"""
import copy
import struct

from .mesh import IDENTITY, Mesh, Scene, Triangle


PARAMS = {0: 0, 0x10: 1, 0x11: 0, 0x12: 1, 0x13: 1, 0x14: 1,
          0x15: 0, 0x16: 16, 0x17: 12, 0x18: 16, 0x19: 12,
          0x1A: 9, 0x1B: 3, 0x1C: 3, 0x20: 1, 0x21: 1,
          0x22: 1, 0x23: 2, 0x24: 1, 0x25: 1, 0x26: 1,
          0x27: 1, 0x28: 1, 0x29: 1, 0x2A: 1, 0x2B: 1,
          0x30: 1, 0x31: 1, 0x32: 1, 0x33: 1, 0x34: 32,
          0x40: 1, 0x41: 0, 0x50: 1, 0x60: 1,
          0x70: 3, 0x71: 2, 0x72: 1}
VERTEX_COMMANDS = frozenset((0x23, 0x24, 0x25, 0x26, 0x27, 0x28))


def _signed(value, bits):
    mask = (1 << bits) - 1
    value &= mask
    return value - (1 << bits) if value & (1 << (bits - 1)) else value


def _triplet(word, shift):
    return tuple(_signed(word >> i, 10) / float(1 << shift)
                 for i in (0, 10, 20))


def _faces(mode, count):
    if mode == 0:
        if count % 3:
            return None
        return [(i, i + 1, i + 2) for i in range(0, count, 3)]
    if mode == 1:
        if count % 4:
            return None
        return [(i, i + 1, i + 2) for i in range(0, count, 4)] + [
            (i, i + 2, i + 3) for i in range(0, count, 4)]
    if mode == 2:
        return [(i - 2, i - 1, i) if i % 2 == 0 else
                (i - 1, i - 2, i) for i in range(2, count)]
    if count & 1:
        return None
    return [(i - 2, i - 1, i) for i in range(2, count, 2)] + [
        (i - 1, i + 1, i) for i in range(2, count - 1, 2)]


def _completion_vertex(mode, face):
    """Vertex that completed the native polygon before triangulation."""
    last = max(face)
    if mode == 0:
        return (last // 3) * 3 + 2
    if mode == 1:
        return (last // 4) * 4 + 3
    if mode == 3:
        return (last // 2) * 2 + 1
    return last


class DisplayList(object):
    """Observed list geometry; texture is uniform vertex-time TEXIMAGE_PARAM.

    None means unresolved or mixed values, not an inferred material binding.
    triangle_uv_written is True where all three vertices follow a TEXCOORD
    in the same list or record; such UVs are authored, others read (0, 0).
    matrix_commands counts matrix commands (0x10-0x1B) in the record.
    polygon_attr is the POLYGON_ATTR the list or record itself had written when
    BEGIN latched it, or None where it wrote none (the caller's stays in force).
    record is the index of the directory record the list came from, or None.
    triangle_texture_states retains raw (TEXIMAGE_PARAM, PLTT_BASE) pairs
    at polygon completion, aligned with emitted triangles. Unknown registers
    remain None. Texture matrix and placement require separate context.
    """
    __slots__ = ("offset", "end", "mode", "mesh", "commands", "texture",
                 "triangle_texture_states", "triangle_uv_written",
                 "matrix_commands", "polygon_attr", "record")


class GeometryPayload(object):
    def __init__(self, scene, lists, size):
        self.scene, self.lists, self.size = scene, lists, size

    @property
    def vertices(self):
        return sum(len(x.mesh.vertices) for x in self.lists)

    @property
    def triangles(self):
        return sum(len(x.mesh.triangles) for x in self.lists)


def _decode_at(data, start):
    """One complete BEGIN/END list, or None on an invalid candidate."""
    size = len(data)
    offset = start
    limit = min(size, start + 65536)
    begun = ended = False
    mode = None
    position = None
    normal = (0.0, 0.0, 1.0)
    uv = (0.0, 0.0)
    color = (255, 255, 255, 255)
    texture = palette = None
    vertex_states = []
    vertex_uv = []
    matrix_commands = 0
    vertex_textures = set()
    vertices, normals, uvs, colors = [], [], [], []
    commands_seen = 0
    has_normal = has_uv = has_color = False
    while offset + 4 <= limit:
        commands = data[offset:offset + 4]
        if any(command not in PARAMS for command in commands):
            return None
        group_end = offset + 4 + 4 * sum(PARAMS[c] for c in commands)
        if group_end > size or group_end > limit:
            return None
        ptr = offset + 4
        for command in commands:
            words = PARAMS[command]
            end = ptr + 4 * words
            if end > size or end > limit:
                return None
            values = struct.unpack_from("<%dI" % words, data, ptr) \
                if words else ()
            ptr = end
            if command == 0:
                continue
            commands_seen += 1
            if 0x10 <= command <= 0x1B:
                matrix_commands += 1
            if command == 0x40:
                if begun or values[0] > 3:
                    return None
                begun, mode = True, values[0]
            elif command == 0x41:
                if begun:
                    ended = True
                    break
            elif command == 0x20 and begun and not ended:
                word = values[0]
                color = tuple(((word >> shift) & 31) * 255 // 31
                              for shift in (0, 5, 10)) + (255,)
                has_color = True
            elif command == 0x21 and begun and not ended:
                normal = _triplet(values[0], 9)
                has_normal = True
            elif command == 0x22 and begun and not ended:
                word = values[0]
                uv = (_signed(word, 16) / 16.0,
                      _signed(word >> 16, 16) / 16.0)
                has_uv = True
            elif command == 0x2A and not ended:
                texture = values[0]
            elif command == 0x2B and not ended:
                palette = values[0] & 0x1FFF
            elif command in VERTEX_COMMANDS and begun and not ended:
                if command not in (0x23, 0x24) and position is None:
                    # A scan candidate has no witnessed inherited vertex register.
                    return None
                if command == 0x23:
                    word = values[0]
                    position = [_signed(word, 16) / 4096.0,
                                _signed(word >> 16, 16) / 4096.0,
                                _signed(values[1], 16) / 4096.0]
                elif command == 0x24:
                    position = list(_triplet(values[0], 6))
                elif command in (0x25, 0x26, 0x27):
                    axes = {0x25: (0, 1), 0x26: (0, 2),
                            0x27: (1, 2)}[command]
                    position[axes[0]] = _signed(values[0], 16) / 4096.0
                    position[axes[1]] = _signed(values[0] >> 16, 16) / 4096.0
                else:
                    delta = _triplet(values[0], 12)
                    position = [_signed(round(position[i] * 4096) +
                                        round(delta[i] * 4096), 16) / 4096.0
                                for i in range(3)]
                vertex_textures.add(texture)
                vertex_states.append((texture, palette))
                vertex_uv.append(has_uv)
                vertices.append(tuple(position))
                normals.append(normal)
                uvs.append(uv)
                colors.append(color)
        offset = group_end
        if ended:
            break
    if not begun or not ended or len(vertices) < 3:
        return None
    faces = _faces(mode, len(vertices))
    if not faces:
        return None
    faces = [face for face in faces
             if len({vertices[i] for i in face}) == 3]
    triangles = [Triangle(*face, 0) for face in faces]
    if not triangles:
        return None
    mesh = Mesh(name="GXFIFO +%d" % start, vertices=vertices,
                triangles=triangles, normals=normals if has_normal else [],
                uvs=[uvs] if has_uv else [],
                colors=colors if has_color else [])
    result = DisplayList()
    result.offset, result.end, result.mode = start, offset, mode
    result.mesh, result.commands = mesh, commands_seen
    result.triangle_uv_written = tuple(
        all(vertex_uv[i] for i in face) for face in faces)
    result.matrix_commands = matrix_commands
    result.polygon_attr = result.record = None
    result.triangle_texture_states = tuple(
        vertex_states[_completion_vertex(mode, face)] for face in faces)
    result.texture = (next(iter(vertex_textures))
                      if len(vertex_textures) == 1 else None)
    return result


class ModelHeader(object):
    """What the 28-byte head of an ``.eff`` says its display lists are.

    Byte 1 counts the model's own lists and byte 2 a second set; +0x14 and
    +0x18 point at the two pointer arrays, and each pointer at a list 4 bytes
    into its record. The draw routine reads exactly these (Legends DS ARM9
    0x020314C8..0x020314E4: frame 0 is ``[+0x14][0]``, frame n is
    ``[+0x18][n-1]``). In a model with byte 0 set, the second set is the later
    frames of its animation; with byte 2 at 0 its single entry is the drop
    shadow. Vehicles count eight there, which are damage patches and hold no
    display list.
    """

    __slots__ = ("animated", "lists", "frames", "shadow")

    def __init__(self, animated, lists, frames, shadow):
        self.animated = animated
        self.lists = lists              # payload offsets of the FIFO streams
        self.frames = frames
        self.shadow = shadow


def model_header(data):
    """The `ModelHeader` of an ``.eff`` payload, or None when it states none."""
    if len(data) < 32:
        return None
    animated, own, more, _zero = data[:4]
    first, second = struct.unpack_from("<2I", data, 20)
    if (animated > 1 or not own or first != 28
            or second != first + 4 * own
            or second + 4 * max(1, more) > len(data)):
        return None
    at = lambda where, count: tuple(p + 4 for p in struct.unpack_from(
        "<%dI" % count, data, where))
    lists, rest = at(first, own), at(second, max(1, more))
    if any(p + 4 > len(data) for p in lists + rest):
        return None
    return ModelHeader(bool(animated), lists, rest if animated else (),
                       rest[0] if not more else None)


#: A vehicle's piece: its place in 1/4096 units, three angles the game turns it
#: by (0 in every file), the byte size of its display list, and what it is.
#: The list follows. `_draw_vehicle` (Legends DS ARM9, NTSC-U) walks them at
#: 0x020326D8..0x02032854: MTX_TRANS with the first three words; a wheel is
#: rolled by the first angle and, with the steering bit, turned first; a piece
#: with bit 8 has come off and is not drawn; then the list at +32 is sent.
PIECE_HEAD = 32
WHEEL, STEERED, GONE, BODY, DOOR, HOOD = 2, 4, 8, 0x10, 0x40, 0x80


def forward(mesh):
    """`mesh` as the game's screen shows it, facing +z like every other
    Burnout car: z turned round in each vertex and normal.

    The numbers of a DS list are a mirror image of the picture (`model.dstrack`,
    where x is turned for the same reason), and a vehicle's steered wheels and
    door hinges are at its low-z end. One sign answers both, and the order of
    the triangles stays: in it the front faces agree with the stored normals.
    It is worked into the vertices because a mirrored placement would turn
    every face over again.

    It is the picture the game shows. In ten frames held from an emulator the
    red patch beside a tail light of `cars/car`, the pattern of its headlights,
    and the dot on the grille of `traffic/camion2` are on the side they are on
    here, and the road signs of the same frames read as they do in SRC's view
    of the track (`test_vehicle_shapes` keeps two of the frames). So the
    letters read backward, *TAXI* on the sign of `traffic/taxi` and *POLICE* on
    the trunk of `cars/coupecop`, and the game shows them backward too: seen on
    2026-12-24 in the running game, beside a race display and road signs that
    read as they should (`lettered` in the same witness). The European program
    draws a vehicle with the same 648 instructions.
    """
    out = copy.copy(mesh)
    out.vertices = [(x, y, -z) for x, y, z in mesh.vertices]
    out.normals = [(x, y, -z) for x, y, z in mesh.normals]
    return out


class VehiclePiece(object):
    """One piece of a DS vehicle: `role` is `body`, `wheel`, `door`, `hood` or
    `trunk`, and `transform` puts its list, turned `forward`, where the game
    draws it."""

    __slots__ = ("name", "role", "transform")

    def __init__(self, name, role, transform):
        self.name, self.role, self.transform = name, role, transform


def vehicle_pieces(data):
    """`{display list offset: VehiclePiece}` of a vehicle's ``.eff`` payload,
    empty where the heads do not read as such.

    Sides are told by the place and not by the file's side bit (0x20), which
    a few files have the wrong way round.
    """
    header = model_header(data)
    if header is None or header.animated:
        return {}
    heads = []
    for at in (p - 4 for p in header.lists):
        if at + PIECE_HEAD > len(data):
            return {}
        x, y, z, _a, _b, _c, size, kind = struct.unpack_from("<8i", data, at)
        if (size <= 0 or size & 3 or at + PIECE_HEAD + size > len(data)
                or not 0 <= kind < 0x100):
            return {}
        heads.append((at + PIECE_HEAD, x / 4096.0, y / 4096.0, z / 4096.0, kind))
    unnamed = not any(kind & BODY for *_rest, kind in heads)
    out, used = {}, {}
    for at, x, y, z, kind in heads:
        side = "left " if x > 0 else "right " if x < 0 else ""
        if unnamed and len(heads) > 1:
            role, name = "body", "piece"
        elif unnamed or kind & BODY:
            role = name = "body"
        elif kind & WHEEL:
            role = "wheel"
            # A tanker's trailer has the steering bit on its wheels too.
            name = ("front " if kind & STEERED and z < 0 else "rear ") + side + role
        elif kind & DOOR:
            role = "door"
            name = side + role
        else:
            role = name = "hood" if kind & HOOD else "trunk"
        used[name] = used.get(name, 0) + 1
        if used[name] > 1:
            name = "%s %d" % (name, used[name])
        out[at] = VehiclePiece(name, role, IDENTITY[:9] + (x, y, -z))
    return out


def place_vehicle(scene, mesh, offset, pieces):
    """Put the list at `offset` in `scene` where `pieces` says. The one list
    that is no piece is the shadow (246 of 246 vehicles of each build).

    The game shows the front of each surface alone (POLYGON_ATTR is written
    with polygon mode 2 before every piece, 0x020325E8..0x02032828). A door is
    two skins in one plane, and both at once made a dark patch of it."""
    from .dslistgeometry import FRONT_FACES
    piece, mesh = pieces.get(offset), forward(mesh)
    mesh.draw_state = FRONT_FACES
    scene.place(scene.add_mesh(mesh), piece.transform if piece else IDENTITY,
                label=piece.name if piece else "shadow" if pieces else mesh.name,
                extras={"srcsdk.group": "vehicle"},
                mesh_extras={"srcsdk.object_role": piece.role} if piece else None)


def decode_payload(data, name="DS geometry"):
    """Find complete native FIFO lists; leave other Criterion bytes untouched.

    The search uses a real BEGIN parameter, complete command/parameter
    bounds, END, and a primitive-compatible vertex count. This is a
    structural search, not a raw frequency threshold.
    """
    data = bytes(data)
    scene = Scene(name=name)
    lists = []
    search = 0
    while True:
        hit = data.find(b"\x40", search)
        if hit < 0:
            break
        search = hit + 1
        start = hit & ~3
        first = data[start:start + 4]
        if len(first) != 4 or any(command not in PARAMS
                                  for command in first):
            continue
        result = _decode_at(data, start)
        if result is None:
            continue
        index = scene.add_mesh(result.mesh)
        scene.place(index, label="FIFO +%d" % start,
                    extras={"srcsdk.group": "unplaced DS geometry"})
        lists.append(result)
        # END and the next BEGIN can share a four-command word.
        search = max(start + 1, result.end - 4)
    return GeometryPayload(scene, lists, len(data))
