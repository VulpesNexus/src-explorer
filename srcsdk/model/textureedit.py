"""
srcsdk.model.textureedit — putting an edited texture back, as a diff.

**A return path is a DIFF, not an importer**, and the argument that settled it
for `.bgd` settles it here for the same reason. A texture importer would have to
rebuild the file that holds the raster — a `.pss` world of 335 MB, a `.dic`
dictionary, a `.rcx` car — and would therefore need an encoder for every
subsystem in it. A diff needs an encoder only for the pixels that changed, so
replacing one 256x256 skin touches 65,536 + 1,024 bytes and carries the other
ten million exactly as they were.

The three properties, each earned
---------------------------------
**Identity.** An unedited image produces *zero* substitutions. Not "a
substitution whose bytes happen to match" — none at all, because `plan()`
compares the encoded region against the file and drops what did not move. This
is `only write what moved` from the Blender path, one layer down, and it is what
makes it safe to run an import over a whole track.

**Reversibility.** Every `Substitution` records `before` as well as `after`,
so `inverse()` is exact and `transaction.Operation` will accept it. A texture
import is undoable by construction rather than by a backup file.

**Refusal over relayout.** A replacement that is not the same size is
**refused**, naming the difference. A PS2 raster's extent and depth are declared
in structures this module does not own and its neighbors are addressed by
absolute offset, so resizing one is a relayout of the containing file — the
same obstacle as `.bgd` record insertion (T120), and it belongs to that work,
not to this. Refusing is the honest answer; silently padding would produce a
file that parses and renders garbage.

Stdlib-only. No I/O — a caller reads the blob and writes the result.
"""
import collections

from . import pixels as _pixels
from . import texture as _texture

#: **Which of a texture's two domains a substitution moved.** A car is not one
#: domain: `knowledge.b3vehicledomains` carries `raster` — the pixels an author
#: drew — beside `paint_schemes` — the palette banks the game's *Colour* button
#: moves between — and a report that counts "regions replaced" cannot say which
#: of them a person's edit reached. `Substitution.what` has always said it in
#: prose ("paint colour 3 palette"), and a surface that recovered the fact by
#: splitting that prose would be the frontend restating a backend fact. So the
#: planner publishes it as data. RC-T2.
#:
#: `PALETTE` and `PAINT` are the same bytes seen as two different things, and
#: the difference is the file's, not a judgment: a flat 1,024-byte CLUT belongs
#: to one raster and a 16x16 patch at a declared origin inside a wider buffer is
#: one of a car's selectable colors.
PIXELS = "pixels"
PALETTE = "palette"
PAINT = "paint"

#: Every domain a substitution may declare, so a caller checks against this
#: rather than against a literal it spelled for itself.
DOMAINS = (PIXELS, PALETTE, PAINT)

#: One replaced byte range. `before` is what the file held, `after` what it will
#: hold, and both are kept because a change that cannot state what it displaced
#: cannot be reversed. `domain` is one of `DOMAINS` and `slot` is the name of
#: the raster or color scheme it belongs to; both are `""` for a substitution
#: made by something that does not state them.
Substitution = collections.namedtuple(
    "Substitution", "offset before after what domain slot",
    defaults=("", ""))

#: **Where one raster lives in one file.** The single shape every container
#: reduces to, so the planner is written once: a `.pss` world states these
#: offsets in its raster records, a `.dic` derives them from its own chunk
#: layout, and neither has to know how the other is arranged. Adding a third
#: container is a producer, not a branch in the planner.
#:
#: `clut` is `None` for a raster whose palette is the flat 1,024 bytes
#: `Image.to_ps2()` produces, and `(buffer_width, origin)` for one whose palette
#: is a 16x16 patch inside a wider PSMCT32 buffer — a `.bgv` car's paint banks,
#: where consecutive rows of one palette are `buffer_width` entries apart in the
#: file rather than 16. `model.vehicleskin` is the producer that states it.
#:
#: **`images_from_sites` reads the flat layout only.** The strided half landed
#: on the writing side (RC-T2); a strided site's images come from its own
#: producer, `vehicleskin.images_of`, and this is recorded here rather than
#: discovered by a fourth container.
#:
#: `levels` is `None`, or the raster's whole mip chain as `model.mipchain`
#: states it (`mipchain.Level`s, level 0 first). **A site that carries more
#: than one level has its mips rebuilt when level 0's pixels move** — see
#: `plan_sites`. Before 2026-10-24 no site carried a chain, and an edit wrote
#: level 0 only, leaving the shipped mips to show the old picture at a
#: distance. The Generation 2/3 `STATIC.DAT` producer is
#: `mipchain.static_sites`, and since the same day the `.pss` producer
#: (`world_survey`) states the chain too. *Superseded sentence, kept:*
#: "Generation 0/1 `.pss` sites (`world_sites`) do not carry a chain yet, so
#: a mipmapped Burnout 2 world raster still gets a level-0-only write: that
#: is the same defect, not addressed here."
RasterSite = collections.namedtuple(
    "RasterSite", "name width height depth pixels palette scalars clut levels",
    defaults=(None, None))

#: **A raster the file holds and this SDK will not write, with the sentence.**
#: A producer that drops such a raster silently makes a surface say *"no
#: texture of this name is in the file"* about a texture that is plainly in
#: it. `kind` is a `Refusal` kind; `why` is shown to the person as it stands.
Unwritable = collections.namedtuple(
    "Unwritable", "name width height depth kind why")

#: **What a producer found in one file**: the writable `sites`, the rasters it
#: holds and will not write (`refused`, `Unwritable`s), and — when `sites` is
#: empty — `none_why`, the one sentence that says why nothing here can go
#: back (a platform whose rasters this SDK does not encode, say). Added
#: 2026-10-24 for the Generation 2/3 `STATIC.DAT` / `ENVIRO.DAT` producers,
#: which have all three; `texturecapability.surveyed_provider` reads it.
Survey = collections.namedtuple("Survey", "sites refused none_why")

#: Why a replacement that is not the same size is refused, said once because
#: both regions refuse it for the same reason.
_SIZE_REFUSAL = ("the file holds %d bytes of %s here and the replacement is "
                 "%d; changing a raster's size is a relayout of the containing "
                 "file, not a substitution")


class Refusal(collections.namedtuple("Refusal", "what kind why")):
    """Why one texture could not be written back.

    `kind` is an obstacle kind from the project's own taxonomy — `sdk`,
    `serialisation`, `implementation`, `unknown`, `engine` — and **only
    `engine` means no**. Nothing this path produces is an `engine` obstacle and
    a test asserts it: every refusal here is a size mismatch (`serialisation`,
    i.e. relayout, T120) or an unencodable depth (`implementation`). If that
    ever changes it is a real finding about the engine.
    """

    __slots__ = ()


class Plan(object):
    """What an import would do to one file, before it does it."""

    def __init__(self, source="", substitutions=(), refusals=(),
                 unchanged=0, mips=None):
        self.source = source
        self.substitutions = list(substitutions)
        self.refusals = list(refusals)
        #: Textures compared and found identical. Counted, because "nothing
        #: happened" and "nothing was looked at" are different facts and a
        #: report that cannot tell them apart is the one nobody trusts.
        self.unchanged = unchanged
        #: `{texture name: [mipchain.LevelResult]}` for every texture whose
        #: mip chain this plan rebuilt — one row per level below 0, written
        #: or not, so a report can say what happened at each distance.
        self.mips = dict(mips or {})

    @property
    def bytes_changed(self):
        return sum(len(s.after) for s in self.substitutions)

    @property
    def looked_at(self):
        """How many textures this plan actually compared."""
        return len(self.substitutions) + len(self.refusals) + self.unchanged

    @property
    def is_identity(self):
        """True when every texture was compared and every one already matched.

        **Not "no substitutions".** That reading made three different outcomes
        report the same sentence — *"every texture in that folder matches the
        asset already"* — and two of them are false:

            compared 119, all matched                 -> true
            compared 119, 1 REFUSED, 118 matched      -> the refused one does
                                                         NOT match, and the
                                                         user's edit was
                                                         discarded silently
            compared NOTHING (empty or wrong folder)  -> a claim about 119
                                                         rasters, made after
                                                         comparing none

        This class's own docstring already said *"nothing happened and nothing
        was looked at are different facts and a report that cannot tell them
        apart is the one nobody trusts"*, and `is_identity` could not tell them
        apart. `looked_at` is the third fact it was missing.
        """
        return (self.looked_at > 0
                and not self.substitutions
                and not self.refusals)

    def apply(self, blob):
        """Return `blob` with every substitution applied.

        Overlap is refused rather than resolved. Two substitutions covering the
        same byte means two textures were located at one address, which is a
        defect in whatever produced the offsets — applying them in some order
        would hide it, and the span ledger's own rule is that a gap or an
        overlap fails loudly.
        """
        out = bytearray(blob)
        seen = []
        for s in sorted(self.substitutions, key=lambda s: s.offset):
            end = s.offset + len(s.after)
            if seen and s.offset < seen[-1]:
                raise ValueError(
                    "two substitutions overlap at offset %d (%s); the offsets "
                    "they came from disagree about where a raster lives"
                    % (s.offset, s.what))
            if end > len(out):
                raise ValueError(
                    "%s would write past the end of the file (%d > %d)"
                    % (s.what, end, len(out)))
            if bytes(out[s.offset:end]) != s.before:
                raise ValueError(
                    "%s: the file does not hold the bytes this plan was made "
                    "against, so it is not the file the plan was made from"
                    % s.what)
            out[s.offset:end] = s.after
            seen.append(end)
        return bytes(out)

    def inverse(self):
        """The plan that undoes this one. Exact, never a best effort."""
        return Plan(self.source,
                    [Substitution(s.offset, s.after, s.before, s.what,
                                  s.domain, s.slot)
                     for s in self.substitutions],
                    self.refusals, self.unchanged, self.mips)

    @property
    def textures_changed(self):
        """How many **textures** this plan writes — not how many byte ranges.

        One texture is several substitutions whenever more than one region
        moved: its pixels and its palette, and since 2026-10-24 every mip
        level `plan_sites` rebuilt. A substitution names its texture in
        `slot`; one made by a producer that states none counts by `what`.
        """
        return len(set(s.slot or s.what for s in self.substitutions))

    @property
    def levels_rebuilt(self):
        """Mip levels below 0 that were rebuilt, over every texture, and how
        many of them that wrote bytes: `(rebuilt, written)`."""
        rows = [r for results in self.mips.values() for r in results or ()]
        return len(rows), sum(1 for r in rows if r.bytes_changed)

    def explain(self):
        """Intent-first prose. What changed, what did not, and why not.

        **The headline counts textures.** It said *"6 textures replaced"*
        for one edited texture whose level 0 and five mip levels were
        written, because it counted substitutions; superseded headline, kept:
        ``"%d texture%s replaced, %d bytes" % (len(self.substitutions), ...)``.
        """
        lines = []
        if self.substitutions:
            n = self.textures_changed
            regions = len(self.substitutions)
            head = "%d texture%s replaced, %d bytes in %d region%s" % (
                n, "" if n == 1 else "s", self.bytes_changed, regions,
                "" if regions == 1 else "s")
            rebuilt, written = self.levels_rebuilt
            if rebuilt:
                head += "; %d mip level%s rebuilt from the edit (%d written)" % (
                    rebuilt, "" if rebuilt == 1 else "s", written)
            lines.append(head)
            for s in self.substitutions:
                lines.append("  [x] %s -- %d bytes at +0x%X"
                             % (s.what, len(s.after), s.offset))
            if self.mips:
                from . import mipchain
                for name, results in self.mips.items():
                    lines.append("  mip levels of %s rebuilt (%s):"
                                 % (name, mipchain.FILTER % "2^k"))
                    lines.extend("    " + line
                                 for line in mipchain.explain(results))
        elif not self.looked_at:
            lines.append("nothing was compared: no replacement texture was "
                         "found in that folder, so this says nothing about "
                         "whether the file's textures match")
        elif self.refusals and not self.unchanged:
            lines.append("nothing written: every texture that differs was "
                         "REFUSED -- see below")
        elif self.refusals:
            lines.append("nothing written: %d texture%s already match%s the "
                         "file and %d could NOT be written -- see below"
                         % (self.unchanged,
                            "" if self.unchanged == 1 else "s",
                            "es" if self.unchanged == 1 else "",
                            len(self.refusals)))
        else:
            lines.append("nothing to write: every texture matches the file")
        if self.unchanged:
            lines.append("%d texture%s unchanged" % (self.unchanged,
                                                     "" if self.unchanged == 1
                                                     else "s"))
        for r in self.refusals:
            lines.append("  [ ] %s -- %s (%s)" % (r.what, r.why, r.kind))
        return "\n".join(lines)

    def __repr__(self):
        return "Plan(%d substitutions, %d refusals, %d unchanged)" % (
            len(self.substitutions), len(self.refusals), self.unchanged)


def plan_raster(blob, pixels_offset, palette_offset, image, what="",
                clut=None):
    """Substitutions that put `image` at those two offsets, or a `Refusal`.

    Returns `(substitutions, refusal)` with exactly one of them empty/None.
    The offsets are the caller's — read out of the file that holds the raster,
    never derived here.

    **An offset may be `None`, meaning this site does not carry that region.**
    A vehicle's N color schemes are N palettes over **one** index plane, so
    exactly one of them carries the pixels and the others carry only their own
    CLUT patch. Planning the plane once per scheme would put N substitutions at
    one address, which `Plan.apply` refuses as an overlap — correctly, because
    it is one.

    **`clut` is the strided branch, and it is why there is one planner.**
    `None` is the flat 1,024-byte palette `Image.to_ps2()` produces, which is
    what a `.pss` world and a `.dic` dictionary hold at `palette_offset`.
    `(buffer_width, origin)` is a 16x16 patch inside a wider PSMCT32 buffer,
    where consecutive rows of one palette are `buffer_width` entries apart in
    the file rather than 16 — a `.bgv` car's paint banks. Writing the flat form
    there lays 1,024 bytes across the first four rows of a 64-wide buffer, i.e.
    through the middle of four different color schemes. That is byte-exact for
    a one-palette car and destructive for every other car with a writable skin
    -- the two populations are `schemes["1"]` and its complement against
    `with_a_writable_skin` in `srcsdk/knowledge/skin_census.json`, read through
    `core.skincensus` (register rows RC-T5 and RC-T11: a number in a sentence
    is a census claim, and this docstring typed two of them). A second planner
    beside this one was the alternative and it is the alternative this module's
    own docstring forbids: two writers deciding the same bytes by different
    rules drift.

    The strided bytes are **`model.vehiclepaint`'s**. A patch in a bank table
    is a paint scheme, that module owns writing one, and the CLUT has one
    writer. RC-T2.
    """
    what = what or image.name or "texture"
    ok, why = image.encodable
    if not ok:
        return (), Refusal(what, "implementation", why)
    # **Encoded only where it is read.** `to_ps2()` swizzles the whole index
    # plane, which is 65,536 bytes through a Python loop for a car's skin, and
    # a strided site that does not carry the plane needs neither half of it:
    # its palette goes to the CLUT writer as colors, not as flat bytes. Doing
    # it anyway cost the whole-corpus identity census (`skincorpus.py
    # identity`, every file with a writable skin) **557.1 s against 132.3 s**
    # (measured 2026-09-07, both on this machine), because a car's eight
    # schemes each asked for an encode of a plane nobody was writing.
    plane = flat = None
    if pixels_offset is not None or clut is None:
        try:
            plane, flat = image.to_ps2()
        except ValueError as exc:                          # noqa: BLE001
            return (), Refusal(what, "implementation", str(exc))

    out = []
    if pixels_offset is not None:
        before = blob[pixels_offset:pixels_offset + len(plane)]
        if len(before) != len(plane):
            return (), Refusal(what, "serialisation",
                               _SIZE_REFUSAL % (len(before), PIXELS,
                                                len(plane)))
        if before != plane:
            out.append(_narrow(pixels_offset, before, plane,
                               "%s %s" % (what, PIXELS), PIXELS, what))
    if palette_offset is not None and clut is None:
        before = blob[palette_offset:palette_offset + len(flat)]
        if len(before) != len(flat):
            return (), Refusal(what, "serialisation",
                               _SIZE_REFUSAL % (len(before), PALETTE,
                                                len(flat)))
        if before != flat:
            out.append(_narrow(palette_offset, before, flat,
                               "%s %s" % (what, PALETTE), PALETTE, what))
    elif palette_offset is not None:
        # Imported inside the call, not at module scope: `vehiclepaint` reads
        # `codecs.bgv`, and a planner that pulled a codec in to load itself
        # would be a cycle held open by nothing. The flat path never touches
        # it. Same rule as `project()` and `dictionary_sites()` below.
        from . import vehiclepaint as paint_mod
        buffer_width, origin = clut
        out.extend(paint_mod.clut_substitutions(
            blob, palette_offset, image.palette,
            _texture.CLUT_ENTRIES[image.depth], buffer_width, origin,
            "%s %s" % (what, PALETTE), what))
    return tuple(out), None


def _narrow(offset, before, after, what, domain="", slot=""):
    """Trim a substitution to the bytes that actually differ.

    **Only write what moved**, at byte granularity. Replacing a whole 65,536
    byte pixel plane because four pixels changed is functionally correct and
    reports a false number: a plan that says *"5,120 bytes"* when 513 moved
    cannot be audited, and a reviewer comparing it against a hex diff would
    find it overstated. The trimmed form is still exactly reversible, because
    `before` is trimmed with it.
    """
    head = 0
    limit = min(len(before), len(after))
    while head < limit and before[head] == after[head]:
        head += 1
    tail = 0
    while tail < limit - head and before[-1 - tail] == after[-1 - tail]:
        tail += 1
    end = len(after) - tail
    return Substitution(offset + head, before[head:end], after[head:end], what,
                        domain, slot)


def plan_sites(blob, sites, images, source="", mip_mode=None):
    """A `Plan` for `{name: Image}` against a list of `RasterSite`.

    The walk over a flat site list; `plan_raster` beneath it is **the only
    planner**, and a container whose sites do not reduce to a flat list — a car,
    whose N schemes share one plane — reaches that function directly rather than
    growing a second one (`model.vehicleskin.plan`, RC-T2). Either way the
    identity property, the refusal vocabulary and the reversibility are proved
    once instead of once per format.

    A name the file does not carry is **reported**, never ignored — a user who
    renamed a PNG in an image editor should be told the edit did not land, not
    left believing it did.

    **A site with a mip chain gets its chain rebuilt** (`site.levels`, more
    than one level). When level 0's pixels move, every level below it is
    rebuilt from the edited picture by `model.mipchain.plan_levels` and
    written at its own transfer, in place; the per-level result is
    `Plan.mips[name]`. This is the default, and `mip_mode` is
    `mipchain.CHANGED` (texels whose level-0 footprint moved) or
    `mipchain.ALL`. Nothing is rebuilt when level 0 did not move — a palette
    edit recolors every level through the shared CLUT on its own, and an
    unedited round trip stays byte-identical although the shipped mips are not
    this filter's output. If the chain cannot be rebuilt the texture is
    REFUSED whole, because writing level 0 alone is the defect.
    """
    subs, refusals, unchanged = [], [], 0
    mips = {}
    wanted = dict(images)
    for site in sites:
        image = wanted.pop(site.name, None) if site.name else None
        if image is None:
            continue
        if (site.width, site.height, site.depth) != (image.width,
                                                     image.height,
                                                     image.depth):
            refusals.append(Refusal(
                site.name, "serialisation",
                "the file holds %dx%d at %d bpp and the replacement is %dx%d "
                "at %d bpp; changing a raster's shape is a relayout"
                % (site.width, site.height, site.depth,
                   image.width, image.height, image.depth)))
            continue
        got, refusal = plan_raster(blob, site.pixels, site.palette, image,
                                   site.name, site.clut)
        if (refusal is None and site.levels and len(site.levels) > 1
                and any(s.domain == PIXELS for s in got)):
            got, refusal, results = _with_mips(blob, site, image, got,
                                               mip_mode)
            if refusal is None:
                mips[site.name] = results
        if refusal is not None:
            refusals.append(refusal)
        elif got:
            subs.extend(got)
        else:
            unchanged += 1
    for name in wanted:
        refusals.append(Refusal(
            name, "sdk",
            "no texture of this name is in the file, so the edit has nothing "
            "to attach to -- check the name in the PNG's srcsdk.name text"))
    return Plan(source, subs, refusals, unchanged, mips)


def _with_mips(blob, site, image, got, mip_mode):
    """`(substitutions, refusal, results)`: level 0's plus the rebuilt chain.

    Imported inside the call: `mipchain` imports this module for
    `RasterSite` and `_narrow`, and only a site with a chain needs it.
    """
    from . import mipchain
    old = _plane(blob, site)
    old_palette = _pixels.clut_rgba(blob, site.palette,
                                    _texture.CLUT_ENTRIES[site.depth])
    try:
        extra, results = mipchain.plan_levels(
            blob, site.levels, old, image, site.name,
            mip_mode or mipchain.CHANGED, old_palette)
    except mipchain.ChainRefused as exc:
        return (), Refusal(site.name, "implementation",
                           "level 0 moved and its mip chain could not be "
                           "rebuilt (%s); writing level 0 alone would leave "
                           "the old picture at a distance" % exc), None
    return tuple(got) + tuple(extra), None, results


def _plane(blob, site):
    """One site's index plane, unswizzled. The same two lines
    `texture.Image.from_ps2` runs, reachable without a palette so a car's N
    schemes can share one decode."""
    count = site.width * site.height // (2 if site.depth == 4 else 1)
    raw = blob[site.pixels:site.pixels + count]
    return (_pixels.unswizzle8(raw, site.width, site.height)
            if site.depth == 8
            else _pixels.unswizzle4(raw, site.width, site.height))


def image_at(blob, site, source="", indices=None):
    """One `RasterSite`'s picture. **`site.clut` decides**, as it does for the
    planner (register row RC-T13).

    `None` is the flat 1,024-byte palette at `site.palette`, which is what
    `Image.from_ps2` reads and what a `.pss` world and a `.dic` dictionary
    hold. `(buffer_width, origin)` is a 16x16 patch inside a wider PSMCT32
    buffer — a `.bgv` car's paint banks — and reading *that* as a flat palette
    takes the first 1,024 bytes of the buffer, i.e. the first four rows of
    four different color schemes, and calls the result every scheme's picture.

    `indices` lets a caller that has already decoded the shared plane hand it
    in: a car is one picture and N color schemes over it, so N sites name one
    `site.pixels` and decoding it N times is 65,536 bytes through a Python
    loop per scheme.
    """
    if site.clut is None:
        return _texture.Image.from_ps2(
            blob, site.pixels, site.palette, site.width, site.height,
            site.depth, name=site.name, scalars=dict(site.scalars),
            source=source)
    buffer_width, origin = site.clut
    if indices is None:
        indices = _plane(blob, site)
    palette = _pixels.clut_rgba(blob, site.palette,
                                _texture.CLUT_ENTRIES[site.depth],
                                buffer_width, origin)
    return _texture.Image(site.name, site.width, site.height, site.depth,
                          indices, palette, scalars=dict(site.scalars),
                          source=source)


def images_from_sites(blob, sites, source=""):
    """`{name: Image}` for every site. The export half.

    Export and import walk the *same* site list, so the two agree about which
    rasters exist by construction rather than by two loops written months
    apart. That is what makes "an unedited export re-imports to nothing" a
    property rather than a coincidence.

    **It read the flat CLUT only, and the import half did not** (register row
    RC-T13, lane 6-1 F2). `plan_raster` has taken the strided branch since
    RC-T2 and this function had none, so `model.vehicleskin.images_of` grew a
    second reader for a car and export and import walked different functions
    over the same site list — which is the one thing walking the same list was
    supposed to prevent. `images_of` now delegates here, and there is one
    reader.

    The shared plane is decoded **once per `site.pixels`**, because that is
    what a car is: one picture and N color schemes over it.
    """
    out = collections.OrderedDict()
    planes = {}
    for site in sites:
        indices = None
        if site.clut is not None:
            key = (site.pixels, site.width, site.height, site.depth)
            if key not in planes:
                planes[key] = _plane(blob, site)
            indices = planes[key]
        out[site.name] = image_at(blob, site, source, indices)
    return out


# ---- producers: one per container, no planner branches ----------------------
def world_sites(world):
    """Every writable PS2 raster in a parsed `.pss`/`.psw`/`.p2w` world
    (`world_survey`'s sites)."""
    return list(world_survey(world).sites)


def world_survey(world):
    """`Survey` of a parsed `.pss` world: its writable PS2 rasters, **each
    with its mip chain**, and the ones it refuses, with their sentences.

    Until 2026-10-24 a mipmapped Burnout 2 world raster was offered as level 0
    alone, so an edit showed the new picture up close and the old one at a
    distance — the defect `model.mipchain` closed for Generation 2/3. A
    `.pss` `RwRaster` carries the same chain (`mipchain.pss_chain_of`, which
    states the measurement), so the site now carries `levels` and
    `plan_sites` rebuilds them. A raster is refused, never offered level 0
    alone, when its record declares mip levels and the chain is not the
    measured shape, or when its level 0 is stored padded.
    """
    from . import mipchain
    sites, refused = [], []
    blob = getattr(world, "blob", None)
    offset_of = getattr(world, "offset_of", None)
    for site, raster in _world_sites(world):
        if blob is None or offset_of is None:
            sites.append(site)
            continue
        mipmapped = bool(blob[raster.offset + mipchain.CFORMAT_AT] & 0x80)
        try:
            levels = mipchain.pss_chain_of(blob, raster, offset_of)
        except mipchain.ChainRefused as exc:
            if mipmapped:
                refused.append(Unwritable(
                    site.name, site.width, site.height, site.depth,
                    "implementation",
                    "its mip chain is not stored the way SRC rebuilds one "
                    "(%s), and writing the full-size picture alone would "
                    "leave the old one showing at a distance" % exc))
            else:
                sites.append(site)
            continue
        if levels[0].padded != levels[0].logical:
            refused.append(Unwritable(
                site.name, site.width, site.height, site.depth,
                "implementation",
                "its full-size picture is %dx%d and is stored padded to "
                "%dx%d; SRC writes a picture at its own size, so an edit "
                "would land in the wrong shape"
                % (levels[0].logical + levels[0].padded)))
            continue
        sites.append(site._replace(levels=levels) if len(levels) > 1
                     else site)
    return Survey(tuple(sites), tuple(refused), "")


def _world_sites(world):
    """`[(RasterSite, raster)]` — every PS2 raster with both pointers.

    The offsets are the file's own — `pss` resolves `mpPixels`/`mpPalette`
    through the file's relocation base and this function only reads what the
    codec already computed.
    """
    out = []
    for tx in getattr(world, "rw_textures", ()) or ():
        raster = getattr(tx, "raster", None)
        if raster is None or raster.depth not in _texture.ENCODABLE_DEPTHS:
            continue
        if not raster.pixels_offset or not raster.palette_offset:
            continue
        # **This function's own first line says "every writable *PS2*
        # raster", and it did not test for one.** A raster whose pixels live
        # in a GameCube or Xbox native extension declares its encoding in
        # `gx_format` / `dxt_format`, and `model.pixels` has decoders for both
        # and an encoder for neither — `swizzle4`, `swizzle8`, `clut_bytes`
        # and `rgba_to_indexed` are the PS2 page interleave and nothing else.
        #
        # Measured on GameCube `APTL.PSS`: **202 of 202 rasters carry a
        # `gx_format`, are 4 bpp, and have both pointers**, so every one of
        # them passed the two tests above and the bundle told a user all 202
        # textures could go back into the game. They cannot. This is the first
        # move **T195** names — *"if those rasters cannot be written back
        # they are refusals, not substitutions"* — and it is one condition.
        #
        # They are not dropped: `project()` still carries them `view_only`
        # with the platform's own reason, so the folder is complete and only
        # the claim changed.
        if getattr(raster, "gx_format", None) is not None:
            continue
        if getattr(raster, "dxt_format", None) is not None:
            continue
        scalars = {}
        if getattr(tx, "mask", None):
            scalars["mask"] = tx.mask
        if getattr(tx, "filter_addressing", None) is not None:
            scalars["filter_addressing"] = tx.filter_addressing
        out.append((RasterSite(tx.name, raster.width, raster.height,
                               raster.depth, raster.pixels_offset,
                               raster.palette_offset, scalars), raster))
    return out


def project(images, view_only=(), reason=""):
    """`(payloads, index)` — a texture set as bundle files plus its manifest.

    **The projection every asset kind shares.** A track and a car hold their
    rasters in different files and reduce to the same two things: a folder of
    PNGs and an index saying, per texture, whether that PNG can go back into
    the game. Adding a kind is a call to this function, not a second exporter.

    `images` is `{name: Image}` for rasters the SDK can **write** — those
    become **indexed** PNGs and are marked `editable`. `view_only` is an
    iterable of anything with `label`, `width`, `height` and `rgba` (a
    `core.preview.ImageTrack`) for rasters that decode and cannot be written;
    those become ordinary RGBA PNGs and are marked with `reason`.

    **Both are exported, and the difference is declared rather than hidden.**
    Omitting the view-only ones would lose data the SDK holds; exporting them
    unmarked would invite an edit that can never return. A folder of PNGs
    cannot say which of them is which, so the index is not optional.

    Filenames are disambiguated here because `export.safe_name` can flatten two
    engine names onto one, and a collision would silently make one texture
    overwrite another on the way out.
    """
    # `bundle` owns the directory name and `export` owns the PNG writers.
    # Imported here rather than at module scope because `bundle` has no reason
    # to be loaded by a caller that only wants to plan an edit.
    from . import bundle as bundle_mod, export as export_mod

    folder = bundle_mod.TEXTURES
    payloads, index, used = {}, [], {}

    def _file(name):
        stem = export_mod.safe_name(name or "texture")
        n = used.get(stem.lower(), 0)
        used[stem.lower()] = n + 1
        return "%s.png" % (stem if not n else "%s.%03d" % (stem, n))

    for name, image in images.items():
        fname = _file(name)
        payloads["%s/%s" % (folder, fname)] = image.to_png()
        index.append({"name": name, "file": fname,
                      "width": image.width, "height": image.height,
                      "depth": image.depth, "indexed": True,
                      "editable": True, "reason": ""})
    for track in view_only:
        label = getattr(track, "label", "") or ""
        if label in images or not getattr(track, "rgba", None):
            continue
        fname = _file(label)
        payloads["%s/%s" % (folder, fname)] = export_mod.png_bytes(
            track.width, track.height, track.rgba)
        index.append({"name": label, "file": fname,
                      "width": track.width, "height": track.height,
                      "depth": 0, "indexed": False, "editable": False,
                      "reason": _reason_for(track, reason)})
    return payloads, index


def _reason_for(track, reason):
    """Why *this* raster cannot go back, not why some raster cannot.

    `reason` is the caller's default and covers the common case — a platform
    whose rasters the SDK decodes and cannot encode. It is **wrong** for a
    Burnout 1 PS2 world texture, where the encoder exists (`model.pixels`
    re-encodes 5,786 of 5,786 PS2 rasters byte-exact) and what is missing is a
    `RasterSite` producer for the streamed `.psw` arena. Printing the platform
    sentence there sends a reader to look for an encoder that is already
    written.

    **A wrong explanation is worse than a missing one** — the rule this
    project adopted after one sentence about GameCube was being shown to Xbox
    users. Callers may pass a `{name: reason}` mapping or a callable; anything
    else is used as the single default.
    """
    label = getattr(track, "label", "") or ""
    if callable(reason):
        return reason(track) or ""
    if isinstance(reason, dict):
        got = reason.get(label)
        if got:
            return got
        reason = reason.get(None, "")
    return reason or ("the SDK cannot write this raster back yet, so this PNG "
                      "is a picture of the texture rather than the texture")



def vehicle_sites(car):
    """The writable raster inside a parsed `.rcx`/`.rcf`, as a list.

    A car embeds and names exactly one skin, so this returns zero or one site
    -- and it is a *list* anyway, because every consumer takes a list and a
    third container should not be the one that discovers this returns
    something else.

    The offsets are the file's own, read by `codecs.rcx` from
    `RwRaster.cpPixels`/`.palette`. Only the PS2 layout is palettised; Xbox
    stores DXT and GameCube keeps the pixels outside the file, and both are
    excluded here by the depth check rather than by asking `ctx.platform`.
    """
    pixels = getattr(car, "texture_pixels", 0)
    palette = getattr(car, "texture_palette", 0)
    depth = getattr(car, "texture_depth", 0)
    if not (pixels and palette) or depth not in _texture.ENCODABLE_DEPTHS:
        return []
    scalars = {}
    if getattr(car, "texture_label", ""):
        scalars["label"] = car.texture_label
    return [RasterSite(car.texture_name or car.texture_label or "skin",
                       car.texture_width, car.texture_height, depth,
                       pixels, palette, scalars)]


def dictionary_sites(dictionary):
    """Every writable PS2 raster in a parsed `.dic`.

    A dictionary texture's pixels are inside its own TEXTURENATIVE payload
    rather than at an absolute pointer, so the site is composed from three
    things the codec already read: where the payload begins
    (`payload_offset`), how long the GS transfer packet is (`PS2_PACKET_BYTES`)
    and where the CLUT region starts (`image_region`, whose sum with the CLUT
    length equals the payload on 119 of 119 textures). None of those three is
    restated here — `codecs.rwtexture` owns all of them.
    """
    from ..codecs import rwtexture as rt
    out = []
    prefix = dictionary.prefix_size
    for desc in dictionary.descriptors():
        if desc is None or desc.platform != rt.PLATFORM_PS2:
            continue
        if desc.depth not in _texture.ENCODABLE_DEPTHS:
            continue
        if desc.payload_offset is None or desc.image_region is None:
            continue
        base = prefix + desc.payload_offset
        scalars = {"filtering": desc.filtering,
                   "addressing_u": desc.addressing_u,
                   "addressing_v": desc.addressing_v,
                   "format_code": desc.format_code,
                   "raster_version": desc.raster_version}
        if desc.mask:
            scalars["mask"] = desc.mask
        out.append(RasterSite(desc.name, desc.width, desc.height, desc.depth,
                              base + rt.PS2_PACKET_BYTES,
                              base + desc.image_region + rt.PS2_PACKET_BYTES,
                              scalars))
    return out
