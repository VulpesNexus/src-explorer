"""
srcsdk.codecs.dscontainer — Burnout Legends DS: the two LZSS containers, and
the tile, palette and bitmap data inside them.

`[DS] Burnout Legends` is a port with its own file formats (see the `.eff`
entry of `core.formats`). Its `game_data` tree holds two compressed containers
and a handful of raw graphics files; this module reads all of them.

**The LZSS.** Classic Okumura LZSS: a 4,096-byte ring started at 4,078 and
pre-filled with 0x20, a flag byte per eight items read low bit first (1 = a
literal byte, 0 = a two-byte pair), a pair being `pos = b0 | (b1 & 0xF0) << 4`
and `len = (b1 & 0x0F) + 3`. The algorithm was a community tool's claim
(`BLegendsDS.bms`, recorded in `core.formats`); it is measured here.

* **The fill byte is 0x20, inferred.** 26 of the 606 NTSC-U `0x87654321`
  containers read ring positions nothing has written yet, so the fill byte
  changes their output. Filled with 0x20 the bytes it produces continue their
  neighbors (`poriv.bg`: `26 26 .. 20 26 | 20 20 20 20 20 26 20 ..`, pixel
  indices already using 0x20 on both sides); filled with 0x00 they insert
  zeros into runs of 0x20 and 0x26. Every one of the 26 reads the same way.
* **`0x87654321` container** (1,212 files; `.eff .4x4 .ttx .bg .nbg .lst .mut
  .nob .nds`): `u32 magic, u32 packed size, u32 unpacked size`, then the LZSS
  stream. `12 + packed == file size` and the stream decodes to exactly the
  unpacked size, consuming exactly the packed bytes, on 1,212 of 1,212
  (observed with this module, `test_dscontainer`).
* **`0x12345678` container** (66 files; `.chr` 36, `.map` 30): `u32 magic,
  u32 packed size`, then the stream. **No unpacked size is stored.** The file
  is exactly `8 + packed` (36 of 36 `.chr`, 6 of 30 `.map`) or that rounded
  up to four bytes with `00`/`CC` filler (the other 24 `.map`), observed on
  66 of 66; the catalog's "overshooting by 9-11 bytes" for `.map` is
  superseded -- the overshoot is 1-3 bytes, an alignment. Because nothing states the
  output length, the decode runs until the packed bytes are used up, and on
  the `.map` files the last flag byte's unused bits decode up to 15 bytes past
  the end of the tile map; those bytes are carried and labeled, not read.

**What is decoded, and the evidence for each layout:**

=============  ==========================================================  =========
payload        layout                                                      grade
=============  ==========================================================  =========
`.nds`         `u16 width, u16 height`, then width x height BGR555 pixels  observed
               (256 x 192, one DS screen; bit 15 is not used to render)
`.bg`          256 BGR555 colors, then 768 8x8 tiles at 8 bpp in rows of  inferred
               32: one 256 x 192 screen
`.nbg`         256 colors, then four 64 x 64 blocks of 8x8 tiles at 8 bpp  decoded
               side by side: half of a 256 x 128 sky panorama. ARM9
               0200BF74 loads them as 64 x 64 sprites, `_0` over `_1`,
               both in the colors of `_1`
`.nob`         the ground of a track, per map cell (`model.dstrack`)       decoded
`.mut`         the texture coordinates of `l1.lst` that change             decoded
               (`model.dstrack`)
`.ttx`         8-byte head (`01 00`, `u16 256`, `00 00 CC CC`), 256       inferred
               colors, then 256 x 256 linear 8 bpp: the car texture page
`.chr`         256 colors, then 8x8 tiles at 8 or 4 bpp                    inferred
`.map`         a 180-byte head (unmeasured), then 32 x 24 or 32 x 32 DS   inferred
               text-BG map entries (tile | hflip << 10 | vflip << 11 |
               palette << 12)
=============  ==========================================================  =========

The inferred layouts rest on renders checked by eye (the `.bg` and `.ttx`
renders are recognizable screens and car liveries) plus a measure a wrong
layout fails: adjacent-pixel smoothness is lower for the chosen arrangement
than for the alternatives on every file (`test_dscontainer` holds the `.bg`
case). The `.chr` bit depth is chosen per file by the same kind of measure
(how often neighboring pixels repeat, read as bytes versus nibbles); the
overlay maps' tile indices reach 257 while their `.chr` holds 129 tiles at
8 bpp and 258 at 4 bpp, an independent witness for 4 bpp there.

**Geometry:** `.eff` and `.lst` contain packed DS GXFIFO command lists.
Bounded contiguous .lst directories retain repeated BEGIN groups and process
END as a compatibility command. Structural BEGIN/END scanning remains for
.eff, whose placement, matrices and material binding remain unmeasured.
A .lst scene binds each triangle to the page its authored TEXIMAGE_PARAM
selects, with palette register 0 and page-normalized authored UVs
(`model.dslistgeometry.world_page_scene`); track l1.lst records share one
world frame. That rule reproduces every displayed world polygon of the
native DS219, DS203 and DS198 frames under one clip matrix per frame,
except UV-scrolled records (DS203: 10 quads, positions exact).
`.4x4` is texture data: the measured 4096-block layout is decoded by
`model.ds4x4` as a 256-square page, corroborated by the paired car.ttx.
Additional authored atlas pages use same-stem list texture parameters via
tools.dspages; unknown shapes remain diagnostic. The `.map` head's 180 bytes are unmeasured.
`.nob` and `.mut` hold no lists. Until 2026-12-23 `.nob` was taken for a far
level of detail: nothing draws it, and the height under a wheel is read from it.

**Raw graphics files** (no container): `.char` (4 bpp tiles, 512 bytes),
`.plt` (16 colors), `.pag` (256 colors), and the overlay `.chr` files stored
without the container (palette + 4 bpp tiles). `compose_screen()` draws a
`.map` with the tiles of its `.chr`, which a codec cannot do on its own
because they are two files.

Drill (2026-10-23, in memory): `FILL` set to 0x00 -- `test_dscontainer`'s
`test_fill_byte_continues_neighbors` went red on `poriv.bg` (the decoded run
`26 26 26 26 26 26 20 26 00 00 00 00 00 26 ..` at +635) and is green with
0x20.

Read-only; stdlib only.
"""
import struct

from .base import Codec, DECLARED, Match, register
from ..core import locator as locator_mod
from ..core import outline, preview, provenance
from ..core import spans as spans_mod
from ..core.outline import OutlineNode
from ..model import dsgeometry, dslistgeometry, dstrack
from ..model.mesh import Scene
from ..validate.framework import Checker

MAGIC_PACKED = b"\x21\x43\x65\x87"      # u32 0x87654321
MAGIC_CHR = b"\x78\x56\x34\x12"         # u32 0x12345678

RING = 4096
MAX_MATCH = 18
THRESHOLD = 2
FILL = 0x20
START = RING - MAX_MATCH

SCREEN_W, SCREEN_H = 256, 192
PALETTE_BYTES = 512
TILE8, TILE4 = 64, 32
MAP_HEAD = 180
MAP_ROW = 64                             # 32 entries x 2 bytes
TTX_HEAD = 8
TTX_SIZE = TTX_HEAD + PALETTE_BYTES + 256 * 256
BG_SIZE = PALETTE_BYTES + SCREEN_W * SCREEN_H
NBG_SIZE = PALETTE_BYTES + 4 * 64 * 64

ROLE_BY_EXT = {
    ".eff": "effects", ".4x4": "4x4 compressed texture", ".ttx": "texture page",
    ".bg": "menu background", ".nbg": "sky panorama", ".lst": "level set",
    ".mut": "changing texture coordinates", ".nob": "ground (collision)",
    ".nds": "full-screen bitmap", ".chr": "tiles", ".map": "tile map",
}

CLAIMS = (
    provenance.Claim(
        "dscontainer.lzss",
        "Okumura LZSS: 4,096-byte ring from 4,078, fill 0x20, flag bit 1 = "
        "literal, pair = 12-bit position and 4-bit length + 3.",
        provenance.SUP, ("Legends DS",),
        "1,212 of 1,212 0x87654321 containers decode to exactly their stated "
        "size and consume exactly their packed bytes; the fill byte is "
        "inferred from the 26 files that read unwritten ring positions.",
        "python -m unittest srcsdk.tests.test_dscontainer",
        witnesses=(provenance.COMMUNITY, provenance.REVERSED)),
    provenance.Claim(
        "dscontainer.packed",
        "0x87654321 container: magic, packed size, unpacked size, LZSS.",
        provenance.OBS, ("Legends DS",),
        "12 + packed == file size on 1,212 of 1,212.",
        "python -m unittest srcsdk.tests.test_dscontainer",
        witnesses=(provenance.REVERSED,)),
    provenance.Claim(
        "dscontainer.chr",
        "0x12345678 container: magic, packed size, LZSS; the file is padded "
        "to four bytes; no unpacked size.",
        provenance.OBS, ("Legends DS",),
        "8 + packed rounded up to 4 == file size on 66 of 66.",
        "python -m unittest srcsdk.tests.test_dscontainer",
        witnesses=(provenance.REVERSED,)),
    provenance.Claim(
        "dscontainer.screen",
        "Screen payloads: .nds is u16 w, u16 h, BGR555 pixels; .bg is a "
        "256-color palette and 32 x 24 8-bpp tiles; .nbg is a palette and "
        "four 64 x 64 8-bpp tile blocks; .ttx is an 8-byte head, a palette "
        "and 256 x 256 linear 8-bpp pixels.",
        provenance.INF, ("Legends DS",),
        "Sizes hold on every file of each extension; renders checked by eye "
        "and by adjacent-pixel smoothness against alternative layouts. The "
        ".nbg blocks are the 64 x 64 sprites of ARM9 0200BF74.",
        "python -m unittest srcsdk.tests.test_dscontainer",
        witnesses=(provenance.REVERSED,)),
    provenance.Claim(
        "dscontainer.map",
        "Tile maps: 180-byte head (unmeasured), then 32-wide rows of DS "
        "text-BG entries.",
        provenance.INF, ("Legends DS",),
        "Decoded length minus 180 is 1,536 or 2,048 bytes (24 or 32 rows) on "
        "every .map, give or take the trailing bytes of the last flag byte; "
        "rendering with the sibling .chr produces a coherent picture.",
        "python -m unittest srcsdk.tests.test_dscontainer",
        witnesses=(provenance.REVERSED,)),
    provenance.Claim(
        "dscontainer.gxfifo",
        "Legends DS .eff and .lst payloads contain packed four-command "
        "DS geometry FIFO lists, with BEGIN/END and fixed-point vertices.",
        provenance.INF, ("Legends DS",),
        "Complete bounded BEGIN/END lists in every held .eff and .lst "
        "payload; .4x4, .mut and .nob hold none. "
        "Command layout follows DS geometry-engine documentation.",
        "python -m unittest srcsdk.tests.test_dsgeometry",
        witnesses=(provenance.OFFICIAL, provenance.REVERSED)),
    provenance.Claim(
        "dscontainer.worldcontext",
        "A Legends DS .lst triangle wears the page its authored TEXIMAGE_PARAM "
        "selects at polygon completion, with palette register 0 and authored "
        "UVs; track l1.lst records share one world frame.",
        provenance.SUP, ("Legends DS",),
        "Three native frames of the NTSC-U interstate track: 993 of 993, 968 "
        "of 978 (10 UV-scrolled quads, positions exact), and 90 of 90 displayed "
        "world polygons under one clip matrix per frame; altered UV, palette, "
        "page and matrix reject every one. 13 held lists: no matrix or palette "
        "command; ARM9 world path writes palette 0. First-frame incoming "
        "palette is inferred, not witnessed.",
        "python -m unittest srcsdk.tests.test_dslistgeometry",
        witnesses=(provenance.BURNOUT, provenance.REVERSED, provenance.INFERENCE)),
    provenance.Claim(
        "dscontainer.ground",
        "A Legends DS .nob is the ground of a track: one record per map cell, "
        "vertices with the road's baked light, and faces with a surface kind.",
        provenance.OBS, ("Legends DS",),
        "3,684 of 3,684 records and 70,263 of 70,263 faces of the 12 tracks "
        "fit their offsets, and every byte is owned; ARM9 02036680 reads the "
        "height under a wheel from it and nothing draws it.",
        "python -m unittest srcsdk.tests.test_dstrack",
        witnesses=(provenance.BURNOUT, provenance.REVERSED)),
    provenance.Claim(
        "dscontainer.changes",
        "A Legends DS .mut lists the TEXCOORD words of l1.lst the game "
        "scrolls or sets to zero, with the case each row is for.",
        provenance.OBS, ("Legends DS",),
        "18,146 of 18,146 offsets are TEXCOORD words of the l1.lst beside it; "
        "the cases are the switch at ARM9 02033EE4.",
        "python -m unittest srcsdk.tests.test_dstrack",
        witnesses=(provenance.BURNOUT, provenance.REVERSED)),
)


# ---------------------------------------------------------------- LZSS ----
class Lzss(object):
    """One decode: the bytes, how many input bytes were consumed, and how many
    output bytes came from ring positions nothing had written (the fill)."""

    __slots__ = ("data", "consumed", "prefill_refs")

    def __init__(self, data, consumed, prefill_refs):
        self.data = data
        self.consumed = consumed
        self.prefill_refs = prefill_refs


def lzss_decode(src, out_size=None, fill=FILL):
    """Decode an Okumura LZSS stream.

    With `out_size`, stop there and raise `ValueError` if the input runs out
    first; without it, decode until the input is used up (the `0x12345678`
    container, which stores no output length).
    """
    src = bytes(src)
    n = len(src)
    ring = bytearray([fill]) * RING
    r = START
    out = bytearray()
    limit = out_size if out_size is not None else (1 << 62)
    i = 0
    flags = 0
    written = 0
    prefill = 0
    while len(out) < limit:
        flags >>= 1
        if not flags & 0x100:
            if i >= n:
                break
            flags = src[i] | 0xFF00
            i += 1
        if flags & 1:
            if i >= n:
                break
            c = src[i]
            i += 1
            out.append(c)
            ring[r] = c
            r = (r + 1) & (RING - 1)
            written += 1
        else:
            if i + 1 >= n:
                break
            b0, b1 = src[i], src[i + 1]
            i += 2
            pos = b0 | ((b1 & 0xF0) << 4)
            length = (b1 & 0x0F) + THRESHOLD + 1
            for k in range(length):
                p = (pos + k) & (RING - 1)
                if written < RING and ((p - START) & (RING - 1)) >= written:
                    prefill += 1
                c = ring[p]
                out.append(c)
                ring[r] = c
                r = (r + 1) & (RING - 1)
                written += 1
                if len(out) >= limit:
                    break
    if out_size is not None and len(out) != out_size:
        raise ValueError("the LZSS stream ended after %d of the %d bytes the "
                         "header declares" % (len(out), out_size))
    return Lzss(bytes(out), i, prefill)


# ----------------------------------------------------------- pixels ----
def bgr555(v):
    """A DS color word as RGBA bytes; bit 15 is ignored and alpha is 255."""
    return bytes(((v & 31) * 255 // 31, ((v >> 5) & 31) * 255 // 31,
                  ((v >> 10) & 31) * 255 // 31, 255))


def palette(blob, offset=0, count=256):
    """`count` BGR555 colors at `offset`, as a list of 4-byte RGBA."""
    words = struct.unpack_from("<%dH" % count, blob, offset)
    return [bgr555(v) for v in words]


def gray_ramp(count=16):
    return [bytes((v, v, v, 255)) for v in
            (i * 255 // (count - 1) for i in range(count))]


def tile_pixels(tiles, index, bpp):
    """64 palette indices of one 8x8 tile, row-major."""
    size = TILE8 if bpp == 8 else TILE4
    t = tiles[index * size:(index + 1) * size]
    if len(t) < size:
        return [0] * 64
    if bpp == 8:
        return list(t)
    out = []
    for b in t:
        out.append(b & 15)
        out.append(b >> 4)
    return out


def tile_sheet(tiles, bpp, pal, columns=16, count=None):
    """`(width, height, rgba)` drawing `count` tiles in rows of `columns`."""
    size = TILE8 if bpp == 8 else TILE4
    count = len(tiles) // size if count is None else count
    rows = max(1, (count + columns - 1) // columns)
    w, h = columns * 8, rows * 8
    px = bytearray(w * h * 4)
    for t in range(count):
        tx, ty = (t % columns) * 8, (t // columns) * 8
        vals = tile_pixels(tiles, t, bpp)
        for y in range(8):
            base = ((ty + y) * w + tx) * 4
            for x in range(8):
                v = vals[y * 8 + x]
                px[base + 4 * x:base + 4 * x + 4] = pal[v % len(pal)]
    return w, h, bytes(px)


def bit_depth(tiles):
    """8 or 4: which reading makes neighboring pixels repeat more often.

    A heuristic, and labeled so: real pixel art repeats its neighbors, and the
    wrong reading breaks the repetition. Measured on the Legends DS files of
    known depth (`.ttx`, `.bg`, `.nbg` at 8; overlay maps at 4 by their tile
    indices) it chooses correctly on every one.
    """
    e8 = n8 = e4 = n4 = 0
    for row in range(0, len(tiles) - 7, 8):
        r = tiles[row:row + 8]
        for k in range(7):
            n8 += 1
            e8 += r[k] == r[k + 1]
    for row in range(0, len(tiles) - 3, 4):
        nib = []
        for b in tiles[row:row + 4]:
            nib.append(b & 15)
            nib.append(b >> 4)
        for k in range(7):
            n4 += 1
            e4 += nib[k] == nib[k + 1]
    return 8 if e8 * max(n4, 1) >= e4 * max(n8, 1) else 4


def swatch(pal, columns=16, cell=8):
    """A palette as a grid of `cell`-pixel squares."""
    rows = (len(pal) + columns - 1) // columns
    w, h = columns * cell, rows * cell
    px = bytearray(w * h * 4)
    for i, c in enumerate(pal):
        cx, cy = (i % columns) * cell, (i // columns) * cell
        for y in range(cell):
            base = ((cy + y) * w + cx) * 4
            px[base:base + 4 * cell] = c * cell
    return w, h, bytes(px)


class Picture(object):
    """One decoded raster: what a preview shows and an export writes."""

    __slots__ = ("label", "width", "height", "rgba", "note")

    def __init__(self, label, width, height, rgba, note=""):
        self.label = label
        self.width = width
        self.height = height
        self.rgba = rgba
        self.note = note

    def track(self):
        return preview.ImageTrack(self.label, width=self.width,
                                  height=self.height, rgba=self.rgba,
                                  note=self.note, obj=self)


# ---------------------------------------------------------- payloads ----
class Payload(object):
    """What a decompressed payload is, and its pictures if it has any."""

    def __init__(self, kind, data, role="", fields=(), pictures=(), note="",
                 regions=()):
        self.kind = kind              # screen16 screen8 panorama texture
        self.data = data              # tiles map raw
        self.role = role
        self.fields = list(fields)
        self.pictures = list(pictures)
        self.note = note
        self.regions = list(regions)  # [(label, offset, size, grade)]
        self.geometry = None          # decoded local GX FIFO geometry, if any
        self.scene = None             # a scene that is no display list
        self.vehicle = None           # dspages.VehicleResult for a vehicle .eff


def _screen16(data):
    if len(data) < 4:
        return None
    w, h = struct.unpack_from("<HH", data, 0)
    if not w or not h or 4 + 2 * w * h != len(data):
        return None
    words = struct.unpack_from("<%dH" % (w * h), data, 4)
    rgba = b"".join(bgr555(v) for v in words)
    return Payload("screen16", data, "full-screen bitmap",
                   [("width", w), ("height", h), ("format", "BGR555, 16 bpp")],
                   [Picture("bitmap", w, h, rgba,
                            "bit 15 of each pixel is not used to render; "
                            "its use is unmeasured")],
                   regions=[("size words", 0, 4, provenance.OBS),
                            ("pixels", 4, len(data) - 4, provenance.OBS)])


def _screen8(data):
    pal = palette(data, 0)
    tiles = data[PALETTE_BYTES:]
    w, h, rgba = tile_sheet(tiles, 8, pal, columns=SCREEN_W // 8)
    return Payload("screen8", data, "menu background",
                   [("width", SCREEN_W), ("height", SCREEN_H),
                    ("format", "256 colors, 768 tiles of 8x8 at 8 bpp")],
                   [Picture("screen", w, h, rgba)],
                   regions=[("palette", 0, PALETTE_BYTES, provenance.INF),
                            ("tiles", PALETTE_BYTES, len(tiles),
                             provenance.INF)])


def _panorama(data):
    pal = palette(data, 0)
    tiles = data[PALETTE_BYTES:]
    w, h = 256, 64
    px = bytearray(w * h * 4)
    for block in range(4):
        for t in range(64):
            vals = tile_pixels(tiles, block * 64 + t, 8)
            tx, ty = block * 64 + (t % 8) * 8, (t // 8) * 8
            for y in range(8):
                base = ((ty + y) * w + tx) * 4
                for x in range(8):
                    px[base + 4 * x:base + 4 * x + 4] = pal[vals[y * 8 + x]]
    return Payload("panorama", data, "sky panorama",
                   [("width", w), ("height", h),
                    ("format", "256 colors, four 64 x 64 blocks of 8x8 "
                               "tiles at 8 bpp")],
                   [Picture("panorama", w, h, bytes(px))],
                   regions=[("palette", 0, PALETTE_BYTES, provenance.INF),
                            ("tiles", PALETTE_BYTES, len(tiles),
                             provenance.INF)])


def sky_pixels(upper, lower):
    """The 256 x 128 panorama of a track's two `.nbg` payloads, as RGBA.

    Both halves take the lower file's colors, because the game loads only that
    palette (0200BFC0). On 11 of 12 tracks the two agree; `airport_0.nbg`
    carries another one, and drawn with it the night sky is wrong.
    """
    colors = lower[:PALETTE_BYTES]
    return b"".join(_panorama(colors + half[PALETTE_BYTES:]).pictures[0].rgba
                    for half in (upper, lower))


def _ground(data):
    records = dstrack.parse_ground(data)
    kinds = {}
    for record in records:
        for face in record.faces:
            kinds[face.kind] = kinds.get(face.kind, 0) + 1
    payload = Payload(
        "ground", data, ROLE_BY_EXT[".nob"],
        [("map cells", len(records)),
         ("vertices", sum(len(r.vertices) for r in records)),
         ("faces", sum(kinds.values()))]
        + [("kind 0x%04X" % kind, "%d faces: %s" % (n, dstrack.kind_text(kind)))
           for kind, n in sorted(kinds.items())],
        note="what the game asks for the height and the kind of the ground "
             "under a car; it draws none of it",
        regions=[("directory", 0, records[0].offset, provenance.OBS)]
        + [("ground record %d" % r.index, r.offset, r.size, provenance.OBS)
           for r in records])
    scene = Scene(name="ground")
    for record in records:
        mesh = dstrack.ground_mesh(record)
        if mesh.triangles:
            scene.place(scene.add_mesh(mesh), None,
                        "collision[%d]" % record.index,
                        mesh_extras={"srcsdk.object_role": "collision"})
    payload.scene = scene
    payload.ground = records
    return payload


def _changes(data):
    rows = dstrack.parse_changes(data)
    payload = Payload(
        "changes", data, ROLE_BY_EXT[".mut"],
        [("rows", len(rows))]
        + [("row %d" % i, "material %d, %d coordinates of a %d-pixel page: %s"
            % (r.material, len(r.words), r.page_size,
               dstrack.CHANGE_TEXT.get(r.kind, "kind %d" % r.kind)))
           for i, r in enumerate(rows)],
        note="offsets of texture coordinates in the l1.lst beside this file; "
             "the game scrolls them, or sets them to zero to hide a sign",
        regions=[("head and offsets", 0, 32 + 4 * len(rows), provenance.OBS)]
        + [("row %d" % i, r.offset, 12 + 4 * len(r.words), provenance.OBS)
           for i, r in enumerate(rows)])
    payload.changes = rows
    return payload


def _texture(data):
    pal = palette(data, TTX_HEAD)
    idx = data[TTX_HEAD + PALETTE_BYTES:]
    rgba = b"".join(pal[v] for v in idx)
    a, side, c = struct.unpack_from("<HHI", data, 0)
    return Payload("texture", data, "texture page",
                   [("head word 0 (unmeasured)", "0x%04X" % a),
                    ("side (inferred)", side),
                    ("head word 2 (unmeasured; CC CC is fill)",
                     "0x%08X" % c),
                    ("format", "256 colors, 256 x 256 linear 8 bpp")],
                   [Picture("texture page", 256, 256, rgba)],
                   regions=[("head", 0, TTX_HEAD, provenance.INF),
                            ("palette", TTX_HEAD, PALETTE_BYTES,
                             provenance.INF),
                            ("pixels", TTX_HEAD + PALETTE_BYTES, len(idx),
                             provenance.INF)])


def _leading_words(data, n=4):
    k = min(n, len(data) // 4)
    return [("word %d (unmeasured)" % i, "0x%08X" % w)
            for i, w in enumerate(struct.unpack_from("<%dI" % k, data, 0))]


def _is_track_world_list(source):
    """True for a track's l1.lst, the world lists measured natively.

    By its own name and not its folder's: the 24 held files called this are the
    24 track worlds, and a person may have copied one out of its folder."""
    import re
    return bool(re.search(r'(^|[/!])l1\.lst($|!)', str(source or '').replace('\\', '/').lower()))


def _vehicle_folder(source):
    """The folder of a model whose page the program names ('cars', 'enemy',
    'traffic' or 'effects'): the one the .eff sits in, or the one the game's
    tables give its name; else ''."""
    import re
    from ..tools import dspages
    parts = [p for p in re.split(r'[/!]', str(source or '').replace('\\', '/').lower()) if p]
    while parts and ':' in parts[-1] and not parts[-1].endswith('.eff'):
        parts.pop()          # a trailing member key such as ds-container:payload
    if not parts or not parts[-1].endswith('.eff'):
        return ''
    folders = dspages.model_folders(parts[-2] if len(parts) > 1 else '', parts[-1])
    return folders[0] if folders else ''


def classify_packed(data, ext, source=""):
    """The payload of a `0x87654321` container, by content and extension.

    source (optional) is the file's path or locator: it decides whether a
    .lst is a measured track world list and lets a vehicle .eff resolve its
    page.
    """
    if ext == ".nds" or ext not in ROLE_BY_EXT:
        got = _screen16(data)
        if got is not None:
            return got
    if len(data) == BG_SIZE and ext in (".bg", ""):
        return _screen8(data)
    if len(data) == NBG_SIZE and ext in (".nbg", ""):
        return _panorama(data)
    if (len(data) == TTX_SIZE and ext in (".ttx", "")
            and struct.unpack_from("<H", data, 2)[0] == 256):
        return _texture(data)
    if ext in (".nob", ".mut"):
        try:
            return _ground(data) if ext == ".nob" else _changes(data)
        except ValueError:
            pass                    # shown as the bytes it is, not as a ground
    if ext in (".eff", ".lst"):
        if ext == '.lst':
            try:
                native = dslistgeometry.decode_directory(data, 'DS local list geometry')
            except ValueError:
                native = None
        else:
            native = dsgeometry.decode_payload(data, 'DS %s geometry' % ext)
        if native is not None and native.lists and ext == '.lst':
            world = _is_track_world_list(source)
            built = dslistgeometry.world_page_scene(native, world=world)
            native.scene = built.scene
            if built.world_groups and not built.unplaced_groups:
                placement = "one shared world frame (all %d groups)" % built.world_groups
            elif built.world_groups:
                placement = ("one shared world frame for %d groups; %d groups in records with "
                             "matrix commands unplaced" % (built.world_groups, built.unplaced_groups))
            else:
                placement = ("unplaced: not a track l1.lst" if not world else
                             "unplaced: every record carries matrix commands")
            payload = Payload(
                "geometry", data, ROLE_BY_EXT.get(ext, "geometry"),
                [("GXFIFO lists", len(native.lists)),
                 ("vertices", native.vertices),
                 ("triangles", native.triangles),
                 ("page-bound triangles", built.bound),
                 ("triangles without a page", built.unbound),
                 ("triangles before the record's first TEXCOORD", built.before_texcoord),
                 ("pages used with two wrap settings", built.wrap_conflicts),
                 ("palette register", "%d (no authored PLTT_BASE; the track world and "
                                      "garage draw paths write 0)"
                  % dslistgeometry.WORLD_PALETTE_BASE),
                 ("placement", placement)],
                note="Each triangle wears the page its authored TEXIMAGE_PARAM selects, with "
                     "palette register 0 and authored UVs. " +
                     ("Track world records without matrix commands share one frame, measured "
                      "on three native frames of the interstate track. " if world else
                      "Placement is unmeasured for lists other than tracks/*/l1.lst. ") +
                     "Lighting, animated UV scrolling, winding and pixels are not applied",
                regions=[("GXFIFO list %d" % k, item.offset,
                          item.end - item.offset, provenance.INF)
                         for k, item in enumerate(native.lists[:200])])
            payload.geometry = native
            return payload
        if native is not None and native.lists:
            vehicle_folder = _vehicle_folder(source) if source else ''
            # A vehicle mesh is authored in its own local frame; where the
            # game places it in a race is not measured. Other .eff lists
            # (effects) are local coordinates with placement unmeasured.
            vehicle = vehicle_folder not in ('', 'effects')
            fields = [("GXFIFO lists", len(native.lists)),
                      ("local vertices", native.vertices),
                      ("triangles", native.triangles),
                      ("placement", VEHICLE_PLACEMENT if vehicle
                       else "local coordinates; placement unmeasured")]
            note = ("DS GPU fixed-point geometry; local coordinates. Placement, matrices and "
                    "texture transforms unmeasured")
            if vehicle:
                pieces = dsgeometry.vehicle_pieces(data)
                scene = type(native.scene)(name=native.scene.name)
                for item in native.lists:
                    dsgeometry.place_vehicle(scene, item.mesh, item.offset, pieces)
                native.scene = scene
                note = _pieces_note(pieces)
                if len(pieces) > 1:
                    fields.append(("pieces", ", ".join(p.name for p in pieces.values())))
            payload = Payload("geometry", data, ROLE_BY_EXT.get(ext, "geometry"), fields,
                              note=note,
                              regions=[("GXFIFO list %d" % k, item.offset,
                                        item.end - item.offset, provenance.INF)
                                       for k, item in enumerate(native.lists[:200])])
            payload.geometry = native
            payload.vehicle = None
            payload.base_note = note
            payload.page_word = "effect" if vehicle_folder == "effects" else "vehicle"
            if vehicle_folder:
                from ..tools import dspages
                apply_vehicle_result(payload, dspages.vehicle_scene_for(source, payload))
            return payload
    if ext=='.4x4':
        try:
            from ..model import ds4x4
            rgba,w,h,count=ds4x4.decode(data)
            blocks,_,start=ds4x4.layout(data)
            _,_,shape_note=ds4x4.standalone_shape(data)
            return Payload('texture',data,'4x4 compressed texture',
                           [('format','DS 4x4 compressed'),('palette colors',count)],
                           [Picture('4x4 compressed texture',w,h,rgba,shape_note)],
                           note=shape_note,
                           regions=[('header',0,8,provenance.OBS),
                                    ('palette',8,count*2,provenance.OBS),
                                    ('texels',start,blocks*4,provenance.OBS),
                                    ('palette indices',start+blocks*4,blocks*2,provenance.OBS)])
        except ValueError:
            try:
                rgba,w,h,count=ds4x4.block_sheet(data)
                return Payload('raw',data,'4x4 compressed blocks',
                               _leading_words(data)+[('palette colors',count)],
                               [Picture('Compressed blocks — file order',w,h,rgba,
                                        'Each 4×4 block is decoded. Rows are arranged for inspection; texture page dimensions and placement remain unmeasured.')],
                               note='Compressed blocks decoded; texture page dimensions and placement remain unmeasured')
            except ValueError:
                pass
    role = ROLE_BY_EXT.get(ext, "role unmeasured")
    return Payload("raw", data, role, _leading_words(data),
                   note="decompressed; the payload's layout is not decoded")


VEHICLE_PLACEMENT = "vehicle's own local frame; placement in a race unmeasured"


def _pieces_note(pieces):
    """What a vehicle file holds, in a sentence."""
    if len(pieces) < 2:
        return "The whole vehicle in one piece"
    count = {}
    for piece in pieces.values():
        count[piece.role] = count.get(piece.role, 0) + 1
    words = ["the " + role if n == 1 else "%d %ss" % (n, role)
             for role, n in count.items()]
    named = (": %s, and %s" % (", ".join(words[:-1]), words[-1]) if len(words) > 2
             else ": " + " and ".join(words) if len(words) == 2 else "")
    return ("The vehicle in %d pieces%s. The game draws each at the place the file gives it, "
            "so that a wheel can turn and a door can come off in a crash"
            % (len(pieces), named))


def apply_vehicle_result(payload, vehicle):
    """Write a vehicle binding result into the payload's field and note.

    The one writer of the *vehicle page* field and the vehicle sentence of
    the note, used at parse and again by a consumer that declares clamp
    support (tools.dspages.declare_clamp_consumer), so the payload, the
    scene and the page preview always state the same binding and class.
    """
    payload.vehicle = vehicle
    base = getattr(payload, 'base_note', None) or payload.note
    payload.base_note = base
    word = "%s page" % getattr(payload, 'page_word', "vehicle")
    payload.fields = [f for f in payload.fields if f[0] != word]
    said = word[:1].upper() + word[1:]
    if vehicle.scene is not None:
        payload.fields.append((word, "%s (%s)" % (vehicle.track.label, vehicle.source)))
        payload.note = base + ". %s bound as %s; the image note gives its evidence" % (said, vehicle.source)
    else:
        payload.fields.append((word, "not bound"))
        payload.note = base + ". %s not bound: %s" % (said, vehicle.reason)


class ChrPayload(Payload):
    """Tiles with their palette, or a tile map."""


def tiles_payload(data, label="tiles"):
    """256 colors then 8x8 tiles; the depth is chosen by `bit_depth`."""
    if len(data) < PALETTE_BYTES + TILE4:
        raise ValueError("%d bytes cannot hold a 512-byte palette and one "
                         "tile" % len(data))
    tiles = data[PALETTE_BYTES:]
    if len(tiles) % TILE4:
        raise ValueError("%d bytes of tiles is not a whole number of 4-bpp "
                         "8x8 tiles (32 bytes each)" % len(tiles))
    bpp = bit_depth(tiles) if len(tiles) % TILE8 == 0 else 4
    pal = palette(data, 0)
    count = len(tiles) // (TILE8 if bpp == 8 else TILE4)
    w, h, rgba = tile_sheet(tiles, bpp, pal if bpp == 8 else pal[:16])
    note = ("bit depth %d chosen by the neighbor-repetition measure; the "
            "sheet shows the tiles in file order" % bpp)
    if bpp == 4:
        note += (", in the first 16 colors -- which 16-color bank each tile "
                 "uses is in the map that places it")
    p = ChrPayload("tiles", data, label,
                   [("tiles", count), ("bits per pixel (heuristic)", bpp),
                    ("palette", "256 BGR555 colors")],
                   [Picture("tile sheet", w, h, rgba, note)],
                   regions=[("palette", 0, PALETTE_BYTES, provenance.INF),
                            ("tiles", PALETTE_BYTES, len(tiles),
                             provenance.INF)])
    p.bpp = bpp
    p.count = count
    return p


def map_payload(data):
    rows = (len(data) - MAP_HEAD) // MAP_ROW
    if rows < 1:
        raise ValueError("a %d-byte decode is shorter than the 180-byte map "
                         "head and one row" % len(data))
    rows = min(rows, 32)
    body = MAP_HEAD + rows * MAP_ROW
    entries = list(struct.unpack_from("<%dH" % (rows * 32), data, MAP_HEAD))
    extra = len(data) - body
    p = ChrPayload("map", data, "tile map",
                   [("columns", 32), ("rows", rows),
                    ("highest tile", max(e & 0x3FF for e in entries)),
                    ("bytes decoded past the map", extra)],
                   note=("the tiles are in the sibling .chr; "
                         "dscontainer.compose_screen draws the pair"),
                   regions=[("head (unmeasured)", 0, MAP_HEAD, provenance.UNK),
                            ("entries", MAP_HEAD, rows * MAP_ROW,
                             provenance.INF)]
                   + ([("decoded past the map", body, extra, provenance.UNK)]
                      if extra else []))
    p.rows = rows
    p.entries = entries
    p.extra = extra
    return p


def compose_screen(map_model, chr_model, *, transparent_index_zero=False):
    """`Picture` of a `.map` drawn with its `.chr`'s tiles and palette.

    Entry bits: tile 0-9, horizontal flip 10, vertical flip 11, 16-color bank
    12-15 (used only at 4 bpp). Both arguments are `DsChr` models (or their
    payloads)."""
    if type(transparent_index_zero) is not bool:
        raise ValueError("DS text-BG transparency requires an explicit boolean")
    m = getattr(map_model, "payload", map_model)
    c = getattr(chr_model, "payload", chr_model)
    if m.kind != "map" or c.kind != "tiles":
        raise ValueError("compose_screen takes a .map and a .chr payload")
    pal = palette(c.data, 0)
    tiles = c.data[PALETTE_BYTES:]
    w, h = 256, m.rows * 8
    px = bytearray(w * h * 4)
    for i, e in enumerate(m.entries):
        tile, hf, vf, bank = e & 0x3FF, e >> 10 & 1, e >> 11 & 1, e >> 12
        vals = tile_pixels(tiles, tile, c.bpp) if tile < c.count else [0] * 64
        tx, ty = (i % 32) * 8, (i // 32) * 8
        for y in range(8):
            sy = 7 - y if vf else y
            base = ((ty + y) * w + tx) * 4
            for x in range(8):
                sx = 7 - x if hf else x
                v = vals[sy * 8 + sx]
                if transparent_index_zero and v == 0:
                    continue
                if c.bpp == 4:
                    v = bank * 16 + v
                px[base + 4 * x:base + 4 * x + 4] = pal[v & 0xFF]
    return Picture("screen", w, h, bytes(px))


# --------------------------------------------------------- the models ----
class DsPacked(object):
    """A `0x87654321` container and its payload."""

    def __init__(self, packed, unpacked, lzss, payload, length):
        self.packed = packed
        self.unpacked = unpacked
        self.lzss = lzss
        self.payload = payload
        self.length = length


class DsChr(object):
    """A `0x12345678` container and its payload."""

    def __init__(self, packed, lzss, payload, length, padding):
        self.packed = packed
        self.lzss = lzss
        self.payload = payload
        self.length = length
        self.padding = padding


def _ext(ctx):
    src = getattr(ctx, "source", "") or ""
    dot = src.replace("\\", "/").rsplit("/", 1)[-1].rfind(".")
    return src.replace("\\", "/").rsplit("/", 1)[-1][dot:].lower() if dot >= 0 \
        else ""


def parse_packed(blob, ext="", source=""):
    blob = bytes(blob)
    if blob[:4] != MAGIC_PACKED:
        raise ValueError("not a DS 0x87654321 container: the file begins %s"
                         % blob[:4].hex(" "))
    if len(blob) < 12:
        raise ValueError("the container head is 12 bytes; the file is %d"
                         % len(blob))
    packed, unpacked = struct.unpack_from("<II", blob, 4)
    if 12 + packed != len(blob):
        raise ValueError("the packed size %d puts the end at %d; the file is "
                         "%d bytes" % (packed, 12 + packed, len(blob)))
    if unpacked > 64 * packed + 64 or unpacked > (64 << 20):
        raise ValueError("an unpacked size of %d from %d packed bytes is "
                         "beyond what LZSS can expand to" % (unpacked, packed))
    lz = lzss_decode(blob[12:], unpacked)
    return DsPacked(packed, unpacked, lz, classify_packed(lz.data, ext, source),
                    len(blob))


def parse_chr(blob, ext=""):
    blob = bytes(blob)
    if blob[:4] != MAGIC_CHR:
        raise ValueError("not a DS 0x12345678 container: the file begins %s"
                         % blob[:4].hex(" "))
    if len(blob) < 8:
        raise ValueError("the container head is 8 bytes; the file is %d"
                         % len(blob))
    packed = struct.unpack_from("<I", blob, 4)[0]
    end = 8 + packed
    if end > len(blob) or len(blob) not in (end, (end + 3) // 4 * 4):
        raise ValueError("the packed size %d ends at %d; the file is %d bytes "
                         "(expected that end, or it rounded up to four bytes)"
                         % (packed, end, len(blob)))
    lz = lzss_decode(blob[8:end])
    if ext == ".map":
        payload = map_payload(lz.data)
    elif ext == ".chr":
        payload = tiles_payload(lz.data)
    else:
        try:
            payload = tiles_payload(lz.data)
        except ValueError:
            payload = map_payload(lz.data)
    return DsChr(packed, lz, payload, len(blob), len(blob) - end)


def _payload_nodes(root, payload, base=None):
    for label, off, size, grade in payload.regions:
        root.add(OutlineNode(
            label, kind=outline.LEAF, offset=None if base is None else off,
            size=size, grade=grade,
            detail="%d bytes of the decompressed payload at +%d"
                   % (size, off)))


def _validate_lzss(c, lz):
    c.count("decompressed_bytes", len(lz.data))
    if lz.prefill_refs:
        c.note("RING_FILL", "%d decoded bytes came from ring positions "
               "nothing had written; they depend on the 0x20 fill byte, "
               "which is inferred" % lz.prefill_refs, "dscontainer.lzss")


@register
class DsPackedCodec(Codec):
    name = "ds-container"
    title = "Nintendo DS LZSS container (0x87654321)"
    ext = ()
    magic = MAGIC_PACKED
    platform = "ds"
    needs_whole_file = True
    claims = CLAIMS

    def parse(self, blob, ctx=None):
        return parse_packed(blob, _ext(ctx), getattr(ctx, "source", "") or "")

    def validate(self, obj, ctx=None):
        c = Checker(self.name)
        c.error(obj.lzss.consumed == obj.packed, "PACKED_EXACT",
                "the stream used %d of its %d packed bytes"
                % (obj.lzss.consumed, obj.packed), "dscontainer.packed")
        _validate_lzss(c, obj.lzss)
        if obj.payload.kind == "raw":
            c.note("PAYLOAD_UNDECODED", "the %s payload decompresses; its "
                   "layout is not decoded" % obj.payload.role)
        if obj.payload.geometry is not None:
            for k, item in enumerate(obj.payload.geometry.lists):
                count = len(item.mesh.vertices)
                c.error(all(0 <= x < count for t in item.mesh.triangles
                            for x in (t.a, t.b, t.c)), "GX_TRI_INDEX",
                        "FIFO list %d has a triangle outside %d vertices"
                        % (k, count), "dscontainer.gxfifo")
        rep = c.done()
        if obj.payload.geometry is not None:
            rep.stats.update(gxfifo_lists=len(obj.payload.geometry.lists),
                             vertices=obj.payload.geometry.vertices,
                             triangles=obj.payload.geometry.triangles)
        return rep

    def spans(self, obj, blob, ctx=None):
        led = spans_mod.SpanLedger(len(blob), self.name)
        led.own(0, 12, "ds/head", grade=provenance.OBS,
                claim="dscontainer.packed")
        if obj.packed:
            led.own(12, obj.packed, "ds/lzss", grade=provenance.SUP,
                    claim="dscontainer.lzss",
                    detail="decoded to %d bytes" % obj.unpacked)
        return led.seal()

    def outline(self, obj, ctx=None):
        p = obj.payload
        root = OutlineNode(
            "DS LZSS container", kind=outline.CONTAINER, offset=0,
            size=obj.length, grade=provenance.OBS, claim="dscontainer.packed",
            detail="%s, %d -> %d bytes" % (p.role, obj.packed, obj.unpacked),
            fields=[("packed size", obj.packed),
                    ("unpacked size", obj.unpacked),
                    ("payload", p.kind if p.kind != "raw" else
                     "not decoded (%s)" % p.role)] + p.fields, obj=obj)
        root.add(OutlineNode("head", kind=outline.LEAF, offset=0, size=12,
                             grade=provenance.OBS,
                             claim="dscontainer.packed"))
        body = OutlineNode("LZSS stream", kind=outline.FILE, offset=12,
                           size=obj.packed, grade=provenance.SUP,
                           claim="dscontainer.lzss",
                           detail="decompresses to the payload member")
        _payload_nodes(body, p)
        root.add(body)
        return root

    def members(self, obj, ctx=None):
        return [locator_mod.Member("payload", label="decompressed payload",
                                   kind=outline.FILE, opens=True,
                                   size=obj.unpacked, obj=obj.payload)]

    def member_source(self, obj, source, member, ctx=None):
        if member is None or member.key != "payload":
            return None
        return locator_mod.BytesSource(obj.payload.data, derived_from=source)

    def previews(self, obj, ctx=None):
        out = {}
        if obj.payload.pictures:
            out[preview.IMAGE] = [p.track() for p in obj.payload.pictures]
        if obj.payload.geometry is not None:
            out[preview.SCENE] = obj.payload.geometry.scene
        elif getattr(obj.payload, "scene", None) is not None:
            out[preview.SCENE] = obj.payload.scene
        source=getattr(ctx,'source','') if ctx is not None else ''
        if source and getattr(obj.payload, "kind", "") == "panorama":
            from ..knowledge import dstrack as whole
            both = whole.panorama_track(source, obj.payload.data)
            if both is not None:
                out[preview.IMAGE] = [both] + out.get(preview.IMAGE, [])
        if source and _ext(ctx) in ('.lst','.4x4'):
            from ..tools import dspages
            result=dspages.pages_for(source,obj)
            if result.tracks:out[preview.IMAGE]=list(result.tracks)+out.get(preview.IMAGE,[])
        if source and _ext(ctx)=='.eff' and obj.payload.geometry is not None and _vehicle_folder(source):
            from ..tools import dspages
            # Every consumer of this preview (exporters included) gets the
            # default: lists whose UVs leave a clamped page stay unbound, and
            # the reason is on the payload. A consumer that samples
            # material_wrap clamp calls dspages.declare_clamp_consumer.
            vehicle=getattr(obj.payload,'vehicle',None)
            if vehicle is None:
                vehicle=dspages.vehicle_scene_for(source,obj)
                obj.payload.vehicle=vehicle
            if vehicle.scene is not None:
                out[preview.SCENE]=vehicle.scene
                out[preview.IMAGE]=list(vehicle.tracks)+out.get(preview.IMAGE,[])
        return out


@register
class DsChrCodec(Codec):
    name = "ds-chr"
    title = "Nintendo DS LZSS tiles or tile map (0x12345678)"
    ext = ()
    magic = MAGIC_CHR
    platform = "ds"
    needs_whole_file = True
    claims = CLAIMS

    def parse(self, blob, ctx=None):
        return parse_chr(blob, _ext(ctx))

    def validate(self, obj, ctx=None):
        c = Checker(self.name)
        c.error(obj.lzss.consumed == obj.packed, "PACKED_EXACT",
                "the stream used %d of its %d packed bytes"
                % (obj.lzss.consumed, obj.packed), "dscontainer.chr")
        _validate_lzss(c, obj.lzss)
        p = obj.payload
        if p.kind == "map":
            c.warn(p.rows in (24, 32), "MAP_ROWS",
                   "%d map rows; 24 or 32 were measured" % p.rows,
                   "dscontainer.map")
            if p.extra:
                c.note("MAP_TAIL", "%d bytes decoded past the map from the "
                       "last flag byte's unused bits (no output size is "
                       "stored); carried, not read" % p.extra,
                       "dscontainer.map")
        return c.done()

    def spans(self, obj, blob, ctx=None):
        led = spans_mod.SpanLedger(len(blob), self.name)
        led.own(0, 8, "ds/head", grade=provenance.OBS, claim="dscontainer.chr")
        if obj.packed:
            led.own(8, obj.packed, "ds/lzss", grade=provenance.SUP,
                    claim="dscontainer.lzss")
        return led.seal(reason=spans_mod.PADDING, owner="ds/(alignment)")

    def outline(self, obj, ctx=None):
        p = obj.payload
        root = OutlineNode(
            "DS LZSS %s" % ("tile map" if p.kind == "map" else "tiles"),
            kind=outline.CONTAINER, offset=0, size=obj.length,
            grade=provenance.OBS, claim="dscontainer.chr",
            detail="%d -> %d bytes" % (obj.packed, len(p.data)),
            fields=[("packed size", obj.packed),
                    ("decoded size", len(p.data)),
                    ("alignment bytes", obj.padding)] + p.fields, obj=obj)
        root.add(OutlineNode("head", kind=outline.LEAF, offset=0, size=8,
                             grade=provenance.OBS, claim="dscontainer.chr"))
        body = OutlineNode("LZSS stream", kind=outline.FILE, offset=8,
                           size=obj.packed, grade=provenance.SUP,
                           claim="dscontainer.lzss")
        _payload_nodes(body, p)
        root.add(body)
        return root

    def members(self, obj, ctx=None):
        return [locator_mod.Member("payload", label="decompressed payload",
                                   kind=outline.FILE, opens=True,
                                   size=len(obj.payload.data),
                                   obj=obj.payload)]

    def member_source(self, obj, source, member, ctx=None):
        if member is None or member.key != "payload":
            return None
        return locator_mod.BytesSource(obj.payload.data, derived_from=source)

    def previews(self, obj, ctx=None):
        p = obj.payload
        source=getattr(ctx,'source','') if ctx is not None else ''
        tracks=[]
        if source:
            from ..tools import dsscreen
            tracks.extend(dsscreen.screen_for(source,obj).tracks)
        if p.pictures:tracks.extend(x.track() for x in p.pictures)
        elif not tracks:tracks.append(preview.ImageTrack("tile map", note=p.note, obj=p))
        return {preview.IMAGE: tracks}


# ------------------------------------------------------ raw graphics ----
class DsRaw(object):
    def __init__(self, kind, blob, fields, pictures, regions, note=""):
        self.kind = kind
        self.data = blob
        self.fields = fields
        self.pictures = pictures
        self.regions = regions
        self.note = note
        self.length = len(blob)


def _font_page(source):
    """Read the palette beside a held DS font, from a folder or disc image."""
    if not source:
        return None
    name = source.rsplit(".", 1)[0] + ".pag"
    try:
        if "!" in name:
            from ..core import discfs                       # noqa: PLC0415
            return discfs.read(name)
        with open(name, "rb") as fh:
            return fh.read()
    except (OSError, ValueError):
        return None


#: A Legends DS font sheet is a picture this many pixels wide, stored row by
#: row at 8 bits per pixel. `font8x16.raw` holds cells of 16 x 16, eight to a
#: row; the game draws the left 8 columns of a cell and finds the cell for a
#: text byte through a 256-byte table in its code.
FONT_SHEET_WIDTH = 128
FONT_CELL = 16


def _font_sheet(blob, colors):
    """The sheet as the picture it is: `FONT_SHEET_WIDTH` pixels a row.

    *Corrected 2026-11-13.* Until then this drew each 128 bytes as one 8x16
    glyph made of two 8x8 tiles, sixteen to a row, and a drill showed that
    reading beat 8x8 independent cells. Both were wrong in the same way: 128
    bytes is one full row of the picture, not a glyph. What settles it
    (*observed*): read row by row the sheet shows A to Z, the digits, the
    accented capitals and the punctuation in 16x16 cells, the right half of
    all 72 character cells is empty, and the game's own lookup table (256
    bytes in the ARM9 code, identical in both regional builds) sends 'A' to
    cell 0, '0' to cell 26 and 0xC4 to cell 36, which is where the picture
    has them.
    """
    w, h = FONT_SHEET_WIDTH, len(blob) // FONT_SHEET_WIDTH
    rgba = bytearray(w * h * 4)
    for i in range(w * h):
        rgba[i * 4:i * 4 + 4] = colors[blob[i]]
    return w, h, bytes(rgba)


def font_cell_uses_right_half(blob, cell):
    """Whether a 16x16 cell of `font8x16.raw` has ink in columns 8 to 15."""
    cx, cy = (cell % 8) * FONT_CELL, (cell // 8) * FONT_CELL
    return any(blob[(cy + y) * FONT_SHEET_WIDTH + cx + x]
               for y in range(FONT_CELL) for x in range(8, FONT_CELL))


def parse_raw(blob, ext, source="", palette_blob=None):
    blob = bytes(blob)
    n = len(blob)
    if ext == ".raw":
        normalized = source.replace("\\", "/").lower()
        celled = normalized.endswith("/game_data/font8x16.raw")
        if not (celled or
                normalized.endswith("/game_data/menus/menufont.raw")):
            raise ValueError("no DS font layout is known for this .raw path")
        if not n or n % FONT_SHEET_WIDTH:
            raise ValueError("a DS font sheet is rows of 128 pixels at 8 "
                             "bits each; got %d bytes" % n)
        if celled and n % (FONT_SHEET_WIDTH * FONT_CELL):
            raise ValueError("font8x16.raw is rows of eight 16x16 cells "
                             "(2,048 bytes a row); got %d bytes" % n)
        page = palette_blob if palette_blob is not None else _font_page(source)
        if page is not None and len(page) != PALETTE_BYTES:
            raise ValueError("the sibling .pag palette is %d bytes, expected "
                             "512" % len(page))
        colors = palette(page) if page is not None else gray_ramp(256)
        w, h, rgba = _font_sheet(blob, colors)
        shade = ("colors from sibling .pag" if page is not None else
                 "sibling .pag unavailable, shown with a gray ramp")
        if celled:
            count = (n // (FONT_SHEET_WIDTH * FONT_CELL)) * 8
            note = ("a 128-pixel-wide picture of 16x16 glyph cells, eight to "
                    "a row; " + shade)
            fields = [("picture", "%d x %d" % (w, h)),
                      ("glyph cells", count),
                      ("cell size", "16x16 (the game draws the left 8 "
                                    "columns)"),
                      ("cell for a character",
                       "a 256-byte table in the game's code, indexed by the "
                       "text's Windows-1252 byte"),
                      ("bits per pixel", 8),
                      ("palette", "sibling .pag" if page is not None
                       else "unavailable")]
            label = "glyph sheet (16x16 cells)"
        else:
            note = ("a 128-pixel-wide picture of glyphs of varying width on "
                    "no fixed grid; where each glyph sits is unmeasured, and "
                    "no file on the cartridge was found to load this one; "
                    + shade)
            fields = [("picture", "%d x %d" % (w, h)),
                      ("glyph cells", "unmeasured (no fixed grid)"),
                      ("bits per pixel", 8),
                      ("palette", "sibling .pag" if page is not None
                       else "unavailable")]
            label = "glyph sheet"
        return DsRaw("font sheet", blob, fields,
                     [Picture(label, w, h, rgba, note)],
                     [("8-bpp pixels", 0, n, provenance.INF)], note)
    if ext == ".plt" or (ext == ".pag" and n == 32):
        if n not in (32, 512):
            raise ValueError("a DS palette is 32 or 512 bytes; this is %d" % n)
        pal = palette(blob, 0, n // 2)
        w, h, rgba = swatch(pal)
        return DsRaw("palette", blob, [("colors", n // 2)],
                     [Picture("palette", w, h, rgba)],
                     [("colors", 0, n, provenance.INF)])
    if ext == ".pag":
        if n != 512:
            raise ValueError("a .pag palette page is 512 bytes; this is %d" % n)
        pal = palette(blob, 0)
        w, h, rgba = swatch(pal)
        return DsRaw("palette", blob, [("colors", 256)],
                     [Picture("palette", w, h, rgba)],
                     [("colors", 0, n, provenance.INF)],
                     "read as 256 BGR555 colors (inferred from size and "
                     "content; the font pages' tiles are not identified)")
    if ext == ".char":
        if n % TILE4 or not n:
            raise ValueError("%d bytes is not a whole number of 4-bpp tiles"
                             % n)
        w, h, rgba = tile_sheet(blob, 4, gray_ramp(), columns=4)
        return DsRaw("tiles", blob, [("tiles", n // TILE4),
                                     ("bits per pixel", 4)],
                     [Picture("tiles (gray ramp)", w, h, rgba,
                              "drawn in a gray ramp; the colors are in the "
                              "sibling .plt")],
                     [("tiles", 0, n, provenance.INF)])
    if ext == ".chr":
        if blob[:4] == MAGIC_CHR:
            raise ValueError("this .chr is compressed; ds-chr reads it")
        p = tiles_payload(blob)
        raw = DsRaw("tiles", blob, p.fields, p.pictures, p.regions)
        raw.payload = p             # what compose_screen draws with
        return raw
    raise ValueError("no raw DS graphics layout is known for %r" % (ext,))


@register
class DsRawCodec(Codec):
    name = "ds-gfx"
    title = "Nintendo DS raw tiles or palette"
    ext = (".char", ".plt", ".pag", ".chr")
    platform = "ds"
    claims = CLAIMS

    def parse(self, blob, ctx=None):
        ext = _ext(ctx)
        if not ext:
            raise ValueError("a raw DS graphics file is known by its "
                             "extension, and this one has none")
        return parse_raw(blob, ext, getattr(ctx, "source", "") or "")

    def match(self, path=None, blob=None):
        normalized = (path or "").replace("\\", "/").lower()
        if normalized.endswith(".raw"):
            if (normalized.endswith("/game_data/font8x16.raw") or
                    normalized.endswith("/game_data/menus/menufont.raw")):
                # Path-specific claim: .raw as a whole belongs to PCM audio
                # in the format catalog. These two named files are graphics.
                return Match(self, DECLARED, "named DS font with sibling .pag")
            return None
        return super().match(path, blob)

    def sniff(self, blob):
        return False

    def validate(self, obj, ctx=None):
        c = Checker(self.name)
        c.count("bytes", obj.length)
        return c.done()

    def spans(self, obj, blob, ctx=None):
        led = spans_mod.SpanLedger(len(blob), self.name)
        for label, off, size, grade in obj.regions:
            if size:
                led.own(off, size, "ds/%s" % label, grade=grade,
                        claim="dscontainer.screen")
        return led.seal()

    def outline(self, obj, ctx=None):
        root = OutlineNode("DS %s" % obj.kind, kind=outline.CONTAINER,
                           offset=0, size=obj.length, grade=provenance.INF,
                           detail=obj.note, fields=obj.fields, obj=obj)
        for label, off, size, grade in obj.regions:
            root.add(OutlineNode(label, kind=outline.LEAF, offset=off,
                                 size=size, grade=grade))
        return root

    def previews(self, obj, ctx=None):
        tracks=[p.track() for p in obj.pictures]
        source=getattr(ctx,'source','') if ctx is not None else ''
        if obj.kind=='tiles' and source:
            from ..tools import dsscreen
            tracks=list(dsscreen.screen_for(source,obj).tracks)+tracks
        return {preview.IMAGE: tracks}
