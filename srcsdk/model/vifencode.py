"""
srcsdk.model.vifencode — constructing a PS2 vehicle geometry packet.

`bin.ps2dma.rebuild()` re-emits a chain that already exists, payload by
payload; this module **constructs one from nothing**. That is the difference
between Tier 0 and Tier 1, and it is the last stage between the proven
`.rcx`/`.rcf` container writers and a generating vehicle pipeline.

Everything below is measured over **732 render objects in 44 distinct PS2
vehicle files**, and every rule quoted has **zero exceptions** in that corpus.
No part of the grammar is taken from generic PS2 knowledge where the game's own
data could answer it.

## The chain

A vehicle render object is **one DMA tag**, id 6 (`ret`), with every VIF code
inline — 732 of 732 objects, no exceptions, no second tag. `qwc` is the
chain's own length in quadwords excluding the tag, so the object's byte size is
`16 + qwc * 16`. Words 2 and 3 of the tag are the first two VIF codes.

## The batch

    [first batch only]  FLUSH
    for each array:     STMOD 0 · STCYCL <cycle> · UNPACK <fmt> num=<n> addr=<a>
                        ITOP <vertices in this batch>
                        MSCALF 0   (first batch)  |  MSCNT   (every later batch)

`MSCALF` starts the microprogram; `MSCNT` continues it, which is why only the
first batch calls. NOPs pad the code stream to the quadword boundary the VIF
reads tags in — they are alignment, not grammar.

## The four array layouts, selected by (container, object kind)

    .rcx main/flying   V3_32@0  V2_16@4  V4_8@8*  V4_8@11  V4_8@15*
    .rcf main          V3_32@0  V2_16@4  V4_32@8* V1_8@11
    wheel              V4_32@0  V2_32@4  V4_32@8*
    shadow             V4_32@0

`*` marks an array whose element count is `ceil(n/4)*3` rather than one per
vertex — **every normal array on every layout**, and the same rule in all
four, which is why it belongs to the array and not to the container.

**Determined by the container and the kind, not by the pipeline** — every
object in the corpus declares `PRELITWORLD`, so the pipeline name cannot select
a layout and does not. The `.rcx` main carries five arrays because a race
vehicle has a damage morph; the `.rcf` main carries four and puts the ADC bit
in a lone `V1_8` because a front-end vehicle has one morph target.

## What is derived, and what is authored

Authored: the vertex attributes themselves. **Everything else is computed**,
and this module offers no knob for any of it:

    vertex count per batch   from the strip, capped at the pipeline's limit
    UNPACK num               `n` per-vertex; `ceil(n/4)*3` for the two normal
                             arrays — 4,010 of 4,010, because the engine
                             uploads normals in groups of four vertices
    STCYCL                   a constant per array (see `Array.cycle`)
    ITOP                     the batch's vertex count
    MSCALF vs MSCNT          first batch or not
    DMA qwc                  the emitted length
    padding                  to the quadword boundary

`flg` is **1 on all 24,003 corpus UNPACKs**, `usn` and the mask bit are **0 on
all 24,003**. `flg` is not cosmetic: it makes the unpack address relative to
TOPS, the VU1 double-buffer base. An encoder emitting 0 writes geometry over
absolute VU1 memory instead of into the buffer the microprogram reads.

## The one value that is NOT derivable

Shadows appear with `STCYCL` 0x0101 (174 arrays) and 0x0404 (44). **Both have
CL == WL, which is a contiguous write** — with no skip the cycle length
carries no information, so the two are semantically identical and the corpus is
not disagreeing with itself. But *which* one an object uses cannot be derived
from its geometry: it is an exporter choice.

So `encode_object` takes a `cycles` override. A **generating** writer omits it
and gets the majority value, which is valid; a **re-encoding** writer passes
the object's own value and gets its bytes back. Byte-identity for those 44
arrays is carried, not derived, and this is the only place in the grammar where
that is true.
"""
import collections
import struct

from ..bin import ps2dma

#: One unpacked array in a batch.
#:
#: `count` is how many UNPACK elements `n` vertices need. `"n"` is one element
#: per vertex; `"g3"` is `ceil(n/4)*3`, the normal arrays' grouping.
Array = collections.namedtuple("Array", "role components width addr cycle count")

PER_VERTEX = "n"
GROUPED3 = "g3"

#: Measured layouts. The key is `(extension, kind)` because those are what
#: select it — 732 of 732 objects, no exceptions.
LAYOUTS = {
    (".rcx", "main"): (
        Array("position", 3, 32, 0, 0x0412, PER_VERTEX),
        Array("uv", 2, 16, 4, 0x0412, PER_VERTEX),
        Array("normal", 4, 8, 8, 0x0312, GROUPED3),
        Array("xyz2adc", 4, 8, 11, 0x0412, PER_VERTEX),
        Array("normal2", 4, 8, 15, 0x0312, GROUPED3),
    ),
    (".rcf", "main"): (
        Array("position", 3, 32, 0, 0x0412, PER_VERTEX),
        Array("uv", 2, 16, 4, 0x0412, PER_VERTEX),
        Array("normal", 4, 32, 8, 0x0312, GROUPED3),
        Array("adc", 1, 8, 11, 0x0412, PER_VERTEX),
    ),
    ("*", "wheel"): (
        Array("position", 4, 32, 0, 0x040B, PER_VERTEX),
        Array("uv", 2, 32, 4, 0x040B, PER_VERTEX),
        Array("normal", 4, 32, 8, 0x030B, GROUPED3),
    ),
    ("*", "shadow"): (
        Array("position", 4, 32, 0, 0x0101, PER_VERTEX),
    ),
}
LAYOUTS[(".rcx", "flying")] = LAYOUTS[(".rcx", "main")]
LAYOUTS[(".rcf", "flying")] = LAYOUTS[(".rcx", "main")]

#: Vertices per batch, by kind. Measured caps; a batch may hold fewer, and the
#: last one usually does.
BATCH_CAP = {"main": 64, "flying": 64, "wheel": 76, "shadow": 248}

#: Vertices repeated when a strip continues into the next batch.
STRIP_OVERLAP = 2

RET_TAG = 6
FLG = True                      # 24,003 of 24,003
USN = False                     # 24,003 of 24,003
MASKED = False                  # 24,003 of 24,003


class EncodeError(ValueError):
    """The packet cannot be built, with the reason stated."""


#: The layout revision this encoder emits. `.rcx` declares its own layout
#: revision in the low half of `mxVersionNumber`, and it is **not** cosmetic:
#:
#:     rev 0x0009 / 0x000A   VU addresses 0, 1, 2, 3, 4   STCYCL 0x0105
#:     rev 0x000B            VU addresses 0, 4, 8, 11, 15  STCYCL 0x0412/0x0312
#:
#: The older family packs one quadword per vertex per array; retail interleaves
#: the five arrays into an 18-quadword group holding four vertices. Measured:
#: 370 + 220 objects on 0x0009/0x000A against 1,116 on 0x000B, no file mixing
#: the two.
SUPPORTED_REVISION = 0x000B


def layout_for(ext, kind, revision=SUPPORTED_REVISION):
    """The array layout a container, kind and **declared revision** select.

    Refuses rather than guessing, on both axes. A kind nobody has measured has
    no layout; and an older layout revision is refused even though its address
    set is measured, because **one derivation in it is unresolved** — the
    normal arrays' element count does not follow `n` on 756 of 6,733 objects
    and no rule yet explains those. Emitting a guess there would produce a
    chain that walks, decodes and uploads the wrong number of normals.

    Retail PS2 is revision 0x000B and is what the authoring pipeline targets.
    """
    if revision is not None and revision != SUPPORTED_REVISION:
        raise EncodeError(
            "this encoder emits layout revision 0x%04X; the file declares "
            "0x%04X. That family uses VU addresses 0,1,2,3,4 with STCYCL "
            "0x0105 -- measured -- but its normal-array element count is "
            "unresolved on 756 of 6,733 corpus objects, so emitting one would "
            "be a guess. Retail PS2 is 0x%04X."
            % (SUPPORTED_REVISION, revision, SUPPORTED_REVISION))
    ext = (ext or "").lower()
    for key in ((ext, kind), ("*", kind)):
        if key in LAYOUTS:
            return LAYOUTS[key]
    raise EncodeError(
        "no measured array layout for kind %r in a %s container; the corpus "
        "has layouts for %s" % (kind, ext or "(unknown)",
                                ", ".join(sorted({k[1] for k in LAYOUTS}))))


def element_count(array, vertices):
    """How many UNPACK elements `vertices` vertices need for this array."""
    if array.count == PER_VERTEX:
        return vertices
    if array.count == GROUPED3:
        return -(-vertices // 4) * 3
    raise EncodeError("unknown count rule %r" % (array.count,))


def payload_bytes(array, vertices):
    return ps2dma.payload_size(array.components, array.width,
                               element_count(array, vertices))


def unpack_cmd(components, width):
    """`cmd = 0x60 | (vn << 2) | vl` — the hardware's own encoding."""
    vn = {1: 0, 2: 1, 3: 2, 4: 3}[components]
    vl = {32: 0, 16: 1, 8: 2, 5: 3}[width]
    return 0x60 | (vn << 2) | vl


def _code(cmd, num=0, imm=0):
    return struct.pack("<HBB", imm & 0xFFFF, num & 0xFF, cmd & 0xFF)


def _unpack_code(array, elements):
    imm = array.addr & 0x3FF
    if USN:
        imm |= 0x4000
    if FLG:
        imm |= 0x8000
    num = 0 if elements == 256 else elements
    cmd = unpack_cmd(array.components, array.width)
    if MASKED:
        cmd |= 0x10
    return struct.pack("<HBB", imm, num & 0xFF, cmd)


def encode_batches(batches, ext, kind, tag_head=8, cycles=None,
                   revision=SUPPORTED_REVISION):
    """The VIF code stream for a list of batches.

    `batches` is `[{role: payload_bytes}]`, one dict per batch, each holding
    every role the layout names. Vertex count is derived from the position
    array's own length, never passed in — two sources for one fact is how a
    chain comes to declare a count its payload does not have.

    **Two alignment rules, both read off the corpus rather than assumed.**

    *Every UNPACK payload begins on a 16-byte boundary **and is padded out to
    one**.* NOPs before each `STMOD` put the payload on a quadword; fill after
    it rounds the payload up. Both are needed — aligning only the start leaves
    every short array 16 bytes adrift, which is what the first version of this
    encoder did. The payload is what the DMA moves and the DMA moves quadwords,
    so this is the hardware's rule, not a habit. A `NOP` is four zero bytes, so
    the trailing fill and a NOP run are the same bytes and the decoder reports
    them alike.

    *Each batch ends on a whole quadword* holding four codes:
    `ITOP · MSCALF|MSCNT · FLUSH|NOP · NOP`. `MSCALF` starts the microprogram
    and `MSCNT` continues it, so only the first batch calls; the trailing
    `FLUSH` appears on the **last** batch and a `NOP` elsewhere.

    `tag_head` is how many bytes of the stream ride in the DMA tag's two spare
    words. The alignment is measured from the chain's start, so the encoder has
    to know where it will sit.
    """
    layout = layout_for(ext, kind, revision)
    pos = layout[0]
    out = bytearray()

    def at():
        # The stream's first byte sits at chain offset `tag_head` — the DMA
        # tag's word 2. Measuring from 16 instead put every payload 8 bytes off
        # a quadword and the terminator could never align.
        return tag_head + len(out)

    def pad_to(residue):
        while at() % 16 != residue:
            out.extend(_code(ps2dma.VIF_NOP))

    for i, batch in enumerate(batches):
        last = (i == len(batches) - 1)
        missing = [a.role for a in layout if a.role not in batch]
        if missing:
            raise EncodeError(
                "batch %d is missing %s; a %s %s needs every array its layout "
                "names, because the microprogram reads all of them"
                % (i, ", ".join(missing), ext, kind))
        n = _vertices_from(pos, batch[pos.role])
        if n <= 0:
            raise EncodeError("batch %d declares no vertices" % i)
        if i == 0:
            out.extend(_code(ps2dma.VIF_FLUSH))
        for array in layout:
            elements = element_count(array, n)
            want = ps2dma.payload_size(array.components, array.width, elements)
            got = len(batch[array.role])
            if got != want:
                raise EncodeError(
                    "batch %d array %r is %d bytes; %d vertices need %d "
                    "(%d elements of V%d_%d)"
                    % (i, array.role, got, n, want, elements,
                       array.components, array.width))
            # STMOD + STCYCL + UNPACK code is 12 bytes, so the payload lands on
            # a quadword exactly when STMOD starts 4 bytes into one.
            pad_to(4)
            out.extend(_code(ps2dma.VIF_STMOD))
            cycle = (cycles or {}).get(array.role, array.cycle)
            out.extend(_code(ps2dma.VIF_STCYCL, imm=cycle))
            out.extend(_unpack_code(array, elements))
            out.extend(batch[array.role])
            # **Each payload is padded out to a whole quadword.** The DMA moves
            # quadwords, so a payload that is not a multiple of 16 is followed
            # by fill — and a NOP is four zero bytes, which is why the decoder
            # reports the fill as NOPs and why aligning only the *start* left
            # every array 16 bytes short.
            out.extend(bytes(((-len(batch[array.role])) % 16)))
        pad_to(0)
        out.extend(_code(ps2dma.VIF_ITOP, imm=n))
        out.extend(_code(ps2dma.VIF_MSCALF if i == 0 else ps2dma.VIF_MSCNT))
        out.extend(_code(ps2dma.VIF_FLUSH if last else ps2dma.VIF_NOP))
        out.extend(_code(ps2dma.VIF_NOP))
    return bytes(out)


def _vertices_from(array, payload):
    """How many vertices a position payload holds. Its own bytes say."""
    per = ps2dma.payload_size(array.components, array.width, 1)
    if per <= 0 or len(payload) % per:
        raise EncodeError("position payload %d bytes is not a whole number of "
                          "V%d_%d elements" % (len(payload), array.components,
                                               array.width))
    return len(payload) // per


def encode_object(batches, ext, kind, cycles=None,
                  revision=SUPPORTED_REVISION):
    """A complete render-object chain: one `ret` tag over the code stream.

    The tag is one quadword — `qwc|id`, `ADDR`, then two words the VIF reads
    as codes. Those two words are the first 8 bytes of the stream, which is why
    the stream is built knowing it sits at offset 8.
    """
    body = encode_batches(batches, ext, kind, tag_head=8,
                          cycles=cycles, revision=revision)
    if len(body) < 8:
        body = body + _code(ps2dma.VIF_NOP) * ((8 - len(body)) // 4)
    head, rest = body[:8], body[8:]
    if len(rest) % 16:
        raise EncodeError(
            "the code stream is %d bytes past the tag, which is not a whole "
            "number of quadwords -- the batch terminator should have aligned "
            "it" % len(rest))
    qwc = len(rest) // 16
    word0 = (qwc & 0xFFFF) | (RET_TAG << 28)
    return struct.pack("<2I", word0, ps2dma.TAG_ADDR) + head + rest


def split_batches(vertices, kind):
    """Batch boundaries for `vertices` vertices, with the strip seam.

    A continuation batch repeats the previous batch's last two vertices, so the
    ranges overlap by `STRIP_OVERLAP` and the emitted total exceeds the logical
    count. Returned as `(start, stop)` pairs so a caller slices its own arrays
    and this function never sees an attribute.
    """
    cap = BATCH_CAP.get(kind)
    if cap is None:
        raise EncodeError("no measured batch cap for kind %r" % (kind,))
    if vertices <= cap:
        return [(0, vertices)]
    out, start = [], 0
    while start < vertices:
        stop = min(start + cap, vertices)
        out.append((start, stop))
        if stop >= vertices:
            break
        start = stop - STRIP_OVERLAP
    return out
