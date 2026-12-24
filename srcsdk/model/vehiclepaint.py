r"""
srcsdk.model.vehiclepaint — does this vehicle need new paint schemes?

    a vehicle's CLUT banks  ->  how many colours it really offers, and how they
                                sit against the target's own roster

**What this is for.** A Generation 2/3 vehicle carries its paint in the CLUT of
its own embedded raster: the record declares up to eight 16x16 palettes over one
index image (`PS2_FRONTEND_CLUT_LAYOUT.md`), and the front end's *Color* button
moves the GS `CBP` register between them. So *"the Color button does nothing"*
is not a bug report about code — it is a measurement of the art, and this
module is the measurement.

It exists because a ported car passed every structural check and still recoloured
invisibly. `codecs.bgv` says the eight palettes are **present**; only their
contents say whether they are **different**.

What is measured, and what the bar is
-------------------------------------
**Which entries are paint is derived, not assumed.** An entry whose color
varies across the banks is body paint; one that does not is livery, and the
livery is what a Burnout 3 car keeps identical in every color. So the question
is asked only of the entries that move, weighted by how many texels use them.

Three numbers, each with the retail distribution beside it. Over the **57 of 67**
retail Burnout 3 PS2 cars that declare eight palettes (the other ten declare
one, and offer no color choice at all):

| | retail range | what it says |
|---|---|---|
| distinct schemes | **3 to 7**, never fewer than 3 | how many of the eight are actually different |
| mean chroma | 26.1 to 134.1, p10 **35.0**, median 70.4 | how saturated the schemes are |
| peak chroma | 56 to 255, p10 76 | whether *any* scheme is vivid |

`chroma` is `max(rgb) - min(rgb)` of a scheme's texel-weighted mean, doubled for
the GS's modulate convention — a gray is 0 and a primary is 255. It is not a
perceptual metric and does not need to be: the question is whether eight
palettes differ, and by how much against a roster measured the same way.

**A car below the distinctness floor needs new schemes.** Not one Burnout 3 car
that declares eight palettes resolves to fewer than three, so a ported car that
does is below anything the target ships and the Color button will read as broken.
That is a bar the target set, not one chosen here.

**Chroma is reported and never a verdict on its own.** Burnout 3's own dullest
car has a mean chroma of 26.1, so *"faded"* is a position inside the roster
rather than a defect: `Verdict.band` says which decile a car sits in and
`ADVISE` fires only under the tenth percentile, where the honest sentence is
*"inside the target's range and at the bottom of it"*.

**And the mean understates a texture that bakes its shading in.** `DT_RC_1B`
bank 2 means `#625527`, a dark olive, and **renders as a strong yellow**: the
paint entries include large shaded regions that pull the mean down while the
flat panels a viewer sees are bright. Read this as *"how saturated is the scheme
averaged over every texel wearing it"*, never as *"how vivid does the car
look"* — which is why `NEEDS_SCHEMES` rests on distinctness alone.

Stdlib-only.
"""
import collections

from ..codecs import bgv
from . import pixels as px
from . import textureedit as te

#: A palette patch is 16 entries wide and 16 rows tall inside the CLUT buffer,
#: which is what `pixels.clut_rgba` walks and what a GS block origin names. The
#: geometry belongs here because a patch in a bank table **is** a paint scheme:
#: `model.vehicleskin` reads the name from this module rather than spelling a
#: second 16 beside it (RC-T2).
PATCH = 16

#: How much a CLUT entry's color must vary across the banks before it counts
#: as paint rather than livery. Shared with `tools.iconrender.PAINT_VARIANCE`,
#: which is where it was first measured: a variance of 40 is a standard
#: deviation of about 6.3 per channel and separates the two cleanly on every
#: car measured.
PAINT_VARIANCE = 40.0

#: How far apart two schemes' mean colors must be before they count as two.
#: Burnout 3 authors literal duplicates — `HSPCCAR20`'s banks 0 and 3, 1 and 4,
#: 2 and 5 are pairwise identical — so this is a tolerance for quantization
#: rather than a similarity judgment; it is 8 of 255 per channel and every
#: retail duplicate is exact.
SCHEME_RADIUS = 8.0

#: A CLUT entry below this alpha is transparent and is not paint. PS2 alpha is
#: stored 0..0x80 and `clut_rgba` scales it, so this is about a quarter opaque.
MIN_ALPHA = 64

#: The floor the target sets: **no** retail Burnout 3 car that declares eight
#: palettes resolves to fewer than three distinct schemes.
MIN_DISTINCT = 3

#: The tenth percentile of retail mean chroma, and the whole retail range.
#: Quoted so a report can say where a car sits rather than only whether it
#: passes.
CHROMA_P10 = 35.0
CHROMA_RANGE = (26.1, 134.1)
CHROMA_MEDIAN = 70.4

#: The three verdicts, and there is deliberately no fourth. `NEEDS_SCHEMES` is
#: the only one that says a car must be re-authored; `ADVISE` is a position in
#: the roster and `FINE` is silence.
FINE = "fine"
ADVISE = "advise"
NEEDS_SCHEMES = "needs-schemes"

Verdict = collections.namedtuple(
    "Verdict", "state palettes distinct entries schemes mean_chroma "
               "peak_chroma band reason")


def _chroma(colour):
    return max(colour[:3]) - min(colour[:3])


def paint_entries(banks, used, variance=PAINT_VARIANCE):
    """CLUT indices whose color varies across the banks and are drawn."""
    out = []
    for index in range(256):
        across = [bank[index] for bank in banks]
        if across[0][3] < MIN_ALPHA or not used.get(index):
            continue
        mean = [sum(c[k] for c in across) / float(len(across))
                for k in range(3)]
        spread = sum(sum((c[k] - mean[k]) ** 2 for k in range(3))
                     for c in across) / float(len(across))
        if spread > variance:
            out.append(index)
    return out


def scheme_colours(model, variance=PAINT_VARIANCE):
    """`(schemes, entries)` — one mean color per bank, doubled.

    Doubled because a GS texel in modulate mode is a half-scale map
    (`Cv = Ct * Cf >> 7`), so a stored 0x80 is the fragment color unchanged.
    Returns `([], [])` for a vehicle with one palette or no readable raster:
    a car that declares one color is not a car with a broken Color button.
    """
    texture = bgv.vehicle_texture(model)
    if texture is None or not bgv.paint_is_ps2(model, texture):
        return [], []
    width, origins = bgv.vehicle_clut_layout(model)
    if len(origins) < 2:
        return [], []
    payload = model.payload
    at = texture.offset + texture.pixels
    span = texture.width * texture.height
    if at + span > len(payload):
        return [], []
    indices = px.unswizzle8(payload[at:at + span],
                            texture.width, texture.height)
    used = collections.Counter(indices)
    banks = [px.clut_rgba(payload, texture.offset + texture.palette, 256,
                          width, origin) for origin in origins]
    entries = paint_entries(banks, used, variance)
    if not entries:
        return [], []
    total = float(sum(used[i] for i in entries))
    out = []
    for bank in banks:
        acc = [0.0, 0.0, 0.0]
        for i in entries:
            for k in range(3):
                acc[k] += bank[i][k] * used[i]
        out.append(tuple(min(255, int(2 * v / total)) for v in acc))
    return out, entries


def distinct(schemes, radius=SCHEME_RADIUS):
    """The schemes that are actually different, in bank order."""
    out = []
    for colour in schemes:
        if all(sum(abs(colour[k] - kept[k]) for k in range(3)) / 3.0 > radius
               for kept in out):
            out.append(colour)
    return out


def band(mean_chroma):
    """Where a car sits in the retail roster, as a sentence."""
    low, high = CHROMA_RANGE
    if mean_chroma < low:
        return "below every retail car"
    if mean_chroma < CHROMA_P10:
        return "in the bottom tenth of the retail range"
    if mean_chroma < CHROMA_MEDIAN:
        return "in the lower half of the retail range"
    if mean_chroma <= high:
        return "in the upper half of the retail range"
    return "above every retail car"


def assess(model, variance=PAINT_VARIANCE, radius=SCHEME_RADIUS):
    """A `Verdict` for one vehicle.

    **A car with one palette is `FINE` and not a finding.** Ten of the 67 retail
    cars declare exactly one, so offering no color choice is something Burnout 3
    does on purpose; reporting it as a defect would book fifteen percent of the
    roster as broken.
    """
    schemes, entries = scheme_colours(model, variance)
    width, origins = bgv.vehicle_clut_layout(model)
    palettes = len(origins)
    if not schemes:
        return Verdict(FINE, palettes, min(palettes, 1), len(entries), [],
                       0.0, 0, "n/a",
                       "this vehicle declares one paint colour, which 10 of "
                       "the 67 retail Burnout 3 cars also do")
    kept = distinct(schemes, radius)
    mean_chroma = sum(_chroma(c) for c in schemes) / float(len(schemes))
    peak_chroma = max(_chroma(c) for c in schemes)
    where = band(mean_chroma)
    if len(kept) < MIN_DISTINCT:
        state = NEEDS_SCHEMES
        reason = ("%d of the %d palettes hold a different colour; no retail "
                  "Burnout 3 car that declares eight resolves to fewer than "
                  "%d, so the Color button will read as doing nothing"
                  % (len(kept), palettes, MIN_DISTINCT))
    elif mean_chroma < CHROMA_P10:
        state = ADVISE
        reason = ("%d distinct colours, which clears the floor, but a mean "
                  "chroma of %.1f is %s (retail %.1f to %.1f, median %.1f)"
                  % (len(kept), mean_chroma, where, CHROMA_RANGE[0],
                     CHROMA_RANGE[1], CHROMA_MEDIAN))
    else:
        state = FINE
        reason = ("%d distinct colours and a mean chroma of %.1f, %s"
                  % (len(kept), mean_chroma, where))
    return Verdict(state, palettes, len(kept), len(entries), schemes,
                   mean_chroma, peak_chroma, where, reason)


# ------------------------------------------------------------- authoring ----
#
# **The writer half, added 2026-08-31 for defect F-3.** Everything above reads:
# `assess`, `scheme_colours` and `distinct` tell an author what a car's paint
# IS, and nothing anywhere let them change it, so `raster` and `paint_schemes`
# were the last two OPAQUE_CARRIED domains — a car's paint sheet and its
# color schemes were copied wholesale from a donor and the author could not
# choose them.
#
# Nothing new is decoded here. `model.pixels.clut_write` is the exact inverse
# of the `clut_rgba` this module already reads through, `bgv.vehicle_clut_
# layout` already knows where a multi-palette buffer really puts each patch,
# and the two together are the whole write path.

class PaintRefused(ValueError):
    """A paint edit this module will not make, carrying the reason."""


def clut_substitutions(blob, clut_at, palette, entries, buffer_width, origin,
                       what="", slot=""):
    r"""The byte runs writing `palette` into ONE patch of a CLUT buffer.

    **The one writer of CLUT bytes**, and the reason it lives here rather than
    in the planner: the patches of a `.bgv`'s CLUT buffer are the car's
    selectable colors, so *which bytes a scheme owns* is this module's question
    whichever door the edit came through. Both doors now ask it —
    `repaint` below, which decides a scheme's body color through the game's own
    paint model, and `textureedit.plan_raster`'s strided branch, which writes
    the palette an author drew — and a test says the two produce byte-identical
    CLUTs (RC-T2, brief §23). Two writers deciding the same bytes by different
    rules drift; one cannot.

    A palette is a 16x16 patch of a buffer that may be 64 entries wide, so its
    rows are **not contiguous in the file**: row `y` starts `buffer_width`
    entries after row `y - 1`. Writing the patch as one span would rewrite the
    three neighboring schemes that share those rows, so each row is its own
    substitution and the untouched neighbors keep their bytes.

    `pixels.clut_write` produces the bytes — it is the one function that knows
    the CSM1 exchange, the alpha convention and the buffer stride — and this
    asks which of them moved. The region read is the `PATCH` rows the patch
    reaches, bounded by `blob`; `codecs.txd` only reports an origin whose whole
    patch is inside the declared buffer (`_ps2_clut_layout`, `x + 16 > width`
    and `y + 16 > max(clut_height, 16)` both fall back), so a row this skips is
    a row the file does not have.

    Returns a list of `textureedit.Substitution`, each in the `PAINT` domain.
    """
    ox, oy = origin
    reach = (oy + PATCH) * buffer_width * 4
    before = bytes(blob[clut_at:clut_at + reach])
    region = bytearray(before)
    px.clut_write(region, 0, palette, entries, buffer_width, [origin])
    out = []
    for row in range(PATCH):
        start = ((oy + row) * buffer_width + ox) * 4
        end = start + PATCH * 4
        if end > len(region):
            break
        was, now = before[start:end], bytes(region[start:end])
        if was != now:
            out.append(te._narrow(clut_at + start, was, now,      # noqa: SLF001
                                  what or "palette", te.PAINT, slot))
    return out


def paintable_entries(model, variance=PAINT_VARIANCE):
    """The palette indices the body color actually occupies.

    The same set `scheme_colours` averages over: entries whose color VARIES
    across the banks by more than `variance`. An entry that is identical in
    every bank is a lamp, a window or a decal — shared by every scheme — and
    repainting it would repaint the car's lights.
    """
    texture = bgv.vehicle_texture(model)
    if texture is None or not bgv.paint_is_ps2(model, texture):
        return []
    width, origins = bgv.vehicle_clut_layout(model)
    if len(origins) < 2:
        return []
    payload = model.payload
    at = texture.offset + texture.pixels
    span = texture.width * texture.height
    if at + span > len(payload):
        return []
    indices = px.unswizzle8(payload[at:at + span],
                            texture.width, texture.height)
    used = collections.Counter(indices)
    banks = [px.clut_rgba(payload, texture.offset + texture.palette, 256,
                          width, origin) for origin in origins]
    return paint_entries(banks, used, variance)


def repaint(model, colours, variance=PAINT_VARIANCE):
    r"""A copy of `model.payload` whose scheme `i` wears `colours[i]`.

    `colours` is one `(r, g, b)` per scheme, in bank order, and `None` leaves
    a scheme exactly as it is — so repainting one color of eight touches
    one patch and every other byte of the file is identical.

    **Only the paintable entries move.** An entry that reads the same in every
    bank is shared by every scheme — lamps, glass, decals — and writing a
    body color over it would change them too. `paintable_entries` names the
    set and it is the same one `scheme_colours` averages, so what an author
    sees as "this scheme's colour" is exactly what this writes.

    The halving is `scheme_colours`' doubling inverted: a GS texel in modulate
    mode is `Cv = Ct * Cf >> 7`, so the byte stored for a color is half it.
    """
    texture = bgv.vehicle_texture(model)
    if texture is None or not bgv.paint_is_ps2(model, texture):
        raise PaintRefused(
            "this vehicle has no PS2 indexed raster, so it has no palette "
            "banks to repaint")
    width, origins = bgv.vehicle_clut_layout(model)
    if len(origins) < 2:
        raise PaintRefused(
            "this vehicle declares %d palette bank(s); a car with one colour "
            "has no scheme to choose between" % len(origins))
    if len(colours) != len(origins):
        raise PaintRefused(
            "this vehicle has %d colour scheme(s) and %d were given -- state "
            "one per scheme, or None to leave a scheme alone"
            % (len(origins), len(colours)))
    entries = paintable_entries(model, variance)
    if not entries:
        raise PaintRefused(
            "no palette entry differs between this vehicle's banks, so "
            "nothing in its sheet is body paint")
    # How often each palette entry is actually used, which is the weighting
    # `scheme_colours` averages by — see `_recoloured`.
    at = texture.offset + texture.pixels
    used = collections.Counter(px.unswizzle8(
        model.payload[at:at + texture.width * texture.height],
        texture.width, texture.height))
    out = bytearray(model.payload)
    base = texture.offset + texture.palette
    for index, colour in enumerate(colours):
        if colour is None:
            continue
        if len(colour) < 3 or not all(0 <= int(c) <= 255 for c in colour[:3]):
            raise PaintRefused(
                "scheme %d is %r, and a colour is three numbers 0..255"
                % (index, colour))
        bank = px.clut_rgba(model.payload, base, 256, width, origins[index])
        for entry, rgba in _recoloured(bank, entries, colour[:3], used):
            bank[entry] = rgba
        # Through `clut_substitutions` rather than straight into `out`: the
        # texture route writes a scheme's palette through that function too, so
        # routing this one through it is what makes "one writer" a fact rather
        # than a claim (RC-T2). The bytes are identical either way -- the runs
        # are read from `out` and written back to it, which is what an in-place
        # `clut_write` does.
        label = bgv.paint_label(index, len(origins))
        for sub in clut_substitutions(out, base, bank, 256, width,
                                      origins[index], "%s palette" % label,
                                      label):
            out[sub.offset:sub.offset + len(sub.after)] = sub.after
    return bytes(out)


#: Rec. 601 luma weights, which is what a shading ramp varies along.
_LUMA = (0.299, 0.587, 0.114)


def _luma(rgb):
    return sum(w * c for w, c in zip(_LUMA, rgb))


def _recoloured(bank, entries, want, weights=None):
    r"""`[(entry, rgba)]` — the ramp kept, the color changed.

    **The paint entries are not one color; they are the scheme's whole
    shading ramp** — highlights, panel shadows, gradients. This module's own
    reader says so: `paint_entries` selects exactly the entries that VARY
    across the banks, and `scheme_colours` then averages them because it
    wants one number to show a person.

    Writing that average back over all of them is what the first version of
    this function did, and it flattened every car: measured over the 57
    eight-palette retail vehicles, the distinct colors in bank 0 went from a
    median of 64 to **1** and the luminance spread from 112.3 to **0.0**. The
    test that certified it compared the mean, which is what the writer wrote
    and what the reader reads, so it could not fail.

    So the ramp is preserved and only its color moves: each entry keeps its
    own luminance RATIO to the scheme's mean, and the requested color is
    scaled by it. An entry twice as bright as the mean stays twice as bright.
    The halving is the modulate-mode inverse `scheme_colours` doubles.
    """
    # **Weighted by texel count, because that is how the reader averages.**
    # `scheme_colours` sums `bank[i][k] * used[i]` over the paint entries, so
    # a ramp scaled about an UNWEIGHTED mean reads back as a different color
    # from the one asked for — measured, (204,32,32) came back (242,59,59).
    # Weighting the same way makes the weighted mean of the scale exactly 1,
    # so the requested color is the color the reader reports.
    weights = weights or {}
    total = float(sum(weights.get(e, 1) for e in entries)) or 1.0
    base = sum(_luma(bank[e]) * weights.get(e, 1) for e in entries) / total
    half = [c / 2.0 for c in want]
    # Each entry's position on the ramp, as a ratio to the scheme's own mean.
    # A ramp with no luminance to speak of has no shape to preserve and every
    # entry takes the flat color — which is the old behavior, kept for the
    # one case where it is right.
    shape = [(_luma(bank[e]) / base) if base > 1e-6 else 1.0 for e in entries]
    w = [weights.get(e, 1) for e in entries]
    # **The bright end of a ramp clips, so the mean has to be solved for.**
    # Scaling by the ratio alone leaves the reported color low — measured,
    # (255,0,0) came back (173,0,0) — because the highlights saturate and
    # only the dark half can move. A per-channel gain fixes that: eight
    # steps of a mean-matching iteration, which converges in two or three.
    gain = [1.0, 1.0, 1.0]
    for k in range(3):
        for _ in range(8):
            got = sum(min(255.0, half[k] * shape[i] * gain[k]) * w[i]
                      for i in range(len(entries))) / total
            if abs(got - half[k]) <= 0.25 or got <= 1e-6:
                break
            gain[k] *= half[k] / got
    out = []
    for i, entry in enumerate(entries):
        rgb = tuple(max(0, min(255, int(round(half[k] * shape[i] * gain[k]))))
                    for k in range(3))
        out.append((entry, (rgb[0], rgb[1], rgb[2], bank[entry][3])))
    return out


#: One row of `painted_surfaces`: what a surface is, and whether the front
#: end's Color button will change it.
PaintedSurface = collections.namedtuple(
    "PaintedSurface", "role slot mesh vertices on_paint painted")


def painted_surfaces(model, level=None, variance=PAINT_VARIANCE):
    """Which of this car's surfaces the Color button actually recolours.

    **"Which materials receive paint" is not a choice; it is a consequence,
    and SRC can measure it.** The paint is a *patch of the CLUT* — the
    entries whose color differs between palette banks — so a surface changes
    color exactly when its UVs land on a texel using one of those entries.
    Nothing in the format lets a person nominate a material as paintable, and
    a control offering that would be a control that changes nothing.

    What it is useful for is the opposite direction: a modeler who has laid
    their bodywork somewhere that is not the paint region gets a car with one
    color and no way to find out until they play it. This is that check,
    before the build.

    Measured on SLUS-21050: `MSCLCAR1` recolours **17 of 43** surfaces at its
    finest level — half the body, most of the parts, one wheel — and
    `HSPCCAR20` **25 of 51**. `[]` for a car with one palette bank, which is
    not a defect and is what ten of the sixty-seven ship.

    **Re-measured on SLES-52584, 2026-09-03 — a second, genuinely different
    export of the same 67 cars** (every `.BGV` differs byte-wise; the PAL
    discs are re-stripped, same scene graph, 6,893 meshes and 2,572 objects
    on both). What holds and what does not:

        one palette bank            10 of 67, and the SAME ten cars
        `MSCLCAR1`                  17 of 43   identical
        `HSPCCAR20`                 25 of 51   identical
        the whole-fleet census      differs on **9 of 67**, as
                                    `painted of total`, NTSC-U -> PAL:

            COMP/CAR2   25/54 -> 24/54      MSCL/CAR9   23/52 -> 23/54
            COMP/CAR7   26/54 -> 27/54      SUPR/CAR2   22/54 -> 22/53
            CUPE/CAR2   25/50 -> 25/49      SUPR/CAR7   23/56 -> 23/57
            HEVY/CAR8    8/33 ->  7/33      SUPR/CAR8   16/45 -> 16/44
            MSCL/CAR2   24/56 -> 23/55

    So the headline is a title fact and the per-car count is a **build** fact.
    That is what this function measures rather than reads: the answer is a
    consequence of where a mesh's UVs land, so a re-strip that merges or
    splits one surface moves the count, and it moves in both directions —
    four gain a surface or a painted one, five lose one. Every difference is
    1 or 2 out of 33-57. **Nothing here should be quoted for a build it was
    not taken on**, even though the two cars named above agree on both and
    58 of 67 do.
    """
    from ..codecs import bgv as bgv_mod
    from ..codecs import bgvmodel
    from . import ps2mesh
    from . import pixels as px_mod

    _schemes, entries = scheme_colours(model, variance)
    if not entries:
        return []
    texture = bgv_mod.vehicle_texture(model)
    if texture is None:
        return []
    at = texture.offset + texture.pixels
    span = texture.width * texture.height
    if at + span > len(model.payload):
        return []
    indices = px_mod.unswizzle8(model.payload[at:at + span],
                                texture.width, texture.height)
    paint = set(entries)
    if level is None:
        levels = [l.level for l in (model.populated_lods or ())]
        level = max(levels) if levels else None

    out = []
    for lod, obj, mesh, _which, block in bgvmodel.render_blocks(model, None):
        if level is not None and lod.level != level:
            continue
        try:
            geo = ps2mesh.build_mesh(model.payload, block, model.endian,
                                     name="m")
        except Exception:                                    # noqa: BLE001
            continue
        uvs = geo.uvs[0] if getattr(geo, "uvs", None) else []
        hits = 0
        for u, v in uvs:
            x = int(round(u * texture.width)) % texture.width
            y = int(round(v * texture.height)) % texture.height
            if indices[y * texture.width + x] in paint:
                hits += 1
        out.append(PaintedSurface(obj.role, obj.slot, mesh.index,
                                  len(uvs), hits, hits > 0))
    return out


def paint_coverage(surfaces):
    """`{role: (painted, total)}` plus a `("total", ...)` row. For a sentence."""
    per = collections.OrderedDict()
    for row in surfaces:
        painted, total = per.get(row.role, (0, 0))
        per[row.role] = (painted + (1 if row.painted else 0), total + 1)
    painted = sum(v[0] for v in per.values())
    total = sum(v[1] for v in per.values())
    per["total"] = (painted, total)
    return per


def coverage_sentence(surfaces):
    """What a modeler needs to read, or `""` when there is nothing to say."""
    if not surfaces:
        return ""
    per = paint_coverage(surfaces)
    painted, total = per["total"]
    if painted == 0:
        return ("None of this car's %d surfaces sit on the paint area of its "
                "sheet, so the Colour button will change nothing. Move the "
                "bodywork onto the part of the sheet the schemes recolour."
                % total)
    bits = ", ".join("%d of %d %s" % (v[0], v[1], k)
                     for k, v in per.items() if k != "total")
    return ("%d of %d surfaces change colour when the player cycles the "
            "schemes -- %s." % (painted, total, bits))
