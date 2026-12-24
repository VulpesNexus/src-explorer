r"""
srcsdk.model.carencode — **writing** a Generation 2/3 vehicle render chain.

    triangles + attributes  ->  strips  ->  batches  ->  VIF/DMA bytes

`model.vehicleport` moves a chain and states, in its own docstring, that
*"nothing here encodes geometry"*; `model.vifencode` constructs Generation 1's
four layouts and knows nothing about a `.bgv`. This module is the missing half,
and it is the difference between **porting** a Criterion vehicle and
**authoring** one.

The grammar, and how it was settled
-----------------------------------
Not from generic PS2 knowledge. Every rule below is read off the corpus and
then **proved by re-emission**: `reencode()` rebuilds a walked block from its
own decoded arrays and the result is compared with the disc's bytes.

    Burnout 3 retail NTSC-U (SLUS-21050)      67 files    9,626 blocks
    Burnout 3 retail PAL    (SLES-52585)      67 files    9,630 blocks
    Burnout Revenge retail NTSC-U             79 files   11,809 blocks
    Burnout Dominator retail NTSC-U           36 files    4,880 blocks
    ----------------------------------------------------------------
                                             249 files   35,945 blocks
                                                     **0 differing bytes**

That is the whole license for this module. A writer that reproduces every
shipped chain byte for byte is writing the format the console reads, and a
chain it emits for geometry nobody shipped differs from those only in the
numbers.

The block
---------
A render chain is **one DMA tag**, id 6 (`ret`), `qwc` its own length in
quadwords, with every VIF code inline — the same shape `vifencode` measured
for Generation 1. Words 2 and 3 of the tag are the first two VIF codes:

    first block   NOP · STROW   then four words of ROW, all 0x47800000
    rest block    NOP · NOP

`mpRenderDataFirst` holds **exactly one batch** — 6,893 of 6,893 across the
retail roster — and ends with `ITOP` and a `NOP`. `mpRenderDataRest` holds the
remaining batches and ends each one with `ITOP` and `MSCNT`.

The batch
---------
Three arrays, always in this stream order, each preceded by its own three
codes and followed by its payload padded to the quadword:

    NOP · STMOD 0    · STCYCL 0x0103 · UNPACK V4-32 num=n  addr=0 flg usn=0
    NOP · STMOD 0x11 · STCYCL 0x0103 · UNPACK V3-8  num=n  addr=2 flg usn=1
    NOP · STMOD 0    · STCYCL <cyc>  · UNPACK V4-16 num=e  addr=1 flg usn=1
    ITOP n · MSCNT|NOP · NOP · NOP

`STCYCL` is `CL=3, WL=1` on the position and the normal always, so element `i`
of each lands at VU1 address `base + 3i` and the three arrays interleave one
quadword per vertex. The `V4-16` uses `CL=3` when it declares four quadwords
per group of four vertices and **`CL=6`** when it declares two — which is
every wheel, because a wheel does not deform and carries no influence lanes.
The cycle is therefore derived from the stride and is not a caller's choice.

**`STMOD 0x11` on the normal array is the whole of the normal encoding.** Mode
1 is VIF offset mode: the unpacked value has `ROW` added to it as a 32-bit
integer. `ROW` is `0x47800000`, the float `65536.0`, so an unsigned byte `b`
arrives in VU1 as the bit pattern `0x478000bb`, which is the float
`65536 + b/128`. The object header's `mrNormalShift` is `0x47800080` --
`65537.0` — on **2,572 of 2,572** Burnout 3 objects, and subtracting it gives

    n = b / 128 - 1 = (b - 128) / 128

`ADC` lives in bit 15 of the position's fourth lane
(`the-fourth-vector-lane-is-an-adc-bit-passed-through`), and no VU arithmetic
touches it.

The strip
---------
A batch holds at most **52 vertices** — 18,945 of 18,945 batches, and 52 is
reached 7,743 times, so it is a cap rather than a coincidence. Vertices stream
as one triangle strip whose winding alternates: choosing the parity per batch,
the face normal agrees with the average vertex normal on **99.85%** of
71,668 triangles and **2,706 of 2,737** batches are 100% consistent.

The parity is not free-floating. A continuation batch repeats its
predecessor's last two vertices, so the strip runs through the cut and

    parity(k+1) = (parity(k) + n(k)) mod 2      600 of 600 boundaries

This module therefore emits **even-length batches** (`CAP` is 52 and the step
is `CAP - STRIP_OVERLAP` = 50, both even), which keeps every batch at parity 0
and takes the question off the table. The last batch of a mesh may be odd; it
has no successor.

What a caller owns
------------------
Positions, normals, texture coordinates, the two influence words, and which
triangles exist. **Everything else is computed** and this module offers no
knob for any of it: the codes, the cycles, the element counts, the padding,
`qwc`, `ITOP`, the batch split, the strip seam and the ADC bits.

Stdlib-only.
"""
import collections
import struct

from . import ps2mesh

#: Vertices in one batch. Measured cap; a batch may hold fewer and the last
#: one usually does.
CAP = 52

#: Vertices a continuation batch repeats from its predecessor.
STRIP_OVERLAP = 2

#: Vertices a new batch adds. Even, which is what keeps the strip parity at 0.
STEP = CAP - STRIP_OVERLAP

#: How many of the least connected triangles `stripify` tries as the seed of
#: each strip, each at all three rotations. The seed is the only free choice
#: in a strip — everything after it is forced — so it is searched rather
#: than guessed.
#:
#: **Was 8, and "past that it does not move" was measured on one authored
#: car.** Re-measured 2026-08-30 on RETAIL geometry — every mesh of
#: `MSCL/CAR1.BGV`, 7,620 triangles, re-stripped from the triangle set the
#: shipped chain itself draws — it moves a long way and does not saturate
#: until 96:
#:
#:     seeds     8   1.5583 v/tri   0.6 s      ← what shipped
#:     seeds    48   1.4811          1.0 s     -4.95%
#:     seeds    64   1.4768          1.3 s     -5.23%
#:     seeds    96   1.4752          1.7 s     -5.33%
#:     seeds   128   1.4752          2.1 s     -5.33%  (no further gain)
#:     Criterion's own shipped order  1.5097
#:
#: So 8 was costing about 5% of every authored car's geometry, and 64 is
#: **better than the order Criterion shipped** (1.4768 against 1.5097) for
#: 0.7 s more on a whole car, against an 11 s build. 64 rather than 96
#: because it takes 98% of the available win and leaves headroom for models
#: denser than a retail car — the search is linear in this number.
#:
#: A single-fixture calibration is what made the old value look saturated:
#: one car is not a distribution. See `Reversing/Documentation/
#: SRC_AUTHORING_POSTMORTEM_2026-08-30.md`, failure class C.
SEED_CANDIDATES = 8

#: The seed counts `stripify` tries when the caller does not name one, keeping
#: whichever produces the shortest run.
#:
#: **No seed count dominates**, which is the same shape of answer
#: `model.rwstrip.choose` already reached for RenderWare's three generators.
#: A bigger search is worth about 5% on real vehicle geometry and costs about
#: 1% on a regular grid, because the greedy "most triangles per vertex" score
#: fragments a uniform mesh that a corner-first order walks cleanly:
#:
#:     retail MSCL/CAR1.BGV, 7,620 tri     8: 1.5583   64: 1.4768   -5.23%
#:     20x20 grid                          8: 1.0975   64: 1.1100   +1.14%
#:     40x40 grid                          8: 1.0494   64: 1.0572   +0.74%
#:
#: Hardcoding either one is right on one population and wrong on the other --
#: and the old value of 8 was chosen from a single authored car, which is how
#: a 5% loss went unnoticed. Trying both costs one more pass and is never
#: worse than the better of them. Ties break on ladder order, so the result is
#: deterministic and the writer's determinism guarantee still holds.
SEED_LADDER = (8, 64)

#: The DMA tag id every render object declares — 732 of 732 on Generation 1,
#: and every Generation 2/3 block this module has re-emitted.
RET_TAG = 6

#: VIF codes, by their command byte.
CMD_NOP = 0x00
CMD_STCYCL = 0x01
CMD_ITOP = 0x04
CMD_STMOD = 0x05
CMD_MSCNT = 0x17
CMD_STROW = 0x30

#: `STMOD` modes. Offset mode is what biases the normal array.
STMOD_NONE = 0x00
STMOD_OFFSET = 0x11

#: `STCYCL` immediates: `(WL << 8) | CL`.
CYCLE_CL3 = 0x0103
CYCLE_CL6 = 0x0106

#: The row the first block installs, in all four lanes. `65536.0f`.
ROW_WORD = 0x47800000

#: `mrNormalShift`, `65537.0f` — constant on 2,572 of 2,572 Burnout 3 objects
#: and 3,511 of 3,511 Revenge ones. Subtracted from the biased normal.
NORMAL_SHIFT_WORD = 0x47800080

#: The normal quantizer the `STROW`/`mrNormalShift` pair implies exactly.
NORMAL_BIAS = 128
NORMAL_SCALE = 128.0

#: Texture coordinates are unsigned 12.4 fixed point: 4096 == 1.0. Restated
#: from `ps2mesh.UV_FIXED_SCALE` rather than re-derived.
UV_FIXED_SCALE = ps2mesh.UV_FIXED_SCALE

#: Bit 15 of the position's fourth lane suppresses the drawing kick.
ADC_BIT = ps2mesh.ADC_BIT

#: Quadwords per group of four vertices in the `V4-16` array. Four for a body
#: or a body part (UV even, influence A, UV odd, influence B); two for a wheel
#: (UV even, UV odd), which carries no deformation influence.
STRIDE_WITH_INFLUENCE = 4
STRIDE_UV_ONLY = 2

#: Padding unit. The VIF reads tags in quadwords and every measured payload is
#: padded to one.
QUADWORD = 16


class EncodeError(ValueError):
    """The chain cannot be built, with the reason stated."""


# ------------------------------------------------------------------ VIF codes

def code(cmd, num=0, imm=0):
    """One 32-bit VIF code."""
    return struct.pack("<I", ((cmd & 0xFF) << 24)
                       | ((num & 0xFF) << 16) | (imm & 0xFFFF))


NOP = code(CMD_NOP)
STROW = code(CMD_STROW)
MSCNT = code(CMD_MSCNT)


def unpack_code(vn, vl, num, addr, usn):
    """An `UNPACK`, with `flg` set — 24,003 of 24,003 measured.

    `flg` is not cosmetic: it makes the destination relative to `TOPS`, the
    VU1 double-buffer base. An encoder emitting 0 writes geometry over
    absolute VU1 memory instead of into the buffer the microprogram reads.
    """
    cmd = 0x60 | ((vn & 3) << 2) | (vl & 3)
    imm = (addr & 0x3FF) | (0x4000 if usn else 0) | 0x8000
    return code(cmd, num, imm)


def _pad(blob):
    over = len(blob) % QUADWORD
    return blob + b"\0" * (QUADWORD - over) if over else blob


# ----------------------------------------------------------------- the arrays

def pack_positions(positions, adc):
    """`n` position quadwords: xyz float, then the ADC word.

    `adc[i]` truthy sets bit 15 of the fourth lane, which is the only bit of
    that word this project has ever seen set on a vehicle.
    """
    if len(adc) != len(positions):
        raise EncodeError("%d positions and %d ADC flags"
                          % (len(positions), len(adc)))
    out = bytearray()
    for p, a in zip(positions, adc):
        out += struct.pack("<fffI", float(p[0]), float(p[1]), float(p[2]),
                           ADC_BIT if a else 0)
    return bytes(out)


def quantise_normal(component):
    """One normal component as the unsigned byte the VIF unpacks.

    The inverse of `(b - 128) / 128`, clamped to the byte. A component of
    exactly +1.0 has no exact code — 255 decodes to 0.9922 — which is why
    shipped normals are not exactly unit either.
    """
    b = int(round(component * NORMAL_SCALE)) + NORMAL_BIAS
    return 0 if b < 0 else (255 if b > 255 else b)


def pack_normals(normals):
    """`n * 3` bytes, padded to the quadword."""
    out = bytearray()
    for n in normals:
        out += bytes(quantise_normal(n[k]) for k in range(3))
    return _pad(bytes(out))


def quantise_uv(value):
    """One texture coordinate as its unsigned 12.4 word.

    Unsigned, so a negative coordinate has no representation. The corpus runs
    0 .. 12,288 (3.0) and the GS register repeats, so wrapping a negative into
    range is the caller's decision and not this module's: it refuses.
    """
    w = int(round(value * UV_FIXED_SCALE))
    if w < 0 or w > 0xFFFF:
        raise EncodeError(
            "texture coordinate %r quantises to %d, outside the unsigned "
            "16-bit the V4-16 array declares; wrap it before packing"
            % (value, w))
    return w


def pack_uv_influence(uvs, influence_a, influence_b, stride):
    """The `V4-16` array for one batch.

    Group `g` covers vertices `4g .. 4g+3` and holds, in order:

        stride 4   UV(even) · influence A · UV(odd) · influence B
        stride 2   UV(even) · UV(odd)

    A vertex's pair sits at lanes `2*(k//2)` and `+1` of the quadword
    `ps2mesh.car_uv_lanes` names, so the writer addresses exactly the two
    `u16` the reader took them from and the layout keeps one owner.

    `influence_a` / `influence_b` are the raw 16-bit words
    (`(weight << 8) | (zone * 4)`, `model.vehicledeform`'s encoding) and are
    ignored at stride 2.
    """
    if stride not in (STRIDE_WITH_INFLUENCE, STRIDE_UV_ONLY):
        raise EncodeError("stride %r is not one the corpus declares" % (stride,))
    count = len(uvs)
    groups = ps2mesh.car_uv_groups(count)
    elements = groups * stride
    words = [0] * (elements * 4)
    for vertex in range(count):
        quad, lane = ps2mesh.car_uv_lanes(vertex, stride)
        base = quad * 4 + lane
        u, v = uvs[vertex]
        words[base] = quantise_uv(u)
        words[base + 1] = quantise_uv(v)
    if stride == STRIDE_WITH_INFLUENCE:
        if len(influence_a) != count or len(influence_b) != count:
            raise EncodeError(
                "%d vertices but %d/%d influence words"
                % (count, len(influence_a), len(influence_b)))
        for vertex in range(count):
            group, k = divmod(vertex, ps2mesh.UV_GROUP)
            words[(stride * group + 1) * 4 + k] = influence_a[vertex] & 0xFFFF
            words[(stride * group + 3) * 4 + k] = influence_b[vertex] & 0xFFFF
    return struct.pack("<%dH" % len(words), *words), elements


# ------------------------------------------------------------------ the batch

#: One batch's logical content. `influence_a`/`influence_b` are empty for a
#: wheel, which is what selects the stride.
Batch = collections.namedtuple(
    "Batch", "positions adc normals uvs influence_a influence_b")


def batch_stride(batch):
    return (STRIDE_WITH_INFLUENCE if batch.influence_a or batch.influence_b
            else STRIDE_UV_ONLY)


def encode_batch(batch):
    """One batch's VIF codes and payloads, without its terminator."""
    n = len(batch.positions)
    if not 0 < n <= CAP:
        raise EncodeError("a batch holds 1..%d vertices, not %d" % (CAP, n))
    if len(batch.normals) != n or len(batch.uvs) != n:
        raise EncodeError(
            "%d positions, %d normals, %d texture coordinates -- a batch's "
            "three arrays each carry one element per vertex"
            % (n, len(batch.normals), len(batch.uvs)))
    stride = batch_stride(batch)
    uv_raw, elements = pack_uv_influence(batch.uvs, batch.influence_a,
                                         batch.influence_b, stride)
    out = bytearray()
    out += NOP + code(CMD_STMOD, 0, STMOD_NONE) + code(CMD_STCYCL, 0, CYCLE_CL3)
    out += unpack_code(3, 0, n, ps2mesh.POSITION_VU_ADDRESS, False)
    out += pack_positions(batch.positions, batch.adc)
    out += NOP + code(CMD_STMOD, 0, STMOD_OFFSET)
    out += code(CMD_STCYCL, 0, CYCLE_CL3)
    out += unpack_code(2, 2, n, ps2mesh.COLOUR_VU_ADDRESS, True)
    out += pack_normals(batch.normals)
    cycle = CYCLE_CL3 if stride == STRIDE_WITH_INFLUENCE else CYCLE_CL6
    out += NOP + code(CMD_STMOD, 0, STMOD_NONE) + code(CMD_STCYCL, 0, cycle)
    out += unpack_code(3, 1, elements, ps2mesh.CAR_UV_VU_ADDRESS, True)
    out += _pad(uv_raw)
    out += code(CMD_ITOP, 0, n)
    return bytes(out)


def encode_block(batches, first):
    """A whole `mpRenderDataFirst` or `mpRenderDataRest` chain.

    A `first` block installs the row the normal array's offset mode adds and
    ends its single batch with a `NOP`; a `rest` block ends every batch with
    `MSCNT`, which is what continues the microprogram.
    """
    if not batches:
        raise EncodeError("a render block holds at least one batch")
    if first and len(batches) != 1:
        raise EncodeError(
            "a first block holds exactly one batch -- 6,893 of 6,893 measured "
            "-- and this one has %d" % len(batches))
    body = bytearray()
    if first:
        body += struct.pack("<4I", ROW_WORD, ROW_WORD, ROW_WORD, ROW_WORD)
    for index, batch in enumerate(batches):
        body += encode_batch(batch)
        last = index == len(batches) - 1
        body += NOP if (first and last) else MSCNT
        body = bytearray(_pad(bytes(body)))
    qwc = len(body) // QUADWORD
    head = struct.pack("<II", (RET_TAG << 28) | qwc, 0)
    head += NOP + (STROW if first else NOP)
    return bytes(head) + bytes(body)


# --------------------------------------------------------------- the splitter

def split(count):
    """Batch ranges for `count` strip vertices, with the seam.

    A continuation repeats the previous batch's last two vertices, so the
    ranges overlap and the emitted total exceeds `count`. Every start is a
    multiple of `STEP`, which is even, so every batch inherits parity 0.
    """
    if count <= 0:
        raise EncodeError("no vertices to split")
    if count <= CAP:
        return [(0, count)]
    out, start = [], 0
    while start < count:
        stop = min(start + CAP, count)
        out.append((start, stop))
        if stop >= count:
            break
        start = stop - STRIP_OVERLAP
    return out


# ------------------------------------------------------------- stripification

def reverse(strip, suppressed):
    """A strip back to front, with its suppressions moved to match.

    **A flag does not travel with its vertex, it travels with its slot.** The
    flag at index `p` suppresses the triangle at slot `p - 2`, and reversing
    sends slot `k` to slot `n - 3 - k`, so `p` has to land at `n + 1 - p` --
    not at the `n - 1 - p` a vertex would. Getting that wrong is not a lost
    optimization, it draws triangles the mesh does not have, which is how it
    was found.

    The two leading flags fall off the end, which is right: they belong to
    whichever end is now the front, and `strip_run` sets those itself.
    """
    n = len(strip)
    moved = set(n + 1 - i for i in suppressed)
    return (list(reversed(strip)),
            set(i for i in moved if 2 <= i <= n - 1))


def stripify(triangles, seeds=None, pivots=True):
    """Strips for `triangles`, cheapest over `SEED_LADDER` unless `seeds` is
    given. See `_stripify_with` for the algorithm.

    `pivots=False` (RC23) is for a pipeline where a suppressed kick *ends* the
    winding run -- Generation 0/1, `ps2mesh.adc_ends_strip` -- so the pivot,
    which relies on the alternation running through the suppressed vertex,
    would draw its target reversed. The default is unchanged."""
    if seeds is not None:
        return _stripify_with(triangles, seeds, pivots=pivots)
    best = None
    for count in SEED_LADDER:
        strips = _stripify_with(triangles, count, pivots=pivots)
        cost = len(strip_run(strips)[0])
        if best is None or cost < best[0]:
            best = (cost, strips)
    return best[1]


def _stripify_with(triangles, seeds=SEED_CANDIDATES, pivots=True):
    """Triangle indices → `[(vertices, parity, suppressed)]`.

    `parity` is the run index the strip has to start at; `suppressed` is the
    set of positions in it whose kick carries `ADC` and therefore draws
    nothing.

    **A strip leaves through the edge its last two vertices name, and that
    edge is forced.** Once the first triangle and the first edge are chosen
    the whole walk is determined — so a plain greedy strip ends the moment
    that one path meets a used triangle or a boundary, and on a car body that
    is after two or three triangles. Three things follow, and each is worth
    about a tenth of the file:

    * **The pivot.** Appending one vertex with its kick suppressed makes the
      exit edge `(last, anything)`, so the strip can turn onto *any* unused
      triangle that touches its last vertex — one vertex, against the two a
      fresh strip spends before it draws anything. The suppressed slot still
      advances the alternation, so which of the target's two free vertices is
      appended selects the winding: either parity is reachable and nothing is
      refused. This is Burnout 3's own maneuver. 33% of the 47,748 vertices
      in four retail cars carry `ADC`, 14,881 of the 15,755 mid-batch, and one
      body mesh has 192 single flags against 141 pairs.
    * **Both ends, to a fixpoint.** Turning round is not idempotent — a pivot
      taken growing one way opens vertices the other way — so the walk
      alternates until neither end moves.
    * **The seed is the only choice the walk ever gets**, so it is searched
      rather than guessed: the least connected triangles remaining, each tried
      at all three rotations, keeping the start that carries the most
      triangles per vertex.

    Measured over the four LODs of an authored car, 7,200 triangles: 2.551
    vertices per triangle before, **1.734** after. Re-measured on RETAIL
    geometry 2026-08-30 — re-stripping the triangle set each shipped chain
    draws, which is the only comparison that holds the geometry constant --
    `MSCL/CAR1.BGV` streams **1.5097** vertices per triangle as Criterion
    ordered it, **1.5583** as this function ordered it at the old
    `SEED_CANDIDATES` of 8, and **1.4768** at 64. `strip_and_check` proves
    every mesh against the decoder's rule, so none of this is taken on trust.

    Over 12 retail cars and 85,858 triangles the whole writer — strips,
    batch seams, VIF codes and padding — emitted 48.29 bytes per triangle
    against Criterion's 46.44, a 4.0% overhead of which essentially all was
    this search being too small.

    This is not Criterion's stripifier and does not claim to be: theirs is
    `ORDERING` in `model.dmastage` and nobody has recovered it. It is *a*
    stripification, which is all the console needs. The VU reads a strip, not
    a particular strip.
    """
    edges = collections.defaultdict(list)
    at = collections.defaultdict(list)
    for index, tri in enumerate(triangles):
        a, b, c = tri
        for edge in ((a, b), (b, c), (c, a)):
            edges[frozenset(edge)].append(index)
        for vertex in set(tri):
            at[vertex].append(index)
    used = [False] * len(triangles)

    def degree(index):
        a, b, c = triangles[index]
        n = 0
        for edge in ((a, b), (b, c), (c, a)):
            n += sum(1 for j in edges[frozenset(edge)]
                     if j != index and not used[j])
        return n

    def follow(strip, par):
        """The best unused triangle continuing `strip` across its exit edge.

        **The candidate is accepted only if the strip would draw it in its own
        winding.** Sharing an edge is not enough: across a seam where the two
        triangles disagree about that edge's direction, appending the apex
        emits the neighbor reversed, and a reversed face is a face the console
        does not draw. The check is the decoder's own rule, so a candidate
        cannot pass here and fail in `run_triangles`.
        """
        a, b = strip[-2], strip[-1]
        position = len(strip) - 2
        best = None
        for index in edges.get(frozenset((a, b)), ()):
            if used[index]:
                continue
            rest = [v for v in triangles[index] if v not in (a, b)]
            if len(rest) != 1:
                continue                      # a degenerate or repeated tri
            apex = rest[0]
            drawn = (b, a, apex) if (par + position) % 2 else (a, b, apex)
            if canonical(drawn) != canonical(triangles[index]):
                continue
            d = degree(index)
            if best is None or d < best[0]:
                best = (d, index, apex)
        if best is None:
            return None
        return best[1], best[2]

    def pivot(strip, par):
        """Turn onto any unused triangle touching the strip's last vertex.

        Returns `(triangle, suppressed_vertex, apex)`: the suppressed vertex is
        appended first and draws nothing, and the apex then draws the target.
        """
        hub = strip[-1]
        flip = (par + len(strip) - 1) % 2
        best = None
        for index in at.get(hub, ()):
            if used[index]:
                continue
            tri = triangles[index]
            h = tri.index(hub)
            p, q = tri[(h + 1) % 3], tri[(h + 2) % 3]
            if p == hub or q == hub or p == q:
                continue                      # degenerate; nothing to draw
            # parity 0 draws (hub, x, apex); parity 1 draws (x, hub, apex).
            x, apex = (q, p) if flip else (p, q)
            d = degree(index)
            if best is None or d < best[0]:
                best = (d, index, x, apex)
        if best is None:
            return None
        return best[1], best[2], best[3]

    def grow(strip, par, suppressed, taken):
        while True:
            step = follow(strip, par)
            if step is not None:
                index, apex = step
                used[index] = True
                taken.append(index)
                strip.append(apex)
                continue
            if not pivots:
                return strip
            turn = pivot(strip, par)
            if turn is None:
                return strip
            index, x, apex = turn
            strip.append(x)                   # suppressed: it draws nothing
            suppressed.add(len(strip) - 1)
            used[index] = True
            taken.append(index)
            strip.append(apex)

    def walk(seed, rot):
        """One whole strip from `seed` at rotation `rot`, grown both ends."""
        taken = [seed]
        used[seed] = True
        tri = triangles[seed]
        strip = [tri[rot % 3], tri[(rot + 1) % 3], tri[(rot + 2) % 3]]
        par, suppressed = 0, set()
        before = -1
        while len(strip) != before:
            before = len(strip)
            grow(strip, par, suppressed, taken)
            n = len(strip)
            strip, suppressed = reverse(strip, suppressed)
            par ^= n % 2
        return strip, par, suppressed, taken

    strips = []
    remaining = set(range(len(triangles)))
    while remaining:
        # Least connected first, and by index on a tie, so one mesh always
        # produces one file.
        order = sorted(remaining, key=lambda i: (degree(i), i))[:max(1, seeds)]
        best = None
        for seed in order:
            for rot in range(3):
                strip, par, suppressed, taken = walk(seed, rot)
                score = (len(taken) / float(len(strip)), len(taken),
                         -seed, -rot)
                if best is None or score > best[0]:
                    best = (score, strip, par, suppressed, list(taken))
                for index in taken:
                    used[index] = False
        _score, strip, par, suppressed, taken = best
        for index in taken:
            used[index] = True
            remaining.discard(index)
        strips.append((strip, par, suppressed))
    return strips


def strip_run(strips):
    """Concatenate strips into one vertex run, with the ADC flags for it.

    Two rules, and each exists because breaking it draws the wrong surface:

    * **a strip's first two vertices carry the ADC bit**, because the
      triangles they would complete reach back into the previous strip. That
      is the pattern the corpus itself uses at 4,970 of its own batch starts;
    * **a strip draws its triangles mirrored if it starts at the wrong run
      parity**, because the alternation counts the run's index and the strip
      counts its own.

    The second used to cost a repeated vertex per strip. It does not have to.
    Reversing a strip flips its winding exactly when its length is odd, so an
    **odd strip fits either parity and an even one is fixed**; scheduling the
    odd ones into the gaps leaves almost nothing to pad — 6 vertices over an
    entire car, against one per strip before.

    Returns `(indices, adc)`.
    """
    fixed = {0: [], 1: []}
    jokers = []
    for strip, par, suppressed in strips:
        if len(strip) < 3:
            continue
        if len(strip) % 2:
            jokers.append((strip, par, suppressed))
        else:
            fixed[par].append((strip, par, suppressed))

    indices, adc, parity = [], [], 0
    while fixed[0] or fixed[1] or jokers:
        if fixed[parity]:
            pick = fixed[parity].pop()
        elif jokers:
            strip, par, suppressed = jokers.pop()
            if par != parity:
                strip, suppressed = reverse(strip, suppressed)
                par ^= 1
            pick = (strip, par, suppressed)
        else:
            # Nothing fits: one repeated vertex, itself suppressed, moves the
            # run on by one. Cheaper than reasoning about a flipped parity,
            # and it cannot be got wrong.
            indices.append(indices[-1] if indices else 0)
            adc.append(True)
            parity ^= 1
            continue
        strip, _par, suppressed = pick
        for k, vertex in enumerate(strip):
            indices.append(vertex)
            adc.append(k < 2 or k in suppressed)
        parity = (parity + len(strip)) % 2
    return indices, adc


def run_triangles(indices, adc):
    """The triangles a `(indices, adc)` run draws. The decoder's own rule.

    Used as the acceptance oracle: what this returns must equal the triangle
    set the caller asked for, which is what makes `stripify` checkable without
    a console.
    """
    out = []
    for i in range(2, len(indices)):
        if adc[i]:
            continue
        a, b, c = indices[i - 2], indices[i - 1], indices[i]
        if i % 2:
            a, b = b, a
        if a == b or b == c or a == c:
            continue
        out.append((a, b, c))
    return out


def canonical(tri):
    """A triangle as a rotation-invariant, reflection-sensitive key.

    Winding matters — a strip that produced every triangle with the opposite
    facing would pass a set comparison that ignored it — so the key rotates
    to put the smallest index first and does not sort.
    """
    a, b, c = tri
    if b < a and b <= c:
        a, b, c = b, c, a
    elif c < a and c <= b:
        a, b, c = c, a, b
    return (a, b, c)


def strip_and_check(triangles):
    """`(indices, adc)` for `triangles`, proved to draw exactly them.

    Raises `EncodeError` naming the count that differs. This is the gate that
    makes an authored mesh's topology a measurement rather than a hope.
    """
    strips = stripify(triangles)
    indices, adc = strip_run(strips)
    want = collections.Counter(canonical(t) for t in triangles)
    got = collections.Counter(canonical(t) for t in run_triangles(indices, adc))
    if want != got:
        missing = sum((want - got).values())
        extra = sum((got - want).values())
        raise EncodeError(
            "the strip draws %d triangle(s) the mesh does not have and misses "
            "%d it does, over %d triangles -- the stripification is wrong and "
            "the geometry is not emitted"
            % (extra, missing, len(triangles)))
    return indices, adc


# ----------------------------------------------------------------- the oracle

def reencode(payload, block, first):
    """Rebuild a walked block from its own arrays. The proof, not a helper.

    Returns the bytes. A caller compares them with the payload's own and a
    difference is a defect in this module, never in the file.
    """
    batches = []
    for record in ps2mesh.batches(block):
        n = record.position.num
        positions, adc = [], []
        base = record.position.payload_offset
        for i in range(n):
            x, y, z, w = struct.unpack_from("<fffI", payload, base + i * 16)
            positions.append((x, y, z))
            adc.append(bool(w & ADC_BIT))
        # `record.normal`, not `record.colour`. Until 2026-08-25 the reader
        # filed this array under color — the world pipeline's role at the
        # same VU address — while this module read it back as the normals it
        # is. The two agreed only because both named the same UNPACK.
        nbase = record.normal.payload_offset
        normals = [tuple((payload[nbase + i * 3 + k] - NORMAL_BIAS)
                         / NORMAL_SCALE for k in range(3)) for i in range(n)]
        stride = ps2mesh.car_uv_stride(record.uv.num, n)
        ubase = record.uv.payload_offset
        words = struct.unpack_from("<%dH" % (record.uv.num * 4), payload, ubase)
        uvs, infl_a, infl_b = [], [], []
        for vertex in range(n):
            quad, lane = ps2mesh.car_uv_lanes(vertex, stride)
            uvs.append((words[quad * 4 + lane] / UV_FIXED_SCALE,
                        words[quad * 4 + lane + 1] / UV_FIXED_SCALE))
            if stride == STRIDE_WITH_INFLUENCE:
                group, k = divmod(vertex, ps2mesh.UV_GROUP)
                infl_a.append(words[(stride * group + 1) * 4 + k])
                infl_b.append(words[(stride * group + 3) * 4 + k])
        batches.append(Batch(positions, adc, normals, uvs, infl_a, infl_b))
    return encode_block(batches, first)
