"""
srcsdk.codecs.dsbanner — the banner of a Nintendo DS cartridge.

What the console's own menu shows of a game: an icon and its name in six
languages. The cartridge header points at it; `core.discfs` lists it as
`/cartridge/banner.bin`. The layout is in GBATEK and holds on every banner
here:

    +0x000  u16 version (1), u16 CRC-16 of +0x020..+0x83F, zeros
    +0x020  0x200 bytes  icon, 32 x 32, 4-bit, 8 x 8 tiles, low nibble first
    +0x220  16 colors    BGR555; the first is clear
    +0x240  six names    0x100 bytes each, UTF-16LE, up to three lines:
                         Japanese, English, French, German, Italian, Spanish

Later versions add Chinese (2), Korean (3), and an animated icon (0x103);
none is held, and one is refused rather than read as version 1.

Stdlib-only.
"""
import struct

from .base import Codec, register
from ..bin import nds
from ..core import outline, preview, provenance
from ..core import spans as spans_mod
from ..core.outline import OutlineNode
from ..validate.framework import Checker

SIZE = 0x840
ICON, PALETTE, NAMES = 0x20, 0x220, 0x240
NAME = 0x100
SIDE = 32
LANGUAGES = ("Japanese", "English", "French", "German", "Italian", "Spanish")

CLAIMS = (
    provenance.Claim(
        "dsbanner.layout",
        "DS banner, version 1: CRC-16 of +0x20..+0x83F at +2, a 32 x 32 "
        "4-bit icon in 8 x 8 tiles, 16 BGR555 colors, six UTF-16LE names of "
        "0x100 bytes.",
        provenance.OBS, ("Burnout Legends DS",),
        "The CRC holds on every banner held, those of the nine programs in "
        "the menus folder included.",
        "python -m unittest srcsdk.tests.test_dsbanner",
        witnesses=(provenance.COMMUNITY, provenance.REVERSED)),
)


class Banner(object):
    def __init__(self, icon, colors, names, length):
        self.icon, self.colors = icon, colors
        self.names = names                      # in the order of LANGUAGES
        self.length = length

    @property
    def name(self):
        return " ".join(self.names[1].split("\n"))

    def rgba(self):
        out = bytearray(SIDE * SIDE * 4)
        for i, byte in enumerate(self.icon):
            tile, at = divmod(i, 32)
            y = tile // 4 * 8 + at // 4
            for half, index in enumerate((byte & 15, byte >> 4)):
                x = tile % 4 * 8 + at % 4 * 2 + half
                v = self.colors[index]
                o = (y * SIDE + x) * 4
                out[o:o + 4] = bytes(
                    [c << 3 | c >> 2 for c in (v & 31, v >> 5 & 31,
                                               v >> 10 & 31)]
                    + [255 if index else 0])
        return bytes(out)


def is_banner(blob):
    """A version-1 banner whose checksum holds: 1 in 65,536 by chance."""
    if blob is None or len(blob) < SIZE:
        return False
    version, crc = struct.unpack_from("<2H", blob, 0)
    return version == 1 and nds.crc16(bytes(blob[ICON:SIZE])) == crc


def parse_banner(blob):
    blob = bytes(blob)
    if not is_banner(blob):
        raise ValueError("not a version-1 DS banner: %s" % (
            "it is %d bytes of at least %d" % (len(blob), SIZE)
            if len(blob) < SIZE else "its version or its checksum differs"))
    names = [blob[at:at + NAME].decode("utf-16-le", "replace").split("\0")[0]
             for at in range(NAMES, SIZE, NAME)]
    return Banner(blob[ICON:PALETTE], struct.unpack_from("<16H", blob, PALETTE),
                  names, len(blob))


@register
class DsBannerCodec(Codec):
    name = "ds-banner"
    ext = ()
    platform = "ds"
    title = "Nintendo DS title banner"
    claims = CLAIMS

    def sniff(self, blob):
        return is_banner(blob)

    def parse(self, blob, ctx=None):
        return parse_banner(blob)

    def validate(self, obj, ctx=None):
        c = Checker(self.name)
        c.warn(obj.length in (SIZE, 0x840 + 0x1C0), "SIZE",
               "%d bytes; a version-1 banner is %d" % (obj.length, SIZE),
               "dsbanner.layout")
        return c.done()

    def spans(self, obj, blob, ctx=None):
        led = spans_mod.SpanLedger(len(blob), self.name)
        led.own(0, ICON, "ds-banner/header", claim="dsbanner.layout")
        led.own(ICON, PALETTE - ICON, "ds-banner/icon", claim="dsbanner.layout")
        led.own(PALETTE, NAMES - PALETTE, "ds-banner/colors",
                claim="dsbanner.layout")
        led.own(NAMES, SIZE - NAMES, "ds-banner/names", claim="dsbanner.layout")
        return led.seal(reason=spans_mod.UNKNOWN, owner="ds-banner/(trailing)")

    def outline(self, obj, ctx=None):
        root = OutlineNode(
            "Nintendo DS title banner", kind=outline.CONTAINER, offset=0,
            size=obj.length, grade=provenance.OBS, claim="dsbanner.layout",
            detail=obj.name, obj=obj)
        root.add(OutlineNode(
            "icon", kind=outline.TEXTURE, offset=ICON, size=PALETTE - ICON,
            claim="dsbanner.layout", detail="%d x %d, 4-bit" % (SIDE, SIDE)))
        for i, name in enumerate(obj.names):
            root.add(OutlineNode(
                LANGUAGES[i], kind=outline.LEAF, offset=NAMES + i * NAME,
                size=NAME, claim="dsbanner.layout",
                detail=" / ".join(name.split("\n")),
                fields=[("name", " / ".join(name.split("\n")))]))
        return root

    def previews(self, obj, ctx=None):
        from . import plaintext
        lines = ["%s: %s" % (LANGUAGES[i], " / ".join(name.split("\n")))
                 for i, name in enumerate(obj.names)]
        return {preview.IMAGE: [preview.ImageTrack(
                    "icon", width=SIDE, height=SIDE, rgba=obj.rgba(),
                    obj=obj)],
                preview.TEXT: [plaintext.TextTrack(
                    "names", text="\n".join(lines), encoding="utf-16-le",
                    lines=len(lines), obj=obj)]}
