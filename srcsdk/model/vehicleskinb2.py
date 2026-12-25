"""srcsdk.model.vehicleskinb2 — a Burnout 2 PS2 car's paint, written (T121, RC23).

**What the skin is** (measured RC23 over 684 `.rcx`/`.rcf` in 18 Burnout 2
builds, *rc23/research/laneB/B2_PAINT_CENSUS.md*): every PS2 skin is 512 x 256
at 8 bits per pixel, one mip level, one 16 x 16 CLUT of 256 entries (CSM1
order, stored alpha 0..128); the GS chain is one IMAGE packet, a 0-64 byte
pad (48 on 696 of 696 rasters), one CLUT packet. **One palette per car**:
Burnout 3's eight selectable banks do not exist here, and the `*CS` cars are
separate cars with their own rasters. **A car's race and front-end models
hold the same skin raster byte for byte** (22 of 22 retail cars), so a paint
edit writes both. No palette index is engine-reserved by data (no index holds
the same colour on more than 7 of 22 cars). The race model also carries the
256 x 128 speedo dial (`mpUniqueRevCounter`), which this module can write and
the project can now offer independently of body paint.

**Why nothing new had to be invented.** Decode, encode and a byte-narrowed
write plan already existed and are proven (`model.pixels.swizzle8` and
`clut_bytes`, `model.textureedit.Plan`): the identity gate passes on 464 of
464 PS2 files, 696 of 696 rasters, through the indexed PNG and through the
RGBA picture (*IDENTITY_GATE.md*). What was missing was the car layer:

* `sites` -- the writable rasters, GS-chain checked, refused by name if a
  file's chain is not the one every retail car has;
* `requantize` -- a painted RGBA picture back to indices and palette. The
  generic inverse (`pixels.rgba_to_indexed`) maps a repeated palette colour to
  its lowest index, which changed up to 73,912 of 131,072 index bytes of an
  *unedited* COMP picture; here the old index wins, so an unpainted picture is
  byte-identical, new colours go into slots no texel uses any more, and only
  beyond the free slots are they reduced (weighted median cut), with the
  colour error reported;
* `write` -- the plan into one file, confined to the pixel plane and the CLUT
  (`check_confined`).

Prototype and evidence: Lane B, *rc23/research/laneB/* (`tools/b2paint.py`,
`identity_gate.py`, `edit_probe.py`).
"""
import collections

from ..codecs import base as codec_base
from . import pixels as px
from . import rasterchain as rc
from . import textureedit as te

CLUT_BYTES = 1024
GS_PACKET = 80
SKIN = "skin"
REV_COUNTER = "rev_counter"


class SkinRefused(ValueError):
    """A raster this module will not write, with the reason."""


class Site(collections.namedtuple(
        "Site", "role name width height depth raster_offset pixels palette")):
    __slots__ = ()

    @property
    def pixel_bytes(self):
        return self.width * self.height * self.depth // 8


def _parse(blob, path):
    return codec_base.get_codec("rcx").parse(blob,
                                             codec_base.Context(source=path))


def sites(car, blob):
    """`([Site], [(role, reason)])` for every PS2 8-bpp raster of a car.

    A raster is a site only if its GS chain is one IMAGE packet of the
    raster's size, a pad of at most 64 bytes, and one 16 x 16 CLUT packet --
    the shape of all 696 PS2 rasters measured."""
    out, why_not = [], []
    for t in car.textures:
        if not (t.pixels and t.palette):
            why_not.append((t.role, "its pixels or palette lie outside the "
                                    "file"))
            continue
        if t.depth != 8:
            why_not.append((t.role, "it is %d bits per pixel" % t.depth))
            continue
        chain = rc.walk(blob, t.pixels - GS_PACKET, t.palette - GS_PACKET)
        cl = rc.parse_packet(blob, t.palette - GS_PACKET)
        size = t.width * t.height * t.depth // 8
        ok = (len(chain) == 1 and chain[0].length == size
              and 0 <= (t.palette - GS_PACKET) - chain[0].end <= 64
              and cl is not None and cl.length == CLUT_BYTES
              and (cl.rrw, cl.rrh) == (16, 16))
        if not ok:
            why_not.append((t.role, "its GS chain is not one level and a "
                                    "16 x 16 palette"))
            continue
        out.append(Site(t.role, t.name, t.width, t.height, t.depth,
                        t.raster_offset, t.pixels, t.palette))
    return out, why_not


def skin_site(blob, path):
    """The body skin's `Site`, or raises `SkinRefused`."""
    found, why_not = sites(_parse(blob, path), blob)
    for s in found:
        if s.role == SKIN:
            return s
    reason = dict(why_not).get(SKIN, "it has no skin raster")
    raise SkinRefused("%s's skin cannot be written: %s" % (path, reason))


class Raster(object):
    """Indices (row-major, top-down, one byte per texel) and 256 RGBA."""

    __slots__ = ("indices", "palette")

    def __init__(self, indices, palette):
        self.indices = bytes(indices)
        self.palette = [tuple(c) for c in palette]

    def rgba(self, width, height):
        return px.indexed_to_rgba(self.indices, self.palette, width, height)


def read(blob, site):
    raw = blob[site.pixels:site.pixels + site.pixel_bytes]
    return Raster(px.unswizzle8(raw, site.width, site.height),
                  px.clut_rgba(blob, site.palette, 256))


def encode(raster, site):
    """`(pixel bytes, CLUT bytes)` as the file stores them."""
    if len(raster.indices) != site.width * site.height:
        raise SkinRefused("the index plane is %d bytes and the raster needs "
                          "%d" % (len(raster.indices),
                                  site.width * site.height))
    if len(raster.palette) != 256:
        raise SkinRefused("a palette holds exactly 256 entries")
    return (px.swizzle8(raster.indices, site.width, site.height),
            px.clut_bytes(raster.palette, 256))


def plan(blob, site, raster):
    """A `model.textureedit.Plan` of byte-narrowed substitutions."""
    pbytes, cbytes = encode(raster, site)
    subs = []
    before = blob[site.pixels:site.pixels + len(pbytes)]
    if before != pbytes:
        subs.append(te._narrow(site.pixels, before, pbytes,
                               "%s pixels" % site.name, te.PIXELS, site.name))
    before = blob[site.palette:site.palette + CLUT_BYTES]
    if before != cbytes:
        subs.append(te._narrow(site.palette, before, cbytes,
                               "%s palette" % site.name, te.PALETTE,
                               site.name))
    return te.Plan(site.name, subs, [], 0 if subs else 1)


def check_confined(site, planned):
    """`(ok, offenders)`: every substituted byte is in the pixel plane or
    the CLUT, never a header or a GS packet."""
    bad = []
    for s in planned.substitutions:
        a, b = s.offset, s.offset + len(s.after)
        in_pixels = site.pixels <= a and b <= site.pixels + site.pixel_bytes
        in_clut = site.palette <= a and b <= site.palette + CLUT_BYTES
        if not (in_pixels or in_clut):
            bad.append(s)
    return not bad, bad


def write(blob, path, raster):
    """`(new blob, plan)`: `raster` written into the car's skin."""
    site = skin_site(blob, path)
    planned = plan(blob, site, raster)
    ok, bad = check_confined(site, planned)
    if not ok:
        raise SkinRefused("the skin write would touch bytes outside the "
                          "pixels and the palette (%d substitutions)" % len(bad))
    return planned.apply(blob), planned


def rev_counter_site(blob, path):
    """The race model's independent 256 x 128 REV_COUNTER raster."""
    found, why_not = sites(_parse(blob, path), blob)
    for site in found:
        if site.role == REV_COUNTER:
            if (site.width, site.height, site.depth) != (256, 128, 8):
                raise SkinRefused("REV_COUNTER is not the measured 256 x 128 8-bpp site")
            return site
    raise SkinRefused("%s's REV_COUNTER cannot be written: %s" % (
        path, dict(why_not).get(REV_COUNTER, "it has no REV_COUNTER raster")))


def write_rev_counter(blob, path, raster):
    """Write only the race rev-counter pixel plane and CLUT, with readback."""
    site = rev_counter_site(blob, path)
    planned = plan(blob, site, raster)
    ok, bad = check_confined(site, planned)
    if not ok:
        raise SkinRefused("REV_COUNTER write touched %d bytes outside its site" % len(bad))
    out = planned.apply(blob)
    after = rev_counter_site(out, path)
    got = read(out, after)
    if got.indices != raster.indices or got.rgba(256, 128) != raster.rgba(256, 128):
        raise SkinRefused("REV_COUNTER did not read back as authored")
    return out, planned


# ------------------------------------------------------------ quantization

def snap_alpha(a):
    """The nearest alpha the GS can store (0..128, read back doubled, 128 ->
    255), so an unedited texel compares equal to its palette entry."""
    s = (a + 1) // 2
    return 255 if s >= 128 else s * 2


def _d2(c1, c2):
    return sum((c1[i] - c2[i]) ** 2 for i in range(4))


def requantize(old, rgba, protected=(), reserve=()):
    """A painted RGBA picture (`w*h*4` bytes) back to `(Raster, report)`.

    1. a texel whose (alpha-snapped) colour equals its old index's keeps it,
       so an unpainted picture is byte-identical where the palette repeats a
       colour (21 of 22 retail palettes do);
    2. otherwise the lowest index holding exactly that colour;
    3. remaining colours go into free slots -- indices no texel references
       any more, not `protected` (colours used by regions the author did not
       touch) or `reserve` -- most used first; beyond the free slots they are
       reduced by a deterministic weighted median cut;
    4. with no free slot, a texel takes the nearest unprotected entry.
    The report names every count and the largest colour error."""
    n = len(old.indices)
    if len(rgba) != n * 4:
        raise SkinRefused("the picture is %d bytes and the skin needs %d"
                          % (len(rgba), n * 4))
    pal = [tuple(c) for c in old.palette]
    protected, reserve = set(protected), set(reserve)
    lookup = {}
    for k, c in enumerate(pal):
        lookup.setdefault(c, k)
    out = bytearray(n)
    pending = {}
    kept = other = 0
    for i in range(n):
        o = i * 4
        c = (rgba[o], rgba[o + 1], rgba[o + 2], snap_alpha(rgba[o + 3]))
        oi = old.indices[i]
        if pal[oi] == c:
            out[i] = oi
            kept += 1
        elif c in lookup:
            out[i] = lookup[c]
            other += 1
        else:
            pending.setdefault(c, []).append(i)
    report = collections.OrderedDict(
        texels=n, kept_old_index=kept, exact_other_index=other,
        new_distinct_colours=len(pending),
        new_texels=sum(len(w) for w in pending.values()))
    if pending:
        waiting = set()
        for w in pending.values():
            waiting.update(w)
        referenced = set(out[i] for i in range(n) if i not in waiting)
        old_used = set(old.indices)
        free = ([k for k in range(256) if k not in old_used
                 and k not in protected and k not in reserve]
                + [k for k in range(256) if k in old_used
                   and k not in referenced and k not in protected
                   and k not in reserve])
        report["free_slots"] = len(free)
        weight = dict((c, len(w)) for c, w in pending.items())
        reps = list(pending)
        if len(reps) > len(free):
            reps = _reduce(reps, weight, len(free))
            report["reduced_to"] = len(reps)
        order = sorted(reps, key=lambda c: (-weight.get(c, 0), c))
        slot_of = {}
        for c, k in zip(order, free):
            pal[k] = c
            slot_of[c] = k
        report["slots_rewritten"] = sorted(slot_of.values())
        cand = (list(slot_of.values())
                or [k for k in range(256) if k not in protected])
        err = 0.0
        for c, where in pending.items():
            k = slot_of.get(c)
            if k is None:
                k = min(cand, key=lambda j: _d2(pal[j], c))
            err = max(err, _d2(pal[k], c) ** 0.5)
            for i in where:
                out[i] = k
        report["max_colour_error"] = round(err, 2)
    return Raster(bytes(out), pal), report


def _reduce(cols, weight, k):
    """Weighted median cut of `cols` to at most `k` colours (deterministic)."""
    if k <= 0:
        return []
    boxes = [sorted(cols)]
    while len(boxes) < k:
        best = None
        for bi, box in enumerate(boxes):
            if len(box) < 2:
                continue
            for ch in range(4):
                lo = min(c[ch] for c in box)
                hi = max(c[ch] for c in box)
                score = (hi - lo) * sum(weight[c] for c in box)
                if best is None or score > best[0]:
                    best = (score, bi, ch)
        if best is None or best[0] == 0:
            break
        _score, bi, ch = best
        box = sorted(boxes[bi], key=lambda c: (c[ch], c))
        total = sum(weight[c] for c in box)
        acc, cut = 0, 1
        for j, c in enumerate(box):
            acc += weight[c]
            if acc * 2 >= total:
                cut = max(1, min(len(box) - 1, j + 1))
                break
        boxes[bi:bi + 1] = [box[:cut], box[cut:]]
    reps = []
    for box in boxes:
        tw = sum(weight[c] for c in box)
        rep = tuple(sum(c[ch] * weight[c] for c in box) // tw
                    for ch in range(4))
        reps.append((rep[0], rep[1], rep[2], snap_alpha(rep[3])))
    return reps


def from_png(png_bytes, old, width, height):
    """`(Raster, report)` from a PNG the author saved: an indexed PNG of the
    exported skin is taken index for index, including deliberately edited
    palette entries; true-color images (as Blender saves) are
    requantised against `old`."""
    from ..codecs import png as pngcodec
    doc = pngcodec.PngCodec().parse(png_bytes)
    w, h = doc.width, doc.height
    if (w, h) != (width, height):
        raise SkinRefused("the painted picture is %d x %d and the skin is %d "
                          "x %d; paint at the skin's own size" % (w, h, width,
                                                                   height))
    if doc.colour_type == 3:
        # An indexed image states an index space. Expanding it to RGBA here
        # would discard deliberate changes between duplicate-color indices.
        # Keep unused source entries when an editor trims the PNG's PLTE.
        if doc.bit_depth not in (4, 8):
            raise SkinRefused("an indexed skin PNG must be 4 or 8 bits per pixel")
        indices = doc.indices()
        palette = doc.rgba_palette()
        if (indices is None or len(indices) != width * height
                or not palette or len(palette) > 256
                or max(indices, default=0) >= len(palette)):
            raise SkinRefused("the indexed PNG has an invalid index plane or palette")
        if any(snap_alpha(c[3]) != c[3] for c in palette):
            raise SkinRefused("the indexed palette has alpha values the PS2 cannot "
                              "store exactly; use even alpha values or 255")
        result = list(old.palette)
        result[:len(palette)] = palette
        return Raster(indices, result), {
            "texels": len(indices), "indexed": True,
            "new_distinct_colours": 0,
            "palette_entries_changed": sum(a != b for a, b in
                                            zip(old.palette, result)),
            "indices_changed": sum(a != b for a, b in
                                   zip(old.indices, indices)),
        }
    rgba = doc.rgba()
    if rgba is None:
        raise SkinRefused("the PNG cannot be decoded: %s" % doc.decodable[1])
    return requantize(old, rgba)
