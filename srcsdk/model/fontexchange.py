"""
srcsdk.model.fontexchange — each native font layout as a `model.fontpair.Font`.

One function per layout turns what a reader decoded into the neutral model:
pixel boxes on the atlas, offsets, advance, character codes. `pair()` and
`truetype()` then serialize any of them. This module reads; nothing here
writes a native file yet.

What each conversion knows, said per layout because they are not equal:

`from_b1` (Burnout 1 `.fnt`). Everything the game uses: the box, and left
spacing, width and right spacing in units of the text size, turned into pixels
at the font's own cell height (the tallest box). No baseline is stored, so
`base` is the line height (*unmeasured*). The character is the record's byte
read as Latin-1, which is right for the letters the game's text uses; the
fonts' few slots of their own (a euro sign at 0xF0, for one) come out as the
Latin-1 character of that byte, and `JAPAN.FNT`'s kana and kanji, whose table
is its own, come out unmapped from 0x61 up.

`from_b2` (Burnout 2, a table in the executable plus the dictionary's atlas).
Everything the game uses: the box, both kerns, the line height. The character
is the byte read as Windows-1252 (*correlated*, see `model.b2font`); the five
bytes that code page leaves undefined come out unmapped. One font per table.

`from_ds_sheet` (Legends DS `font8x16.raw`). Cells of 16 x 16; the advance is
the game's own rule, the rightmost ink column plus one rounded down to even.
The character comes from the game's 256-byte lookup when the caller has it
(`ds_lookup`); several bytes share a cell (lower case draws the capitals), so
the glyph takes the first of them and lists the rest. Without the table the
cells are numbered and unmapped.

`from_reader` (the layouts `codecs.bitmapfont` already read with character
codes: Criterion's, Dominator's named faces, EA's `FntM`). Boxes and codes are
as read. Offsets and advances are taken where they are known: Dominator's
named bearings, advance and kerning, and Criterion's three floats after the
box. `FntM`'s trailing bytes give its offsets and advance (`fntm_spacing`), and a
Dominator glyph's vertical offset is `mrBaseline - mrBearingY`.

Criterion's record, measured 2026-11-15 over the 43 held files with an atlas
(14,546 glyphs): the three floats after the box are the x bearing and the
advance as fractions of the atlas width, and the y offset from the line's top
as a fraction of its height. *Inferred* from what they hold: bearing and
advance are whole pixels on 14,546 of 14,546, and offset plus box height
lands within a pixel of the baseline on 273 of 273 baseline characters tried
(A, E, H, I, 0, 1, and the full stop). The header's first two floats are the
atlas width and height over the em (equal ems on 43 of 43), and the
second-to-last is the baseline as a fraction of the em. A record whose box is
off the atlas with no height draws nothing and advances: the space.

Stdlib-only.
"""
import hashlib

from . import fontpair

UNDEFINED_1252 = (0x81, 0x8D, 0x8F, 0x90, 0x9D)
#: `JAPAN.FNT` keeps its own table of kana and kanji from this byte up.
B1_JAPAN_OWN_FROM = 0x61


def _page(name, track):
    if not getattr(track, "viewable", False) or not track.rgba:
        raise ValueError("the atlas did not decode (%s), so there are no "
                         "pixels to export" % (getattr(track, "note", "")
                                               or "no reason given"))
    return fontpair.Page(name, track.width, track.height, bytes(track.rgba))


def _source(blob, **more):
    out = {"sha256": hashlib.sha256(bytes(blob)).hexdigest(),
           "bytes": len(blob)}
    out.update(more)
    return out


def _safe(name):
    out = "".join(c if c.isalnum() or c in "-_" else "_" for c in name)
    return out.strip("_") or "font"


def from_b1(font, track, face="font"):
    """Burnout 1: `codecs.bitmapfont.parse_b1`'s result and its atlas track."""
    page = _page(_safe(face), track)
    W, H = page.width, page.height
    drawn = [g for g in font.glyphs if g.box]
    if not drawn:
        raise ValueError("no record of this font draws anything")
    cell = max(g.box[3] for g in drawn) * H
    # Spacing is in units of the text size as drawn, and the game draws a
    # box at its aspect in texture fractions, so on an atlas that is not
    # square a glyph is stored squeezed: JAPAN.FNT's 256 x 512 atlas holds
    # its square kana 16 pixels wide and 32 tall. One spacing unit is
    # therefore `aspect` atlas pixels across for each pixel of height.
    # Until 2026-11-15 this used the height alone, which doubled every
    # advance of that font (a hand test showed the gap after its capitals).
    aspect = W / float(H)
    japan = face.lower().startswith("japan")
    glyphs = []
    for g in font.glyphs:
        width, left, right = g.extra
        byte = g.code
        code = None if (japan and byte >= B1_JAPAN_OWN_FROM) else byte
        native = {"byte": byte, "width": width, "left": left, "right": right}
        if g.box:
            u, v, w, h = g.box
            box = (u * W, v * H, w * W, h * H)
            scale = h * H                 # this glyph's own cell height
            native["texture"] = 0
        else:
            box = (0.0, 0.0, 0.0, 0.0)
            scale = cell
            native["texture"] = -1
        glyphs.append(fontpair.Glyph(
            index=g.index, code=code, page=0, x=box[0], y=box[1],
            width=box[2], height=box[3], xoffset=left * scale * aspect,
            yoffset=0.0, xadvance=(left + width + right) * scale * aspect,
            native=native))
    return fontpair.Font(
        face=face, size=int(round(cell)), line_height=cell, base=cell,
        pages=[page], glyphs=glyphs, kernings=[], layout="b1font",
        native={"base": "unmeasured: the file stores no baseline",
                "codes": "the record's byte as Latin-1",
                "x_stretch": H / float(W)},
        source=_source(font.blob))


def from_b2(table, track, face="impact", blob=b""):
    """Burnout 2: one `model.b2font.Table` and the dictionary's atlas."""
    page = _page(_safe(face), track)
    W, H = page.width, page.height
    if (W, H) != tuple(table.raster):
        raise ValueError("the table was made for a %d x %d raster and the "
                         "atlas is %d x %d" % (table.raster + (W, H)))
    line = table.height * H
    glyphs = []
    for i, c in enumerate(table.chars):
        if c.byte in UNDEFINED_1252:
            code = None
        else:
            code = ord(bytes([c.byte]).decode("cp1252"))
        native = {"byte": c.byte, "u": c.u, "v": c.v, "width": c.width,
                  "kern_left": c.kern_left, "kern_right": c.kern_right}
        if c.drawn:
            box = (c.u * W, c.v * H, c.width * W, line)
        else:
            box = (0.0, 0.0, 0.0, 0.0)
        glyphs.append(fontpair.Glyph(
            index=i, code=code, page=0, x=box[0], y=box[1], width=box[2],
            height=box[3], xoffset=c.kern_left * W, yoffset=0.0,
            xadvance=(c.kern_left + c.width + c.kern_right) * W,
            native=native))
    return fontpair.Font(
        face=face, size=int(round(line)), line_height=line,
        base=table.baseline * line, pages=[page], glyphs=glyphs, kernings=[],
        layout="b2font",
        native={"offset": table.offset, "endian": table.endian,
                "raster": list(table.raster), "height": table.height,
                "baseline": table.baseline, "x_height": table.x_height,
                "codes": "the table's byte as Windows-1252"},
        source=_source(blob) if blob else {})


def ds_cell_advance(blob, cell, sheet_width=128, size=16):
    """The game's rule: the rightmost ink column plus one, rounded down to
    even; 0 for a blank cell."""
    cx, cy = (cell % 8) * size, (cell // 8) * size
    right = 0
    for y in range(size):
        row = (cy + y) * sheet_width + cx
        for x in range(size - 1, right - 1, -1):
            if blob[row + x]:
                right = x + 1
                break
    return right & ~1


def from_ds_sheet(blob, track, ds_lookup=None, face="font8x16"):
    """Legends DS `font8x16.raw`: the file's bytes, its picture, and the
    game's 256-byte character lookup when held."""
    page = _page(_safe(face), track)
    # Index 0 is what the game treats as empty when it measures a glyph, and
    # the DS draws it transparent: say so in the page's alpha, which the
    # picture's palette color for index 0 does not.
    rgba = bytearray(page.rgba)
    for i in range(min(len(blob), page.width * page.height)):
        if not blob[i]:
            rgba[i * 4:i * 4 + 4] = bytes(4)
    page = fontpair.Page(page.name, page.width, page.height, bytes(rgba))
    cells = (len(blob) // (128 * 16)) * 8
    bytes_of = {}
    if ds_lookup is not None:
        if len(ds_lookup) != 256:
            raise ValueError("the DS character lookup is 256 bytes; got %d"
                             % len(ds_lookup))
        for byte in range(0x21, 0x100):
            # 0 is both 'A' and "no glyph": only the letters claim it.
            if ds_lookup[byte] == 0 and byte not in (0x41, 0x61):
                continue
            if byte in UNDEFINED_1252:
                continue
            bytes_of.setdefault(ds_lookup[byte], []).append(byte)
    glyphs = []
    for cell in range(cells):
        mapped = bytes_of.get(cell, [])
        code = (ord(bytes([mapped[0]]).decode("cp1252")) if mapped else None)
        advance = ds_cell_advance(blob, cell)
        glyphs.append(fontpair.Glyph(
            index=cell, code=code, page=0, x=float((cell % 8) * 16),
            y=float((cell // 8) * 16), width=16.0, height=16.0, xoffset=0.0,
            yoffset=0.0, xadvance=float(advance),
            native={"bytes": mapped, "advance": "the game's rule: rightmost "
                    "ink column plus one, rounded down to even"}))
    return fontpair.Font(
        face=face, size=16, line_height=16.0, base=16.0, pages=[page],
        glyphs=glyphs, kernings=[], layout="ds-font8x16",
        native={"ink": "light",
                "lookup": "held" if ds_lookup is not None else "not held",
                "base": "unmeasured"},
        source=_source(blob))


def fntm_spacing(extra):
    """`(x offset, y offset, advance)` from an FntM record's trailing bytes.

    *Inferred* 2026-11-15 from the nine held files. The 12-byte record ends
    `advance, x offset, y offset, one byte not read`; the 16-byte record
    ends `0, x offset, y offset, three bytes not read, advance (16 bits)`.
    Offsets are signed. What supports it: the advance is within two pixels
    of the box width on the letters and equal for every glyph of the
    fixed-pitch ticker font (13); the y offset plus the box height lands
    capitals, digits, and the full stop on one row and puts g, j, and y
    below it; and the x offset is -1 on a j that overhangs to the left. The
    y offset's zero differs between files (the line's top in some, the
    baseline in others), so the conversion shifts each file's so the
    highest glyph starts at 0 and keeps the shift in `native["top_shift"]`.
    The bytes not read look like an index and count into the kerning table
    (*hypothesis*).
    """
    def signed(b):
        return b - 256 if b > 127 else b
    if len(extra) == 4:
        return signed(extra[1]), signed(extra[2]), extra[0]
    return signed(extra[1]), signed(extra[2]), extra[6] | (extra[7] << 8)


def from_reader(font, track, face="font"):
    """Criterion's, Dominator's and EA's layouts, as `codecs.bitmapfont` reads
    them."""
    page = _page(_safe(face), track)
    W, H = page.width, page.height
    fields = dict(font.fields)
    glyphs, heights = [], []
    crit = font.kind == "critfont"
    dom_base = dom_line = 0.0
    if font.kind == "domfont" and len(font.blob) >= 0x64:
        import struct
        dom_line, _r, _ax, _ay, dom_base = struct.unpack_from(
            "<5f", font.blob, 0x50)
    named_kinds = ("domfont", "nekofont")
    if font.kind == "nekofont":
        # Added 2026-11-15. The Dominator PSP font arenas carry the same
        # glyph members as the PS2 face-name fonts. Their baseline is the
        # header's third float times mrHeight (*correlated* with the PS2
        # files, `codecs.bitmapfont.parse_neko_font`); until later that day
        # it was a stand-in, the tallest glyph's bearing.
        dom_line = float(font.height)
        dom_base = float(font.baseline_fraction) * dom_line
    fpsp_seen_missing = False
    fntm_shift = 0
    if font.kind == "fntm":
        tops = [fntm_spacing(g.extra)[1] for g in font.glyphs
                if len(g.extra) in (4, 8) and g.box[2] and g.box[3]]
        fntm_shift = -min(tops) if tops else 0
    for g in font.glyphs:
        if not g.box or len(g.box) != 4:
            continue
        x, y, w, h = g.box
        clip = 0.0
        if font.kind == "fpsp" and g.code is None:
            # The missing-glyph box: one picture in many cells. It is kept
            # once, unmapped, and its other cells are left out.
            if fpsp_seen_missing:
                continue
            fpsp_seen_missing = True
        if crit:
            x, y, w, h = x * W, y * H, w * W, h * H
            if h == 0 and (x < 0 or y < 0):
                x = y = w = 0.0         # advance only: the space
        elif font.kind in named_kinds and not (w and h):
            x = y = w = h = 0.0         # advance only: no bitmap
        elif font.kind == "nekofont" and x + w <= 0:
            # A box wholly left of the atlas (Dominator PSP JapanFont's
            # U+FF08 at x = -11, 10 wide): no pixels there, and none where
            # it would wrap to the right edge either (observed), so it draws
            # nothing and only advances. Dropped until 2026-11-15.
            x = y = w = h = 0.0
        elif font.kind in named_kinds and -8 < x < 0:
            # A box that starts a pixel left of the atlas (the 7 in
            # DIRTYERA, at x = -1 with its ink from column 0): keep what is
            # on the atlas and move the glyph right by what was cut. Until
            # 2026-11-15 x == -1 was taken for "no bitmap" and the 7 was
            # dropped.
            clip, w, x = -x, w + x, 0.0
        elif font.kind == "fntm" and not (w and h):
            x = y = w = h = 0.0         # draws nothing; x and y are not places
        y = max(0.0, y) if font.kind in named_kinds and y > -8 else y
        if x < 0 or y < 0 or x + w > W + 1e-6 or y + h > H + 1e-6:
            continue
        named = dict(g.named)
        if clip:
            named["mrBearingX"] = float(named.get("mrBearingX", 0.0)) + clip
        native = {"extra": [float(v) if isinstance(v, float) else v
                            for v in g.extra]}
        xoffset, yoffset, advance = 0.0, 0.0, float(w)
        if crit and len(g.extra) == 3:
            xoffset = float(g.extra[0]) * W
            yoffset = float(g.extra[1]) * H
            advance = float(g.extra[2]) * W
        elif "mrAdvanceX" in named:
            xoffset = float(named.get("mrBearingX", 0.0))
            advance = float(named["mrAdvanceX"])
            native["bearing_y"] = float(named.get("mrBearingY", 0.0))
            yoffset = dom_base - native["bearing_y"]
        elif font.kind == "fntm" and len(g.extra) in (4, 8):
            spacing = fntm_spacing(g.extra)
            xoffset, advance = float(spacing[0]), float(spacing[2])
            yoffset = float(spacing[1] + fntm_shift)
        elif font.kind == "fpsp":
            # The cell is all the file gives: the line's height from the
            # line's top, with its side bearings inside it (glyphs sit off
            # the cell's edges by a pixel or more). Advance = cell width is
            # *inferred*; the launcher's own spacing is unmeasured.
            native.update(byte=g.extra[0], advance="inferred: the cell width")
        else:
            native["advance"] = ("the box width: this layout's offsets and "
                                 "advance are not read yet")
        heights.append(h)
        glyphs.append(fontpair.Glyph(
            index=g.index, code=g.code, page=0, x=float(x), y=float(y),
            width=float(w), height=float(h), xoffset=xoffset,
            yoffset=yoffset, xadvance=advance, native=native))
    if not glyphs:
        raise ValueError("no glyph of this font has a box on the atlas")
    line = base = float(max(heights))
    native = {"base": "unmeasured: the box height stands in for the line",
              "ink": "alpha"}
    if crit:
        import struct
        count = 4 if font.glyphs[0].size == 32 else 5
        metrics = struct.unpack_from(font.endian + "%df" % count, font.blob, 8)
        if metrics[1] > 0:
            line = H / metrics[1]
            base = metrics[count - 2] * line
            native = {"ink": "alpha", "metrics": [float(m) for m in metrics],
                      "base": "the header's baseline fraction of the em"}
    if font.kind == "domfont" and dom_line > 0:
        line, base = float(dom_line), float(dom_base)
        native = {"ink": "alpha", "base": "mrBaseline", "line": "mrHeight"}
    if font.kind == "nekofont" and dom_line > 0:
        line, base = float(dom_line), float(dom_base)
        native = {"ink": "light",
                  "ink_why": "two of the three atlases draw white glyphs "
                             "inside a dark outline; the letter is the fill",
                  "base": "the header's baseline fraction times mrHeight "
                          "(correlated with the PS2 face-name fonts)",
                  "line": "mrHeight"}
    if font.kind == "fpsp":
        line, base = float(font.line), float(font.baseline)
        native = {"ink": "alpha", "line": "the header's cell height",
                  "base": "inferred: the row most capitals and digits end "
                          "on",
                  "bytes": "Windows-1252 (correlated)",
                  "missing_glyph_bytes": list(font.missing)}
    if font.kind == "fntm" and glyphs:
        bottoms = {}
        for g in glyphs:
            if g.code is not None and (0x30 <= g.code <= 0x39
                                       or 0x41 <= g.code <= 0x5A) and g.height:
                key = g.yoffset + g.height
                bottoms[key] = bottoms.get(key, 0) + 1
        line = float(max(g.yoffset + g.height for g in glyphs))
        base = float(max(bottoms, key=bottoms.get)) if bottoms else line
        native = {"ink": "alpha", "top_shift": fntm_shift,
                  "base": "inferred: the row most capitals and digits end on"}
    indexes = {g.index for g in glyphs}
    kernings = [fontpair.Kerning(a, b, float(k))
                for a, b, k in getattr(font, "kerning", ())
                if a in indexes and b in indexes]
    return fontpair.Font(
        face=str(fields.get("face", face)), size=int(round(line)),
        line_height=line, base=base, pages=[page], glyphs=glyphs,
        kernings=kernings, layout=font.kind, native=native,
        source=_source(font.blob))


def pair(font, name):
    """`{file name: bytes}`: the `.fnt`, its PNG pages and the sidecar."""
    from . import export
    return fontpair.write_pair(font, _safe(name), export.png_bytes)


def png_decode(data):
    """`(width, height, rgba)` of any PNG `codecs.png` reads."""
    from ..codecs import base as codec_base
    from ..codecs import png as _png              # noqa: F401 (registers)
    model = codec_base.get_codec("png").parse(bytes(data))
    return model.width, model.height, bytes(model.rgba())


def read(files):
    """`(Font, report lines)` from a pair's files, `{file name: bytes}`."""
    return fontpair.read_pair(files, png_decode)


def _ink(font):
    """Each glyph's coverage, `[(width, height, bytes)]` in glyph order.

    Alpha, unless the page is opaque everywhere (then luminance), or the
    layout says otherwise in `native["ink"]`: "light" for a light fill
    inside a dark outline (Legends DS), "darkness" for dark on light.
    No layout says so any more: Dominator's named faces did until
    2026-11-15, when their "grime in alpha" turned out to be a palette
    decoding defect (`codecs.bitmapfont.ps2_font_indexed`)."""
    planes = _planes(font)
    out = []
    for g in font.glyphs:
        page = font.pages[g.page]
        x0, y0, w, h = _cell(g, page)
        plane = planes[g.page]
        out.append((w, h, b"".join(
            bytes(plane[(y0 + row) * page.width + x0:
                        (y0 + row) * page.width + x0 + w])
            for row in range(h))))
    return out


def _cell_png(page, g, stretch=1, before=None, after=None, threshold=0):
    """The glyph's own pixels as a PNG, columns repeated `stretch` times.

    `before` and `after` are the cell's coverage as read and with its
    neighbors' slivers taken out (`_without_bleed`): a pixel that was taken
    out is made transparent, and so is the soft fringe beside it (a pixel
    under `threshold` touching one that was taken out), so the sliver does
    not ride along in the bitmap either.
    """
    from . import export
    x0, y0, w, h = _cell(g, page)
    clear = set()
    if before is not None and after is not None and before != after:
        gone = [i for i in range(w * h) if before[i] and not after[i]]
        clear.update(gone)
        for i in gone:
            x, y = i % w, i // w
            for nx in (x - 1, x, x + 1):
                for ny in (y - 1, y, y + 1):
                    if 0 <= nx < w and 0 <= ny < h \
                            and before[ny * w + nx] < threshold:
                        clear.add(ny * w + nx)
    rows = []
    for row in range(h):
        at = ((y0 + row) * page.width + x0) * 4
        line = page.rgba[at:at + w * 4]
        if clear:
            line = bytearray(line)
            for col in range(w):
                if row * w + col in clear:
                    line[col * 4:col * 4 + 4] = bytes(4)
            line = bytes(line)
        if stretch > 1:
            line = b"".join(line[i:i + 4] * stretch
                            for i in range(0, len(line), 4))
        rows.append(line)
    return export.png_bytes(w * stretch, h, b"".join(rows))


def _cell(g, page):
    x0, y0 = int(g.x), int(g.y)
    x1 = min(page.width, int(g.x + g.width + 0.999))
    y1 = min(page.height, int(g.y + g.height + 0.999))
    return x0, y0, max(0, x1 - x0), max(0, y1 - y0)


def _planes(font):
    """One coverage byte per pixel for each page (`_ink` says which)."""
    mode = font.native.get("ink", "alpha")
    out = []
    for page in font.pages:
        alpha = page.rgba[3::4]
        if mode == "alpha" and any(a != 255 for a in alpha):
            out.append(bytes(alpha))
            continue
        r, g, b = page.rgba[0::4], page.rgba[1::4], page.rgba[2::4]
        lum = bytes((299 * r[i] + 587 * g[i] + 114 * b[i] + 500) // 1000
                    for i in range(len(alpha)))
        if mode == "light":
            # A light fill inside a dark outline (Legends DS): the letter
            # is the fill. Alpha alone traced fill and outline as one blob.
            out.append(bytes(lum[i] * alpha[i] // 255
                             for i in range(len(alpha))))
        else:
            out.append(bytes(255 - v for v in lum) if mode == "darkness"
                       else lum)
    return out


def _enclosed(w, h, cov, threshold):
    """`(ink pixels, [(depth, [pixel indexes])])`: the enclosed regions.

    The empty pixels of a glyph fall into regions; the one that reaches the
    box's border is outside (depth 0), and a region on the far side of a
    stroke from a region of depth d has depth d + 1. In a glyph drawn as an
    outline the body is at depth 1 and a counter (the hole of an A) at
    depth 2, behind the inner outline. Every region of depth 1 or more is
    returned. Ink joins across corners, emptiness only across sides.
    """
    W, H = w + 2, h + 2                  # a border of empty pixels
    ink = bytearray(W * H)
    for y in range(h):
        for x in range(w):
            if cov[y * w + x] >= threshold:
                ink[(y + 1) * W + x + 1] = 1
    label = [-1] * (W * H)               # region or stroke id per pixel
    kinds, count = [], 0                 # kinds[id] = 1 for a stroke
    for start in range(W * H):
        if label[start] != -1:
            continue
        kind = ink[start]
        label[start] = count
        stack = [start]
        while stack:
            at = stack.pop()
            x, y = at % W, at // W
            steps = ((1, 0), (-1, 0), (0, 1), (0, -1))
            if kind:
                steps += ((1, 1), (1, -1), (-1, 1), (-1, -1))
            for dx, dy in steps:
                nx, ny = x + dx, y + dy
                if 0 <= nx < W and 0 <= ny < H:
                    n = ny * W + nx
                    if label[n] == -1 and ink[n] == kind:
                        label[n] = count
                        stack.append(n)
        kinds.append(kind)
        count += 1
    touching = [set() for _ in range(count)]
    for at in range(W * H):
        x, y = at % W, at // W
        for nx, ny in ((x + 1, y), (x, y + 1)):
            if nx < W and ny < H:
                a, b = label[at], label[ny * W + nx]
                if a != b:
                    touching[a].add(b)
                    touching[b].add(a)
    depth = {label[0]: 0}
    frontier = [label[0]]
    while frontier:
        nxt = []
        for region in frontier:
            for stroke in touching[region]:
                for other in touching[stroke]:
                    if not kinds[other] and other not in depth:
                        depth[other] = depth[region] + 1
                        nxt.append(other)
        frontier = nxt
    regions = {}
    for at in range(W * H):
        if not ink[at] and depth.get(label[at], 0):
            regions.setdefault(label[at], []).append(
                (at // W - 1) * w + at % W - 1)
    return sum(ink), [(depth[key], pixels)
                      for key, pixels in sorted(regions.items())]


def _outline_level(ink, threshold, peak):
    """The level to trace at: lower for a face drawn as an outline.

    Some faces are an outline around a faint or empty body (Burnout 1's
    SMFNTOF2, the unselected menu face). Their strokes are a pixel wide and
    antialiased, so wherever a stroke runs between two pixels neither
    reaches half the peak and the traced line breaks into dashes, which is
    the ragged wire seen in a hand test. Such a face is traced at a third of
    the peak, where the strokes hold together; it stays an outline, because
    that is what it is. (Filling it was tried the same day and withdrawn:
    on thin letters the inner and outer outlines touch, and no rule told
    the body from the counter.)

    A face is taken for outlined when, followed at a third of the peak, the
    pixels its strokes enclose (`_enclosed`) come to more than three
    quarters of the stroke pixels: in a solid face only the counters are
    enclosed, a small fraction of the ink. Measured on SMFNTOF2: 15,286
    enclosed to 11,490 of stroke.
    """
    low = max(1, peak // 3)
    strokes = enclosed = 0
    for w, h, cov in ink:
        if w and h:
            n, regions = _enclosed(w, h, cov, low)
            strokes += n
            enclosed += sum(len(pixels) for _depth, pixels in regions)
    if strokes and enclosed * 4 > strokes * 3:
        return low, True
    return threshold, False


def _without_bleed(font, ink, planes, threshold):
    """`ink` with each glyph's neighbors' ink taken out, and the count.

    Glyphs are packed close and their boxes are rectangles, so a box often
    takes in part of the glyph beside it: its soft edge, or, in a slanted
    face, a stroke that leans across the corner (Dominator's DIRTYERA,
    where a hand test saw strokes before b, 1, and 5). Thresholded, that
    becomes a mark the glyph never had.

    Each connected patch of ink on the page belongs to the glyph whose box
    holds the most of it. A glyph gives up, in the outline and the pixel
    font only, every patch of which another glyph's box holds strictly
    more: the neighbor's box holds its own stroke whole and this one holds
    a corner of it. A glyph's own parts are never given up, since no other
    box holds more of them, and two records that draw the same box keep
    everything, since neither holds more.

    Until later on 2026-11-15 this looked only at thin strips against a
    box's sides, which misses ink that enters at a corner.
    """
    labels = []
    for page, plane in zip(font.pages, planes):
        W, H = page.width, page.height
        label = [0] * (W * H)
        count = 0
        for start in range(W * H):
            if label[start] or plane[start] < threshold:
                continue
            count += 1
            label[start] = count
            stack = [start]
            while stack:
                at = stack.pop()
                x, y = at % W, at // W
                for ny in (y - 1, y, y + 1):
                    if not 0 <= ny < H:
                        continue
                    for nx in (x - 1, x, x + 1):
                        if 0 <= nx < W:
                            n = ny * W + nx
                            if not label[n] and plane[n] >= threshold:
                                label[n] = count
                                stack.append(n)
        # The soft fringe around a patch (pixels with some coverage, under
        # the threshold) goes with the patch it touches, two pixels deep,
        # so a neighbor's faint edge leaves with the neighbor.
        for _pass in range(2):
            grown = {}
            for at in range(W * H):
                if label[at] or not plane[at]:
                    continue
                x, y = at % W, at // W
                for ny in (y - 1, y, y + 1):
                    if 0 <= ny < H and at not in grown:
                        for nx in (x - 1, x, x + 1):
                            if 0 <= nx < W and label[ny * W + nx]:
                                grown[at] = label[ny * W + nx]
                                break
            for at, patch in grown.items():
                label[at] = patch
        labels.append(label)
    held, best = [], [dict() for _ in font.pages]
    for g, (w, h, _cov) in zip(font.glyphs, ink):
        mine = {}
        if w and h:
            page = font.pages[g.page]
            x0, y0, _w, _h = _cell(g, page)
            label = labels[g.page]
            for row in range(h):
                at = (y0 + row) * page.width + x0
                for patch in label[at:at + w]:
                    if patch:
                        mine[patch] = mine.get(patch, 0) + 1
            top = best[g.page]
            for patch, n in mine.items():
                if n > top.get(patch, 0):
                    top[patch] = n
        held.append(mine)
    out, dropped = [], 0
    for g, (w, h, cov), mine in zip(font.glyphs, ink, held):
        lost = {patch for patch, n in mine.items()
                if n < best[g.page][patch]}
        if lost:
            page = font.pages[g.page]
            x0, y0, _w, _h = _cell(g, page)
            label = labels[g.page]
            cov = bytearray(cov)
            for row in range(h):
                at = (y0 + row) * page.width + x0
                for col in range(w):
                    if label[at + col] in lost:
                        cov[row * w + col] = 0
            cov = bytes(cov)
            dropped += len(lost)
        out.append((w, h, cov))
    return out, dropped


def truetype(font, threshold=None, smooth=None, pixels=False):
    """`(ttf bytes, report)`: every glyph's pixels traced as outlines.

    A convenience, one way. A pixel is ink at or above `threshold`; left
    unset, that is half of the strongest coverage in the font, because the
    atlases do not agree on what full ink is (a PS2 font's alpha stops at
    about half scale). Offsets and the advance are rounded to whole pixels.

    `smooth` picks the tracer. Left unset it is decided by the font: where
    at least a tenth of the pixels that carry any ink sit strictly between
    a fifth and four fifths of the peak, the bitmap is antialiased and is
    traced along its half-coverage line (`ttfwrite._smooth_contours`); a
    font drawn in hard pixels, or shaded in fewer than eight tones, keeps
    its squares. The report says which, how many neighbor slivers were left
    out (`_without_bleed`), and whether the face is an outline, traced at
    a lower level so its thin strokes hold (`_outline_level`).

    The em is exactly the line height in pixels, so at `pixels_per_em`
    pixels (the report's figure; three quarters of that in points on a
    96 dpi screen) one bitmap pixel is one screen pixel: the size the font
    was drawn for. With `pixels`, each glyph's own pixels, colors and
    transparency included, go into the file as a color bitmap strike at
    that size (`ttfwrite`, tables CBDT and CBLC) beside the outlines. A
    renderer that draws color fonts shows the game's pixels exactly at
    that size and scales them at others; one that does not falls back on
    the outlines. A color strike keeps its own colors: it does not take
    the text color, so a face stored as white coverage draws white.
    """
    from . import ttfwrite
    font.check()
    ink = _ink(font)
    peak = max((max(c) for _w, _h, c in ink if c), default=255)
    auto_level = threshold is None
    if auto_level:
        threshold = max(1, (peak + 1) // 2)
    if smooth is None:
        some = soft = 0
        levels = set()
        for _w, _h, cov in ink:
            for v in cov:
                if v:
                    some += 1
                    soft += peak <= v * 5 <= peak * 4
                    levels.add(v)
        # Antialiasing is many levels; a pixel face shaded with three or
        # four tones (Legends DS) is still a pixel face.
        smooth = bool(some) and soft * 10 >= some and len(levels) >= 8
    if auto_level:
        threshold, outlined = _outline_level(ink, threshold, peak)
    else:
        outlined = False
    raw = ink
    ink, slivers = _without_bleed(font, ink, _planes(font), threshold)
    cells = {g.index: (a[2], b[2]) for g, a, b in zip(font.glyphs, raw, ink)}
    # An atlas stored squeezed is drawn wide (`from_b1`): the outline is
    # what a player sees, so it is stretched across. Whole factors only.
    stretch = font.native.get("x_stretch", 1) if isinstance(
        font.native, dict) else 1
    stretch = int(stretch) if stretch in (2, 3, 4) else 1
    glyphs = []
    for g, (w, h, cov) in zip(font.glyphs, ink):
        made = ttfwrite.Glyph(
            g.code, w, h, cov, int(round(g.xoffset * stretch)),
            int(round(g.yoffset)),
            max(0, int(round(g.xadvance * stretch))), xscale=stretch)
        if pixels and w and h:
            made.png = _cell_png(font.pages[g.page], g, stretch,
                                 cells[g.index][0], cells[g.index][1],
                                 threshold)
        glyphs.append(made)
    # Text bytes that share a glyph (Legends DS draws its capitals for
    # lower case): the outline is repeated under each further character,
    # so typing either one shows it.
    for g, (w, h, cov) in list(zip(font.glyphs, ink)):
        for byte in (g.native.get("bytes") or [])[1:]:
            try:
                code = ord(bytes([byte]).decode("cp1252"))
            except (UnicodeDecodeError, ValueError, TypeError):
                continue
            made = ttfwrite.Glyph(
                code, w, h, cov, int(round(g.xoffset * stretch)),
                int(round(g.yoffset)),
                max(0, int(round(g.xadvance * stretch))), xscale=stretch)
            if pixels and w and h:
                made.png = _cell_png(font.pages[g.page], g, stretch,
                                     cells[g.index][0], cells[g.index][1],
                                     threshold)
            glyphs.append(made)
    codes = {g.index: g.code for g in font.glyphs}
    kerning = [(codes[k.first], codes[k.second],
                int(round(k.amount * stretch)))
               for k in font.kernings
               if codes.get(k.first) is not None
               and codes.get(k.second) is not None and round(k.amount)]
    line = max(1, int(round(font.line_height)))
    data, report = ttfwrite.build_report(
        font.face or "Bitmap Font", glyphs, line,
        max(0, min(line, int(round(font.base)))),
        kerning=kerning, threshold=threshold, smooth=smooth,
        units_per_pixel=max(1, 1024 // line))
    report["traced"] = "half-coverage line" if smooth else "pixel squares"
    report["neighbor_slivers_left_out"] = slivers
    report["outlined_face"] = outlined
    report["pixels_per_em"] = line
    report["color_strike"] = bool(pixels) and "color_strike_ppem" in report
    return data, report
