"""
srcsdk.bin.spoolchain — Burnout 1's streamed world is a chain, not an index.

The project spent a long time looking for a table that says where each world
unit lives inside a `.psw`, concluded it was "in neither the `.psw` nor the
`.pss`", and filed Burnout 1 world preview as blocked on recovering it. **There
is no table. The index is a linked list threaded through the file**, and the
executable says so in five instructions.

Where this comes from
---------------------
`CSpoolBuffer` in the Sep 12 2001 PAL prototype (`SLES_504.45`, addresses from
`SLES_504.MAP`, member names and offsets from the build's own DWARF-1):

    class CSpoolBuffer {
        SRCSpoolLocationTag *mpDataHeader;      // +0
        ...
        int                  mNumStreamUnits;   // +12
        SRCStreamStructureTag *mpBinaryStream;  // +16
        int                  mb2Player;         // +20
        int                  mCurrentReadUnit;  // +24
        int                  mDestinationReadUnit;  // +28
    };
    struct SRCSpoolLocationTag { unsigned location; unsigned size; };  // 8 B

`CSpoolBuffer::ReadInitialUnits` (0x001C19B0) is five instructions and sets the
cursor:

    mpDataHeader = mpBinaryStream + 2040

`CSpoolBuffer::Update` (0x001C16F4..) dereferences it, reads, and advances:

    location = mpDataHeader->location       // a DESTINATION EE ADDRESS
    size     = mpDataHeader->size
    if (location & 0xF) complain                    // 16-byte aligned
    if (!location && !size) end of stream
    Read(device, stream, location, size, 1)         // sequential from the file
    mpDataHeader = location + size - 8              // <-- the tail of what
                                                    //     was just read

So **every chunk ends with the eight bytes that name the next chunk**, the
first pair sits at file offset 2040 (the last eight bytes of the 2048-byte
one-off header), and `(0, 0)` terminates. `location` is where the chunk lands
in EE memory, not where it is in the file; file offsets are implicit and
sequential, which is why the chain can be walked knowing only the sizes.

`location` being a destination is what makes `location + size - 8` coherent --
if it were a file offset that arithmetic would produce a nonsense pointer.

What a chunk is
---------------
`SRCStreamStructureTag` is 8,609,792 bytes and decomposes exactly:

    +0        oneOff         SRCOneOffStructureTag    2,048
    +2048     worldUnits     void[]               5,529,600  == 18 * 307,200
    +5531648  textureBuffer  void[]               3,078,144

`SRCWorldUnitTag` is **307,200** bytes, and `CSpoolBuffer::GetWorldUnit(int)`
(0x001C17A0) resolves a unit to

    mpBinaryStream + 2048 + (i % mNumStreamUnits) * 307200

with `loadedState` at +64 tested against 2. The same arithmetic is emitted
three more times — in `Init`, in `Restart` and in `Update` — so the stride is
confirmed four times independently.

A chunk is therefore **a world unit** when its destination lands on
`streamBase + 2048 + k*307200`, and a **texture upload** otherwise. This module
does not need to be told `streamBase`: the unit destinations all share one
residue mod 307,200, so the base falls out of the file's own arithmetic. On
`EU2.PSW` that solves to **0x00CEF800**, which is exactly the constant
`CSpoolBuffer::Init` materializes for the one-player buffer — two independent
derivations of the same address, one from the executable and one from the
asset.

Measured
--------
**68 of 68 PS2 Burnout 1 world files walk the chain to EOF exactly, 100% of
every file covered, zero broken links** — across retail NTSC-U, retail PAL and
the Sep 12 2001 prototype, and across all three extensions. Two further
confirmations fall out of the walk and were not put in by hand:

  * a unit chunk's `dataSize` at +56 **equals the chunk's own size**, on every
    unit
  * `.psw` yields **18** distinct slots and `.p1w`/`.p2w` yield **11**, which
    is exactly the one-player/two-player split `CSpoolBuffer::Init` compiles in

GameCube is the same header byte-swapped — `numUnits` reads 48 and 51 for EU2
and EU3, matching PS2 exactly — but the chain does **not** walk there, so its
chunk layout differs and is left unsolved rather than forced. 34 files.

Stdlib-only. No I/O.
"""
import collections
import struct

#: `sizeof(SRCWorldUnitTag)`, from the Sep 12 2001 DWARF and confirmed by the
#: shift-and-add sequence in four separate CSpoolBuffer functions.
UNIT_SIZE = 307200

#: `sizeof(SRCOneOffStructureTag)`. The world units begin immediately after it.
HEADER_SIZE = 2048

#: Where `ReadInitialUnits` and `Restart` both point `mpDataHeader`: the last
#: eight bytes of the one-off header.
FIRST_TAG = HEADER_SIZE - 8

#: `sizeof(SRCSpoolLocationTag)`.
TAG_SIZE = 8

#: `mNumStreamUnits`, compiled in by `CSpoolBuffer::Init` (0x001C1D60): the
#: branch on `mb2Player` selects 18 or 11. Burnout 2's equivalent ring is
#: 18/14, so **the one-player ring is an engine constant across both titles and
#: the two-player ring is not**.
RING_ONE_PLAYER = 18
RING_TWO_PLAYER = 11

#: `SRCWorldUnitTag` member offsets, from the build's own DWARF-1. Burnout 2's
#: `PSWStreamedUnit` is the same object with the collision sector moved out of
#: offset 0 and a hull id inserted — see `core.worldobject` for the
#: side-by-side.
UNIT_COLLISION = 0            # SRCCollisionSector, 48 bytes
UNIT_COLLISION_TREE = 48      # RpCollBSPTree *
UNIT_NUM_MESHES = 52
UNIT_DATA_SIZE = 56
UNIT_ATOMIC = 60              # RpAtomic *
UNIT_LOADED_STATE = 64
UNIT_TRACK_HULL = 128         # SRCFastHullTag, 64 bytes
UNIT_BBOX = 192               # SRC3DBoxTag, 128 bytes
UNIT_MESHES = 320             # pointer array, 12-byte records
UNIT_PVS = 704                # StreamPVS, 2200 bytes
UNIT_INSTANCED = 2904
UNIT_CORONA = 3084            # CoronaData, 12 bytes

#: A unit's `loadedState` is 1 in the file and the runtime raises it to 2 once
#: the unit is instanced. `GetWorldUnit` refuses anything that is not 2.
LOADED_IN_FILE = 1
LOADED_READY = 2


class ChainError(Exception):
    """The chain broke. Carries how far it got, because that is the evidence."""

    def __init__(self, reason, records, offset):
        Exception.__init__(self, reason)
        self.reason = reason
        self.records = records
        self.offset = offset


#: One link. `offset` is where the payload starts in the file, `location` the
#: EE address it is read to, `size` its length in bytes.
Chunk = collections.namedtuple("Chunk", "index offset location size")


def header(blob, endian="<"):
    """`SRCStreamHeaderTag` — `(versionNumber, numUnits)`.

    Both fields are named by the DWARF. An earlier reading of this file called
    word 1 a *per-track identifier* because `EU2` holds 0x30 and `EU3` holds
    0x33, which look like character codes; they are **48 and 51**, the unit
    counts, and the DWARF says so outright.
    """
    if len(blob) < 8:
        raise ChainError("shorter than SRCStreamHeaderTag", [], 0)
    return struct.unpack_from(endian + "ii", blob, 0)


def walk(blob, endian="<", limit=0):
    """Follow the chain from offset 2040 to its terminator or to EOF.

    Raises `ChainError` the moment a link is not self-consistent, rather than
    returning a partial result that reads like a whole one. `ChainError.records`
    holds what was walked, so a caller that wants the partial answer has to ask
    for it explicitly.
    """
    if len(blob) < HEADER_SIZE:
        raise ChainError("shorter than the one-off header", [], 0)
    out = []
    loc, size = struct.unpack_from(endian + "II", blob, FIRST_TAG)
    pos = HEADER_SIZE
    while True:
        if loc == 0 and size == 0:
            return out                       # the terminator Update tests for
        if size == 0 or size % 16:
            raise ChainError("size %d is not a positive multiple of 16" % size,
                             out, pos)
        if loc % 16:
            # `Update` prints a diagnostic for exactly this and carries on; the
            # SDK stops, because a misaligned destination means the chain has
            # been mis-followed rather than that the asset is unusual.
            raise ChainError("destination 0x%08X is not 16-byte aligned" % loc,
                             out, pos)
        end = pos + size
        if end > len(blob):
            raise ChainError("chunk runs past EOF (%d > %d)" % (end, len(blob)),
                             out, pos)
        out.append(Chunk(len(out), pos, loc, size))
        if limit and len(out) >= limit:
            return out
        if end == len(blob):
            return out                       # the file ends on a chunk boundary
        loc, size = struct.unpack_from(endian + "II", blob, end - TAG_SIZE)
        pos = end


def stream_base(chunks):
    """The EE address `mpBinaryStream` held, solved from the destinations.

    Unit chunks all land on `base + 2048 + k*307200`, so they share one residue
    mod 307,200 and the base is that residue minus the header. Nothing here is
    told the address; on `EU2.PSW` it solves to 0x00CEF800, which is the
    constant `CSpoolBuffer::Init` materializes.

    Returns None when no residue has enough members to be worth trusting — a
    file of nothing but texture uploads has no base to find, and inventing one
    would put a fabricated address into every downstream offset.
    """
    big = [c for c in chunks if c.size > UNIT_SIZE // 4]
    if not big:
        return None
    counts = collections.Counter(c.location % UNIT_SIZE for c in big)
    residue, hits = counts.most_common(1)[0]
    if hits < 2:
        return None
    # The residue identifies the unit grid; it is **not** the base. Taking the
    # lowest unit destination gives the real address — 0x00CEF800 on `EU2.PSW`,
    # the constant `Init` materializes — where the residue alone would give
    # 0xB800 and make every slot index come out 44 too high.
    origin = min(c.location for c in big if c.location % UNIT_SIZE == residue)
    return origin - HEADER_SIZE


def units(chunks, base=None, blob=None, endian="<"):
    """The chunks that are world units, in file order, tagged with their slot.

    A chunk is a unit when its destination sits on the unit grid. Everything
    else is a texture upload into the buffer past `worldUnits`, and is returned
    by `textures()` rather than being silently dropped.

    **Size alone cannot tell a small unit from a texture, and the header can.**
    Without `blob` a chunk under a quarter of a slot is taken for a texture
    that happens to land on the grid, and a longer one for a unit. That dropped
    every short stretch of road and let a few texture uploads in: until
    2026-12-23 EU2 opened with 47 of its 48 units and USAM with 153 of 166.
    With `blob`, a chunk on the grid is a unit when its `dataSize` equals its
    own size (`unit_header`'s self-check), whatever that size is, and the
    distinct places then number exactly what the file's second word declares.
    """
    if base is None:
        base = stream_base(chunks)
    if base is None:
        return []
    origin = base + HEADER_SIZE
    out = []
    for c in chunks:
        delta = c.location - origin
        if delta >= 0 and delta % UNIT_SIZE == 0 and (
                c.size > UNIT_SIZE // 4 if blob is None
                else _states_its_size(blob, c, endian)):
            out.append((delta // UNIT_SIZE, c))
    return out


def _states_its_size(blob, chunk, endian):
    """Whether a chunk is long enough for a unit's header and agrees with it."""
    return chunk.size > UNIT_PVS and unit_header(blob, chunk, endian)["agrees"]


def textures(chunks, base=None, blob=None, endian="<"):
    """Every chunk `units()` did not claim."""
    claimed = {c.index for _, c in units(chunks, base, blob, endian)}
    return [c for c in chunks if c.index not in claimed]


def unit_header(blob, chunk, endian="<"):
    """The `SRCWorldUnitTag` fields this module models, as a dict.

    `data_size` is returned because it is a **self-check, not information**: it
    equals `chunk.size` on every unit measured, so a mismatch means the chain
    has drifted and the caller should stop rather than decode noise.
    """
    o = chunk.offset
    tree, num_meshes, data_size, atomic, loaded = struct.unpack_from(
        endian + "IiIIi", blob, o + UNIT_COLLISION_TREE)
    num_verts, = struct.unpack_from(endian + "I", blob, o + UNIT_COLLISION)
    num_polys, = struct.unpack_from(endian + "I", blob, o + UNIT_COLLISION + 16)
    return {
        "collision_vertices": num_verts,
        "collision_polys": num_polys,
        "collision_tree": tree,
        "num_meshes": num_meshes,
        "data_size": data_size,
        "atomic": atomic,
        "loaded_state": loaded,
        "agrees": data_size == chunk.size,
    }


def mesh_pointers(blob, chunk, endian="<"):
    """The unit's `pMeshes` array, resolved from EE addresses to file offsets.

    Pointers inside a unit are absolute EE addresses that the loader never
    fixes up — the unit is read to a fixed slot, so they are already correct.
    Reading one offline is therefore `chunk.offset + (pointer - chunk.location)`,
    the same relocation Burnout 2's `FixUpStreamUnit` performs by slot base.

    A pointer that does not land inside its own chunk is dropped rather than
    clamped: it means the record is not what this thinks it is.
    """
    head = unit_header(blob, chunk, endian)
    n = head["num_meshes"]
    if n <= 0 or n > 4096:
        return []
    span = (UNIT_PVS - UNIT_MESHES) // 4
    if n > span:
        n = span
    raw = struct.unpack_from(endian + "%dI" % n, blob,
                             chunk.offset + UNIT_MESHES)
    out = []
    for p in raw:
        d = p - chunk.location
        if 0 <= d < chunk.size:
            out.append(chunk.offset + d)
    return out


def summary(blob, endian="<"):
    """Everything this module can say about one file, without decoding meshes."""
    version, num_units = header(blob, endian)
    chunks = walk(blob, endian)
    base = stream_base(chunks)
    us = units(chunks, base, blob, endian)
    slots = sorted({s for s, _ in us})
    walked = (chunks[-1].offset + chunks[-1].size) if chunks else 0
    return {
        "version": version,
        "declared_units": num_units,
        "chunks": len(chunks),
        "unit_chunks": len(us),
        "texture_chunks": len(chunks) - len(us),
        "stream_base": base,
        "distinct_slots": len(slots),
        "ring": (RING_TWO_PLAYER if len(slots) <= RING_TWO_PLAYER + 1
                 else RING_ONE_PLAYER),
        "coverage": (float(walked) / len(blob)) if blob else 0.0,
    }
