"""srcsdk.codecs.b1gcworld — Burnout 1's GameCube world (`.psw`, `.p1w`).

The same world as on PS2: a file streamed forward into a ring, holding units,
the textures they draw with, and the shared street furniture they place. This
module gives it to `codecs.psw` as the `StreamedWorld` every consumer already
reads. `model.gcworldmodel` is the older geometry-only reader, still used here
to walk and check the chunk chain.

Counts are over the 34 distinct files among the 97 `.psw` and `.p1w` of the
three builds (7,786 unit loads), unless a line says otherwise.

The chain
---------
A 2,048-byte header, then chunks. The 16 bytes before each chunk are its tag:
destination address, size, kind, and zero [observed: 21,979 chunks]. Kind 3
holds the shared objects and comes once, kind 2 is one texture, kind 4 one
unit. The header states the number of shared objects at +8 and their addresses
from +12; every one lies in the kind 3 chunk (198 of 198).

**A place is streamed several times.** `StreamedWorld.places()` keeps one, as
on PS2: drawing every load is what gave 717,117 triangles for a track of about
103,000.

The unit
--------
`SRCWorldUnitTag` with two members gone: `numMeshes` at +52 and the 96-entry
`pMeshes` at +320. Everything after each of them moves up, by 4 bytes and then
by 388, and nothing else changes [observed: `dataSize` equals the chunk size
on 7,786 of 7,786; the hulls are PS2's, corner for corner, on the tracks
compared]. `pAtomic`, at +56, addresses the native geometry.

The **PVS** keeps its rows and its texture list but counts its slots in five
bytes, not three. The renderer states what they are: in the retail NTSC-U
executable the world draw at 0x8005BD84 walks the slots in the order below and
sets `GXSetAlphaCompare` before each group through 0x800C29FC [observed in the
instructions; the GX names are inferred from the argument patterns]::

    +1  opaque     alpha compare always                 -> OPAQUE
    +4  masked     alpha GREATER 150, twice             -> MASK, 151/255
    +5  shadows    always, depth writes off             -> BLEND
    +2  glass      alpha GREATER 20                     -> BLEND
    +3  zero

The rasters agree: the opaque slots hold 99.9% rasters without an alpha texel,
the last two groups almost none. A unit's own row is the last one, and the
texture its slot names is the texture the mesh's record names on every
textured record.

The native geometry
-------------------
::

    +0    RwMatrix            the unit's origin; its rotation is always the
                              identity. The four padding words are not data
    +64   u32  records        +68 u32 elements in every array
    +72   u16  GX index type  2 = 8-bit, 3 = 16-bit
    +76   u8[4] strides       position, normal, color, UV; 0 = absent
    +80   u32[4] pointers     in the same order
    +96   records

A record is 80 bytes: `RwTexture *`, display list size, display list pointer,
vertices submitted, then a 64-byte box the PS2 file does not have, as an
`RwMatrix`: three edge vectors and a corner, about the unit's origin. **One file
is older**: the prototype's *eu4.p1w* writes 16-byte records with no box and
an uninitialized fourth word. The stride is solved per geometry, by which of
the two makes every record name a display list inside its owner.

====================  =========  ==============================  =========
attribute             unit       shared object                   stride
====================  =========  ==============================  =========
position              s16 / 64   s16 / 256                       6
normal                none       s16 / 16384, one file only      6
color                 RGB8       RGB565, one file only           3 or 2
UV                    s16 / 1024 s16 / 1024                      4
====================  =========  ==============================  =========

The scales are settled against PS2 [decoded]: a unit's positions land on the
PS2 vertices, and a shared object's extents are PS2's bounding sphere's only at
1/256. Colors are PS2's own values, with 128 as full brightness.

**A record whose texture is null is never drawn**: no slot of the unit's own
row names it, and the draw routine at 0x800C2AE0 skips it. Those records are
left out of the scene.

Shared objects and textures
---------------------------
At the unit's +2516, one `{count, begin, end}` per shared object; the run is
`RwMatrix` records, and `end - begin` is 64 times the count on 54,804 of
54,804. An array of colors follows the run, one per copy (`codecs.b1shared`,
which reads both for PS2 too). A copy is drawn where the texture's alpha is
above 127, less at a distance, because the alpha test follows the fade: 200 m
for the textures of a short list and 400 m for the rest, over the last 50 m
[decoded: 0x8005C21C to 0x8005C3E8, 0x800C0BB0].

A texture chunk holds an `RwTexture` at +24, 124 bytes, with its raster right
behind it. The arena is a ring, so an address means what was last written
there before the unit: every textured record resolves that way.

Read-only: nothing here writes a GameCube world.
"""
import bisect
import collections
import struct

from . import psw as psw_mod
from ..core import preview
from ..model import gcworldmodel, gxworld
from ..model import pixels as px

#: What the authoring side is told; reading and exporting are not refused.
READ_ONLY = ("Burnout 1 GameCube worlds are read-only: the SDK reads and "
             "exports them and has no writer for their geometry, their "
             "textures, or their streaming chain.")

LAYOUT = psw_mod.UnitLayout(
    "SRCWorldUnitTag, GameCube", track_hull=124, collision=0,
    collision_tree=48, loaded_state=60, hull_id=56, num_meshes=None,
    data_size=52, objects=None, pvs=316, instanced=2516, lit_instanced=2520,
    num_coronas=2704, coronas=2696, header_size=2708, bbox=188,
    generation=psw_mod.BURNOUT1_GEN)

#: The alpha test of a shared object that stands near.
SHARED_ALPHA = ("MASK", 128 / 255.0)

NATIVE_HEADER = 96
RECORD_SIZES = (80, 16)
TEXTURE_AT = 24
TEXTURE_SIZE = 124
RASTER_SIZE = 88                # `RwRaster` and its GameCube extension
HEADER_POINTERS_END = 76        # the count and 16 shared-object slots
MAX_RECORDS = 256

#: PVS slot groups in draw order: `(count byte, name, alpha mode, cutoff)`.
DRAW_GROUPS = ((1, "opaque", "OPAQUE", None),
               (4, "masked", "MASK", 151 / 255.0),
               (5, "shadow", "BLEND", None),
               (2, "glass", "BLEND", None))
_RANK = {"OPAQUE": 0, "MASK": 1, "BLEND": 2}

UNIT_SHIFT, OBJECT_SHIFT, UV_SHIFT = 6, 8, 10


class Record(object):
    """One native draw record."""

    __slots__ = ("index", "record_offset", "texture", "list_offset",
                 "list_size", "vertices", "box_offset", "material")

    def __init__(self, index, record_offset, texture, list_offset, list_size,
                 vertices, box_offset):
        self.index = index
        self.record_offset = record_offset
        self.texture = texture
        self.list_offset = list_offset
        self.list_size = list_size
        #: None in the older record, which does not state it.
        self.vertices = vertices
        self.box_offset = box_offset
        #: No index into a table exists: the record names its texture.
        self.material = None


class Native(object):
    """One native geometry: arrays shared by its draw records."""

    #: `index_format` is the `struct` letter of one index, `"B"` or `"H"`.
    __slots__ = ("offset", "origin", "count", "index_format", "strides",
                 "arrays", "draws", "record_size", "shift", "_values")

    def spans(self):
        """`[(file offset, bytes, name)]`, for the ledger."""
        out = [(self.offset, NATIVE_HEADER, "native geometry header"),
               (self.offset + NATIVE_HEADER,
                self.record_size * len(self.draws), "draw records")]
        for slot, name in ((0, "positions"), (1, "normals"), (2, "colors"),
                           (3, "texture coordinates")):
            if self.strides[slot]:
                out.append((self.arrays[slot], self.count * self.strides[slot],
                            name))
        out.extend((d.list_offset, d.list_size, "display list %d" % d.index)
                   for d in self.draws)
        return out

    def slots(self):
        return tuple(s for s in range(4) if self.strides[s])

    def values(self, blob, slot):
        got = self._values.get(slot)
        if got is not None:
            return got
        at, n = self.arrays[slot], self.count
        if slot == gxworld.POSITION:
            flat = struct.unpack_from(">%dh" % (3 * n), blob, at)
            scale = 1.0 / (1 << self.shift)
            ox, oy, oz = self.origin
            got = [(ox + flat[i] * scale, oy + flat[i + 1] * scale,
                    oz + flat[i + 2] * scale) for i in range(0, 3 * n, 3)]
        elif slot == gxworld.NORMAL:
            flat = struct.unpack_from(">%dh" % (3 * n), blob, at)
            got = [(flat[i] / 16384.0, flat[i + 1] / 16384.0,
                    flat[i + 2] / 16384.0) for i in range(0, 3 * n, 3)]
        elif slot == gxworld.COLOR and self.strides[slot] == 3:
            raw = blob[at:at + 3 * n]
            got = [(raw[i], raw[i + 1], raw[i + 2], 255)
                   for i in range(0, 3 * n, 3)]
        elif slot == gxworld.COLOR:
            got = [((v >> 11) * 255 // 31, (v >> 5 & 63) * 255 // 63,
                    (v & 31) * 255 // 31, 255)
                   for v in struct.unpack_from(">%dH" % n, blob, at)]
        else:
            flat = struct.unpack_from(">%dh" % (2 * n), blob, at)
            scale = 1.0 / (1 << UV_SHIFT)
            got = [(flat[i] * scale, flat[i + 1] * scale)
                   for i in range(0, 2 * n, 2)]
        self._values[slot] = got
        return got

    def box(self, blob, draw):
        """The record's box: a corner and three edges, about the origin."""
        if draw.box_offset is None:
            return None
        f = struct.unpack_from(">16f", blob, draw.box_offset)
        right, up, at = f[0:3], f[4:7], f[8:11]
        corner = tuple(f[12 + k] + self.origin[k] for k in range(3))

        def plus(p, v):
            return tuple(a + b for a, b in zip(p, v))

        return ([corner, plus(corner, right), plus(plus(corner, right), at),
                 plus(corner, at)], up)

    def release(self):
        self._values = {}

    def primitives(self, blob, draw):
        """The walked list, or `GxWorldError` when it is not one."""
        slots = self.slots()
        width = len(slots) * (2 if self.index_format == "H" else 1)
        found = gxworld.walk(blob, draw.list_offset, draw.list_size, width)
        if not found:
            raise gxworld.GxWorldError("display list %d does not walk at %d "
                                       "bytes a vertex" % (draw.index, width))
        total = sum(n for _op, n, _at in found)
        if draw.vertices is not None and total != draw.vertices:
            raise gxworld.GxWorldError(
                "display list %d submits %d vertices and its record declares %d"
                % (draw.index, total, draw.vertices))
        for _op, n, at in found:
            if n and max(struct.unpack_from(
                    ">%d%s" % (n * len(slots), self.index_format),
                    blob, at)) >= self.count:
                raise gxworld.GxWorldError("display list %d indexes past its "
                                           "arrays" % draw.index)
        return found

    def mesh(self, blob, draw, name, materials=()):
        slots = self.slots()
        return gxworld.assemble(
            blob, self.primitives(blob, draw), slots,
            dict((s, self.values(blob, s)) for s in slots), name, materials,
            code=self.index_format)


def read_native(blob, at, rel, low, high, shift):
    """The native geometry at file offset `at`, inside `[low, high)`."""
    if at is None or at < low or at + NATIVE_HEADER > high:
        raise gxworld.GxWorldError("the native header is outside its chunk")
    matrix = struct.unpack_from(">16f", blob, at)
    if matrix[0:3] + matrix[4:7] + matrix[8:11] != (1, 0, 0, 0, 1, 0, 0, 0, 1):
        raise gxworld.GxWorldError("the native matrix is not a translation")
    if any(c != c or abs(c) > 1e6 for c in matrix[12:15]):
        raise gxworld.GxWorldError("the unit's origin is not a coordinate")
    records, count = struct.unpack_from(">2I", blob, at + 64)
    index_type, = struct.unpack_from(">H", blob, at + 72)
    got = Native()
    got.offset, got.origin, got.count, got.shift = (at, matrix[12:15], count,
                                                    shift)
    got.strides = tuple(blob[at + 76:at + 80])
    got._values = {}
    if not 0 < records <= MAX_RECORDS or not 0 < count <= 1 << 16:
        raise gxworld.GxWorldError("%d records over %d elements"
                                   % (records, count))
    if index_type not in (2, 3) or got.strides[0] != 6 or got.strides[3] != 4 \
            or got.strides[1] not in (0, 6) or got.strides[2] not in (0, 2, 3):
        raise gxworld.GxWorldError("index type %d with strides %r is not a "
                                   "measured layout" % (index_type, got.strides))
    got.index_format = "B" if index_type == 2 else "H"
    got.arrays = []
    for slot, pointer in enumerate(struct.unpack_from(">4I", blob, at + 80)):
        offset, need = rel(pointer), got.strides[slot] * count
        if need and not (offset is not None and low <= offset
                         and offset + need <= high):
            raise gxworld.GxWorldError("array %d lies outside its chunk" % slot)
        got.arrays.append(offset if need else None)
    for size in RECORD_SIZES:
        got.draws = _records(blob, at + NATIVE_HEADER, records, size, rel, low,
                             high)
        if got.draws is not None:
            got.record_size = size
            return got
    raise gxworld.GxWorldError("no record size makes every record name a "
                               "display list in this chunk")


def _records(blob, at, count, size, rel, low, high):
    if at + count * size > high:
        return None
    out = []
    for i in range(count):
        record = at + i * size
        texture, length, pointer, vertices = struct.unpack_from(">4I", blob,
                                                                record)
        offset = rel(pointer)
        if not length or length % 32 or offset is None or offset < low \
                or offset + length > high or blob[offset] != 0x98:
            return None
        whole = size == RECORD_SIZES[0]
        # The older record leaves the count unwritten. One record alone gives
        # no stride to test, so the count has to hold its list's first strip.
        if whole and not (blob[offset + 1] << 8 | blob[offset + 2]) \
                <= vertices <= 0xFFFF:
            return None
        out.append(Record(i, record, texture, offset, length,
                          vertices if whole else None,
                          record + 16 if whole else None))
    return out


class GcStreamedWorld(psw_mod.StreamedWorld):
    """`StreamedWorld` with this platform's textures, objects, and draw state."""

    read_only_reason = READ_ONLY

    def __init__(self, blob, chunks, two_player=False):
        super().__init__(blob, ">", platform="gc", two_player=two_player,
                         layout=LAYOUT, record=psw_mod.RecordLayout(
                             RECORD_SIZES[0], psw_mod.BOUND_BOX))
        self.pvs_offset = LAYOUT.pvs
        self.chunks = [_Chunk(i, c.offset, c.destination, c.size, c.kind)
                       for i, c in enumerate(chunks)]
        self._chunk_starts = [c.offset for c in self.chunks]
        self._writes = collections.defaultdict(list)
        for c in self.chunks:
            if c.kind == 2:
                self._writes[c.location].append(c.index)
        #: `{texture name: (alpha mode, cutoff)}` the PVS slot groups state.
        self.material_alpha = {}

    def other_spans(self):
        """`[(offset, bytes, name)]` outside the units: tags, textures, objects."""
        out = [(0, HEADER_POINTERS_END, "header")]
        out.extend((c.offset - 16, 16, "chunk[%d]/tag" % c.index)
                   for c in self.chunks)
        out.extend((c.offset, TEXTURE_AT + TEXTURE_SIZE + RASTER_SIZE,
                    "chunk[%d]/texture" % c.index)
                   for c in self.chunks if c.kind == 2)
        for i, found in enumerate(shared_objects(self)):
            for offset, size, what in found[0].spans() if found else ():
                out.append((offset, size, "shared[%d]/%s" % (i, what)))
        return out

    def texture_at(self, pointer, before):
        """`(name, RwTexture file offset, chunk)` live at `pointer`, or None."""
        writes = self._writes.get(pointer - TEXTURE_AT)
        k = bisect.bisect_left(writes, before) if writes else 0
        if not k:
            return None
        chunk = self.chunks[writes[k - 1]]
        at = chunk.offset + TEXTURE_AT
        raster, = struct.unpack_from(">I", self.blob, at)
        if raster != pointer + TEXTURE_SIZE:
            return None
        name = self.blob[at + 16:at + 48].split(b"\0")[0]
        if not name or any(c < 32 or c > 126 for c in name):
            return None
        return name.decode("ascii"), at, chunk

    def hold_texture(self, pointer, before):
        """The name live at `pointer`, with its raster kept under that name."""
        found = self.texture_at(pointer, before) if pointer else None
        if found is None:
            return ""
        name, at, chunk = found
        if name not in self.world_textures:
            track = _raster(self.blob, at + TEXTURE_SIZE, chunk, name)
            if track is not None:
                self.world_textures[name] = track
        return name


_Chunk = collections.namedtuple("_Chunk", "index offset location size kind")


def _raster(blob, at, chunk, name):
    """The `RwRaster` behind a world texture, decoded when it is looked at.

    One track holds a hundred of them and a structure view needs none.
    """
    width, height = struct.unpack_from(">2i", blob, at + 12)
    code, tlut = struct.unpack_from(">2I", blob, at + 64)
    pixels, palette = struct.unpack_from(">2I", blob, at + 80)
    offset = pixels - chunk.location + chunk.offset
    clut = palette - chunk.location + chunk.offset if palette else None
    if code not in px.GX_KIND or not (0 < width <= 1024 and 0 < height <= 1024) \
            or offset < chunk.offset \
            or offset + px.gx_payload_size(width, height, px.GX_KIND[code]) \
            > chunk.offset + chunk.size:
        return None
    return preview.ImageTrack(
        label=name, width=width, height=height,
        rgba=lambda: px.gx_rgba(blob, offset, width, height, code,
                                palette_offset=clut, palette_format=tlut),
        note="GameCube %s, tiled, from the world's own streamed texture chunk."
             % px.GX_FORMAT_NAME[code])


def parse(blob, ctx=None):
    """A `GcStreamedWorld` from the file's bytes."""
    walked = gcworldmodel.parse(blob)
    source = ((ctx.source if ctx else "") or "").lower()
    world = GcStreamedWorld(blob, walked.chunks, source.endswith(".p2w"))
    groups = {}
    for chunk in world.chunks:
        if chunk.kind != 4:
            continue
        unit = psw_mod.StreamUnit(len(world.units), chunk.offset, chunk.size,
                                  pointer_base=chunk.location)
        _read_unit(world, unit, chunk, groups)
        world.units.append(unit)
    for name, group in groups.items():
        _byte, _label, mode, cutoff = DRAW_GROUPS[group]
        world.material_alpha[name] = (mode, cutoff)
    world.consumed = sum(u.size for u in world.units)
    world._mark_repeats()
    return world


def _read_unit(world, unit, chunk, groups):
    blob, base = world.blob, unit.offset
    end = base + unit.size

    def rel(pointer):
        return base + unit.rel(pointer) if pointer else None

    unit.bbox = [struct.unpack_from(">4f", blob, base + LAYOUT.bbox + 16 * i)
                 for i in range(psw_mod.BBOX_CORNERS)]
    unit.collision = dict(zip(
        ("num_vertices", "vertices", "vertex_custom_size", "vertex_custom",
         "num_polys", "polys", "poly_custom_size", "poly_custom",
         "sector_custom_size", "sector_custom"),
        struct.unpack_from(">10I", blob, base)))
    unit.collision_tree, = struct.unpack_from(">I", blob,
                                              base + LAYOUT.collision_tree)
    pointer, unit.loaded_state = struct.unpack_from(">Ii", blob,
                                                    base + LAYOUT.hull_id)
    group_of = _read_pvs(world, unit)
    try:
        unit.gx = read_native(blob, rel(pointer), rel, base, end, UNIT_SHIFT)
    except gxworld.GxWorldError as exc:
        mesh = psw_mod.RenderMesh(0, unit.index, base)
        mesh.undecoded_reason = "GameCube native geometry: %s" % exc
        unit.meshes.append(mesh)
        return
    unit.num_meshes = len(unit.gx.draws)
    unit.record_span = unit.gx.record_size
    for draw in unit.gx.draws:
        mesh = psw_mod.RenderMesh(draw.index, unit.index, draw.record_offset)
        mesh.gx = draw
        mesh.record_span = unit.gx.record_size
        mesh.data_offset, mesh.data_size = draw.list_offset, draw.list_size
        mesh.nice_pointer = draw.texture
        if draw.box_offset is not None:
            mesh.bound = psw_mod.BOUND_BOX
        name = world.hold_texture(draw.texture, chunk.index)
        mesh.material_name = name
        group = group_of.get(draw.index)
        if name and group is not None:
            known = groups.get(name)
            if known is None or _RANK[DRAW_GROUPS[group][2]] \
                    > _RANK[DRAW_GROUPS[known][2]]:
                groups[name] = group
        unit.meshes.append(mesh)


def _read_pvs(world, unit):
    """Fill the unit's PVS fields; `{mesh index: draw group}` of its own row."""
    blob, at = world.blob, unit.offset + LAYOUT.pvs
    head = blob[at:at + 6]
    unit.num_visible_units = head[0]
    counts = [head[byte] for byte, _n, _m, _c in DRAW_GROUPS]
    unit.wet_road_offset = counts[0]
    unit.num_bloom_materials = sum(counts[1:])
    unit.texture_pointers = struct.unpack_from(
        ">%dI" % psw_mod.B1_MAX_UNIT_MATERIALS, blob,
        at + psw_mod.B1_PVS_TEXTURE_LIST)
    unit.material_indices = tuple(range(min(sum(counts),
                                            psw_mod.B1_MAX_UNIT_MATERIALS)))
    rows = []
    for i in range(min(head[0], psw_mod.B1_MAX_VISIBLE_UNITS)):
        row = at + psw_mod.B1_PVS_LIST + psw_mod.B1_PVSMESH_SIZE * i
        other, = struct.unpack_from(">i", blob, row)
        slots = struct.unpack_from(">%db" % psw_mod.B1_MAX_UNIT_MATERIALS, blob,
                                   row + psw_mod.B1_PVSMESH_INDEX)
        rows.append((other, dict((s, m) for s, m in enumerate(slots)
                                 if m != psw_mod.NO_MESH)))
    unit.pvs_rows = tuple(rows)
    out = {}
    for slot, mesh in (rows[-1][1].items() if rows else ()):
        first = 0
        for group, count in enumerate(counts):
            if first <= slot < first + count:
                out[mesh] = group
                break
            first += count
    return out


def shared_objects(world):
    """`[(Native, texture name)]` of the header's shared objects, by index."""
    blob = world.blob
    holders = [c for c in world.chunks if c.kind == 3]
    count, = struct.unpack_from(">I", blob, 8)
    first = next((c.index for c in world.chunks if c.kind == 4),
                 len(world.chunks))
    out = []
    for i in range(min(count, 64)):
        pointer, = struct.unpack_from(">I", blob, 12 + 4 * i)
        chunk = next((c for c in holders
                      if c.location <= pointer < c.location + c.size), None)
        if chunk is None:
            out.append(None)
            continue

        def rel(p, c=chunk):
            return p - c.location + c.offset if p else None

        try:
            native = read_native(blob, rel(pointer), rel, chunk.offset,
                                 chunk.offset + chunk.size, OBJECT_SHIFT)
        except gxworld.GxWorldError:
            out.append(None)
            continue
        name = world.hold_texture(native.draws[0].texture, first)
        out.append((native, name))
    return out


def object_meshes(world):
    """`[[Mesh]]`, one list per shared object, for `codecs.b1shared`."""
    out = []
    for i, found in enumerate(shared_objects(world)):
        meshes = []
        if found is not None:
            native, name = found
            for draw in native.draws:
                try:
                    mesh = native.mesh(
                        world.blob, draw, "instance[%d]" % i if not draw.index
                        else "instance[%d].%d" % (i, draw.index),
                        [name] if name else [])
                except gxworld.GxWorldError:
                    continue        # a damaged lamp costs the lamps, not the track
                # Only the prototype's `eu4.p1w` has any, one gray for every
                # vertex, and the draw reads the copy's color instead.
                mesh.colors = []
                meshes.append(mesh)
            native.release()
        out.append(meshes)
    return out
