r"""
srcsdk.model.pspvehicleskin — a Legends or Dominator PSP vehicle's own skin,
read and written.

The PS2 skin (`model.vehicleskin`) refuses every PSP car, correctly: a PSP
palette is not a GS CLUT (`codecs.bgv.paint_is_ps2`) and a PSP plane is not a
GS page. This module is the PSP reader and writer, one implementation for both
titles, and it follows `vehicleskin`'s design: one index plane, N color schemes
over it, `texture.Image` as the carrier, `textureedit.Plan` as the change.

What the consumer reads, and therefore what this module reads
--------------------------------------------------------------
Decoded from the raster bind both titles share — Legends prototype `BOOT.BIN`
at VA 0x2f859c, Dominator ULAS-42095 at VA 0x1bdad0, and the same function in
Legends retail (Asia, Korea, NTSC-J 05049) and the other Dominator retail
builds, one instance per executable, each reading the same record fields:

    +0x08   palette base (record-relative in the file)
    +0x0C   width, +0x10 height        -> TSIZE per level (log2)
    +0x38 + 8k   level k pixel pointer (record-relative) -> TBP/TBW
    +0x84   GE texel format (TPSM): 5 = T8, 4 = T4, 3 = 8888 direct
    +0xB0   palettes held (this module's reading; the bind reads +0xB1 only)
    +0xB1   selected palette: CBP = palette + 4 * entries * this byte
    +0xB2   level count -> TMODE max mip level
    +0x104  nonzero -> TMODE bit 0, swizzled storage
    +0xDC + 4k   level k buffer width in texels -> TBW (file value = width)

CMODE is 0xC500FF03 for 256 entries: the CLUT is 8888, alpha 0..255. That is
the whole difference from a GS CLUT, and it is why no PS2 alpha scaling or
CSM1 exchange appears here.

The held population (2,045 PSP vehicle files, 2026-10-08): 2,039 records state
TPSM equal to their depth, +0x104 = 1 and +0xDC = width. Six superseded Legends
`SUPR/OLD/Car13` copies carry an older record (+0x104 is a pointer-sized value,
+0xDC is 0): the paint starts at +240 and the swizzle word is at +224
(2026-12-23). They are refused for writing, because which fields that older
record owns is not measured. Six Dominator `TUNE/Car4` records are 8888 direct color; they decode
and are not written (no palettised carrier).

Mips
----
378 files carry 4 to 6 levels. Measured over all of them: only 54 % of a
level's texels occur in their parent 2x2 block, so the shipped levels were
filtered and requantized, not point sampled, and no rule reproduces them. A
written plane therefore regenerates its levels (2x2 average in every scheme at
once, then the palette index nearest in every scheme): the regenerated levels
are an authored approximation, the plan says so, and an unedited plane never
touches them.

Stdlib-only. No I/O.
"""
import collections
import struct

from ..codecs import bgv as bgv_mod
from . import pixels as px
from . import texture as texture_mod
from . import textureedit as te
from .vehicleskin import Scheme, SkinRefused

#: Consumer-read record fields, named once.
PALETTE = 0x08
WIDTH = 0x0C
HEIGHT = 0x10
LEVELS = 0x38
TPSM = 0x84
PALETTE_COUNT = 0xB0
SELECTED = 0xB1
LEVEL_COUNT = 0xB2
BUFFER_WIDTHS = 0xDC
SWIZZLED = 0x104
#: GE texel formats the bind emits for these rasters, and their depths.
TPSM_DEPTH = {5: 8, 4: 4, 3: 32}
#: The bind emits TSIZE and TBW for at most this many levels (GE limit 8).
MAX_LEVELS = 8

Level = collections.namedtuple("Level", "at width height row_bytes")


class PspSkin(collections.namedtuple(
        "PspSkin", "name width height depth entries record_at levels "
                   "clut_at palette_count selected schemes writable why")):
    """A PSP vehicle raster: one plane per level and its color schemes.

    Offsets are absolute in the payload and every one came from the record.
    `writable` is False, with `why`, for the two classes this module reads and
    does not write (older record; direct color).
    """

    __slots__ = ()

    @property
    def schemes_count(self):
        return len(self.schemes)

    @property
    def clut_bytes(self):
        return 4 * self.entries * self.palette_count

    @property
    def shape(self):
        return "%dx%d at %d bpp" % (self.width, self.height, self.depth)


def _u32(p, at):
    return struct.unpack_from("<I", p, at)[0]


def is_psp(model):
    return getattr(model, "render_encoding", None) == "psp-ge"


def skin_of(model):
    """The PSP skin, or raise `SkinRefused` naming why there is none."""
    if model is None or not is_psp(model):
        raise SkinRefused("this is not a measured PSP GE vehicle payload",
                          "NOT_PSP")
    tex = bgv_mod.vehicle_texture(model)
    if tex is None:
        raise SkinRefused("no CGtTexture reads at mpTexture", "NO_RASTER")
    p = model.payload
    o = tex.offset
    if o + SWIZZLED + 4 > len(p):
        raise SkinRefused("the raster record runs past the payload",
                          "RECORD_PAST_END")
    tpsm = _u32(p, o + TPSM)
    depth = TPSM_DEPTH.get(tpsm)
    if depth is None or depth != tex.depth:
        raise SkinRefused(
            "the record states GE format %d and depth %d; the bind decodes "
            "only T8, T4 and 8888 with a matching depth" % (tpsm, tex.depth),
            "PSP_FORMAT")
    swizzled = _u32(p, o + SWIZZLED)
    if not swizzled:
        raise SkinRefused("the record's swizzle word is 0; no held PSP "
                          "vehicle stores a linear plane, so this reading is "
                          "not measured", "PSP_LINEAR")
    count = p[o + LEVEL_COUNT]
    if not 1 <= count <= MAX_LEVELS:
        raise SkinRefused("the record states %d levels" % count, "PSP_LEVELS")
    levels, w, h = [], tex.width, tex.height
    for k in range(count):
        rel = _u32(p, o + LEVELS + 8 * k)
        row = px.psp_buffer_bytes(w, depth)
        if not rel or h % px.PSP_BLOCK_ROWS or row % px.PSP_BLOCK_BYTES:
            raise SkinRefused("level %d is absent or not whole GE blocks" % k,
                              "PSP_LEVEL_SHAPE")
        at = o + rel
        if at + row * h > len(p):
            raise SkinRefused("level %d runs past the payload" % k,
                              "PIXELS_PAST_END")
        levels.append(Level(at, w, h, row))
        w, h = max(1, w // 2), max(1, h // 2)
    for a, b in zip(levels, levels[1:]):
        if a.at + a.row_bytes * a.height != b.at:
            raise SkinRefused("the mip levels are not contiguous",
                              "PSP_LEVEL_GAP")
    entries = texture_mod.CLUT_ENTRIES.get(depth, 0)
    palettes = max(1, p[o + PALETTE_COUNT]) if entries else 0
    clut_at = o + tex.palette if entries else 0
    end = levels[-1].at + levels[-1].row_bytes * levels[-1].height
    if entries:
        if clut_at != end:
            raise SkinRefused("the palette does not follow the level chain",
                              "PSP_CLUT_PLACE")
        if clut_at + 4 * entries * palettes > len(p):
            raise SkinRefused("the %d palettes run past the payload"
                              % palettes, "CLUT_PAST_END")
    writable, why = True, ""
    if not entries:
        writable, why = False, ("8888 direct color has no palettised carrier; "
                                "it is shown and carried")
    elif swizzled != 1 or _u32(p, o + BUFFER_WIDTHS) != tex.width:
        writable, why = False, ("an older raster record (swizzle word %d, "
                                "buffer width %d): which of its fields the "
                                "bind owns is not measured, so it is shown "
                                "and carried" % (swizzled,
                                                 _u32(p, o + BUFFER_WIDTHS)))
    schemes = tuple(Scheme(i, bgv_mod.paint_label(i, palettes), None)
                    for i in range(palettes)) if entries else (
                        Scheme(0, "paint", None),)
    return PspSkin("paint", tex.width, tex.height, depth, entries, o,
                   tuple(levels), clut_at, palettes, p[o + SELECTED], schemes,
                   writable, why)


def skin_or_none(model):
    try:
        return skin_of(model)
    except SkinRefused:
        return None


def refusal_of(model):
    """The sentence, or `""` when this skin is writable."""
    try:
        skin = skin_of(model)
    except SkinRefused as exc:
        return str(exc)
    return "" if skin.writable else skin.why


# ---- reading ----------------------------------------------------------------
def indices_of(payload, skin, level=0):
    """One index per texel, row-major, top-down, at `level`."""
    lv = skin.levels[level]
    raw = px.psp_unswizzle(payload[lv.at:lv.at + lv.row_bytes * lv.height],
                           lv.row_bytes, lv.height)
    if skin.depth == 4:
        wide = lv.row_bytes * 2
        raw = bytes(v for b in raw for v in (b & 15, b >> 4))
    else:
        wide = lv.row_bytes
    return bytes(raw[y * wide + x] for y in range(lv.height)
                 for x in range(lv.width))


def palette_of(payload, skin, scheme):
    """Scheme `scheme`'s colors, 8888, alpha 0..255 as the GE reads them."""
    at = skin.clut_at + 4 * skin.entries * scheme
    return [tuple(payload[at + 4 * i:at + 4 * i + 4])
            for i in range(skin.entries)]


def rgba_of(payload, skin, scheme=0, level=0):
    """The decoded picture, RGBA bytes, for any skin this module reads."""
    if skin.entries:
        lv = skin.levels[level]
        return px.indexed_to_rgba(indices_of(payload, skin, level),
                                  palette_of(payload, skin, scheme),
                                  lv.width, lv.height)
    lv = skin.levels[level]
    raw = px.psp_unswizzle(payload[lv.at:lv.at + lv.row_bytes * lv.height],
                           lv.row_bytes, lv.height)
    return b"".join(raw[y * lv.row_bytes:y * lv.row_bytes + 4 * lv.width]
                    for y in range(lv.height))


def images_of(payload, skin, source=""):
    """`{label: Image}` — one per scheme, sharing the level-0 plane."""
    if not skin.entries:
        return collections.OrderedDict()
    plane = indices_of(payload, skin)
    return collections.OrderedDict(
        (s.label, texture_mod.Image(s.label, skin.width, skin.height,
                                    skin.depth, plane,
                                    palette_of(payload, skin, s.index),
                                    scalars={"scheme": str(s.index),
                                             "platform": "psp"},
                                    source=source))
        for s in skin.schemes)


# ---- writing ----------------------------------------------------------------
def encode_level(indices, level, depth, stored):
    """Row-major indices -> the stored (swizzled) bytes of one level.

    `stored` is the level as the file holds it. Texels are written into it and
    everything else is carried: a level narrower than one 16-byte block (the
    8x8 tail of a chain) keeps the file's own padding, which is not zero.
    """
    rows = bytearray(px.psp_unswizzle(stored, level.row_bytes, level.height))
    for y in range(level.height):
        line = indices[y * level.width:(y + 1) * level.width]
        base = y * level.row_bytes
        if depth == 4:
            for x, v in enumerate(line):
                at = base + x // 2
                rows[at] = ((rows[at] & 0xF0) | v) if x % 2 == 0 else (
                    (rows[at] & 0x0F) | (v << 4))
        else:
            rows[base:base + level.width] = bytes(line)
    return px.psp_swizzle(bytes(rows), level.row_bytes, level.height)


def regenerate_levels(plane, skin, palettes, shipped):
    """Levels 1.. after an edited level-0 plane.

    Only texels whose 2x2 parent block changed are regenerated (average in
    every scheme at once, then the index nearest in every scheme together);
    every other texel keeps the shipped value. An approximation where it
    applies, and named as one: the shipped levels follow no point-sampling
    rule, so no rule could reproduce them.
    """
    out = [plane]
    dirty = [a != b for a, b in zip(plane, shipped[0])]
    entries = range(skin.entries)
    regenerated = 0
    for k, level in enumerate(skin.levels[1:], 1):
        parent, pw = out[-1], skin.levels[k - 1].width
        w, h = level.width, level.height
        child = bytearray(shipped[k])
        child_dirty = [False] * (w * h)
        memo = {}
        for y in range(h):
            for x in range(w):
                cells = [(2 * y + dy) * pw + 2 * x + dx
                         for dy in (0, 1) for dx in (0, 1)]
                if not any(dirty[c] for c in cells):
                    continue
                child_dirty[y * w + x] = True
                block = tuple(sorted(parent[c] for c in cells))
                got = memo.get(block)
                if got is None:
                    targets = [[sum(pal[i][c] for i in block) / 4.0
                                for c in range(4)] for pal in palettes]
                    got = min(entries, key=lambda e: sum(
                        (pal[e][c] - t[c]) ** 2 for pal, t in
                        zip(palettes, targets) for c in range(4)))
                    memo[block] = got
                child[y * w + x] = got
                regenerated += 1
        out.append(bytes(child))
        dirty = child_dirty
    return out, regenerated


def plan(payload, skin, images, source=""):
    """A `textureedit.Plan` putting `{label: Image}` back into `payload`.

    Same rules as `vehicleskin.plan`: one plane, any one scheme may carry an
    edit to it, two schemes that disagree about it are both refused, a name the
    file does not carry is refused, a shape that is not the record's is a
    relayout and refused. Each scheme's palette is its own 4 x entries bytes.
    """
    subs, refusals, unchanged = [], [], 0
    wanted = collections.OrderedDict(images)
    labels = dict((s.label, s) for s in skin.schemes)
    if not skin.writable:
        return te.Plan(source, [], [te.Refusal(label, "sdk", skin.why)
                                    for label in wanted], 0)
    file_plane = indices_of(payload, skin)
    edited, edited_by, conflict = None, "", []
    for label, image in wanted.items():
        if label not in labels:
            continue
        ok, _ = image.encodable
        if not ok or (image.width, image.height, image.depth) != (
                skin.width, skin.height, skin.depth):
            continue
        plane = bytes(image.indices[:skin.width * skin.height])
        if plane == file_plane:
            continue
        if edited is None:
            edited, edited_by = plane, label
        elif plane != edited:
            conflict.append(label)
    if conflict:
        for label in [edited_by] + conflict:
            refusals.append(te.Refusal(
                label, "sdk",
                "this car has ONE picture and %d color schemes over it, and "
                "%s edit its pixels differently; neither was applied"
                % (skin.schemes_count, " and ".join(
                    repr(x) for x in [edited_by] + conflict))))
            wanted.pop(label, None)
        edited = None
    palettes = []
    for s in skin.schemes:
        image = wanted.get(s.label)
        ok = image is not None and image.encodable[0] and (
            image.width, image.height, image.depth) == (
            skin.width, skin.height, skin.depth)
        palettes.append([tuple(e) for e in image.palette] + [(0, 0, 0, 0)] * (
            skin.entries - len(image.palette)) if ok else
            palette_of(payload, skin, s.index))
    if edited is not None:
        shipped = [indices_of(payload, skin, k)
                   for k in range(len(skin.levels))]
        planes, _count = regenerate_levels(edited, skin, palettes, shipped)
        for k, (level, plane) in enumerate(zip(skin.levels, planes)):
            before = bytes(payload[level.at:level.at +
                                   level.row_bytes * level.height])
            after = encode_level(plane, level, skin.depth, before)
            if after != before:
                # Narrowed: only the bytes that moved, still exactly reversible.
                subs.append(te._narrow(                      # noqa: SLF001
                    level.at, before, after,
                    "%s level %d%s" % (skin.name, k,
                                       " (regenerated texels)" if k else ""),
                    "pixels", edited_by))
    for label, image in wanted.items():
        scheme = labels.get(label)
        if scheme is None:
            refusals.append(te.Refusal(
                label, "sdk", "no color scheme of this name is in the file; "
                "it carries %s" % ", ".join(repr(s.label)
                                            for s in skin.schemes)))
            continue
        ok, why = image.encodable
        if not ok:
            refusals.append(te.Refusal(label, "implementation", why))
            continue
        if (image.width, image.height, image.depth) != (
                skin.width, skin.height, skin.depth):
            refusals.append(te.Refusal(
                label, "serialisation",
                "the file holds %s and the replacement is %dx%d at %d bpp; "
                "changing a raster's shape is a relayout"
                % (skin.shape, image.width, image.height, image.depth)))
            continue
        at = skin.clut_at + 4 * skin.entries * scheme.index
        after = bytes(v for e in palettes[scheme.index] for v in e)
        before = bytes(payload[at:at + len(after)])
        if after != before:
            subs.append(te._narrow(at, before, after,       # noqa: SLF001
                                   "%s palette" % label, "palette", label))
        elif edited is None or label != edited_by:
            unchanged += 1
    return te.Plan(source, subs, refusals, unchanged)


def identity(payload, skin, source=""):
    """`(direct, through_png)`: both must be the identity on an unedited skin."""
    images = images_of(payload, skin, source)
    direct = plan(payload, skin, images, source)
    through = plan(payload, skin, collections.OrderedDict(
        (name, texture_mod.Image.from_png(image.to_png(), name=name,
                                          depth=image.depth))
        for name, image in images.items()), source)
    return direct, through


def span_ledger(skin, plan_):
    """Every substitution must land in a level or in the palette block."""
    owned = collections.OrderedDict([("pixels", 0), ("clut", 0),
                                     ("UNOWNED", 0)])
    stray = []
    regions = [(lv.at, lv.at + lv.row_bytes * lv.height, "pixels")
               for lv in skin.levels]
    regions.append((skin.clut_at, skin.clut_at + skin.clut_bytes, "clut"))
    for sub in plan_.substitutions:
        start, end = sub.offset, sub.offset + len(sub.after)
        for lo, hi, name in regions:
            if lo <= start and end <= hi:
                owned[name] += len(sub.after)
                break
        else:
            owned["UNOWNED"] += len(sub.after)
            stray.append(sub)
    return owned, tuple(stray)
