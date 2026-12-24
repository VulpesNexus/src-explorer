"""
srcsdk.model.texture — the authored image, and the PS2 encoder.

`model.appearance.TextureRef` is a texture's **identity and shape, never its
pixels**. This module is the other half: the pixels, in the terms a person
authored them in — an index array and a palette — rather than in the terms a
console consumes them in. `TextureRef` says *which* texture a surface uses;
`Image` is what you edit.

Why an index array and not RGBA
-------------------------------
Because that is what a PS2 texture *is*. Every shipped Burnout 2 PS2 raster is
palettised at 4 or 8 bpp (5,786 of 5,786), so RGBA is a projection of the
authored data and not the data. Carrying RGBA through an edit would force a
re-quantization on the way back — a palette search that changes pixels nobody
touched — and the SDK has no quantizer on purpose. An `Image` that came from
the game round-trips to the byte it came from; one authored from a true-color
source has to name its own palette, and `from_rgba` reports every color it
could not match instead of approximating it.

What "encoder" means here, precisely
------------------------------------
`to_ps2()` produces the two byte regions a PS2 raster stores — the page-swizzled
index plane and the CSM1-ordered CLUT. It is a **real encoder**: it can emit
pixels that were never in any file. The claim it can support is the strong one,
because the round trip is its own oracle and no reference encoder is needed:
decode a shipped raster, re-encode it, and the bytes must be identical.
Measured over the whole PS2 corpus — **5,786 of 5,786 rasters, pixels and CLUT
both, byte-exact** (119 in `.dic` dictionaries, 5,667 in 30 `.pss` worlds).

The algorithm is not this project's. It is RenderWare's own PS2 driver,
first-party source in the corpus at `RW310/rwsdk/driver/sky2/` — `skyconv.c`
for the CLUT exchange (`CONV8BITPALINDEX`) and `basky.c` for the page interleave
(`SkyRasterUnlock_8to32` is the encode direction, `SkyRasterLock_32to8` the
decode). The SDK measured both independently first; the source is a second
witness, and it is why the exchange is now stated rather than inferred.

The three scalars this module does *not* invent
-----------------------------------------------
An `Image` carries `scalars`, an opaque `{name: value}` of the RenderWare
properties no image format represents — `filtering`, `addressing_u/v`,
`raster_type`, `format_code`, `raster_version`, `mask`. They travel through PNG
`tEXt` and back, unread and unmodified. This module does not know what any of
them mean; the codec that produced the texture does, and inventing a meaning
here would put a second owner on a fact.

Stdlib-only. No I/O.
"""
from . import pixels as px

#: Depths this encoder produces. **4 and 8 only, and that is a measurement, not
#: a limitation to apologize for**: no shipped Burnout 2 PS2 raster is anything
#: else. 32 bpp direct color decodes (two Burnout 1 textures take that path)
#: and is refused for writing until a corpus file needs it — an encoder with no
#: input to validate it against is an untested encoder.
ENCODABLE_DEPTHS = (4, 8)

#: CLUT entries the engine indexes, by depth. The *transfer* is wider at 4 bpp
#: (24 entries, 96 bytes) and the excess is never addressable; `to_ps2` emits
#: only the addressable part and the caller carries the padding, because the
#: padding is a property of the packet and the packet is being carried verbatim.
CLUT_ENTRIES = {8: 256, 4: 16}

#: The scalar names an export writes into `tEXt`, and the prefix that marks
#: them as ours. A foreign key in a user's PNG is carried, never parsed.
TEXT_PREFIX = "srcsdk."


class Image(object):
    """A palettised image: indices, a palette, and a name.

    Equality is over the authored content — name, extent, depth, indices and
    palette — and deliberately **not** over `scalars`, so a comparison answers
    *"is this the same picture?"* rather than *"did the whole descriptor
    survive?"*. The second question is asked by the codec, against the file.
    """

    __slots__ = ("name", "width", "height", "depth", "indices", "palette",
                 "scalars", "source")

    def __init__(self, name, width, height, depth, indices, palette,
                 scalars=None, source=""):
        self.name = name
        self.width = int(width)
        self.height = int(height)
        self.depth = int(depth)
        #: One byte per pixel, row-major, top-down. One byte even at 4 bpp:
        #: the nibble packing is a storage concern and `pixels.swizzle4` owns
        #: it, so nothing above the encoder has to think in half-bytes.
        self.indices = bytes(indices)
        self.palette = [tuple(e) for e in palette]
        #: Opaque RenderWare residue, carried and never interpreted.
        self.scalars = dict(scalars or {})
        #: Where the pixels were read from. Provenance, not identity.
        self.source = source

    # ---- shape ----
    @property
    def pixel_count(self):
        return self.width * self.height

    @property
    def encodable(self):
        """`(bool, why)` — can `to_ps2()` write this image?

        A verdict rather than a bool, for the reason `assetexport` states: a
        caller that gets False cannot tell a 32 bpp raster from a palette that
        overflows its depth, and those need different actions from the user.
        """
        if self.depth not in ENCODABLE_DEPTHS:
            return False, ("%d bpp is not encoded: every shipped Burnout 2 PS2 "
                           "raster is palettised at 4 or 8, so nothing in the "
                           "corpus could validate a writer for this depth"
                           % self.depth)
        if self.width <= 0 or self.height <= 0:
            return False, "the image has no extent (%dx%d)" % (self.width,
                                                               self.height)
        if len(self.indices) < self.pixel_count:
            return False, ("%d indices for a %dx%d image, which needs %d"
                           % (len(self.indices), self.width, self.height,
                              self.pixel_count))
        limit = 1 << self.depth
        if len(self.palette) > CLUT_ENTRIES[self.depth]:
            return False, ("%d palette entries; %d bpp addresses %d"
                           % (len(self.palette), self.depth,
                              CLUT_ENTRIES[self.depth]))
        worst = max(self.indices[:self.pixel_count]) if self.indices else 0
        if worst >= limit:
            return False, ("an index reaches %d and %d bpp addresses 0..%d -- "
                           "the image has more colours than the depth holds"
                           % (worst, self.depth, limit - 1))
        return True, ""

    # ---- projections ----
    def rgba(self):
        """The image as RGBA bytes. A view, not the data."""
        return px.indexed_to_rgba(self.indices, self.palette,
                                  self.width, self.height)

    def to_ps2(self):
        """`(pixel bytes, clut bytes)` as a PS2 raster stores them.

        Raises `ValueError` naming the reason when `encodable` says no. It
        raises rather than returning None because a caller here is *writing a
        file*: a silent None becomes a zero-length region and a corrupt asset,
        and the failure has to arrive while there is still a user to tell.
        """
        ok, why = self.encodable
        if not ok:
            raise ValueError("cannot encode %s: %s" % (self.name or "image",
                                                       why))
        plane = px.ps2_plane(self.indices, self.width, self.height, self.depth)
        return plane, px.clut_bytes(self.palette, CLUT_ENTRIES[self.depth])

    def to_png(self):
        """The lossless carrier: an indexed PNG with the scalars in `tEXt`."""
        from . import export
        text = [(TEXT_PREFIX + k, v) for k, v in sorted(self.scalars.items())]
        if self.name:
            text.insert(0, (TEXT_PREFIX + "name", self.name))
        return export.indexed_png_bytes(self.width, self.height, self.indices,
                                        self.palette, text=text,
                                        bit_depth=self.depth)

    # ---- construction ----
    @classmethod
    def from_ps2(cls, blob, pixels_offset, palette_offset, width, height,
                 depth, name="", scalars=None, source=""):
        """Read a PS2 raster out of `blob`. The exact inverse of `to_ps2`.

        Offsets are the caller's, always — read from the file that holds them.
        Nothing here guesses where pixels are, which is the rule `model.pixels`
        already follows and the reason this module has no format knowledge.
        """
        if depth not in ENCODABLE_DEPTHS:
            raise ValueError("PS2 %d bpp is not read as an indexed image"
                             % depth)
        indices = px.ps2_indices(blob, pixels_offset, width, height, depth)
        palette = px.clut_rgba(blob, palette_offset, CLUT_ENTRIES[depth])
        return cls(name, width, height, depth, indices, palette,
                   scalars=scalars, source=source)

    @classmethod
    def from_png(cls, blob, name="", depth=None):
        """An indexed PNG back to an `Image`, scalars included.

        Refuses a true-color PNG by raising: the caller asked for the file's
        own index space and it does not have one. `from_rgba` is the path that
        takes a photograph, and it makes the palette search explicit because
        the palette search is the part that can change pixels.
        """
        from ..codecs import png as pngcodec
        doc = pngcodec.PngCodec().parse(blob)
        idx = doc.indices()
        if idx is None:
            raise ValueError(
                "this PNG is %s, not indexed. A PS2 texture is palettised, so "
                "an indexed PNG round-trips exactly and a true-colour one has "
                "to be matched against a palette first -- see from_rgba()"
                % doc.colour_name)
        text = doc.text
        scalars = dict((k[len(TEXT_PREFIX):], v) for k, v in text.items()
                       if k.startswith(TEXT_PREFIX) and k != TEXT_PREFIX + "name")
        return cls(name or text.get(TEXT_PREFIX + "name", ""),
                   doc.width, doc.height,
                   depth if depth is not None else doc.bit_depth,
                   idx, doc.rgba_palette(), scalars=scalars)

    @classmethod
    def from_rgba(cls, rgba, width, height, depth, palette, name="",
                  scalars=None):
        """A true-color image matched against a **given** palette.

        Returns `(image, unmatched)`. The count is the deliverable: a caller
        that ignores it has silently flattened every color the palette does
        not hold onto index 0, and the SDK will not make that decision on a
        user's behalf.
        """
        indices, unmatched = px.rgba_to_indexed(rgba, palette)
        return cls(name, width, height, depth, indices, palette,
                   scalars=scalars), unmatched

    # ---- identity ----
    def __eq__(self, other):
        return (isinstance(other, Image)
                and self.name == other.name
                and self.width == other.width
                and self.height == other.height
                and self.depth == other.depth
                and self.indices == other.indices
                and self.palette == other.palette)

    def __ne__(self, other):
        return not self.__eq__(other)

    def __repr__(self):
        return "Image(%s %dx%d %d bpp, %d colours)" % (
            self.name or "unnamed", self.width, self.height, self.depth,
            len(self.palette))
