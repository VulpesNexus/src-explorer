"""
srcsdk.model.appearance — what an asset is supposed to look like.

`Mesh` says what shape a thing is. Nothing said what it *looks* like: material
color lived on `codecs.rcx.RenderObject`, filtering and addressing on
`codecs.rwtexture.NativeTexture`, the pipeline on another field again, and
`Mesh.materials` was a list of **strings**. Forty-two appearance-bearing fields
sat inside codecs where no consumer above Layer 2 could reach them.

That is the wrong place for them. A migration does not move a `gifTag`; it moves
*a red painted surface with alpha testing and a wrapped 512x256 texture*, and
each platform works out its own way to say that.

The four kinds of property
--------------------------
Every field here is tagged, because the tag decides what a migration does with
it. `KINDS` is closed and `Property.kind` must be one of:

    SEMANTIC        the asset genuinely is this. Migrates unchanged.
                    e.g. base color, texture identity, whether alpha is used
    DERIVED         recomputable from something else. Never migrated; regenerated.
                    e.g. mip level count, palette contents, block-compressed bytes
    PLATFORM        a real property of one console's rendering. Migrates only
                    where the target has an equivalent, and says so when it does
                    not. e.g. PS2 GIF tag, Xbox DXT variant
    SERIALISATION   an artifact of how the file was written. Never migrates.
                    e.g. raster format word, chunk version, field padding

**A property whose kind is unknown is a property nobody can migrate.** So the
constructor requires one.

What this module is not
-----------------------
It is not a renderer and not a texture decoder. `TextureRef` carries a texture's
**identity and shape**, not its pixels: pixels are `preview.ImageTrack`'s job and
resolving a name to a file is `knowledge.resolve`'s. Appearance says *which*
texture and *how it is used*.

Stdlib-only.
"""
import collections

SEMANTIC = "semantic"
DERIVED = "derived"
PLATFORM = "platform"
SERIALISATION = "serialisation"

#: Ordered strongest-to-weakest for migration: a semantic property survives any
#: move, a serialization one survives none.
KINDS = (SEMANTIC, DERIVED, PLATFORM, SERIALISATION)


class Property(object):
    """One named fact about how something looks, and what it is made of."""

    __slots__ = ("name", "value", "kind", "note")

    def __init__(self, name, value, kind, note=""):
        if kind not in KINDS:
            raise ValueError("unknown property kind %r (want one of %s)"
                             % (kind, ", ".join(KINDS)))
        self.name = name
        self.value = value
        self.kind = kind
        self.note = note

    def __repr__(self):
        return "Property(%s=%r, %s)" % (self.name, self.value, self.kind)


#: How a texture's pixels are stored. Named at the semantic level so a migration
#: can say "this is palettised" without naming a console.
PALETTISED = "palettised"
BLOCK_COMPRESSED = "block-compressed"
DIRECT = "direct"
UNKNOWN_STORAGE = "unknown"


class TextureRef(object):
    """A texture's identity and shape — never its pixels.

    **Identity migrates; storage does not.** Measured across Burnout 2: the same
    car names the same texture on all three platforms (`cscoupe`, `stockcar`,
    `supacar`) while the raster is 512x256 at 8 bpp palettised on PS2, 512x256 at
    4 bpp palettised on GameCube and 512x512 at 32 bpp block-compressed on Xbox.
    So `name` is `SEMANTIC` and every storage field is `DERIVED` or `PLATFORM`.
    """

    __slots__ = ("name", "width", "height", "depth", "storage", "has_alpha",
                 "source", "note")

    def __init__(self, name, width=0, height=0, depth=0,
                 storage=UNKNOWN_STORAGE, has_alpha=None, source="", note=""):
        self.name = name
        self.width = width
        self.height = height
        self.depth = depth
        self.storage = storage
        self.has_alpha = has_alpha
        #: Where the pixels live — a dictionary name, or the asset itself.
        self.source = source
        self.note = note

    def properties(self):
        out = [Property("texture", self.name, SEMANTIC,
                        "the identity; the same on every platform")]
        if self.width and self.height:
            out.append(Property("size", "%dx%d" % (self.width, self.height),
                                PLATFORM,
                                "each console authored its own resolution"))
        if self.depth:
            out.append(Property("depth", "%d bpp" % self.depth, DERIVED,
                                "follows from the storage the target chooses"))
        if self.storage != UNKNOWN_STORAGE:
            out.append(Property("storage", self.storage, PLATFORM,
                                "palettised, block-compressed or direct"))
        if self.has_alpha is not None:
            out.append(Property("alpha", bool(self.has_alpha), SEMANTIC,
                                "whether the surface is meant to be see-through"))
        if self.source:
            out.append(Property("found in", self.source, SERIALISATION,
                                "which file happens to hold the pixels"))
        return out

    def __repr__(self):
        return "TextureRef(%s %dx%d %s)" % (self.name, self.width, self.height,
                                            self.storage)


class Surface(object):
    """One material: a color, optionally a texture, and how it is drawn.

    Named `Surface` rather than `Material` on purpose. "Material" means a
    specific RenderWare chunk, and half the point of this object is that it is
    *not* that — a PS2 render object, a `MATERIAL` chunk and a GameCube display
    list all describe one surface and none of them is the definition.
    """

    __slots__ = ("name", "colour", "texture", "pipeline", "extra")

    def __init__(self, name="", colour=None, texture=None, pipeline="",
                 extra=None):
        self.name = name
        #: `(r, g, b, a)` floats. **Measured identical across PS2 and Xbox on 20
        #: of 22 cars**, which is why it is `SEMANTIC`: it is authored content,
        #: not a rendering decision.
        self.colour = colour
        self.texture = texture              # TextureRef or None
        #: The render pipeline the asset asks for. Real, and platform-bound.
        self.pipeline = pipeline
        self.extra = list(extra or ())      # [Property]

    def properties(self):
        out = []
        if self.name:
            out.append(Property("surface", self.name, SEMANTIC, ""))
        if self.colour is not None:
            out.append(Property("colour", tuple(round(c, 3) for c in
                                                self.colour), SEMANTIC,
                                "authored; identical across platforms where "
                                "both were measured"))
        if self.texture is not None:
            out.extend(self.texture.properties())
        if self.pipeline:
            out.append(Property("pipeline", self.pipeline, PLATFORM,
                                "the console's render path for this surface"))
        out.extend(self.extra)
        return out

    def __repr__(self):
        return "Surface(%s%s)" % (self.name or "?",
                                  ", " + self.texture.name if self.texture
                                  else "")


class Appearance(object):
    """Everything that determines how one asset looks.

    Built by whoever knows — a codec, or a knowledge producer that resolved a
    texture — and consumed by exporters, viewers and migrations, none of which
    should reach into a codec to ask a follow-up question.
    """

    __slots__ = ("surfaces", "notes")

    def __init__(self, surfaces=(), notes=()):
        self.surfaces = list(surfaces)
        #: Sentences about what is *not* represented. An appearance that quietly
        #: omits what it could not read is worse than one that says so.
        self.notes = list(notes)

    def __len__(self):
        return len(self.surfaces)

    def textures(self):
        """Every distinct texture identity, in first-use order."""
        seen, out = set(), []
        for s in self.surfaces:
            t = s.texture
            if t is not None and t.name and t.name not in seen:
                seen.add(t.name)
                out.append(t)
        return out

    def by_kind(self):
        """`{kind: count}` over every property of every surface.

        The migration-readiness measure for appearance: a surface described
        entirely by `SEMANTIC` properties migrates unchanged, and one dominated
        by `PLATFORM` needs a decision at every step.
        """
        counts = collections.Counter()
        for s in self.surfaces:
            for p in s.properties():
                counts[p.kind] += 1
        return collections.OrderedDict((k, counts[k]) for k in KINDS
                                       if counts[k])

    def completeness(self):
        """`(semantic, total)` — how much of this appearance would survive a
        move to a platform the SDK has never seen.

        Deliberately not a percentage with a verdict attached. It is the
        numerator and denominator, so a reader can see how much is being
        claimed as well as how much survives.
        """
        counts = self.by_kind()
        total = sum(counts.values())
        return counts.get(SEMANTIC, 0), total

    def __repr__(self):
        sem, tot = self.completeness()
        return "Appearance(%d surface(s), %d/%d semantic)" % (
            len(self.surfaces), sem, tot)


#: Storage kind from a bit depth and a compression code, without naming a
#: console. Palettised at 4 and 8 bpp is what both PS2 and GameCube use for car
#: skins; a compression code means blocks whatever the platform calls them.
def storage_of(depth, compression=None, compression_read=True):
    """Storage kind from a depth and a compression code, naming no console.

    `compression_read=False` means the caller **did not look** for a compression
    code, which is not the same as looking and finding none. At 4 and 8 bpp the
    answer is palettised either way — no compressed format is that shallow. At
    16 bpp and above it is genuinely ambiguous: Xbox's car skin reports depth 32
    and is DXT, so returning `direct` there would state as fact something nobody
    checked.
    """
    if compression:
        return BLOCK_COMPRESSED
    if depth in (4, 8):
        return PALETTISED
    if not compression_read:
        return UNKNOWN_STORAGE
    if depth in (16, 24, 32):
        return DIRECT
    return UNKNOWN_STORAGE
