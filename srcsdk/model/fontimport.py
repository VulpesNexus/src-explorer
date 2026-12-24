"""
srcsdk.model.fontimport — a `model.fontpair.Font` written back into a game.

The return path of `model.fontexchange`. Written 2026-11-15, layout by layout:
Burnout 2 on PlayStation 2, described here; Burnout 1's `.fnt` (`b1_write`);
Criterion's fonts (`crit_write`); Dominator's named faces (`dom_write`); and
EA's FntM (`fntm_write`). Each of the others says its own rules. Burnout 2's table goes back into the executable at the
place it was read from, and the atlas back into the front end's dictionary
through `model.textureedit`, so both writes are substitutions of the same
size: nothing moves, and nothing else in either file is touched.

**The exact character set only.** The table is 224 rows, one per text byte
0x20 to 0xFF, indexed by `byte - 32` in the drawing code. A row cannot be
added, a character cannot be given another byte, and the raster cannot
change size; each of those is refused with the reason. What can be edited:
every glyph's pixels and box, both kerns, the advance, the line height and
the baseline, and whether a byte draws at all. To give a character the game
never drew a glyph, draw it in the row of the byte the text uses for it.

**Identity.** A pair nobody edited writes zero bytes to either file:

* A row whose pixel metrics still equal what its own stored fractions give
  is packed from those fractions, never recomputed, field by field.
* A pixel that still shows what the file's picture shows keeps the file's
  palette index. The retail atlas repeats a palette color, so matching by
  color alone moves 29,584 bytes of an unedited picture (measured on the
  seven builds from 2002-08-31 on).

**What the atlas write cannot do yet.** The palette is kept, so a painted
pixel takes the nearest of the palette's entries (16 on every held build)
and the count of pixels that were not exact is reported. Alpha in a PS2
palette stops near half scale, so full ink in an editor lands on the
strongest entry. Two tables can share one atlas (the retail executables
hold two on `impact2`): the pixels are written from the pair being
imported, so edit one pair's PNG, or keep both the same.

**Growing a font (2026-11-15).** The one-file layouts now take a pair whose
glyph set differs from the file's: a glyph added (a new box drawn by the
modder in free atlas space, with a new character code), removed, or given
another code. Each such file is laid out again around what the game's own
lookup needs, decoded from the prototypes' code and checked against every
held file (`_crit_rebuild`, `_dom_rebuild`, `_fntm_rebuild` say what and
how). The atlas keeps its size and pixels: it moves forward, by whole
multiples of the alignment it had, only when the tables outgrow the space
before it. A rebuilt file is read back through the SDK's reader and the
game's decoded lookup before it is returned; that proves the reader and the
writer agree and nothing about the console, and the notes say so.

Burnout 1 and Burnout 2 keep a fixed slot per text byte, so "adding" there
means giving a box to a byte that drew nothing, which both writers do.
Fonts compiled into an executable cannot grow in place, and the refusal
says so.

Stdlib-only apart from the SDK. No file I/O: a caller reads and writes.
"""
import struct

from ..codecs import base as codec_base
from . import b2font, texture, textureedit
from .fontexchange import UNDEFINED_1252

ATLAS_LABELS = ("impact", "impact2")
#: Two pixel values are the same edit-wise when they differ by less than this.
_EPS = 1e-6


class FontRefused(ValueError):
    """The font cannot be written into this layout; the message says why."""


def _same(a, b):
    return abs(a - b) < _EPS


def _b2_code(byte):
    if byte in UNDEFINED_1252:
        return None
    return ord(bytes([byte]).decode("cp1252"))


def b2_table(font):
    """`(4,496 table bytes, notes)` for a font of layout `b2font`.

    The byte order is the font's own (`native["endian"]`), so a GameCube
    table comes back big-endian.
    """
    if font.layout != "b2font":
        raise FontRefused("this font's layout is %r, not Burnout 2's"
                          % (font.layout or "unknown"))
    native = font.native
    try:
        endian = native["endian"]
        raster = tuple(native["raster"])
        height, baseline, x_height = (native["height"], native["baseline"],
                                      native["x_height"])
    except (KeyError, TypeError):
        raise FontRefused("the sidecar's table header is missing, so the "
                          "table cannot be rebuilt (was the .srcfont.json "
                          "kept beside the .fnt?)")
    if endian not in ("<", ">"):
        raise FontRefused("the sidecar's byte order is %r" % (endian,))
    page = font.pages[0]
    if len(font.pages) != 1 or (page.width, page.height) != raster:
        raise FontRefused(
            "the table addresses one %d x %d raster and the pair has %d "
            "page(s), the first %d x %d; the raster's size is fixed in the "
            "dictionary" % (raster + (len(font.pages), page.width,
                                      page.height)))
    W, H = raster
    notes = []
    glyphs = sorted(font.glyphs, key=lambda g: g.index)
    if [g.index for g in glyphs] != list(range(b2font.CHARS)):
        raise FontRefused(
            "the table is %d rows, one per text byte 0x20 to 0xFF, and the "
            "pair has %d glyph(s); a glyph cannot be added or removed here. "
            "To stop a byte drawing, give its glyph no width. The table is "
            "compiled into the executable, so it cannot grow in place; to "
            "give a character a glyph, give a box to the row of a byte that "
            "draws nothing and draw it there"
            % (b2font.CHARS, len(glyphs)))
    if font.kernings:
        notes.append("%d kerning pair(s) ignored: the table has a left and a "
                     "right kern per glyph and no pairs" % len(font.kernings))
    old_line = height * H
    if not _same(font.line_height, old_line):
        if not font.line_height > 0:
            raise FontRefused("the line height must be above zero")
        height = font.line_height / H
    line = height * H
    if not _same(font.base, native["baseline"] * old_line):
        baseline = font.base / line
    out = [struct.pack(endian + "HHfff", W, H, height, baseline, x_height)]
    tall = offset = 0
    for g in glyphs:
        byte = b2font.FIRST_BYTE + g.index
        n = g.native
        if n.get("byte") != byte:
            raise FontRefused("glyph %d's row is not byte 0x%02X's; the "
                              "sidecar does not match the table" % (g.index,
                                                                    byte))
        if g.code != _b2_code(byte):
            raise FontRefused(
                "glyph %d was given character %s, and its row draws text "
                "byte 0x%02X whatever it is called: the game finds a glyph "
                "by its byte. Draw the new character in the row of the byte "
                "the text uses" % (g.index, "none" if g.code is None
                                   else "U+%04X" % g.code, byte))
        u, v, width = n["u"], n["v"], n["width"]
        left, right = n["kern_left"], n["kern_right"]
        was_drawn = u != 0.0
        drawn = g.width > 0 and g.height > 0
        if drawn:
            if g.x <= 0:
                raise FontRefused(
                    "glyph %d (byte 0x%02X) sits at the atlas's left edge, "
                    "and the game takes a box at 0 for 'not drawn'; move it "
                    "at least one pixel right" % (g.index, byte))
            if not (was_drawn and _same(g.x, u * W)):
                u = g.x / W
            if not (was_drawn and _same(g.y, v * H)):
                v = g.y / H
            if not (was_drawn and _same(g.width, width * W)):
                width_changed = True
                width = g.width / W
            else:
                width_changed = False
            if abs(g.height - line) >= 1.0:
                tall += 1
        else:
            width_changed = False
            if was_drawn:
                u = 0.0               # the game's own "not drawn"
        if abs(g.yoffset) >= 0.5:
            offset += 1
        left_changed = not _same(g.xoffset, left * W)
        if left_changed:
            left = g.xoffset / W
        old_advance = (n["kern_left"] + n["width"] + n["kern_right"]) * W
        if drawn:
            if (left_changed or width_changed
                    or not _same(g.xadvance, old_advance)):
                right = g.xadvance / W - left - width
        elif not _same(g.xadvance, old_advance) or left_changed:
            # An undrawn byte still advances by its width and kerns.
            width = g.xadvance / W - left - right
            if width < 0:
                right, width = right + width, 0.0
        out.append(struct.pack(endian + "5f", u, v, width, left, right))
    if tall:
        notes.append("%d glyph box(es) are not the line's height; every "
                     "glyph is drawn %g pixels tall, so the box height was "
                     "not used" % (tall, line))
    if offset:
        notes.append("%d glyph(s) have a vertical offset; the table has "
                     "none, so it was not used" % offset)
    data = b"".join(out)
    try:
        b2font.read(data, 0, endian)
    except ValueError as exc:
        raise FontRefused("the edited table is not one the game's layout "
                          "holds: %s" % exc)
    return data, notes


def b2_write_table(exe, font):
    """`(new executable bytes, bytes changed, notes)`."""
    data, notes = b2_table(font)
    at, endian = font.native.get("offset"), font.native["endian"]
    try:
        b2font.read(exe, at, endian)
    except (ValueError, TypeError, struct.error) as exc:
        raise FontRefused(
            "no font table is where this font's was read from, so this is "
            "not the executable it was exported from (%s)" % exc)
    before = bytes(exe[at:at + b2font.DATA_SIZE])
    changed = sum(1 for a, b in zip(before, data) if a != b)
    if not changed:
        return bytes(exe), 0, notes
    return bytes(exe[:at]) + data + bytes(exe[at + len(data):]), changed, notes


def _distance(a, b):
    """Between two RGBA colors, with color weighted by how much shows."""
    aa, ba = a[3], b[3]
    d = 3 * (aa - ba) ** 2
    for i in range(3):
        d += ((a[i] * aa - b[i] * ba) / 255.0) ** 2
    return d


def requantize(old, rgba):
    """`(indices, inexact pixels, worst distance)` of a painted picture
    against `old`'s palette, where an unpainted pixel keeps its index."""
    was = old.rgba()
    if len(rgba) != len(was):
        raise FontRefused("the atlas picture is not %d x %d"
                          % (old.width, old.height))
    palette = [tuple(c) for c in old.palette]
    exact = {}
    for i, color in enumerate(palette):
        exact.setdefault(color, i)
    nearest = {}
    out = bytearray(old.indices)
    inexact, worst = 0, 0.0
    for i in range(old.width * old.height):
        at = i * 4
        color = bytes(rgba[at:at + 4])
        if color == was[at:at + 4]:
            continue
        key = tuple(color)
        if key in exact:
            out[i] = exact[key]
            continue
        if key not in nearest:
            best = min(range(len(palette)),
                       key=lambda k: _distance(key, palette[k]))
            nearest[key] = (best, _distance(key, palette[best]))
        out[i], d = nearest[key]
        inexact += 1
        worst = max(worst, d)
    return bytes(out), inexact, worst


def b2_atlas_site(dictionary):
    """The writable `impact` or `impact2` raster of a parsed dictionary."""
    for site in textureedit.dictionary_sites(dictionary):
        if site.name.lower() in ATLAS_LABELS:
            return site
    raise FontRefused(
        "no writable impact or impact2 texture is in this dictionary; the "
        "atlas is written on PlayStation 2 only so far (capability gap)")


def b2_write_atlas(dic, path, font):
    """`(new dictionary bytes, textureedit.Plan, notes)`."""
    codec = codec_base.identify(path, dic)
    if codec is None:
        raise FontRefused("no reader recognizes the atlas file")
    obj = codec.parse(dic, codec_base.Context(source=path))
    site = b2_atlas_site(obj)
    page = font.pages[0]
    if (page.width, page.height) != (site.width, site.height):
        raise FontRefused("the atlas in the dictionary is %d x %d and the "
                          "pair's picture is %d x %d; a raster's size is "
                          "fixed" % (site.width, site.height, page.width,
                                     page.height))
    old = textureedit.image_at(dic, site)
    indices, inexact, worst = requantize(old, page.rgba)
    notes = []
    if inexact:
        notes.append("%d painted pixel(s) took the nearest of the atlas's "
                     "%d palette entries; the palette is kept"
                     % (inexact, len(old.palette)))
    image = texture.Image(site.name, site.width, site.height, site.depth,
                          indices, old.palette, scalars=dict(site.scalars))
    plan = textureedit.plan_sites(dic, [site], {site.name: image}, path)
    if plan.refusals:
        raise FontRefused("the atlas was not written: %s"
                          % plan.refusals[0].why)
    return plan.apply(dic), plan, notes


# ---- Burnout 1 `.fnt` -------------------------------------------------------
def _b1_reference(blob, face):
    """The file as it stands: `(parsed font, atlas track, neutral font)`."""
    from ..codecs import bitmapfont
    from . import fontexchange
    try:
        native = bitmapfont.parse_b1(blob)
    except bitmapfont.REFUSED as exc:
        raise FontRefused("the target is not a Burnout 1 font: %s" % exc)
    tracks = [t for t in bitmapfont._b1_tracks(native)
              if getattr(t, "viewable", False)]
    if len(tracks) != 1:
        raise FontRefused("the target's atlas did not decode as one "
                          "texture, so there is nothing to compare with")
    return native, tracks[0], fontexchange.from_b1(native, tracks[0], face)


def _b1_pixels_at(blob, native, track):
    """Where the PS2 atlas's indices sit in the file, or a refusal."""
    from ..codecs import rwtexture
    t = track.obj
    start, _size = native.atlas
    size = track.width * track.height
    if (t is None or t.platform != rwtexture.PLATFORM_PS2
            or t.payload_offset is None or len(t.payload) != size + 1024):
        raise FontRefused(
            "this font's pixels cannot be written yet: only the PlayStation "
            "2 atlas (indices in row order, then the palette) is encoded "
            "(capability gap), so nothing was written. Its table can still "
            "be written: import the pair again with the PNG as exported.")
    at = start + t.payload_offset
    if bytes(blob[at:at + len(t.payload)]) != bytes(t.payload):
        raise FontRefused("the atlas is not where its record says")
    return at, t.payload


def b1_write(blob, font):
    """`(new file bytes, bytes changed, notes)` for a Burnout 1 `.fnt`.

    Same size, in place. The file is read again and the font is compared
    with it glyph by glyph, so a record nobody edited keeps its bytes and a
    pair from another file is seen as a set of edits, not trusted.

    A record is a texture index, the box's two corners as fractions, and
    `width`, `left`, `right` in units of the text size. `width` is the box's
    own aspect, `(u1 - u0) / (v1 - v0)` (*observed* on 19 of 19 held files,
    every drawn record, 2026-11-15), so a resized box gets it recomputed.
    """
    import struct as _struct
    from ..codecs import bitmapfont as bf
    if font.layout != "b1font":
        raise FontRefused("this font's layout is %r, not Burnout 1's"
                          % (font.layout or "unknown"))
    native, track, ref = _b1_reference(blob, font.face)
    page = font.pages[0]
    W, H = track.width, track.height
    if len(font.pages) != 1 or (page.width, page.height) != (W, H):
        raise FontRefused("the file's atlas is %d x %d and the pair's "
                          "picture is %d x %d; a raster's size is fixed"
                          % (W, H, page.width, page.height))
    glyphs = sorted(font.glyphs, key=lambda g: g.index)
    if [g.index for g in glyphs] != list(range(bf.B1_RECORDS)):
        raise FontRefused(
            "the file is %d records, one per text byte 0x20 to 0xFF, and "
            "the pair has %d glyph(s); a glyph cannot be added or removed "
            "here. To give a character a glyph, give a box to the record of "
            "a byte that draws nothing and draw it there"
            % (bf.B1_RECORDS, len(glyphs)))
    notes = []
    if font.kernings:
        notes.append("%d kerning pair(s) ignored: the file has none"
                     % len(font.kernings))
    if not (_same(font.line_height, ref.line_height)
            and _same(font.base, ref.base)):
        notes.append("the line height and baseline were not used: the file "
                     "stores neither (the game sizes text itself)")
    cell = ref.line_height
    out = bytearray(blob)
    offsets = 0
    for g, old in zip(glyphs, ref.glyphs):
        if g.code != old.code:
            raise FontRefused(
                "glyph %d was given another character, and its record draws "
                "text byte 0x%02X whatever it is called: the game finds a "
                "glyph by its byte" % (g.index, bf.B1_FIRST_BYTE + g.index))
        if abs(g.yoffset) >= 0.5:
            offsets += 1
        if all(_same(getattr(g, k), getattr(old, k))
               for k in ("x", "y", "width", "height", "xoffset", "xadvance")):
            continue
        at = bf.B1_TABLE_AT + g.index * bf.B1_RECORD
        tex, u0, v0, u1, v1, width, left, right = _struct.unpack_from(
            "<i7f", blob, at)
        drawn = g.width > 0 and g.height > 0
        if drawn:
            box_moved = not all(_same(getattr(g, k), getattr(old, k))
                                for k in ("x", "y", "width", "height"))
            if box_moved or tex < 0:
                u0, v0 = g.x / W, g.y / H
                u1, v1 = (g.x + g.width) / W, (g.y + g.height) / H
                width = (u1 - u0) / (v1 - v0)
            tex, scale = 0, g.height
        else:
            tex, scale = -1, cell
        scale *= W / float(H)      # a spacing unit across (`from_b1`)
        left = g.xoffset / scale
        right = g.xadvance / scale - left - width
        if not all(-8.0 <= v <= 8.0 for v in (width, left, right)):
            raise FontRefused("glyph %d's spacing is out of range (more "
                              "than eight text sizes)" % g.index)
        _struct.pack_into("<i7f", out, at, tex, u0, v0, u1, v1, width, left,
                          right)
    if offsets:
        notes.append("%d glyph(s) have a vertical offset; the file has "
                     "none, so it was not used" % offsets)
    if page.rgba != ref.pages[0].rgba:
        at, payload = _b1_pixels_at(blob, native, track)
        from . import pixels as px
        old_image = texture.Image("atlas", W, H, 8, payload[:W * H],
                                  px.clut_rgba(payload, W * H, 256))
        indices, inexact, _worst = requantize(old_image, page.rgba)
        if inexact:
            notes.append("%d painted pixel(s) took the nearest of the "
                         "atlas's 256 palette entries; the palette is kept"
                         % inexact)
        out[at:at + W * H] = indices
    try:
        bf.parse_b1(bytes(out))
    except bf.REFUSED as exc:
        raise FontRefused("the edited file no longer reads as a font: %s"
                          % exc)
    changed = sum(1 for a, b in zip(blob, out) if a != b)
    return bytes(out), changed, notes


# ---- Criterion's font (`4.1v`, `v1.4`) --------------------------------------
def _crit_reference(blob, path):
    from ..codecs import bitmapfont
    from . import fontexchange
    try:
        native = bitmapfont.parse_crit(blob)
    except bitmapfont.REFUSED as exc:
        raise FontRefused("the target is not a Criterion font: %s" % exc)
    if native.records_at != bitmapfont.RECORDS_AT:
        # Added 2026-11-15 with Legends PSP's `4rev` layout, whose records
        # start at 0x228: the writers below lay records out from 0x220.
        raise FontRefused("this Criterion layout (records from 0x%x) is "
                          "read but not written (capability gap)"
                          % native.records_at)
    codec = codec_base.identify(path, blob)
    tracks = [t for t in codec.previews(native).get("image", [])
              if getattr(t, "viewable", False)] if codec else []
    if not tracks:
        raise FontRefused("the target's atlas did not decode, so there is "
                          "nothing to compare with")
    return native, tracks[0], fontexchange.from_reader(native, tracks[0])


def _crit_pixels(blob, native, old_rgba, new_rgba):
    """`(offset, bytes, inexact, palette entries)` putting `new_rgba` into a
    PS2 4- or 8-bit atlas record or, since 2026-12-11, an Xbox 360 8_8_8_8
    one (`_x360_pixels`), or a refusal naming the platform, depth or format.

    Until 2026-12-11 the refusal began "only a PlayStation 2 atlas of 4 or
    8 bits is encoded" and every Xbox 360 atlas was "an Xbox 360 texture";
    the PS2 path below is unchanged."""
    from ..codecs import bitmapfont, txd
    from . import pixels as px
    start, size = native.atlas
    # Reworded 2026-12-11 ("are not written yet" read as a state of the
    # file, and the sentence did not say that nothing was written); the
    # parts tests parse are kept: "capability gap", "this one is %s)",
    # "Its records can still be written".
    gap = ("this font's pixels cannot be written yet: only a PlayStation 2 "
           "atlas of 4 or 8 bits or an Xbox 360 atlas of 32-bit color "
           "(8_8_8_8) is encoded (capability gap; this one is %s), so "
           "nothing was written. Its records can still be written: import "
           "the pair again with the PNG as exported.")
    if native.endian == ">":
        return _x360_pixels(blob, start, size, old_rgba, new_rgba, gap)
    import struct as _struct
    if _struct.unpack_from("<I", blob, start)[0] != 0:
        raise FontRefused(gap % "an Xbox texture")
    r = txd.ps2_raster(blob, start)
    if r.depth not in (4, 8):
        raise FontRefused(gap % ("%d bits" % r.depth))
    need = r.width * r.height * r.depth // 8
    at = start + r.pixels
    if r.depth == 4 and (r.entries or 16) <= 16:
        raise FontRefused(gap % "a 4-bit record that declares its own "
                          "palette size, a shape no held font has")
    indices, palette = bitmapfont.ps2_font_indexed(blob, start, r)
    old = texture.Image("atlas", r.width, r.height, r.depth, indices, palette)
    if old.rgba() != old_rgba:
        raise FontRefused("the atlas does not decode the way it is "
                          "written, so writing it is not safe")
    new_indices, inexact, _worst = requantize(old, new_rgba)
    packed = (px.swizzle8 if r.depth == 8 else px.swizzle4)(
        new_indices, r.width, r.height)
    if len(packed) != need:
        raise FontRefused("the encoded atlas is not the record's size")
    out = bytearray(blob)
    out[at:at + need] = packed
    rgba, _w, _h, _label = bitmapfont.native_rgba(bytes(out), start, size)
    image = texture.Image("atlas", r.width, r.height, r.depth, new_indices,
                          palette)
    if rgba != image.rgba():
        raise FontRefused("the written atlas does not read back as painted "
                          "(a mip chain or a layout this writer does not "
                          "know)")
    return at, packed, inexact, len(palette)


def _x360_pixels(blob, start, size, old_rgba, new_rgba, gap):
    """`_crit_pixels` for an Xbox 360 atlas record (added 2026-12-11).

    Format 0x06 (8_8_8_8) only, through `model.x360atlaswrite`, the inverse
    of the reader `gen23raster.x360_rgba`: in place and the same size, tiled
    or linear and byte-swapped as the record's fetch constant states, the
    tile padding's bytes kept. Every color is held exactly, so no pixel is
    approximated and no note is needed. Observed over the 20 distinct held
    Xbox 360 Criterion fonts: 9 are 8_8_8_8 (Big, BigDistressed, Small), 11
    DXT2/3, refused here; on all 20 the record is tiled and ends where level
    0 ends, so it holds no mip chain, and a record that does not end there
    is refused rather than left with levels that no longer match. A round
    trip shows the reader and the writer agree, nothing about the console.
    """
    from ..codecs import bitmapfont
    from . import gen23raster as gr
    from . import x360atlaswrite
    try:
        r = gr.x360_raster(blob, start)
        f = gr._x360_fields(blob, start)
    except (gr.RasterRefused, struct.error) as exc:
        raise FontRefused("the atlas is not an Xbox 360 texture record this "
                          "SDK reads (%s)" % exc)
    if f["format"] != 0x06:
        spec = gr.X360_FORMATS.get(f["format"])
        if spec is None:
            what = "an Xbox 360 texture of format 0x%02x" % f["format"]
        elif spec[2]:
            what = "an Xbox 360 texture compressed as %s" % spec[0]
        else:
            what = "an Xbox 360 texture in format %s" % spec[0]
        raise FontRefused(gap % what)
    level0 = gr.x360_padded_size(0x06, r.width, r.height, f["pitch"],
                                 f["tiled"])
    after = start + size - (r.data_at + level0)
    if after:
        raise FontRefused(
            "this font's pixels cannot be written yet: its Xbox 360 atlas "
            "record holds %d bytes past its first level (a mip chain, or a "
            "layout this writer does not know), so writing the first level "
            "alone is not known to be safe (capability gap), and nothing "
            "was written. Its records can still be written: import the "
            "pair again with the PNG as exported." % after)
    rgba, _w, _h, _label = bitmapfont.native_rgba(blob, start, size, True)
    if rgba != old_rgba:
        raise FontRefused("the atlas does not decode the way it is "
                          "written, so writing it is not safe")
    try:
        at, packed = x360atlaswrite.encode_8888(blob, start, new_rgba)
    except (gr.RasterRefused, ValueError) as exc:
        raise FontRefused("the atlas was not written: %s" % exc)
    out = bytearray(blob)
    out[at:at + len(packed)] = packed
    if bitmapfont.native_rgba(bytes(out), start, size, True)[0] != new_rgba:
        raise FontRefused("the written atlas does not read back as painted "
                          "(a layout this writer does not know)")
    return at, packed, 0, 0


def _crit_edit(rec, g, old, W, H, e, index):
    """Write a kept glyph's edits into its record `rec` (a bytearray): the
    box, bearing, vertical offset and advance, as the fractions the record
    holds, each only where it changed."""
    if not all(_same(getattr(g, k), getattr(old, k))
               for k in ("x", "y", "width", "height")):
        if old.height == 0 or g.height <= 0 or g.width <= 0:
            raise FontRefused(
                "glyph %d: a record that draws nothing cannot be given a box "
                "here, nor a drawn one lose it; to blank a glyph, erase its "
                "pixels, and to draw a new one, add it as a new glyph"
                % index)
        struct.pack_into(e + "4f", rec, 0, g.x / W, g.y / H, g.width / W,
                         g.height / H)
    for k, slot, scale in (("xoffset", 16, W), ("yoffset", 20, H),
                           ("xadvance", 24, W)):
        if not _same(getattr(g, k), getattr(old, k)):
            struct.pack_into(e + "f", rec, slot, getattr(g, k) / scale)


def crit_write(blob, path, font):
    """`(new file bytes, bytes changed, notes)` for a Criterion font.

    The file is read again and the font compared with it glyph by glyph (as
    `b1_write` does). A changed glyph gets its box, bearing, vertical offset
    and advance rewritten as the fractions the record holds. With the same
    glyphs and codes that is all, in place, and the file keeps its size.
    Since 2026-11-15 a glyph can also be added, removed, or given another
    character: the records are laid out again (`_crit_rebuild`). The
    sentence this replaced, kept: "Adding a glyph means regrouping the
    records under the 128-bucket table and moving the atlas, and nine of the
    43 held files keep bytes between the records and the atlas whose meaning
    is unmeasured, so that is refused for now (capability gap)." Those bytes
    are measured now: they are `mpLastChar`'s record (`_crit_rebuild`).
    """
    if font.layout != "critfont":
        raise FontRefused("this font's layout is %r, not Criterion's"
                          % (font.layout or "unknown"))
    if font.native.get("executable_offset") is not None:
        raise FontRefused(
            "this font is compiled into an executable (at 0x%x), not a font "
            "file of its own. Writing it back is not done yet (capability "
            "gap), and it could never grow in place: its records are "
            "followed by the executable's own code and data"
            % font.native["executable_offset"])
    native, track, ref = _crit_reference(blob, path)
    W, H = track.width, track.height
    page = font.pages[0]
    if len(font.pages) != 1 or (page.width, page.height) != (W, H):
        raise FontRefused("the file's atlas is %d x %d and the pair's "
                          "picture is %d x %d; a raster's size is fixed"
                          % (W, H, page.width, page.height))
    mine = {g.index: g for g in font.glyphs}
    theirs = {g.index: g for g in ref.glyphs}
    notes = []
    if not (_same(font.line_height, ref.line_height)
            and _same(font.base, ref.base)):
        notes.append("the line height and baseline were not written: the "
                     "header's metrics are kept")
    if font.kernings:
        notes.append("%d kerning pair(s) ignored: the file has none"
                     % len(font.kernings))
    e = native.endian
    records = {g.index: bytearray(blob[g.offset:g.offset + g.size])
               for g in native.glyphs}
    for index in set(mine) & set(theirs):
        _crit_edit(records[index], mine[index], theirs[index], W, H, e,
                   index)
    grown = set(mine) != set(theirs) or any(
        mine[i].code != theirs[i].code for i in set(mine) & set(theirs))
    if grown:
        out = bytearray(_crit_rebuild(blob, native, records, mine, theirs,
                                      W, H, notes))
    else:
        out = bytearray(blob)
        for g in native.glyphs:
            out[g.offset:g.offset + g.size] = records[g.index]
    from ..codecs import bitmapfont
    if page.rgba != ref.pages[0].rgba:
        where = bitmapfont.parse_crit(bytes(out)) if grown else native
        at, packed, inexact, entries = _crit_pixels(
            bytes(out), where, ref.pages[0].rgba, page.rgba)
        out[at:at + len(packed)] = packed
        if inexact:
            notes.append("%d painted pixel(s) took the nearest of the "
                         "atlas's %d palette entries; the palette is kept"
                         % (inexact, entries))
    try:
        again = bitmapfont.parse_crit(bytes(out))
    except bitmapfont.REFUSED as exc:
        raise FontRefused("the edited file no longer reads as a font: %s"
                          % exc)
    if again.problems and not native.problems:
        raise FontRefused("the edited file: %s" % again.problems[0])
    if grown:
        lost = crit_unfound(bytes(out))
        if lost:
            raise FontRefused(
                "the rebuilt file's lookup, walked as the game walks it, "
                "does not find %s; nothing was written"
                % ", ".join("U+%04X" % c for c in lost[:8]))
    if len(out) == len(blob):
        changed = sum(1 for a, b in zip(blob, out) if a != b)
    else:
        changed = len(out)
    return bytes(out), changed, notes


# ---- Growing Criterion's font (2026-11-15) ----------------------------------
#: The one word of a PS2 atlas record that tracks its file position.
PS2_TOOL_WORD = 0x104


def _n(count, one, many):
    """A count with its noun in the right number."""
    return "%d %s" % (count, one if count == 1 else many)


def _rebuilt(added, removed, recoded):
    parts = [_n(n, one, many) for n, one, many in (
        (added, "glyph added", "glyphs added"),
        (removed, "glyph removed", "glyphs removed"),
        (recoded, "glyph given another character",
         "glyphs given another character")) if n]
    return ("rebuilt: %s. The file reads back through this SDK's reader and "
            "the game's lookup as decoded, which shows that the reader and "
            "the writer agree and nothing more: no game has loaded it (a "
            "round trip is not runtime validity)"
            % (", ".join(parts) or "the tables were laid out again"))


def _align_after(old, end, step=None, cap=0x1000):
    """Where a block that sat at `old` goes once what precedes it ends at
    `end`: where it was if that still fits, else forward by whole multiples
    of `step` (by default the alignment `old` has, its lowest set bit, at
    most `cap`), so it keeps every alignment it had."""
    if end <= old:
        return old
    if step is None:
        step = min(old & -old, cap) if old else cap
    return old + -(-(end - old) // step) * step


def _move_ps2_record(record, old, new):
    """A PS2 atlas record's bytes, moved from file offset `old` to `new`.

    Every pointer `CGtTexture::FixUp` relocates is the record's own offset
    (decoded 2026-11-15 from Revenge 2005-07-14 and Dominator 2007-01-31:
    the texels at +4, the palette at +8, the packet list at +0x24 and a
    word in each of its entries), so moving the record breaks none of them.
    One word is not relocated and does track the file position: +0x104,
    a 64 KB-aligned constant plus the record's file offset plus 0x240 on
    19 of 19 held PS2 font atlases (observed; the constant is 0x91, 0xBA or
    0xC2 times 64 KB, so it reads as the font tool's own buffer address,
    inferred). It moves with the record so that relation still holds;
    whether the game reads it is unmeasured.
    """
    word = struct.unpack_from("<I", record, PS2_TOOL_WORD)[0]
    if (word - old - 0x240) & 0xFFFF:
        raise FontRefused(
            "the atlas record's word at +0x104 is not its file offset plus "
            "0x240 over a 64 KB-aligned constant, as it is on every held PS2 "
            "font, so moving the atlas is not known to be safe (capability "
            "gap)")
    out = bytearray(record)
    struct.pack_into("<I", out, PS2_TOOL_WORD,
                     (word + new - old) & 0xFFFFFFFF)
    return bytes(out)


def _check_code(g, what="this layout's"):
    if g.code is None or not 0 < g.code <= 0xFFFF:
        raise FontRefused(
            "glyph %d's character (%s) does not fit %s 16-bit codes, U+0001 "
            "to U+FFFF" % (g.index, "none" if g.code is None
                           else "U+%04X" % g.code, what))


def crit_walk(blob, endian, stride, table_at, last, code):
    """The record offset `CGt2dFont::GetCharacter` returns for `code`, or
    None where the game's walk would run past its last record.

    Decoded 2026-11-15 from the Revenge 2005-07-14 prototype, where the
    lookup is inlined in `CGt2dFont::GetStringWidth` (`CGt2dFont` and
    `CGt2dFontChar` are named by its `.mdebug`): start at bucket
    `code & 127`, compare `mCharacter` (+28), step one record forward until
    it matches or the pointer reaches `mpLastChar` (the header word the
    reader calls the default glyph), which is what an unknown character
    draws. The walk does not stop where the bucket ends.
    """
    p = struct.unpack_from(endian + "I", blob, table_at + 4 * (code & 127))[0]
    while True:
        if p + 30 > len(blob):
            return None
        if struct.unpack_from(endian + "H", blob, p + 28)[0] == code:
            return p
        if p == last:
            return last
        if p > last:
            return None
        p += stride


def crit_unfound(blob):
    """The codes of a Criterion font file that the game's walk (`crit_walk`)
    does not lead to their own record; empty when every one is found."""
    from ..codecs import bitmapfont
    f = bitmapfont.parse_crit(blob)
    stride = f.glyphs[0].size
    lost, seen = [], set()
    for g in f.glyphs:
        if not g.code or g.code in seen:
            continue
        seen.add(g.code)
        if crit_walk(f.blob, f.endian, stride, f.table_at, f.default,
                     g.code) != g.offset:
            lost.append(g.code)
    return lost


def _crit_new_record(g, W, H, e, stride):
    """A new glyph's record: the box as fractions of the atlas, then the
    bearing, offset and advance as the reader takes them, the code, and
    `muPriority` 0 (0 on all 14,546 held records, observed). A glyph that
    draws nothing is stored as the files store their spaces: u = v = -1 and
    no height (observed on every undrawn held record)."""
    _check_code(g)
    if g.width > 0 and g.height > 0:
        box = (g.x / W, g.y / H, g.width / W, g.height / H)
    else:
        box = (-1.0, -1.0, g.xadvance / W, 0.0)
    rec = struct.pack(e + "7fHH", box[0], box[1], box[2], box[3],
                      g.xoffset / W, g.yoffset / H, g.xadvance / W, g.code, 0)
    return rec + bytes(stride - len(rec))


def _crit_rebuild(blob, native, records, mine, theirs, W, H, notes):
    """A Criterion font file laid out again for a changed glyph set.

    What the game needs, decoded 2026-11-15 from the Revenge 2005-07-14
    prototype (`CGt2dFont::FixUp`, and the lookup in `crit_walk`): the
    header's 128 bucket words, `mpLastChar` and `mpTexture` (the atlas) are
    file offsets the loader relocates; a character is found by walking
    forward from its bucket's word to `mpLastChar`. So every bucket's word
    must name a record at or before each of its characters, and
    `mpLastChar` must be the last record walked.

    How the held files are laid out (observed on 43 of 43, and reproduced
    byte for byte by this function when nothing changed): records grouped
    by bucket, buckets ascending, then a tail of records with code 0; each
    bucket's word names its first record, an empty bucket's names
    `mpLastChar`. In the 32-byte layout (22 files) `mpLastChar` is the last
    record of the run: a code-0 glyph on 20, the colon on the PAL demos'
    two digits fonts. In the 40-byte layout (21 files) the run ends in an
    all-zero record, which is `mpLastChar` on 12; on the other 9
    `mpLastChar` is a record of its own after it, with a box and code 0:
    those are the bytes between
    the records and the atlas that were unmeasured until today (on the
    eight Xbox 360 files among them that record is stored little-endian in
    a big-endian file, observed; it is carried as it is).

    The rebuild keeps that: kept records in their order, new ones at the end
    of their bucket, the code-0 tail and `mpLastChar` where they were
    relative to the end of the run, the bucket words recomputed. The atlas
    record moves only when the records outgrow the space before it, by
    whole multiples of the alignment its offset had (`_align_after`); no
    word inside it is a file offset (decoded and observed,
    `_move_ps2_record`; on Xbox and Xbox 360 no header word follows the
    atlas's position over the 8 and 20 held files, observed).
    """
    e, n = native.endian, len(native.glyphs)
    stride = native.glyphs[0].size
    run_end = 0x220 + n * stride
    last, atlas = native.default, native.atlas[0]
    removed = set(theirs) - set(mine)
    added = sorted(set(mine) - set(theirs))
    recoded = [i for i in set(mine) & set(theirs)
               if mine[i].code != theirs[i].code]
    code = {g.index: g.code for g in native.glyphs}
    for i in recoded:
        _check_code(mine[i])
        code[i] = mine[i].code
        struct.pack_into(e + "H", records[i], 28, mine[i].code)
    tail = n
    while tail and native.glyphs[tail - 1].code == 0:
        tail -= 1
    pinned = list(range(tail, n))
    if last == run_end - stride and n - 1 not in pinned:
        pinned = [n - 1]
    for i in sorted(removed & set(pinned)):
        raise FontRefused(
            "glyph %d is the font's last record, which the game's lookup "
            "stops at and draws for any character the font lacks "
            "(mpLastChar); it cannot be removed, only redrawn" % i)
    new = {}
    for k, index in enumerate(added):
        new[index] = _crit_new_record(mine[index], W, H, e, stride)
        code[index] = mine[index].code
    rank = dict((i, i) for i in range(n))
    rank.update((index, n + k) for k, index in enumerate(added))
    body = [i for i in range(n) if i not in removed and i not in pinned]
    order = sorted(body + added, key=lambda i: (code[i] % 128, rank[i]))
    order += pinned
    seen = {}
    for i in order:
        if code[i]:
            if code[i] in seen:
                raise FontRefused(
                    "glyphs %d and %d would both be U+%04X; the game finds "
                    "only the first" % (seen[code[i]], i, code[i]))
            seen[code[i]] = i
    end = 0x220 + len(order) * stride
    gap = blob[run_end:atlas]
    need = len(gap.rstrip(b"\0"))
    need = -(-need // stride) * stride
    if last >= run_end:
        need = max(need, last - run_end + stride)
    if len(gap) >= stride and not any(gap[:stride]):
        need = max(need, stride)
    moved = _align_after(atlas, end + need)
    gap = (gap + bytes(max(0, moved - end - len(gap))))[:moved - end]
    if last >= run_end:
        new_last = end + last - run_end
    else:
        new_last = 0x220 + order.index(n - 1) * stride
    head = bytearray(blob[:0x220])
    struct.pack_into(e + "I", head, 4, moved)
    struct.pack_into(e + "I", head, native.default_at, new_last)
    first = {}
    for k, i in enumerate(order):
        if code[i]:
            first.setdefault(code[i] % 128, 0x220 + k * stride)
    for b in range(128):
        struct.pack_into(e + "I", head, native.table_at + 4 * b,
                         first.get(b, new_last))
    body_bytes = b"".join(bytes(records[i]) if i in records else new[i]
                          for i in order)
    picture = blob[atlas:]
    if moved != atlas and e == "<" and struct.unpack_from(
            "<I", blob, atlas)[0] == 0:
        picture = _move_ps2_record(picture, atlas, moved)
    if moved != atlas:
        notes.append("the atlas moved from 0x%x to 0x%x to make room"
                     % (atlas, moved))
    notes.append(_rebuilt(len(added), len(removed), len(recoded)))
    return bytes(head) + body_bytes + gap + picture


# ---- Dominator's named faces and EA's FntM ----------------------------------
def _reader_reference(blob, path, parse, what):
    from ..codecs import bitmapfont
    from . import fontexchange
    try:
        native = parse(blob)
    except bitmapfont.REFUSED as exc:
        raise FontRefused("the target is not %s: %s" % (what, exc))
    codec = codec_base.identify(path, blob)
    tracks = [t for t in codec.previews(native).get("image", [])
              if getattr(t, "viewable", False)] if codec else []
    if not tracks:
        raise FontRefused("the target's atlas did not decode, so there is "
                          "nothing to compare with")
    return native, tracks[0], fontexchange.from_reader(native, tracks[0])


def _same_set(font, ref, track):
    """`(mine, theirs)`: the pair's glyphs and the file's, by index, once
    the picture is known to be the atlas's size. Until 2026-11-15 this also
    refused a changed glyph set or code (capability gap); the writers lay
    the file out again for those now."""
    page = font.pages[0]
    if len(font.pages) != 1 or (page.width, page.height) != (track.width,
                                                             track.height):
        raise FontRefused("the file's atlas is %d x %d and the pair's "
                          "picture is %d x %d; a raster's size is fixed"
                          % (track.width, track.height, page.width,
                             page.height))
    mine = {g.index: g for g in font.glyphs}
    theirs = {g.index: g for g in ref.glyphs}
    return mine, theirs


def _grown(mine, theirs):
    return set(mine) != set(theirs) or any(
        mine[i].code != theirs[i].code for i in set(mine) & set(theirs))


def _moved(g, old, keys):
    return not all(_same(getattr(g, k), getattr(old, k)) for k in keys)


def _dom_edit(rec, g, old, baseline, index):
    """Write a kept glyph's edits into its 32-byte `CBoBitmapFontGlyph`."""
    box = _moved(g, old, ("x", "y", "width", "height"))
    if box and (old.height == 0 or g.width <= 0 or g.height <= 0):
        raise FontRefused("glyph %d: to blank a glyph, erase its pixels; a "
                          "box cannot be emptied, nor given to a record "
                          "that draws nothing (add a new glyph instead)"
                          % index)
    if _moved(g, old, ("yoffset",)):
        struct.pack_into("<f", rec, 20, baseline - g.yoffset)
    if box:
        bearing = struct.unpack_from("<f", rec, 20)[0]
        struct.pack_into("<4f", rec, 0, g.x, g.y + bearing, g.width,
                         g.height)
    if _moved(g, old, ("xoffset",)):
        struct.pack_into("<f", rec, 16, g.xoffset)
    if _moved(g, old, ("xadvance",)):
        struct.pack_into("<f", rec, 24, g.xadvance)


def dom_write(blob, path, font):
    """`(new file bytes, bytes changed, notes)` for a Dominator named face
    (`CBoBitmapFont`). With the same glyphs, codes and kerning pairs: same
    size, in place; a box (stored as x, the baseline's row, width, height
    in atlas pixels), `mrBearingX`, `mrBearingY` (the baseline minus the
    pair's vertical offset), `mrAdvanceX` and a pair's amount can change.
    Since 2026-11-15 glyphs and kerning pairs can also be added and
    removed, and a glyph given another character (`_dom_rebuild`).
    """
    from ..codecs import bitmapfont
    if font.layout != "domfont":
        raise FontRefused("this font's layout is %r, not a Dominator named "
                          "face" % (font.layout or "unknown"))
    native, track, ref = _reader_reference(blob, path, bitmapfont.parse_dom,
                                           "a Dominator named face")
    mine, theirs = _same_set(font, ref, track)
    notes = []
    baseline = struct.unpack_from("<f", blob, 0x60)[0]
    records = {g.index: bytearray(blob[g.offset:g.offset + 32])
               for g in native.glyphs}
    for index in set(mine) & set(theirs):
        _dom_edit(records[index], mine[index], theirs[index], baseline,
                  index)
    wanted = {(k.first, k.second): k.amount for k in font.kernings}
    known = {(k.first, k.second): k.amount for k in ref.kernings}
    grown = _grown(mine, theirs) or set(wanted) != set(known)
    if grown:
        out = bytearray(_dom_rebuild(blob, native, records, mine, theirs,
                                     wanted, known, notes))
    else:
        out = bytearray(blob)
        for g in native.glyphs:
            out[g.offset:g.offset + 32] = records[g.index]
        ko = struct.unpack_from("<I", blob, 0x6C)[0]
        pairs = {}
        for i, (a, b, _k) in enumerate(native.kerning):
            pairs.setdefault((a, b), i)
        for key, amount in wanted.items():
            if not _same(amount, known[key]):
                struct.pack_into("<h", out, ko + 8 * pairs[key] + 4,
                                 _kern16(amount))
    if not (_same(font.line_height, ref.line_height)
            and _same(font.base, ref.base)):
        notes.append("the line height and baseline were not written: the "
                     "header's metrics are kept")
    page = font.pages[0]
    if page.rgba != ref.pages[0].rgba:
        where = bitmapfont.parse_dom(bytes(out)) if grown else native
        at, packed, inexact, entries = _crit_pixels(
            bytes(out), where, ref.pages[0].rgba, page.rgba)
        out[at:at + len(packed)] = packed
        if inexact:
            notes.append("%d painted pixel(s) took the nearest of the "
                         "atlas's %d palette entries; the palette is kept"
                         % (inexact, entries))
    try:
        again = bitmapfont.parse_dom(bytes(out))
    except bitmapfont.REFUSED as exc:
        raise FontRefused("the edited file no longer reads as a font: %s"
                          % exc)
    if len(again.problems) > len(native.problems):
        raise FontRefused("the edited file: %s" % again.problems[-1])
    if grown:
        lost, _missed = dom_unfound(bytes(out))
        if lost:
            raise FontRefused(
                "the rebuilt file's character map, searched as the game "
                "searches it, does not find %s; nothing was written"
                % ", ".join("U+%04X" % c for c in lost[:8]))
    if len(out) == len(blob):
        changed = sum(1 for a, b in zip(blob, out) if a != b)
    else:
        changed = len(out)
    return bytes(out), changed, notes


# ---- Growing Dominator's named faces (2026-11-15) ---------------------------
def _kern16(amount):
    value = int(round(amount))
    if not -32768 <= value <= 32767:
        raise FontRefused("a kerning amount does not fit 16 bits")
    return value


def _signed16(code):
    return code - 0x10000 if code >= 0x8000 else code


def dom_find(entries, code):
    """The glyph index `CBoBitmapFont::FindGlyphIndex` returns for `code`
    over the map `entries` (`[(code, glyph index)]` in file order), or -1.

    Decoded 2026-11-15 from the Dominator 2007-01-31 prototype: a binary
    search whose comparisons read both codes as signed 16-bit numbers (an
    `lh` and an `slt`), so codes from U+8000 up sort before U+0000.
    `GetGlyph` draws glyph 0 for -1.
    """
    lo, hi, want = 0, len(entries) - 1, _signed16(code)
    while lo <= hi:
        mid = (lo + hi) // 2
        have = _signed16(entries[mid][0])
        if have < want:
            lo = mid + 1
        elif want < have:
            hi = mid - 1
        else:
            return entries[mid][1]
    return -1


def dom_kerning(kerning, first, second):
    """The amount `CBoBitmapFont::FindKerningKnownFirstGlyph` returns for two
    glyph indexes over `kerning` (`[(first, second, amount)]` in file
    order), or None where it returns 0 without finding the pair.

    Decoded 2026-11-15 from the Dominator 2007-01-31 prototype: a binary
    search by first glyph; on a hit it looks at the second glyph of that
    entry and of the entries before it while the first glyph matches, down
    to entry 1, then of the entries after it up to the one before the last.
    So entry 0 is never looked at unless the search lands on it, and the
    last entry never unless it does (as decoded; nothing has run it).
    """
    lo, hi = 0, len(kerning) - 1
    while lo <= hi:
        mid = (lo + hi) // 2
        have = kerning[mid][0]
        if have < first:
            lo = mid + 1
        elif first < have:
            hi = mid - 1
        else:
            i = mid
            while i > 0:
                if kerning[i][1] == second:
                    return kerning[i][2]
                if kerning[i - 1][0] != first:
                    break
                i -= 1
            j = mid + 1
            if j >= len(kerning) or kerning[j][0] != first:
                return None
            while j < len(kerning) - 1:
                if kerning[j][1] == second:
                    return kerning[j][2]
                j += 1
                if kerning[j][0] != first:
                    return None
            return None
    return None


def dom_unfound(blob):
    """`(codes the game's map search misses, kerning pairs its kerning
    search misses)` for a Dominator named face file."""
    ver, ng, nm, nk = struct.unpack_from("<4I", blob, 0x40)
    go, mo, ko, ao = struct.unpack_from("<4I", blob, 0x64)
    entries = [struct.unpack_from("<HH", blob, mo + 8 * i)
               for i in range(nm)]
    kerning = [struct.unpack_from("<HHh", blob, ko + 8 * i)
               for i in range(nk)]
    lost = [c for c, gi in entries if dom_find(entries, c) != gi]
    missed = [(a, b) for a, b, k in kerning
              if dom_kerning(kerning, a, b) != k]
    return lost, missed


def _dom_new_record(g, baseline, flag=0):
    _check_code(g)
    bearing = baseline - g.yoffset
    if g.width > 0 and g.height > 0:
        box = (g.x, g.y + bearing, g.width, g.height)
    else:
        box = (1.0, 1.0, 0.0, 0.0)      # as glyph 0, the space, on 4 of 4
    return struct.pack("<7fB3x", box[0], box[1], box[2], box[3], g.xoffset,
                       bearing, g.xadvance, flag)


def _dom_rebuild(blob, native, records, mine, theirs, wanted, known, notes):
    """A Dominator named face laid out again for a changed glyph set, a
    changed code, or changed kerning pairs.

    What the game needs, decoded 2026-11-15 from the Dominator 2007-01-31
    prototype: `CBoBitmapFont::FixUp` relocates the four section offsets
    (+0x64 glyphs, +0x68 map, +0x6C kerning, +0x70 atlas); the map is
    binary-searched by code read as signed 16 bits (`dom_find`), and an
    unknown character draws glyph 0; the kerning map is binary-searched by
    first glyph (`dom_kerning`). Observed on the 4 held files: both maps
    keep those orders, the kerning map by second glyph within a first,
    glyph 0 carries five codes (U+FEFF, tab, line feed, carriage return,
    space), `mbHasKerningPairs` is 1 exactly on the glyphs that open a pair
    (1,545 of 1,545), and the atlas sits at the next multiple of 64 bytes
    after the kerning map.

    The rebuild keeps kept glyphs in their order and appends new ones,
    renumbers the map and the kerning map, keeps every map entry a pair
    does not show (a glyph's further codes), re-sorts both maps, sets the
    flag from the pairs, and moves the atlas by whole multiples of 64 bytes
    when the tables outgrow the space before it. Glyph 0 cannot be removed.
    A code the pair gives a new glyph that the file already maps, as a
    further code of another glyph, moves to the new glyph, and the notes
    say so. `mrMaxAdvanceX` is not recomputed: it is not the largest
    advance on any held file (30.89 against 25 on DIRTYERA), so what it is
    is unmeasured.
    """
    ver, ng, nm, nk = struct.unpack_from("<4I", blob, 0x40)
    go, mo, ko, ao = struct.unpack_from("<4I", blob, 0x64)
    baseline = struct.unpack_from("<f", blob, 0x60)[0]
    removed = set(theirs) - set(mine)
    added = sorted(set(mine) - set(theirs))
    recoded = set(i for i in set(mine) & set(theirs)
                  if mine[i].code != theirs[i].code)
    if 0 in removed:
        raise FontRefused("glyph 0 is what the game draws for any character "
                          "the font lacks; it cannot be removed, only "
                          "redrawn")
    keep = [i for i in range(ng) if i not in removed]
    index = dict((old, k) for k, old in enumerate(keep))
    index.update((old, len(keep) + k) for k, old in enumerate(added))
    entries = [list(struct.unpack_from("<HH", blob, mo + 8 * i))
               + [blob[mo + 8 * i + 4:mo + 8 * i + 8]] for i in range(nm)]
    primary = {}
    for i, (code, gi, _pad) in enumerate(entries):
        primary.setdefault(gi, i)
    out_map = []
    for i, (code, gi, pad) in enumerate(entries):
        if gi in removed:
            continue
        if gi not in index:
            raise FontRefused("a character-map entry names glyph %d past "
                              "the glyph table; the file cannot be laid out "
                              "again" % gi)
        if gi in recoded and primary[gi] == i:
            _check_code(mine[gi])
            code = mine[gi].code
        out_map.append([code, index[gi], pad])
    for old in added:
        _check_code(mine[old])
        out_map.append([mine[old].code, index[old], bytes(4)])
    shown = dict((mine[i].code, index[i]) for i in mine
                 if mine[i].code is not None)
    by_code = {}
    for entry in out_map:
        by_code.setdefault(entry[0], []).append(entry)
    for code, same in by_code.items():
        if len(same) < 2:
            continue
        owner = shown.get(code)
        stay = [x for x in same if x[1] == owner][:1]
        if not stay:
            raise FontRefused("U+%04X would be mapped to %d glyphs"
                              % (code, len(same)))
        for x in same:
            if x is not stay[0]:
                out_map.remove(x)
                notes.append("U+%04X was also drawn by glyph %d, as a further "
                             "code of it; it now draws glyph %d"
                             % (code, x[1], owner))
    out_map.sort(key=lambda x: _signed16(x[0]))
    pairs = [list(struct.unpack_from("<HHh", blob, ko + 8 * i))
             + [blob[ko + 8 * i + 6:ko + 8 * i + 8]] for i in range(nk)]
    out_kern = []
    for a, b, amount, pad in pairs:
        if a in removed or b in removed:
            continue
        if (a, b) in known and (a, b) not in wanted:
            continue
        if (a, b) in wanted and not _same(wanted[(a, b)], known[(a, b)]):
            amount = _kern16(wanted[(a, b)])
        out_kern.append([index[a], index[b], amount, pad])
    fresh = []
    for (a, b), amount in sorted(wanted.items()):
        if (a, b) not in known:
            out_kern.append([index[a], index[b], _kern16(amount), bytes(2)])
            fresh.append((index[a], index[b]))
    out_kern.sort(key=lambda x: (x[0], x[1]))
    firsts = set(x[0] for x in out_kern)
    glyph_bytes = []
    for old in keep + added:
        rec = (records[old] if old in records
               else bytearray(_dom_new_record(mine[old], baseline)))
        rec[28] = 1 if index[old] in firsts else 0
        glyph_bytes.append(bytes(rec))
    count = len(glyph_bytes)
    new_mo = 0x80 + 32 * count
    new_ko = new_mo + 8 * len(out_map)
    end = new_ko + 8 * len(out_kern)
    moved = _align_after(ao, end, step=64)
    gap = blob[ko + 8 * nk:ao]
    gap = (gap + bytes(max(0, moved - end - len(gap))))[:moved - end]
    head = bytearray(blob[:0x80])
    struct.pack_into("<3I", head, 0x44, count, len(out_map), len(out_kern))
    struct.pack_into("<4I", head, 0x64, 0x80, new_mo, new_ko, moved)
    picture = blob[ao:]
    if moved != ao and struct.unpack_from("<I", blob, ao)[0] == 0:
        picture = _move_ps2_record(picture, ao, moved)
    if moved != ao:
        notes.append("the atlas moved from 0x%x to 0x%x to make room"
                     % (ao, moved))
    kern_bytes = [(a, b, k) for a, b, k, _pad in out_kern]
    missed = [p for p in fresh if dom_kerning(kern_bytes, *p) is None]
    if len(missed) == 1:
        notes.append("1 new kerning pair sits at the first or last place of "
                     "the kerning map, where the game's search (as decoded) "
                     "does not look; its amount is written but would not "
                     "be used")
    elif missed:
        notes.append("%d new kerning pairs sit at the first or last place "
                     "of the kerning map, where the game's search (as "
                     "decoded) does not look; their amounts are written but "
                     "would not be used" % len(missed))
    changes = len(set(wanted) ^ set(known))
    if changes:
        notes.append(_n(changes, "kerning pair added or removed",
                        "kerning pairs added or removed"))
    notes.append(_rebuilt(len(added), len(removed), len(recoded)))
    return (bytes(head) + b"".join(glyph_bytes)
            + b"".join(struct.pack("<HH", c, gi) + pad
                       for c, gi, pad in out_map)
            + b"".join(struct.pack("<HHh", a, b, k) + pad
                       for a, b, k, pad in out_kern)
            + gap + picture)


def fntm_write(blob, path, font):
    """`(new file bytes, bytes changed, notes)` for an EA `FntM` font.

    Same size, in place, the exact glyph set. A record's box is whole
    numbers (width and height one byte each, x and y two), so a box off the
    pixel grid is refused. The pixels are 4-bit coverage: a painted pixel's
    alpha is rounded to the nearest of 16 levels and its color is not kept
    (the layout has none). The offsets and the advance go back into the
    record's trailing bytes (`model.fontexchange.fntm_spacing`), each a
    whole number in its field's range. Since 2026-11-15 a glyph can also be
    added, removed, or given another character, within what the kerning
    table allows (`_fntm_rebuild`); the first sentence above holds for the
    exact glyph set only.
    """
    from ..codecs import bitmapfont
    if font.layout != "fntm":
        raise FontRefused("this font's layout is %r, not EA's FntM"
                          % (font.layout or "unknown"))
    native, track, ref = _reader_reference(blob, path, bitmapfont.parse_fntm,
                                           "an EA FntM font")
    mine, theirs = _same_set(font, ref, track)
    problems = len(native.problems)
    notes = []
    shift = ref.native.get("top_shift", 0)
    wide = native.glyphs[0].size == 16
    records = {g.index: bytearray(blob[g.offset:g.offset + g.size])
               for g in native.glyphs}
    for index in set(mine) & set(theirs):
        _fntm_edit(records[index], mine[index], theirs[index], shift, wide,
                   index)
    grown = _grown(mine, theirs)
    if grown:
        out = bytearray(_fntm_rebuild(blob, native, records, mine, theirs,
                                      shift, notes))
        native = bitmapfont.parse_fntm(bytes(out))
    else:
        out = bytearray(blob)
        for g in native.glyphs:
            out[g.offset:g.offset + g.size] = records[g.index]
    if font.kernings:
        notes.append("%d kerning pair(s) ignored: this layout's kerning "
                     "table is not read yet" % len(font.kernings))
    page = font.pages[0]
    if page.rgba != ref.pages[0].rgba:
        start, w, h = native.image
        alpha = page.rgba[3::4]
        was = ref.pages[0].rgba[3::4]
        levels = bytearray((a * 15 + 127) // 255 for a in alpha)
        inexact = sum(1 for i in range(w * h)
                      if alpha[i] != was[i] and alpha[i] % 17)
        colored = sum(1 for i in range(0, w * h * 4, 4)
                      if page.rgba[i + 3]
                      and page.rgba[i:i + 3] != b"\xff\xff\xff")
        packed = bytes(levels[i] | (levels[i + 1] << 4)
                       for i in range(0, w * h, 2))
        out[start:start + len(packed)] = packed
        if inexact:
            notes.append("%d painted pixel(s) took the nearest of the 16 "
                         "coverage levels" % inexact)
        if colored:
            notes.append("%d pixel(s) are not white; this layout holds "
                         "coverage only, so their color was not kept"
                         % colored)
    try:
        again = bitmapfont.parse_fntm(bytes(out))
    except bitmapfont.REFUSED as exc:
        raise FontRefused("the edited file no longer reads as a font: %s"
                          % exc)
    if len(again.problems) > problems:
        raise FontRefused("the edited file: %s" % again.problems[-1])
    if len(out) == len(blob):
        changed = sum(1 for a, b in zip(blob, out) if a != b)
    else:
        changed = len(out)
    return bytes(out), changed, notes


# ---- Growing EA's FntM (2026-11-15) -----------------------------------------
def _whole(values, index, what):
    if any(abs(v - round(v)) > 1e-6 for v in values):
        raise FontRefused("glyph %d's %s must be whole pixels in this layout"
                          % (index, what))
    return [int(round(v)) for v in values]


def _fntm_spacing(g, shift, wide, index):
    xo, yo, adv = _whole((g.xoffset, g.yoffset - shift, g.xadvance), index,
                         "offsets and advance")
    if not (-128 <= xo <= 127 and -128 <= yo <= 127
            and 0 <= adv <= (65535 if wide else 255)):
        raise FontRefused("glyph %d's offsets or advance do not fit the "
                          "record's bytes" % index)
    return xo, yo, adv


def _fntm_edit(rec, g, old, shift, wide, index):
    """Write a kept glyph's edits into its 12- or 16-byte FntM record."""
    if _moved(g, old, ("x", "y", "width", "height")):
        x, y, w, h = _whole((g.x, g.y, g.width, g.height), index, "box")
        if not (0 < w <= 255 and 0 < h <= 255):
            raise FontRefused("glyph %d's box must be 1 to 255 pixels each "
                              "way" % index)
        struct.pack_into("<BBHH", rec, 2, w, h, x, y)
    if _moved(g, old, ("xoffset", "yoffset", "xadvance")):
        xo, yo, adv = _fntm_spacing(g, shift, wide, index)
        if wide:
            struct.pack_into("<bb", rec, 9, xo, yo)
            struct.pack_into("<H", rec, 14, adv)
        else:
            struct.pack_into("<Bbb", rec, 8, adv, xo, yo)


def _fntm_new_record(g, shift, wide, space):
    """A new glyph's record: code, box, then the spacing bytes as
    `model.fontexchange.fntm_spacing` reads them, with no kerning entries
    (the count byte 0 and, in the 16-byte record, the start index 0, as on
    every held glyph without entries, observed)."""
    _check_code(g)
    if g.width > 0 and g.height > 0:
        x, y, w, h = _whole((g.x, g.y, g.width, g.height), g.index, "box")
        if not (w <= 255 and h <= 255):
            raise FontRefused("glyph %d's box must be 1 to 255 pixels each "
                              "way" % g.index)
    else:
        (x, y), w, h = space, 0, 0
    xo, yo, adv = _fntm_spacing(g, shift, wide, g.index)
    rec = struct.pack("<HBBHH", g.code, w, h, x, y)
    if wide:
        return rec + struct.pack("<Bbb3xH", 0, xo, yo, adv)
    return rec + struct.pack("<Bbbx", adv, xo, yo)


def _fntm_rebuild(blob, native, records, mine, theirs, shift, notes):
    """An FntM file laid out again for a changed glyph set or code.

    What the file holds, observed 2026-11-15 over the 9 held files: a
    0x80-byte header whose file positions are +0x04 (the file's size),
    +0x14 (the glyph table, 0x80), +0x18 (the kerning table, or 0),
    +0x1C (the image header plus 0x20) and +0x30 (the image header), with
    the glyph count at +0x0A; glyphs in ascending code order; the kerning
    table straight after them; then padding, the 48-byte image header, the
    pixels on a 64-byte boundary, and 208 bytes. The image header and those
    208 bytes hold sizes only, no file positions. The 0x7F at +0x34 does
    not mark codes found by position (6 of the 9 files lack U+007C below
    it, and the ticker font lacks a run from U+0027), so the codes are
    found by their order, inferred: no FntM code is held.

    The kerning table: it opens with a count, and each glyph's byte +11 is
    how many of its entries are its own, with, in the 16-byte record, the
    first one's index at +12 (observed: the counts sum to the table's
    count on 7 of 7 files and the indexes run on without a gap; this was
    the hypothesis of `model.fontexchange.fntm_spacing`). What an entry
    holds is not decoded: the fourth byte is its first glyph's low code
    byte on 100% of entries, and read as a second code and an amount the
    rest is zero on all but 2 to 18 entries a file, each of which pairs a
    glyph with itself (C after C), which is no kerning table anyone made.
    So on a file with a table, a glyph that has entries cannot be removed
    or given another character (capability gap); added glyphs have none.
    """
    count = len(native.glyphs)
    stride = native.glyphs[0].size
    wide = stride == 16
    kern = struct.unpack_from("<I", blob, 0x18)[0]
    img = struct.unpack_from("<I", blob, 0x30)[0]
    if struct.unpack_from("<I", blob, 0x1C)[0] != img + 0x20:
        raise FontRefused("the header's word at +0x1C is not the image "
                          "header's offset plus 0x20, as on every held "
                          "file, so the image cannot be moved safely "
                          "(capability gap)")
    removed = set(theirs) - set(mine)
    added = sorted(set(mine) - set(theirs))
    recoded = [i for i in set(mine) & set(theirs)
               if mine[i].code != theirs[i].code]
    entries = dict((g.index, blob[g.offset + 11]) for g in native.glyphs)
    if kern:
        for i in sorted(removed | set(recoded)):
            if entries[i]:
                raise FontRefused(
                    "glyph %d (U+%04X) has %s in this file's kerning table, "
                    "whose entries are not decoded, so it cannot be removed "
                    "or given another character (capability gap); add a "
                    "new glyph instead" % (i, theirs[i].code, _n(
                        entries[i], "entry", "entries")))
    code = dict((g.index, g.code) for g in native.glyphs)
    for i in recoded:
        _check_code(mine[i])
        code[i] = mine[i].code
        struct.pack_into("<H", records[i], 0, mine[i].code)
    space = next(((int(g.box[0]), int(g.box[1])) for g in native.glyphs
                  if not (g.box[2] and g.box[3])), (1, 1))
    new = {}
    for i in added:
        new[i] = _fntm_new_record(mine[i], shift, wide, space)
        code[i] = mine[i].code
    order = sorted([i for i in range(count) if i not in removed] + added,
                   key=lambda i: code[i])
    for a, b in zip(order, order[1:]):
        if code[a] == code[b]:
            raise FontRefused("two glyphs would both be U+%04X" % code[a])
    if not wide:
        # The 12-byte record has no start index: a glyph's entries follow
        # those of the glyphs before it, so their order must not change.
        before = [i for i in range(count) if entries[i]]
        if [i for i in order if entries.get(i)] != before:
            raise FontRefused("the glyphs that own kerning entries would "
                              "change order (capability gap)")
    if len(order) > 0xFFFF:
        raise FontRefused("the glyph count does not fit 16 bits")
    table = b"".join(bytes(records[i]) if i in records else new[i]
                     for i in order)
    ktable = b""
    if kern:
        ktable = blob[kern:kern + 4 + 4 * struct.unpack_from(
            "<I", blob, kern)[0]]
    end = 0x80 + len(table) + len(ktable)
    was_end = (kern + len(ktable)) if kern else 0x80 + stride * count
    moved = _align_after(img, end, step=64)
    pad = blob[was_end:img]
    pad = (pad + bytes(max(0, moved - end - len(pad))))[:moved - end]
    head = bytearray(blob[:0x80])
    picture = blob[img:]
    struct.pack_into("<I", head, 0x04, moved + len(picture))
    struct.pack_into("<H", head, 0x0A, len(order))
    struct.pack_into("<I", head, 0x18, 0x80 + len(table) if kern else 0)
    struct.pack_into("<I", head, 0x1C, moved + 0x20)
    struct.pack_into("<I", head, 0x30, moved)
    if moved != img:
        notes.append("the image moved from 0x%x to 0x%x to make room"
                     % (img, moved))
    notes.append(_rebuilt(len(added), len(removed), len(recoded)))
    return bytes(head) + table + ktable + pad + picture


#: Layout name to the writer of a font that lives in one file.
ONE_FILE_WRITERS = {"critfont": crit_write, "domfont": dom_write,
                    "fntm": fntm_write}
