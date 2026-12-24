"""
srcsdk.codecs.dsdata — Burnout Legends DS: track packages, grids, text tables,
curve tables, the download-play ROM and unpacked 4x4 texture payloads.

The DS port's `game_data` files that are not in an LZSS container (those are
`codecs.dscontainer`'s). Each layout below was read off the files and is held
to an arithmetic self-check that a wrong reading fails.

**`.ngp` track package (24; decoded).** Four race layouts, each 1,204 bytes
(`RACE NORMALE`, `RACE REVERSE`, and two crash events), and the point lists
they name: `model.dsraces` has the layout, the code that reads it, and what is
still unnamed. The check: with every list a layout names, every byte of every
file belongs to exactly one structure or to a list two of them share.

*Corrected 2026-12-23.* This codec read the first of the four layouts, called
the count of layouts a version word, and read the third header line as points
of 12 bytes; it is pairs of road widths, 8 bytes each, which is why its reading
ran past the next list. The polyline letters are the traffic vehicles that
drive the paths.

**`.rgd` (48) and `.con` (2) grids (decoded).**

    +0x00  u16 width, u16 height
    +0x04  u32 stencils offset (76)
    +0x08  u32 grid offset
    +0x0C  16 x u32 stencil offsets
    then 16 stencils {u16 n, n x (s8 dx, s8 dy)}, then width x height cells,
    u16 per cell in `.rgd` and u8 in `.con`

The check: the stencils run exactly from the first offset to the grid offset,
and the grid fills the file to its last byte. **The grids are maps, not
surfaces.** A cell is 7,200 world units on a side. Its number is a record of
the file beside it: `l1.rgd` names the display list of `l1.lst` to draw there,
`l2.rgd` the ground record of `l2.nob` (`model.dstrack`), each record once, on
24 of 24 pairs; 0xFFFF is an empty cell, and the first row is the one with the
largest z (ARM9 020342C0..0203439C and 02036680). A stencil lists the cells to
draw around the camera for one of 16 headings, and the game picks one by the
camera's angle (0203438C). The stencils it uses are `cone.con`'s (02036D60);
no reader of an `.rgd` file's own was found.

**`gametext.bin` / `menutext.bin` (4; observed).** 1,024 string ids x 6
languages = 6,144 u32 slots; a slot is 0 or the offset of a record: three zero
bytes (meaning unmeasured), then NUL-terminated cp1252 text. The language order
is English, French, German, Italian, Spanish, Dutch, read off the strings
(`MULTIPLIER`, `MULTIPLICATEUR`, `MULTIPLIKATOR`, `MOLTIPLICATORE`,
`MULTIPLICADOR`, `VERMENIGVULDIGER`). Every non-zero slot lands on a record on
4 of 4; `gametext` is covered without a gap, `menutext` has 9 runs of bytes no
slot names (carried, shown as unreferenced).

**`ford#_###.dat` (2; observed / unmeasured).** 6,000 u16 values in rising
ramps that drop back 26 times. The role is unmeasured; the file is shown as its
ramps.

**`.srl` (2; observed).** A complete DS ROM image (`bol.srl`, title `Burnout
DS`, game code `NTRJ`): header CRC valid, ARM9, ARM7 and a banner, no
filesystem. That it is the single-card download-play child program is
inferred (a ROM inside the ROM's own `game_data`, no files of its own). The
census's "localisation blob" label is superseded. The banner's icon and titles
are decoded; the code is listed, not disassembled.

**Unpacked `.4x4` textures.** `enemy/*.4x4` without the container:
their leading words follow the pattern of decompressed `.4x4` payloads
(`u16 blocks, u16 4, u32 palette colors`). Measured 4096-block layout is
256x256 compressed texture; other dimensions remain unmeasured.

Read-only; stdlib only.
"""
import re
import struct

from .base import Codec, DECLARED, Match, register  # noqa: F401
from ..bin import nds
from ..core import locator as locator_mod
from ..core import outline, preview, provenance
from ..core import spans as spans_mod
from ..core.outline import OutlineNode
from ..model import dsraces
from ..validate.framework import Checker
from . import dscontainer as dsc

TEXT = getattr(preview, "TEXT", "text")
LANGUAGES = ("English", "French", "German", "Italian", "Spanish", "Dutch")
TEXT_IDS = 1024
TEXT_SLOTS = TEXT_IDS * len(LANGUAGES)
TEXT_TABLE = TEXT_SLOTS * 4
#: `core.identify`'s window: a slot past it cannot be checked by a sniff
#: that was handed only the window, and is not held against the file.
WINDOW = 1 << 16

CLAIMS = (
    provenance.Claim(
        "dsdata.ngp", "DS track package: four 1,204-byte race layouts, and "
        "the routes, road widths, traffic paths, camera flights, pickups, "
        "crash ends, and road objects they name.",
        provenance.OBS, ("Legends DS",),
        "Every byte of 24 of 24 files belongs to a layout or to a list one "
        "names; the ARM9 loader and the readers of each part are cited in "
        "model.dsraces.",
        "python -m unittest srcsdk.tests.test_dsdata",
        witnesses=(provenance.REVERSED,)),
    provenance.Claim(
        "dsdata.grid", "DS grid: width, height, 16 point stencils, then a "
        "width x height map of record numbers (u16 in .rgd, u8 in .con).",
        provenance.OBS, ("Legends DS",),
        "Stencils end exactly at the grid offset and the grid ends exactly at "
        "the end of the file on 50 of 50.",
        "python -m unittest srcsdk.tests.test_dsdata",
        witnesses=(provenance.REVERSED,)),
    provenance.Claim(
        "dsdata.text", "DS text table: 6,144 u32 slots (1,024 ids x 6 "
        "languages), each 0 or the offset of 3 zero bytes and cp1252 text.",
        provenance.OBS, ("Legends DS",),
        "Every non-zero slot lands on a record on 4 of 4 files.",
        "python -m unittest srcsdk.tests.test_dsdata",
        witnesses=(provenance.REVERSED,)),
    provenance.Claim(
        "dsdata.srl", "bol.srl is a DS ROM image with a valid header CRC, "
        "ARM9, ARM7 and a banner, and no filesystem.",
        provenance.OBS, ("Legends DS",),
        "bin.nds parses the header with crc_ok on 2 of 2.",
        "python -m unittest srcsdk.tests.test_dsdata",
        witnesses=(provenance.COMMUNITY, provenance.REVERSED)),
)


def _base(path):
    return (path or "").replace("\\", "/").rsplit("/", 1)[-1]


def _source(ctx):
    return getattr(ctx, "source", "") or ""


# ----------------------------------------------------------- .ngp ----
class TrackPackage(object):
    def __init__(self, layouts, length):
        self.layouts = layouts            # [model.dsraces.Layout]
        self.length = length

    @property
    def name(self):
        return self.layouts[0].name

    @property
    def lines(self):
        """The first layout's traffic paths."""
        return self.layouts[0].traffic

    def all_lines(self):
        """Every list the layouts name; one that two of them share, once."""
        out, seen = [], set()
        for layout in self.layouts:
            for row in layout.lists():
                if row.offset not in seen:
                    seen.add(row.offset)
                    out.append(row)
        return out


def _list_size(package, row):
    widths = {id(x.widths) for x in package.layouts}
    return row.count * (8 if id(row) in widths else 12)


def parse_ngp(blob):
    blob = bytes(blob)
    return TrackPackage(dsraces.parse(blob), len(blob))


# ---------------------------------------------------------- grids ----
class Grid(object):
    def __init__(self, width, height, stencil_off, grid_off, stencils, cells,
                 cell_size, length, stencil_offsets):
        self.width = width
        self.height = height
        self.stencil_off = stencil_off
        self.grid_off = grid_off
        self.stencils = stencils          # [[(dx, dy)]]
        self.cells = cells
        self.cell_size = cell_size
        self.length = length
        self.stencil_offsets = stencil_offsets

    @property
    def empty(self):
        return 0xFFFF if self.cell_size == 2 else 0xFF


def parse_grid(blob):
    blob = bytes(blob)
    n = len(blob)
    if n < 76:
        raise ValueError("a DS grid head is 76 bytes; this file is %d" % n)
    w, h, soff, goff = struct.unpack_from("<HHII", blob, 0)
    offs = list(struct.unpack_from("<16I", blob, 12))
    if soff != 76 or offs[0] != soff:
        raise ValueError("the stencils should start at 76, after the head; "
                         "the head says %d and the first offset %d"
                         % (soff, offs[0]))
    if not w or not h or goff > n:
        raise ValueError("a %d x %d grid at %d does not fit a %d-byte file"
                         % (w, h, goff, n))
    stencils = []
    pos = soff
    for i in range(16):
        if pos != offs[i]:
            raise ValueError("stencil %d is at %d; the offset table says %d"
                             % (i, pos, offs[i]))
        if pos + 2 > goff:
            raise ValueError("stencil %d runs into the grid" % i)
        k = struct.unpack_from("<H", blob, pos)[0]
        if pos + 2 + 2 * k > goff:
            raise ValueError("stencil %d's %d points run into the grid"
                             % (i, k))
        stencils.append([struct.unpack_from("<bb", blob, pos + 2 + 2 * j)
                         for j in range(k)])
        pos += 2 + 2 * k
    if pos != goff:
        raise ValueError("the stencils end at %d; the grid offset is %d"
                         % (pos, goff))
    room = n - goff
    if room == 2 * w * h:
        size = 2
        cells = list(struct.unpack_from("<%dH" % (w * h), blob, goff))
    elif room == w * h:
        size = 1
        cells = list(blob[goff:])
    else:
        raise ValueError("%d bytes after the grid offset is neither one nor "
                         "two bytes for each of %d x %d cells" % (room, w, h))
    return Grid(w, h, soff, goff, stencils, cells, size, n, offs)


def grid_picture(g, cell=4):
    w, h = g.width * cell, g.height * cell
    px = bytearray(w * h * 4)
    for i, v in enumerate(g.cells):
        if v == g.empty:
            c = b"\x00\x00\x00\xff"
        else:
            c = bytes(((v * 53) % 200 + 55, (v * 97) % 200 + 55,
                       (v * 31) % 200 + 55, 255))
        cx, cy = (i % g.width) * cell, (i // g.width) * cell
        for y in range(cell):
            base = ((cy + y) * w + cx) * 4
            px[base:base + 4 * cell] = c * cell
    return dsc.Picture("grid", w, h, bytes(px),
                       "each non-empty cell in its own color; black is empty")


def stencil_picture(g):
    side = 33
    w, h = side * 16, side
    px = bytearray(b"\x20\x20\x20\xff" * (w * h))
    for s, pts in enumerate(g.stencils):
        for dx, dy in pts:
            x, y = s * side + 16 + dx, 16 + dy
            if 0 <= x < w and 0 <= y < h:
                px[(y * w + x) * 4:(y * w + x) * 4 + 4] = b"\xff\xff\xff\xff"
    return dsc.Picture("stencils", w, h, bytes(px),
                       "the 16 point stencils, each centered in its cell")


# ----------------------------------------------------------- text ----
class TextTable(object):
    def __init__(self, slots, records, unreferenced, length):
        self.slots = slots                # 6144 ints
        self.records = records            # {offset: (text, size)}
        self.unreferenced = unreferenced  # [(offset, size)]
        self.length = length

    def string(self, sid, lang=0):
        off = self.slots[sid * len(LANGUAGES) + lang]
        return self.records[off][0] if off else None


def text_table_check(blob, strict=False):
    """'' when `blob` is a DS text table, else a sentence why not.

    Not `strict`, a slot past a 64 KiB window is not held against it."""
    n = len(blob)
    if n <= TEXT_TABLE:
        return "shorter than the 24,576-byte slot table"
    slots = struct.unpack_from("<%dI" % TEXT_SLOTS, blob, 0)
    used = 0
    for s in slots:
        if not s:
            continue
        if not strict and s >= n - 3 and n >= WINDOW and s < (64 << 20):
            continue        # past a 64 KiB identification window: unseen
        if not TEXT_TABLE <= s < n - 3 or blob[s:s + 3] != b"\0\0\0":
            return ("slot value %d does not land on a record inside the "
                    "file" % s)
        used += 1
    if not used:
        return "every slot is empty"
    return ""


def parse_text(blob):
    blob = bytes(blob)
    why = text_table_check(blob, strict=True)
    if why:
        raise ValueError("not a DS text table: %s" % why)
    slots = list(struct.unpack_from("<%dI" % TEXT_SLOTS, blob, 0))
    records = {}
    for s in sorted(set(x for x in slots if x)):
        end = blob.find(b"\0", s + 3)
        if end < 0:
            raise ValueError("the record at %d has no terminating NUL" % s)
        records[s] = (blob[s + 3:end].decode("cp1252", "replace"),
                      end + 1 - s)
    unref = []
    pos = TEXT_TABLE
    for s in sorted(records):
        if s > pos:
            unref.append((pos, s - pos))
        pos = max(pos, s + records[s][1])
    if pos < len(blob):
        unref.append((pos, len(blob) - pos))
    return TextTable(slots, records, unref, len(blob))


# ---------------------------------------------------------- curves ----
FORD_NAME = re.compile(r"^ford\d+_\d+\.dat$", re.I)


class Curves(object):
    def __init__(self, values, ramps, length):
        self.values = values
        self.ramps = ramps                # [(start, end)] half-open
        self.length = length


def parse_curves(blob):
    blob = bytes(blob)
    if len(blob) % 2 or not blob:
        raise ValueError("a u16 table has an even, non-zero length; this is "
                         "%d bytes" % len(blob))
    vals = list(struct.unpack_from("<%dH" % (len(blob) // 2), blob, 0))
    ramps = []
    start = 0
    for i in range(1, len(vals)):
        if vals[i] < vals[i - 1]:
            ramps.append((start, i))
            start = i
    ramps.append((start, len(vals)))
    return Curves(vals, ramps, len(blob))


# ------------------------------------------------------------- srl ----
class Srl(object):
    def __init__(self, head, regions, banner, length):
        self.head = head
        self.regions = regions
        self.banner = banner
        self.length = length


class Banner(object):
    def __init__(self, version, icon, titles, offset):
        self.version = version
        self.icon = icon                  # Picture or None
        self.titles = titles
        self.offset = offset


def parse_banner(blob, off):
    if off <= 0 or off + 0x840 > len(blob):
        return None
    version = struct.unpack_from("<H", blob, off)[0]
    bitmap = blob[off + 0x20:off + 0x220]
    pal = dsc.palette(blob, off + 0x220, 16)
    w, h, rgba = dsc.tile_sheet(bitmap, 4, pal, columns=4)
    titles = []
    for i in range(6):
        raw = blob[off + 0x240 + 0x100 * i:off + 0x340 + 0x100 * i]
        titles.append(raw.decode("utf-16-le", "replace").split("\0", 1)[0])
    return Banner(version, dsc.Picture("icon", w, h, rgba), titles, off)


def parse_srl(blob):
    blob = bytes(blob)
    head = nds.parse(blob[:nds.HEADER_SIZE])
    if head is None:
        raise ValueError("shorter than a DS ROM header")
    if not head.crc_ok:
        raise ValueError("not a DS ROM image: the header CRC-16 does not "
                         "match (stored 0x%04X)" % head.header_crc)
    regions = nds.regions(blob, head)
    for r in regions:
        if r.offset + r.size > len(blob):
            raise ValueError("ROM region %s (%d bytes at %d) runs past the "
                             "%d-byte file" % (r.name, r.size, r.offset,
                                               len(blob)))
    return Srl(head, regions, parse_banner(blob, head.banner_offset),
               len(blob))


# ------------------------------------------------------- raw .4x4 ----
class RawModel(object):
    def __init__(self, words, length):
        self.words = words
        self.length = length
        self.payload = None


def parse_raw_model(blob):
    blob = bytes(blob)
    if blob[:4] == dsc.MAGIC_PACKED:
        raise ValueError("this .4x4 is in the LZSS container; ds-container "
                         "reads it")
    if len(blob) < 16:
        raise ValueError("%d bytes is too short for a model set" % len(blob))
    a, b, cnt = struct.unpack_from("<HHI", blob, 0)
    if b != 4 or a not in (0x0400, 0x1000):
        raise ValueError("the leading words (0x%04X, %d) are not the model-set "
                         "pattern (0x0400 or 0x1000, then 4)" % (a, b))
    result=RawModel(struct.unpack_from("<4I", blob, 0), len(blob))
    result.payload=dsc.classify_packed(blob,".4x4")
    return result


# ---------------------------------------------------------- codecs ----
def _leaf(label, off, size, grade=provenance.INF, claim="", detail=""):
    return OutlineNode(label, kind=outline.LEAF, offset=off, size=size,
                       grade=grade, claim=claim, detail=detail)


@register
class DsTrackCodec(Codec):
    name = "ds-ngp"
    title = "Nintendo DS track package (RACE)"
    ext = (".ngp",)
    platform = "ds"
    claims = CLAIMS

    def parse(self, blob, ctx=None):
        return parse_ngp(blob)

    def sniff(self, blob):
        return False

    def validate(self, obj, ctx=None):
        c = Checker(self.name)
        for x in obj.layouts:
            if x.is_race:
                c.warn((x.route.offset, x.route.count)
                       == (x.repeat.offset, x.repeat.count), "RACE_ROUTE",
                       "layout %d names two different routes; a race names one "
                       "twice" % x.index, "dsdata.ngp")
            if x.widths.count:
                c.warn(x.widths.count == x.route.count, "ROUTE_WIDTHS",
                       "layout %d has %d route points and %d road widths"
                       % (x.index, x.route.count, x.widths.count),
                       "dsdata.ngp")
        c.count("layouts", len(obj.layouts))
        c.count("polylines", len(obj.all_lines()))
        c.count("points", sum(p.count for p in obj.all_lines()))
        return c.done()

    def spans(self, obj, blob, ctx=None):
        led = spans_mod.SpanLedger(len(blob), self.name)
        led.own(0, 4, "ngp/count", grade=provenance.OBS, claim="dsdata.ngp")
        for x in obj.layouts:
            led.own(x.offset, dsraces.RECORD, "ngp/layout %d" % x.index,
                    grade=provenance.OBS, claim="dsdata.ngp")
        for p in obj.all_lines():
            led.own(p.offset, _list_size(obj, p), "ngp/%s" % p.label,
                    grade=provenance.OBS, claim="dsdata.ngp")
        return led.seal()

    def outline(self, obj, ctx=None):
        root = OutlineNode(
            "DS track package", kind=outline.CONTAINER, offset=0,
            size=obj.length, grade=provenance.OBS, claim="dsdata.ngp",
            detail=", ".join(x.title for x in obj.layouts),
            fields=[("race layouts", len(obj.layouts)),
                    ("lists of points", len(obj.all_lines()))], obj=obj)
        for x in obj.layouts:
            node = OutlineNode(
                x.title, kind=outline.CONTAINER, offset=x.offset,
                size=dsraces.RECORD, grade=provenance.OBS, claim="dsdata.ngp",
                detail="race" if x.is_race else "crash",
                fields=[("route points", x.route.count),
                        ("road widths", x.widths.count),
                        ("traffic paths", len(x.traffic)),
                        ("camera flight points", x.flight.count),
                        ("second path points (reader not found)",
                         x.second.count),
                        ("pickups", len(x.pickups)),
                        ("crash ends", len(x.ends)),
                        ("road objects", len(x.objects))], obj=x)
            for p in x.lists():
                fields = [("points", p.count)]
                if p.vehicle:
                    fields.append(("traffic vehicle", p.vehicle))
                node.add(OutlineNode(
                    p.label, kind=outline.LEAF, offset=p.offset,
                    size=_list_size(obj, p), grade=provenance.OBS,
                    claim="dsdata.ngp", detail="%d points" % p.count,
                    fields=fields, obj=p))
            root.add(node)
        return root

    def previews(self, obj, ctx=None):
        track = _base(_source(ctx)).rsplit(".", 1)[0]
        nodes, edges = [], []
        for _layout, mesh in dsraces.meshes(track, obj.layouts):
            base = len(nodes)
            nodes.extend((x, y, z, "%s/%d" % (mesh.name, i))
                         for i, (x, y, z) in enumerate(mesh.vertices))
            edges.extend((base + a, base + b) for a, b in mesh.segments)
        return {preview.GRAPH: [preview.GraphTrack(
                    "race layouts", nodes, edges,
                    note="positions in the track's own world, 128 units to a "
                         "meter (inferred)", obj=obj)],
                preview.SCENE: dsraces.scene(track, obj.layouts)}


@register
class DsGridCodec(Codec):
    name = "ds-grid"
    title = "Nintendo DS grid with point stencils"
    ext = (".rgd", ".con")
    platform = "ds"
    claims = CLAIMS

    def parse(self, blob, ctx=None):
        return parse_grid(blob)

    def sniff(self, blob):
        return False

    def validate(self, obj, ctx=None):
        c = Checker(self.name)
        used = [v for v in obj.cells if v != obj.empty]
        if obj.cell_size == 2:
            c.warn(len(set(used)) == len(used), "CELL_UNIQUE",
                   "%d non-empty cells share numbers" % (len(used)
                                                        - len(set(used))),
                   "dsdata.grid")
        c.count("cells", len(obj.cells))
        c.count("non_empty_cells", len(used))
        return c.done()

    def spans(self, obj, blob, ctx=None):
        led = spans_mod.SpanLedger(len(blob), self.name)
        led.own(0, 76, "grid/head", grade=provenance.OBS, claim="dsdata.grid")
        led.own(76, obj.grid_off - 76, "grid/stencils", grade=provenance.OBS,
                claim="dsdata.grid")
        if obj.length > obj.grid_off:
            led.own(obj.grid_off, obj.length - obj.grid_off, "grid/cells",
                    grade=provenance.OBS, claim="dsdata.grid")
        return led.seal()

    def outline(self, obj, ctx=None):
        root = OutlineNode(
            "DS grid", kind=outline.CONTAINER, offset=0, size=obj.length,
            grade=provenance.OBS, claim="dsdata.grid",
            detail="%d x %d cells, 16 stencils" % (obj.width, obj.height),
            fields=[("width", obj.width), ("height", obj.height),
                    ("bytes per cell", obj.cell_size),
                    ("non-empty cells",
                     sum(1 for v in obj.cells if v != obj.empty))], obj=obj)
        root.add(_leaf("head", 0, 76, provenance.OBS, "dsdata.grid"))
        st = OutlineNode("stencils", kind=outline.CONTAINER, offset=76,
                         size=obj.grid_off - 76, grade=provenance.OBS,
                         claim="dsdata.grid")
        for i, pts in enumerate(obj.stencils):
            st.add(_leaf("stencil %d" % i, obj.stencil_offsets[i],
                         2 + 2 * len(pts), provenance.OBS, "dsdata.grid",
                         "%d points" % len(pts)))
        root.add(st)
        root.add(_leaf("cells", obj.grid_off, obj.length - obj.grid_off,
                       provenance.OBS, "dsdata.grid"))
        return root

    def previews(self, obj, ctx=None):
        return {preview.IMAGE: [grid_picture(obj).track(),
                                stencil_picture(obj).track()]}


@register
class DsTextCodec(Codec):
    name = "ds-text"
    title = "Nintendo DS text table (6 languages)"
    weak_ext = (".bin",)
    platform = "ds"
    claims = CLAIMS

    def sniff(self, blob):
        # A content check strong enough to stand without the name: 6,144
        # slots, each zero or landing on three zero bytes inside the file.
        return not text_table_check(blob) if blob else False

    def parse(self, blob, ctx=None):
        return parse_text(blob)

    def validate(self, obj, ctx=None):
        c = Checker(self.name)
        c.count("strings", len(obj.records))
        c.count("ids", sum(1 for i in range(TEXT_IDS)
                           if any(obj.slots[i * 6:i * 6 + 6])))
        if obj.unreferenced:
            c.note("UNREFERENCED", "%d runs of bytes (%d bytes) are named by "
                   "no slot; carried" % (len(obj.unreferenced),
                                         sum(s for _, s in obj.unreferenced)),
                   "dsdata.text")
        return c.done()

    def spans(self, obj, blob, ctx=None):
        led = spans_mod.SpanLedger(len(blob), self.name)
        led.own(0, TEXT_TABLE, "text/slots", grade=provenance.OBS,
                claim="dsdata.text")
        for off, (text, size) in sorted(obj.records.items()):
            led.own(off, size, "text/record@%d" % off, grade=provenance.OBS,
                    claim="dsdata.text")
        return led.seal(reason=spans_mod.UNKNOWN, owner="text/(unreferenced)")

    def outline(self, obj, ctx=None):
        root = OutlineNode(
            "DS text table", kind=outline.CONTAINER, offset=0,
            size=obj.length, grade=provenance.OBS, claim="dsdata.text",
            detail="%d strings" % len(obj.records),
            fields=[("languages", ", ".join(LANGUAGES)),
                    ("strings", len(obj.records)),
                    ("unreferenced runs", len(obj.unreferenced))], obj=obj)
        shown = 0
        for sid in range(TEXT_IDS):
            row = obj.slots[sid * 6:sid * 6 + 6]
            if not any(row):
                continue
            node = OutlineNode("id %d" % sid, kind=outline.LEAF,
                               offset=sid * 24, size=24, grade=provenance.OBS,
                               claim="dsdata.text",
                               detail=obj.string(sid) or "",
                               fields=[(LANGUAGES[k], obj.records[o][0])
                                       for k, o in enumerate(row) if o])
            root.add(node)
            shown += 1
            if shown >= 400:
                root.add(OutlineNode("...", kind=outline.LEAF,
                                     detail="the text view lists every id"))
                break
        return root

    def previews(self, obj, ctx=None):
        from . import plaintext
        lines = []
        for sid in range(TEXT_IDS):
            row = obj.slots[sid * 6:sid * 6 + 6]
            for k, o in enumerate(row):
                if o:
                    lines.append("%4d %-8s %s" % (sid, LANGUAGES[k][:7],
                                                  obj.records[o][0]))
        text = "\n".join(lines)
        return {TEXT: [plaintext.TextTrack("strings", text=text,
                                           encoding="cp1252",
                                           lines=len(lines), obj=obj)]}


@register
class DsCurveCodec(Codec):
    name = "ds-curves"
    title = "Nintendo DS u16 ramp table (ford#_###.dat)"
    platform = "ds"
    claims = CLAIMS

    def match(self, path=None, blob=None):
        if path and FORD_NAME.match(_base(path)):
            return Match(self, DECLARED, "file name ford#_###.dat")
        return None

    def parse(self, blob, ctx=None):
        return parse_curves(blob)

    def validate(self, obj, ctx=None):
        c = Checker(self.name)
        c.count("values", len(obj.values))
        c.count("ramps", len(obj.ramps))
        c.note("ROLE_UNMEASURED", "what the ramps drive is unmeasured")
        return c.done()

    def spans(self, obj, blob, ctx=None):
        led = spans_mod.SpanLedger(len(blob), self.name)
        led.own(0, len(blob), "curves/values", grade=provenance.OBS)
        return led.seal()

    def outline(self, obj, ctx=None):
        root = OutlineNode("u16 ramps", kind=outline.CONTAINER, offset=0,
                           size=obj.length, grade=provenance.OBS,
                           detail="%d values in %d ramps"
                                  % (len(obj.values), len(obj.ramps)),
                           fields=[("values", len(obj.values)),
                                   ("ramps", len(obj.ramps))], obj=obj)
        for i, (a, b) in enumerate(obj.ramps):
            seg = obj.values[a:b]
            root.add(OutlineNode(
                "ramp %d" % i, kind=outline.LEAF, offset=2 * a,
                size=2 * (b - a), grade=provenance.OBS,
                detail="%d values, %d .. %d" % (b - a, seg[0], seg[-1])))
        return root


@register
class DsSrlCodec(Codec):
    name = "ds-srl"
    title = "Nintendo DS ROM image (.srl)"
    ext = (".srl",)
    platform = "ds"
    needs_whole_file = True
    claims = CLAIMS

    def parse(self, blob, ctx=None):
        return parse_srl(blob)

    def sniff(self, blob):
        return False

    def validate(self, obj, ctx=None):
        c = Checker(self.name)
        c.note("CODE_NOT_DISASSEMBLED", "ARM9 and ARM7 are listed as members; "
               "the code is not read here", "dsdata.srl")
        c.warn(obj.banner is not None, "NO_BANNER",
               "the banner offset does not hold a banner", "dsdata.srl")
        return c.done()

    def spans(self, obj, blob, ctx=None):
        led = spans_mod.SpanLedger(len(blob), self.name)
        for r in obj.regions:
            if r.size:
                if r.name in ("header", "banner"):
                    led.own(r.offset, r.size, "srl/%s" % r.name,
                            grade=provenance.OBS, claim="dsdata.srl")
                else:
                    led.carry(r.offset, r.size, "srl/%s" % r.name,
                              reason=spans_mod.NOT_MODELLED,
                              detail="a member; not read here")
        return led.seal(reason=spans_mod.PADDING, owner="srl/(unused)")

    def outline(self, obj, ctx=None):
        h = obj.head
        root = OutlineNode(
            "DS ROM image", kind=outline.CONTAINER, offset=0,
            size=obj.length, grade=provenance.OBS, claim="dsdata.srl",
            detail="%s (%s)" % (h.title, h.game_code),
            fields=[("title", h.title), ("game code", h.game_code),
                    ("maker code", h.maker_code),
                    ("header CRC", "valid" if h.crc_ok else "INVALID"),
                    ("filesystem", "none (FNT %d bytes, FAT %d)"
                     % (h.fnt_size, h.fat_size))]
                   + ([("banner titles", " | ".join(obj.banner.titles))]
                      if obj.banner else []), obj=obj)
        for r in obj.regions:
            root.add(OutlineNode(r.name, kind=outline.FILE, offset=r.offset,
                                 size=r.size, grade=provenance.OBS,
                                 claim="dsdata.srl", detail=r.why))
        return root

    def members(self, obj, ctx=None):
        return [locator_mod.Member(r.name, label=r.name, kind=outline.FILE,
                                   opens=r.size > 0, size=r.size,
                                   extent=(r.offset, r.size), obj=r)
                for r in obj.regions]

    def previews(self, obj, ctx=None):
        if obj.banner is None or obj.banner.icon is None:
            return {}
        return {preview.IMAGE: [obj.banner.icon.track()]}


@register
class DsRawModelCodec(Codec):
    name = "ds-model"
    title = "Nintendo DS 4x4 compressed texture, unpacked"
    ext = (".4x4",)
    platform = "ds"
    claims = CLAIMS

    def parse(self, blob, ctx=None):
        return parse_raw_model(blob)

    def sniff(self, blob):
        return False

    def validate(self, obj, ctx=None):
        c = Checker(self.name)
        if obj.payload.kind=="texture":c.count("images",len(obj.payload.pictures))
        else:c.note("PAYLOAD_UNDECODED", "4x4 texture dimension/layout unmeasured")
        return c.done()

    def outline(self, obj, ctx=None):
        return OutlineNode(
            "DS 4x4 compressed texture (unpacked)", kind=outline.LEAF, offset=0,
            size=obj.length, grade=provenance.INF,
            detail="decoded texture" if obj.payload.kind=="texture" else "dimension/layout unmeasured",
            fields=[("word %d (unmeasured)" % i, "0x%08X" % w)
                    for i, w in enumerate(obj.words)], obj=obj)

    def previews(self,obj,ctx=None):
        tracks=[p.track() for p in obj.payload.pictures]
        source=getattr(ctx,'source','') if ctx is not None else ''
        if source:
            from ..tools import dspages
            result=dspages.pages_for(source,obj)
            tracks=list(result.tracks)+tracks
        return {preview.IMAGE:tracks} if tracks else {}
