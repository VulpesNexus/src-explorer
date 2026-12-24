"""
srcsdk.codecs.ps2iconsys — PS2 memory-card save descriptors (`icon.sys`, `PS2D`).

Sony's documented `icon.sys`: what the PS2 browser shows for a save — the title,
the background, the lighting of the 3D icon, and the names of the three icon
models. Burnout 3, Revenge and Dominator carry it on disc under `IOP/` and
`CNF/` (58 files in the census), and every one of them describes the same
save: Sony's network-configuration file (decoded titles: "Your Network
Configuration" on 22, its Japanese form on 36; icon `SYS_NET.ICO` on 58).
A fixed 964-byte record:

    +0x000  "PS2D"
    +0x004  u16     reserved
    +0x006  u16     byte offset of the title's second line
    +0x008  u32     reserved
    +0x00C  u32     background transparency (0..128)
    +0x010  4 x {u32 R, G, B, A}   background corner colors (TL, TR, BL, BR)
    +0x050  3 x {f32 x, y, z, w}   light directions
    +0x080  3 x {f32 r, g, b, a}   light colors
    +0x0B0  {f32 r, g, b, a}       ambient light
    +0x0C0  68 bytes  title, Shift-JIS, NUL-padded
    +0x104  64 bytes  list icon file name
    +0x144  64 bytes  copy icon file name
    +0x184  64 bytes  delete icon file name
    +0x1C4  512 bytes reserved

The image view is the background as the four corner colors define it, a
bilinear blend at 64 x 64; it is a rendering of the declared colors, not a
capture of the console's browser. The icon models themselves are separate
`.ico` files this codec only names.

Measured 2026-10-23 over the census population (58 files): **58 parse**, 0
refused, 0 fail.

Stdlib-only.
"""
import struct

from .base import Codec, register
from ..core import outline, preview, provenance
from ..core import spans as spans_mod
from ..core.outline import OutlineNode
from ..validate.framework import Checker

MAGIC = b"PS2D"
SIZE = 964
TITLE = (0xC0, 68)
ICONS = (("list icon", 0x104), ("copy icon", 0x144), ("delete icon", 0x184))
ICON_NAME = 64
RESERVED = (0x1C4, 512)
GRADIENT = 64

CLAIMS = (
    provenance.Claim(
        "ps2d.record",
        "icon.sys is a 964-byte 'PS2D' record: transparency, four corner "
        "colors, three light directions and colors, ambient light, a 68-byte "
        "Shift-JIS title with a line-break offset, and three 64-byte icon "
        "file names.",
        provenance.OBS, ("Burnout 3 PS2", "Revenge PS2", "Dominator PS2"),
        "Census population 2026-10-23: 58 of 58 are exactly 964 bytes, the "
        "line-break offset falls inside the title on 58 of 58 and every icon "
        "name is printable ASCII.",
        "python -m unittest srcsdk.tests.test_ps2iconsys",
        witnesses=(provenance.COMMUNITY, provenance.REVERSED)),
)


def _cstr(raw):
    return raw.split(b"\0", 1)[0]


class IconSys(object):
    def __init__(self, blob):
        (self.reserved0, self.line_break, self.reserved1,
         self.transparency) = struct.unpack_from("<HHII", blob, 4)
        self.corners = [struct.unpack_from("<4I", blob, 0x10 + 16 * i)
                        for i in range(4)]
        self.light_dirs = [struct.unpack_from("<4f", blob, 0x50 + 16 * i)
                           for i in range(3)]
        self.light_colors = [struct.unpack_from("<4f", blob, 0x80 + 16 * i)
                             for i in range(3)]
        self.ambient = struct.unpack_from("<4f", blob, 0xB0)
        self.title_raw = _cstr(blob[TITLE[0]:TITLE[0] + TITLE[1]])
        self.icons = [(label, _cstr(blob[o:o + ICON_NAME]).decode(
            "latin-1")) for label, o in ICONS]
        self.reserved_zero = not blob[RESERVED[0]:RESERVED[0] + RESERVED[1]] \
            .strip(b"\0")
        self.length = len(blob)

    @property
    def title_lines(self):
        """The title split at the line-break offset, decoded as Shift-JIS."""
        raw = self.title_raw
        cut = self.line_break if 0 < self.line_break <= len(raw) else len(raw)
        return [part.decode("shift_jis", "replace")
                for part in (raw[:cut], raw[cut:]) if part]

    @property
    def title(self):
        return " / ".join(self.title_lines)

    def gradient(self, size=GRADIENT):
        """RGBA8888 bilinear blend of the four corner colors."""
        (tl, tr, bl, br) = [tuple(min(255, v) for v in c[:3])
                            for c in self.corners]
        out = bytearray(size * size * 4)
        d = float(max(1, size - 1))
        for y in range(size):
            fy = y / d
            for x in range(size):
                fx = x / d
                o = (y * size + x) * 4
                for k in range(3):
                    top = tl[k] + (tr[k] - tl[k]) * fx
                    bot = bl[k] + (br[k] - bl[k]) * fx
                    out[o + k] = int(round(top + (bot - top) * fy))
                out[o + 3] = 255
        return bytes(out)

    def __repr__(self):
        return "IconSys(%r)" % self.title


def parse_iconsys(blob):
    blob = bytes(blob)
    if blob[:4] != MAGIC:
        raise ValueError("not a PS2 icon.sys: the file begins %s, not 'PS2D'"
                         % blob[:4].hex(" "))
    if len(blob) < SIZE:
        raise ValueError("PS2 icon.sys is 964 bytes; this one is %d"
                         % len(blob))
    return IconSys(blob)


@register
class Ps2IconSysCodec(Codec):
    name = "ps2d"
    ext = ()
    weak_ext = (".sys",)
    magic = MAGIC
    platform = "ps2"
    title = "PS2 save descriptor (icon.sys)"
    claims = CLAIMS

    def parse(self, blob, ctx=None):
        return parse_iconsys(blob)

    def validate(self, obj, ctx=None):
        c = Checker("ps2d")
        c.warn(obj.length == SIZE, "SIZE",
               "%d bytes; the record is 964" % obj.length, "ps2d.record")
        c.error(obj.line_break <= len(obj.title_raw), "LINE_BREAK",
                "line-break offset %d is past the %d-byte title"
                % (obj.line_break, len(obj.title_raw)), "ps2d.record")
        c.warn(obj.transparency <= 128, "TRANSPARENCY",
               "background transparency %d exceeds 128" % obj.transparency,
               "ps2d.record")
        bad = [n for _l, n in obj.icons
               if any(not 32 <= ord(ch) < 127 for ch in n)]
        c.error(not bad, "ICON_NAME", "icon names not printable ASCII: %r"
                % bad, "ps2d.record")
        c.warn(obj.reserved_zero, "RESERVED", "the 512 reserved bytes are "
               "not zero", "ps2d.record")
        return c.done()

    def spans(self, obj, blob, ctx=None):
        led = spans_mod.SpanLedger(len(blob), self.name)
        led.own(0, RESERVED[0], "ps2d/record", claim="ps2d.record")
        led.own(RESERVED[0], RESERVED[1], "ps2d/reserved",
                claim="ps2d.record")
        return led.seal(reason=spans_mod.UNKNOWN, owner="ps2d/(trailing)")

    def outline(self, obj, ctx=None):
        def rgba(c):
            return "(%d, %d, %d, %d)" % c

        def vec(v):
            return "(%s)" % ", ".join("%.3f" % f for f in v)

        root = OutlineNode(
            "PS2 save descriptor", kind=outline.CONTAINER, offset=0,
            size=obj.length, grade=provenance.OBS, claim="ps2d.record",
            detail=obj.title,
            fields=[("title", obj.title),
                    ("line break offset", obj.line_break),
                    ("background transparency", obj.transparency)]
                   + [(label, name) for label, name in obj.icons],
            obj=obj)
        head = root.add(OutlineNode("background", kind=outline.LEAF,
                                    offset=0x0C, size=0x44,
                                    claim="ps2d.record",
                                    fields=[("transparency",
                                             obj.transparency)]
                                    + [(n, rgba(c)) for n, c in zip(
                                        ("top left", "top right",
                                         "bottom left", "bottom right"),
                                        obj.corners)]))
        head.detail = rgba(obj.corners[0])
        root.add(OutlineNode("lighting", kind=outline.LEAF, offset=0x50,
                             size=0x70, claim="ps2d.record",
                             fields=[("direction %d" % i, vec(v))
                                     for i, v in enumerate(obj.light_dirs)]
                             + [("color %d" % i, vec(v))
                                for i, v in enumerate(obj.light_colors)]
                             + [("ambient", vec(obj.ambient))]))
        root.add(OutlineNode("title", kind=outline.LEAF, offset=TITLE[0],
                             size=TITLE[1], claim="ps2d.record",
                             detail=obj.title,
                             fields=[("line %d" % (i + 1), t)
                                     for i, t in enumerate(obj.title_lines)]))
        for label, off in ICONS:
            name = dict(obj.icons)[label]
            root.add(OutlineNode(label, kind=outline.LEAF, offset=off,
                                 size=ICON_NAME, claim="ps2d.record",
                                 detail=name))
        return root

    def previews(self, obj, ctx=None):
        return {preview.IMAGE: [preview.ImageTrack(
            "background (corner colors)", width=GRADIENT, height=GRADIENT,
            rgba=obj.gradient(),
            note="A blend of the four declared corner colors; the console "
                 "draws its own background from them.", obj=obj)]}
