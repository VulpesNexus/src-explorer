"""srcsdk.model.gxworld — GameCube track geometry to a `mesh.Mesh`.

The third sibling of `ps2mesh` and `xboxmesh` for a *track*: one drawable
surface is a GX display list plus the separate attribute arrays it indexes.
`gcmesh` reads the same idea out of a Burnout 2 car, whose record is another
structure with other scales. The Burnout 1 world has its own header
(`codecs.b1gcworld`) and shares the list walker and the mesh builder here.

Burnout 2: where the geometry is
--------------------------------
`PSWStreamedUnit` holds **one more pointer on GameCube than on PS2**, at +196
[observed: 6,380 of 6,380 units in the 120 `.psw` and `.p2w` files of the two
retail builds]. It is why `PSWStreamPVS` and every field after it sit four
bytes later there (`codecs.psw.PVS_SHIFTS`). It addresses the unit's geometry
header; `mpObjects[80]` follows it at +200. The `.pss` keeps the same header
inside each resident render object instead (`codecs.gcstatic`).

The **geometry header**, 64 bytes, big-endian [observed]::

    +0   float[3] center            added to every position; zero in a `.pss`
    +12  u32      not a field       uninitialized, 100+ different values
    +16  {u32 pointer, u32 count}   positions
    +24  {u32 pointer, u32 count}   normals      null where nothing is lit
    +32  {u32 pointer, u32 count}   colors       null on an instanced object
    +40  {u32 pointer, u32 count}   texture coordinates
    +48  u32      pointer           draw records
    +52  u32      count             == `mnNumMeshes` on 6,380 of 6,380 units
    +56  u8[4]    formats           position, normal, color, UV
    +60  u8[4]    position shift, UV shift, index sizes, 1 in a unit and 0
                  elsewhere

The **draw record**, 32 bytes [observed on 170,584 of 170,584 world records]::

    +0   u32      material          index into the sibling `.pss`'s materials
    +4   u32      display list size, padded to 32 bytes with GX_NOP
    +8   u32      display list pointer
    +12  u32      vertices the list submits
    +16  u32      pointer to the geometry header above
    +20  u32[3]   not fields        uninitialized

`mpObjects[i]` is mesh `i`'s **bounding box**, not a render object: four base
corners whose first three `w` words are the vector the base is swept along,
and whose fourth `w` is zero.

Formats
-------
The format byte is the GX component type plus one on the three codes a file
uses for vectors: 4 is `GX_S16` and 5 is `GX_F32` for a position, 2 is `GX_S8`
for a normal, 4 is `GX_S16` for a UV; 0x0B is the 32-bit color [inferred: the
code itself is not traced through the executable; the readings below are]. Two
combinations exist: ``04 02 0B 04 06 08 00 01`` on every unit and
``05 02 0B 04 00 08 00 00`` on every resident object.

The scales are settled by the PS2 file of the same track, mesh for mesh and
material for material [decoded]: position extents divide by 64.0 around the
center, UV extents by 256.0, both to the quantum. A normal is `s8 / 64`, which
is what GX itself fixes for that type. A color is stored **alpha, red, green,
blue** and holds PS2's own prelit values, whose unity is 128: APTL unit 0
gives (74, 71, 66) for PS2's (74, 71, 66).

A traffic vehicle (`codecs.gctraffic`) is the same header with ``04 02 00 04
09 0A``: positions in 1/512, UVs in 1/1024, no color. It is the one that uses
the index sizes: a set bit is `GX_INDEX8` for position (1), normal (2), or UV
(16), and the bit of an absent attribute is set too.

Which attributes a vertex carries
---------------------------------
Every attribute is an index, in GX order, `GX_INDEX16` on a track. Which ones are
present is **not** in the record. It follows the material's pipeline: a line
list carries position and color, a specular, water, or reflective material
adds the normal, everything else is position, color, UV [observed on 170,584
of 170,584 records against `mxProperties`]. The file alone settles it too:
only one combination walks the list to its padding, submits the declared
number of vertices, and keeps every index inside its array. On 1,568 short
lists two combinations fit and the narrower one is right on all 1,568, so
`solve_slots` takes the narrowest and needs no second file.

The opcodes are 0x98 (`GX_TRIANGLESTRIP`, VAT 0) on 2,816,220 primitives and
0xA8 (`GX_LINES`) on 2,344 [observed]. Strips alternate winding.

Read-only, stdlib-only.
"""
import struct

from . import mesh as mesh_mod

HEADER_SIZE = 64
RECORD_SIZE = 32
BOX_SIZE = 64

#: Array slots, in GX submission order.
POSITION, NORMAL, COLOR, UV = range(4)

GX_NOP = 0x00
GX_TRIANGLESTRIP = 0x98
GX_LINES = 0xA8

#: The two format words the corpus holds; see the module docstring.
FORMAT_WORLD = bytes((4, 2, 0x0B, 4, 6, 8, 0, 1))
FORMAT_RESIDENT = bytes((5, 2, 0x0B, 4, 0, 8, 0, 0))
#: Its seventh byte varies: the index sizes.
FORMAT_VEHICLE = bytes((4, 2, 0, 4, 9, 10))
INDEX8_BITS = {POSITION: 0x01, NORMAL: 0x02, COLOR: 0x04, UV: 0x10}

#: Prelit unity: the values are PS2's, where 0x80 is full brightness.
COLOR_UNITY = 128.0
NORMAL_SCALE = 64.0

#: Attribute combinations a list may use, narrowest first.
SLOTS_LINE = (POSITION, COLOR)
SLOTS_PRELIT = (POSITION, COLOR, UV)
SLOTS_LIT = (POSITION, NORMAL, COLOR, UV)
SLOTS_INSTANCED = (POSITION, UV)
SLOTS_INSTANCED_LIT = (POSITION, NORMAL, UV)
CANDIDATES = (SLOTS_LINE, SLOTS_INSTANCED, SLOTS_PRELIT, SLOTS_INSTANCED_LIT,
              SLOTS_LIT)

#: No unit and no resident object comes near these; they reject a misread word
#: before it becomes an allocation.
MAX_RECORDS = 1024
MAX_ELEMENTS = 1 << 16


class GxWorldError(ValueError):
    """The bytes are not this layout; the message says which field said so."""


class Draw(object):
    """One draw record: a material and the display list drawn with it."""

    __slots__ = ("index", "record_offset", "material", "list_offset",
                 "list_size", "vertices", "box_offset")

    def __init__(self, index, record_offset, material, list_offset, list_size,
                 vertices):
        self.index = index
        self.record_offset = record_offset
        self.material = material
        self.list_offset = list_offset
        self.list_size = list_size
        self.vertices = vertices
        #: The mesh's 64-byte bounding box, where the owner states one.
        self.box_offset = None


class Geometry(object):
    """One geometry header with its draw records; arrays decode on demand."""

    __slots__ = ("offset", "center", "arrays", "records_offset", "draws",
                 "formats", "position_shift", "uv_shift", "_values")

    def __init__(self, offset, center, arrays, records_offset, draws, formats):
        self.offset = offset
        self.center = center
        #: `[(file offset or None, count)]`, by slot.
        self.arrays = arrays
        self.records_offset = records_offset
        self.draws = draws
        self.formats = formats
        self.position_shift = formats[4]
        self.uv_shift = formats[5]
        self._values = {}

    def codes(self, slots):
        """The struct codes of one vertex's indices, for these attributes."""
        return "".join("B" if self.formats[6] & INDEX8_BITS[s] else "H"
                       for s in slots)

    def stride(self, slot):
        """Bytes per element of one array, as its format byte states."""
        if slot == POSITION:
            return 12 if self.formats[0] == 5 else 6
        return {NORMAL: 3, COLOR: 4, UV: 4}[slot]

    def spans(self):
        """`[(file offset, bytes, name)]` of every array and list, for a ledger."""
        out = [(self.offset, HEADER_SIZE, "geometry header"),
               (self.records_offset, RECORD_SIZE * len(self.draws),
                "draw records")]
        for slot, name in ((POSITION, "positions"), (NORMAL, "normals"),
                           (COLOR, "colors"), (UV, "texture coordinates")):
            offset, count = self.arrays[slot]
            if offset is not None and count:
                out.append((offset, count * self.stride(slot), name))
        out.extend((d.list_offset, d.list_size, "display list %d" % d.index)
                   for d in self.draws)
        return out

    def values(self, blob, slot):
        """One decoded array, cached: every list of a unit indexes the same one."""
        got = self._values.get(slot)
        if got is not None:
            return got
        offset, count = self.arrays[slot]
        if offset is None:
            got = []
        elif slot == POSITION:
            code = "f" if self.formats[0] == 5 else "h"
            flat = struct.unpack_from(">%d%s" % (3 * count, code), blob, offset)
            cx, cy, cz = self.center
            scale = 1.0 / (1 << self.position_shift)
            got = [(cx + flat[i] * scale, cy + flat[i + 1] * scale,
                    cz + flat[i + 2] * scale) for i in range(0, 3 * count, 3)]
        elif slot == NORMAL:
            flat = struct.unpack_from(">%db" % (3 * count), blob, offset)
            got = [(flat[i] / NORMAL_SCALE, flat[i + 1] / NORMAL_SCALE,
                    flat[i + 2] / NORMAL_SCALE) for i in range(0, 3 * count, 3)]
        elif slot == COLOR:
            raw = blob[offset:offset + 4 * count]
            got = [(raw[i + 1], raw[i + 2], raw[i + 3], raw[i])
                   for i in range(0, 4 * count, 4)]
        else:
            flat = struct.unpack_from(">%dh" % (2 * count), blob, offset)
            scale = 1.0 / (1 << self.uv_shift)
            got = [(flat[i] * scale, flat[i + 1] * scale)
                   for i in range(0, 2 * count, 2)]
        self._values[slot] = got
        return got

    def box(self, blob, draw):
        """The mesh's box for `outside_box`, or None where none is stated."""
        return (bounding_box(blob, draw.box_offset)
                if draw.box_offset is not None else None)

    def release(self):
        """Drop the decoded arrays; the offsets stay."""
        self._values = {}


def read_geometry(blob, at, rel, low, high):
    """The header at file offset `at`, every pointer checked against its owner.

    `rel` turns a stored pointer into a file offset or None; `[low, high)` is
    the unit or the image the pointers must stay inside. Raises `GxWorldError`
    with the field that failed, so a caller can publish the reason.
    """
    if at is None or at < low or at + HEADER_SIZE > high:
        raise GxWorldError("the geometry header is outside its owner")
    head = struct.unpack_from(">3f11I", blob, at)
    formats = bytes(blob[at + 56:at + 64])
    if formats not in (FORMAT_WORLD, FORMAT_RESIDENT) \
            and (formats[:6] != FORMAT_VEHICLE or formats[7]):
        raise GxWorldError("vertex formats %s are not a measured combination"
                           % formats.hex())
    center = head[:3]
    if any(c != c or abs(c) > 1e6 for c in center):
        raise GxWorldError("the geometry center is not a coordinate")

    def place(pointer, size, what):
        offset = rel(pointer)
        if offset is None or offset < low or offset + size > high:
            raise GxWorldError("%s at 0x%X (%d bytes) lie outside their owner"
                               % (what, pointer, size))
        return offset

    geometry = Geometry(at, center, [], 0, [], formats)
    for slot in (POSITION, NORMAL, COLOR, UV):
        pointer, count = head[4 + 2 * slot], head[5 + 2 * slot]
        if count > MAX_ELEMENTS:
            raise GxWorldError("array %d declares %d elements, more than a u16 "
                               "index can name" % (slot, count))
        geometry.arrays.append(
            (place(pointer, count * geometry.stride(slot), "array %d" % slot)
             if pointer and count else None, count if pointer else 0))
    pointer, count = head[12], head[13]
    if not 0 < count <= MAX_RECORDS:
        raise GxWorldError("%d draw records" % count)
    geometry.records_offset = place(pointer, count * RECORD_SIZE, "draw records")
    for i in range(count):
        record = geometry.records_offset + i * RECORD_SIZE
        material, size, pointer, vertices, owner = struct.unpack_from(
            ">5I", blob, record)
        if rel(owner) != at:
            raise GxWorldError("draw record %d names another geometry header" % i)
        geometry.draws.append(Draw(
            i, record, material, place(pointer, size, "display list %d" % i),
            size, vertices))
    return geometry


def walk(blob, offset, size, width):
    """`[(opcode, vertices, file offset)]` of a list, or None if it is not one.

    `width` is the bytes one vertex takes. A list ends in GX_NOP padding, so
    anything after the first NOP that is not a NOP rejects the width.
    """
    out = []
    at, end = offset, offset + size
    while at < end:
        opcode = blob[at]
        if opcode == GX_NOP:
            return None if any(blob[at:end]) else out
        if opcode not in (GX_TRIANGLESTRIP, GX_LINES) or at + 3 > end:
            return None
        count = (blob[at + 1] << 8) | blob[at + 2]
        after = at + 3 + count * width
        if after > end:
            return None
        out.append((opcode, count, at + 3))
        at = after
    return out


def solve_slots(blob, geometry, draw):
    """`(slots, primitives)` for one list, from the file alone, or `(None, [])`.

    The narrowest combination that walks the list exactly, submits the declared
    vertex count, and keeps every index inside its array. A combination naming
    an array the header leaves null is never tried.
    """
    lines = draw.list_size and blob[draw.list_offset] == GX_LINES
    for slots in CANDIDATES:
        if (slots is SLOTS_LINE) != bool(lines):
            continue
        if any(geometry.arrays[s][0] is None for s in slots):
            continue
        # An instanced object has no color array at all; a list that would skip
        # colors its header does supply is the wrong reading, not a choice.
        if COLOR not in slots and geometry.arrays[COLOR][0] is not None:
            continue
        codes, width = geometry.codes(slots), len(slots)
        found = walk(blob, draw.list_offset, draw.list_size,
                     struct.calcsize(">" + codes))
        if not found or sum(n for _op, n, _at in found) != draw.vertices:
            continue
        limits = [geometry.arrays[s][1] for s in slots]
        for _opcode, count, at in found:
            flat = struct.unpack_from(
                ">%dH" % (count * width) if codes == "H" * width
                else ">" + codes * count, blob, at)
            if any(count and max(flat[k::width]) >= limits[k]
                   for k in range(width)):
                break
        else:
            return slots, found
    return None, []


def _indexed(blob, primitives, codes):
    """`(keys, faces, segments)` over the distinct index tuples of a list.

    A GX vertex is several independent indices, so "the same vertex" is the
    same tuple. A strip face whose corners repeat a position is a stitch and is
    dropped; it still turns the winding, exactly as the hardware does.
    """
    seen, faces, segments = {}, [], []
    row = struct.Struct(">" + codes)
    for opcode, count, at in primitives:
        rows = list(row.iter_unpack(blob[at:at + count * row.size]))
        ids = [seen.setdefault(key, len(seen)) for key in rows]
        if opcode == GX_LINES:
            segments.extend((ids[i], ids[i + 1]) for i in range(0, count - 1, 2)
                            if ids[i] != ids[i + 1])
            continue
        points = [key[0] for key in rows]
        for i in range(2, count):
            a, b, c = points[i - 2], points[i - 1], points[i]
            if a == b or b == c or a == c:
                continue
            if i & 1:
                faces.append((ids[i - 2], ids[i], ids[i - 1]))
            else:
                faces.append((ids[i - 2], ids[i - 1], ids[i]))
    return list(seen), faces, segments


def assemble(blob, primitives, slots, arrays, name="mesh", materials=(),
             code="H"):
    """A `Mesh` from walked primitives and decoded arrays (`{slot: values}`).

    `code` is the index type: "H" for `GX_INDEX16`, "B" for `GX_INDEX8`, or
    one letter for each slot where they differ.
    """
    keys, faces, segments = _indexed(
        blob, primitives, code * len(slots) if len(code) == 1 else code)
    column = dict((slot, k) for k, slot in enumerate(slots))

    def pick(slot):
        if slot not in column:
            return []
        k, values = column[slot], arrays[slot]
        return [values[key[k]] for key in keys]

    material = 0 if materials else None
    uvs = pick(UV)
    colors = pick(COLOR)
    return mesh_mod.Mesh(
        name=name, vertices=pick(POSITION),
        triangles=[mesh_mod.Triangle(a, b, c, material) for a, b, c in faces],
        segments=segments, normals=pick(NORMAL), uvs=[uvs] if uvs else [],
        colors=colors, color_unity=COLOR_UNITY if colors else None,
        materials=list(materials))


#: What full brightness is for a line list. Its own TEV stage (GB4E, 0x800FB9C4)
#: multiplies the vertex color by two and by 48 of 255, so a wire stored as 202
#: shows as 76. In one mode of the view, not identified, it is 16 of 255. Line
#: lists and the wire property 0x8000 are the same draws on all 170,584 records.
WIRE_UNITY = 255 * 255 / (2 * 48.0)


def build_mesh(blob, geometry, draw, name="mesh", materials=()):
    """One draw record → a `Mesh`; raises `GxWorldError` when no layout fits."""
    slots, primitives = solve_slots(blob, geometry, draw)
    if slots is None:
        raise GxWorldError("no attribute combination walks display list %d to "
                           "its declared %d vertices" % (draw.index,
                                                         draw.vertices))
    mesh = assemble(blob, primitives, slots,
                    dict((s, geometry.values(blob, s)) for s in slots),
                    name, materials, code=geometry.codes(slots))
    if mesh.colors and mesh.segments and not mesh.triangles:
        mesh.color_unity = WIRE_UNITY
    return mesh


def bounding_box(blob, at):
    """`(corners, sweep)` of the 64-byte box `mpObjects[i]` addresses."""
    f = struct.unpack_from(">16f", blob, at)
    return ([f[0:3], f[4:7], f[8:11], f[12:15]], (f[3], f[7], f[11]))


def outside_box(box, points):
    """The largest distance any point lies outside `box`, 0.0 when all fit.

    Measured along the box's own three axes, which are perpendicular. An axis
    shorter than a centimeter has no direction worth reading (a wall's box is
    0.0001 thick), so a flat box bounds its other two.
    """
    corners, sweep = box
    origin = corners[0]
    axes = [tuple(corners[1][k] - origin[k] for k in range(3)),
            tuple(corners[3][k] - origin[k] for k in range(3)), sweep]
    worst = 0.0
    for axis in axes:
        length = sum(c * c for c in axis) ** 0.5
        if length < 0.01:
            continue
        x, y, z = (c / length for c in axis)
        start = origin[0] * x + origin[1] * y + origin[2] * z
        along = [p[0] * x + p[1] * y + p[2] * z for p in points]
        worst = max(worst, start - min(along), max(along) - start - length)
    return worst
