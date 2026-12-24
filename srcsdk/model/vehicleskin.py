r"""
srcsdk.model.vehicleskin — a Generation 2/3 vehicle's own skin, read and
written.

What was actually blocking a `.bgv` texture edit
------------------------------------------------
`tools.textures` told a user *"nothing writes a `CGtTexture` back from an
image"*, and that sentence was true about the SDK and wrong about the reason.
Every primitive the write needs was already here and proven:

    model.pixels.swizzle8 / unswizzle8      5,786 of 5,786 PS2 rasters
    model.pixels.clut_rgba / clut_write     the multi-palette CLUT, both ways
    model.texture.Image                     indices + palette + PNG carrier
    model.textureedit.Plan                  the identity, reversibility and
                                            refusal vocabulary, one planner
    codecs.bgv.vehicle_texture              the record, the offsets, the shape
    codecs.txd.ps2_clut_layout              where each palette sits

What was missing is **one fact the planner could not express**: a `.bgv`'s CLUT
is not a flat 1,024-byte palette. It is a `clut_width x clut_height` PSMCT32
image holding up to eight 16x16 palettes at declared origins, and consecutive
rows of one palette are `clut_width` entries apart in the file rather than 16.
`textureedit.plan_raster` wrote `Image.to_ps2()`'s flat CLUT at the palette
offset, which is byte-exact for a one-palette car and would **shred** every car
that declares more — writing 1,024 bytes across the first four rows of a
64-wide buffer, i.e. through the middle of four different color schemes. How
many cars are in each class is a count, so it is in the census and not in this
sentence (RC-T5).

**That fact now lives in the planner** (RC-T2). `RasterSite.clut` carries
`(buffer_width, origin)`, `plan_raster` has the strided branch, and the CLUT
bytes have one writer — `model.vehiclepaint.clut_substitutions`, because a
patch in a bank table is a paint scheme and the module that repaints one
through the game's own model is the module that owns writing its bytes. So this
module reduced to what only it knows: how to read a car's skin out of a
`CB4VehicleData`, how to state it as sites, and the one rule a flat site list
cannot — a car has ONE picture and N schemes over it, so exactly one scheme may
carry an edited plane. It does not re-read the record, does not re-derive an
offset, and does not own a pixel format: every one of those belongs to a module
named above, and this calls it.

The measured shape, and why no number is typed below
-----------------------------------------------------
**Every count in this module's sentences comes out of one file and none of
them is spelled here** (RC-T5). The file is `knowledge/skin_census.json`, taken
over every `.bgv`/`.btv` the corpus holds by

    python reconciliation/harnesses/skincorpus.py census

and read through `core.skincensus`. It records the date it was taken, the
`suiterun.tree_digest()` it was taken against, and the sha256 of every module
whose behaviour decides its counts — this one and the three it asks — so a
census taken against a different writer is a **red test** rather than a stale
number in a sentence somebody is reading. The four denominators that used to be
typed into the refusals below (the corpus total, the PS2 population, the PSP
population and the Xbox / Xbox 360 population) are now formatted from it, and
`tests.test_vehicleskin` reads the same file and fails if a sentence and the
census disagree — or if any of those numbers reappears as a literal in this
source.

What the census established about the files with a writable skin, as shapes
rather than counts (the counts are in the file, and the file is the one place
they are allowed to be):

    format word            0x25000004        -> **no mip chain**
    depth                  8 bpp
    CLUT entries           256               `model.texture.CLUT_ENTRIES`
    cpPixels               `PIXELS_OFFSET` of the record, always
    pixel plane            width * height bytes, contiguous
    CLUT region            clut_width * clut_height * 4 bytes, 16-byte aligned
    palettes declared      1, 2, 3, 4, 5, 6 or 8   (never 7)

Seven distinct palette counts, and `model.vehicleraster.SHAPES` knows three of
them — that table describes what a *generator* emits and this describes what
the corpus *holds*, which is why this module reads the shape from the record
rather than from a table of known shapes. The same split is why `PIXELS_OFFSET`
is imported rather than restated: `model.vehicleraster` owns where a *built*
record puts its pixels, the census says what every shipped record does, and a
test asserts the two still agree instead of a comment claiming they do.

Why an edit can never move a byte it did not mean to
----------------------------------------------------
Both regions have a size declared three times over — by the record's
`width`/`height`/`depth`, by the GS transfer packet's `NLOOP`, and by that
packet's `TRXREG` extent — and this module refuses any image that does not
match the record. So a skin edit is a **substitution and never a relayout**:
no offset moves, no size field changes, the padding between the pixel plane and
the CLUT packet is not touched, and the file's length is identical. That is
also why the residency budget is not consulted here — the payload cannot change
size, so there is nothing for it to answer.

The index plane is shared and that is the whole design
-------------------------------------------------------
A vehicle has **one** picture and **N** color schemes: the schemes are palettes
over one index plane, which is exactly why the front end's *Colour* button can
recolor a car without touching a pixel. So the export is N indexed PNGs that
carry the same indices and different palettes, labeled the way
`codecs.bgv.previews` already labels them (`paint`, `paint colour 1`, ...), and
the import is allowed to take an edited plane from any one of them — but
**refuses two PNGs that disagree about the plane**, because there is only one
plane and silently letting the last one win would discard an author's work
without saying so.

The labels are `codecs.bgv.paint_label`'s and are not respelled here. A label
is also a filename and the name a person read on the Image tab; the spelling is
a contract, not prose.

Texture and paint stay apart, and this is where the line is
-----------------------------------------------------------
`model.vehiclepaint.repaint` changes a scheme's **body color** through the
game's own paint model: it finds the entries that vary between banks, keeps the
shading ramp, and leaves lamps, glass and decals alone. This module changes
**bytes an author drew** — any pixel, any palette entry, no model of what a
color means. They are different operations on the same region and both are
legitimate; what would not be legitimate is offering one as a substitute for
the other, which is what the old refusal sentence did.

Stdlib-only. No I/O — a caller reads the payload and applies the plan.
"""
import collections

from ..codecs import bgv as bgv_mod
from ..codecs import txd as txd_mod
from ..core import skincensus as census_mod
from . import pixels as px
from . import texture as texture_mod
from . import textureedit as te
from . import vehiclepaint as paint_mod
from . import vehicleraster as raster_mod

#: How many entries one palette holds at each depth. `model.texture` owns the
#: mapping; this is the name it is under.
CLUT_ENTRIES = texture_mod.CLUT_ENTRIES

#: A palette patch is 16 entries wide and 16 rows tall in the CLUT buffer.
#: `model.vehiclepaint` owns the name, because a patch in a bank table is a
#: paint scheme and that module is the one writer of its bytes; a second 16
#: spelled here is the drift RC-T2 exists to remove.
PATCH = paint_mod.PATCH

#: The vehicle raster record: how long it is, and how far past its start the
#: pixels sit. `model.vehicleraster` owns both — it is the module that *builds*
#: a record — and this module reads every offset out of the file it was handed
#: and computes none, so these are here to be **checked against the corpus**
#: and never added to anything. `tests.test_vehicleskin` asserts that the
#: `cpPixels` value the census observed on every shipped car is exactly
#: `PIXELS_OFFSET`, which is the only way the two can be known to still agree
#: (RC-T5: the "+592" fact is imported, not typed).
RECORD_BYTES = raster_mod.RECORD_BYTES
PIXELS_OFFSET = raster_mod.PIXELS_OFFSET


# ---- the semantic object ----------------------------------------------------
class Scheme(collections.namedtuple("Scheme", "index label origin")):
    """One selectable color, and where its 256 entries sit in the buffer.

    `label` is `codecs.bgv.paint_label`'s, unchanged — the viewer already shows
    these names on the Image tab, so an exported PNG called `paint colour 3`
    is the picture the person was looking at when they pressed the button. A
    second naming convention here would be a second answer to *"which one is
    this?"*.
    """

    __slots__ = ()


class Skin(collections.namedtuple(
        "Skin", "name width height depth entries record_at pixels_at "
                "pixel_bytes clut_at clut_bytes buffer_width buffer_height "
                "schemes")):
    """A vehicle's own raster: one index plane and its color schemes.

    Every offset is **absolute in the payload** and every one of them came out
    of the file: `record_at` is `CB4VehicleData.mpTexture`, and `pixels_at` /
    `clut_at` are the record's own `cpPixels` / `palette`, which are relative
    to the record. Nothing is derived here, so nothing here can disagree with
    `codecs.bgv`.
    """

    __slots__ = ()

    @property
    def schemes_count(self):
        return len(self.schemes)

    @property
    def pixel_end(self):
        return self.pixels_at + self.pixel_bytes

    @property
    def clut_end(self):
        return self.clut_at + self.clut_bytes

    @property
    def shape(self):
        return "%dx%d at %d bpp" % (self.width, self.height, self.depth)

    @property
    def editable_bytes(self):
        """How much of the file a skin edit could reach, at most."""
        return self.pixel_bytes + self.clut_bytes


class SkinRefused(ValueError):
    """This vehicle has no skin this module will write, carrying the reason.

    `code` is the refusal's **stable name**, and it is stable because it holds
    no prose and no number. The census counts refusals by it. Keying a census
    on a refusal's own words instead would be a loop — the sentences below are
    formatted *from* the census, so changing a word would move the population
    the sentence is counted under, and the number in the new sentence would be
    the count of the old one. The POC's census keyed on the first nine words of
    each sentence and got away with it only because no number happened to fall
    inside nine words; that is an accident and not a rule (RC-T5).
    """

    def __init__(self, sentence, code=""):
        ValueError.__init__(self, sentence)
        self.code = code


#: Every refusal the census counts a population for. A code with no sentence,
#: or a sentence with no code, is a two-direction test failure.
REFUSAL_CODES = ("NO_RASTER", "NOT_PS2", "NOT_INDEXED", "COMPRESSED")


def _platforms(names, joiner="and"):
    """`("Xbox", "Xbox 360")` -> `"Xbox or Xbox 360"`, in the census's order.

    `joiner` because the two sentences that need this need different ones: a
    refusal enumerates the platforms a file **could** be one of ("or"), and the
    compressed sentence states what every compressed file in the corpus **is**
    ("and"). One list, read out loud two ways.
    """
    names = [str(n) for n in names]
    if not names:
        return ""
    if len(names) == 1:
        return names[0]
    return (", ".join(names[:-1]) + " " + joiner + " " + names[-1])


def sentences(census=None):
    """The four refusal sentences, formatted from a census. **No number here.**

    Every count is `census`'s and every one of them is formatted, never typed —
    which is the whole of register row RC-T5. Called once at import to build the
    module constants below, and called again by `tests.test_vehicleskin` with a
    census it loads from disk itself, so the test compares two independent
    derivations rather than an equality with itself.

    **With no census on this machine the sentences lose their counts and say
    so.** They do not lose the fact: which platform stores what is a structural
    claim this module can make on its own, and only the size of the population
    was ever a measurement. `core.attestation` made the same choice for the same
    reason — the SDK must still open files where the audit has never run — and
    the rule it implies is the one that matters: silence about a count, never an
    invented one.
    """
    c = census_mod.census() if census is None else census
    total = census_mod.count(c.files)
    fmt = census_mod.count

    # **Corrected 2026-10-24: one clause per platform, each true of its own.**
    # The measured sentence read: "this vehicle states no readable RwRaster at
    # mpTexture. Measured across %s files that is a platform fact rather than
    # a gap: %s of them state no raster and every one is an %s car, which
    # stores DXT behind its own header instead of an indexed raster". P5a
    # (2026-10-23) measured the Xbox half false: an Xbox car's paint is a
    # palettized D3DFMT_P8 texture behind the Xbox texture record, and it
    # decodes (`codecs.bgv.vehicle_native_paint`, population in
    # `tests.test_gen2platforms`). What stops this writer there is that SRC
    # has no Xbox paint writer, so that is what the Xbox clause says. The Xbox
    # 360 clause was checked on 2026-10-24 by scanning every 4-aligned offset
    # of 30 inflated Revenge payloads with `model.gen23raster.x360_raster`:
    # mpTexture is 0 on every one (P5a: on all of them), and each payload
    # carries Xenos texture records -- DXT1/3/5, 8_8_8_8 and 8-bit -- that
    # nothing links to the paint. So the old sentence's "DXT behind its own
    # header" stays true of Xbox 360 only, and is said only there.
    def clause(platform, n):
        """One platform's fact; `n` is its count, or None for no census."""
        if n is None:
            lead, keep, its, state, carry = (
                "an %s car" % platform, "keeps", "its", "states", "its "
                "payload carries")
        else:
            lead, keep, its, state, carry = (
                "the %s %s cars" % (fmt(n), platform), "keep", "their",
                "state", "their payloads carry")
        if platform == "Xbox":
            return ("%s %s %s paint as a palettized D3DFMT_P8 texture behind "
                    "the Xbox texture record; SRC decodes it for viewing and "
                    "export and has no Xbox paint writer, so it is refused "
                    "for writing" % (lead, keep, its))
        if platform == "Xbox 360":
            return ("%s %s no pointer at mpTexture (it is 0); %s Xenos "
                    "texture records, DXT among them, behind their own "
                    "header, and which one is the paint is not established, "
                    "so there is nothing here to write" % (lead, state, carry))
        return "%s %s no raster this writer reads" % (lead, state)

    if c.measured:
        by = c.refused_by_platform.get("NO_RASTER") or {}
        no_raster = (
            "this vehicle states no RwRaster at mpTexture, the record the PS2 "
            "skin writer edits. Measured across %s files, %s of them state no "
            "raster and every one is an %s car: %s"
            % (total, fmt(c.refused("NO_RASTER")),
               _platforms(c.refused_platforms("NO_RASTER"), "or"),
               "; ".join(clause(p, by[p])
                         for p in c.refused_platforms("NO_RASTER"))))
    else:
        no_raster = (
            "this vehicle states no RwRaster at mpTexture, the record the PS2 "
            "skin writer edits. Measured across the corpus, %s; %s. No skin "
            "census has been taken on this tree, so this sentence carries no "
            "count" % (clause("Xbox", None), clause("Xbox 360", None)))

    not_ps2 = ("this vehicle's raster is here and its palette is not a PS2 "
               "CLUT -- every entry's alpha byte would have to be 0..0x80 and "
               "is not. The raster is this file's; the pixel representation is "
               "the PSP's, and no reader claims it")
    if c.measured and c.refused("NOT_PS2"):
        not_ps2 += (". %s files of %s in the corpus are in this state and "
                    "every one of them is %s"
                    % (fmt(c.refused("NOT_PS2")), total,
                       _platforms(c.refused_platforms("NOT_PS2"))))

    ps2 = c.platform("PS2")
    indexed = c.writable_by_platform.get("PS2", 0)
    depth = c.only(c.depth)
    if c.measured and ps2:
        not_indexed = ("this vehicle's raster is %%d bpp. A skin is written as "
                       "indexed pixels plus a CLUT, and %s of %s PS2 cars are "
                       "%s -- a direct-color raster has no palette to write"
                       % (fmt(indexed), fmt(ps2),
                          ("%s bpp" % depth) if depth else "indexed"))
    else:
        not_indexed = ("this vehicle's raster is %d bpp. A skin is written as "
                       "indexed pixels plus a CLUT, and a direct-color raster "
                       "has no palette to write")

    compressed = ("this .bgv is zlib-compressed, so a byte substitution would "
                  "be a claim about a compressor rather than about the format")
    if c.measured and c.compressed:
        compressed += (". Every compressed file in the corpus -- %s of %s -- "
                       "is %s, which states no readable raster anyway"
                       % (fmt(c.compressed), total,
                          _platforms(c.compressed_by_platform)))

    return {"NO_RASTER": no_raster, "NOT_PS2": not_ps2,
            "NOT_INDEXED": not_indexed, "COMPRESSED": compressed}


#: Why a file states no writable skin. **A refusal names the platform fact, and
#: names the SDK's shortfall as a shortfall when that is what stops the write**,
#: because the two send a person to different places. Until 2026-10-24 this
#: read *"not the SDK's shortfall ... an Xbox car's pixels are not missing,
#: they are DXT behind another header"*; the Xbox pixels are P8 and decode, so
#: what refuses an Xbox car now is that SRC has no Xbox paint writer, and
#: `NO_RASTER` says exactly that. Formatted from `knowledge/skin_census.json`
#: at import and typed nowhere.
_SENTENCES = sentences()
NO_RASTER = _SENTENCES["NO_RASTER"]
NOT_PS2 = _SENTENCES["NOT_PS2"]
NOT_INDEXED = _SENTENCES["NOT_INDEXED"]
COMPRESSED = _SENTENCES["COMPRESSED"]


def skin_of_container(blob):
    """The writable PS2 skin of a BGV container's bytes.

    The codec parsing stays on the SDK side of the Explorer adapter boundary.
    """
    codec = bgv_mod.VehicleContainerCodec()
    return skin_of(codec.model_of(codec.parse(blob)))


def is_ps2_vehicle_paint(model):
    """Whether this decoded vehicle's own paint is a PS2 raster."""
    if model is None:
        return False
    tex = bgv_mod.vehicle_texture(model)
    return tex is not None and bgv_mod.paint_is_ps2(model, tex)


def skin_of(model):
    """The vehicle's skin, or raise `SkinRefused` naming why there is none.

    Raising rather than returning `None`: every caller needs the sentence, and
    a `None` that four surfaces each turn into their own wording is how one
    fact acquires four spellings.
    """
    if model is None:
        raise SkinRefused("the payload does not decode as CB4VehicleData, so "
                          "there is nothing in it to read a raster out of",
                          "NO_MODEL")
    tex = bgv_mod.vehicle_texture(model)
    if tex is None:
        raise SkinRefused(NO_RASTER, "NO_RASTER")
    if not bgv_mod.paint_is_ps2(model, tex):
        raise SkinRefused(NOT_PS2, "NOT_PS2")
    if tex.depth not in texture_mod.ENCODABLE_DEPTHS:
        raise SkinRefused(NOT_INDEXED % tex.depth, "NOT_INDEXED")
    payload = model.payload
    endian = ">" if model.big_endian else "<"
    try:
        record = txd_mod.ps2_raster(payload, tex.offset, endian)
    except txd_mod.RasterRefused as exc:
        raise SkinRefused(str(exc), "RASTER_REFUSED")
    width, origins = txd_mod.ps2_clut_layout(record)
    # **Asked, never matched.** `ps2_clut_layout` falls back to one flat 16-wide
    # palette whenever the record's declaration is not one it recognizes, and
    # that fallback is the right reading for a one-palette car. It is the
    # *wrong* reading for a car that declares eight and mis-declares its
    # blocks, so the two are distinguished: a fallback on a record claiming
    # more than one palette is a refusal, not a silent single-scheme edit that
    # would overwrite seven.
    #
    # The question goes to `codecs.txd`, which is the only module that can
    # answer it — a record declaring one 16x16 palette at block 0 is *believed*
    # and returns the fallback's own value, so the literal comparison this
    # replaces reported an answer as a refusal. RC-T4.
    fell_back = txd_mod.ps2_clut_layout_fell_back(record)
    if record.palettes > 1 and fell_back:
        raise SkinRefused(
            "this vehicle declares %d palettes and its CLUT block table does "
            "not resolve to %d distinct origins inside a %dx%d buffer, so "
            "where six of its colors live is not established. Writing the "
            "one origin that does resolve would leave the rest stale"
            % (record.palettes, record.palettes, record.clut_width,
               record.clut_height), "CLUT_UNRESOLVED")
    # The buffer's own declared shape, except where `ps2_clut_layout` fell
    # back — there the flat 16x16 reading *is* the buffer, and taking the
    # record's `clut_height` beside a width of 16 would claim a region the
    # fallback never addressed.
    if fell_back:
        buffer_width, buffer_height = PATCH, PATCH
    else:
        buffer_width, buffer_height = width, max(record.clut_height, PATCH)
    entries = CLUT_ENTRIES[tex.depth]
    pixel_bytes = tex.width * tex.height * tex.depth // 8
    clut_bytes = buffer_width * buffer_height * 4
    pixels_at = tex.offset + tex.pixels
    clut_at = tex.offset + tex.palette
    if pixels_at + pixel_bytes > len(payload):
        raise SkinRefused(
            "the raster declares %d pixel bytes from +0x%X and the payload "
            "ends at +0x%X" % (pixel_bytes, pixels_at, len(payload)),
            "PIXELS_PAST_END")
    if clut_at + clut_bytes > len(payload):
        raise SkinRefused(
            "the raster declares a %dx%d CLUT buffer from +0x%X and the "
            "payload ends at +0x%X"
            % (buffer_width, buffer_height, clut_at, len(payload)),
            "CLUT_PAST_END")
    if pixels_at + pixel_bytes > clut_at:
        raise SkinRefused(
            "the pixel plane would run into the CLUT (+0x%X..+0x%X against "
            "+0x%X), so the two regions this file declares overlap"
            % (pixels_at, pixels_at + pixel_bytes, clut_at),
            "REGIONS_OVERLAP")
    schemes = tuple(Scheme(i, bgv_mod.paint_label(i, len(origins)),
                           tuple(origin))
                    for i, origin in enumerate(origins))
    return Skin(record.name or "paint", tex.width, tex.height, tex.depth,
                entries, tex.offset, pixels_at, pixel_bytes, clut_at,
                clut_bytes, buffer_width, buffer_height, schemes)


def skin_or_none(model):
    """`skin_of` for a caller that only wants to know whether there is one."""
    try:
        return skin_of(model)
    except SkinRefused:
        return None


def refusal_of(model):
    """The sentence, or `""` when this vehicle's skin is writable."""
    try:
        skin_of(model)
    except SkinRefused as exc:
        return str(exc)
    return ""


# ---- the sites --------------------------------------------------------------
def sites_of(skin):
    """One `textureedit.RasterSite` per color scheme. **The producer half.**

    This module used to carry a planner beside `textureedit`'s, because the
    planner could not express one fact: a `.bgv`'s CLUT is not a flat
    1,024-byte palette but a `clut_width x clut_height` PSMCT32 image holding up
    to eight 16x16 palettes at declared origins. `RasterSite` now carries that
    fact — `clut` is `(buffer_width, origin)` — and `plan_raster` has the
    strided branch, so what is left here is a producer, which is what every
    other container has: `world_sites`, `dictionary_sites`, `vehicle_sites`,
    this. RC-T2.

    Every site names the same pixel plane, because there is one: **a car is one
    picture and N color schemes over it.** Which scheme carries the plane into
    a plan is `plan`'s decision below, and it is a decision because two schemes
    can disagree about it.
    """
    return [te.RasterSite(scheme.label, skin.width, skin.height, skin.depth,
                          skin.pixels_at, skin.clut_at,
                          {"scheme": str(scheme.index),
                           "origin": "%d,%d" % scheme.origin,
                           "clut_buffer": "%dx%d" % (skin.buffer_width,
                                                     skin.buffer_height)},
                          (skin.buffer_width, scheme.origin))
            for scheme in skin.schemes]


# ---- reading ----------------------------------------------------------------
def indices_of(payload, skin):
    """The shared index plane, one byte per pixel, row-major and top-down."""
    raw = payload[skin.pixels_at:skin.pixel_end]
    if skin.depth == 8:
        return px.unswizzle8(raw, skin.width, skin.height)
    return px.unswizzle4(raw, skin.width, skin.height)


def palette_of(payload, skin, scheme):
    """Scheme `scheme`'s 256 colors, read at its own origin."""
    return px.clut_rgba(payload, skin.clut_at, skin.entries,
                        skin.buffer_width, scheme.origin)


def images_of(payload, skin, source=""):
    """`{label: Image}` — one image per color scheme, sharing one plane.

    The export half, and it walks `skin.schemes`, which is the same list the
    import half walks. That is what makes *"an unedited export re-imports to
    nothing"* a property of the code rather than of two loops agreeing.

    **One reader, and there were two** (register row RC-T13, lane 6-1 F2).
    This function existed because `textureedit.images_from_sites` read the
    flat CLUT only, so a car's schemes could not come out of it; the two
    halves therefore walked the same site list through different functions,
    which is the one thing walking the same list was supposed to prevent.
    `images_from_sites` has the strided branch now — `RasterSite.clut`
    decides, exactly as it does in `plan_raster` — and this is the producer
    handing it the sites, which is all it ever should have been.
    """
    return te.images_from_sites(payload, sites_of(skin), source)


# ---- writing ----------------------------------------------------------------
def plan(payload, skin, images, source=""):
    """A `textureedit.Plan` putting `{label: Image}` back into `payload`.

    **No substitution is built here.** `textureedit.plan_raster` is the only
    planner and this hands it one site per scheme; what stays is the part that
    is a fact about a *car* rather than about a raster — which scheme carries
    the shared plane, and what to do when two of them disagree about it. The
    identity property, the refusal vocabulary and the reversibility are
    therefore the same ones the `.pss` and `.dic` paths get, not a second set
    that looks like them. RC-T2.

    Three refusals this path can raise and a flat site list cannot:

    * **two schemes disagree about the pixels.** There is one index plane; two
      edited PNGs that differ from the file *and* from each other cannot both
      be it, and picking one would throw the other away in silence.
    * **a name the file does not carry.** Already `plan_sites`' rule, kept
      here so a renamed PNG is reported rather than ignored.
    * **a shape that is not the record's.** Already `plan_sites`' rule; a
      vehicle raster's extent is declared in the GS packet beside it as well
      as in the record, so changing it is a relayout of both.
    """
    subs, refusals, unchanged = [], [], 0
    wanted = collections.OrderedDict(images)
    by_label = dict((site.name, site) for site in sites_of(skin))

    # -- the plane, once, from whichever scheme edited it ----------------
    file_indices = indices_of(payload, skin)
    edited_plane, edited_by, conflict = None, "", []
    for label, image in list(wanted.items()):
        if label not in by_label:
            continue
        ok, why = image.encodable
        if not ok:
            continue
        if (image.width, image.height, image.depth) != (skin.width,
                                                        skin.height,
                                                        skin.depth):
            continue
        plane = bytes(image.indices[:skin.width * skin.height])
        if plane == bytes(file_indices):
            continue
        if edited_plane is None:
            edited_plane, edited_by = plane, label
        elif plane != edited_plane:
            conflict.append(label)
    if conflict:
        # **Neither, and the sentence says neither.** An earlier version
        # applied the first plane and refused the rest, which is the behavior
        # the refusal explicitly promises not to have: a person who edited two
        # schemes differently would have had one of the two edits written and
        # been told the other was dropped, with no way to see which had won.
        # Refusing the whole plane leaves the file's own pixels in place, which
        # is the only outcome that is true for both authors.
        for label in [edited_by] + conflict:
            refusals.append(te.Refusal(
                label, "sdk",
                "this car has ONE picture and %d color schemes over it, and "
                "%s edit its pixels differently. Applying either would discard "
                "the other, so neither was applied and the car's pixels are "
                "unchanged: keep the picture the same in every scheme's PNG, "
                "or edit only one of them%s"
                % (skin.schemes_count,
                   " and ".join(repr(x) for x in [edited_by] + conflict),
                   _also_discarded(payload, skin, by_label, images, label))))
            wanted.pop(label, None)
        edited_plane, edited_by = None, ""

    if edited_plane is not None:
        # The plane, named for the car's own raster rather than for the scheme
        # whose PNG carried it, because there is one and it is the car's. Its
        # site's palette offset is `None`: this call plans the plane only, and
        # the same scheme's palette is planned with every other one below.
        got, refusal = te.plan_raster(payload, skin.pixels_at, None,
                                      wanted[edited_by], skin.name)
        if refusal is not None:
            refusals.append(refusal)
        else:
            subs.extend(got)

    # -- each scheme's palette, at its own origin ------------------------
    for label, image in wanted.items():
        site = by_label.get(label)
        if site is None:
            refusals.append(te.Refusal(
                label, "sdk",
                "no color scheme of this name is in the file; it carries %s"
                % ", ".join(repr(s.label) for s in skin.schemes)))
            continue
        # `plan_raster` asks whether the image encodes too, and asking first
        # here is the order rather than a duplicate: a depth the SDK cannot
        # encode is a fact about the image and a shape mismatch is a fact about
        # the fit, and a person who saved a PNG at 24-bit *and* at half size
        # needs to be told about the depth.
        ok, why = image.encodable
        if not ok:
            refusals.append(te.Refusal(label, "implementation", why))
            continue
        if (image.width, image.height, image.depth) != (skin.width,
                                                        skin.height,
                                                        skin.depth):
            refusals.append(te.Refusal(
                label, "serialisation",
                "the file holds %s and the replacement is %dx%d at %d bpp; "
                "changing a raster's shape is a relayout"
                % (skin.shape, image.width, image.height, image.depth)))
            continue
        got, refusal = te.plan_raster(payload, None, site.palette, image,
                                      label, site.clut)
        if refusal is not None:
            refusals.append(refusal)
        elif got:
            subs.extend(got)
        elif edited_plane is None or label != edited_by:
            unchanged += 1

    for label in images:
        if label not in by_label and not any(r.what == label
                                             for r in refusals):
            refusals.append(te.Refusal(
                label, "sdk",
                "no color scheme of this name is in the file, so the edit has "
                "nothing to attach to -- check the name in the PNG's "
                "srcsdk.name text"))
    return te.Plan(source, subs, refusals, unchanged)


def _also_discarded(payload, skin, by_label, images, label):
    """The clause naming a palette edit the conflict refusal also throws away.

    **Open question 6 of the texture recon, decided here.** A conflicting
    scheme is popped from `wanted` whole, so its *palette* edit goes with its
    pixels, and the refusal spoke only of pixels: a person who edited both was
    told about one. The fix is not to keep the palette — an edit that is half
    applied is the outcome the conflict refusal exists to prevent — but to
    **name what went with it**, so the sentence is the whole truth.

    It is asked, never assumed: the clause appears only when that scheme's
    palette actually differs from the file, because a sentence naming a palette
    edit that was never made is the same defect from the other side. That is
    also why the four writer controls are unmoved — the conflict control edits
    pixels only, and its refusal reads exactly as it did.
    """
    site = by_label.get(label)
    image = images.get(label)
    if site is None or image is None:
        return ""
    got = paint_mod.clut_substitutions(payload, site.palette, image.palette,
                                       skin.entries, site.clut[0],
                                       site.clut[1])
    if not got:
        return ""
    return (". Its palette edit was discarded with it, because a scheme whose "
            "pixels were not written is not a scheme that was written")


# ---- the proof --------------------------------------------------------------
def identity(payload, skin, source=""):
    """`(direct, through_png)` — two `Plan`s that must both be the identity.

    `tools.textures check` offers exactly this for a `.pss`, and it is the
    thing to run on a car before trusting the tool with a skin somebody drew:
    **exporting and re-importing without editing anything must produce no
    substitution at all**, not a rewrite that happens to match.

    The second plan goes out through PNG and back, because that is the trip an
    actual edit takes and it is where a lossy carrier would show up.
    """
    images = images_of(payload, skin, source)
    direct = plan(payload, skin, images, source)
    through = plan(payload, skin, collections.OrderedDict(
        (name, texture_mod.Image.from_png(image.to_png(), name=name,
                                          depth=image.depth))
        for name, image in images.items()), source)
    return direct, through


def span_ledger(skin, plan_):
    """Which declared region every substitution falls in, and what is left out.

    An edit that cannot say where each of its bytes went is an edit nobody can
    review. Every substitution must land inside the pixel plane or inside the
    CLUT buffer, and anything else is a defect in this module rather than a
    surprise about the file.
    """
    owned = collections.OrderedDict([("pixels", 0), ("clut", 0),
                                     ("UNOWNED", 0)])
    stray = []
    for sub in plan_.substitutions:
        start, end = sub.offset, sub.offset + len(sub.after)
        if skin.pixels_at <= start and end <= skin.pixel_end:
            owned["pixels"] += len(sub.after)
        elif skin.clut_at <= start and end <= skin.clut_end:
            owned["clut"] += len(sub.after)
        else:
            owned["UNOWNED"] += len(sub.after)
            stray.append(sub)
    return owned, tuple(stray)
