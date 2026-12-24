"""
srcsdk.tools.fontexport — a game's bitmap font as an editable pair.

    python -m srcsdk.tools.fontexport <font file> <outdir> [--ttf]
    python -m srcsdk.tools.fontexport <B2 executable> <outdir> --atlas <global.dic>
    python -m srcsdk.tools.fontexport <font8x16.raw> <outdir> --arm9 <arm9.bin> --region ntsc-u

Writes, per font, an AngelCode BMFont text `.fnt`, its PNG atlas, and a
`.srcfont.json` sidecar holding what BMFont cannot say (`model.fontpair`).
`--ttf` adds two TrueType files, one-way conveniences: `<name>.ttf`, traced
outlines that take any size and color, and `<name>-pixels.ttf`, the same
with the game's own pixels inside as a color bitmap strike, exact at the
size the font was drawn for (the output names it).

Which inputs a layout needs, because the games do not keep a font in one place:

* Burnout 1 `.fnt`, Criterion's `4.1v` fonts, Dominator's named faces, and
  EA's `FntM`: the one file; it holds the table and the atlas.
* Burnout 2: the table is in the executable and the pixels are the `impact` or
  `impact2` texture of the front end's dictionary, so both are named. One pair
  per table found.
* Legends DS `font8x16.raw`: the sheet, and, for character codes, the ARM9
  binary whose 256-byte lookup says which cell a text byte draws. Without it
  the cells are exported numbered and unmapped, and the output says so.
  Since 2026-11-15 `--region` may be left out: it is read off the ARM9
  (`model.dsfontimport.lookup_at`).
* Added 2026-11-15, through one hook (`model.fontexchange_more`): Burnout 2
  Xbox and GameCube retail executables alone (they carry their atlas); the
  Burnout 2 NTSC-J executable with `--atlas`, which adds its own Japanese
  font on the dictionary's `japFont`; Burnout 3 executables (every font is
  compiled in; NTSC-J also needs `--atlas DATA/FRONTEND.TXD`) and Revenge
  Xbox executables, alone; and Legends DS `smallfont.chr` (with `--arm9`
  for characters), `bigfont.chr`, `ig_big_font.chr` and
  `ig_small_font.chr` (the last three unmapped).
* Added 2026-11-15 (second pass): the Sony `FPSP` font of the Legends PSP
  demo disc and Dominator PSP's font arenas (`Frontend/*Font.arena`), each
  the one file; Legends PSP's `BOOT.BIN` with `--atlas
  PSP_GAME/USRDIR/data/Frontend.txd` (six of its seven fonts carry their
  atlas; the seventh's is in no held file, and the notes say so). A
  Criterion glyph table with no atlas (Burnout 2 NTSC-J's `JAPFONT.BIN`)
  takes `--atlas` too, and without one is refused by saying what it lacks.
  A plain-text file met among fonts is reported as `NoFontInside`, not as
  a font that failed.

This module exports; nothing here writes a native font. Nothing is
overwritten unless `--force`.

Stdlib-only apart from the SDK.
"""
import argparse
import os
import sys

from ..codecs import base as codec_base
from ..core import atomicwrite
from ..model import b2font, fontexchange, fontexchange_more
from ..core.counts import counted, plural

#: Where the menu text drawer's lookup sits in the ARM9 binary (RAM address
#: minus 0x02000000), per region. Measured 2026-11-13; `tests/test_dsfonts`.
DS_LOOKUP_AT = {"ntsc-u": 0x85918, "pal": 0x85938}

#: First bytes of a TrueType or OpenType font file.
OUTLINE_MAGICS = (b"\x00\x01\x00\x00", b"OTTO", b"true", b"ttcf")

READER_KINDS = ("critfont", "domfont", "fntm", "fpspfont")
ATLAS_LABELS = ("impact", "impact2")


class NotAFont(ValueError):
    """The file is not a font layout this exporter converts; the message
    says what it is or what else is needed."""


class NoFontInside(NotAFont):
    """Added 2026-11-15: the file holds no font at all (text, a list, a
    configuration), so there is nothing to refuse; a caller that sorts
    outcomes can tell it from a font that did not convert."""


def _text_verdict(path, blob):
    """The sentence for a plain-text file met where fonts are."""
    text = bytes(blob[:4096]).decode("latin-1")
    lines = bytes(blob).count(b"\n") + 1
    if "#if 0" in text and "required to do builds for release" in text:
        what = ("C source kept out of the build by '#if 0' (a fingerprint "
                "string and EA's online privacy-policy text), with no glyph "
                "table and no pixels")
    else:
        what = "%d %s of text, with no glyph table and no pixels" % (
            lines, "line" if lines == 1 else "lines")
    return NoFontInside("not a font: %s is plain text, %s"
                        % (os.path.basename(path), what))


def _read(path):
    with open(path, "rb") as handle:
        return handle.read()


def _tracks(path, blob):
    codec = codec_base.identify(path, blob)
    if codec is None:
        return None, None, []
    obj = codec.parse(blob, codec_base.Context(source=path))
    tracks = [t for t in codec.previews(obj).get("image", [])
              if getattr(t, "viewable", False)]
    return codec, obj, tracks


def _face(path):
    return os.path.splitext(os.path.basename(path))[0]


def _b2(path, blob, atlas):
    tables = b2font.find(blob)
    if not tables:
        return None
    if not atlas:
        raise NotAFont(
            "this executable holds %s; %s pixels "
            "are in the front end's dictionary: name it with --atlas "
            "(frontend/global.dic)"
            % (counted(len(tables), "Burnout 2 font table"),
               plural(len(tables), "its", "their")))
    _codec, _obj, tracks = _tracks(atlas, _read(atlas))
    picked = [t for t in tracks if t.label.lower() in ATLAS_LABELS]
    if not picked:
        raise NotAFont("no impact or impact2 texture decoded from the atlas "
                       "file, so there are no pixels for the table")
    track = picked[0]
    fonts = []
    for n, table in enumerate(tables):
        face = "%s-%d" % (track.label.lower(), n)
        fonts.append((face, fontexchange.from_b2(table, track, face, blob)))
    return fonts


def convert(path, atlas=None, arm9=None, region=None):
    """`[(name, model.fontpair.Font)]` for one input file."""
    blob = _read(path)
    if arm9 and region is None:
        # Added 2026-11-15: the region is read off the ARM9 itself, where
        # only one of the two offsets holds the lookup's signature
        # (`model.dsfontimport.lookup_at`).
        from ..model import dsfontimport, fontimport
        try:
            region = dsfontimport.lookup_at(_read(arm9))[1]
        except fontimport.FontRefused as exc:
            raise NotAFont(str(exc))
    # The hook (2026-11-15): layouts `model.fontexchange_more` converts;
    # None leaves the file to the code below, unchanged.
    if arm9 and region not in DS_LOOKUP_AT:
        raise NotAFont("--arm9 needs --region: %s"
                       % ", ".join(sorted(DS_LOOKUP_AT)))
    lookup = (_read(arm9)[DS_LOOKUP_AT[region]:DS_LOOKUP_AT[region] + 256]
              if arm9 else None)
    fonts = fontexchange_more.convert(path, blob, atlas, lookup)
    if fonts is not None:
        return fonts
    fonts = _b2(path, blob, atlas)
    if fonts is not None:
        return fonts
    codec, obj, tracks = _tracks(path, blob)
    if codec is None:
        raise NotAFont("no reader recognizes this file")
    face = _face(path)
    if codec.name == "b1font":
        if not tracks:
            raise NotAFont("the font's atlas did not decode")
        return [(face, fontexchange.from_b1(obj, tracks[0],
                                            os.path.basename(path)))]
    if codec.name == "plaintext":
        raise _text_verdict(path, blob)
    if codec.name == "arena":
        # Added 2026-11-15: Dominator PSP's font arenas.
        if obj.kind != "font":
            raise NotAFont("this arena is an APT front-end screen, not a font")
        if obj.font is None or not tracks:
            raise NotAFont("this font arena's body did not read: %s"
                           % (obj.font_error or "its atlas did not decode"))
        return [(face, fontexchange.from_reader(obj.font, tracks[0], face))]
    if codec.name == "critfont" and not obj.atlas:
        # Added 2026-11-15: say what is missing rather than that something
        # failed to decode. With `--atlas`, the dictionary texture whose ink
        # the boxes hold is taken, as for the fonts compiled into
        # executables (`model.fontexchange_more.pick_atlas`).
        import struct
        m0, m1 = struct.unpack_from(obj.endian + "2f", obj.blob, 8)
        if atlas:
            try:
                track = fontexchange_more.pick_atlas(
                    obj, fontexchange_more._dictionary(atlas))
            except ValueError as exc:
                raise NotAFont("this font's glyph table carries no atlas, and "
                               "%s" % exc)
            return [(face, fontexchange.from_reader(obj, track, face))]
        raise NotAFont(
            "this file is a glyph table only (%d %s; its atlas offset is 0): "
            "the pixels are a texture stored elsewhere, %s; name a "
            "dictionary that holds it with --atlas"
            % (len(obj.glyphs), "glyph" if len(obj.glyphs) == 1 else
               "glyphs", "whose height over width the header gives "
               "as %g" % (m1 / m0) if m0 > 0 and m1 > 0 else
               "of a shape the header does not state"))
    if codec.name in READER_KINDS:
        if not tracks:
            raise NotAFont("the font's atlas did not decode")
        return [(face, fontexchange.from_reader(obj, tracks[0], face))]
    if getattr(obj, "kind", "") == "font sheet":
        if face.lower() != "font8x16":
            raise NotAFont(
                "this sheet's cell layout is not decoded; only font8x16.raw "
                "is exported (capability gap, not a property of the file)")
        lookup = None
        if arm9:
            if region not in DS_LOOKUP_AT:
                raise NotAFont("--arm9 needs --region: %s"
                               % ", ".join(sorted(DS_LOOKUP_AT)))
            at = DS_LOOKUP_AT[region]
            lookup = _read(arm9)[at:at + 256]
        return [(face, fontexchange.from_ds_sheet(blob, tracks[0], lookup,
                                                  face))]
    raise NotAFont("%s is not a font layout this exporter converts"
                   % getattr(codec, "title", codec.name))


def arena_holds_font(blob):
    """Whether `blob` is a Neko arena holding a font this exporter converts:
    the codec reads it as a font arena and its body reads, which is what
    `convert` asks before exporting one. A door (added 2026-12-11) for
    callers that do not read a codec themselves (`srcexplorer.adapter`,
    rule 3 of `explorer/test_zz_guard`)."""
    import struct
    from ..codecs import arena
    try:
        got = arena.parse_arena(blob)
    except (ValueError, IndexError, struct.error):
        return False
    return got.kind == "font" and got.font is not None


def criterion_file_atlas(blob):
    """What a Criterion font file says of its atlas: `""` when `blob` is
    not one (its first bytes are not a Criterion tag), `"atlas"` when it
    states its atlas, `"table-only"` when its atlas offset is 0 (the pixels
    are a texture of a dictionary; `convert` asks for one), `"unreadable"`
    when its records do not read. A door (added 2026-12-11) for callers that
    do not read a codec themselves."""
    from ..codecs import bitmapfont
    if bytes(blob[:4]) not in bitmapfont.CRIT_TAGS:
        return ""
    try:
        own = bitmapfont.parse_crit(blob)
    except bitmapfont.REFUSED:
        return "unreadable"
    return "atlas" if own.atlas else "table-only"


def _count_note(name, total, mapped, layout):
    """The note naming a font's glyphs, worded for its counts (2026-12-11;
    until then "%s: %d glyph(s), %d with a character (%s)")."""
    if total == 0:
        return "%s has no glyphs (%s)." % (name, layout)
    if total == 1:
        return "%s has 1 glyph, %s a character (%s)." % (
            name, "with" if mapped else "without", layout)
    if mapped == total:
        some = "all with a character"
    elif mapped == 0:
        some = "none with a character"
    else:
        some = "%d of them with a character" % mapped
    return "%s has %d glyphs, %s (%s)." % (name, total, some, layout)


def _untypable_note(name, count):
    """The note for glyphs the TrueType file cannot type, worded for the
    count (2026-12-11; until then "%s.ttf: %d glyph(s) have no character
    and cannot be typed")."""
    if count == 1:
        return "In %s.ttf, 1 glyph has no character and cannot be typed." \
            % name
    return ("In %s.ttf, %d glyphs have no character and cannot be typed."
            % (name, count))


def build(path, outdir, atlas=None, arm9=None, region=None, ttf=False,
          force=False):
    """Write the pair(s); return `[(file name, bytes written)]` and notes.

    A file that is already a TrueType or OpenType font (Revenge PS2 ships
    two) is copied out under its own name, unchanged, and the notes say
    that nothing was converted: there is no bitmap to pair. Decision,
    2026-11-15; `convert` still refuses it, because it yields no pair.
    """
    blob = _read(path)
    if blob[:4] in OUTLINE_MAGICS and len(blob) > 12:
        name = os.path.basename(path)
        os.makedirs(outdir, exist_ok=True)
        target = os.path.join(outdir, name)
        if os.path.exists(target) and not force:
            raise FileExistsError("already there, and --force was not "
                                  "given: %s" % name)
        atomicwrite.write_bytes(target, blob, sync=False)
        return [(name, len(blob))], [
            "%s: already a TrueType or OpenType font; copied as it is, no "
            "conversion needed" % name]
    fonts = convert(path, atlas=atlas, arm9=arm9, region=region)
    # A left-out font's sentence starts with a capital in the notes
    # (2026-12-11); `model.fontexchange_more` writes it to follow a colon.
    files, notes = {}, [s[:1].upper() + s[1:]
                        for s in getattr(fonts, "skipped", ())]
    for name, font in fonts:
        made = fontexchange.pair(font, name)
        if ttf:
            data, report = fontexchange.truetype(font)
            made[fontexchange._safe(name) + ".ttf"] = data
            px = report["pixels_per_em"]
            size = "%d px (%g pt on a 96 dpi screen)" % (px, px * 0.75)
            notes.append("%s.ttf: outlines, %s; drawn for %s"
                         % (name, "traced along the antialiased edge"
                            if report["traced"] == "half-coverage line"
                            else "one square per pixel", size))
            exact, said = fontexchange.truetype(font, pixels=True)
            if said["color_strike"]:
                made[fontexchange._safe(name) + "-pixels.ttf"] = exact
                notes.append(
                    "%s-pixels.ttf: the game's own pixels as a color bitmap "
                    "font; exact at %s, scaled at any other size, and it "
                    "keeps its own colors instead of the text color"
                    % (name, size))
            else:
                notes.append("%s: no pixel font written (a glyph or the "
                             "line is over 255 pixels, more than the bitmap "
                             "format holds)" % name)
            unmapped = len(report.get("unmapped_glyph_indexes", ()))
            if unmapped:
                notes.append(_untypable_note(name, unmapped))
        mapped = sum(1 for g in font.glyphs if g.code is not None)
        notes.append(_count_note(name, len(font.glyphs), mapped,
                                 font.layout))
        for key in made:
            if key in files:
                raise ValueError("two fonts would write %s" % key)
        files.update(made)
    os.makedirs(outdir, exist_ok=True)
    present = [n for n in files if os.path.exists(os.path.join(outdir, n))]
    if present and not force:
        raise FileExistsError("already there, and --force was not given: %s"
                              % ", ".join(sorted(present)))
    written = []
    for name in sorted(files):
        atomicwrite.write_bytes(os.path.join(outdir, name), files[name],
                                sync=False)
        written.append((name, len(files[name])))
    return written, notes


def main(argv=None):
    ap = argparse.ArgumentParser(
        prog="python -m srcsdk.tools.fontexport",
        description="Export a game's bitmap font as a BMFont pair.")
    ap.add_argument("file")
    ap.add_argument("outdir")
    ap.add_argument("--atlas", help="Burnout 2: the front end's dictionary")
    ap.add_argument("--arm9", help="Legends DS: the ARM9 binary")
    ap.add_argument("--region", choices=sorted(DS_LOOKUP_AT))
    ap.add_argument("--ttf", action="store_true",
                    help="also write a pixel-traced TrueType file")
    ap.add_argument("--force", action="store_true")
    args = ap.parse_args(argv)
    try:
        written, notes = build(args.file, args.outdir, atlas=args.atlas,
                               arm9=args.arm9, region=args.region,
                               ttf=args.ttf, force=args.force)
    except Exception as exc:    # a refusal is a sentence, never a traceback
        print("not exported: %s" % exc, file=sys.stderr)
        return 1
    for name, size in written:
        print("%s  %d bytes" % (name, size))
    for note in notes:
        print(note)
    return 0


if __name__ == "__main__":
    sys.exit(main())
