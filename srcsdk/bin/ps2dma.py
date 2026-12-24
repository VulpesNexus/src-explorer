"""srcsdk.bin.ps2dma — PlayStation 2 DMA chain and VIF packet primitives.

Burnout 2's PS2 geometry is not a mesh file. It is a **recorded DMA chain**: the
bytes the CPU would have handed to the DMA controller, which feeds VIF1, which
unpacks vertex arrays into VU1 memory and runs a microprogram. The engine stores
the whole packet and replays it, so the "geometry format" is really the console's
own transfer format.

That is why this lives in `bin/` next to `binio` and `rwchunk` rather than inside
a codec. `.rcx` (cars) and `.bgd` (tracks) are different containers that both end
in the same packets, and a primitive shared by two formats is the abstraction the
project's rules actually permit — two witnesses, no game-specific special case.

What this module does and does not claim:

  * It walks DMA tags and VIF codes, and slices the UNPACK payloads out with
    their declared component count and width. That is the transfer encoding,
    documented by the hardware, and it either consumes a block exactly or it
    does not — which is the test.
  * It does **not** interpret what an unpacked array *means*. Whether the V3-32
    array is positions, or the V4-8 array is color, is the calling codec's
    semantic layer, graded on its own evidence.

Everything needed to re-emit a packet byte-for-byte is preserved: each
`VifUnpack` keeps its command byte, `num`, destination address, both immediate
flags and its payload slice, and each `DmaTag` keeps its raw qword. Rebuilding
is re-encoding what is already here, not reconstructing it — and `rebuild()`
is the proof rather than the claim.

**That sentence was an assertion until 2026-08-04, and it was false.** Rebuilding
every world block and diffing it against the file found exactly three differing
bytes in a 320-byte block, all of them the same field: an UNPACK's `flg` bit,
which `VifUnpack` had no slot for. One bit per UNPACK, and the bit that decides
whether vertex data lands in VU1's double buffer or on top of absolute memory.

The lesson is the one this project keeps re-learning: **a preservation claim is
a round trip, not a docstring.** `rebuild()` exists so the claim is executable,
and `test_ps2dma` runs it over the corpus.
"""
import collections
import struct

from .binio import BinaryError, OutOfBounds

# ---- VIF command codes (hardware-defined) ----------------------------------
VIF_NOP = 0x00
VIF_STCYCL = 0x01
VIF_OFFSET = 0x02
VIF_BASE = 0x03
VIF_ITOP = 0x04
VIF_STMOD = 0x05
VIF_MSKPATH3 = 0x06
VIF_MARK = 0x07
VIF_FLUSHE = 0x10
VIF_FLUSH = 0x11
VIF_FLUSHA = 0x13
VIF_MSCAL = 0x14
VIF_MSCNT = 0x17
VIF_MSCALF = 0x15
VIF_STMASK = 0x20
VIF_STROW = 0x30
VIF_STCOL = 0x31
VIF_MPG = 0x4A
VIF_DIRECT = 0x50
VIF_DIRECTHL = 0x51

_NAMES = {
    VIF_NOP: "NOP", VIF_STCYCL: "STCYCL", VIF_OFFSET: "OFFSET",
    VIF_BASE: "BASE", VIF_ITOP: "ITOP", VIF_STMOD: "STMOD",
    VIF_MSKPATH3: "MSKPATH3", VIF_MARK: "MARK", VIF_FLUSHE: "FLUSHE",
    VIF_FLUSH: "FLUSH", VIF_FLUSHA: "FLUSHA", VIF_MSCAL: "MSCAL",
    VIF_MSCALF: "MSCALF", VIF_MSCNT: "MSCNT", VIF_STMASK: "STMASK",
    VIF_STROW: "STROW", VIF_STCOL: "STCOL", VIF_MPG: "MPG",
    VIF_DIRECT: "DIRECT", VIF_DIRECTHL: "DIRECTHL",
}

# Immediate-data sizes for the non-UNPACK codes that carry a payload.
_FIXED_PAYLOAD = {VIF_STMASK: 4, VIF_STROW: 16, VIF_STCOL: 16}

# UNPACK: cmd = 0x60 | (vn << 2) | vl.  vn = components - 1, vl selects width.
_WIDTH = {0: 32, 1: 16, 2: 8, 3: 5}          # vl → bits per component
_COMPONENTS = {0: 1, 1: 2, 2: 3, 3: 4}       # vn → components

#: Source-chain DMA tag ids, as the hardware defines them. They decide two
#: things a walk cannot guess: **where a tag's data is**, and **whether the
#: chain ends here**.
#:
#: This module used to model neither — every tag's `qwc` quadwords were read
#: from immediately after it and the walk ran to the end of the byte range it
#: was given. That is correct for `cnt`, and `cnt`-shaped chains are what
#: Generation 1 and Generation 2 record, which is why it went unnoticed.
#: Measured over every caller (first tag of each recorded chain):
#:
#:     Generation 0 world  .psw          ret, ADDR 0     9,831 blocks
#:     Generation 0 car    .pc*/.ac*     ref, ADDR live    636 blocks
#:     Generation 1 world  .psw          ret, ADDR 0       900
#:     Generation 1 car    .rcx/.rcf     ret, ADDR 0       199
#:     Generation 1 static .pss          ret, ADDR 0       229
#:     Generation 2 track  STREAMED.DAT  ret, ADDR 0     3,055 chunks
#:
#: **A recorded render chain is a called list terminated by `ret`, and `ret`'s
#: own `qwc` is the chain's exact length.** On Generation 1 and Generation 2
#: that length equals the extent the container declares — 900 of 900, 199 of
#: 199, 229 of 229 — so the law is not an inference from one format. The
#: Generation 0 world is the case where it matters: `RwResEntry` states an
#: *allocation*, 2.46 MB of which is slack across 9,831 blocks, and the walk
#: used to keep reading into it.
REFERENCE_TAGS = (0, 3, 4)          # refe, ref, refs — data lives at ADDR
TERMINATING_TAGS = (0, 6, 7)        # refe, ret, end  -- the chain stops here

DmaTag = collections.namedtuple("DmaTag", "offset qwc id raw")
VifCode = collections.namedtuple("VifCode", "offset cmd num imm name")
#: `flg` is bit 15 of an UNPACK's immediate: **the unpack address is relative
#: to TOPS**, the VU1 double-buffer base, rather than absolute.
#:
#: It was not recorded until 2026-08-04, and its absence is the *only* thing
#: that stopped a walked block being re-emitted byte-for-byte — measured as
#: exactly three differing bytes in a 320-byte block, all of them this bit.
#: The module docstring claimed full preservation and was wrong by one bit per
#: UNPACK.
#:
#: It matters far more than a byte-exactness footnote suggests. An encoder that
#: emits `flg = 0` writes geometry to *absolute* VU1 addresses 0, 1 and 2
#: instead of into the buffer the microprogram is reading from, which does not
#: draw a wrong picture — it overwrites whatever the double-buffer scheme had
#: there. Measured across 58,627 world UNPACKs: **`flg` is 1 on every one**, so
#: an encoder sets it unconditionally and the constant is now recorded rather
#: than re-derived by whoever writes that encoder next.
VifUnpack = collections.namedtuple(
    "VifUnpack", "offset cmd num addr components width payload_offset "
                 "payload_size masked usn flg")


def unpack_name(components, width):
    return "V%d_%d" % (components, width)


def is_unpack(cmd):
    return (cmd & 0x7F) >= 0x60


def payload_size(components, width, num):
    """Bytes an UNPACK's immediate data occupies, rounded to a word.

    The VIF reads immediate data in 32-bit units, so a V4-8 of 3 elements
    occupies 12 bytes rounded up to 12, and odd sizes pad. Getting this wrong
    desynchronizes the whole stream, which is precisely why exact consumption
    is a usable correctness test.
    """
    bits = components * width * num
    return ((bits + 7) // 8 + 3) & ~3


class VifBlock(object):
    """One decoded DMA/VIF block: its tags, codes and unpacked arrays."""

    def __init__(self, offset, size):
        self.offset = offset
        self.size = size
        self.tags = []
        self.codes = []
        self.unpacks = []
        self.consumed = 0
        #: Did a terminating tag end the walk, rather than the byte range?
        #: **This is the honest success condition and `exact` is not.** A
        #: chain that ends on its own `ret` inside a larger allocation has been
        #: read completely; demanding that it fill the allocation is the same
        #: Generation 1 oracle that fired on Generation 0 three times before.
        self.terminated = False
        #: Reference tags whose ADDR the caller could not resolve. Their data
        #: is somewhere this walk cannot see, so their UNPACKs are **not**
        #: recorded — reading the bytes after the tag instead is what made a
        #: Generation 0 car decode 11.57% of its positions from the wrong
        #: place while still passing its own bounding box.
        self.unresolved = 0

    @property
    def exact(self):
        """Did the walk end precisely on the block's last byte?

        Keep asking this only where the container's extent *is* the chain's
        length — it is on Generation 1 and Generation 2, by measurement. Where
        the extent is an allocation, ask `terminated`.
        """
        return self.consumed == self.size

    def unpacks_of(self, components, width):
        return [u for u in self.unpacks
                if u.components == components and u.width == width]

    def summary(self):
        kinds = collections.Counter(unpack_name(u.components, u.width)
                                    for u in self.unpacks)
        return "%d tags, %d codes, %d unpacks (%s)%s" % (
            len(self.tags), len(self.codes), len(self.unpacks),
            ", ".join("%s x%d" % kv for kv in sorted(kinds.items())),
            "" if self.exact else " INEXACT")


def walk(blob, offset, size, path="ps2dma", resolve=None):
    """Decode one DMA chain block. Raises only for reads outside the block.

    A malformed stream is reported by `VifBlock.exact` being False rather than
    by an exception: the caller usually wants the partial decode plus the fact
    that it did not tile, which is more useful than a traceback and is what the
    validator grades.

    **`size` bounds the walk; it does not define the chain.** The chain ends at
    its own terminating tag (`REFERENCE_TAGS` / `TERMINATING_TAGS`), and
    `block.terminated` says whether it did. Passing an allocation rather than a
    length is therefore safe now and was not: the Generation 0 world's
    `RwResEntry` overstates by 2.46 MB across 9,831 blocks, and the walk used
    to read that slack as more chain.

    **`resolve` maps a tag's ADDR to an offset in `blob`, or returns None.**
    Only a caller knows a build's load base, so this module takes the function
    rather than a base — the same shape as `model.collision`'s `pointer_base`.
    Without it a reference tag's data cannot be located and its UNPACKs are
    counted in `block.unresolved` instead of being read from the bytes that
    happen to follow the tag. Every Generation 1 and Generation 2 chain
    measured is `cnt`-shaped and needs no resolver; **Generation 0's car is the
    one caller that does**, and reading its references inline put 11.57% of its
    positions outside the car's own `modelBBox` against 0.00% resolved.
    """
    if offset < 0 or size < 0 or offset + size > len(blob):
        raise OutOfBounds("DMA block [%d,%d) outside %d-byte file"
                          % (offset, offset + size, len(blob)),
                          offset=offset, path=path)
    block = VifBlock(offset, size)
    end = offset + size
    pos = offset
    while pos + 16 <= end:
        raw, addr = struct.unpack_from("<2I", blob, pos)
        qwc = raw & 0xFFFF
        tag_id = (raw >> 28) & 7
        block.tags.append(DmaTag(pos - offset, qwc, tag_id, raw))
        reference = tag_id in REFERENCE_TAGS
        # A reference tag's data is at ADDR, so the tag occupies one quadword
        # and the next tag follows it. A `cnt`-shaped tag carries its data
        # inline, so `qwc` quadwords follow before the next tag.
        stop = pos + 16 if reference else min(pos + 16 + qwc * 16, end)
        # Either way the tag's own words 2 and 3 are VIF codes, and for a
        # reference tag they are the *only* codes it carries — they describe
        # the transfer whose data is elsewhere.
        code_end = min(pos + 16, end) if reference else stop
        payload_at = resolve(addr) if (reference and resolve) else None
        p = pos + 8
        while p + 4 <= code_end:
            imm, num, cmd = struct.unpack_from("<HBB", blob, p)
            here = p - offset
            p += 4
            base = cmd & 0x7F
            if is_unpack(cmd):
                vn = (base >> 2) & 3
                vl = base & 3
                comps = _COMPONENTS[vn]
                width = _WIDTH[vl]
                n = num or 256
                size_b = payload_size(comps, width, n)
                if reference:
                    # The payload is at ADDR and is not part of this block, so
                    # `p` does not advance over it.
                    if payload_at is None or payload_at < 0 \
                            or payload_at + size_b > len(blob):
                        block.unresolved += 1
                        continue
                    at = payload_at
                else:
                    if p + size_b > stop:
                        block.consumed = min(p, end) - offset
                        return block
                    at = p
                    p += size_b
                block.unpacks.append(VifUnpack(
                    offset=here, cmd=cmd, num=n, addr=imm & 0x3FF,
                    components=comps, width=width, payload_offset=at,
                    payload_size=size_b, masked=bool(cmd & 0x10),
                    usn=bool(imm & 0x4000), flg=bool(imm & 0x8000)))
            else:
                block.codes.append(VifCode(here, base, num, imm,
                                           _NAMES.get(base, "?%02X" % base)))
                extra = _FIXED_PAYLOAD.get(base, 0)
                if base == VIF_MPG:
                    extra = (num or 256) * 8
                elif base in (VIF_DIRECT, VIF_DIRECTHL):
                    extra = (imm or 65536) * 16
                p += extra
        if stop <= pos:
            break
        pos = stop
        if tag_id in TERMINATING_TAGS:
            block.terminated = True
            break
    block.consumed = min(pos, end) - offset
    return block


# ---- re-emission ------------------------------------------------------------
#: A DMA tag is one qword: word0 carries QWC/ID/IRQ, word1 the ADDR, and
#: words 2–3 are read by the VIF as codes when tag transfer is enabled.
#:
#: **ADDR is 0 on all 8,273 world tags measured**, so it carries no information
#: in this corpus and `rebuild` emits zero rather than storing a field nothing
#: varies. If a build is ever found where it is non-zero, this is the comment
#: that says the assumption was measured rather than assumed.
#:
#: **That build was found: Generation 0's car.** Its chains are `ref` tags with
#: a live ADDR, which is the address of the vertex array the tag transfers, so
#: zeroing it there would destroy the only thing the tag says. `rebuild` now
#: carries the word for a reference tag and emits this constant for the rest,
#: which is the reading the measurement above actually licenses.
TAG_ADDR = 0


def emit_unpack_code(unpack):
    """The 4-byte VIF code word for an UNPACK. `num == 256` encodes as 0."""
    imm = (unpack.addr & 0x3FF)
    if unpack.usn:
        imm |= 0x4000
    if unpack.flg:
        imm |= 0x8000
    num = 0 if unpack.num == 256 else unpack.num
    return struct.pack("<HBB", imm, num & 0xFF, unpack.cmd)


def emit_code(code):
    """The 4-byte VIF code word for a non-UNPACK code."""
    return struct.pack("<HBB", code.imm & 0xFFFF, code.num & 0xFF,
                       code.cmd & 0xFF)


def rebuild(blob, block, payloads=None):
    """Re-emit `block` as bytes. **The preservation claim, executable.**

    `payloads` optionally replaces an UNPACK's immediate data, keyed by the
    unpack's `offset`; anything not named is copied from `blob`. That is the
    seam an encoder needs and the reason this is not merely a test helper: a
    geometry edit is new payloads through the *same* structure, which is the
    smallest possible change to a chain that is known to work.

    Returns `(bytes, [problem])`. A problem names a position the walk recorded
    nothing for, which would mean the parse is lossy somewhere new.

    **It mirrors `walk`'s tag semantics and must keep doing so.** A reference
    tag contributes its own quadword and nothing else, because its data is not
    in this block; emitting the bytes after it would re-emit the *next* tag as
    payload. `TAG_ADDR` is therefore only correct for the `cnt`-shaped tags it
    was measured on — a reference tag's ADDR is its whole point, so the raw
    word is carried.
    """
    payloads = payloads or {}
    out = bytearray()
    problems = []
    base = block.offset
    tags = dict((t.offset, t) for t in block.tags)
    codes = dict((c.offset, c) for c in block.codes)
    unpacks = dict((u.offset, u) for u in block.unpacks)
    pos = 0
    end = block.consumed
    while pos < end:
        tag = tags.get(pos)
        if tag is None:
            problems.append("no DMA tag recorded at +%d" % pos)
            break
        reference = tag.id in REFERENCE_TAGS
        addr, = struct.unpack_from("<I", blob, base + pos + 4)
        out += struct.pack("<II", tag.raw, addr if reference else TAG_ADDR)
        stop = min(pos + 16, end) if reference \
            else min(pos + 16 + tag.qwc * 16, end)
        p = pos + 8
        while p + 4 <= stop:
            if p in unpacks:
                u = unpacks[p]
                out += emit_unpack_code(u)
                if reference:
                    # The payload lives at ADDR; this block owns the code only.
                    if payloads.get(u.offset) is not None:
                        problems.append(
                            "cannot substitute the payload of a reference "
                            "tag's UNPACK at +%d: it is not in this block"
                            % u.offset)
                    p += 4
                    continue
                data = payloads.get(u.offset)
                if data is None:
                    data = blob[u.payload_offset:
                                u.payload_offset + u.payload_size]
                elif len(data) != u.payload_size:
                    problems.append(
                        "replacement payload at +%d is %d bytes, the UNPACK "
                        "declares %d" % (u.offset, len(data), u.payload_size))
                out += data
                p += 4 + u.payload_size
            elif p in codes:
                c = codes[p]
                out += emit_code(c)
                extra = _FIXED_PAYLOAD.get(c.cmd, 0)
                if c.cmd == VIF_MPG:
                    extra = (c.num or 256) * 8
                elif c.cmd in (VIF_DIRECT, VIF_DIRECTHL):
                    extra = (c.imm or 65536) * 16
                out += blob[base + p + 4:base + p + 4 + extra]
                p += 4 + extra
            else:
                problems.append("nothing recorded at +%d" % p)
                out += blob[base + p:base + p + 4]
                p += 4
        if stop <= pos:
            break
        pos = stop
    return bytes(out), problems


# ---- payload readers --------------------------------------------------------
def read_v3_32(blob, unpack):
    """The float triples of a V3-32 UNPACK."""
    if unpack.components != 3 or unpack.width != 32:
        raise BinaryError("not a V3-32 unpack", offset=unpack.offset)
    return list(struct.unpack_from("<%df" % (3 * unpack.num), blob,
                                   unpack.payload_offset))


def read_v2_16(blob, unpack, signed=True):
    fmt = "<%dh" % (2 * unpack.num) if signed else "<%dH" % (2 * unpack.num)
    return list(struct.unpack_from(fmt, blob, unpack.payload_offset))


def read_v4_8(blob, unpack):
    off = unpack.payload_offset
    return list(blob[off:off + 4 * unpack.num])


def read_v4_32(blob, unpack):
    return list(struct.unpack_from("<%df" % (4 * unpack.num), blob,
                                   unpack.payload_offset))
