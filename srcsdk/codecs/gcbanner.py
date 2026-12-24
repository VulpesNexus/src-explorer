"""
srcsdk.codecs.gcbanner — GameCube disc banners (`opening.bnr`, `BNR1`/`BNR2`).

Nintendo's banner, as the GameCube main menu shows it: a 96 x 32 picture and
the game's name, maker and description. Documented in the community's Yet
Another GameCube Documentation and matched by every file here:

    +0x0000  "BNR1" (one description) or "BNR2" (six, PAL)
    +0x0004  0x1C bytes, zero
    +0x0020  0x1800 bytes  picture, 96 x 32 RGB5A3, 4 x 4 tiles, big-endian
    +0x1820  description record(s), 0x140 bytes each:
             short name[32], short maker[32], long name[64], long maker[64],
             description[128]

`BNR2` is the PAL form and carries six records in the order English, German,
French, Spanish, Italian, Dutch, in Windows-1252. A `BNR1` is used on both
American and Japanese discs, and its encoding follows the disc's region
(Shift-JIS in Japan, Windows-1252 elsewhere), which the banner does not state:
its text is decoded as Windows-1252, and a `BNR1` record holding any byte above
0x7F says so in its outline row and in validation instead of being silently
reinterpreted.

RGB5A3: a pixel with bit 15 set is RGB555, opaque; otherwise bits 12-14 are a
3-bit alpha and the rest RGB444.

Measured 2026-10-23 over the census population (5 files: 4 `BNR1`, 1 `BNR2`):
**5 parse**, 0 refused, 0 fail. The four `BNR1` texts are ASCII; the `BNR2`
(Burnout 1 PAL) decodes with its accents intact (ß, à, é, ’), and its sixth,
Dutch, record repeats the English text.

Stdlib-only.
"""
import struct

from .base import Codec, register
from ..core import outline, preview, provenance
from ..core import spans as spans_mod
from ..core.outline import OutlineNode
from ..validate.framework import Checker

MAGICS = (b"BNR1", b"BNR2")
IMAGE_OFFSET = 0x20
WIDTH, HEIGHT = 96, 32
IMAGE_SIZE = WIDTH * HEIGHT * 2
TEXT_OFFSET = IMAGE_OFFSET + IMAGE_SIZE           # 0x1820
RECORD = 0x140
FIELDS = (("short name", 0, 32), ("short maker", 32, 32),
          ("long name", 64, 64), ("long maker", 128, 64),
          ("description", 192, 128))
LANGUAGES = ("English", "German", "French", "Spanish", "Italian", "Dutch")

CLAIMS = (
    provenance.Claim(
        "bnr.layout",
        "GameCube banner: 'BNR1'/'BNR2', 28 zero bytes, a 96x32 RGB5A3 "
        "picture in 4x4 tiles, then one (BNR1) or six (BNR2) 0x140-byte "
        "description records.",
        provenance.OBS, ("Burnout 1 GC", "Burnout 2 GC"),
        "Census population 2026-10-23: 4 BNR1 files are 6,496 bytes and 1 "
        "BNR2 file 8,096 bytes, exactly 0x1820 + n x 0x140; bytes 4..0x1F are "
        "zero on 5 of 5.",
        "python -m unittest srcsdk.tests.test_gcbanner",
        witnesses=(provenance.COMMUNITY, provenance.REVERSED)),
)


def _rgb5a3(v):
    if v & 0x8000:
        r, g, b = (v >> 10) & 31, (v >> 5) & 31, v & 31
        return ((r << 3) | (r >> 2), (g << 3) | (g >> 2),
                (b << 3) | (b >> 2), 255)
    a = (v >> 12) & 7
    return (((v >> 8) & 15) * 17, ((v >> 4) & 15) * 17, (v & 15) * 17,
            (a << 5) | (a << 2) | (a >> 1))


def decode_rgb5a3(data, width, height):
    """Tiled (4 x 4) big-endian RGB5A3 -> RGBA8888, row-major."""
    out = bytearray(width * height * 4)
    pos = 0
    for ty in range(0, height, 4):
        for tx in range(0, width, 4):
            for y in range(ty, ty + 4):
                for x in range(tx, tx + 4):
                    v = struct.unpack_from(">H", data, pos)[0]
                    pos += 2
                    if x < width and y < height:
                        o = (y * width + x) * 4
                        out[o:o + 4] = bytes(_rgb5a3(v))
    return bytes(out)


class Banner(object):
    def __init__(self, magic, records, pad_zero, image, length):
        self.magic = magic
        self.records = records          # [{field: (text, raw)}]
        self.pad_zero = pad_zero
        self.image = image              # the raw 0x1800 bytes
        self.length = length

    @property
    def name(self):
        return self.records[0]["long name"][0] if self.records else ""

    def rgba(self):
        return decode_rgb5a3(self.image, WIDTH, HEIGHT)

    def __repr__(self):
        return "Banner(%s, %r)" % (self.magic.decode(), self.name)


def parse_banner(blob):
    blob = bytes(blob)
    magic = blob[:4]
    if magic not in MAGICS:
        raise ValueError("not a GameCube banner: the file begins %s, not "
                         "'BNR1' or 'BNR2'" % magic.hex(" "))
    count = 1 if magic == b"BNR1" else 6
    need = TEXT_OFFSET + count * RECORD
    if len(blob) < need:
        raise ValueError("a %s banner is %d bytes; this one is %d"
                         % (magic.decode(), need, len(blob)))
    records = []
    for i in range(count):
        base = TEXT_OFFSET + i * RECORD
        rec = {}
        for label, off, size in FIELDS:
            raw = blob[base + off:base + off + size].split(b"\0", 1)[0]
            rec[label] = (raw.decode("cp1252", "replace"), raw)
        records.append(rec)
    return Banner(magic, records, not blob[4:IMAGE_OFFSET].strip(b"\0"),
                  blob[IMAGE_OFFSET:TEXT_OFFSET], len(blob))


@register
class GcBannerCodec(Codec):
    name = "bnr"
    ext = (".bnr",)
    magic = b"BNR1"
    platform = "gc"
    title = "GameCube disc banner"
    claims = CLAIMS

    def match_magic(self, blob):
        return blob is not None and bytes(blob[:4]) in MAGICS

    def sniff(self, blob):
        return self.match_magic(blob)

    def parse(self, blob, ctx=None):
        return parse_banner(blob)

    def validate(self, obj, ctx=None):
        c = Checker("bnr")
        c.warn(obj.pad_zero, "PADDING", "bytes 4..0x1F are not zero",
               "bnr.layout")
        expect = TEXT_OFFSET + len(obj.records) * RECORD
        c.warn(obj.length == expect, "SIZE", "%d bytes; the layout is %d"
               % (obj.length, expect), "bnr.layout")
        nonascii = [label for rec in obj.records for label, (t, raw)
                    in rec.items() if any(b > 0x7F for b in raw)
                    and obj.magic == b"BNR1"]
        c.warn(not nonascii, "TEXT_ENCODING",
               "non-ASCII BNR1 text shown as Windows-1252; the disc region "
               "decides the real encoding: %s" % ", ".join(sorted(set(nonascii))),
               "bnr.layout")
        return c.done()

    def spans(self, obj, blob, ctx=None):
        led = spans_mod.SpanLedger(len(blob), self.name)
        led.own(0, IMAGE_OFFSET, "bnr/header", claim="bnr.layout")
        led.own(IMAGE_OFFSET, IMAGE_SIZE, "bnr/picture", claim="bnr.layout")
        for i in range(len(obj.records)):
            led.own(TEXT_OFFSET + i * RECORD, RECORD, "bnr/text/%d" % i,
                    claim="bnr.layout")
        return led.seal(reason=spans_mod.UNKNOWN, owner="bnr/(trailing)")

    def outline(self, obj, ctx=None):
        root = OutlineNode(
            "GameCube banner", kind=outline.CONTAINER, offset=0,
            size=obj.length, grade=provenance.OBS, claim="bnr.layout",
            detail="%s: %s" % (obj.magic.decode(), obj.name),
            fields=[("magic", obj.magic.decode()),
                    ("records", len(obj.records)),
                    ("picture", "%d x %d RGB5A3" % (WIDTH, HEIGHT))], obj=obj)
        root.add(OutlineNode("picture", kind=outline.TEXTURE,
                             offset=IMAGE_OFFSET, size=IMAGE_SIZE,
                             claim="bnr.layout",
                             detail="%d x %d RGB5A3" % (WIDTH, HEIGHT)))
        for i, rec in enumerate(obj.records):
            lang = LANGUAGES[i] if len(obj.records) == 6 else "text"
            fields = []
            for label, (text, raw) in rec.items():
                flag = (" [non-ASCII; region decides the encoding]"
                        if obj.magic == b"BNR1"
                        and any(b > 0x7F for b in raw) else "")
                fields.append((label, text + flag))
            root.add(OutlineNode(lang, kind=outline.LEAF,
                                 offset=TEXT_OFFSET + i * RECORD,
                                 size=RECORD, claim="bnr.layout",
                                 detail=rec["long name"][0], fields=fields))
        return root

    def previews(self, obj, ctx=None):
        return {preview.IMAGE: [preview.ImageTrack(
            "banner", width=WIDTH, height=HEIGHT, rgba=obj.rgba(), obj=obj)]}
