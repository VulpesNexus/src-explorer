"""
srcsdk.model.rwinstance — where a persistent RenderWare geometry keeps its
instanced PS2 data.

    for entry in rwinstance.entries(blob, endian, geometry, rel):
        block = ps2dma.walk(blob, entry.data, entry.span)

**The answer to "where is Generation 0's render geometry?", and it was in the
vendor's own headers the whole time.**

A shipped Burnout 1 `RpGeometry` looks empty: `numTriangles` 0, `numVertices`
0, `triangles`/`texCoords`/`preLitLum` all NULL, on **14,418 of 14,418** world
units. That is not a damaged file and not a format the SDK cannot read — it is
what RenderWare calls a **persistent** geometry. `rpworld.h` (sky2) defines

    enum _rpGeometryInstanceFlags { rpGEOMETRYPERSISTENT = 0x01,
                                    rpGEOMETRYINSTANCE   = 0x02 }

and Burnout 1's world geometries carry `instanceFlags = 0x01`. The
platform-independent arrays were dropped after instancing because the game will
never need them again; the drawable data is the instanced form, and it is
reached by a route that goes through **plugin data**, not through any field of
`RpGeometry`:

    RpGeometry + rwPip2GeometryOffset  ->  RwMeshCache *
    RwMeshCache.meshes[i]              ->  RwResEntry *
    RwResEntry + 24                    ->  rwPS2AllResEntryHeader
    rwPS2AllResEntryHeader.data        ->  the DMA chain

`RWMESHCACHEFROMGEOMETRY` is the vendor macro for the first step and
`RWPS2ALLRESENTRYHEADERFROMRESENTRY` for the third. `rwPip2GeometryOffset` is a
plugin offset registered at runtime, so no header states its value — but a
serialized memory image has already had it applied, which makes it a constant
of the build and **solvable from the data**.

Why the solve is trustworthy
----------------------------
It is not a scan for plausible-looking numbers. Three independent conditions
have to hold at once, and two of them are self-referential:

  * `RwMeshCache.lengthOfMeshesArray` must equal the geometry's own
    `RpMeshHeader.numMeshes`;
  * every `RwResEntry.owner` must be **the address of the geometry we started
    from**;
  * every entry must lie inside the same relocated image.

A wrong offset cannot satisfy the second by accident: it requires the candidate
structure to point back at the exact object that led us to it. Measured on
Burnout 1's PS2 retail worlds, `rwPip2GeometryOffset` is **80** — the plugin
data begins immediately after the 80-byte `RpGeometry` — and the entries
account for **93,990 of the 96,872 bytes** that were previously unclaimed in a
unit, the remainder being the cache, the entry headers and alignment.

The positions are right, by the project's usual oracle: **52,135 of 52,135**
decoded render vertices land inside their own unit's declared bounding prism.

What this module is not
-----------------------
It does not decode the chain — `bin.ps2dma` walks it and `model.ps2mesh` turns
it into a `Mesh`, exactly as they already do for Burnout 2, because **it is the
same recorded DMA chain**. This module only answers *where*, and it is written
against RenderWare rather than against Burnout 1: any relocated PS2 image whose
geometries were instanced persistently is readable through it.

Stdlib-only.
"""
import collections
import struct

#: `RpGeometry`, Burnout 1's DWARF. Only the fields this walk needs.
GEOMETRY_SIZE = 80
GEOM_INSTANCE_FLAGS = 76
GEOM_MESH_HEADER = 68

#: `_rpGeometryInstanceFlags`, from RenderWare 3.1 `include/sky2/rpworld.h`.
PERSISTENT = 0x01
INSTANCE = 0x02

#: `RpMeshHeader` — `{flags, numMeshes:u16, serialNum:u16, totalIndicesInMesh,
#: firstMeshOffset}`, RenderWare 3.1 `include/sky2/rpworld.h`.
MESH_HEADER_SIZE = 16
MESH_HEADER_NUM_MESHES = 4
MESH_HEADER_FIRST_MESH = 12

#: Stock `RpMesh` — `{indices, numIndices, material}`. Generation 0 draws
#: through these; Generation 1 replaced them with `GsPS2RenderObjectPSW`.
MESH_SIZE = 12
MESH_MATERIAL = 8

#: `RwResEntry` — `{link(8), size, owner, ownerRef, destroyNotify}`.
RES_ENTRY_SIZE = 24
RES_ENTRY_LENGTH = 8
RES_ENTRY_OWNER = 12

#: `RpClump` and `RpAtomic`, the two objects `walk_clump` steps between.
#:
#: `RwObject` opens every one of them — `{type:u8, subType:u8, flags:u8,
#: privateFlags:u8, parent}` -- so `type` is the low byte of the first word in
#: the image's byte order, and `rpCLUMP` is **2**. That single byte is what
#: makes a clump pointer checkable rather than merely plausible: a wrong
#: relocation base has no reason to land on it, which is how Burnout 1's
#: GameCube traffic library was refused instead of being decoded as noise.
CLUMP_TYPE = 2
CLUMP_ATOMIC_LIST = 8
ATOMIC_IN_CLUMP_LINK = 64
ATOMIC_GEOMETRY = 24

#: A clump's atomic list is circular, so the walk needs a bound that is not a
#: fact about any file. 64 is the same ceiling `codecs.pcf` chose and no corpus
#: clump comes close to it; it exists so a corrupt link cannot spin.
MAX_ATOMICS = 64

#: `rwPS2AllResEntryHeader`, from `world/pipe/p2/sky2/nodeps2all.h`. The header
#: sits at `RwResEntry + 24` and `data` is the only field this module reads --
#: the rest (`numVerts`, `objIdentifier`, `batchSize`) are **zero in a shipped
#: file**, because they are filled in by the runtime on first draw and the
#: recorded image was written before that happened. Reading them as a decode
#: oracle would therefore be reading uninitialized memory.
PS2_HEADER_DATA = 8

#: Candidate values for `rwPip2GeometryOffset`, in the order they are tried.
#: The plugin block starts at `GEOMETRY_SIZE`; the range is generous because
#: the offset depends on which plugins a build registered and in what order,
#: and a build that registers more before the PS2 pipeline pushes it out.
_OFFSET_SEARCH = tuple(range(GEOMETRY_SIZE, GEOMETRY_SIZE + 256, 4))


class ResourceEntry(object):
    """One instanced mesh: where its DMA chain is and how long it runs."""

    __slots__ = ("index", "entry", "data", "span", "declared")

    def __init__(self, index, entry, data, span, declared):
        self.index = index
        #: Offset of the `RwResEntry` itself, for the span ledger.
        self.entry = entry
        #: Offset of the first DMA tag.
        self.data = data
        #: Bytes from `data` to the end of the entry's allocation.
        self.span = span
        #: `RwResEntry.size` — the whole allocation, header included.
        self.declared = declared

    def __repr__(self):
        return "<ResourceEntry %d data=%d span=%d>" % (self.index, self.data,
                                                       self.span)


def is_persistent(blob, endian, geometry):
    """Does this geometry's `instanceFlags` say its data was instanced?

    A geometry that is *not* persistent carries its own vertex and triangle
    arrays and needs none of this — Burnout 1's chevron clump is exactly that
    case, in the same file as the sky, which is what made the two comparable.
    """
    at = geometry + GEOM_INSTANCE_FLAGS
    if at + 4 > len(blob):
        return False
    flags, = struct.unpack_from(endian + "I", blob, at)
    return bool(flags & (PERSISTENT | INSTANCE))


def num_meshes(blob, endian, geometry, rel):
    """`RpMeshHeader.numMeshes` for this geometry, or 0."""
    at = geometry + GEOM_MESH_HEADER
    if at + 4 > len(blob):
        return 0
    ptr, = struct.unpack_from(endian + "I", blob, at)
    header = rel(ptr) if ptr else -1
    if header < 0 or header + MESH_HEADER_SIZE > len(blob):
        return 0
    count, = struct.unpack_from(endian + "H", blob,
                                header + MESH_HEADER_NUM_MESHES)
    return count


def mesh_materials(blob, endian, geometry, rel):
    """`RpMesh[i].material` per mesh index — the pointers, not the names.

    **A cache entry's material is stated per mesh, and the index that reaches
    it is the same `i`.** `RwMeshCache.meshes[i]` and `RpMeshHeader`'s mesh
    array are parallel by construction — `_rwPS2AllInstance` fills one entry
    per `RpMesh` — so a caller that has an `entry.index` already has the
    material without matching anything.

    Callers were giving every mesh of an atomic the atomic's **whole**
    material list, which is why a bus body reached Blender as one object
    named after `undersde`: 67 of its 2,311 triangles, and material slot 0.
    The list was never wrong, only unindexed.

    Returns `[]` when the header does not resolve, and `0` for a mesh whose
    material pointer is null — a state RenderWare allows and the caller must
    be able to tell from a mesh nobody looked at.
    """
    at = geometry + GEOM_MESH_HEADER
    if at + 4 > len(blob):
        return []
    ptr, = struct.unpack_from(endian + "I", blob, at)
    header = rel(ptr) if ptr else -1
    if header < 0 or header + MESH_HEADER_SIZE > len(blob):
        return []
    count, = struct.unpack_from(endian + "H", blob,
                                header + MESH_HEADER_NUM_MESHES)
    # **`firstMeshOffset` is part of the address, not decoration.**
    # `rpMeshHeaderGetMeshes` is `(header + 1) + firstMeshOffset`; it is 0 on
    # every corpus file measured, and reading it costs nothing and stops this
    # silently returning the wrong array on a file where it is not.
    first, = struct.unpack_from(endian + "I", blob,
                                header + MESH_HEADER_FIRST_MESH)
    base = header + MESH_HEADER_SIZE + first
    out = []
    for i in range(count):
        at = base + MESH_SIZE * i
        if at + MESH_SIZE > len(blob):
            break
        material, = struct.unpack_from(endian + "I", blob, at + MESH_MATERIAL)
        out.append(material)
    return out


def solve_offset(blob, endian, geometry, address, rel, limit):
    """`rwPip2GeometryOffset` for this image, or None.

    `address` is the geometry's own pointer value — the thing every
    `RwResEntry.owner` must equal — and `rel` maps a pointer to an offset in
    `blob`. `limit` bounds the image the geometry belongs to (a unit, or a
    whole file), because a candidate that resolves outside it is not a
    candidate at all.

    Returns the **first** offset that satisfies every condition. It does not
    keep searching for a second: the owner test is strong enough that two
    passing offsets would mean the image genuinely contains two caches, and
    reporting the nearer one is right.
    """
    want = num_meshes(blob, endian, geometry, rel)
    if not want:
        return None
    for delta in _OFFSET_SEARCH:
        at = geometry + delta
        if at + 4 > len(blob):
            break
        ptr, = struct.unpack_from(endian + "I", blob, at)
        if not ptr:
            continue
        cache = rel(ptr)
        if cache < 0 or cache + 4 + 4 * want > limit:
            continue
        length, = struct.unpack_from(endian + "I", blob, cache)
        if length != want:
            continue
        if _owners_agree(blob, endian, cache, want, address, rel, limit):
            return delta
    return None


def _owners_agree(blob, endian, cache, count, address, rel, limit):
    """Every entry in the cache must name `address` as its owner."""
    for i in range(count):
        ptr, = struct.unpack_from(endian + "I", blob, cache + 4 + 4 * i)
        if not ptr:
            return False
        entry = rel(ptr)
        if entry < 0 or entry + RES_ENTRY_SIZE > limit:
            return False
        owner, = struct.unpack_from(endian + "I", blob,
                                    entry + RES_ENTRY_OWNER)
        if owner != address:
            return False
    return True


def entries(blob, endian, geometry, address, rel, limit, offset=None):
    """Every `ResourceEntry` of a persistent geometry, in mesh order.

    `offset` is `rwPip2GeometryOffset` when the caller already solved it --
    solving once per file rather than once per geometry is the difference
    between a linear walk and a quadratic one, and the value is a property of
    the build.

    Returns `[]` rather than raising for a geometry that is not persistent or
    whose cache does not resolve. **A geometry with no instanced data is a
    fact about the file**, and the caller distinguishes it from a defect by
    asking `is_persistent` first.
    """
    if offset is None:
        offset = solve_offset(blob, endian, geometry, address, rel, limit)
        if offset is None:
            return []
    count = num_meshes(blob, endian, geometry, rel)
    at = geometry + offset
    if not count or at + 4 > len(blob):
        return []
    ptr, = struct.unpack_from(endian + "I", blob, at)
    cache = rel(ptr) if ptr else -1
    if cache < 0 or cache + 4 + 4 * count > limit:
        return []
    length, = struct.unpack_from(endian + "I", blob, cache)
    if length != count:
        return []
    out = []
    for i in range(count):
        ep, = struct.unpack_from(endian + "I", blob, cache + 4 + 4 * i)
        entry = rel(ep) if ep else -1
        if entry < 0 or entry + RES_ENTRY_SIZE + PS2_HEADER_DATA + 4 > limit:
            continue
        declared, = struct.unpack_from(endian + "I", blob,
                                       entry + RES_ENTRY_LENGTH)
        owner, = struct.unpack_from(endian + "I", blob,
                                    entry + RES_ENTRY_OWNER)
        if owner != address:
            continue
        dp, = struct.unpack_from(
            endian + "I", blob,
            entry + RES_ENTRY_SIZE + PS2_HEADER_DATA)
        data = rel(dp) if dp else -1
        # **The end of the allocation is the end of the chain.** `RwResEntry`
        # declares the bytes it owns after itself, and `data` points inside
        # them past the PS2 header and its cluster table, so the chain runs to
        # the allocation's end. There is no length field for the chain alone --
        # `batchSize`/`numBatches` are runtime fields and are zero on disc.
        end = entry + RES_ENTRY_SIZE + declared
        if data < 0 or data >= end or end > limit:
            continue
        out.append(ResourceEntry(i, entry, data, end - data, declared))
    return out


def summarise(found):
    """`{meshes, bytes}` for a list of `ResourceEntry` — for a ledger line."""
    return collections.OrderedDict([
        ("meshes", len(found)),
        ("bytes", sum(e.span for e in found)),
    ])


# ---------------------------------------------------------------------------
# The clump walk
# ---------------------------------------------------------------------------
#: One atomic found inside a clump: where the atomic is and where its geometry
#: is. `geometry` is None when the atomic declares none, which is an authoring
#: state and not a decode failure — three of a Generation 0 car's four wheel
#: atomics carry a null geometry pointer on disc, because one mesh is drawn
#: once per slot.
Atomic = collections.namedtuple("Atomic", "index atomic geometry")


def is_clump(blob, endian, offset):
    """Does `offset` hold an `RwObject` whose type is `rpCLUMP`?

    The check a caller wants before trusting a pointer table. It reads one
    word, so it is cheap enough to run over every candidate base when a base
    has to be solved rather than declared.
    """
    if offset is None or offset < 0 or offset + 4 > len(blob):
        return False
    word, = struct.unpack_from(endian + "I", blob, offset)
    # `type` is the *first byte* of `RwObject`, so it is the low byte in a
    # little-endian image and the high byte in a big-endian one. Comparing the
    # whole word works only because subType, flags and privateFlags are zero on
    # every corpus clump — so compare the byte, not the word.
    return (word & 0xFF if endian == "<" else word >> 24) == CLUMP_TYPE


def walk_clump(blob, endian, rel, pointer, limit=None):
    """`[Atomic]` for one `RpClump`, in list order.

    `rel` maps a runtime pointer to a file offset and returns None when it does
    not land in this image — the same callable shape `entries()` takes, and
    the reason this walk can be shared at all: `codecs.pcf` resolves against a
    Generation 0 car's own base and `codecs.tra` against a traffic library's,
    and neither difference is about clumps.

    **This was two copies before it was one.** `codecs/pcf.py` carried the walk
    with a comment saying it was duplicated from `codecs/pss.py` "only because
    the two codecs resolve pointers differently; if a third caller appears, the
    walk moves to `model.rwinstance`". Burnout 1's traffic library is the third
    caller, so this is that move rather than a fourth copy.
    """
    limit = len(blob) if limit is None else limit
    start = rel(pointer)
    if start is None:
        return []
    head = start + CLUMP_ATOMIC_LIST
    if head + 4 > limit:
        return []
    ptr, = struct.unpack_from(endian + "I", blob, head)
    out, seen = [], set()
    for _ in range(MAX_ATOMICS):
        link = rel(ptr)
        # The list is circular and its head is a sentinel, so arriving back at
        # `head` is the normal end. `seen` catches a corrupt link that cycles
        # without passing through the head.
        if link is None or link == head or link in seen:
            break
        seen.add(link)
        atomic = link - ATOMIC_IN_CLUMP_LINK
        if atomic < 0 or atomic + GEOMETRY_SIZE > limit:
            break
        gp, = struct.unpack_from(endian + "I", blob, atomic + ATOMIC_GEOMETRY)
        out.append(Atomic(len(out), atomic, rel(gp) if gp else None))
        if link + 4 > limit:
            break
        ptr, = struct.unpack_from(endian + "I", blob, link)
    return out
