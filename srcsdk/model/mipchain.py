r"""
srcsdk.model.mipchain — a Generation 2/3 PS2 texture's mip levels, regenerated
when its level 0 is edited.

The defect this closes
----------------------
`textureedit.plan_raster` writes **level 0** of a raster: `width * height *
depth / 8` bytes at `cpPixels`. A Generation 2/3 PS2 `CGtTexture` (Burnout 3,
Revenge, Dominator `STATIC.DAT`) almost always carries a mip chain behind that
level, so an edited texture showed the new picture up close and the old one at
a distance. This module states the chain, rebuilds every level below 0 from the
edited picture, and hands `textureedit.plan_sites` one substitution per level
— never changing a size, a pointer, a GS register or the CLUT.

What the record says (observed, 2026-10-24)
-------------------------------------------
Population: every PS2 `CGtTexture` of every held **retail** Generation 2/3 PS2
build — Burnout 3, Revenge and Dominator, six regional builds each (18 builds,
3,096 files): 108,996 `STATIC.DAT` records, 2,400 `ENVIRO.DAT` texture members
and 1,884 `PVEH` vehicle textures. Measured 2026-10-24 by a read-only census
kept outside the repository; `tests/test_mipchain.py` re-runs the chain census
on the three NTSC-U retail builds (`RetailChainCensus`) and the edit, decode
and refusal checks on Burnout 3 `AS/C2_V1` and `AS/C3_V1`.

**Every record is accounted for** (re-measured 2026-10-24 through
`static_survey` / `enviro_survey` over the same 18 builds): 108,960 of the
108,996 `STATIC.DAT` records are offered (103,884 with a chain) and the other
**36 are refused with a sentence** — their level 0 is stored padded (24 at
16x64 → 32x64, 12 at 16x32 → 32x32); 1,794 `ENVIRO.DAT` members are offered
and the 606 at 32 bpp are refused by name. Nothing is dropped silently.

* **cFormat bit 7 (+0x23) is the mip flag**, and only track textures set it:
  103,920 of 108,996 `STATIC.DAT` records; 0 of 1,794 indexed `ENVIRO.DAT`
  members (the other 606 are 32 bpp); 0 of 1,884 vehicle textures.
* **maxMipLevel (+0x4A) is MXL << 2** with the low two bits 0 on every record,
  and MXL + 1 equals the number of GS transfers the payload chain holds, on
  112,674 of 112,674 indexed records. Chains of 2 to 6 levels.
* **Each level is its own GS transfer** (`model.rasterchain`): a level's
  logical extent halves, and its stored extent is padded to **at least 32
  texels wide at 4 bpp, 16 at 8 bpp, and 8 tall** (16x16 → 32x16, 8x8 → 32x8
  at 4 bpp; 8x8 → 16x8 at 8 bpp), on 112,674 of 112,674. The padding texels
  are **zero** wherever a level is padded (8,705 + 909 distinct levels).
* **The levels share one upload rectangle.** Their packets' TRXPOS place them
  side by side in one PSMCT16 (4 bpp) or PSMCT32 (8 bpp) buffer (the entry's
  BITBLTBUF DPSM is 2 or 0), e.g. a 128x128 4-bpp texture: level 0 at (0, 0),
  1 at (0, 64), 2 at (32, 64), 3 at (48, 64), 4 at (48, 72). Level 0 is at
  (0, 0) on 103,920 of 103,920 mipmapped records, the levels inside one upload
  entry sit at distinct positions on all of them, and a level below 0 sits
  off the origin on 103,896 (the other 24 keep every level at (0, 0); not
  examined further).
  Decoding each level on its own at its padded extent
  is therefore an *inferred* equivalence (a level starts on a GS block, and a
  block's internal layout does not depend on the buffer width); the
  correlation below is what supports it, and `swizzle(unswizzle(raw)) == raw`
  holds for every level of every distinct payload (29,488 of 29,488).
* **One CLUT per record, after the chain**, and `palette` points at its data on
  112,674 of 112,674. Every level indexes it; no level has a palette of its
  own. The gap between the last level and the CLUT packet is 0 to 112 bytes.
* **The mip table at +0x24** (HeartWorthBreaking's digest, register S56, Part C
  §0.5 and Part D §3.2; field named `originalPixels` reused by the PS2 driver
  in our reply §5.1) is not a per-level table: it is the list of **DMA upload
  entries**, 0x40 bytes each from +0x10, each with its EE payload pointer at
  `mips + 0x44 + 0x40k` (confirmed) and a quadword count (the DMA tag's
  QWC) at `mips + 0x40 + 0x40k` that
  covers exactly the transfers it groups. Entry 0 is the first level's packet
  on every record; a 4-bpp texture's CLUT is its own last entry and an 8-bpp
  texture's CLUT rides in the entry of the last levels. Typical grouping:
  `[L0..L4][CLUT]` (4 bpp, 128x128), `[L0][L1..L5][CLUT]` (4 bpp, 256x256),
  `[L0..L4 CLUT]` (8 bpp, 128x128). The digest's "word at +8 = count + 1" holds
  on 17,676 of 103,920 mipmapped records; what holds on all 112,674 is
  **+8 = the number of entries carrying a level, plus one** (a qualification,
  not a contradiction: the two agree whenever the CLUT shares an entry).

Nothing here moves any of those: a regenerated level is written into its own
transfer's data, in place, at the same length. Pointers, quadword counts,
TRXPOS/TRXREG,
BITBLTBUF, TEX0, MIPTBP1/2, K and MXL are not touched.

The filter (correlated, same population, 5,919 distinct mipmapped payloads)
--------------------------------------------------------------------------
Each shipped level k ≥ 1 was compared with candidates computed from the
shipped level 0, per texel (53.6 M texels over 23,569 levels):

    candidate                                   index identity  mean |d|
    box 2^k, alpha in GS units (0..128), nearest     0.799        2.27
    box 2^k, alpha doubled (0..255), nearest         0.792        2.39
    point sample, top-left                           0.371       13.88
    point sample, centre                             0.383       12.99
    (gamma-correct and premultiplied boxes, on three tracks: worse than both)

`mean |d|` is per channel on 0..255 with alpha doubled, as `pixels.clut_rgba`
decodes it. So the shipped mips are a **box filter of level 0, re-quantized to
the texture's own CLUT** — not a bit-exact one (20% of texels pick a different
entry; the authoring tool's quantizer is unmeasured), and the filter here is
the best of the measured candidates, not a recovered one. It is also the rule
HeartWorthBreaking's digest uses for its own resolution halving (Part D §3.5,
"TR-2 resample": a 2x2 box average re-quantized to the texture's own palette,
nearest colour including alpha; register S56) — reached there for a different
purpose, so a second witness to the recipe, not to its bit-exactness. The
same sweep is
the swizzle control: decoding a level *without* the page interleave scores
28.8 to 66.1 against the box reference, against 1.45 to 2.94 with it.

**Not every shipped level is a downsample.** 1,182 of 23,569 levels move a
channel's mean by more than 10 from the box reference (a box filter preserves
the mean), 1,151 of them in alpha only: 832 more opaque than the box (the
alpha-tested look kept at distance) and 324 less (a deliberate fade — e.g.
Burnout 3 `AS/C3_V1` `water`..`water8`, alpha 175 → 104 → 62 → 37 → 23).
Regenerating such a level replaces that authored treatment with a plain box;
`LevelResult.authored` reports it per level rather than hiding it.

How a level is rebuilt
----------------------
**Only where the picture moved, by default** (`CHANGED`). A level-k texel
depends on one 2^k x 2^k block of level 0; if no texel of that block changed,
the shipped texel is kept, and the rest are recomputed from the edited level 0.
The result is a downsample of the edited picture everywhere — kept texels came
from the same unchanged block — and the plan stays a diff (`textureedit`'s
*only write what moved*). `ALL` rebuilds every texel of every level.

Re-quantization is to **the palette the CLUT will hold after the edit** (the
edited image's own palette — the texture's, not a neighbour's: every record
has its own CLUT, and `mu8NumPalettes` is 1 on every track texture, our reply
§5.1), by squared distance in GS units, ties to the lowest index. Padding
texels keep their stored values (zero on every shipped level).

**An unedited level 0 regenerates nothing.** `textureedit.plan_sites` asks this
module only when level 0's pixels moved, so an unedited round trip stays
byte-identical even though the shipped mips are not this filter's output.

What is NOT proven
------------------
**That the console samples the regenerated levels as intended is unmeasured.**
No runtime check was made: no emulator run, no GS dump, no screenshot at
distance. What is established is that the bytes are written where the
shipped bytes were, in the layout the shipped bytes decode under, and that
they decode — through this SDK's own reader — to a box downsample of the edited
picture. A byte-exact round trip proves the reader and writer agree with each
other and nothing about the console. Whether the GS reads each level through
the record's MIPTBP/TBW exactly as the per-level decode assumes is an inferred
equivalence (above); whether K, the LOD bias and the authored alpha treatments
interact with a plain box as they did with the shipped mips is unmeasured.

Stdlib-only. No I/O.
"""
import collections
import struct

from . import pixels as px
from . import rasterchain
from . import texture as _texture
from ..core.counts import counted

#: Regenerate the texels whose level-0 footprint changed (default), or all.
CHANGED = "changed"
ALL = "all"
MODES = (CHANGED, ALL)

#: The filter, in one sentence a report can print.
FILTER = ("box %s over level 0, alpha in GS units (0..128), nearest CLUT "
          "entry by squared RGBA distance, ties to the lowest index")

#: A channel-mean move beyond this marks a shipped level as authored rather
#: than downsampled (a box preserves the mean; 1,182 of 23,569 shipped levels
#: exceed it, 1,151 in alpha only).
AUTHORED_SHIFT = 10.0

#: `CGtTexture` fields this module reads (our reply §5.1; the digest's Part C
#: §0.5 for the table).
CFORMAT_AT = 0x23
MIP_TABLE_AT = 0x24
MAX_MIP_LEVEL_AT = 0x4A
MIP_ENTRY_BYTES = 0x40
MIP_ENTRIES_AT = 0x10
MIP_ENTRY_POINTER = 0x34          # mips + 0x10 + 0x40k + 0x34 = mips + 0x44 + 0x40k
MIP_TABLE_LIMIT = 16              # the loader refuses more (digest Part C §0.5)


class ChainRefused(ValueError):
    """The record's chain is not the shape this module rebuilds."""


#: One level as stored: `data` is the absolute offset of its texels, `length`
#: their byte count, `padded` the stored extent, `logical` the mip's own.
Level = collections.namedtuple("Level", "k data length padded logical")

#: What regeneration did to one level. `authored` is the shipped level's
#: largest channel-mean move from a box of the shipped level 0 when it exceeds
#: `AUTHORED_SHIFT`, else 0.0.
LevelResult = collections.namedtuple(
    "LevelResult", "k logical padded offset length bytes_changed "
                   "texels_regenerated texels_changed authored")


def padded_extent(width, height, depth):
    """The stored extent of a `width x height` level (observed rule above)."""
    return (max(width, 32 if depth == 4 else 16), max(height, 8))


_BIJECTIVE = {}


def _bijective(width, height):
    key = (width, height)
    got = _BIJECTIVE.get(key)
    if got is None:
        offs = px.ps2_page_offsets(width, height)
        got = sorted(offs) == list(range(width * height))
        _BIJECTIVE[key] = got
    return got


def _u32(blob, at):
    return struct.unpack_from("<I", blob, at)[0]


def chain_of(blob, texture):
    """The levels of one PS2 `CGtTexture`, checked against its own record.

    Raises `ChainRefused` naming the first disagreement: a chain whose stored
    shape is not the measured one is refused rather than rewritten.
    """
    if getattr(texture, "family", None) is not None or texture.depth not in (4, 8):
        raise ChainRefused("not an indexed PS2 record")
    o = texture.offset
    chain = rasterchain.source_levels(blob, texture)
    clut = rasterchain.source_clut(blob, texture)
    return _chain(blob, o, texture.width, texture.height, texture.depth,
                  chain, clut, o + texture.pixels, o + texture.palette,
                  lambda pointer: o + pointer if pointer else None)


def pss_chain_of(blob, raster, offset_of):
    """The levels of one Burnout 2 PS2 `.pss` `RwRaster`, checked the same way.

    **The same record and the same chain as a `CGtTexture`**, measured
    2026-10-24 over every held Burnout 2 PS2 `.pss` — 5,164 of 5,164 flagged
    retail NTSC-U rasters read; the counts and the filter evidence are in
    `tests/test_b2worldmips.py`, which re-runs them: cFormat bit 7 at +0x23,
    MXL << 2 at +0x4A,
    one GS transfer per level, padded by the same rule, side by side in one
    upload rectangle, one CLUT after the chain, and a DMA upload table at
    +0x24. The one difference is addressing: a Generation 2/3 record states
    `pixels`, `palette` and the table **relative to itself**, and a `.pss`
    raster states **file pointers**, which `offset_of` (the parsed world's
    `offset_of`, through its relocation base) resolves — the same rule the
    codec already applies to `mpPixels` / `mpPalette`.
    """
    if raster.depth not in (4, 8) or not raster.pixels_offset \
            or not raster.palette_offset:
        raise ChainRefused("not an indexed PS2 raster")
    if getattr(raster, "gx_format", None) is not None or \
            getattr(raster, "dxt_format", None) is not None:
        raise ChainRefused("not a PS2 raster")
    return _chain(blob, raster.offset, raster.width, raster.height,
                  raster.depth, rasterchain.levels(blob, raster),
                  rasterchain.clut(blob, raster), raster.pixels_offset,
                  raster.palette_offset,
                  lambda pointer: offset_of(pointer) if pointer else None)


def _chain(blob, o, width, height, depth, chain, clut, pixels_at, palette_at,
           resolve):
    """The checks both records share. `resolve(pointer)` turns a stored
    pointer (the mip table's and its entries') into a file offset or None."""
    if not chain or clut is None:
        raise ChainRefused("the payload does not open with GS transfers")
    if chain[0].data != pixels_at or clut.data != palette_at:
        raise ChainRefused("cpPixels / palette do not land on the transfers")
    mxl = blob[o + MAX_MIP_LEVEL_AT] >> 2
    want = mxl + 1 if blob[o + CFORMAT_AT] & 0x80 else 1
    if len(chain) != want:
        raise ChainRefused("the record declares %s and the payload "
                           "holds %d" % (counted(want, "level"), len(chain)))
    out = []
    for k, t in enumerate(chain):
        logical = rasterchain.mip_extent(width, height, k)
        pad = padded_extent(logical[0], logical[1], depth)
        if t.extent != pad or t.length != pad[0] * pad[1] * depth // 8:
            raise ChainRefused("level %d is stored %dx%d (%d B); the measured "
                               "layout pads %dx%d to %dx%d"
                               % ((k,) + t.extent + (t.length,) + logical + pad))
        if not _bijective(*pad):
            raise ChainRefused("the page interleave is not a bijection at %dx%d"
                               % pad)
        out.append(Level(k, t.data, t.length, pad, logical))
    # the DMA upload entries: every pointer on one of this record's packets
    m = resolve(_u32(blob, o + MIP_TABLE_AT))
    if m is None or m + MIP_ENTRIES_AT > len(blob):
        raise ChainRefused("no mip table at +0x24")
    count = _u32(blob, m)
    if not 0 < count <= MIP_TABLE_LIMIT or \
            m + MIP_ENTRIES_AT + MIP_ENTRY_BYTES * count > len(blob):
        raise ChainRefused("the mip table holds %d entries" % count)
    packets = set(t.packet for t in chain) | {clut.packet}
    ptrs = [resolve(_u32(blob, m + MIP_ENTRIES_AT + MIP_ENTRY_BYTES * k
                         + MIP_ENTRY_POINTER)) for k in range(count)]
    if ptrs[0] != chain[0].packet or not all(p in packets for p in ptrs):
        raise ChainRefused("an upload entry points off this record's packets")
    return tuple(out)


def decode_level(blob, level, depth):
    """`(indices, w, h)` of one level, cropped to its logical extent."""
    raw = blob[level.data:level.data + level.length]
    pw, ph = level.padded
    idx = (px.unswizzle8(raw, pw, ph) if depth == 8
           else px.unswizzle4(raw, pw, ph))
    w, h = level.logical
    return bytes(b for y in range(h) for b in idx[y * pw:y * pw + w]), w, h


def _gs(palette):
    """RGBA with alpha back in the GS's 0..128 units."""
    return [(r, g, b, (a + 1) // 2) for (r, g, b, a) in palette]


def _sums(indices, width, height, gs):
    """Level-1 block sums of level-0 colours: `[(r, g, b, a)]`, row-major."""
    w, h = max(1, width >> 1), max(1, height >> 1)
    out = []
    for y in range(h):
        r0 = 2 * y * width
        r1 = r0 + width
        for x in range(w):
            a = gs[indices[r0 + 2 * x]]
            b = gs[indices[r0 + 2 * x + 1]]
            c = gs[indices[r1 + 2 * x]]
            d = gs[indices[r1 + 2 * x + 1]]
            out.append((a[0] + b[0] + c[0] + d[0], a[1] + b[1] + c[1] + d[1],
                        a[2] + b[2] + c[2] + d[2], a[3] + b[3] + c[3] + d[3]))
    return out, w, h


def _halve(sums, width, height):
    w, h = max(1, width >> 1), max(1, height >> 1)
    out = []
    for y in range(h):
        r0 = 2 * y * width
        r1 = r0 + width
        for x in range(w):
            a, b = sums[r0 + 2 * x], sums[r0 + 2 * x + 1]
            c, d = sums[r1 + 2 * x], sums[r1 + 2 * x + 1]
            out.append(tuple(a[i] + b[i] + c[i] + d[i] for i in range(4)))
    return out, w, h


def _ladder(indices, width, height, depth_levels, gs):
    """`[(sums, w, h)]` for levels 1..depth_levels-1. Exact integers."""
    out = []
    if depth_levels < 2:
        return out
    cur = _sums(indices, width, height, gs)
    out.append(cur)
    for _ in range(2, depth_levels):
        cur = _halve(*cur)
        out.append(cur)
    return out


def _nearest(total, n, gs, memo):
    """The CLUT entry nearest `total / n`: argmin sum (total - n*p)^2."""
    got = memo.get((n, total))
    if got is not None:
        return got
    best, best_d = 0, None
    for i, p in enumerate(gs):
        d = ((total[0] - n * p[0]) ** 2 + (total[1] - n * p[1]) ** 2
             + (total[2] - n * p[2]) ** 2 + (total[3] - n * p[3]) ** 2)
        if best_d is None or d < best_d:
            best, best_d = i, d
    memo[(n, total)] = best
    return best


def reference(indices, width, height, palette, levels):
    """`[indices of level k]` for k in 1..levels-1: the filter, all texels.

    The reference a test compares against; `plan_levels` uses the same
    arithmetic restricted to the texels that need it.
    """
    gs = _gs(palette)
    memo = {}
    out = []
    for k, (sums, w, h) in enumerate(_ladder(indices, width, height, levels, gs),
                                     start=1):
        n = 4 ** k
        out.append(bytes(_nearest(s, n, gs, memo) for s in sums))
    return out


def _dirty(old, new, width, height, levels):
    """Per level k >= 1, a list of booleans: did the 2^k block move?"""
    cur = [a != b for a, b in zip(old, new)]
    w, h = width, height
    out = []
    for _ in range(1, levels):
        nw, nh = max(1, w >> 1), max(1, h >> 1)
        nxt = []
        for y in range(nh):
            r0 = 2 * y * w
            r1 = r0 + w
            for x in range(nw):
                nxt.append(cur[r0 + 2 * x] or cur[r0 + 2 * x + 1]
                           or cur[r1 + 2 * x] or cur[r1 + 2 * x + 1])
        out.append(nxt)
        cur, w, h = nxt, nw, nh
    return out


def _authored(old_palette, shipped, sums, k):
    """Largest channel-mean move of a shipped level (its texels `shipped`)
    from the mean of the box of the shipped level 0 (`sums`), or 0.0 when it
    is within `AUTHORED_SHIFT`."""
    gs = _gs(old_palette)
    n = len(shipped)
    if not n:
        return 0.0
    got = [0, 0, 0, 0]
    for i in shipped:
        p = gs[i]
        for c in range(4):
            got[c] += p[c]
    ref = [0, 0, 0, 0]
    for s in sums:
        for c in range(4):
            ref[c] += s[c]
    # alpha back to the 0..255 scale `pixels.clut_rgba` decodes it on, so the
    # threshold means the same thing on every channel
    move = max(abs(got[c] / n - ref[c] / (n * 4 ** k)) * (2 if c == 3 else 1)
               for c in range(4))
    return move if move > AUTHORED_SHIFT else 0.0


def plan_levels(blob, levels, old_indices, image, what="", mode=CHANGED,
                old_palette=None):
    """`(substitutions, results)` rebuilding levels 1.. from `image`.

    `levels` is `chain_of`'s answer, `old_indices` the stored level 0 (logical,
    row-major), `image` the edited level 0 (`texture.Image`, same extent and
    depth). `old_palette` is the stored CLUT, for the `authored` flag only.
    Raises `ChainRefused` when the image does not fit the chain.
    """
    from . import textureedit as te
    if mode not in MODES:
        raise ValueError("mode is %r; one of %s" % (mode, ", ".join(MODES)))
    w0, h0 = levels[0].logical
    if (image.width, image.height) != (w0, h0):
        raise ChainRefused("the image is %dx%d and level 0 is %dx%d"
                           % (image.width, image.height, w0, h0))
    depth = image.depth
    gs = _gs(image.palette)
    if len(gs) < _texture.CLUT_ENTRIES[depth]:
        gs = gs + [(0, 0, 0, 0)] * (_texture.CLUT_ENTRIES[depth] - len(gs))
    gs = gs[:_texture.CLUT_ENTRIES[depth]]
    new = image.indices[:w0 * h0]
    ladder = _ladder(new, w0, h0, len(levels), gs)
    old_ladder = (_ladder(old_indices, w0, h0, len(levels), _gs(old_palette))
                  if old_palette is not None else None)
    dirty = (_dirty(old_indices, new, w0, h0, len(levels)) if mode == CHANGED
             else None)
    memo = {}
    subs, results = [], []
    what = what or image.name or "texture"
    for k in range(1, len(levels)):
        lv = levels[k]
        pw, ph = lv.padded
        mw, mh = lv.logical
        raw = blob[lv.data:lv.data + lv.length]
        stored = bytearray(px.unswizzle8(raw, pw, ph) if depth == 8
                           else px.unswizzle4(raw, pw, ph))
        sums, sw, sh = ladder[k - 1]
        if (sw, sh) != (mw, mh):
            raise ChainRefused("level %d is %dx%d and the filter made %dx%d"
                               % (k, mw, mh, sw, sh))
        n = 4 ** k
        regenerated = changed = 0
        shipped = []
        for y in range(mh):
            for x in range(mw):
                i = y * mw + x
                at = y * pw + x
                shipped.append(stored[at])
                if dirty is not None and not dirty[k - 1][i]:
                    continue
                got = _nearest(sums[i], n, gs, memo)
                regenerated += 1
                if got != stored[at]:
                    changed += 1
                    stored[at] = got
        after = (px.swizzle8(bytes(stored), pw, ph) if depth == 8
                 else px.swizzle4(bytes(stored), pw, ph))
        if len(after) != lv.length:
            raise ChainRefused("level %d encodes to %d bytes; the transfer "
                               "holds %d" % (k, len(after), lv.length))
        authored = (_authored(old_palette, shipped, old_ladder[k - 1][0], k)
                    if old_ladder is not None else 0.0)
        moved = 0
        if after != raw:
            sub = te._narrow(lv.data, raw, after, "%s level %d" % (what, k),
                             te.PIXELS, what)
            subs.append(sub)
            moved = len(sub.after)
        results.append(LevelResult(k, lv.logical, lv.padded, lv.data,
                                   lv.length, moved, regenerated, changed,
                                   round(authored, 2)))
    return subs, results


def explain(results, mode=CHANGED):
    """One line per level, for `textureedit.Plan.explain`."""
    out = []
    for r in results:
        line = ("level %d %dx%d (stored %dx%d): %s rebuilt, %d "
                "changed, %s at +0x%X"
                % ((r.k,) + tuple(r.logical) + tuple(r.padded)
                   + (counted(r.texels_regenerated, "texel"), r.texels_changed,
                      counted(r.bytes_changed, "byte"), r.offset)))
        if r.authored:
            line += ("; the shipped level was not a box downsample (a channel "
                     "mean moved %.1f) and its authored treatment is replaced"
                     % r.authored)
        out.append(line)
    return out


# ---- producers: STATIC.DAT and ENVIRO.DAT ---------------------------------
#: Platform words for the refusal a non-PS2 file gets, keyed by
#: `gen23raster.family`.
_PLATFORM = {"xbox": "Xbox", "x360": "Xbox 360", "psp": "PSP"}


def _site(texture, blob, name, scalars):
    """`(RasterSite, None)` or `(None, Unwritable)` — never a silent drop.

    Until 2026-10-24 the refused cases returned None and the texture simply
    was not there, so a person who exported it by another route and put it
    back was told *"no texture of this name is in the file"*.
    """
    from . import textureedit as te
    if texture.depth not in _texture.ENCODABLE_DEPTHS:
        return None, te.Unwritable(
            name, texture.width, texture.height, texture.depth,
            "implementation",
            "this is a %d bpp texture, and SRC writes 4 and 8 bpp indexed "
            "textures only" % texture.depth)
    try:
        levels = chain_of(blob, texture)
    except ChainRefused as exc:
        return None, te.Unwritable(
            name, texture.width, texture.height, texture.depth,
            "implementation",
            "its mip chain is not stored the way SRC rebuilds one (%s), and "
            "writing the full-size picture alone would leave the old one "
            "showing at a distance" % exc)
    if levels[0].padded != levels[0].logical:
        # `plan_raster` encodes level 0 at its logical extent; a level 0
        # stored padded (36 of 103,920 retail records: 16x64 and 16x32 at
        # 4 bpp) would be written in the wrong shape, so it is not offered.
        return None, te.Unwritable(
            name, texture.width, texture.height, texture.depth,
            "implementation",
            "its full-size picture is %dx%d and is stored padded to %dx%d; "
            "SRC writes a picture at its own size, so an edit would land in "
            "the wrong shape" % (levels[0].logical + levels[0].padded))
    return te.RasterSite(name, texture.width, texture.height, texture.depth,
                         texture.offset + texture.pixels,
                         texture.offset + texture.palette, scalars,
                         None, levels), None


def _not_ps2(what, families):
    """The sentence for a file with no PS2 texture record, naming the
    platform its records do belong to (`families`: a Counter of
    `gen23raster.family` over the file's records)."""
    named = sorted(_PLATFORM.get(f, f) for f in families if f)
    if not named:
        return ("this %s holds no PS2 texture SRC can write" % what)
    return ("this is %s %s: its textures are %s records, which SRC shows and "
            "cannot write back -- it re-encodes PlayStation 2 textures only"
            % ("an" if named[0][0] in "AEIOUX" else "a",
               "%s %s" % (" / ".join(named), what),
               " / ".join(named)))


def _unique(names):
    seen = collections.Counter(names)
    out = []
    for i, n in enumerate(names):
        out.append(n if seen[n] == 1 else "%s (texture %d)" % (n, i))
    return out


def static_survey(blob):
    """`textureedit.Survey` of a Generation 2/3 `STATIC.DAT`.

    The sites are every writable PS2 track texture, named by `macName`
    (+0xA8) and disambiguated by record index where a name repeats inside
    the file; each carries its levels, so an edit through
    `textureedit.plan_sites` rebuilds the mip chain. A PS2 record that is not
    offered is in `refused` with its sentence. A file with no PS2 record at
    all — Xbox, Xbox 360 and PSP serialize their own native records
    (`model.gen23raster`) — gets `none_why` naming the platform.

    **Written in place, so the bytes must be the file's.** An Xbox 360
    `STATIC.DAT` is zlib-compressed and `gen2track.load` reads the inflated
    image; an offset into that image is not an offset into the file. No PS2
    file is compressed (every compressed one held is Xbox 360, big-endian),
    and the check stands anyway, because the alternative is a write at the
    wrong address.
    """
    from . import gen2track, textureedit as te
    track = gen2track.load(blob, b"")
    every = track.textures()
    ps2 = [t for t in every if t.family is None and not t.be]
    if not ps2:
        return te.Survey((), (), _not_ps2(
            "track", collections.Counter(t.family for t in every)))
    if track.inflated:
        return te.Survey((), (), "this STATIC.DAT is compressed, and SRC "
                                 "writes textures into an uncompressed file "
                                 "only")
    names = _unique([t.ps2_name(blob) or "texture %d" % t.index for t in ps2])
    sites, refused = [], []
    for t, name in zip(ps2, names):
        site, why = _site(t, blob, name, {"record": t.offset})
        if site is not None:
            sites.append(site)
        else:
            refused.append(why)
    return te.Survey(tuple(sites), tuple(refused),
                     "" if sites else "no texture in this STATIC.DAT is one "
                                      "SRC can write")


def static_sites(blob):
    """Every writable PS2 track texture of a Generation 2/3 `STATIC.DAT`
    (`static_survey`'s sites)."""
    return list(static_survey(blob).sites)


def enviro_survey(blob):
    """`textureedit.Survey` of a Generation 2/3 `ENVIRO.DAT`.

    None of the 1,794 held retail indexed ones is mipmapped, so these sites
    carry one level; they exist so the same planner reaches them. The 32 bpp
    members (606 retail) are in `refused`. A big-endian file is Xbox 360 and
    has no PS2 record.
    """
    from . import enviro, gen2track, textureedit as te
    env = enviro.solve(blob)
    if env.endian != "<":
        return te.Survey((), (), _not_ps2("environment", {"x360": 1}))
    sites, refused, families = [], [], collections.Counter()
    for i, member in enumerate(env.members):
        at = env.textures.get(member)
        if not at:
            continue
        native = gen2track.Texture(i, at, blob, native=True)
        if native.family is not None:
            families[native.family] += 1
            continue
        t = gen2track.Texture(i, at, blob)
        site, why = _site(t, blob, member, {"record": at})
        if site is not None:
            sites.append(site)
        else:
            refused.append(why)
    if not sites and not refused:
        return te.Survey((), (), _not_ps2("environment", families))
    return te.Survey(tuple(sites), tuple(refused),
                     "" if sites else "no texture in this ENVIRO.DAT is one "
                                      "SRC can write")


def enviro_sites(blob):
    """The indexed PS2 textures of a Generation 2/3 `ENVIRO.DAT`
    (`enviro_survey`'s sites)."""
    return list(enviro_survey(blob).sites)
