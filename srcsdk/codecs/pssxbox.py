"""srcsdk.codecs.pssxbox — the objects of an Xbox Burnout 2 static world.

An Xbox `.pss` is the same `PSSStaticWorld` image the PlayStation 2 writes, with
the same counts at the same offsets, and `codecs.pss` reads its header,
textures, and materials. Its render objects are Direct3D resources instead of
recorded DMA chains, so the records behind the sky, the backdrops, the water,
the chevrons, the instances, and the props have other sizes and other fields.
This module reads those.

The records
-----------
Measured on the 90 held Xbox `.pss` (three builds, 30 tracks each): 3,350 render
objects, every one decoded, and 12 chevron halves that the file marks absent::

    render object, 24 bytes      sky, opaque and transparent backdrops, water
      +0   u32  1                  the vertex buffer resource's reference count
      +4   u32  vertex data        an address inside this file
      +8   u32  0                  the resource's lock word
      +12  u32  index data         an address inside this file, u16 each
      +16  u32  index count        a triangle strip with repeated-index stitches
      +20  u32  material           an index into mpMaterials

    placed object, 120 bytes     instances, lit instances, props
      +0   the 24 bytes above
      +24  f32  radius   +28 fade start   +32 fade end      as on PlayStation 2
      +36  f32  [unmeasured]
      +40  the object's box in its own space (60 bytes, below)
      +100 f32  rotation speed   +104 u32 [unmeasured, 1..7 on props]
      +108 12 bytes, zero on props

    chevron, 56 bytes            two render objects, then RwBool[2] at +48

    box, 60 bytes                center 3f, three axes 3f each, half extents 3f

[observed] `+0 == 1`, `+8 == 0`, both addresses inside the file, and the material
below the table's length on 3,350 of 3,350. The radius, the fades, the rotation
speed, and the material equal the PlayStation 2 twin's, field for field, on APTL.
The strides are the executable's own: the retail draw loop steps the object
array by 0x78 (0x0009119E) and the box array by 0x3C (0x0009115E).

A vertex buffer's element follows from the array for a placed object and from
the material for the rest (`xboxmesh.resident_layout_for`). Under it the span to
the next buffer is exactly stride x (max index + 1), within the 16-byte padding,
on every object but the last buffer of a file, whose span runs on into what
follows it [observed].

The placements
--------------
`PSSInstanceInfo` is 12 bytes here where PlayStation 2 has 8 [observed]::

    +0  i32  count      +4  matrices      +8  boxes

`count + 1` matrices of 64 bytes (the last one zero), then `count` boxes packed
at 60 bytes, then the next record's matrices at a multiple of 64. The boxes
start exactly where the matrices end on 19,926 of 19,926 consecutive records of
the prop tables; the gap after them is 16 to 120 bytes. The retail loop reads the
same record: `count` at +0, the matrix run at +4 stepped by 0x40, the box run at +8
stepped by 0x3C, and the next record 0x0C further on (0x00091103..0x000911A8). Read as 8-byte pairs, as
until 2026-12-23, two thirds of the placements were lost: APTL gave 119 lit
instances and 92 instances where the file holds 527 and 355, the PlayStation 2's
own numbers.

Both arrays use the stock `RwMatrixTag` here: axes in slots 0, 1, 2 of each row.
An instance keeps its color in the three spare words after the flags, one byte
each: slot 7 red, slot 11 green, slot 15 blue. The draw packs exactly those
three into the diffuse register (0x000C3BBD..0x000C3BE1) and that color is the
only light the object gets, because its vertices carry none.

Read-only: nothing here writes. Stdlib-only.
"""
import struct

from . import pss
from ..model import xboxmesh

OBJECT_SIZE = 24
PLACED_SIZE = 120
CHEVRON_SIZE = 56
CHEVRON_EXISTS = 48
CHEVRON_OBJECTS = 2
INFO_SIZE = 12
BOX_SIZE = 60
MATRIX_SIZE = 64

#: Where the three basis rows and the position sit, as float indices, and where
#: an instance keeps its color.
AXES = ((0, 1, 2), (4, 5, 6), (8, 9, 10), (12, 13, 14))
COLOUR_SLOTS = (7, 11, 15)

#: `(kind, header offset, count name, record size)`, in the file's order.
ARRAYS = (
    ("instance", pss.OFF_INSTANCES, "instances", PLACED_SIZE),
    ("lit_instance", pss.OFF_LIT_INSTANCES, "lit_instances", PLACED_SIZE),
    ("prop", pss.OFF_PROP_OBJECTS, "prop_objects", PLACED_SIZE),
    ("sky", pss.OFF_SKY, None, OBJECT_SIZE),
    ("backdrop", pss.OFF_OPAQUE_BACKDROPS, "opaque_backdrops", OBJECT_SIZE),
    ("backdrop_alpha", pss.OFF_TRANS_BACKDROPS, "transparent_backdrops",
     OBJECT_SIZE),
    ("water", pss.OFF_WATER, "water", OBJECT_SIZE),
)


class XboxRenderObject(pss.RenderObject):
    """One resident object whose geometry is a vertex and an index buffer."""

    __slots__ = ("vertex_offset", "index_offset", "index_count", "vertices",
                 "layout", "bound_radius", "box")

    #: The record names its material once, by index. See `PssCodec.
    #: object_material`, whose PlayStation 2 record names it twice.
    names_material_by_pointer = False

    def __init__(self, kind, index, record_offset):
        pss.RenderObject.__init__(self, kind, index, record_offset)
        self.vertex_offset = self.index_offset = None
        self.index_count = self.vertices = 0
        self.layout = None
        self.bound_radius = 0.0
        self.box = None

    @property
    def decoded(self):
        return self.layout is not None

    @property
    def pipeline_name(self):
        # The word a PlayStation 2 record calls mePipelineID is a reference
        # count here, so the element is what can be said about how it draws.
        return self.layout or "no vertex element"

    @property
    def data_size(self):
        if not self.decoded:
            return 0
        return (self.vertices * xboxmesh.LAYOUTS[self.layout]["stride"]
                + 2 * self.index_count)

    def vertex_count(self):
        return self.vertices if self.decoded else 0

    def label(self):
        return "%s[%d] %s" % (self.kind, self.index, self.pipeline_name)

    def describe(self):
        return "%d vertices of %d bytes (%s) at +%d, %d indices at +%d" % (
            self.vertices, xboxmesh.LAYOUTS[self.layout]["stride"],
            self.layout, self.vertex_offset, self.index_count,
            self.index_offset)

    def native_mesh(self, blob, name, materials):
        return xboxmesh.build_layout_mesh(
            blob, self.vertex_offset, self.index_offset, self.index_count,
            self.layout, name=name, materials=materials)


def _box(blob, off):
    v = struct.unpack_from("<15f", blob, off)
    return {"center": v[0:3], "axes": (v[3:6], v[6:9], v[9:12]),
            "half_extents": v[12:15]}


def _read_object(w, kind, index, at, placed):
    """The record at `at`, or `(None, why)` when it is not this layout."""
    blob = w.blob
    refs, vertices, lock, indices, count, material = struct.unpack_from(
        "<6I", blob, at)
    obj = XboxRenderObject(kind, index, at)
    obj.pipeline, obj.nice_number = refs, material
    if placed:
        (obj.radius, obj.fade_start, obj.fade_end,
         obj.bound_radius) = struct.unpack_from("<4f", blob, at + 24)
        obj.box = _box(blob, at + 40)
        obj.rotation_speed, = struct.unpack_from("<f", blob, at + 100)
    obj.vertex_offset, obj.index_offset = (w.offset_of(vertices),
                                           w.offset_of(indices))
    if (refs != 1 or lock or obj.vertex_offset is None
            or obj.index_offset is None or not 0 <= material < len(w.materials)):
        return None, ("%s[%d] at +%d is not an Xbox render object: reference "
                      "count %d, lock %d, vertex data %#x, index data %#x, "
                      "material %d" % (kind, index, at, refs, lock, vertices,
                                       indices, material))
    obj.data_offset, obj.index_count = obj.vertex_offset, count
    used = xboxmesh.indices(blob, obj.index_offset, count)
    if not used or len(used) != count:
        obj.undecoded_reason = "the index list runs past the end of the file"
        return obj, ""
    obj.vertices = max(used) + 1
    layout = xboxmesh.resident_layout_for(kind,
                                          w.materials[material].properties)
    if layout is None:
        obj.undecoded_reason = (
            "material %d (mxProperties 0x%08X) selects no world pipeline"
            % (material, w.materials[material].properties))
        return obj, ""
    need = obj.vertices * xboxmesh.LAYOUTS[layout]["stride"]
    if obj.vertex_offset + need > len(blob):
        obj.undecoded_reason = ("%s needs %d bytes of vertices past the end "
                                "of the file" % (layout, need))
        return obj, ""
    obj.layout = layout
    return obj, ""


def read_objects(w):
    """Fill `w.objects`; return why the records are not this layout, or ""."""
    blob, found = w.blob, []

    def take(kind, index, at, placed, size):
        if at + size > len(blob):
            return "%s[%d] starts past the end of the file" % (kind, index)
        obj, why = _read_object(w, kind, index, at, placed)
        if obj is not None:
            found.append(obj)
        return why

    for kind, field, count_name, size in ARRAYS:
        start = w.offset_of(struct.unpack_from("<I", blob, field)[0])
        count = 1 if count_name is None else w.counts[count_name]
        if start is None or count <= 0:
            continue
        for i in range(count):
            why = take(kind, i, start + i * size, size == PLACED_SIZE, size)
            if why:
                return why
    start = w.offset_of(struct.unpack_from("<I", blob, pss.OFF_CHEVRONS)[0])
    for i in range(max(w.counts["chevrons"], 0) if start is not None else 0):
        at = start + i * CHEVRON_SIZE
        if at + CHEVRON_SIZE > len(blob):
            return "chevron %d starts past the end of the file" % i
        exists = struct.unpack_from("<2I", blob, at + CHEVRON_EXISTS)
        for j in range(CHEVRON_OBJECTS):
            if not exists[j]:
                continue
            why = take("chevron", i * CHEVRON_OBJECTS + j, at + j * OBJECT_SIZE,
                       False, OBJECT_SIZE)
            if why:
                return why
    w.objects.extend(found)
    return ""


def info(blob, at):
    """`(count, matrices, boxes)` of one 12-byte `PSSInstanceInfo`."""
    return struct.unpack_from("<i2I", blob, at)


def placement(blob, at, colours=False):
    """`(transform, color or None)` of the 64-byte matrix at `at`."""
    f = struct.unpack_from("<16f", blob, at)
    colour = None
    if colours:
        raw = struct.unpack_from("<16I", blob, at)
        colour = tuple(raw[i] & 0xFF for i in COLOUR_SLOTS)
    return tuple(f[i] for row in AXES for i in row), colour


def walk_prop_table(w, index, table, hulls, out, refuse):
    """One prop type's per-hull table, under the 12-byte record's tiling law.

    A record's boxes start where its `count + 1` matrices end, and the next
    record's matrices start after those boxes with less than one more record of
    padding. That holds on every prop table of the 90 held files. A table that
    breaks it is refused where it breaks, as `PssCodec._walk_prop_table` does
    for the 8-byte record.
    """
    blob = w.blob
    note = (lambda why: w.prop_refusals.append((index, why))) if refuse \
        else (lambda why: None)
    if hulls <= 0:
        return note("the world declares no hulls, so the per-hull prop table "
                    "has no stated length")
    earliest = latest = None
    for hull in range(hulls):
        at = table + hull * INFO_SIZE
        if at + INFO_SIZE > len(blob):
            return note("the per-hull table runs past the end of the file at "
                        "hull %d of %d" % (hull, hulls))
        count, matrices, boxes = info(blob, at)
        n = max(count, 0)
        if boxes != matrices + (n + 1) * MATRIX_SIZE or (
                earliest is not None and not earliest <= matrices <= latest):
            return note("hull %d of %d breaks the tiling law: %d placements, "
                        "matrices at %#x, boxes at %#x"
                        % (hull, hulls, count, matrices, boxes))
        earliest, latest = boxes + n * BOX_SIZE, boxes + (n + 1) * MATRIX_SIZE
        base = w.offset_of(matrices)
        if base is None or count <= 0:
            continue
        for k in range(count):
            p = base + k * MATRIX_SIZE
            if p + MATRIX_SIZE > len(blob):
                return note("hull %d placement %d runs past the end of the "
                            "file" % (hull, k))
            out[(index, hull, k)] = p


def unit_placements(blob, unit_offset, unit_size, table, slots, colours):
    """`(slot, copy, offset, transform, color)` for one streamed unit's table.

    `table` is unit-relative, as are the two addresses in each record.
    """
    if not table or table + slots * INFO_SIZE > unit_size:
        return
    for slot in range(slots):
        count, matrices, _boxes = info(blob,
                                       unit_offset + table + slot * INFO_SIZE)
        if (count <= 0 or not matrices
                or matrices + count * MATRIX_SIZE > unit_size):
            continue
        for k in range(count):
            at = unit_offset + matrices + k * MATRIX_SIZE
            transform, colour = placement(blob, at, colours)
            yield slot, k, at, transform, colour
