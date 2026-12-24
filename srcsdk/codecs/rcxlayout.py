"""
srcsdk.codecs.rcxlayout — general relayout for a `.rcx`/`.rcf`.

`rcxwrite` **substitutes**: it overwrites modeled fields in place and every
replacement must be byte-for-byte the length of what it replaces. That is the
correct contract for editing a vehicle and it is the whole of what stops
authored geometry becoming a player vehicle — change one triangle and the
chain's length changes, and nothing downstream is re-derived.

This module **relayouts**: it re-places the regions whose length changed,
preserves every region whose length did not, and rewrites every pointer, size
and count whose value moved. It is general authoring infrastructure; the
Hotshot bus is its first consumer and nothing here knows about a bus.

A `.rcx` IS ONE INTERLEAVED ARENA
--------------------------------

The thing that makes this hard, and the reason a "payload region repacker"
would be quietly wrong. Measured on `COUPE.RCX`:

    record region   6,224 .. 343,328
    payload region  6,656 .. 357,712

The two **overlap**. Object records are scattered *among* the chains, the skin
sits at 109,552 and the rev counter at 242,480 inside the same span. There is
no records-then-payloads-then-textures sectioning to exploit, so an allocator
that packed "the payload region" would move a raster on top of a chain — while
every pointer still resolved and every span still tiled, which is exactly the
defect class that passes every check this writer has.

So the allocator is driven by the extent map the SDK already produces.
`rcx.spans()` reports **98.26% interpreted, 0 gaps, 0 overlaps**: every byte
has exactly one owner, an offset, a length and an editability. Relayout is
*re-place the spans whose length changed, keep the rest where they are*, and
the ledger's own `gaps()`/`overlaps()` are the acceptance test **by
construction** — a relayout that double-books a byte cannot pass them.

WHAT MOVES, AND WHAT MAY NOT
----------------------------

Classified from the ledger, never from a hand-written list of offsets:

* **fixed** — the 6,224-byte `RaceCarStreamStructure`, and any unmodelled
  span that is **not all zero** and does not belong to a texture resource. The
  header is a struct at absolute offsets.
* **free** — an unmodelled span that is all zero. Padding.
* **movable** — object records, DMA chains, and **whole texture resources**
  (`TextureResource`): the things whose addresses are stated by fields this
  module rewrites.

> **Textures were fixed until T345, on a caveat that did not apply.** The
> reason recorded was that `mpTexture`'s slot is unknown because `rcx` *probes*
> it over a 40-byte window. That probe is an **Xbox** accommodation — the Xbox
> record shifts — and on PS2 the engine reads `lw $a0, 136($s0)`
> (`FixupRCXFile`) and `lw $s2, 136($a2)` (`CarObjectRender`). A PS2-only
> writer has the constant. A cross-platform hedge had become a
> single-platform limitation.

**A non-zero unmodelled span is carried at its exact offset**, and that rule is
load-bearing rather than cautious. Measured over 44 vehicles: 154 of 1,240
unmodelled spans hold content, and every one is in one of three places --
`raster -> pixels` (66), `pixels -> palette` (66) and trailing slack at EOF
(22). The first two are RenderWare's **GS transfer packets**, which carry the
destination addresses for the pixel and CLUT uploads; the raster's pointers
resolve *past* them, so they are content the SDK has not modeled sitting
between two spans it has. Treating "unmodelled" as "free" would delete them.
**Correction, 2026-10-06 (RC23 byte audit, F11):** the 22 "trailing slack"
spans are not slack. The header's `mapBSMTrees` points inside them on 22 of
22 race models, so they are the car's sound trees (undecoded); they are
carried at their offset like the others, which is why nothing broke.

The two packet spans now travel **inside** their `TextureResource` rather than
being pinned, which is why the resource is carved out of the ledger by extent
instead of by owner name: an unmodelled interstitial belongs to the resource
that surrounds it.

THE TWO ALIGNMENTS ARE MEASURED, NOT CHOSEN
-------------------------------------------

Over every `.rcx`/`.rcf` in every held build:

    DMA chain start      128-byte aligned   6,733 of 6,733  (100.00%)
    record array start    16-byte aligned   4,968 of 4,968  (100.00%)
    texture resource      16-byte aligned     606 of 606    (100.00%)

256 would have been a *plausible* chain alignment and is wrong: 3,433 of 6,733,
50.99%. State the tightest bound the corpus supports and no tighter.

PREFER THE ORIGINAL PLACEMENT
-----------------------------

The allocator runs in two passes. **Anything whose length did not change keeps
its own offset**; only what grew, shrank or is new is allocated from the free
list. That is what makes an unmodified vehicle come back byte-identical — not
a special case for identity, but the ordinary behavior of an allocator that
disturbs nothing it does not have to. A first-fit pass over everything would
also produce a valid file, and it would move `main[2]` from 10,240 to 10,112 on
the first car tested and rewrite most of the file to no purpose.
"""
import collections
import struct

from . import rcx

#: Measured: 6,733 of 6,733 chains, 4,968 of 4,968 record arrays,
#: 606 of 606 texture resources.
PAYLOAD_ALIGN = 128
RECORD_ALIGN = 16
TEXTURE_ALIGN = 16

#: `GsPS2RenderObjectCar` — the two fields relayout rewrites. Measured on
#: every corpus object: `+4` is a **plain file offset** (`ptr - data_offset ==
#: 0`, because `FixupRCXFile` has already been applied on disc, unlike `.tra`
#: whose pointers are relative to `0x01980000`) and `+12` is the chain's byte
#: length, which the DMA `ret` tag independently states as `16 + qwc*16`.
REC_DATA_PTR = 4
REC_DATA_SIZE = 12

#: `munDataSize == len(blob)` on **712 of 712** corpus files, so the header
#: states the file's own length and relayout must rewrite it.
DECLARES_OWN_SIZE = True


class LayoutError(ValueError):
    """A relayout that cannot be performed, with the reason stated."""


class NoRoom(LayoutError):
    """The arena cannot hold the requested content.

    Carries the numbers rather than a verdict, because the caller's next move
    depends on whether it missed by 200 bytes or by 200 kilobytes.
    """

    def __init__(self, item, need, capacity, used):
        self.item, self.need, self.capacity, self.used = (item, need,
                                                          capacity, used)
        LayoutError.__init__(
            self, "no free extent of %d bytes (aligned) for %s: %d of %d "
                  "bytes of the arena are already committed"
                  % (need, item, used, capacity))


# ------------------------------------------------------------------ tables

#: The six object tables a `.rcx` header declares, each as
#: `(key, pointer offset, count offset, kind, index base)`. A count offset of
#: `None` means the table's length is fixed at one by the struct — `mpWheel`,
#: `mpMainShadowObject` and `mpWheelShadowObject` are single pointers, not
#: arrays, so there is no count field to rewrite and inventing one would be a
#: field this format does not have.
def tables():
    rows = [("main", rcx.OFF_MAIN_OBJECTS, rcx.OFF_NUM_MAIN, "main", 0),
            ("wheel", rcx.OFF_WHEEL_OBJECT, None, "wheel", 0),
            ("shadow0", rcx.OFF_MAIN_SHADOW, None, "shadow", 0),
            ("shadow1", rcx.OFF_WHEEL_SHADOW, None, "shadow", 1)]
    for slot in range(rcx.MAX_FLYING_SLOTS):
        rows.append(("flying%d" % slot,
                     rcx.OFF_FLYING_OBJECTS + 4 * slot,
                     rcx.OFF_NUM_FLYING_RENDER + 4 * slot,
                     "flying", slot * 100))
    return tuple(rows)


TABLES = tables()
BY_KEY = {t[0]: t for t in TABLES}


def table_of(obj):
    """Which of the six tables an object was read from.

    Derived from the kind and index the reader assigned, because that is the
    only record of which pointer walked to it — `_table` stamps `index_base`
    and nothing else survives.
    """
    if obj.kind == "flying":
        return "flying%d" % (obj.index // 100)
    if obj.kind == "shadow":
        return "shadow%d" % obj.index
    if obj.kind == "wheel":
        return "wheel"
    return "main"


# ------------------------------------------------------------------ model

class Object(object):
    """One render object as relayout sees it: a record and a payload.

    Deliberately *bytes*, not a decoded model. Relayout's job is placement and
    pointer arithmetic; asking it to understand a record would give the record
    two owners, and `rcx.RenderObject` is already the one.
    """

    __slots__ = ("record", "payload", "size_field", "origin_record",
                 "origin_payload", "origin_length")

    def __init__(self, record, payload, size_field=None, origin_record=None,
                 origin_payload=None, origin_length=None):
        self.record = bytearray(record)
        self.payload = bytes(payload or b"")
        #: What to write at record `+12`. **`munNiceUsefulNumber` means two
        #: different things and the codec already knew which** — it is the
        #: chain's byte length on a body, flying or shadow object, and the
        #: wheel's **unique vertex count** on the wheel object
        #: (`RcxCodec._attach_block`, and `obj.size_field_is_length` records
        #: the answer per object). `None` here means *this object's field is a
        #: length, derive it*; an explicit value is carried through untouched.
        #: Relayout will not compute a vertex count — a caller replacing a
        #: wheel chain states its own, because deriving one here would put a
        #: second owner on a number `ps2mesh.vertex_count` already answers.
        self.size_field = size_field
        #: Where these bytes were in the source, or None if they are new. An
        #: item with an origin and an unchanged length keeps its place.
        self.origin_record = origin_record
        self.origin_payload = origin_payload
        #: The chain's length **as the source laid it out**, which is the DMA
        #: tag's own statement and not necessarily record `+12`.
        self.origin_length = origin_length

    def size_value(self):
        return len(self.payload) if self.size_field is None else self.size_field

    def __repr__(self):
        return "<Object record=%d payload=%d>" % (len(self.record),
                                                  len(self.payload))


def read_objects(car, blob):
    """The source's six tables as `{key: [Object]}`, in index order.

    The order is the file's own, because a table is an array the engine indexes
    -- `mpFlyingObjects[slot][i]` — so re-ordering it silently re-assigns
    every object's identity.
    """
    groups = collections.OrderedDict((t[0], []) for t in TABLES)
    for obj in sorted(car.objects, key=lambda o: (table_of(o), o.index)):
        rec = blob[obj.record_offset:obj.record_offset + obj.record_size]
        #: **Ask the block for the chain's length, never record `+12`.** On the
        #: wheel object that field is a vertex count, so slicing by it copied
        #: 295 bytes of an 11,152-byte chain — which the identity test caught
        #: on 202 of 404 files. `block.size` is the DMA `ret` tag's own
        #: statement, which is what the ledger claims and what the engine walks.
        length = getattr(obj.block, "size", None)
        if length is None:
            length = obj.data_size if obj.size_field_is_length else 0
        payload = b""
        if obj.data_offset and length:
            payload = blob[obj.data_offset:obj.data_offset + length]
        groups[table_of(obj)].append(
            Object(rec, payload,
                   size_field=None if obj.size_field_is_length
                   else obj.data_size,
                   origin_record=obj.record_offset,
                   origin_payload=obj.data_offset or None,
                   origin_length=length))
    return groups


# ------------------------------------------------------------------ textures

#: `RwTexture` and `RwRaster` fields this module rewrites, named from the
#: engine's own fixup (`FixupRCXFile`'s helper at 0x239350, which enumerates
#: every pointer in a texture resource — so this list is the loader's, not a
#: reading of the struct).
TEX_RASTER = 0                  # RwTexture.raster
RAS_PARENT, RAS_PIXELS, RAS_PALETTE, RAS_DESC = 0, 4, 8, 36
DESC_COUNT, DESC_FIRST, DESC_STRIDE, DESC_PTR = 0, 16, 64, 52


class TextureError(LayoutError):
    """A texture resource this module will not relocate, with the reason."""


class TextureResource(object):
    """A vehicle's whole texture resource, as one relocatable blob.

    **The resource is a self-contained sub-graph and that is what licenses
    moving it as one piece.** Measured over every PS2 vehicle — 606 resources,
    404 files — every pointer a resource holds resolves *inside its own
    extent*: `RwTexture.raster`, `RwRaster.parent` (which points at itself),
    `cpPixels`, `palette`, the transfer descriptor, and **1,212 of 1,212** GS
    transfer-packet pointers. So one delta rebases all of them, and the GS
    packets keep addressing the payloads they upload by construction rather
    than by an adjacency rule nobody proved.

        RaceCarStreamStructure +136
              |
              v
           RwTexture  --+0-->  RwRaster
                                 +0  parent (itself)
                                 +4  cpPixels ----+
                                 +8  palette -----|--+
                                 +36 descriptor   |  |
                                      +0  count=2 |  |
                                      +16+64i+52 -+  |  GS transfer packet,
                                      +16+64+52 -----+  80 bytes before its
                                                        own payload
    THE ONE UNKNOWN, ISOLATED AND SHOWN NOT TO MATTER
    -------------------------------------------------

    The loader also fixes eight words in a plugin block at
    `RwRaster + <a runtime-registered offset> + 56 .. +84`, and that offset is
    registered at `RwEngineOpen` so no file states it. Rather than guess it,
    the block between the raster core and the descriptor was **compared across
    the 22 retail cars, which all have 512x256 skins**: it is byte-identical
    except for **one word at raster+172**, which reads `0x004AEEA0`-class --
    an EE address far outside a 366,592-byte file, so it cannot be a file
    offset. It is stale runtime state of the same kind as `mMainMatrix`, retail
    ships it, and the engine runs.

    **Therefore a relocation needs no plugin fixup and the block is carried
    verbatim, stale word included.** That is the measurement doing the work an
    assumption would otherwise have done.
    """

    __slots__ = ("data", "origin", "role", "fixups", "width", "height", "depth")

    def __init__(self, data, origin, fixups, role="", width=0, height=0,
                 depth=0):
        #: The resource's bytes, from `RwTexture` to the end of the last member.
        self.data = bytes(data)
        #: The address the pointers inside `data` are expressed against — a
        #: file offset for a `.rcx` (already fixed up on disc) and a load
        #: address for a `.tra`, which is why `read_resource` takes a base.
        self.origin = origin
        #: `(offset in data, current value)` for every pointer the loader fixes.
        self.fixups = tuple(fixups)
        self.role, self.width, self.height, self.depth = (role, width, height,
                                                          depth)

    def __len__(self):
        return len(self.data)

    def placed(self, at, endian="<"):
        """The resource's bytes as they must appear at file offset `at`."""
        out = bytearray(self.data)
        delta = at - self.origin
        for off, value in self.fixups:
            struct.pack_into(endian + "I", out, off, value + delta)
        return bytes(out)

    def __repr__(self):
        return ("<TextureResource %s %dx%d@%dbpp %d bytes, %d pointers>"
                % (self.role, self.width, self.height, self.depth,
                   len(self.data), len(self.fixups)))


def read_resource(blob, texture_ptr, base=0, role="", endian="<"):
    """One texture resource, read through the pointers the loader follows.

    `base` is what a stored pointer is expressed against — **0 for a `.rcx`,
    whose pointers `FixupRCXFile` has already turned into plain file offsets,
    and `0x01980000` for a `.tra`.** One reader serves both, which is what
    lets the bus's own skin be placed into a generated vehicle without a
    second code path.
    """
    u32 = lambda o: struct.unpack_from(endian + "I", blob, o)[0]   # noqa: E731
    start = texture_ptr - base
    if not (0 <= start < len(blob)):
        raise TextureError("mpTexture resolves to +%d, outside a %d-byte file"
                           % (start, len(blob)))
    ras_ptr = u32(start + TEX_RASTER)
    ras = ras_ptr - base
    if not (0 <= ras < len(blob)):
        raise TextureError("RwTexture.raster resolves outside the file")
    parent, pixels, palette, desc = (u32(ras + RAS_PARENT),
                                     u32(ras + RAS_PIXELS),
                                     u32(ras + RAS_PALETTE),
                                     u32(ras + RAS_DESC))
    if parent != ras_ptr:
        raise TextureError("RwRaster.parent does not point at the raster; "
                           "this is not the layout this writer relocates")
    width, height, depth = (u32(ras + 12), u32(ras + 16), u32(ras + 20))
    if depth not in (4, 8):
        raise TextureError("raster depth %d: only palettised 4/8 bpp rasters "
                           "are relocatable, because only those are the class "
                           "model.pixels can reproduce" % depth)
    entries = u32(desc - base) if desc else 0

    fix = [(TEX_RASTER, ras_ptr),
           (ras - start + RAS_PARENT, parent),
           (ras - start + RAS_PIXELS, pixels),
           (ras - start + RAS_PALETTE, palette),
           (ras - start + RAS_DESC, desc)]
    end = max(start + 88, ras + 52)
    for i in range(entries):
        slot = desc - base + DESC_FIRST + DESC_STRIDE * i
        fix.append((slot + DESC_PTR - start, u32(slot + DESC_PTR)))
        end = max(end, slot + DESC_STRIDE)
    px_bytes = width * height * depth // 8
    pal_bytes = (1 << depth) * 4
    end = max(end, pixels - base + px_bytes, palette - base + pal_bytes)
    if end > len(blob):
        raise TextureError("the resource reaches +%d past a %d-byte file"
                           % (end, len(blob)))

    for off, value in fix:
        target = value - base
        if value and not (start <= target < end):
            raise TextureError(
                "a resource pointer at +%d names +%d, outside the resource's "
                "own extent [%d, %d) -- this writer relocates a resource as "
                "one blob and cannot repair a pointer that leaves it"
                % (off, target, start, end))
    return TextureResource(blob[start:end], texture_ptr,
                           [(o, v) for o, v in fix if v],
                           role=role, width=width, height=height, depth=depth)


def read_resources(car, blob, endian="<"):
    """`{role: TextureResource}` for a parsed `.rcx`, skipping null slots."""
    out = collections.OrderedDict()
    u32 = lambda o: struct.unpack_from(endian + "I", blob, o)[0]   # noqa: E731
    for slot, role in ((rcx.OFF_TEXTURE, "skin"),
                       (rcx.OFF_UNIQUE_REV_COUNTER + _bbox_shift(car),
                        "rev_counter")):
        ptr = u32(slot)
        if not ptr:
            continue
        out[role] = read_resource(blob, ptr, 0, role=role, endian=endian)
    return out


def _bbox_shift(car):
    """`mpUniqueRevCounter` moves with the bbox group, as everything after it
    does; ask the model where the box was found rather than the platform."""
    if getattr(car, "bbox_offset", None) is None:
        return 0
    return car.bbox_offset - rcx.OFF_BBOX


#: Which header slot names each resource. Both are plain `u32` pointers and
#: **`mpTexture` is at +136 with certainty on PS2** — `FixupRCXFile` reads
#: `lw $a0, 136($s0)` and `CarObjectRender` reads `lw $s2, 136($a2)`. The
#: 40-byte probe `rcx` performs when *reading* is an Xbox accommodation and was
#: never a PS2 uncertainty; this writer is PS2-only and uses the constant.
def _resource_slot(car, role):
    if role == "skin":
        return rcx.OFF_TEXTURE
    return rcx.OFF_UNIQUE_REV_COUNTER + _bbox_shift(car)


# ------------------------------------------------------------------ extents

class Arena(object):
    """The file's free space, as intervals.

    Built by subtracting what may not move from `[0, capacity)`. Nothing here
    knows what a vehicle is; it is interval algebra over the span ledger's
    answer, which is why a texture and a GS transfer packet are protected by
    the same three lines that protect the header.
    """

    def __init__(self, capacity):
        self.capacity = capacity
        self._free = [(0, capacity)]
        self.committed = 0

    def reserve(self, offset, length):
        """Remove `[offset, offset+length)` from the free list."""
        if length <= 0:
            return
        end = offset + length
        out = []
        for lo, hi in self._free:
            if hi <= offset or lo >= end:
                out.append((lo, hi))
                continue
            if lo < offset:
                out.append((lo, offset))
            if hi > end:
                out.append((end, hi))
        self._free = out
        self.committed += length

    def take(self, length, align, what=""):
        """First-fit an aligned extent, remove it, and return its offset.

        First fit rather than best fit: the free list is in address order and
        the items arriving here are in the source's own order, so first fit
        keeps a relayout's output looking like its input. Best fit would
        scatter a grown chain into whatever hole it happened to match.
        """
        if length <= 0:
            return None
        for lo, hi in self._free:
            start = (lo + align - 1) // align * align
            if start + length <= hi:
                self.reserve(start, length)
                return start
        raise NoRoom(what or "a %d-byte item" % length, length,
                     self.capacity, self.committed)

    def free_bytes(self):
        return sum(hi - lo for lo, hi in self._free)

    def largest_free(self):
        return max([hi - lo for lo, hi in self._free] or [0])


def _fixed_spans(car, blob, source=None):
    """Every span that may not move, and every span that is free.

    Returns `(fixed, free)` as lists of `(offset, length)`. The partition is
    read out of the ledger; the only judgment in it is the zero test, and that
    is stated in the module docstring with its measurement.
    """
    led = rcx.RcxCodec().spans(car, blob)
    # When the caller hands us the texture resources, the whole of each one --
    # records, raster, pixels, palette **and** the GS transfer packets between
    # them — becomes a movable item and must leave the fixed set. Carving it
    # out by extent rather than by owner name is what makes the unmodelled
    # interstitials travel with the resource that owns them.
    # **The windows come from the SOURCE resources, never from the
    # replacements.** A replacement carries the address its own container
    # expressed pointers against — a `.tra` load address for the bus — so
    # using it here would carve out a window that is nowhere in this file and
    # leave the donor's own texture pinned. That is exactly what happened on
    # the first run, and it read as an out-of-room refusal rather than as a
    # wrong window.
    windows = [(r.origin, r.origin + len(r)) for r in (source or {}).values()]
    fixed, free = [], []
    for s in led.spans():
        if any(lo <= s.offset < hi for lo, hi in windows):
            continue
        movable = s.owner.endswith("/record") or s.owner.endswith("/dma")
        if movable:
            continue
        if "(unmodelled)" in s.owner:
            chunk = blob[s.offset:s.offset + s.length]
            (free if not chunk.strip(b"\x00") else fixed).append(
                (s.offset, s.length))
            continue
        fixed.append((s.offset, s.length))
    return fixed, free


# ------------------------------------------------------------------ relayout

Plan = collections.namedtuple(
    "Plan", "size groups record_at payload_at texture_at resources "
            "moved kept arena")


def plan(car, blob, groups=None, capacity=None, size=None, compact=False,
         resources=None):
    """Where every record and every chain will go. Computes, writes nothing.

    Separated from `emit` so a caller can price a layout — *would this fit?*,
    *how much would move?* — without producing a file, and so the tests can
    assert placement independently of packing.

    **`compact` trades minimal disturbance for maximal room.** By default the
    allocator never defragments: anything whose length did not change keeps its
    offset, which is what makes an unmodified vehicle byte-identical and what
    keeps an edit's diff small. The cost is that **growth is bounded by the
    largest free hole, not by total free space** — a real vehicle with 66,000
    free bytes refused a 37,680-byte chain because no single hole was that big.
    `compact=True` re-places everything in file order, which is the right mode
    for a wholesale geometry replacement and the wrong one for a small edit.
    """
    if groups is None:
        groups = read_objects(car, blob)
    capacity = capacity or size or len(blob)
    if capacity < rcx.HEADER_SIZE:
        raise LayoutError("a capacity of %d cannot hold the %d-byte header"
                          % (capacity, rcx.HEADER_SIZE))

    source = read_resources(car, blob)
    if resources is None:
        resources = source
    arena = Arena(capacity)
    fixed, _free = _fixed_spans(car, blob, source)
    for offset, length in fixed:
        arena.reserve(offset, length)

    record_at, payload_at, texture_at = {}, {}, {}
    moved, kept = [], []

    # Pass 1 — anything whose length did not change keeps its own offset.
    # This is what makes an unmodified vehicle byte-identical, and it is
    # ordinary behavior rather than a special case: an allocator that
    # disturbs nothing it does not have to.
    arrays = []
    for key, objs in groups.items():
        if not objs:
            continue
        need = sum(len(o.record) for o in objs)
        origins = [o.origin_record for o in objs]
        contiguous = (all(x is not None for x in origins)
                      and origins == sorted(origins)
                      and origins[-1] + len(objs[-1].record)
                      - origins[0] == need)
        arrays.append((key, objs, need, origins[0] if contiguous else None))

    for key, objs, need, origin in arrays:
        if compact:
            break
        if origin is not None and origin + need <= capacity:
            arena.reserve(origin, need)
            record_at[key] = origin
            kept.append(("records", key))

    for key, objs in groups.items():
        for i, o in enumerate(objs):
            if not o.payload:
                continue
            if (not compact
                    and o.origin_payload is not None
                    and o.origin_payload + len(o.payload) <= capacity
                    and len(o.payload) == o.origin_length):
                arena.reserve(o.origin_payload, len(o.payload))
                payload_at[(key, i)] = o.origin_payload
                kept.append(("payload", key, i))

    # A resource keeps its place only if it *is* the one already there: same
    # origin, same length. A caller-supplied resource carries the address its
    # own container expressed pointers against — a `.tra` load address, not a
    # file offset — so this test must compare against what the source file
    # actually holds rather than trusting `origin` to be an offset at all.
    for role, res in resources.items():
        was = None if compact else source.get(role)
        if (was is not None and was.origin == res.origin
                and len(was) == len(res)
                and res.origin + len(res) <= capacity):
            arena.reserve(res.origin, len(res))
            texture_at[role] = res.origin
            kept.append(("texture", role))

    # Pass 2 — everything that grew, shrank or is new.
    for key, objs, need, _origin in arrays:
        if key in record_at:
            continue
        record_at[key] = arena.take(need, RECORD_ALIGN,
                                    "%s record array" % key)
        moved.append(("records", key))

    for key, objs in groups.items():
        for i, o in enumerate(objs):
            if not o.payload or (key, i) in payload_at:
                continue
            payload_at[(key, i)] = arena.take(
                len(o.payload), PAYLOAD_ALIGN, "%s[%d] chain" % (key, i))
            moved.append(("payload", key, i))

    for role, res in resources.items():
        if role in texture_at:
            continue
        texture_at[role] = arena.take(len(res), TEXTURE_ALIGN,
                                      "%s texture resource" % role)
        moved.append(("texture", role))

    end = rcx.HEADER_SIZE
    for role, res in resources.items():
        end = max(end, texture_at[role] + len(res))
    for key, objs in groups.items():
        if key in record_at:
            end = max(end, record_at[key] + sum(len(o.record) for o in objs))
        for i, o in enumerate(objs):
            if (key, i) in payload_at:
                end = max(end, payload_at[(key, i)] + len(o.payload))
    for offset, length in fixed:
        end = max(end, offset + length)

    return Plan(size=size or max(end, len(blob)), groups=groups,
                record_at=record_at, payload_at=payload_at,
                texture_at=texture_at, resources=resources,
                moved=moved, kept=kept, arena=arena)


def _origin_length(obj):
    """The chain length this object's payload came from, or None if it is new.

    A caller that rebuilds a chain byte-for-byte is recognized as unchanged and
    keeps its place, which is what makes a re-encode as cheap as a no-op.
    """
    return obj.origin_length


def emit(car, blob, groups=None, capacity=None, size=None,
         compact=False, resources=None, endian="<"):
    """The relaid-out file as bytes.

    Every fixed span is copied verbatim **at its own offset**, every record and
    chain is written where `plan` put it, every pointer and size field is
    rewritten, and everything else is zero. Nothing is carried by accident:
    a byte that is not in a fixed span and not in an item is a byte nobody
    claimed, and it is zero rather than whatever happened to be there.
    """
    p = plan(car, blob, groups=groups, capacity=capacity, size=size,
             compact=compact, resources=resources)
    out = bytearray(p.size)

    fixed, _free = _fixed_spans(car, blob, read_resources(car, blob))
    for offset, length in fixed:
        if offset + length <= p.size:
            out[offset:offset + length] = blob[offset:offset + length]

    for key, objs in p.groups.items():
        if not objs:
            continue
        base = p.record_at[key]
        cursor = base
        for i, o in enumerate(objs):
            rec = bytearray(o.record)
            where = p.payload_at.get((key, i))
            struct.pack_into(endian + "I", rec, REC_DATA_PTR, where or 0)
            struct.pack_into(endian + "I", rec, REC_DATA_SIZE, o.size_value())
            out[cursor:cursor + len(rec)] = rec
            cursor += len(rec)
            if where is not None:
                out[where:where + len(o.payload)] = o.payload

    # Each texture resource, rebased to where it landed, and the header slot
    # that names it. `placed()` adds one delta to every pointer the loader
    # fixes, which is sound because a resource's pointers all resolve inside
    # its own extent — 1,212 of 1,212 GS packet pointers, 606 resources.
    for role, res in p.resources.items():
        at = p.texture_at[role]
        out[at:at + len(res)] = res.placed(at, endian)
        struct.pack_into(endian + "I", out, _resource_slot(car, role), at)

    # The header's six table pointers and the counts they pair with.
    for key, ptr_off, count_off, _kind, _base in TABLES:
        objs = p.groups.get(key) or []
        struct.pack_into(endian + "I", out, ptr_off,
                         p.record_at[key] if objs else 0)
        if count_off is not None:
            struct.pack_into(endian + "i", out, count_off, len(objs))

    # `munDataSize` states the file's own length on 712 of 712 corpus files.
    struct.pack_into(endian + "I", out, rcx.OFF_DATA_SIZE, p.size)
    return bytes(out), p


def relayout(car, blob=None, groups=None, capacity=None, size=None,
             name=None, compact=False, resources=None):
    """Relayout a vehicle and refuse rather than emit something that parses.

    `name` selects the container budget, because the *container* is what
    `gpBuffers` sizes — one byte over does not truncate, it overruns the next
    car's buffer.
    """
    from . import rcxwrite
    blob = blob if blob is not None else car.blob
    limit = rcxwrite.budget_for(name)
    if capacity is None:
        capacity = limit or max(len(blob), rcx.HEADER_SIZE)
    if limit is not None and capacity > limit:
        capacity = limit
    out, p = emit(car, blob, groups=groups, capacity=capacity, size=size,
                  compact=compact, resources=resources)
    if limit is not None and len(out) > limit:
        raise rcxwrite.OverBudget(name, len(out), limit,
                                  rcxwrite.largest_contributor(car))
    return out, p
