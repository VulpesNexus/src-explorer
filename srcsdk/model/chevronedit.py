r"""
srcsdk.model.chevronedit — the join between an edited chevron and the encoder.

A Burnout 2 chevron is a **corner-warning sign assembly** and it is not what
the word suggests. `GsPS2RenderObjectChevron` is 40 bytes: two
`GsPS2RenderObject` slots and an `RwBool[2]` saying which exist. One slot is
the arrow decal and the other the barrier board it sits on — Criterion's own
texture names say which, `d_arrws` and `d_barrier` — and **the slot order is
not the role**: twelve retail tracks ship arrows first, `DSTL`/`DSTS` ship them
second, `MNTL`/`MNTS` ship no board at all.

**A slot is a BATCH, not a sign.** Measured on retail `APTL`: one chevron
record, both slots live, and the two clumps hold 112 and 136 triangles spanning
x -2827..-2070 and -2964..-1387 — the whole track. So every arrow on the
circuit is in one DMA chain and every board is in the other. Moving *one* sign
is moving a subset of one clump's vertices, which is why this module's primary
interface is per-vertex positions and not a per-sign transform: there is no
per-sign record to carry a transform.

Why this is Tier 0 and why that is enough
-----------------------------------------
The payload behind `mpRenderData` is a recorded PS2 DMA chain, the same shape
`model.worldedit` already authors in a `.psw` — so a chevron **move** is a
position UNPACK rewritten at the same length, and `model.dmaencode` has done
that byte-exactly on 85,907 of 85,907 blocks. Nothing moves, no pointer
changes, and the `.pss`'s chevron section stays the length `psswrite` carries
it at.

What is refused, and the two refusals are different
---------------------------------------------------
**Topology** is refused for the reason world geometry's is: rebuilding a chain
from a triangle list needs Criterion's stripification heuristic, which nobody
has recovered (`model.dmastage` grades it `ORDERING`). Deleting one sign out of
a batch is therefore not a face deletion — the supported spelling is to
collapse its vertices onto a point, which draws nothing and keeps the chain's
shape.

**A whole slot** is a different matter and is *not* refused: `mabChevronExists`
is an `RwBool[2]` the reader already honors, and **20 of the corpus's 320
slots ship disabled with a null `mpRenderData`** across the five Burnout 2
retail PS2 builds. A disabled slot is a state Criterion shipped, so turning one
off is authoring a value the engine already reads rather than inventing one.

Enabling a slot that is off is **no longer refused, and the old refusal was
right until it was not.** It said: *"the flag is not the geometry, and there is
no chain behind a null pointer to turn back on"*. Both clauses were true while
nothing in this SDK could produce a chain. `model.tier1` builds one from a
triangle list, so the missing half of the edit exists, and
`codecs.pssauthor.Author.enable_chevron_slot` does it — append the chain, point
the slot's `mpRenderData` at it, set its `RwBool`. **Nothing is appended to
`mpChevrons`**: the record is already in the file, so no array moves and the
edit costs one chain plus twenty bytes.

Proven on `MNTL`, which ships chevron 0 slot 1 disabled — the barrier board
this docstring notes `MNTL`/`MNTS` do without. Four of the corpus's 64 PS2
chevron slots are off, and that is the population the enable was tested on.
The refusal that remains here is *topology*, which is a different thing and
still stands.

Stdlib-only apart from the SDK. Takes and returns bytes; opens nothing.
"""
import struct

from ..bin import ps2dma
from . import dmaencode, worldedit

#: `sizeof(GsPS2RenderObjectChevron)`. Restated from `codecs.pss` across the
#: same process boundary the collision prefixes are, and pinned by
#: `tests/test_chevronedit.py` against the codec's own constant.
CHEVRON_SIZE = 40

#: How many `GsPS2RenderObject` slots one record holds.
CHEVRON_OBJECTS = 2

#: `sizeof(GsPS2RenderObject)`.
RENDER_OBJECT_SIZE = 16

#: Where `mabChevronExists` sits inside the record. **Eight bytes, not two** --
#: it is `RwBool[2]` and each `RwBool` is a 32-bit word. Reading it as two
#: bytes made slot 1's flag *byte 1 of slot 0's*, always `0x00` for a
#: little-endian `RwBool` holding 1, so slot 1 was skipped on every chevron in
#: the corpus regardless of what the file said.
CHEVRON_EXISTS = 32


class ChevronEditError(ValueError):
    """An edit this module will not make. Nothing has been written."""


class Slot(object):
    """One chevron slot: which record, which half, and its geometry."""

    __slots__ = ("record", "slot", "record_offset", "exists", "data_pointer",
                 "obj", "world")

    def __init__(self, record, slot, record_offset, exists, data_pointer, obj,
                 world=None):
        #: The parsed `.pss` this slot came out of. Carried because decoding a
        #: chain needs the file's byte order and its kick-suppression
        #: convention, and `model.worldedit.colour_adc` asks the world for the
        #: second rather than defaulting — a wrong answer there changes how
        #: many triangles the mesh has.
        self.world = world
        self.record = record
        self.slot = slot
        #: File offset of the `GsPS2RenderObjectChevron` this slot belongs to.
        self.record_offset = record_offset
        self.exists = bool(exists)
        self.data_pointer = data_pointer
        #: The `codecs.pss.RenderObject`, or None when the slot is disabled.
        self.obj = obj

    @property
    def name(self):
        return "chevron%d.%d" % (self.record, self.slot)

    @property
    def drawable(self):
        return self.exists and self.obj is not None and self.obj.block is not None

    def __repr__(self):                                      # pragma: no cover
        return "Slot(%s, exists=%s, block=%s)" % (
            self.name, self.exists, self.obj.block is not None
            if self.obj else None)


def slots(world):
    """Every chevron slot in a parsed `.pss`, live and disabled alike.

    **A disabled slot is listed.** It is a real slot of a real record and the
    only thing a caller can do with it is see that it is off; omitting it would
    make `mabChevronExists` invisible to anything but a hex editor, which is
    the state this module exists to leave.
    """
    from ..codecs import pss as pss_mod

    blob, e = world.blob, world.endian
    count = struct.unpack_from(e + "I", blob, pss_mod.OFF_NUM_CHEVRONS)[0]
    pointer = struct.unpack_from(e + "I", blob, pss_mod.OFF_CHEVRONS)[0]
    base = world.offset_of(pointer)
    if base is None or count <= 0:
        return []
    by_index = {}
    for obj in world.objects:
        if obj.kind == "chevron":
            by_index[obj.index] = obj
    out = []
    for i in range(count):
        rec = base + i * CHEVRON_SIZE
        if rec + CHEVRON_SIZE > len(blob):
            break
        exists = struct.unpack_from(e + "%dI" % CHEVRON_OBJECTS, blob,
                                    rec + CHEVRON_EXISTS)
        for j in range(CHEVRON_OBJECTS):
            at = rec + j * RENDER_OBJECT_SIZE
            data = struct.unpack_from(e + "4I", blob, at)[1]
            out.append(Slot(i, j, rec, exists[j], data,
                            by_index.get(i * CHEVRON_OBJECTS + j), world))
    return out


def vertices(blob, slot):
    """The slot's decoded vertex positions, de-duplicated across batch seams.

    The same array `model.ps2mesh` builds, in the same order, so a caller that
    read this chevron out of a scene can hand back a list of the same length.
    """
    if not slot.drawable:
        raise ChevronEditError(
            "%s carries no decoded DMA chain, so it has no vertices to read"
            % slot.name)
    if slot.world is None:
        raise ChevronEditError(
            "%s was built without its world, so this reader cannot ask which "
            "byte order and kick-suppression convention it uses" % slot.name)
    mesh = worldedit.decode(blob, slot.world, slot.obj.block, name=slot.name)
    return [tuple(v) for v in mesh.vertices]


def plan_positions(blob, slot, positions):
    """`{unpack_offset: bytes}` placing `positions` into the slot's chain.

    `positions` is one `(x, y, z)` per decoded vertex, in the order `vertices`
    returned them. **Every copy of a seam vertex is written**, because
    consecutive position UNPACKs overlap by two vertices where a triangle strip
    continues across a batch boundary and writing only one leaves the strip
    torn — the single fact `model.worldedit` exists to hold, applied to the
    other file.
    """
    if not slot.drawable:
        raise ChevronEditError(
            "%s carries no decoded DMA chain; Tier 0 substitutes a payload and "
            "there is nothing here to substitute" % slot.name)
    block = slot.obj.block
    mapping = worldedit.slots_for(blob, block)
    if len(positions) != len(mapping):
        raise ChevronEditError(
            "%s decodes to %d vertices and %d were supplied. Tier 0 keeps the "
            "chain's structure, so a chevron cannot gain or lose a vertex; "
            "collapse the ones you want gone onto a single point instead."
            % (slot.name, len(mapping), len(positions)))
    ups = dmaencode.position_unpacks(block)
    batches = [list(b) if b is not None else None
               for b in dmaencode.positions(blob, block)]
    for value, homes in zip(positions, mapping):
        for batch_index, at in homes:
            if batches[batch_index] is None:
                raise ChevronEditError(
                    "%s batch %d is a position array in a form this encoder "
                    "does not read" % (slot.name, batch_index))
            batches[batch_index][at] = (float(value[0]), float(value[1]),
                                        float(value[2]))
    out = {}
    for index, unpack in enumerate(ups):
        values = batches[index]
        if values is None:
            continue
        if unpack.components == 3 and unpack.width == 32:
            data = dmaencode._pack_v3_32(values, unpack)
        elif unpack.components == 4 and unpack.width == 32:
            data = dmaencode._pack_v4_32(values, unpack, blob)
        else:
            raise ChevronEditError(
                "%s batch %d is a V%d-%d position array, which this encoder "
                "does not write"
                % (slot.name, index, unpack.components, unpack.width))
        out[unpack.offset] = data
    return out


def translate(blob, slot, delta):
    """`plan_positions` for a rigid move of the whole slot."""
    dx, dy, dz = (float(c) for c in delta)
    moved = [(v[0] + dx, v[1] + dy, v[2] + dz)
             for v in vertices(blob, slot)]
    return plan_positions(blob, slot, moved)


def apply_positions(blob, slot, plan):
    """Splice a `plan_positions` result into a `.pss`'s bytes.

    **The block is re-emitted, never spliced at an UNPACK's offset.** An
    `unpack.offset` addresses the VIF *command*, and its immediate data starts
    at `payload_offset` — so writing a payload at the command's offset lands
    one word early and overwrites the command with geometry. `bin.ps2dma.
    rebuild` is the seam that exists for this: it walks the chain's own tags,
    substitutes the named payloads and returns the whole block, which is then
    written back at the block's offset at exactly its original length.

    That length equality is asserted rather than assumed, because a Tier 0 edit
    that changed a size would desynchronize every tag after it.
    """
    if not slot.drawable:
        raise ChevronEditError(
            "%s carries no decoded DMA chain" % slot.name)
    block = slot.obj.block
    built, problems = ps2dma.rebuild(blob, block, plan)
    if problems:
        raise ChevronEditError(
            "%s: the chain walk recorded nothing for %d position(s), so a "
            "rebuild would drop bytes: %s"
            % (slot.name, len(problems), "; ".join(str(p) for p in problems[:2])))
    if len(built) != block.consumed:
        raise ChevronEditError(
            "%s rebuilt to %d bytes and the original consumed %d; a Tier 0 "
            "edit may not change any size" % (slot.name, len(built),
                                              block.consumed))
    out = bytearray(blob)
    out[block.offset:block.offset + len(built)] = built
    return bytes(out)


def set_exists(blob, world, slot, exists):
    """Turn one chevron slot on or off. Returns bytes.

    Turning a slot **off** writes `mabChevronExists[j] = 0` **and** nulls that
    slot's `mpRenderData`. Both, because the two are independent witnesses that
    agree exactly in the shipped corpus — the flag is true on precisely the
    300 slots whose pointer is non-null and false on precisely the 20 that are
    null, no exceptions — and leaving one saying yes would author a
    disagreement the corpus does not contain.

    Turning a slot **on** is refused when nothing is behind it: the flag is not
    the geometry.
    """
    e = world.endian
    out = bytearray(blob)
    at = slot.record_offset + slot.slot * RENDER_OBJECT_SIZE
    flag = slot.record_offset + CHEVRON_EXISTS + slot.slot * 4
    if exists:
        if not slot.data_pointer:
            raise ChevronEditError(
                "%s has a null mpRenderData, so there is no geometry to turn "
                "on. The flag is not the chevron; adding one needs a DMA chain "
                "this pipeline cannot build." % slot.name)
        struct.pack_into(e + "I", out, flag, 1)
        return bytes(out)
    struct.pack_into(e + "I", out, flag, 0)
    struct.pack_into(e + "I", out, at + 4, 0)
    return bytes(out)
