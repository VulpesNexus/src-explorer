"""srcsdk.codecs.b1shared — Burnout 1's street furniture: shared objects and
where every unit places them.

A Burnout 1 world draws more than its units' own meshes. Lamps, trees, traffic
lights, and signs are a handful of objects held once, and each unit lists where
it puts them. Burnout 2 has the same idea as `mpInstanced`, with the objects in
the `.pss`; here both halves are in the `.psw`, on PS2 and on GameCube.

The file states it twice over, in the world's header and in every unit
[observed]::

    header +8    u32          number of shared objects, 3 to 15
    header +12   u32[n]       their addresses, in the first chunk of the file
    unit         {u32 count, u32 begin, u32 end}[n]
                              at +2904 on PS2 (`SRCWorldUnitTag`'s instanced
                              member) and at +2516 on GameCube

`end - begin` is 64 times `count` on every run, and a run holds one 64-byte
matrix per copy. PS2's matrix keeps its axes in slots 0, 1, and 3 of each
quadword, which is `codecs.psw.INSTANCE_AXES`, the record Burnout 2 uses;
GameCube's is a plain `RwMatrix`. The two platforms state the same places for
the same track [decoded, EU2].

The object itself is an `RpAtomic` with a persistent geometry on PS2, so
`model.rwinstance` finds its DMA chain as it does a unit's, and its material
names a texture in the world's own arena. On GameCube it is a native geometry
(`codecs.b1gcworld`).

The renderer that draws them, GameCube retail NTSC-U at 0x8005C200, walks the
objects in this order and skips a run of more than 48 copies [observed]. No
file holds a longer one.
"""
import collections
import struct

from ..bin import ps2dma
from ..bin.binio import BinaryError
from ..model import mesh as mesh_mod
from ..model import ps2mesh, rwinstance

HEADER_COUNT = 8
HEADER_POINTERS = 12
MATRIX_SIZE = 64
RUN_SIZE = 12
#: The most copies of one object one unit may place before the game draws none.
MAX_RUN = 48
MAX_OBJECTS = 64

GAMECUBE_AXES = ((0, 1, 2), (4, 5, 6), (8, 9, 10), (12, 13, 14))

#: `colour` is the light the whole copy is drawn in, 128 = the texture as it
#: is, or None where the record states none. PlayStation 2 keeps the three
#: integers in the spare words of the first three rows, as Burnout 2 does
#: (`psw.INSTANCE_COLOUR_SLOTS`): bytes on all 10,275 records of the 16 NTSC-U
#: tracks, and within 2 of the Xbox copy's color on 10,196 of the 10,263 that
#: pair by place.
#:
#: GameCube keeps them behind the run: `end` is where an array of four bytes a
#: copy starts, alpha, blue, green, red. The draw at 0x800C0BB0 loads
#: `end + 4 * i` as the constant color and the state at 0x800C09AC multiplies
#: the texture by it and by two, so 128 is the texture as it is there as well
#: [decoded, GBOE]. They are PlayStation 2's bytes on 10,280 of the 10,520
#: copies of the 16 tracks, and the 240 others are all on USAM.
Placement = collections.namedtuple(
    "Placement", "slot unit index offset transform colour", defaults=(None,))


def object_count(world):
    """How many shared objects the world's header states."""
    if len(world.blob) < HEADER_POINTERS:
        return 0
    count, = struct.unpack_from(world.endian + "I", world.blob, HEADER_COUNT)
    return count if 0 < count <= MAX_OBJECTS else 0


def placements(world):
    """Every copy the world places, one per distinct place, in file order."""
    from .psw import INSTANCE_AXES, INSTANCE_COLOUR_SLOTS
    axes = GAMECUBE_AXES if world.platform == "gc" else INSTANCE_AXES
    blob, e, out = world.blob, world.endian, []
    count = object_count(world)
    for unit in world.places():
        for slot in range(count):
            n, begin, end = struct.unpack_from(
                e + "3I", blob,
                unit.offset + world.layout.instanced + RUN_SIZE * slot)
            first = unit.rel(begin)
            if not 0 < n <= MAX_RUN or end - begin != n * MATRIX_SIZE \
                    or first < 0 or first + n * MATRIX_SIZE > unit.size:
                continue
            for k in range(n):
                at = unit.offset + first + k * MATRIX_SIZE
                f = struct.unpack_from(e + "16f", blob, at)
                colour = None
                if world.platform == "ps2":
                    words = struct.unpack_from(e + "16I", blob, at)
                    colour = tuple(words[i] for i in INSTANCE_COLOUR_SLOTS[:3])
                    if max(colour) > 255:
                        colour = None
                elif unit.rel(end) + 4 * n <= unit.size:
                    word = unit.offset + unit.rel(end) + 4 * k
                    alpha, blue, green, red = blob[word:word + 4]
                    colour = (red, green, blue) if alpha == 255 else None
                out.append(Placement(slot, unit.index, k, at,
                                     tuple(f[i] for row in axes for i in row),
                                     colour))
    return out


def object_meshes(world):
    """`[[Mesh]]`, one list per shared object; empty where one did not read."""
    if world.platform == "gc":
        from . import b1gcworld
        return b1gcworld.object_meshes(world)
    return [_ps2_object(world, i) for i in range(object_count(world))]


def _ps2_object(world, index):
    from . import psw
    blob, e = world.blob, world.endian
    pointer, = struct.unpack_from(e + "I", blob, HEADER_POINTERS + 4 * index)
    chunk = next((c for c in world.chunks
                  if c.location <= pointer < c.location + c.size), None)
    if chunk is None:
        return []
    limit = chunk.offset + chunk.size

    def rel(p):
        return p - chunk.location + chunk.offset if p else -1

    def find(p):
        at = rel(p)
        return at if chunk.offset <= at < limit else None

    atomic = rel(pointer)
    if atomic + psw.RPATOMIC_SIZE > limit:
        return []
    address, = struct.unpack_from(e + "I", blob, atomic + psw.RPATOMIC_GEOMETRY)
    geometry = rel(address)
    if not chunk.offset <= geometry <= limit - rwinstance.GEOMETRY_SIZE \
            or not rwinstance.is_persistent(blob, e, geometry):
        return []
    materials = rwinstance.mesh_materials(blob, e, geometry, rel)
    before = next((c.index for c in world.chunks
                   if world.units and c.offset == world.units[0].offset),
                  len(world.chunks))
    out = []
    for entry in rwinstance.entries(blob, e, geometry, address, rel, limit):
        try:
            # The chain names its arrays by address (`ref` tags), as a car's
            # does; a unit's own meshes carry theirs inline.
            block = ps2dma.walk(blob, entry.data, entry.span,
                                path="psw/instance[%d]" % index, resolve=find)
        except BinaryError:
            continue
        _positions_first(block)
        name = ""
        material = rel(materials[entry.index]) \
            if entry.index < len(materials) else -1
        if chunk.offset <= material < limit:
            texture, = struct.unpack_from(
                e + "I", blob, material + psw.RPMATERIAL_TEXTURE)
            name = psw.hold_burnout1_texture(world, texture, before)
        mesh = ps2mesh.build_mesh(
            blob, block, e, name="instance[%d]" % index if not entry.index
            else "instance[%d].%d" % (index, entry.index),
            materials=[name] if name else [], colour_carries_adc=False)
        if mesh.vertices:
            out.append(mesh)
    return out


def _positions_first(block):
    """Name the two arrays the way `ps2mesh` expects an instanced object's.

    RenderWare's instanced pipeline uploads UVs to VU address 0 and positions
    to 1, on every chain of these objects [observed]. Burnout 2's puts them the
    other way round, and `ps2mesh` finds a batch by its position array at 0.
    The formats settle which is which: V2-32, and V4-32 with the drawing flag
    in w (0 or 0x8000).

    Both are sent by reference, in whole quadwords, so an odd batch states one
    UV more than it has vertices. `ps2mesh` takes an array of another length
    for something else, and the batch lost its texture: 15 of the 47 shared
    objects of the retail disc, the traffic lights of `EU2` whole, and 27 of
    50 on the 2001-09-12 prototype, whose trees stood as black boxes
    (2026-12-23).
    """
    found = sorted(block.unpacks, key=lambda u: u.offset)
    pairs = list(zip(found[::2], found[1::2]))
    if len(found) % 2 or any(
            (uv.addr, uv.components, uv.width, at.addr, at.components, at.width)
            != (0, 2, 32, 1, 4, 32)
            or uv.num != at.num + at.num % 2 and uv.num != at.num
            for uv, at in pairs):
        return
    block.unpacks[:] = [
        u for uv, at in pairs
        for u in (at._replace(addr=0, offset=uv.offset),
                  uv._replace(addr=1, offset=at.offset, num=at.num))]


def add_to_scene(scene, world):
    """Draw every copy, tagged as Burnout 2's instances are. Returns the count.

    The tags are `knowledge.resolve.resident_world_scene`'s, so one consumer
    serves both titles. An object no unit places is left out, as it is there.
    """
    by_slot = collections.defaultdict(list)
    for row, placement in enumerate(placements(world)):
        by_slot[placement.slot].append((row, placement))
    if not by_slot:
        return 0
    drawn = 0
    shared = mesh_mod.Scene(name="shared objects")
    for slot, meshes in enumerate(object_meshes(world)):
        for mesh in meshes if by_slot.get(slot) else ():
            alike = {}
            for copy, (row, p) in enumerate(by_slot[slot]):
                if p.colour not in alike:
                    alike[p.colour] = shared.add_mesh(
                        mesh if p.colour is None or mesh.colors
                        else mesh_mod.lit(mesh, p.colour, 128.0))
                shared.place(alike[p.colour], p.transform, "%s.%d" % (mesh.name, copy),
                             extras={"srcsdk.group": "instance",
                                     "srcsdk.index": row,
                                     "srcsdk.instance_kind": "instance",
                                     "srcsdk.instance_unit": p.unit,
                                     "srcsdk.instance_slot": p.slot,
                                     "srcsdk.instance_copy": p.index},
                             mesh_extras={"srcsdk.object_role": "instance"})
                drawn += 1
    # `absorb` writes out the identity placements a unit's meshes leave implied.
    scene.absorb(shared)
    if world.platform == "gc":
        from .b1gcworld import SHARED_ALPHA
        for mesh in shared.meshes:
            for name in mesh.materials:
                scene.material_alpha.setdefault(name, SHARED_ALPHA)
    return drawn
