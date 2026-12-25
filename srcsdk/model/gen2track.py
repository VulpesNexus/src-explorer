"""
srcsdk.model.gen2track — the Generation 2 resource loader.

`STATIC.DAT` and `STREAMED.DAT` are one subsystem: the Generation 2 successors
to `.pss` and `.psw`. This module reconstructs Criterion's runtime objects from
them and hands the render payload to the decoders this project already has.

    from srcsdk.model import gen2track
    track = gen2track.load(static_bytes, streamed_bytes)
    unit  = track.unit(0)                      # CB4StreamedTrackData
    for m in unit.meshes:                      # CB4TrackMesh
        block = m.walk()                       # bin.ps2dma  -- existing
        mesh  = m.build()                      # model.ps2mesh -- existing

**This module owns *where*, never *how*.** It contains no vertex code, no VIF
decoding and no mesh construction: `bin.ps2dma.walk` and
`model.ps2mesh.build_mesh` do all of that unchanged, exactly as they do for
Burnout 2's `.psw`. The precedent is `model.rwinstance`, which carried the same
two decoders into Generation 0 by solving only the address of the payload.

The structures are Criterion's own, read from `gen3_mdebug.sqlite`:
`CB4StaticTrackData`, `CB4StreamedTrackData`, `CB4TrackRenderObject`,
`CB4TrackMesh`. Field names below are theirs.

**Three relocation facts, each measured rather than assumed** (see
`GENERATION2_RESOURCE_LOADER.md`):

* `STATIC.DAT` pointers are **file-relative**: every pointer field lands inside
  the file on 409 of 409 non-Xbox-360 files, with no base to add.
* A streamed unit's `mpaMeshes` is **unit-relative**.
* A mesh's `mpRenderDataFirst` / `mpRenderDataRest` are **relative to that
  mesh's own record**, not to the array — see `TrackMesh` for the measurement
  that corrected this and for what the wrong base cost.

**The header size is read, never assumed.** `mpapTextures` is the first array
after `CB4StaticTrackData`, so it *is* `sizeof(CB4StaticTrackData)`: 96 on
Revenge v50 and 104 on Dominator v62, each confirmed by the symbols and by every
file of that version. A reader that hardcodes 96 is wrong on four of the seven
known versions.
"""

import struct
import zlib

from ..bin import ps2dma
from ..core import provenance
from . import gsstate
from . import ps2mesh

#: Pointer slots in `CB4TrackMesh`, which is four 16-byte quadwords each ending
#: in an address. `mpRenderDataFirst` and `mpRenderDataRest` are the two that
#: name payload; `mnChainedMesh` at +44 is an index, not a pointer.
MESH_RECORD = 64
MESH_FIRST = 12
MESH_REST = 28
MESH_CHAINED = 44

#: `CB4StreamedTrackData`, the base of every streaming unit.
UNIT_STATE = 0
UNIT_HULL_ID = 4
UNIT_DATA_SIZE = 8
UNIT_BBOX = 16
UNIT_RENDER_OBJECT = 80          # CB4TrackRenderObject { n16NumMeshes, mpaMeshes }
UNIT_IS_LOD = 88

#: A null pointer is written either way round in this container.
NULL = (0, 0xFFFFFFFF)

#: Between `mpaMeshes` and the first `CB4TrackMesh` sit 80 bytes.
#:
#: **EXPLAINED 2026-08-09, after a year as "measured, not explained".** They are
#: the tail of the last `CB4UnitMeshPVS` — its `man8EnvMapMeshIndex`, a table
#: of byte-sized mesh indices padded with `0xFF`, which is exactly what the
#: original note described without being able to name it. The mesh array begins
#: at `sizeof(CB4StreamedTrackHighData)`, and `mpaMeshes` points 80 bytes short
#: of it because the PVS is the member immediately before.
#:
#: So `array_base` is a *declared* size (3200 or 4352; see `PVS_LAYOUTS`) rather
#: than a constant offset that happens to work, and the corroboration still
#: holds from the other direction: every mesh's `mpRenderDataFirst` lands
#: exactly on a DMA tag, which a prefix wrong by any amount would break for all
#: of them at once.
#:
#: **CORRECTED 2026-10-12: the 80 is the render object's own offset, not the
#: PVS tail.** `CB4StreamedTrackData::FixUp` (Revenge retail SLUS-21242
#: 0x2DCFD8, same-build; prototype 0x2C1340) computes `this + 80`, the address
#: of `mWorldRenderObject`, and adds it to `mpaMeshes` — the same
#: record-relative rule as every other fix-up in this subsystem. That is why
#: the prefix is also right on LOD units, whose mesh array follows variable
#: collision data and is no `sizeof` at all. The numbers above are unchanged;
#: the PVS-tail reading was a coincidence of the high-detail layouts, recorded
#: rather than deleted because it was the stated mechanism for two months.
#: (Independent note by HeartWorthBreaking, 2026-10-11: "ptr rel 0x50".)
MESH_ARRAY_PREFIX = 80

#: **A render payload is one DMA `ret` tag and its own quadword count.**
#:
#: `mpRenderDataFirst` and `mpRenderDataRest` each address a quadword whose
#: first word is a source-chain DMA tag with `id == 6` and `qwc` giving the
#: chunk's length — so a chunk is `16 + qwc * 16` bytes and **the record does
#: state its own extent** after all. Measured over the Generation 2 PS2 corpus:
#: `id` is 6 on every chunk of every mesh, and `16 + qwc * 16` never exceeds
#: `SECTOR` for a `first` chunk.
#:
#: `ret` is the tag a `call`ed list ends on, which is what these are: the unit's
#: render object calls each mesh, and a mesh is one tag with its VIF stream
#: inline. Words 2 and 3 of the tag are the transfer-tag VIF codes — NOP, NOP
#: throughout this corpus — and the vertex upload begins at +16 with
#: `NOP / STMOD / STCYCL / UNPACK`.
PAYLOAD_TAG_ID = 6

#: **A PS2 render chunk's first UNPACK goes to VU address 0 at 32-bit width.**
#: That is the position array, and it is the discriminator that keeps this
#: reader on the platform it can actually read. Measured over two files per
#: title per platform:
#:
#:     Burnout 3        PS2    4,516 of  4,516   100.00%
#:     Burnout Revenge  PS2    8,922 of  8,922   100.00%
#:     Burnout Dominator PS2   4,376 of  4,376   100.00%
#:     Burnout Dominator PSP       3 of 28,357     0.01%
#:     Burnout Legends  PSP        0 of  4,839     0.00%
#:     Burnout Revenge  Xbox       0 of     20     0.00%
#:
#: PSP and Xbox use the same container — the units tile, the records parse,
#: the seek table obeys both its laws — and their render payload is not a DMA
#: chain. **The three PSP survivors are stated rather than filtered away**: a
#: structural coincidence at 0.01% is what a measured discriminator's residue
#: looks like, and `POSITION_NOT_A_COORDINATE` is what reports it if one of
#: them decodes nonsense.
#:
#: **The first version of this test was a Burnout 3 habit wearing a law.** It
#: required the literal words `NOP / STMOD / STCYCL / UNPACK` at chunk + 16,
#: which holds on Burnout 3 and Dominator and **not on Revenge**, whose DMA tag
#: carries `STMOD` and `STCYCL` in its own transfer-tag code words and puts the
#: `UNPACK` at + 16. It scored 100% on the builds it was measured on and
#: silently took Revenge from 1,372 meshes to 31. The test that caught it was
#: written in the same sitting, which is the only reason it was caught.
POSITION_VU_ADDRESS = 0
POSITION_WIDTH = 32

#: A `first` chunk is bounded by one DVD sector; whatever does not fit goes in
#: `rest`, which has no such bound. That is why the two pointers exist: the
#: loader can begin the transfer from the first sector it has. Measured: every
#: `first` chunk in the corpus fits, and `mpRenderDataRest` is null exactly on
#: the meshes that need no second chunk.
SECTOR = 2048


class Gen2Error(Exception):
    """The bytes are not a Generation 2 resource pair this reader knows.

    **A refusal, and it now says so in the shape the Explorer reads.**
    `core.diagnostics.located` recognizes an exception that *decided* — rather
    than crashed — by duck-typing: a `message`, plus an `offset` or a `path`.
    Its docstring says so explicitly, *"matched on shape rather than on class
    deliberately … any future layer adopting the same convention becomes
    explainable for free"*, and this class had not adopted it.

    The cost was a user-visible falsehood. Opening a PSP `STATIC.DAT` — whose
    224-byte header `Track._layout` declines on purpose, with a message naming
    the two layouts a symbol witness covers — produced **"Something went wrong
    inside the SDK … This is a defect, not a limitation of the file."** It is
    the exact failure `diagnostics.explain` records having already fixed once,
    for `BinaryError` and a Burnout 1 track: without the convention it *"fell
    all the way through to `internal()`"*.

    With it, the same file reports *"declined: header is 224 bytes; this reader
    knows 96 and 104"* under `UNDOCUMENTED_VARIANT`, which is what it is.
    """

    def __init__(self, message, offset=None, path=""):
        Exception.__init__(self, message)
        self.message = message
        self.offset = offset
        self.path = path or "gen2track"


def _u32(blob, off, be=False):
    return struct.unpack_from(">I" if be else "<I", blob, off)[0]


def _i16(blob, off, be=False):
    return struct.unpack_from(">h" if be else "<h", blob, off)[0]


def float32_step(x):
    """The spacing of float32 values at magnitude `|x|` (one ULP)."""
    import math
    x = abs(x)
    if x == 0.0:
        return 2.0 ** -149
    _m, e = math.frexp(x)
    return 2.0 ** (e - 24)


def count_outside(vertices, hull, tolerance, float_steps, quantum=None):
    """Vertices outside `hull` by more than the box law allows, per axis.

    The allowance on each axis is the larger of `tolerance` times the box's
    span and `float_steps` float32 steps of the coordinate — see
    `TrackMesh.BOX_FLOAT_STEPS` for why both terms exist and what each was
    measured against. `quantum`, per axis, is the grid a quantized format
    stores positions on (PSP 16-bit positions: `gen2pspunit`), and a vertex
    within it of a face is on the face. Shared by every platform's mesh
    reader so the law has one owner.
    """
    lo, hi = hull
    allow = [max(tolerance * (hi[i] - lo[i]),
                 float_steps * float32_step(max(abs(lo[i]), abs(hi[i]))),
                 quantum[i] if quantum else 0.0)
             for i in range(3)]
    bad = 0
    for v in vertices:
        if len(v) != 3:
            continue
        if any(lo[i] - v[i] > allow[i] or v[i] - hi[i] > allow[i]
               for i in range(3)):
            bad += 1
    return bad


class TrackMesh(object):
    """One `CB4TrackMesh`: where a render payload is, and nothing else.

    **`mpRenderDataFirst` is relative to the record, not to the array, and the
    difference is `64 * index`.** The two readings agree only on mesh 0, which
    is why the array-relative one survived: unit 0's first mesh decoded, the
    walk never raised, and every later mesh was entered `64 * index` bytes
    early — inside the *previous* mesh's color or normal payload. `ps2dma`
    then read that payload as VIF codes, resynchronized whenever a byte
    happened to look like an UNPACK, and produced batches whose "positions"
    were bit patterns: `0xd8d8d8d8`, `0xfff01000`.

    That is the whole of the Generation 2 half of `T245` and it was never a
    decoder fault. Measured on the corrected base over the PS2 corpus:

        positions decoded        63,620  ->  206,187   (one file)
        not a coordinate            105  ->        0
        chunks consumed exactly  513/2,256 -> 3,055/3,055

    **The extent came with it.** The old reader took a mesh's size to be the
    distance to the next mesh's start, because "a record names where its
    payload starts and never how long it is". The record does state it: the
    quadword at the pointer is a DMA `ret` tag whose `qwc` is the chunk's own
    length, so the payloads no longer have to be assumed to partition anything.

    Two chunks, not one: `first` is capped at one `SECTOR` and `rest` holds the
    remainder. They are consecutive batches of one strip — 611 of 1,276 seams
    repeat the previous batch's last two vertices and 665 begin a new strip,
    which is the ordinary `ps2mesh` batch seam and is why `build()` can hand
    both to one `build_mesh` call.
    """

    __slots__ = ("index", "unit", "first", "rest", "chained", "_chunks")

    def __init__(self, index, unit, first, rest, chained, chunks):
        self.index = index
        self.unit = unit
        self.first = first          # relative to this mesh's own record
        self.rest = rest
        self.chained = chained
        self._chunks = tuple(chunks)   # ((absolute offset, size), ...)

    @property
    def chunks(self):
        """`((offset, size), ...)` inside the unit — `first` then `rest`."""
        return self._chunks

    @property
    def offset(self):
        return self._chunks[0][0]

    @property
    def size(self):
        """Bytes this mesh's payload occupies, summed over its chunks.

        Not an extent: `first` and `rest` are not adjacent — 0 to 112 bytes of
        alignment sit between them — so this is what the mesh *owns*, which is
        what a span ledger needs. Iterate `chunks` for the placement.
        """
        return sum(n for _, n in self._chunks)

    def blocks(self):
        """One walked `ps2dma.VifBlock` per chunk. No new decoding here."""
        return [ps2dma.walk(self.unit.blob, off, size,
                            path="gen2track/unit%d/mesh%d"
                                 % (self.unit.index, self.index))
                for off, size in self._chunks]

    def walk(self):
        """The mesh's chunks as one block, for callers that want one.

        The unpacks are concatenated in chunk order with their block-relative
        offsets rebased so `ps2mesh._split` still sees them in stream order.
        Payload offsets are absolute and are untouched, so no vertex is read
        through this rebasing — it only decides ordering.
        """
        blocks = self.blocks()
        if len(blocks) == 1:
            return blocks[0]
        merged = ps2dma.VifBlock(self._chunks[0][0], self.size)
        base = 0
        for block, (_, size) in zip(blocks, self._chunks):
            for u in block.unpacks:
                merged.unpacks.append(u._replace(offset=u.offset + base))
            for c in block.codes:
                merged.codes.append(c._replace(offset=c.offset + base))
            for t in block.tags:
                merged.tags.append(t._replace(offset=t.offset + base))
            base += size
        merged.consumed = sum(b.consumed for b in blocks)
        return merged

    def build(self, endian="<"):
        """A `model.mesh.Mesh`, via `model.ps2mesh`. No new decoding here.

        `ends_strip=False`: a suppressed kick does not restart the winding
        parity on a Generation 2/3 world mesh. Measured 2026-12-11 on every
        held route of Burnout 3, Revenge, and Dominator retail NTSC-U; the
        figures are in `ps2mesh.build_mesh`.
        """
        return ps2mesh.build_mesh(self.unit.blob, self.walk(), endian,
                                  ends_strip=False)

    def box(self):
        """`(origin, edge0, edge1, edge2)` — the record's own bounding volume.

        **The three float triples this record has always carried are an
        oriented bounding box, and it is a decode oracle.** `CB4TrackMesh` is
        four quadwords each ending in an address; the twelve floats in front of
        those addresses are a corner and three edge vectors, and every decoded
        vertex lies inside the parallelepiped they span:

            Revenge    54,432 / 54,432 vertices
            Dominator  23,186 / 23,186
            Burnout 3  54,573 / 54,573      worst overshoot 0.29% of span

        This matters beyond a nicety. `codecs.gen2streamed.unbelievable_meshes`
        recorded that *"the bounding box is still not the oracle, and the
        search is still empty"* — no assignment of `CB4StreamedTrackData`'s 16
        floats brackets a unit's geometry on 0 of 126 units. That search was
        correct and was looking at the **unit's** box. The **mesh's** box works,
        it is per-mesh rather than per-unit, and it holds on Burnout 3, whose
        PVS layout is still unknown. A reader that enters a chunk at the wrong
        offset fails it immediately.
        """
        e = (">" if self.unit.be else "<") + "16f"
        rec = self.unit.array_base + MESH_RECORD * self.index
        if rec + MESH_RECORD > len(self.unit.blob):
            return None
        f = struct.unpack_from(e, self.unit.blob, rec)
        return ((f[12], f[13], f[14]), (f[0], f[1], f[2]),
                (f[4], f[5], f[6]), (f[8], f[9], f[10]))

    def aabb(self):
        """`(low, high)` — the axis-aligned hull of `box()`, or None."""
        box = self.box()
        if box is None:
            return None
        origin, e0, e1, e2 = box
        corners = [tuple(origin[i] + a * e0[i] + b * e1[i] + c * e2[i]
                         for i in range(3))
                   for a in (0, 1) for b in (0, 1) for c in (0, 1)]
        return (tuple(min(p[i] for p in corners) for i in range(3)),
                tuple(max(p[i] for p in corners) for i in range(3)))

    #: How far outside its own box a vertex may sit before it is a finding.
    #: **Measured, not chosen**: the worst overshoot across three titles and
    #: 132,191 vertices is 0.29% of the box's span, which is float rounding in
    #: a value the exporter wrote. One percent is the next round number above
    #: the measurement and still an order of magnitude below a wrong offset,
    #: which misses by whole box-lengths.
    BOX_TOLERANCE = 0.01

    #: **And a floor of float32 steps, because a span can be zero.**
    #: Corrected 2026-10-23. A tolerance that is only a fraction of the span
    #: becomes smaller than one float32 step on a *flat* box, and 143 PS2
    #: `STREAMED.DAT` (64 Burnout 3, 44 Revenge, 35 Dominator) failed
    #: `VERTEX_OUTSIDE_MESH_BOX` for exactly that reason. Measured over every
    #: vertex those files reported outside — 581 vertices — the box's span on
    #: the failing axis is under 0.07 world units on all 581 (median 0.0056),
    #: the overshoot is at most 0.00098 units (median 0.00024), and it is at
    #: most 4 float32 steps of the coordinate on 575 and 26 steps on the other
    #: 6. A chunk entered at the wrong offset misses by whole box-lengths on
    #: every axis, which this floor cannot absorb —
    #: `tests.test_gen2platforms` plants that control and it still fires. The
    #: Xbox build of the same tracks carries the same flat boxes (Burnout 3
    #: `C3_V1` unit 25 mesh 4 and unit 40 mesh 0, on both platforms).
    BOX_FLOAT_STEPS = 32

    def outside_box(self, mesh=None):
        """How many decoded vertices fall outside `box()`.

        0 on every PS2 file since the float-step floor (see
        `BOX_FLOAT_STEPS`); 581 vertices on 143 files before it, every one a
        rounding against a flat box.
        """
        hull = self.aabb()
        if hull is None:
            return 0
        if mesh is None:
            mesh = self.build()
        return count_outside(mesh.vertices, hull, self.BOX_TOLERANCE,
                             self.BOX_FLOAT_STEPS)

    def __repr__(self):
        return "TrackMesh(%d, +%d, %d bytes in %d chunk%s)" % (
            self.index, self.offset, self.size, len(self._chunks),
            "" if len(self._chunks) == 1 else "s")


class Unit(object):
    """One streaming unit — a `CB4StreamedTrackData` and what hangs off it."""

    def __init__(self, index, blob, be=False):
        self.index = index
        self.blob = blob
        self.be = be
        self.state = _u32(blob, UNIT_STATE, be)
        self.hull_id = _u32(blob, UNIT_HULL_ID, be)
        self.data_size = _u32(blob, UNIT_DATA_SIZE, be)
        self.bbox = struct.unpack_from((">" if be else "<") + "16f", blob, UNIT_BBOX)
        self.n_meshes = _i16(blob, UNIT_RENDER_OBJECT, be)
        self.mesh_array = _u32(blob, UNIT_RENDER_OBJECT + 4, be)
        self.is_lod = _u32(blob, UNIT_IS_LOD, be)
        self._meshes = None

    @property
    def array_base(self):
        """Where the `CB4TrackMesh` array starts.

        **This is `sizeof(CB4StreamedTrackHighData)` on a high-detail unit**,
        which is why the constant 80 works and why it was never explained: the
        pointer addresses the last PVS entry's tail and the array follows the
        containing structure. See `PVS_LAYOUTS`.
        """
        return self.mesh_array + MESH_ARRAY_PREFIX

    @property
    def pvs(self):
        """This unit's `CB4StreamedTrackPVS`, or `None`.

        `None` means one of two different things and the caller can tell them
        apart: `array_base` is not a `sizeof(CB4StreamedTrackHighData)` any
        symbol witness covers — so this is a **LOD/collision unit**, which has
        no PVS by construction — or it is a high-detail unit of a version
        nobody has a witness for. `classify()` is what says which.
        """
        geom = PVS_LAYOUTS.get(self.array_base)
        if geom is not None:
            return UnitPVS(self, geom[0], geom[1:], declared=True)
        # **Solved rather than refused.** A build with no symbol witness still
        # has a PVS at +96 whose head is field-for-field identical; what it
        # does not state is where its entry list begins. `solve_pvs` reads that
        # from the bytes, and the material and self-entry laws below are what
        # decide whether to believe it.
        # **Solved once per file, not once per unit.** The layout is a
        # property of the build: every unit in a `STREAMED.DAT` shares it.
        # Solving per unit made Burnout 3 render 30.51% of its triangles
        # instead of 97%, because `solve_pvs` needs a unit with enough legal
        # entries to read a stride from and only 3 units in 8 supplied one --
        # the rest silently reported no PVS at all. `StreamedFile.pvs_layout`
        # votes across the high-detail units and hands every unit the winner.
        solved = getattr(self, "_pvs_layout", "?")
        if solved == "?":
            solved = solve_pvs(self)
            self._pvs_layout = solved
        if solved is None:
            return None
        list_at, stride = solved
        return UnitPVS(self, UNIT_MAJOR, (1, None, None, list_at, stride, 3),
                       declared=False)

    #: A unit's role, derived from what the file states rather than from its
    #: position in the tiling. `kind_of()` inferred "high detail" from index
    #: parity and said so; this reads the structure the unit actually carries.
    HIGH_DETAIL = "high-detail geometry"
    LOD_COLLISION = "LOD and collision"
    UNCLASSIFIED = "structure not recognised"

    def classify(self, role=None, recognised=True):
        """`(role, notes)` — what this unit is, and what is known about it.

        **The pairing is declared, and `mnOriginalHullID` declares it.** Each
        streaming hull ships twice — once at high detail and once as LOD and
        collision — and both units carry the same hull id, so the file states
        the pairing and nothing has to be inferred from the tiling order.
        `StreamedFile.classify` supplies `role` from that; this method decides
        alone only when a caller has a bare `Unit`.

        **A structural test alone gets this wrong, and the corpus says where.**
        A high-detail unit is a `CB4StreamedTrackHighData`, so its mesh array
        begins at that structure's `sizeof`; a LOD unit's collision payload is
        variable, so its array lands wherever that ends — *usually* somewhere
        else. On one Dominator track it lands at exactly 4352, the high-detail
        size, and unit 49 read as a second high-detail unit for hull 24. Its
        hull id and its 32,768-byte size both said otherwise. Size and hull id
        are declared; an array base is a coincidence waiting to happen.
        """
        notes = []
        if role is None:
            role = (self.HIGH_DETAIL if self.array_base in PVS_LAYOUTS
                    else (self.LOD_COLLISION if recognised
                          else self.UNCLASSIFIED))
        if role == self.UNCLASSIFIED:
            notes.append("this hull does not ship the two units every other "
                         "hull in the corpus does, so which half this is has "
                         "not been established")
        elif role == self.HIGH_DETAIL:
            p = self.pvs
            if p is not None and p.usable:
                notes.append("%d visible materials, %d visible units"
                             % (p.visible, len(p.entries())))
            elif p is not None:
                notes.append("PVS present; its visible-material count is "
                             "outside man16MaterialIndices[%d]" % PVS_SLOTS)
            else:
                # **Say what is missing, not that the unit is unknown.** The
                # geometry decodes, the hull pairing is exact and every mesh
                # carries a valid bounding box; the one unread thing is the
                # size of the PVS's two arrays on this build.
                notes.append("its PVS begins at +%d as on every build "
                             "measured, and the size of its two arrays is not "
                             "established for a mesh array at +%d, so the "
                             "material binding is not read here"
                             % (PVS_AT, self.array_base))
        else:
            notes.append("collision payload precedes the mesh array (+%d here)"
                         % self.array_base)
        notes.append("%d meshes declared, %d resolve to a PS2 render chunk"
                     % (self.n_meshes, len(self.meshes)))
        if self.is_lod:
            notes.append("mbIsLOD is set")
        return role, notes

    def _chunk(self, offset):
        """`(offset, size)` for the PS2 render chunk at `offset`, or None.

        Two conditions, both structural and both read from the bytes: a DMA
        `ret` tag, and the VIF preamble in the quadword after it. The size is
        the tag's own `qwc`. Returning None rather than a guessed extent is
        deliberate — a chunk that does not open this way is either a pointer
        this reader has resolved wrongly or a platform whose payload is not a
        DMA chain, and inventing a length for either is what produced positions
        that were bit patterns.
        """
        b = self.blob
        if offset < 0 or offset + 32 > len(b):
            return None
        word = _u32(b, offset, self.be)
        if ((word >> 28) & 7) != PAYLOAD_TAG_ID:
            return None
        size = 16 + (word & 0xFFFF) * 16
        if offset + size > len(b) or not self.is_render_chain(offset, size):
            return None
        return (offset, size)

    def is_render_chain(self, offset, size):
        """Does a PS2 vertex upload start here? See `POSITION_VU_ADDRESS`.

        Asked of the walk rather than of the bytes, so it states a property of
        the *stream* — the first thing uploaded is a position array — and not
        the order one title happened to write its VIF codes in.
        """
        try:
            block = ps2dma.walk(self.blob, offset, size,
                                path="gen2track/unit%d" % self.index)
        except Exception:                                      # noqa: BLE001
            return False
        return (bool(block.unpacks)
                and block.unpacks[0].addr == POSITION_VU_ADDRESS
                and block.unpacks[0].width == POSITION_WIDTH
                and block.terminated and block.exact)

    @property
    def meshes(self):
        """`CB4TrackMesh` records, each with the chunks it addresses.

        **Record-relative, and each chunk sized by its own DMA tag.** See
        `TrackMesh` for the measurement; the two things this used to do instead
        -- resolve against the array base, and take a mesh's extent to be the
        distance to the next mesh — were one wrong reading and its consequence.

        A record whose `first` chunk does not resolve is **dropped, with no
        substitute**. `EMPTY_MESH_ARRAY` in `codecs.gen2streamed` is what
        reports it.
        """
        if self._meshes is not None:
            return self._meshes
        base = self.array_base
        out = []
        for i in range(max(self.n_meshes, 0)):
            rec = base + MESH_RECORD * i
            if rec + MESH_RECORD > len(self.blob):
                break
            first = _u32(self.blob, rec + MESH_FIRST, self.be)
            rest = _u32(self.blob, rec + MESH_REST, self.be)
            chained = struct.unpack_from((">" if self.be else "<") + "i",
                                         self.blob, rec + MESH_CHAINED)[0]
            if first in NULL:
                continue
            chunks = [self._chunk(rec + first)]
            if rest not in NULL:
                chunks.append(self._chunk(rec + rest))
            if chunks[0] is None:
                continue
            out.append(TrackMesh(i, self, first, rest, chained,
                                 [c for c in chunks if c is not None]))
        self._meshes = out
        return out

    def __repr__(self):
        return ("Unit(%d, hull %d, %d bytes, %d meshes, %s)"
                % (self.index, self.hull_id, self.data_size, self.n_meshes,
                   "LOD" if self.is_lod else "high"))


#: **The streamed world's material binding, and it runs the other way round.**
#:
#: A previous sprint searched `CB4TrackMesh` for a material index, found none on
#: 8,905 records across three titles, and concluded the binding did not exist.
#: The record genuinely has no such field — and the conclusion was wrong,
#: because Criterion stored the join as **material → mesh**, which is the
#: ordering a PS2 renderer wants: walk the visible materials once, upload each
#: texture once, and draw whatever mesh uses it.
#:
#: It was found by asking `gen3_mdebug` what a streamed unit *contains*, which
#: is a question nobody had put to it:
#:
#:     CB4StreamedTrackHighData        3200 (Revenge)   4352 (Dominator)
#:       +0    CB4StreamedTrackData    96   -- the unit header this reader read
#:       +96   mPVS                    3072            4224
#:       +tail mEnvMapRenderObject_UNUSED, particle and audio emitters   (32 B)
#:
#: so **`sizeof(CB4StreamedTrackHighData)` is where the `CB4TrackMesh` array
#: begins**, which is exactly the `array_base` this module already computed as
#: `mpaMeshes + 80`. The 80 bytes it had documented for a year as "measured, not
#: explained" are the tail of the last PVS entry.
PVS_AT = 96
PVS_SLOTS = 83                   #: `man16MaterialIndices[83]`, both witnesses
PVS_UNITS = 17                   #: entries; Revenge fills 15, Dominator 13
PVS_MATERIAL_INDICES = 20        #: `man16MaterialIndices`, int16, into mpaMaterials
PVS_NO_MESH = 0xFF               #: this material draws nothing in this unit

#: **Which block of a neighbour a mesh index addresses.** `UpdateStreamPVS`
#: (Revenge retail SLUS-21242 0x2DB6D8, same-build; prototype 0x2C00E0,
#: cross-build correlated, mnemonic ratio 0.84) takes `|man8UnitOffset|`, and
#: below this limit fetches the neighbour's high-detail unit, otherwise its
#: LOD unit; the neighbour's index is `(unit + offset) mod hull count`, so the
#: window wraps on a lap track. Measured 2026-10-12 over every held PS2
#: `STREAMED.DAT` (B3, Revenge, Dominator; 197 distinct files): **3,484,219 of
#: 3,484,219** mesh indices fit the block this rule names, while reading every
#: far index against the high block fails 166 times and against the LOD block
#: alone fails 825,285 times. (First written down by HeartWorthBreaking,
#: 2026-10-11.)
NEAR_UNIT_LIMIT = 5
HIGH_BLOCK = "high"
LOD_BLOCK = "lod"


def neighbour_block(offset):
    """`HIGH_BLOCK` or `LOD_BLOCK`: the block an entry's mesh indices address."""
    return HIGH_BLOCK if abs(offset) < NEAR_UNIT_LIMIT else LOD_BLOCK


def neighbour_unit(index, offset, hull_count):
    """The streaming unit an entry at `offset` names, wrapped like the engine."""
    return (index + offset) % hull_count if hull_count > 0 else None

#: The engine's three world passes, in the order `CB4World::Render` issues
#: them. Between the first and the second it draws traffic and the race cars;
#: between the second and the third it runs `RenderFullScreenSpecular`.
PASS_BEFORE_VEHICLES = 0
PASS_AFTER_VEHICLES = 1
PASS_TRANSPARENT = 2
PASS_NAMES = ("before vehicles", "after vehicles", "transparent")

#: Revenge lays the set out **unit-major** — `CB4UnitMeshPVS[17]`, 169 bytes,
#: each holding `man8MeshIndex[83]`. Dominator **transposes it** to
#: material-major — `CB4MaterialMeshPVS[83]`, 48 bytes, each holding
#: `man8MeshIndex[17]` — and lifts `mabIsDrawn` and `man8UnitOffset` into a
#: `CB4StreamedTrackPVSCore`. Same information, same dimensions, opposite
#: iteration order: a genuine engine evolution rather than a format difference.
#: **Named for the iteration order, never for a title.** The first draft of
#: this table called the two layouts `revenge` and `dominator` and then
#: branched on those strings — which `sdkaudit`'s `title-neutral` rule caught
#: on its first run, correctly: the layout is keyed on a size the *file*
#: declares, and 222 Revenge v52 files use the layout named after Dominator.
#: A name that is wrong about a third of its population is worse than no name.
UNIT_MAJOR = "unit-major"          #: CB4UnitMeshPVS[17], each man8MeshIndex[83]
MATERIAL_MAJOR = "material-major"  #: CB4MaterialMeshPVS[83], each man8MeshIndex[17]

PVS_LAYOUTS = {
    # sizeof(HighData): (order, visible-count, drawn[], offsets[], list, stride, mesh[])
    3200: (UNIT_MAJOR, 1, None, None, 195, 169, 3),
    4352: (MATERIAL_MAJOR, 0, 195, 212, 240, 48, 0),
}


#: How far past the visible-material array a solved list may begin. The two
#: declared layouts put it at +186 and +195; the bound is generous enough for a
#: third and far short of the mesh array.
PVS_LIST_MAX = 512

#: Most entries a solved walk will accept. Both witnesses declare 17.
PVS_UNITS_MAX = 33

#: High-detail units sampled before the layout vote is called. Measured: the
#: correct answer already leads 16 to 2 after the whole file on Revenge and 10
#: to 1 on Burnout 3, so this is a bound on cost rather than on confidence.
PVS_VOTE_SAMPLE = 24


def votes_needed(units):
    """Units that must agree on a layout: two, or the only one there is.

    `US/S7_V1` ships a single streaming hull, so a rule of two left it without
    materials, and without collision off PS2, on every build.
    """
    return min(2, max(1, len(units)))


def solve_pvs(unit):
    """`(list offset, stride)` for a unit-major PVS, solved from the bytes.

    **The layout differs between builds by nine bytes and nothing declares
    which.** Revenge's `CB4StreamedTrackPVS` puts its entry list at +195;
    Burnout 3 puts it at **+186**, because Revenge inserted
    `mn8NumDetourChevrons` and `man8DetourChevronsToDraw[8]` in front of it.
    Both use the same 169-byte `CB4UnitMeshPVS`, so the *entry* did not change
    -- only the header in front of it.

    Solved rather than tabulated, the way `codecs.pss._solve_stride` solves an
    instance stride per file instead of assuming one. An entry start is a
    position where `man8UnitOffset` is a legal signed offset, `mbIsDrawn` and
    the byte after it are 0 or 1, and the `man8MeshIndex` array that follows
    holds real mesh indices padded with `0xFF`. The **stride between those
    positions** is then read off, and the list begins at the first of them.

    **Validated against a declared layout before being trusted on an undeclared
    one**: it returns `(195, 169)` on 8 of 8 Revenge high-detail units, which is
    exactly what the Revenge symbols say. On Dominator it returns `None`,
    because that build transposed the set to material-major — a solver that
    reported something there would be guessing.
    """
    b = unit.blob
    if PVS_AT + 2 > len(b):
        return None
    n_vis = b[PVS_AT + 1]
    n_meshes = unit.n_meshes
    if not (0 < n_vis <= PVS_SLOTS * 2) or not n_meshes:
        return None
    limit = min(unit.mesh_array, len(b)) - n_vis - 4
    starts = []
    for p in range(PVS_AT + PVS_MATERIAL_INDICES,
                   min(PVS_AT + PVS_LIST_MAX + n_vis * 4, limit)):
        off = b[p] - 256 if b[p] > 127 else b[p]
        if not -8 <= off <= 8 or b[p + 1] not in (0, 1) or b[p + 2] not in (0, 1):
            continue
        used = [x for x in b[p + 3:p + 3 + n_vis] if x != PVS_NO_MESH]
        if len(used) < 3 or max(used) >= n_meshes:
            continue
        starts.append(p - PVS_AT)
    if len(starts) < 3:
        return None
    gaps = {}
    for i in range(len(starts) - 1):
        d = starts[i + 1] - starts[i]
        gaps[d] = gaps.get(d, 0) + 1
    stride = max(gaps, key=gaps.get)
    if gaps[stride] < 2 or stride < 8:
        return None
    first = min(starts)
    return (min(s for s in starts if (s - first) % stride == 0), stride)


#: Entries a list needs before :func:`solve_pvs_steps` believes its order.
PVS_ORDER_MIN = 5


def solve_pvs_steps(unit):
    """`(list offset, stride)` read from the order of the entries, or None.

    :func:`solve_pvs` needs an entry that draws three meshes. The crash junction
    `US/C4_V1` of the 2004-06-08 Burnout 3 prototype has nine materials and
    units of four or five meshes, so no entry does, and the whole junction came
    up without a material (2026-12-23). What it still states is the order of the
    entries, as many as the first byte of the set says: the units behind, from
    the far end to the nearest, then the units ahead, from the far end to the
    unit itself.
    """
    b = unit.blob
    n_units, n_vis = b[PVS_AT:PVS_AT + 2] if PVS_AT + 1 < len(b) else (0, 0)
    if (not 0 < n_vis <= PVS_SLOTS * 2 or not unit.n_meshes
            or not PVS_ORDER_MIN <= n_units <= PVS_UNITS_MAX):
        return None
    end = min(unit.array_base, len(b))
    for p in range(PVS_AT + PVS_MATERIAL_INDICES + n_vis * 2, min(PVS_AT + PVS_LIST_MAX, end)):
        for stride in range(3 + n_vis, 3 + PVS_SLOTS * 2 + 1):
            if p + n_units * stride > end + stride - 3 - n_vis:
                break
            heads = [b[q:q + 3] for q in range(p, p + n_units * stride, stride)]
            if any(h[1] > 1 or h[2] > 1 for h in heads):
                continue
            offsets = [h[0] - 256 if h[0] > 127 else h[0] for h in heads]
            behind = [o for o in offsets if o < 0]
            ahead = [o for o in offsets if o >= 0]
            if (offsets == behind + ahead and behind == sorted(set(behind))
                    and ahead == sorted(set(ahead), reverse=True) and ahead[-1:] == [0]
                    and max(ahead[0], -min(behind, default=0)) < PVS_UNITS_MAX):
                return p - PVS_AT, stride
    return None


class UnitPVS(object):
    """One unit's potentially-visible set: **which material draws which mesh**.

    `materials()` gives the track material index for each visible slot;
    `meshes(entry)` gives, for one neighboring unit, the mesh index that slot
    draws with — or `None` where the material draws nothing there.

    `man8UnitOffset` is a **signed** byte and the window is symmetric: Revenge
    spans -8..+8 and Dominator -6..+6, with the unused entries marked by
    `mabIsDrawn`. An entry whose `drawn` flag is clear is padding and its bytes
    are not indices; reading them anyway is what made an earlier pass report a
    self-entry five times per unit.
    """

    __slots__ = ("unit", "order", "visible", "declared", "_blob", "_geom")

    #: `man16MaterialIndices`' length; Xbox 360 has a longer one.
    slots = PVS_SLOTS

    def __init__(self, unit, order, geometry, declared=True):
        self.unit = unit
        self.order = order
        #: True when a symbol witness declares this layout; False when
        #: `solve_pvs` recovered it from the bytes. Only the entry count
        #: depends on it — the fields do not.
        self.declared = declared
        self._blob = unit.blob
        self._geom = geometry
        vis_at = geometry[0]
        self.visible = self._blob[PVS_AT + vis_at]

    @property
    def usable(self):
        """Is the visible-material count inside the array it indexes?"""
        return 0 < self.visible <= self.slots

    @property
    def transparent_offset(self):
        """First slot of the transparent range. `mn8TransparentMaterialOffset`."""
        return self._blob[PVS_AT + self._geom[0] + 1]

    @property
    def stop_to_draw_vehicles(self):
        """First slot drawn after the cars. `mn8StopToDrawVehiclesOffset`."""
        return self._blob[PVS_AT + self._geom[0] + 2]

    def pass_of(self, slot):
        """Which of the engine's three world passes draws this material slot.

        **`man16MaterialIndices` is sorted into three ranges** and the two
        offsets in front of it are the boundaries:

            [0, stopToDrawVehicles)              PASS_BEFORE_VEHICLES
            [stopToDrawVehicles, transparent)    PASS_AFTER_VEHICLES
            [transparent, visible)               PASS_TRANSPARENT

        `CB4World::Render` draws the streamed world three times in exactly that
        order, around `RenderRaceCars` and `RenderFullScreenSpecular`. The law
        `0 <= stop <= transparent <= visible` holds on **1,007 of 1,007** units
        across 40 tracks and every layout.
        """
        if slot >= self.transparent_offset:
            return PASS_TRANSPARENT
        if slot >= self.stop_to_draw_vehicles:
            return PASS_AFTER_VEHICLES
        return PASS_BEFORE_VEHICLES

    def ranges_are_sorted(self):
        """The partition law, as a predicate a validator can assert."""
        return (0 <= self.stop_to_draw_vehicles <= self.transparent_offset
                <= self.visible)

    def materials(self):
        """Track material indices, one per visible slot, in draw order."""
        fmt = (">" if self.unit.be else "<") + "%dh" % self.slots
        if PVS_AT + PVS_MATERIAL_INDICES + 2 * self.slots > len(self._blob):
            return []
        raw = struct.unpack_from(fmt, self._blob,
                                 PVS_AT + PVS_MATERIAL_INDICES)
        return list(raw[:self.visible])

    def entries(self):
        """`(entry, unit_offset)` for every entry whose `mabIsDrawn` is set.

        **A solved layout is walked, a declared one is indexed.** Both
        witnesses declare 17 entries; a build nobody has a witness for states
        nothing, so the walk stops at the first entry that is not legal --
        `man8UnitOffset` outside -8..+8 or a `mbIsDrawn` that is not 0 or 1 --
        rather than reading a fixed count into whatever follows.
        """
        _vis, drawn_at, offs_at, list_at, stride, _mesh = self._geom
        out = []
        limit = PVS_UNITS if self.declared else PVS_UNITS_MAX
        for e in range(limit):
            if drawn_at is None:                       # Revenge: inside the entry
                base = PVS_AT + list_at + stride * e
                if base + 2 > len(self._blob):
                    break
                drawn = self._blob[base + 1]
                raw = self._blob[base]
            else:                                      # Dominator: in the core
                if PVS_AT + offs_at + e >= len(self._blob):
                    break
                drawn = self._blob[PVS_AT + drawn_at + e]
                raw = self._blob[PVS_AT + offs_at + e]
            off = raw - 256 if raw > 127 else raw
            if not self.declared and (not -8 <= off <= 8 or drawn not in (0, 1)):
                break
            if not drawn:
                continue
            out.append((e, off))
        return out

    def meshes(self, entry):
        """`{slot: mesh index}` for one entry — `0xFF` slots are omitted.

        The mesh index addresses the unit **`man8UnitOffset` away**, not this
        one, which is the whole point of a visibility set: standing in this
        unit, these are the meshes of the neighbors you can see.
        """
        _vis, _drawn, _offs, list_at, stride, mesh_at = self._geom
        out = {}
        for s in range(self.visible):
            if self.order == UNIT_MAJOR:
                o = PVS_AT + list_at + stride * entry + mesh_at + s
            else:
                o = PVS_AT + list_at + stride * s + mesh_at + entry
            if o >= len(self._blob):
                break
            v = self._blob[o]
            if v != PVS_NO_MESH:
                out[s] = v
        return out

    def __repr__(self):
        return ("UnitPVS(%s, %d visible materials, %d entries)"
                % (self.order, self.visible, len(self.entries())))


class SeekRecord(object):
    """One 16-byte entry of `mpaStreamSeekOffsets1P`."""

    __slots__ = ("index", "high_offset", "lod_offset", "high_size", "lod_size")

    def __init__(self, index, ho, lo, hs, ls):
        self.index = index
        self.high_offset = ho
        self.lod_offset = lo
        self.high_size = hs
        self.lod_size = ls

    def contiguous(self):
        """The law: a LOD unit immediately follows its own high-detail unit.

        Holds on 7,674 of 7,674 records across six versions and three titles.
        A reader that finds it false is looking at the wrong table.
        """
        return self.lod_offset == self.high_offset + self.high_size

    def __repr__(self):
        return "SeekRecord(%d, high +%d/%d, lod +%d/%d)" % (
            self.index, self.high_offset, self.high_size,
            self.lod_offset, self.lod_size)


#: `CGtTexture` opens with its `RwRaster` inline, so the raster's fields are at
#: the texture's own offset. The struct is **byte-identical to Burnout 2's**:
#: `cpPixels` +4, `palette` +8, width/height/depth +12/+16/+20, `cFormat` +35.
RASTER_PIXELS = 4
RASTER_PALETTE = 8
RASTER_WIDTH = 12
RASTER_FORMAT = 35

#: `CGtTexture.macName[32]` — the texture's own name, at +0xA8 of the 200-byte
#: PS2 record (`RwRaster` 52 + `_SkyRasterExt` 92 + `GtTextureExtTag` 56;
#: Criterion's debug types in the Revenge 2005-07-14 and Dominator 2007-01-31
#: PS2 prototypes, identical in both). **Decoded and measured, PS2 only**
#: (2026-10-24; re-run by `tests.test_gen2texturenames.RetailNameCensus`
#: on the retail builds): printable and
#: NUL-terminated on **150,587 of 150,587** track texture records of every
#: held Burnout 3, Revenge and Dominator PS2 `STATIC.DAT` (37 builds, retail,
#: prototype and demo), of which the three NTSC-U retail builds hold the
#: 18,166 of the reply's §5.1 (B3 9,240, Revenge 5,137, Dominator 3,789).
#: Field and first measurement: HeartWorthBreaking's format digest (register
#: S56) and our reply's §5.1. Xbox, Xbox 360 and PSP keep their names in
#: their own native records (`model.gen23raster`), so this offset is never
#: read there.
TEXTURE_NAME_AT = 0xA8
TEXTURE_NAME_BYTES = 32


def ps2_texture_name(blob, offset):
    """`macName` of the PS2 `CGtTexture` at `offset`, or None.

    None unless the 32 bytes hold a NUL and everything before it is
    printable ASCII and non-empty — the test every measured record passes, so
    a record that fails it is reported as unnamed rather than given a guess.
    """
    raw = blob[offset + TEXTURE_NAME_AT:
               offset + TEXTURE_NAME_AT + TEXTURE_NAME_BYTES]
    if len(raw) < TEXTURE_NAME_BYTES or b"\0" not in raw:
        return None
    name = raw.split(b"\0", 1)[0]
    if not name or not all(0x20 <= c < 0x7F for c in name):
        return None
    return name.decode("ascii")


class Texture(object):
    """One `CGtTexture` — an `RwRaster` and where its pixels are."""

    __slots__ = ("index", "offset", "width", "height", "depth", "stride",
                 "pixels", "palette", "format", "family", "be")

    #: Bits per texel a native record's format implies, for `depth`.
    NATIVE_DEPTH = {"DXT1": 4, "DXT2/3": 8, "DXT4/5": 8, "P8": 8,
                    "A8R8G8B8": 32,
                    "X8R8G8B8": 32, "8_8_8_8": 32, "8": 8, "T4": 4, "T8": 8,
                    "8888": 32}

    def __init__(self, index, offset, blob, be=False, native=False):
        """`native=True` lets a non-PS2 record speak for itself (below).

        **Opt-in, and only `Track` opts in.** `codecs.bgv.vehicle_texture`
        and every vehicle module that reads its result rely on this class
        reading the PS2 fields and nothing else — its contract is "None on
        Xbox and Xbox 360" — so a vehicle keeps exactly the old reading and
        `codecs.bgv` asks `model.gen23raster` itself for the native paint.
        """
        self.index = index
        self.offset = offset
        self.be = be
        e = ">" if be else "<"
        self.pixels, self.palette = struct.unpack_from(e + "2I", blob,
                                                       offset + RASTER_PIXELS)
        (self.width, self.height, self.depth,
         self.stride) = struct.unpack_from(e + "4i", blob, offset + RASTER_WIDTH)
        self.format = blob[offset + RASTER_FORMAT]
        # **Xbox, Xbox 360 and PSP serialize their own native record**, so the
        # PS2 `RwRaster` fields above are not theirs (an Xbox "width" is the
        # D3D format word). `model.gen23raster` recognizes the record and, when
        # it does, its own statement replaces the PS2 reading; a PS2 record is
        # recognised as none of them and keeps the fields above unchanged.
        self.family = None
        from . import gen23raster
        fam = gen23raster.family(blob, offset, be) if native else None
        if fam is not None:
            r = gen23raster.raster(blob, offset, be)
            self.family = fam
            self.width, self.height = r.width, r.height
            self.depth = self.NATIVE_DEPTH.get(r.format_label, 0)
            self.pixels = r.data_at - offset
            self.stride = 0
            # `cFormat` is a PS2 byte; a native record's mip state is its
            # own field, so `mipmapped` answers False rather than reading
            # an unrelated byte at +35.
            self.format = 0

    def ps2_name(self, blob):
        """`macName` (`ps2_texture_name`) — **the PS2 record only**.

        None for a native Xbox, Xbox 360 or PSP record, whose name is its own
        field (`model.gen23raster`), and for a big-endian blob, which no PS2
        file is. `blob` is the image the record lives in (`Track.static`).
        """
        if self.family is not None or self.be:
            return None
        return ps2_texture_name(blob, self.offset)

    @property
    def mipmapped(self):
        return bool(self.format & 0x80)

    @property
    def indexed(self):
        """A PS2 indexed raster. A native record answers False whatever its
        depth: a DXT1 block is 4 bits a texel and has no palette."""
        return self.family is None and self.depth in (4, 8)

    def rgba(self, blob, clut_offset=0):
        """RGBA bytes of level 0 — see `_ps2_rgba`; a native Xbox, Xbox 360
        or PSP record decodes through `model.gen23raster` instead, and one it
        refuses returns None like an undecodable PS2 record."""
        if self.family is not None:
            from . import gen23raster
            try:
                return gen23raster.rgba(blob, self.offset, self.be)[0]
            except gen23raster.RasterRefused:
                return None
        return self._ps2_rgba(blob, clut_offset)

    def ps2_rgba32(self, blob, clut_offset=0):
        """Level-zero RGBA bytes with the stored GS alpha, without scaling.

        Explicit PS2 indexed records only; native platform families and
        big-endian records return None. Intended for GS modulation/blending,
        where 128 is unity and 129..255 must remain distinct. `rgba()` keeps
        its display-alpha contract. No mip or framebuffer state is inferred.
        """
        if self.family is not None or self.be:
            return None
        return self._ps2_rgba(blob, clut_offset, native_alpha=True)

    def ps2_rgba32_levels(self, blob):
        """Owned raw-alpha mip images for five measured PS2 upload layouts.

        Reads original GIF IMAGE frames and validates their upload/binding
        templates. Small T4 levels retain storage width32 before cropping;
        no levels are generated or selected, and TEX1 bias stays caller state.
        Unsupported or malformed layouts raise ValueError, never a partial
        mip chain. Existing level-zero rgba/ps2_rgba32 contracts are unchanged.
        """
        return _ps2_native_mip_levels(self, blob)

    def _ps2_rgba(self, blob, clut_offset=0, *, native_alpha=False):
        """Decode to RGBA through `model.pixels`. **No new pixel code.**

        `clut_offset` is a byte displacement added to `palette`, and it is 0
        for every track texture. It exists because a Generation 2/3 *vehicle*
        stores several palettes behind one raster and the engine picks between
        them by moving the GS `CBP` register rather than by holding a second
        raster — so the same `CGtTexture` decodes to a red car or a blue one.
        The caller computes the displacement, because only the caller has the
        table that says which palettes exist; see `codecs.bgv.vehicle_palettes`
        and `GEN23_VEHICLE_TEXTURE_PROVENANCE.md` §3.

        `cpPixels` and `palette` are **relative to the `CGtTexture`**, not to
        the file. Settled by two independent oracles rather than by eye, the
        same pair Generation 0 used: the GS alpha invariant — a CLUT entry's
        alpha byte is 0..0x80 — rejects a file-relative palette on rasters
        where a texture-relative one passes; and mean adjacent-pixel
        difference, which measures whether the result looks like a painted
        texture at all, reads **4.05 to 13.40** texture-relative against
        **7.29 to 35.88** file-relative.

        The tell that file-relative is wrong is sharper than either number:
        several textures carry *identical* `cpPixels` and `palette` values, so
        a file-relative reading decodes them all to the same image.
        """
        from . import pixels as px
        po = self.offset + self.pixels
        if self.depth == 32 and self.width and self.height and not self.be:
            # The sky gradient of every held PS2 `ENVIRO.DAT`: 32x32 texels
            # uploaded as PSMCT32, so stored row by row with no palette.
            size = 4 * self.width * self.height
            if po + size > len(blob):
                return None
            out = bytearray(blob[po:po + size])
            if not native_alpha:
                out[3::4] = bytes(min(255, a * 2) for a in out[3::4])
            return bytes(out)
        if not self.indexed or not (self.width and self.height):
            return None
        ao = self.offset + self.palette + clut_offset
        entries = 256 if self.depth == 8 else 16
        if ao + 4 * entries > len(blob):
            return None
        try:
            idx = px.ps2_indices(blob, po, self.width, self.height, self.depth)
        except ValueError:
            return None
        pal = px.clut_rgba(blob, ao, entries, native_alpha=native_alpha)
        return px.indexed_to_rgba(idx, pal, self.width, self.height)

    def __repr__(self):
        return "Texture(%d, %dx%d @%dbpp%s)" % (
            self.index, self.width, self.height, self.depth,
            ", mipmapped" if self.mipmapped else "")


# Original prototype indexed raster upload families validated against native
# nearest fixed-LOD samples. Entries describe actual source DMA/GIF layouts,
# not a universal GS layout or permission to infer an absent mip chain.
# Frame rows: group, DBP, DBW, DPSM, destinationX/Y, width/height.
_PS2_MIP_UPLOADS = {
 (256,256,4): (5,(128,160,168,170,171,0),(
  (0,0,2,2,0,0,128,128),(1,128,1,2,0,0,64,64),
  (1,128,1,2,0,64,32,32),(1,128,1,2,32,64,16,16),
  (1,128,1,2,48,64,16,8),(1,128,1,2,48,72,16,4),
  (2,191,1,0,0,0,8,3))),
 (128,128,4): (4,(32,40,42,43,0,0),(
  (0,0,1,2,0,0,64,64),(0,0,1,2,0,64,32,32),
  (0,0,1,2,32,64,16,16),(0,0,1,2,48,64,16,8),
  (0,0,1,2,48,72,16,4),(1,63,1,0,0,0,8,3))),
 (256,128,4): (4,(64,80,88,90,0,0),(
  (0,0,2,2,0,0,128,64),(1,64,1,2,0,0,64,32),
  (1,64,1,2,0,32,32,16),(1,64,1,2,32,32,16,8),
  (1,64,1,2,48,32,16,4),(2,95,1,0,0,0,8,3))),
 (128,64,4): (3,(16,24,26,0,0,0),(
  (0,0,1,2,0,0,64,32),(0,0,1,2,0,32,32,16),
  (0,0,1,2,32,32,16,8),(0,0,1,2,48,32,16,4),
  (1,31,1,0,0,0,8,3))),
 (256,128,8): (4,(128,160,176,180,0,0),(
  (0,0,2,0,0,0,128,64),(1,128,1,0,0,0,64,32),
  (1,128,1,0,0,32,32,16),(1,128,1,0,32,32,16,8),
  (1,128,1,0,48,32,8,4),(1,128,1,0,48,48,16,16))),
}


def _ps2_native_mip_levels(texture, blob):
    from . import pixels as px
    if texture.family is not None or texture.be:
        raise ValueError('Owned mip upload decoding requires a PS2 raster')
    layout=_PS2_MIP_UPLOADS.get((texture.width,texture.height,texture.depth))
    if layout is None:raise ValueError('Unmeasured PS2 mip upload layout')
    try:blob=memoryview(blob).tobytes()
    except (TypeError,ValueError) as error:raise ValueError('PS2 mip decoding requires owned source bytes') from error
    o=texture.offset
    def words(at,fmt):
        size=struct.calcsize(fmt)
        if type(at) is not int or at<0 or at+size>len(blob):raise ValueError('PS2 mip record outside source span')
        return struct.unpack_from(fmt,blob,at)
    mx,bases,template=layout
    tex0=words(o+60,'<Q')[0]
    if ((tex0>>20)&63)!=(20 if texture.depth==4 else 19) or ((tex0>>26)&15)!=texture.width.bit_length()-1 or ((tex0>>30)&15)!=texture.height.bit_length()-1 or ((tex0>>14)&63)!=texture.width//64 or tex0&16383 or ((tex0>>51)&1023):
        raise ValueError('PS2 mip TEX0 does not match measured source raster')
    if words(o+74,'<B')[0]>>2!=mx:raise ValueError('PS2 mip count differs from measured layout')
    mipwords=words(o+76,'<2Q')
    expected_mipwords=tuple(sum((bases[i]|((2 if i<mx else 1)<<14))<<(slot*20) for slot,i in enumerate(range(start,start+3))) for start in (0,3))
    if mipwords!=expected_mipwords:raise ValueError('PS2 mip bindings differ from measured upload layout')
    count=words(o+256,'<I')[0]
    if count!=template[-1][0]+1:raise ValueError('PS2 mip DMA group count mismatch')
    frames=[];spans=[]
    for group in range(count):
        at=o+272+group*64;cnt=words(at,'<4I');ref=words(at+48,'<4I')
        if cnt[0]!=0x10000002 or cnt[3]!=0x50000002 or (ref[0]>>28)&7!=3 or ref[3]!=0x50000000|(ref[0]&65535) or words(at+16,'<2Q')!=(1|(1<<60),14):
            raise ValueError('PS2 mip DMA template mismatch')
        bitblt,register=words(at+32,'<2Q')
        if register!=0x50:raise ValueError('PS2 mip upload lacks BITBLTBUF')
        pos=o+ref[1];end=pos+(ref[0]&65535)*16
        if pos<o+272+count*64 or end>len(blob) or end<=pos or any(pos<b and end>a for a,b in spans):raise ValueError('PS2 mip DMA source span invalid or overlapping')
        spans.append((pos,end))
        while pos<end:
            if words(pos,'<2Q')!=(3|(1<<60),14):raise ValueError('PS2 mip frame lacks exact GIF A+D header')
            pairs=tuple(words(pos+16+i*16,'<2Q') for i in range(3))
            if tuple(r for v,r in pairs)!=(0x51,0x52,0x53) or pairs[2][0]!=0:raise ValueError('PS2 mip transfer register layout mismatch')
            image,regs=words(pos+64,'<2Q');size=(image&32767)*16
            if image>>58!=2 or regs or size<=0 or pos+80+size>end:raise ValueError('PS2 mip IMAGE payload outside frame')
            if len(frames)>=len(template):raise ValueError('Unexpected PS2 mip upload frame')
            gi,dbp,dbw,dpsm,x,y,w,h=template[len(frames)]
            if group!=gi or bitblt>>32!=dbp|(dbw<<16)|(dpsm<<24) or pairs[0][0]!=(x<<32)|(y<<48) or pairs[1][0]!=w|(h<<32) or size!=w*h*(2 if dpsm==2 else 4):
                raise ValueError('PS2 mip upload placement differs from measured binding template')
            frames.append((pos+80,size));pos+=80+size
        if pos!=end:raise ValueError('PS2 mip DMA frame extent mismatch')
    if len(frames)!=mx+2 or frames[0][0]!=o+texture.pixels or frames[-1][0]!=o+texture.palette or words(o+68,'<I')[0]!=(188 if texture.depth==8 else template[-1][1]):raise ValueError('PS2 mip pixel/CLUT ownership mismatch')
    palette=px.clut_rgba(blob,o+texture.palette,16 if texture.depth==4 else 256,native_alpha=True)
    output=[]
    for level,(at,size) in enumerate(frames[:-1]):
        width=texture.width>>level;height=texture.height>>level;storage_width=max(32,width) if texture.depth==4 else width
        raw=blob[at:at+size];indices=(px.unswizzle4 if texture.depth==4 else px.unswizzle8)(raw,storage_width,height)
        # Unlike tolerant preview reads, a source mip must own every sampled byte.
        offsets=px.ps2_page_offsets(storage_width,height)
        if max(offsets)>=size*(2 if texture.depth==4 else 1):raise ValueError('PS2 mip payload does not own its decoded storage footprint')
        rgba=px.indexed_to_rgba(indices,palette,storage_width,height)
        output.append(b''.join(rgba[y*storage_width*4:y*storage_width*4+width*4] for y in range(height)))
    return tuple(output)


#: `EB4TrackShader`, Criterion's own name for what a surface *is*. Both
#: Generation 3 debug witnesses declare exactly these eight, identically.
#: PS2 material property bit 0: a cut-out. The bit Xbox stores as 0x10.
PROPERTY_CUTOUT = 0x1

#: What every vertex of such a surface carries as alpha, of 128
#: (`Material.vertex_alpha`).
CUTOUT_VERTEX_ALPHA = 4

TRACK_SHADERS = ("eTS_Prelit", "eTS_Specular", "eTS_Reflective", "eTS_LineList",
                 "eTS_InstancedPrelit", "eTS_InstancedLit", "eTS_Water",
                 "eTS_Reflection")

#: **`meShaderID` is packed: the low three bits are the shader and bit 3 is a
#: flag.** Measured over **10,581 materials** across the Generation 2/3 PS2
#: corpus: the raw field takes the values 0..10 and nothing else, so `>> 3` is
#: only ever 0 or 1, and masking to three bits uses **all eight** declared
#: enumerators.
#:
#: The alternative reading — that the enum simply grew past eight on builds
#: with no witness — is **refuted on the one build that is both**. Revenge's
#: own debug build declares eight enumerators and Revenge's own `STATIC.DAT`
#: files (static versions 50 and 52) carry the values 8, 9 and 10. A field
#: cannot exceed its own build's declaration and still be a bare enum.
#:
#: Corroborated from a direction the mask was not derived from: `eTS_Reflection`
#: is the rarest shader under this reading — **2 of 10,581** — and reflection
#: is independently the rarest thing a track declares, `mn16NumReflection`
#: totaling 11 across 42 files against 483 backdrops.
#:
#: Bit 3 is **not named**. It is set on 7.27% of materials and nothing in
#: either witness declares it; calling it a flag is a description of the bits,
#: not a claim about its meaning.
SHADER_MASK = 7
SHADER_FLAG_SHIFT = 3


class Material(object):
    """One `CB4TrackMaterial` — a shader and the textures it cycles."""

    __slots__ = ("index", "offset", "shader", "specularity", "glossiness",
                 "texture_ptr", "current", "n_textures", "anim_rate",
                 "properties", "alpha_abcd", "alpha_fix", "test1", "native")

    def __init__(self, index, offset, blob, be=False, native=None):
        e = ">" if be else "<"
        self.index = index
        self.offset = offset
        self.shader = struct.unpack_from(e + "I", blob, offset)[0]
        self.specularity, self.glossiness = struct.unpack_from(e + "2f", blob,
                                                               offset + 4)
        # `mpapTextures` is **relative to this material's own record**, and it
        # is signed — see `Track.material_textures`, which does the resolving.
        self.texture_ptr = struct.unpack_from(e + "i", blob, offset + 12)[0]
        self.current = blob[offset + 16]
        self.n_textures = blob[offset + 17]
        self.anim_rate = struct.unpack_from(e + "f", blob, offset + 20)[0]
        #: `muTest1` — **the GS `TEST_1` register this material draws with**.
        #: Declared at +32 by both Generation 3 debug witnesses and read by
        #: nothing until 2026-08-09. See `alpha_test` and `depth_test`.
        self.test1 = struct.unpack_from(e + "I", blob, offset + 32)[0]
        self.properties = struct.unpack_from(e + "H", blob, offset + 36)[0]
        #: `mu8Alpha_1ABCD` and `mu8Alpha_1FIX` — **the GS `ALPHA_1` register
        #: this material draws with**, stored in the file and unread until now.
        self.alpha_abcd = blob[offset + 38]
        self.alpha_fix = blob[offset + 39]
        #: What an Xbox, Xbox 360, or PSP record states instead of those GS
        #: words (`gen2staticnative.material_state`), or None on PS2. There
        #: `test1` holds an opacity, the two alpha bytes are zero, and the
        #: shader numbers are another enumeration, so reading them as GS state
        #: called every cut-out opaque and 43 of 128 surfaces water.
        self.native = None
        if native:
            from . import gen2staticnative
            self.native = gen2staticnative.material_state(
                self.shader, self.properties,
                struct.unpack_from(e + "f", blob, offset + 32)[0], native)

    #: The two encodings that mean "no blending" **in this generation's
    #: corpus**. Measured over 6,974 materials: `0x64` with FIX 128 is
    #: `(Cs-Cd)*FIX+Cd` with FIX at unity, and `0x00` with FIX 0 is
    #: `(Cs-Cs)*As+Cs`. Both reduce to `Cs`, and between them they are
    #: **95.46%** of every material in the corpus.
    #:
    #: **Kept as the measurement it is, and no longer used as the test.** A
    #: table of observed encodings is a fact about a corpus, and Generation 1's
    #: is different: over 22,262 retail PS2 materials `(0x00, 0)` **does not
    #: occur at all** and `(0xA8, 128)` does — plain `Cs * FIX` at unity,
    #: which reduces to the source color and which this table calls a blend.
    #: `model.gsstate.reduces_to_source` derives the answer from the blend
    #: equation instead, which is a fact about the hardware and therefore
    #: transfers. Verified to reclassify **0 of 421** held Generation 2/3
    #: materials, so this is a generalization and not a behavior change.
    OPAQUE_ALPHA = ((0x64, 128), (0x00, 0))

    @property
    def opaque(self):
        """Does this material's own `ALPHA_1` reduce to the source color?

        Derived from the register, never from the shader: `eTS_Prelit` is
        mostly opaque and 189 of its materials blend, so a rule keyed on the
        shader would be wrong 189 times.
        """
        if getattr(self, "native", None) is not None:
            return self.native.transparency != "BLEND"
        return gsstate.reduces_to_source(
            self.alpha_abcd | (self.alpha_fix << 32))

    @property
    def alpha_blend(self):
        """`(A, B, C, D, FIX)` — the GS blend equation `(A-B)*C+D`.

        Fields in the register's own order: `A` is bits 0–1, `B` 2–3, `C` 4–5,
        `D` 6-7. Returned raw rather than named, because naming an operand
        combination this reader has not seen would be inventing a blend mode.
        """
        a = self.alpha_abcd
        return (a & 3, (a >> 2) & 3, (a >> 4) & 3, (a >> 6) & 3, self.alpha_fix)

    #: The GS register vocabularies. **Owned by `model.gsstate`** — these are
    #: the console's bit layout, not this generation's, and Generation 1
    #: serializes the identical registers as `PSSMaterial.mlAlpha1`/`mlTest1`.
    #: Restating them here is how the two copies would drift.
    ALPHA_TESTS = gsstate.ALPHA_TESTS
    #: `ZTST` — the GS depth-test comparison. Two bits, four values.
    DEPTH_TESTS = gsstate.DEPTH_TESTS
    #: The comparisons that make an alpha test a **cut-out**. `ALWAYS` and
    #: `NEVER` are not tests, and the four equality/less forms do not occur:
    #: measured over 24,622 Generation 2/3 PS2 retail materials, `ATST` takes
    #: exactly three values — `ALWAYS`, `GREATER` and `GEQUAL`.
    CUTOUT_TESTS = ("GEQUAL", "GREATER", "NOTEQUAL")

    @property
    def alpha_test(self):
        """`(enabled, comparison, reference)` from `muTest1`.

        The GS `TEST` register packs `ATE` in bit 0, `ATST` in 1–3 and the
        8-bit `AREF` in 4-11. **The reference is 0 on every one of 24,622
        Generation 2/3 PS2 retail materials measured**, and the comparison is
        `GREATER` on 29.50% of them — so the engine's cut-out rule is *"draw
        any texel whose alpha is not zero"*, not the half-way cutoff a viewer
        defaults to. See `srcsdk.model.gltf.ALPHA_CUTOFF`.
        """
        return (bool(self.test1 & 1),
                self.ALPHA_TESTS[(self.test1 >> 1) & 7],
                (self.test1 >> 4) & 0xFF)

    @property
    def depth_test(self):
        """`(enabled, comparison)` from `muTest1` bits 16-18.

        Measured invariant, and recorded because it is the answer to *"does
        this engine vary its depth state per material?"*: **`ZTE` is 1 and
        `ZTST` is `GEQUAL` on 24,622 of 24,622**. There is no per-material
        depth behavior for an exporter to lose.
        """
        return (bool((self.test1 >> 16) & 1),
                self.DEPTH_TESTS[(self.test1 >> 17) & 3])

    @property
    def transparency(self):
        """What this material *declares* it is: `"OPAQUE"`, `"MASK"`, `"BLEND"`.

        **The engine states this and the SDK used to guess it.** Deriving it
        from the raster's alpha histogram — *"mostly binary, so a cut-out"* --
        disagrees with the declaration on **39.25% of 12,865 materials**: 2,800
        solid surfaces exported translucent, 648 solid surfaces exported with
        holes punched in them, 279 cut-outs exported as opaque rectangles and
        1,323 cut-outs exported as graded blends. A histogram measures the
        *picture*; these two registers are the *draw*.

        The order is the hardware's own pipeline. `ALPHA_1` runs after the
        alpha test, so a material that blends is `BLEND` whatever its test says
        -- and that is exact rather than a preference, because `AREF` is 0, so
        the only texels the test removes are the ones a blend already
        contributes nothing for.
        """
        if getattr(self, "native", None) is not None:
            return self.native.transparency
        if not self.opaque:
            return "BLEND"
        enabled, compare, _ref = self.alpha_test
        return "MASK" if enabled and compare in self.CUTOUT_TESTS else "OPAQUE"

    @property
    def alpha_cutoff(self):
        """The cut-off as a 0..1 fraction, in glTF's `>=` sense, or `None`.

        The GS tests `alpha > AREF` and glTF tests `alpha >= alphaCutoff`, so
        the exact translation of `GREATER` is the next representable step:
        `(AREF + 1) / 255`. With the measured `AREF == 0` that is `1/255`,
        which keeps every texel the engine draws and discards exactly the fully
        transparent ones. `GEQUAL` needs no step.

        **A cut-out is stricter than its register, by its vertex alpha.** The
        GS tests `At * Af >> 7`, and a cut-out's vertices carry `Af` 4
        (`vertex_alpha`), so `> 0` passes from a texel alpha of 32 of 128 up,
        which decodes to 64 of 255: the 0x40 the Xbox and Xbox 360 executables
        set for the same materials. Read as 1/255, the 119 cut-out pictures
        whose clear part is stored as alpha 1 and not 0 (retail NTSC-U:
        Burnout 3 70 of 791, Revenge 24 of 371, Dominator 25 of 277) drew as
        solid sheets, a black chain-link fence among them.
        """
        if getattr(self, "native", None) is not None:
            return self.native.cutoff
        enabled, compare, ref = self.alpha_test
        if not enabled or compare not in self.CUTOUT_TESTS:
            return None
        least = ref + (0 if compare == "GEQUAL" else 1)
        if self.vertex_alpha == CUTOUT_VERTEX_ALPHA:
            return min(255, 2 * -(-least * 128 // CUTOUT_VERTEX_ALPHA)) / 255.0
        return least / 255.0

    @property
    def vertex_alpha(self):
        """The alpha a PS2 surface's vertices are drawn with, or `None` off PS2.

        *Decoded* over the 833 PS2 tracks with a streamed world: property bit
        0, the cut-out, has 4 on every vertex, blended or not, and any other
        blended surface has `ALPHA_1`'s own `FIX`, its opacity. Instances
        store no vertex color, and the same 4 is *inferred* for them from
        their Xbox twins.

        **The specular shader's cut-outs store 128 and are drawn with 4 too**
        (T537). Its microprogram, `G3_Gen_ADC_S` (0x46EE80 in the Revenge
        prototype of 2005-07-14), replaces the stored alpha by the strength of
        the highlight, and by the `x` of quadword 1009 where that is stronger
        (`MAXx vf25, vf25, vf26x`). `CB4TrackRenderer::ReallySetMaterial`
        puts 4.0 there for `eTS_Specular` alone (0x142AB8), and the retail
        programs of Burnout 3, Revenge, and Dominator do the same. In a
        highlight more of the picture passes; a view without one has 4.
        """
        if self.native is not None:
            return None
        if self.properties & PROPERTY_CUTOUT:
            return CUTOUT_VERTEX_ALPHA
        return None if self.opaque else self.alpha_fix

    @property
    def opacity(self):
        """A blended surface's own opacity in 0..128, or `None` for unity.

        `ALPHA_1.FIX` on PS2, the f32 at +32 times 128 and cut to a whole
        number elsewhere, which is how PS2's was made: 0.35 is its 44. A line
        list's is not one: its equation subtracts, and the field is 128 on PS2
        and 0 elsewhere.
        """
        if self.opaque or self.shader_name == "eTS_LineList":
            return None
        value = (self.alpha_fix if self.native is None
                 else int(self.native.opacity * 128.0))
        return value if 0 <= value < 128 else None

    @property
    def shader_id(self):
        """The `EB4TrackShader` this material draws with. See `SHADER_MASK`."""
        if self.native is not None:
            return self.native.shader
        return self.shader & SHADER_MASK

    @property
    def shader_name(self):
        """Criterion's own name for this surface, or a stated fallback."""
        i = self.shader_id
        return TRACK_SHADERS[i] if i < len(TRACK_SHADERS) else "shader %d" % i

    @property
    def shader_flag(self):
        """The bit above the shader. Measured, unnamed — see `SHADER_MASK`."""
        if self.native is not None:
            return 0                       # a PS2 packing, not theirs
        return self.shader >> SHADER_FLAG_SHIFT

    @property
    def animated(self):
        """More than one texture means the material cycles through them.

        `mn8NumTextures` with `mrAnimRate` and `mn8TexAnimDirection` is the
        mechanism `mn16NumAnimatedMaterials` in the header counts.
        """
        return self.n_textures > 1

    def __repr__(self):
        return "Material(%d, shader %d, %d texture%s)" % (
            self.index, self.shader, self.n_textures,
            "s" if self.n_textures != 1 else "")


#: `CB4StaticTrackInstance`, from `CB4StaticTrackData.mpaInstances`. Criterion's
#: own declaration, identical in both Generation 3 debug witnesses — same field
#: names, same offsets, same `sizeof`, one content hash, no inheritance and no
#: variation across static versions 33, 38, 39, 50, 52 and 62. **The record never
#: versioned**; the container around it did.
INSTANCE_RECORD = 80
INSTANCE_BOX = 0            # two RwV4d, max then min
INSTANCE_MESH = 32          # mMesh / mFarLodMesh / mEnvMapLodMesh, 8 bytes each
INSTANCE_MATERIAL = 56      # mn16MaterialUsed, and the two LOD material slots
INSTANCE_FLAGS = 62
INSTANCE_DISTANCES = 64     # mrLodSwitchDistance, mrStopDrawDistance, mrRotateSpeed


class StaticInstance(object):
    """One `CB4StaticTrackInstance` — **which material a resident instance draws
    with**, and at what distance it stops drawing.

    Recovered in T258/T259 and validated in T261 against six invariants over
    every PS2 `STATIC.DAT` in the corpus. `mn16MaterialUsed` is an `int16` at
    +56 indexing `Track.materials()` directly; the two LOD slots accept `-1`
    for "no separate material" and that value occurs.

    **`mMesh`, `mFarLodMesh` and `mEnvMapLodMesh` are `CB4InstanceMesh` by
    value** — `{mpRenderDataFirst, mpRenderDataRest}`, the same pair
    `CB4TrackMesh` carries — and each pointer is relative to **its own
    member's address**, `instance + 32 + 8 * slot`. On that base the first word
    lands on a DMA `ret` tag on **223 of 223** non-null slots across Burnout 3,
    Revenge and Dominator; against the file base it scores 5.5-13.7%, which is
    what chance looks like.

    **T262 measured "record-relative: 0 of 49" and was right about the base it
    tried.** It resolved against the *instance record's* start; the engine's
    convention is that a pointer inside a serialized sub-record is relative to
    **that sub-record**, so the base is 32 or 40 or 48 bytes further on. The
    same idiom already governs `CB4TrackMaterial.mpapTextures` ("relative to
    this material's own record"), `CB4TrackMesh.mpRenderDataFirst` (T245) and
    `CB4InstanceManager`'s two arrays — four independent confirmations of one
    rule. `Track.instance_meshes` resolves them.

    **And this is not the streamed world's binding.** A PS2 track carries at
    most **81** instances (mean 34.0 over 1,006 files) against two to four
    *thousand* `CB4TrackMesh` records in its `STREAMED.DAT`. Those meshes carry
    no material index at all — see `TrackMesh` — so texturing the streamed
    world is a different, unsolved join (**T263**).
    """

    __slots__ = ("index", "offset", "box", "mesh", "far_lod_mesh",
                 "env_map_lod_mesh", "material", "far_material", "env_material",
                 "flags", "lod_switch", "stop_draw", "rotate_speed")

    def __init__(self, index, offset, blob, be=False):
        e = ">" if be else "<"
        self.index = index
        self.offset = offset
        self.box = struct.unpack_from(e + "8f", blob, offset + INSTANCE_BOX)
        self.mesh = struct.unpack_from(e + "2I", blob, offset + INSTANCE_MESH)
        self.far_lod_mesh = struct.unpack_from(e + "2I", blob,
                                               offset + INSTANCE_MESH + 8)
        self.env_map_lod_mesh = struct.unpack_from(e + "2I", blob,
                                                   offset + INSTANCE_MESH + 16)
        (self.material, self.far_material, self.env_material,
         self.flags) = struct.unpack_from(e + "4h", blob,
                                          offset + INSTANCE_MATERIAL)
        (self.lod_switch, self.stop_draw,
         self.rotate_speed) = struct.unpack_from(e + "3f", blob,
                                                 offset + INSTANCE_DISTANCES)

    def binds(self, n_materials):
        """Does this record satisfy the five exact invariants?

        `lod <= stop` is deliberately **not** among them: it fails on 12 of
        27,715 PS2 instances and those are content, not layout — an instance
        whose LOD switch exceeds its stop-draw distance simply never shows its
        far LOD. Folding a content exception into a layout test is how a real
        record comes to be reported as unreadable.
        """
        return (0 <= self.material < n_materials
                and -1 <= self.far_material < n_materials
                and -1 <= self.env_material < n_materials
                and self.lod_switch == self.lod_switch
                and self.lod_switch >= 0
                and self.stop_draw == self.stop_draw
                and self.stop_draw >= 0)

    #: The three `CB4InstanceMesh` slots, in the record's own order. The names
    #: are Criterion's; `near` is what the engine draws inside
    #: `mrLodSwitchDistance` and is the only one this reader places.
    MESH_SLOTS = ("near", "far", "envmap")

    def mesh_slot(self, slot):
        """`(first, rest, base)` for one `CB4InstanceMesh`, or `None`.

        `base` is the member's own address, which is what the two words are
        relative to — see the class docstring.
        """
        pair = (self.mesh, self.far_lod_mesh, self.env_map_lod_mesh)[slot]
        if not pair[0]:
            return None
        return (pair[0], pair[1], self.offset + INSTANCE_MESH + 8 * slot)

    def __repr__(self):
        return ("StaticInstance(%d, material %d, LOD %.0f/%.0f)"
                % (self.index, self.material, self.lod_switch, self.stop_draw))


#: `CB4StaticTrackData` declares **five** renderable arrays and this reader used
#: to read one. These are the other four — `(count offset, pointer offset)` --
#: all below +56, which is the region every known header layout shares, so they
#: are readable on a version whose *tail* this reader refuses.
#:
#: All four hold `CB4BackdropObject`: the four members share one element type in
#: both debug witnesses (2669 on Revenge, 8941 on Dominator — type ids are
#: per-build). **So one record solves four subsystems**, which is why they are
#: one table here rather than four readers.
RESIDENT_ARRAYS = (("backdrop", 28, 36), ("chevron", 30, 40),
                   ("water", 32, 44), ("reflection", 34, 48))

#: `CB4BackdropObject` — `{mnNumSubObjects:u16, pad1:u16, mpaSubObjects}`.
BACKDROP_RECORD = 8

#: `CB4StaticTrackObject`, the element of `mpaSubObjects`. Criterion's
#: declaration, identical in both witnesses:
#:
#:     +0   mBoundingBox           64 bytes
#:     +64  mRenderObject          CB4TrackRenderObject, by value
#:     +72  mpan16MaterialsUsed
#:     +76  mpCollisionGeometry
TRACK_OBJECT_RECORD = 80
OBJECT_BOX = 0
OBJECT_RENDER = 64
OBJECT_MATERIALS = 72
OBJECT_COLLISION = 76


class StaticTrackObject(object):
    """One `CB4StaticTrackObject` — a resident renderable that is not a prop.

    Reached from `CB4StaticTrackData`'s four `CB4BackdropObject` arrays:
    backdrops, chevrons, water and reflection planes. **This is the array that
    was being looked for through the wrong join.** *"`eTS_Water` is declared and
    no mesh draws it"* was filed as an instance-path problem; water is its own
    resident array, so the streamed PVS material->mesh join could never have
    found it. Ask *which array declares this?* before asking *why does the join
    fail?*

    Three pointer bases, each measured over every PS2 `STATIC.DAT` in the
    corpus (66 tracks, 1,231 `CB4BackdropObject`, 6,169 objects, 7,626 meshes):

    * `CB4BackdropObject.mpaSubObjects` is relative to **its own record**, the
      convention this format family now has six confirmations of. Record 0 is
      at the array base, so only records 1 and later distinguish it — and they
      do, decisively: on the record base every mesh below resolves and on the
      array base none of them does.
    * `mRenderObject.mpaMeshes` is relative to **its own member**, `object+64`.
      Every `CB4TrackMesh` it reaches has `mpRenderDataFirst` landing on a DMA
      `ret` tag — **7,626 of 7,626**. A base wrong by any amount fails all of
      them at once.
    * `mpan16MaterialsUsed` is anchored differently on either side of a version
      boundary, and is **solved per record rather than branched** — see
      `material_array`.

    **`mRenderObject` is `CB4TrackRenderObject`, the same 8-byte
    `{mn16NumMeshes, mpaMeshes}` a streaming unit carries at +80**, and that is
    a second witness for a rule this module had only one reading of. On a unit
    "relative to the member" and "the array begins at `sizeof(
    CB4StreamedTrackHighData)`, 80 bytes past the pointer" are numerically the
    same answer, so neither could be preferred. Here the member sits at +64 in
    an 80-byte record, the two readings differ by 16, and the measurement picks
    the member. `MESH_ARRAY_PREFIX`'s note is not contradicted — it agrees on
    the unit — but the rule that explains both witnesses is member-relative.

    **`mpCollisionGeometry` is 0 on 6,169 of 6,169.** A negative result,
    recorded so nobody looks for backdrop collision twice: these objects are
    scenery the car cannot touch.

    Geometry is world-space. Every decoded vertex lies inside *both* this
    record's `mBoundingBox` and its own `CB4TrackMesh` box — 1,210,793 of
    1,210,793 — so a resident object is drawn where it is and carries no
    placement transform. That is the opposite of an instance, which is a mesh
    plus N transforms.
    """

    __slots__ = ("kind", "backdrop", "index", "offset", "owner",
                 "box_floats", "n_meshes", "mesh_ptr", "material_ptr",
                 "collision_ptr")

    def __init__(self, kind, backdrop, index, offset, owner, blob, be=False):
        e = ">" if be else "<"
        self.kind = kind
        self.backdrop = backdrop
        self.index = index
        self.offset = offset
        self.owner = owner          # the CB4BackdropObject record's offset
        self.box_floats = struct.unpack_from(e + "16f", blob,
                                             offset + OBJECT_BOX)
        self.n_meshes, self.mesh_ptr = struct.unpack_from(
            e + "2I", blob, offset + OBJECT_RENDER)
        self.material_ptr = _u32(blob, offset + OBJECT_MATERIALS, be)
        self.collision_ptr = _u32(blob, offset + OBJECT_COLLISION, be)

    @property
    def label(self):
        return "%s%d/%d" % (self.kind, self.backdrop, self.index)

    @property
    def mesh_array(self):
        """Where this object's `CB4TrackMesh` array starts."""
        return self.offset + OBJECT_RENDER + self.mesh_ptr

    def box(self):
        """`(origin, edge0, edge1, edge2)` — the same shape `TrackMesh.box`
        returns, so `aabb` and the inside-the-box oracle are shared."""
        f = self.box_floats
        return ((f[12], f[13], f[14]), (f[0], f[1], f[2]),
                (f[4], f[5], f[6]), (f[8], f[9], f[10]))

    aabb = TrackMesh.aabb

    #: The material array is `mn16NumMeshes` `RwUInt16`, one per mesh, and the
    #: `CB4TrackMesh` array begins at the next 16-byte boundary after it.
    #: **Exact on 6,169 of 6,169 objects**, including the eleven with more than
    #: eight meshes, which is what distinguishes this law from "the gap is 16".
    MATERIAL_ALIGN = 16

    #: A `mn16NumMeshes` this reader can believe, before any law is applied.
    #: The corpus maximum on PS2 is 25; a platform whose record is not this one
    #: reads four-billion-ish here, and `material_array`'s bounds check would
    #: then be doing the refusing for the wrong reason.
    BELIEVABLE_MESHES = 512

    def reads(self, blob):
        """Does this record satisfy the law that says it *is* this record?

        **The gate, and it is the same shape as `StaticInstance.binds`.** The
        material array's padded end landing exactly on the mesh array is a
        three-field agreement — `mn16NumMeshes`, `mpaMeshes` and
        `mpan16MaterialsUsed` — that a different platform's layout cannot
        satisfy by accident.

        Measured: **6,169 of 6,169** PS2 objects pass; **0 of 3,703** Xbox
        objects do. Ungated, Xbox's `STATIC.DAT` read at these offsets declares
        **4,151,730,502,782** meshes, 2,505 non-null collision pointers and
        9,446 vertices outside their own boxes — noise wearing a census's
        clothes. Xbox's record layout is unsolved and deliberately unguessed,
        exactly as its instance manager's offset is (T260).
        """
        return (0 < self.n_meshes <= self.BELIEVABLE_MESHES
                and self.material_array(blob) is not None)

    def material_array(self, blob):
        """Absolute offset of `mpan16MaterialsUsed`, or `None`.

        **Solved per record rather than branched on the version**, and the
        difference matters. Measured, the anchor moved between static version
        39 and version 52:

            v39  relative to the CB4BackdropObject record   2,255 of 2,255
            v52  relative to the CB4StaticTrackObject       1,422 of 1,422
            v62  relative to the CB4StaticTrackObject       2,492 of 2,492

        A version table would be right about the three versions the corpus
        holds and silent about 40–51, which no file here covers. The file
        states a law instead: whichever anchor puts the array's padded end
        exactly on the mesh array is the anchor. Neither satisfying it is a
        **refusal**, not a fallback — reading a material index out of a
        payload would name a surface after the wrong texture, which is worse
        than naming none.
        """
        want = self.mesh_array
        pad = self.MATERIAL_ALIGN * (
            (2 * max(self.n_meshes, 0) + self.MATERIAL_ALIGN - 1)
            // self.MATERIAL_ALIGN)
        for anchor in (self.owner, self.offset):
            a = anchor + self.material_ptr
            if a >= 0 and want - a == pad and a + 2 * self.n_meshes <= len(blob):
                return a
        return None

    def __repr__(self):
        return "StaticTrackObject(%s, %d mesh%s)" % (
            self.label, self.n_meshes, "" if self.n_meshes == 1 else "es")


#: `CB4StaticPropGeometry`, from `CB4StaticTrackData.mpaPropGeometry`.
#: 80 bytes, identical in both witnesses.
PROP_GEOMETRY_RECORD = 80
PROP_BOX = 16               # RwV4d max then min, the CB4StaticTrackInstance shape
PROP_MESH1 = 48
PROP_MESH2 = 52
PROP_PIECES = 56            # mpa3DParticleMeshes
PROP_PIVOTS = 60            # mpa3DParticlePivotPoints
PROP_MATERIAL = 68          # mn16MaterialUsed, then far-LOD and env-map slots
PROP_PIECE_COUNT = 78       # mu8Num3DParticleMeshes

#: Where the prop header sits. `mpaPropGeometry` +60 and `mnNumPropTypes` +64
#: are declared at these offsets by **both** Generation 3 witnesses, and the
#: version that has neither — Burnout 3 v39 — reads five words here as
#: `(pointer, count, pointer, pointer, pointer)` where Revenge and Dominator
#: have `(pointer, count, int, int, pointer)`. That is a **different field
#: set**, not a different offset, and `model.gen2b3props` reads v39's.
#: `PROP_MIN_VERSION` is the oldest version measured (none of 40 to 49 is
#: held). It was 52 until 2026-12-23, so the 44 Revenge PS2 tracks of version
#: 50, its June and July 2005 demos and prototype, drew no prop: read here,
#: their 1,008 types all decode, 0 of 78,686 vertices leave their type's box,
#: and all 19,615 copies in their `PROPINST.DAT` name a type that exists.
PROP_GEOMETRY_PTR = 60
PROP_TYPE_COUNT = 64
PROP_MIN_VERSION = 50

#: The newest Burnout 3 static version held (33 to 39 occur; Revenge starts at
#: 50). The same bound as `model.gen2b3props.MAX_VERSION` (49), and
#: `Track._layout` uses it to tell Burnout 3's 96-byte header from Revenge
#: v50's.
B3_MAX_STATIC_VERSION = 49


class PropGeometry(object):
    """One `CB4StaticPropGeometry` — breakable scenery's geometry and material.

    **A prop is not an instance and not a backdrop.** It has mass, a score and
    prop *states* (`CB4PropType.maPropStates`); the game knocks it over. This
    record is the geometry side of it, and it lives in `STATIC.DAT` beside the
    other resident arrays.

    `mpaMesh1` is **relative to this record** and addresses a `CB4InstanceMesh`
    -- the `{mpRenderDataFirst, mpRenderDataRest}` pair, whose first word is in
    turn relative to the pair. Measured over 48 Revenge and Dominator tracks:
    **900 of 900** prop types resolve a chunk, 85,026 vertices and 55,240
    triangles decode, and **0** vertices fall outside the record's own `mBox`.
    Against the member, the array or the file the same reading scores 128, 16
    and 2.

    **`mpaMesh1` and `mpaMesh2` are two pairs each, near then far, and the
    second is the broken shape** (2026-12-23). What lies 16 bytes after
    `mpaMesh2` is the next member's array, `mpa3DParticleMeshes`: the debris,
    `mu8Num3DParticleMeshes` pairs long, with one pivot point (a quadword) per
    piece at `mpa3DParticlePivotPoints`. *Superseded, kept:* "`mpaMesh2` is
    left unread … an *array* whose leading entries are null … The length is
    what is missing" (T307); the null pairs were types with no broken shape.

    **Nothing here is placed.** A prop's transform is `CB4PropInstance.
    mu16MatrixIndex` into `CB4TrackPropData.mpaPropMatrices`, in the sibling
    `PROPINST.DAT` (`model.props`), and `knowledge.resolve.gen2_track_props`
    joins the two. *Superseded, kept:* "lives in the streamed half and is not
    located".
    """

    __slots__ = ("index", "offset", "box", "mesh1_ptr", "mesh2_ptr",
                 "material", "far_material", "env_material", "pieces_ptr",
                 "pivots_ptr", "n_pieces")

    def __init__(self, index, offset, blob, be=False):
        e = ">" if be else "<"
        self.index = index
        self.offset = offset
        self.pieces_ptr = _u32(blob, offset + PROP_PIECES, be)
        self.pivots_ptr = _u32(blob, offset + PROP_PIVOTS, be)
        self.n_pieces = blob[offset + PROP_PIECE_COUNT]
        self.box = struct.unpack_from(e + "8f", blob, offset + PROP_BOX)
        self.mesh1_ptr = _u32(blob, offset + PROP_MESH1, be)
        self.mesh2_ptr = _u32(blob, offset + PROP_MESH2, be)
        (self.material, self.far_material,
         self.env_material) = struct.unpack_from(e + "3H", blob,
                                                 offset + PROP_MATERIAL)

    def aabb(self):
        """`(low, high)` from `mBox`, which stores **max then min**."""
        return (self.box[4:7], self.box[0:3])

    def __repr__(self):
        return "PropGeometry(%d, material %d)" % (self.index, self.material)


class _StaticHost(object):
    """Enough of a `Unit` for `TrackMesh` to walk a chunk in `STATIC.DAT`.

    **A duck-type rather than a second chunk resolver.** `Unit._chunk` and
    `Unit.is_render_chain` encode the two structural conditions a PS2 render
    chunk must satisfy — a DMA `ret` tag, and a first `UNPACK` to VU address 0
    at 32-bit width — plus the measurement behind each. Copying them here so
    an instance could be read out of the resident half would give one fact two
    owners, and the copy is exactly the kind that goes stale: the *last* edit
    to `is_render_chain` was a Burnout 3 habit being corrected against Revenge,
    and a second copy would still be wrong.

    So this exposes `blob`, `be` and `index`, and `TrackMesh` cannot tell the
    difference. `array_base` is `None` because there is no `CB4TrackMesh` array
    behind an instance — `TrackMesh.box()` is the only user and an instance
    carries its own `mBox`, so `instance_box()` answers instead.
    """

    __slots__ = ("blob", "be", "index", "array_base")

    def __init__(self, blob, be, index):
        self.blob = blob
        self.be = be
        self.index = index
        self.array_base = None

    _chunk = Unit._chunk
    is_render_chain = Unit.is_render_chain


class StreamedFile(object):
    """A `STREAMED.DAT` read **without** its `STATIC.DAT`.

    The units tile the container exactly: every unit declares `muDataSize` at
    +8 and the next begins where it ends. Measured on **414 of 414** non-empty
    files across four titles and four platforms — 40,208 units, 0 failures --
    which is what makes this reader self-sufficient.

    That matters more than it looks. The static header has seven layouts and a
    symbol witness for two, so `Track` refuses PSP and Xbox 360; the streamed
    container needs no header knowledge at all and reads **every** platform.
    A codec built on this can therefore open files the static codec cannot.
    """

    #: Every unit's size is a multiple of this on every file measured. A walk
    #: that finds otherwise has lost alignment and must stop rather than
    #: resynchronize — a mis-tiled walk yields plausible-looking noise.
    ALIGN = 2048

    def __init__(self, blob, be=None):
        self.blob = blob
        if be is None:
            be = len(blob) >= 4 and struct.unpack_from("<I", blob, 0)[0] > 0xFFFF
        self.be = be
        self.offsets = self._tile()

    def _tile(self):
        out = []
        off = 0
        n = len(self.blob)
        while off + 96 <= n:
            state = _u32(self.blob, off, self.be)
            size = _u32(self.blob, off + 8, self.be)
            if state not in (0, 1, 2) or not size or size % self.ALIGN \
                    or off + size > n:
                break
            out.append((off, size))
            off += size
        self.tiles = (off == n and bool(out))
        #: Where the unit the file ends in would end; 0 where the walk ended
        #: with the file, or met something that is no unit.
        self.ends_at = 0
        if out and off < n:
            if off + 96 > n:
                self.ends_at = off + self.ALIGN
            elif state in (0, 1, 2) and size and not size % self.ALIGN:
                self.ends_at = off + size
        return out

    @property
    def cut_short(self):
        """`(bytes it should hold at least, bytes held)` of a cut file, or None."""
        return (self.ends_at, len(self.blob)) if self.ends_at else None


    #: **The discriminator has no gray zone, and that is measured.** Across the
    #: corpus the fraction of declared `CB4TrackMesh` records that resolve to a
    #: PS2 render chunk is:
    #:
    #:     PS2        49 files   min = median = max = 1.00000   115,578 meshes
    #:     PSP        25 files   2 of 895,008                   0.0000022
    #:     Xbox       17 files   0                              0
    #:     Xbox 360    6 files   0                              0
    #:
    #: So any threshold between 0.001 and 0.999 gives the same answer on every
    #: file measured. Half is chosen because it cannot be mistaken for a tuned
    #: value; the PSP survivors are the coincidences `POSITION_VU_ADDRESS`
    #: already documents.
    DMA_PAYLOAD_SHARE = 0.5

    @property
    def carries_dma_payload(self):
        """Is the render payload the recorded DMA chain this reader decodes?

        **This is a property of the file, and it decides severity, not a
        platform name.** A PSP or Xbox `STREAMED.DAT` is a valid file whose
        payload this reader does not decode; reporting that as a warning about
        the file was the single largest source of false alarms in the codec --
        60 of the 72 issues raised across a 120-file sweep, every one of them
        on a platform where nothing is wrong.

        Answered once: the file does not change, and every unit's role asks.
        On a PSP track of 118 hulls the repeats were 40 of 64 seconds of a
        profiled opening.
        """
        if getattr(self, "_dma_payload", "?") == "?":
            self._dma_payload = self._resolves_dma_payload()
        return self._dma_payload

    def _resolves_dma_payload(self):
        declared = resolved = 0
        for i in range(len(self.offsets)):
            u = self._raw_unit(i)
            declared += max(u.n_meshes, 0)
            resolved += len(u.meshes)
        if not declared:
            return None                    # nothing declares a mesh: no evidence
        return (resolved / float(declared)) >= self.DMA_PAYLOAD_SHARE

    @property
    def high_base(self):
        """`sizeof(CB4StreamedTrackHighData)` for this file, or `None`.

        Derived, not declared: the high-detail units all share one mesh-array
        base and the LOD units do not, so the base that both repeats *and* is a
        size a symbol witness covers is the file's. Returning `None` rather
        than the most common value is deliberate — on a platform whose payload
        this reader does not decode, "the most common base" is still a number.
        """
        if getattr(self, "_high_base", "?") != "?":
            return self._high_base
        seen = {}
        declared = {}
        for i in range(len(self.offsets)):
            b = self._raw_unit(i).array_base
            seen[b] = seen.get(b, 0) + 1
            if b in PVS_LAYOUTS:
                declared[b] = declared.get(b, 0) + 1
        if declared:
            self._high_base = max(declared, key=declared.get)
        elif self.carries_dma_payload and seen:
            # **A solved layout needs a high-detail base too.** Restricting
            # this to sizes a symbol witness covers was right while nothing
            # could read the others; now that `solve_pvs` can, the guard that
            # matters is whether this reader decodes the payload at all --
            # which is exactly `carries_dma_payload`, and it has no gray zone.
            self._high_base = max(seen, key=seen.get)
        else:
            self._high_base = None
        return self._high_base

    def places(self):
        """Each hull of the track once (`gen2scenery.Place`)."""
        if getattr(self, "_places", None) is None:
            from . import gen2scenery
            self._places = gen2scenery.places(self)
        return self._places

    def backdrops_of(self, place):
        """`{role: (piece, ...)}`: the far scenery the game draws from one
        place. The meaning of `codecs.psw`'s for Burnout 1 and 2;
        `model.gen2scenery` has the record and the code that reads it."""
        from ..codecs import base as codec_base
        from . import gen2scenery
        pvs = codec_base.get_codec("gen2streamed").unit_pvs(self, place.index)
        row = gen2scenery.named(pvs) if pvs is not None else None
        if row is None:
            return {}
        return {"backdrop": row.backdrops,
                "reflection": () if row.reflection is None else (row.reflection,)}

    def hull_pairs(self):
        """`{hull id: [unit index, ...]}` — the pairing the file declares.

        **`mnOriginalHullID` is the pairing, and it is exact.** Every hull in
        the corpus ships exactly twice — once at high detail, once as LOD and
        collision — and the two units are adjacent:

            PS2       44,471 / 44,471 hulls pair, 44,471 / 44,471 adjacent
            Xbox      11,710 / 11,710                11,710 / 11,710
            Xbox 360   9,966 /  9,966                 9,966 /  9,966
            PSP       17,227 / 17,227                 9,847 / 17,227

        so nothing needs to be inferred from tiling order — which is just as
        well, because **order is not reliable**: PS2 puts the high-detail unit
        first on 99.14% of pairs and PSP puts it *second* on 97%.
        """
        out = {}
        for i in range(len(self.offsets)):
            out.setdefault(self.unit(i).hull_id, []).append(i)
        return out

    def _roles(self):
        if getattr(self, "_role_cache", None) is not None:
            return self._role_cache
        base = self.high_base
        roles = {}
        # Asked only where the PS2 identity cannot answer: a little-endian
        # file whose payload is not a PS2 DMA chain (Xbox and PSP; a PSP
        # unit fails `is_xbox_unit`'s resource word and is unaffected).
        xbox = not self.be and self.carries_dma_payload is not True
        if xbox:
            from . import gen2xboxunit
        for _hull, idxs in self.hull_pairs().items():
            if len(idxs) != 2:
                for i in idxs:
                    roles[i] = Unit.UNCLASSIFIED
                continue
            match = []
            if xbox:
                # **Xbox states its role in its own layout** (2026-10-24):
                # the high-detail unit's mesh array sits at the Xbox
                # `sizeof(CB4StreamedTrackHighData)` with its vertex buffer
                # right after the records (`gen2xboxunit.HIGH_MESH_ARRAYS`),
                # exactly one unit of every pair on the 15 held builds. Asked
                # **before** the PS2 test, because on Xbox `array_base` is the
                # vertex buffer's start: on four Revenge Xbox retail files
                # seven LOD units' buffers begin at +3200, `high_base` read
                # 3200, and those seven were named high detail. The size
                # fallback below chose the wrong unit of 252 Burnout 3 Xbox
                # NTSC-U hulls and neither of 103 (equal sizes), so their LOD
                # halves were drawn and the high halves lost their materials.
                match = [i for i in idxs
                         if gen2xboxunit.is_high_detail(self._raw_unit(i))]
            if len(match) != 1:
                match = [i for i in idxs if base is not None
                         and self.unit(i).array_base == base]
            if len(match) != 1 and self.carries_dma_payload is not True:
                # **The LOD half carries `mTrackHull`, on every platform**
                # (2026-12-23): exactly one unit of each of the 48,446 pairs
                # of every held Xbox, PSP, and Xbox 360 file reads a
                # unit-length hull. The size rule below named the wrong unit
                # high on Xbox 360 Revenge US/L4, among others.
                from . import gen2units
                at = gen2units.kdtree_offset(self)
                match = [i for i in idxs if gen2units.track_hull(
                    self._raw_unit(i), ">" if self.be else "<", at) is None]
            if len(match) == 1:
                high = match[0]
            else:
                # **A build with no known PVS layout still has roles**, and
                # saying "structure not recognised" about a unit whose geometry
                # decodes, whose hull partner is identified and whose meshes
                # each carry a valid bounding box understates what is measured.
                # A high-detail unit is the larger of its pair — which agrees
                # with the structural test on **23,809 of 23,830** pairs where
                # both are available, so it is a fallback with a measured error
                # rate rather than a guess.
                sizes = [self.offsets[i][1] for i in idxs]
                if sizes[0] == sizes[1]:
                    for i in idxs:
                        roles[i] = Unit.UNCLASSIFIED
                    continue
                high = idxs[0] if sizes[0] > sizes[1] else idxs[1]
            for i in idxs:
                roles[i] = (Unit.HIGH_DETAIL if i == high
                            else Unit.LOD_COLLISION)
        self._role_cache = roles
        return roles

    def classify(self, index):
        """`(role, notes)` for one unit, with this file's context."""
        known = getattr(self, "_classified", None)
        if known is None:
            known = self._classified = {}
        if index not in known:
            known[index] = self.unit(index).classify(
                role=self._roles().get(index))
        role, notes = known[index]
        return role, list(notes)

    def roles(self):
        """`{role: count}` over every unit — the file's composition."""
        out = {}
        for role in self._roles().values():
            out[role] = out.get(role, 0) + 1
        return out

    def unpaired_hulls(self):
        """Hull ids that do not ship exactly two adjacent units.

        The only genuine LOD-pairing anomaly this container can have, and it
        is **0 of 83,374 hulls** across four platforms — so a non-empty result
        here is a real finding rather than a tolerance to widen.
        """
        bad = []
        for hull, idxs in self.hull_pairs().items():
            if len(idxs) != 2 or idxs[1] != idxs[0] + 1:
                bad.append(hull)
        return bad

    def kind_of(self, index):
        """"high detail" or "LOD and collision", from tiling order.

        **`mbIsLOD` is 0 on every unit of every file measured** — it is set at
        load time, not written to disc, so it cannot be the discriminator. What
        can: the seek table pairs each high-detail unit with the LOD unit that
        immediately follows it, so in tiling order the units strictly
        alternate. Checked against the seek table on **133 of 133** tracks with
        both files present, across Burnout 3, Revenge and Dominator.

        This is an *inference from order*, and it is stated as one: a file
        whose units did not alternate would be mislabeled here and correctly
        described by `codecs.gen2static`, which reads the pairing rather than
        deducing it.
        """
        return "high detail" if index % 2 == 0 else "LOD and collision"

    def _raw_unit(self, index):
        """A unit **without** the file's PVS layout attached.

        `high_base` and `pvs_layout` both need units in order to decide what
        layout to hand out, so they must not go through `unit()` — which
        attaches that decision. Reading it through the public accessor made the
        two mutually recursive, and it recursed until the stack ran out rather
        than returning something subtly wrong, which is the better of the two
        ways to get this wrong.
        """
        off, size = self.offsets[index]
        return Unit(index, self.blob[off:off + size], self.be)

    def unit(self, index):
        off, size = self.offsets[index]
        u = Unit(index, self.blob[off:off + size], self.be)
        # **Ask the property, not the cache.** Reading `_voted_pvs` directly
        # meant the vote was only handed over if something had already asked
        # for it — and `scene()` asks for units first, so every unit solved
        # alone and Burnout 3 painted 30.51% of its triangles instead of 97%.
        # `pvs_layout` builds its own units, so this does not recurse.
        # **Only a high-detail unit has a PVS.** The declared path is gated by
        # `array_base in PVS_LAYOUTS`, which excludes LOD units for free; a
        # solved layout has no such gate, so handing it to every unit built a
        # `UnitPVS` over a LOD unit's collision payload and read 597 of 3,343
        # Burnout 3 material slots out of range. The gate is the same one the
        # roles use.
        u._pvs_layout = (self.pvs_layout
                         if u.array_base == self.high_base else None)
        return u

    @property
    def pvs_layout(self):
        """`(list offset, stride)` this build's PVS uses, or None.

        **Voted across the high-detail units, because the layout belongs to the
        build.** `solve_pvs` reads a stride off the entry starts it can find,
        and a unit whose visible set is small supplies too few to be sure --
        on Burnout 3 only 3 of 8 units answer, and 3 correct answers plus 5
        silences is a layout, not an absence.

        Declared layouts short-circuit: nothing is solved for a build a symbol
        witness covers.
        """
        cached = getattr(self, "_voted_pvs", None)
        if cached is not None:
            return cached[1]
        base = self.high_base
        if base in PVS_LAYOUTS or base is None:
            self._voted_pvs = (True, None)
            return None
        votes, high = {}, []
        looked = 0
        for i in range(len(self.offsets)):
            u = self._raw_unit(i)
            if u.array_base != base:
                continue
            looked += 1
            high.append(i)
            got = solve_pvs(u)
            if got:
                votes[got] = votes.get(got, 0) + 1
            if looked >= PVS_VOTE_SAMPLE:
                break
        # **A plurality, and it must be a clear one.** Individual units are not
        # reliable: on Revenge the declared `(195, 169)` wins 16 votes against
        # four different minority answers totaling 7, and on Burnout 3
        # `(186, 169)` wins 10 against 3. The minorities come from short
        # visible sets where a coincidental byte run reads as an entry start.
        # Requiring the winner to beat the runner-up outright means a build
        # this solver cannot read is refused rather than guessed at.
        best = None
        if votes:
            ranked = sorted(votes.items(), key=lambda kv: -kv[1])
            if ranked[0][1] >= 2 and (len(ranked) == 1
                                      or ranked[0][1] > ranked[1][1]):
                best = ranked[0][0]
        if not votes:
            steps = {solve_pvs_steps(self._raw_unit(i)) for i in high[:PVS_VOTE_SAMPLE]}
            if len(steps) == 1:
                best = steps.pop()
        self._voted_pvs = (True, best)
        return best

    def units(self):
        for i in range(len(self.offsets)):
            yield self.unit(i)

    def __repr__(self):
        return "StreamedFile(%d units, %s)" % (
            len(self.offsets), "tiles" if self.tiles else "DOES NOT TILE")


class Track(object):
    """A `STATIC.DAT` and its `STREAMED.DAT`, as one subsystem."""

    def __init__(self, static, streamed, be=False, inflated=False):
        self.static = static
        self.streamed = streamed
        self.be = be
        self.inflated = inflated
        self.version = _u32(static, 0, be)
        # `mpapTextures` is the first array after the header, so it IS the
        # header's size. Never hardcode 96.
        self.header_size = _u32(static, 24, be)
        self.n_materials = _i16(static, 12, be)
        # **`mn16NumTextures` moved two bytes between v37 and v38**, because
        # `mn8FE_BackdropStopToDrawVehicles` and `…Specular` were inserted at
        # +20. Measured across every non-compressed STATIC.DAT in the corpus:
        #
        #   v33 (6 files)  +20 = 157   +22 = 0
        #   v37 (1 file)   +20 = 8     +22 = 0
        #   v38 (18)       +20 = 0/6/1798      +22 = 6/154/176/196/322
        #   v39 … v62      +20 = the two FE bytes  +22 = the count
        #
        # Reading +22 on v33 gives **zero textures**, which is how six whole
        # Burnout 3 builds came to report no texture support at all. Reading
        # +20 there gives 157 pointers, 157 of 157 inside the file.
        self.n_textures = _i16(static, 20 if self.version < 38 else 22, be)
        off = self._layout()
        #: The layout this file was read with — `gen2staticlayouts` adds the
        #: platform, whether the contiguity law applies, and where (if it is
        #: read) `mpKDTree` is. The symbol-witnessed layouts carry neither key.
        self.layout = off
        #: `(count offset, pointer offset)` of `mpaInstances`: +52/+56 on every
        #: witnessed layout, +164/+168 on PSP (`gen2staticlayouts`).
        self.instance_fields = off.get("instances", (52, 56))
        self.n_instances = _i16(static, self.instance_fields[0], be)
        self.hull_count = _i16(static, off["hulls"], be)
        self.seek_1p = _u32(static, off["seek1p"], be)
        self.seek_2p = _u32(static, off["seek2p"], be)
        self._platform = self._native = None

    @property
    def platform(self):
        """`"ps2"`, `"xbox"`, `"x360"`, or `"psp"`, read off the file
        (`gen2staticnative.platform_of`)."""
        if self._platform is None:
            from . import gen2staticnative
            self._platform = gen2staticnative.platform_of(self)
        return self._platform

    @property
    def native(self):
        """The reader of another platform's resident records, or None on PS2.

        `instances`, `resident_objects`, `prop_geometry` and the mesh methods
        beside them ask it first, so a caller handles one platform only.
        """
        if self._native is None and self.platform != "ps2":
            from . import gen2staticnative
            self._native = gen2staticnative.NativeStatic(self, self.platform)
        return self._native

    def _layout(self):
        """Field offsets that move with the header size.

        Dominator inserted `mpaIrradianceData` at +80, pushing `mpKDTree`,
        `mn16HullCount` and both seek pointers down four bytes and taking the
        header from 96 to 104. Both layouts are stated by a symbol witness; the
        rest are refused rather than guessed.

        **A 96-byte header is two layouts, and the version tells them apart**
        (2026-10-24). Revenge v50 (the 2005-07-14 prototype the symbols
        declare) holds `mpKDTree` at +80. Burnout 3 (versions 33 to 39, also
        96 bytes) has no whole-track tree: its +80 is the per-unit prop
        placement-list pointer that `model.gen2b3props` reads (`lists_at`).
        *Observed* over every held 96-byte `STATIC.DAT`
        (a read-only census; `tests.test_gen2staticheader96` re-runs it on
        the two NTSC-U retail builds): on all **473** Burnout 3 files
        (PS2 v33/37/38/39 and Xbox v38/39; retail, prototype, demo) +80 is
        non-zero, equals `gen2b3props`' `lists_at` with every placement
        resolving, and reads as a tree on none; on the 50 Revenge v50 files
        it reads as a tree on 10 and is zero on 40. Credit: our reply §9.2
        (HeartWorthBreaking's digest, register S56, asked what +0x50 was).
        So Burnout 3 states `kdtree` None and `prop_lists` 80.
        *Superseded branch, kept:* ``if self.header_size == 96: return
        {"kdtree": 80, "hulls": 84, "seek1p": 88, "seek2p": 92}`` for every
        version, which labeled Burnout 3's list pointer `mpKDTree`.
        """
        if self.header_size == 96 and self.version <= B3_MAX_STATIC_VERSION:
            return {"kdtree": None, "prop_lists": 80, "hulls": 84,
                    "seek1p": 88, "seek2p": 92}
        if self.header_size == 96:
            return {"kdtree": 80, "hulls": 84, "seek1p": 88, "seek2p": 92}
        if self.header_size == 104:
            return {"kdtree": 84, "hulls": 88, "seek1p": 92, "seek2p": 96}
        if self.header_size == 100:
            # **Solved, not guessed.** v52 has no symbol witness, so the layout
            # was recovered by testing structured hypotheses against the seek
            # table's own two laws — `lodOff == highOff + highSize` and
            # `count == mn16HullCount`, with record 0 at offset 0 and every
            # unit inside STREAMED.DAT. "Every field shifts by header_size-96"
            # satisfies all of them on **8 of 8** files; "fields stay at the v50
            # offsets" and "v62 offsets shifted" satisfy none.
            #
            # A loose search over all plausible offsets was tried first and
            # rejected: it returned three candidates per file and disagreed
            # between files of the same version, which is what an oracle that
            # does not constrain enough looks like.
            d = self.header_size - 96
            return {"kdtree": 80 + d, "hulls": 84 + d,
                    "seek1p": 88 + d, "seek2p": 92 + d}
        # **The three layouts with no symbol witness, solved by the same two
        # laws as v52** (2026-10-23, `model.gen2staticlayouts`, where the
        # measurement and its population live). Each is keyed by header size
        # *and* version, because a header size alone is not an identity: the
        # PSP `pveh/vlist.bin` (version 7) also states 136 at +24.
        from . import gen2staticlayouts
        got = gen2staticlayouts.layout(self.header_size, self.version)
        if got is not None:
            return got
        raise Gen2Error(
            "header is %d bytes at version %d; this reader knows 96 (Revenge "
            "v50, from the Revenge symbols), 104 (Dominator v62, from the "
            "Dominator symbols), 100 (v52, solved) and the solved PSP and "
            "Xbox 360 pairs in model.gen2staticlayouts (208/v39, 224/v48, "
            "136/v60). This pair is none of them."
            % (self.header_size, self.version),
            path="gen2track/CB4StaticTrackData.mpapTextures")

    def textures(self):
        """Every `CGtTexture` the track owns, from `mpapTextures`.

        The header's first array: `mn16NumTextures` pointers at `mpapTextures`,
        which is itself `sizeof(CB4StaticTrackData)`. Measured on the sample
        track: 118 of 118 pointers land inside the file and are sorted.
        """
        n = self.n_textures
        base = _u32(self.static, 24, self.be)
        out = []
        for i in range(max(n, 0)):
            o = base + 4 * i
            if o + 4 > len(self.static):
                break
            p = _u32(self.static, o, self.be)
            if not p or p + 52 > len(self.static):
                continue
            try:
                out.append(Texture(i, p, self.static, self.be, native=True))
            except Exception:                                  # noqa: BLE001
                continue
        return out

    def materials(self):
        """Every `CB4TrackMaterial`, 40 bytes each, from `mpaMaterials`."""
        base = _u32(self.static, 8, self.be)
        native = self.platform if self.platform != "ps2" else None
        out = []
        for i in range(max(self.n_materials, 0)):
            o = base + 40 * i
            if o + 40 > len(self.static):
                break
            try:
                out.append(Material(i, o, self.static, self.be, native))
            except Exception:                                  # noqa: BLE001
                continue
        return out

    def material_textures(self, material):
        """The `CGtTexture` offsets a material cycles through.

        `mpapTextures` on a material is its own little array of texture
        pointers, `mn8NumTextures` long — **not** an index into the track's
        texture list. So a material names its rasters directly and the track's
        list is the inventory, not the lookup.

        **Both hops are relative to the material's own record, and the second
        is signed.** That is the same idiom `TrackMesh` documents for
        `mpRenderDataFirst`, and reading either hop as a file offset resolves
        essentially nothing:

            value + material record   166/166   198/198   156/156
            value + mpaMaterials        1/166     2/198     1/156
            value + slot address        0/166     0/198     0/156
                                        B3 v33    Rev v50   Dom v62

        The pointers into the pool are **negative** — `0xffbcfac0` and the
        like — because a track's rasters sit near the head of the file and the
        material table near its end, so a wrong reading does not merely miss:
        it produces a four-billion-byte offset that every bounds check rejects,
        which is why this returned an empty list rather than a wrong texture.

        **A plausible arithmetic fit was refuted here before this one was
        accepted.** `texture_ptr` on material 0 is exactly `40 * n_materials`
        on all three witnesses — the size of the material array — which reads
        as "the pool begins where the materials end", and the per-material
        stride `-40 + 4 * mn8NumTextures` corroborates it. That reading still
        scored **0 of 166**, because it had the pool right and the slot
        contents wrong. The measurement below is what settled it, not the
        arithmetic above it.
        """
        out = []
        base = material.offset + material.texture_ptr
        fmt = (">" if self.be else "<") + "i"
        for i in range(material.n_textures):
            o = base + 4 * i
            if o < 0 or o + 4 > len(self.static):
                break
            p = material.offset + struct.unpack_from(fmt, self.static, o)[0]
            if 0 <= p and p + 52 <= len(self.static):
                out.append(p)
        return out

    def material_labels(self):
        """`({material index: label}, {label: (alpha mode, cutoff)})`.

        The label is `texture N` for the first raster a material resolves,
        which is what `preview.ImageTrack.key` calls the picture, and
        `material N` for a material that names none. The rule of
        `knowledge.resolve.gen2_track_textures`, for a caller that has this
        file alone; `tests.test_gen2staticnative` holds the two together. Where
        materials share a label the most permissive mode wins.
        """
        by_offset = dict((t.offset, "texture %d" % t.index)
                         for t in self.textures())
        rank = {"OPAQUE": 0, "MASK": 1, "BLEND": 2}
        names, declared = {}, {}
        for material in self.materials():
            label = next((by_offset[o] for o in self.material_textures(material)
                          if o in by_offset), None)
            state = (material.transparency, material.alpha_cutoff)
            for key in (label, "material %d" % material.index):
                if key and (key not in declared
                            or rank[state[0]] > rank[declared[key][0]]):
                    declared[key] = state
            if label:
                names[material.index] = label
        return names, declared

    def material_rasters(self, material):
        """The `CGtTexture` records a material cycles through.

        `material_textures` gives the offsets; this resolves them, so a caller
        joining a material to pixels does not restate how a texture is read.
        """
        out = []
        for i, p in enumerate(self.material_textures(material)):
            try:
                out.append(Texture(i, p, self.static, self.be, native=True))
            except Exception:                                  # noqa: BLE001
                continue
        return out

    def streamed_bindings(self, unit):
        """The streamed world's material ownership, resolved.

        `[(slot, material index, Material, [Texture], mesh index)]` for the
        meshes **this unit draws itself** — the PVS entry whose
        `man8UnitOffset` is 0. A slot whose `man8MeshIndex` is `0xFF` draws
        nothing here and is omitted.

        This is the whole chain the renderer needs, and it is the one a
        previous sprint reported as missing:

            CB4StreamedTrackPVS.man16MaterialIndices[slot]  -> material index
            mpaMaterials[index]                             -> CB4TrackMaterial
            CB4TrackMaterial.mpapTextures                   -> CGtTexture
            CB4UnitMeshPVS.man8MeshIndex[slot]              -> CB4TrackMesh

        It was missed because it is stored **material → mesh**: the renderer
        walks the visible materials, binds each texture once, and draws
        whichever mesh uses it. Searching `CB4TrackMesh` for a material index
        was searching for the reverse edge, which Criterion had no reason to
        store.
        """
        pvs = unit.pvs
        if pvs is None or not pvs.usable:
            return []
        own = [e for e, off in pvs.entries() if off == 0]
        if not own:
            return []
        drawn = pvs.meshes(own[0])
        indices = pvs.materials()
        mats = self.materials()
        out = []
        for slot, mesh_index in sorted(drawn.items()):
            if slot >= len(indices):
                continue
            mi = indices[slot]
            material = mats[mi] if 0 <= mi < len(mats) else None
            rasters = self.material_rasters(material) if material else []
            out.append((slot, mi, material, rasters, mesh_index))
        return out

    def instances(self):
        """Every `CB4StaticTrackInstance`, 80 bytes each, from `mpaInstances`.

        Count from `mn16NumInstances` at +52, array from `mpaInstances` at +56,
        stride 80. `STATIC.DAT` pointers are file-relative, so there is no base
        to add.

        A record that runs past the end of the file stops the walk rather than
        being read short — the same rule `materials()` and `textures()` apply.
        """
        if self.native is not None:
            return self.native.instances()
        base = _u32(self.static, self.instance_fields[1], self.be)
        out = []
        for i in range(max(self.n_instances, 0)):
            o = base + INSTANCE_RECORD * i
            if o + INSTANCE_RECORD > len(self.static):
                break
            try:
                out.append(StaticInstance(i, o, self.static, self.be))
            except Exception:                                  # noqa: BLE001
                continue
        return out

    def instance_meshes(self, slot=0):
        """`{instance index: TrackMesh}` — the geometry each instance draws.

        **The other half of T302**, and the one that makes instanced props
        renderable rather than merely counted. `CB4StaticTrackInstance` carries
        three `CB4InstanceMesh` by value and each pointer is relative to its own
        member's address; `_StaticHost` then lets `TrackMesh` walk the chunk out
        of `STATIC.DAT` with no second chunk resolver.

        `slot` is an index into `StaticInstance.MESH_SLOTS` — near, far LOD,
        env-map LOD. **Only `near` is placed by the scene**, for the reason the
        streamed world skips the LOD half of every hull pair: the two occupy the
        same volume and drawing both is one surface twice. The other two are
        reachable here so nothing is hidden.

        A slot whose chunk does not resolve is **omitted, not substituted** --
        the same rule `Unit.meshes` follows.
        """
        if self.native is not None:
            return self.native.instance_meshes(slot)
        out = {}
        for ins in self.instances():
            mesh = self.instance_mesh(ins, slot)
            if mesh is not None:
                out[ins.index] = mesh
        return out

    def instance_mesh(self, ins, slot=0):
        """The `TrackMesh` one `StaticInstance` record draws, or `None`.

        Burnout 3's prop types have the same record layout
        (`model.gen2b3props`), so they are read through this too.
        """
        got = ins.mesh_slot(slot)
        if got is None:
            return None
        first, rest, base = got
        host = _StaticHost(self.static, self.be, ins.index)
        chunks = [host._chunk(base + first)]
        if rest not in NULL:
            chunks.append(host._chunk(base + rest))
        if chunks[0] is None:
            return None
        return TrackMesh(ins.index, host, first, rest, 0,
                         [c for c in chunks if c is not None])

    def instance_material(self, instance):
        """The `CB4TrackMaterial` an instance draws with, or `None`.

        `None` means the index does not address this track's material table --
        which on Xbox is every instance, because Xbox's instance record is a
        different size and this reader has not measured it (**T260**). Returning
        `None` rather than a material is the difference between "this reader
        does not cover this file" and a silently wrong texture.
        """
        if not 0 <= instance.material < self.n_materials:
            return None
        mats = self.materials()
        if instance.material >= len(mats):
            return None
        return mats[instance.material]

    def instances_bind(self):
        """`(bound, total)` — how many instances satisfy `StaticInstance.binds`.

        The discriminator this reader uses instead of a platform branch. On PS2
        it is total/total on every file in the corpus; on Xbox it is a small
        fraction, because the record is not 80 bytes there. **Measure the file,
        never `ctx.platform`.**
        """
        insts = self.instances()
        return (sum(1 for i in insts if i.binds(self.n_materials)), len(insts))

    def resident_counts(self):
        """`{kind: count}` from the four count fields, declared not derived."""
        return dict((kind, max(_i16(self.static, coff, self.be), 0))
                    for kind, coff, _poff in RESIDENT_ARRAYS)

    def resident_objects(self, kind=None):
        """Every `CB4StaticTrackObject` the four resident arrays declare.

        The walk is `CB4StaticTrackData` → `CB4BackdropObject[n]` →
        `CB4StaticTrackObject[mnNumSubObjects]`, with `mpaSubObjects` relative
        to its own `CB4BackdropObject`. See `StaticTrackObject` for every base
        and its measurement.

        **Gated on `StaticTrackObject.reads`, and the gate earns its keep.**
        This returns only records that satisfy the law that says they are this
        record; `resident_binds()` reports how many were refused, so nothing is
        hidden. Ungated on Xbox the same offsets declare 4.15 trillion meshes.
        Same rule, same reason as `instances_bind` — **refuse rather than
        publish noise.**

        A record that runs past the end of the file stops that array's walk
        rather than being read short — the rule `materials()`, `textures()`
        and `instances()` already follow.
        """
        return [o for o in self._resident_all(kind) if o.reads(self.static)]

    def resident_binds(self):
        """`(read, locatable)` — how many resident objects satisfy the law.

        The discriminator this reader uses instead of a platform branch. PS2:
        total/total on every file in the corpus. Xbox: 0 of 3,703. **Measure
        the file, never `ctx.platform`.**
        """
        every = self._resident_all(None)
        return (sum(1 for o in every if o.reads(self.static)), len(every))

    def _resident_all(self, kind=None):
        """The structurally locatable records, before the law is applied."""
        if self.native is not None:
            return self.native.resident_all(kind)
        out = []
        for name, coff, poff in RESIDENT_ARRAYS:
            if kind is not None and name != kind:
                continue
            n = max(_i16(self.static, coff, self.be), 0)
            base = _u32(self.static, poff, self.be)
            for i in range(n):
                rec = base + BACKDROP_RECORD * i
                if rec + BACKDROP_RECORD > len(self.static):
                    break
                ns = _i16(self.static, rec, self.be)
                sub = _u32(self.static, rec + 4, self.be)
                objs = rec + sub
                for j in range(max(ns, 0)):
                    o = objs + TRACK_OBJECT_RECORD * j
                    if o < 0 or o + TRACK_OBJECT_RECORD > len(self.static):
                        break
                    try:
                        out.append(StaticTrackObject(name, i, j, o, rec,
                                                     self.static, self.be))
                    except Exception:                      # noqa: BLE001
                        break
        return out

    def resident_meshes(self, obj):
        """`[(TrackMesh, material index or None)]` for one resident object.

        `_StaticHost` lets `TrackMesh` walk the chunk out of `STATIC.DAT` with
        no second chunk resolver, exactly as `instance_meshes` does — and here
        `array_base` is a real `CB4TrackMesh` array, so `TrackMesh.box()`
        answers from the record rather than being unavailable.

        A mesh whose chunk does not resolve is **omitted, not substituted**.
        On a platform whose render payload is not a DMA chain that is every
        mesh, which is the honest outcome: the counts still read, and nothing
        is drawn from bytes this reader cannot recognize.
        """
        if self.native is not None:
            return self.native.resident_meshes(obj)
        e = ">" if self.be else "<"
        mats = obj.material_array(self.static)
        host = _StaticHost(self.static, self.be, obj.backdrop)
        host.array_base = obj.mesh_array
        out = []
        for k in range(max(obj.n_meshes, 0)):
            rec = obj.mesh_array + MESH_RECORD * k
            if rec < 0 or rec + MESH_RECORD > len(self.static):
                break
            first = _u32(self.static, rec + MESH_FIRST, self.be)
            rest = _u32(self.static, rec + MESH_REST, self.be)
            if first in NULL:
                continue
            chunks = [host._chunk(rec + first)]
            if rest not in NULL:
                chunks.append(host._chunk(rec + rest))
            if chunks[0] is None:
                continue
            index = None
            if mats is not None and mats + 2 * (k + 1) <= len(self.static):
                index = struct.unpack_from(e + "H", self.static, mats + 2 * k)[0]
                if not 0 <= index < max(self.n_materials, 1):
                    index = None
            out.append((TrackMesh(k, host, first, rest, 0,
                                  [c for c in chunks if c is not None]),
                        index))
        return out

    def prop_geometry(self):
        """Every `CB4StaticPropGeometry`, or `[]` where the header differs.

        **Refused below `PROP_MIN_VERSION`.** Burnout 3's v39 header carries a
        different field set above +56 — five words that read as
        `(pointer, count, pointer, pointer, pointer)` where the two symbol
        witnesses declare `(pointer, count, int, int, pointer)` — so its
        `mnNumPropTypes` is not at +64 and reading one would publish a number
        the file does not state. That is the same refusal `_layout()` makes for
        a header size no witness covers, one member further down.

        Xbox, PSP, and Xbox 360 answer from `gen2staticnative`, Burnout 3 and
        Legends included.
        """
        if self.native is not None:
            return self.native.prop_types()
        if self.version < PROP_MIN_VERSION:
            return []
        base = _u32(self.static, PROP_GEOMETRY_PTR, self.be)
        n = _u32(self.static, PROP_TYPE_COUNT, self.be)
        if not base or not 0 < n < 4096:
            return []
        out = []
        for i in range(n):
            o = base + PROP_GEOMETRY_RECORD * i
            if o + PROP_GEOMETRY_RECORD > len(self.static):
                break
            try:
                out.append(PropGeometry(i, o, self.static, self.be))
            except Exception:                                  # noqa: BLE001
                break
        return out

    def prop_mesh(self, prop, broken=False):
        """The `TrackMesh` a prop type draws intact (`mpaMesh1`), or, with
        `broken`, once it has been hit (`mpaMesh2`). `None` where the type has
        no such shape."""
        if self.native is not None:
            return self.native.prop_mesh(prop, second=broken)
        rel = prop.mesh2_ptr if broken else prop.mesh1_ptr
        return self._prop_reference(prop, prop.offset + rel) if rel else None

    def prop_pieces(self, prop):
        """`[(TrackMesh, pivot)]`: the debris a prop type throws."""
        if self.native is not None:
            return self.native.prop_pieces(prop)
        out = []
        for k in range(prop.n_pieces):
            mesh = self._prop_reference(prop,
                                        prop.offset + prop.pieces_ptr + 8 * k)
            at = prop.offset + prop.pivots_ptr + 16 * k
            if mesh is not None and at + 12 <= len(self.static):
                out.append((mesh, struct.unpack_from(
                    (">" if self.be else "<") + "3f", self.static, at)))
        return out

    def _prop_reference(self, prop, a):
        """The `CB4InstanceMesh` at `a` as a `TrackMesh`, or `None`."""
        if a < 0 or a + 8 > len(self.static):
            return None
        e = (">" if self.be else "<") + "2i"
        first, rest = struct.unpack_from(e, self.static, a)
        if first in NULL:
            return None
        host = _StaticHost(self.static, self.be, prop.index)
        chunks = [host._chunk(a + first)]
        if rest not in NULL:
            chunks.append(host._chunk(a + rest))
        if chunks[0] is None:
            return None
        return TrackMesh(prop.index, host, first, rest, 0,
                         [c for c in chunks if c is not None])

    def seek_table(self, two_player=False):
        base = self.seek_2p if two_player else self.seek_1p
        if not base:
            return []
        fmt = (">" if self.be else "<") + "4I"
        out = []
        for i in range(self.hull_count):
            o = base + 16 * i
            if o + 16 > len(self.static):
                break
            out.append(SeekRecord(i, *struct.unpack_from(fmt, self.static, o)))
        return out

    def unit(self, index, lod=False, two_player=False):
        """Extract one streaming unit and wrap it."""
        table = self.seek_table(two_player)
        if index >= len(table):
            raise Gen2Error("unit %d of %d" % (index, len(table)),
                            path="gen2track/mpaStreamSeekOffsets1P")
        r = table[index]
        off, size = (r.lod_offset, r.lod_size) if lod else (r.high_offset, r.high_size)
        if off + size > len(self.streamed):
            raise Gen2Error("unit %d runs past STREAMED.DAT" % index,
                            path="gen2track/STREAMED.DAT")
        return Unit(index, self.streamed[off:off + size], self.be)

    def units(self, lod=False, two_player=False):
        for i in range(len(self.seek_table(two_player))):
            try:
                yield self.unit(i, lod, two_player)
            except Gen2Error:
                continue

    def claims(self):
        return [
            provenance.Claim(
                "gen2track/header",
                "CB4StaticTrackData, read from Criterion's own symbols; "
                "mpapTextures is the header size on every file of both "
                "versions a symbol witness covers",
                provenance.OBS),
            provenance.Claim(
                "gen2track/seek",
                "the 16-byte seek record and its contiguity law hold on "
                "7,674 of 7,674 records over six versions and three titles",
                provenance.OBS),
            provenance.Claim(
                "gen2track/instance-material",
                "CB4StaticTrackInstance.mn16MaterialUsed is an int16 at +56 "
                "indexing mpaMaterials; five invariants hold on 27,715 of "
                "27,715 PS2 instances over 756 files and six static versions",
                provenance.OBS),
            provenance.Claim(
                "gen2track/instance-mesh-unresolved",
                "mMesh, mFarLodMesh and mEnvMapLodMesh are 8-byte word pairs "
                "whose target is NOT located: no base tested resolves them to "
                "a DMA tag in STATIC.DAT, and they do not address STREAMED.DAT",
                provenance.UNK),
            provenance.Claim(
                "gen2track/mesh-has-no-material",
                "CB4TrackMesh carries no material index: over 8,905 mesh "
                "records on three PS2 titles no 8- or 16-bit field is both "
                "inside [0, n_materials) and varying, and the DMA payload "
                "carries only position, UV and colour unpacks",
                provenance.OBS),
            provenance.Claim(
                "gen2track/mesh-array-prefix",
                "the CB4TrackMesh array begins 80 bytes after mpaMeshes; "
                "measured on every unit tested and not explained",
                provenance.SUP),
        ]

    def __repr__(self):
        return ("Track(v%d, header %d, %d hulls, %d textures, %d materials%s)"
                % (self.version, self.header_size, self.hull_count,
                   self.n_textures, self.n_materials, ", BE" if self.be else ""))


def load(static, streamed):
    """Read a `STATIC.DAT`/`STREAMED.DAT` pair, inflating Xbox 360 if needed."""
    inflated = False
    try:
        static = zlib.decompress(static)
        inflated = True
    except zlib.error:
        pass
    le = struct.unpack_from("<I", static, 0)[0]
    be = struct.unpack_from(">I", static, 0)[0]
    big = be < le and be < 4096
    return Track(static, streamed, big, inflated)
