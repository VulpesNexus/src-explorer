"""
srcsdk.codecs.demodisc — two files a Sony Europe demo-disc menu put on the
Burnout Revenge PAL demo (`SCEE_DD/GRAPHICS.DDP`, `SCEE_DD/CONFIG.DD2`).
Census 2026-10-23: one of each. Sony's, not Criterion's.

`ddp` — `GRAPHICS.DDP`, a package of raw images:

    +0x00  NUL-terminated decimal text: a version ("100"), an entry count,
           then per entry its name, offset and size ("larrow", "0", "4096",
           ...), zero-padded to 0x80
    +0x80  the entries' bytes at their stated offsets
    end    one byte 0x0A after the last entry (carried)

  Each entry is 32-bit RGBA with PS2 alpha (0..0x80, doubled here). The file
  states no dimensions: a square size is read as square (4,096 = 32 x 32),
  and a 2:1 one as whichever orientation lines its rows up (*inferred*).

`dd2` — `CONFIG.DD2` is not plain text and not a known container: its bytes
are mostly below 0x80 with runs that repeat at irregular distances, the
signature of text under a key-stream this reader does not have. It is
identified and described (size, byte statistics) and not decoded; the
plaintext is unmeasured.

Read-only. Stdlib-only.
"""
import collections
import math

from .base import Codec, register
from ..core import outline, preview, provenance
from ..core import spans as spans_mod
from ..core.outline import OutlineNode
from ..validate.framework import Checker

DATA_START = 0x80

DDP_CLAIMS = (
    provenance.Claim(
        "ddp.layout",
        "Demo-disc graphics package: decimal text header (version, count, "
        "name/offset/size triples) padded to 0x80, then raw RGBA entries.",
        provenance.INF, ("Revenge PAL demo",),
        "The stated entries tile 0x80 to the byte before the end exactly.",
        "python -m unittest srcsdk.tests.test_demodisc",
        witnesses=(provenance.REVERSED,)),
)
DD2_CLAIMS = (
    provenance.Claim(
        "dd2.opaque",
        "Demo-disc configuration in an encoding this reader does not have; "
        "described, not decoded.",
        provenance.UNK, ("Revenge PAL demo",), "1 file.",
        "python -m unittest srcsdk.tests.test_demodisc"),
)


class Ddp(object):
    def __init__(self, blob, version, entries, text_end):
        self.blob = blob
        self.version = version
        self.entries = entries          # [(name, offset abs, size, w, h)]
        self.text_end = text_end


def _vertical(blob, off, w, h):
    total = n = 0
    for y in range(h - 1):
        for x in range(w):
            a = off + 4 * (y * w + x)
            b = a + 4 * w
            total += sum(abs(blob[a + c] - blob[b + c]) for c in range(4))
            n += 1
    return total / float(n) if n else 0.0


def _shape(blob, off, size):
    px = size // 4
    side = int(math.isqrt(px))
    if side * side == px:
        return side, side
    wide = int(math.isqrt(px // 2))
    if 2 * wide * wide != px:
        return px, 1
    cands = [(2 * wide, wide), (wide, 2 * wide)]
    return min(cands, key=lambda s: _vertical(blob, off, s[0], s[1]))


def parse_ddp(blob):
    blob = bytes(blob)
    head = blob[:DATA_START]
    parts = head.split(b"\0")
    try:
        version = int(parts[0])
        count = int(parts[1])
    except (ValueError, IndexError):
        raise ValueError("not a demo-disc package: the header does not open "
                         "with a decimal version and count")
    fields = parts[2:2 + 3 * count]
    if len(fields) < 3 * count:
        raise ValueError("the header names fewer than %d entries" % count)
    entries = []
    for i in range(count):
        name = fields[3 * i].decode("latin-1")
        try:
            off, size = int(fields[3 * i + 1]), int(fields[3 * i + 2])
        except ValueError:
            raise ValueError("entry %d's offset or size is not a number" % i)
        start = DATA_START + off
        if start + size > len(blob) or size % 4:
            raise ValueError("entry %r (%d bytes at %d) does not fit the "
                             "file as RGBA" % (name, size, off))
        w, h = _shape(blob, start, size)
        entries.append((name, start, size, w, h))
    text_end = len(b"\0".join(parts[:2 + 3 * count])) + 1
    return Ddp(blob, version, entries, text_end)


@register
class DdpCodec(Codec):
    name = "ddp"
    ext = (".ddp",)
    platform = "ps2"
    title = "Demo-disc graphics package (Sony)"
    claims = DDP_CLAIMS

    def parse(self, blob, ctx=None):
        return parse_ddp(blob)

    def validate(self, obj, ctx=None):
        c = Checker("ddp")
        end = max(o + s for _n, o, s, _w, _h in obj.entries)
        c.warn(end + 1 >= len(obj.blob), "TRAILING",
               "%d bytes follow the last entry" % (len(obj.blob) - end),
               "ddp.layout")
        return c.done()

    def spans(self, obj, blob, ctx=None):
        led = spans_mod.SpanLedger(len(blob), self.name)
        led.own(0, obj.text_end, "ddp/header", grade=provenance.INF,
                claim="ddp.layout")
        for i, (_n, o, s, _w, _h) in enumerate(obj.entries):
            led.own(o, s, "ddp/entry/%d" % i, grade=provenance.INF,
                    claim="ddp.layout")
        return led.seal(reason=spans_mod.PADDING)

    def outline(self, obj, ctx=None):
        root = OutlineNode("Demo-disc graphics package",
                           kind=outline.CONTAINER, offset=0,
                           size=len(obj.blob), grade=provenance.INF,
                           claim="ddp.layout",
                           detail="%d images" % len(obj.entries),
                           fields=[("version", obj.version),
                                   ("entries", len(obj.entries))], obj=obj)
        for name, o, s, w, h in obj.entries:
            root.add(OutlineNode(name, kind=outline.TEXTURE, offset=o,
                                 size=s, grade=provenance.INF,
                                 claim="ddp.layout",
                                 detail="%d x %d RGBA (shape inferred)"
                                        % (w, h)))
        return root

    def previews(self, obj, ctx=None):
        tracks = []
        for name, o, s, w, h in obj.entries:
            px = bytearray(obj.blob[o:o + s])
            px[3::4] = bytes(min(255, a * 2) for a in px[3::4])
            tracks.append(preview.ImageTrack(name, width=w, height=h,
                                             rgba=bytes(px),
                                             note="RGBA, PS2 alpha doubled"))
        return {preview.IMAGE: tracks}


class Opaque(object):
    def __init__(self, blob):
        self.blob = blob
        c = collections.Counter(blob)
        n = float(len(blob)) or 1.0
        self.entropy = -sum(v / n * math.log(v / n, 2) for v in c.values())
        self.below_80 = sum(v for k, v in c.items() if k < 0x80) / n
        self.zeros = c.get(0, 0)


@register
class Dd2Codec(Codec):
    name = "dd2"
    ext = (".dd2",)
    platform = "ps2"
    title = "Demo-disc configuration (Sony, encoded)"
    claims = DD2_CLAIMS

    def parse(self, blob, ctx=None):
        blob = bytes(blob)
        if not blob:
            raise ValueError("the file is empty")
        return Opaque(blob)

    def validate(self, obj, ctx=None):
        c = Checker("dd2")
        c.note("NOT_DECODED", "the encoding is not known to this reader; "
               "the plaintext is unmeasured", "dd2.opaque")
        return c.done()

    def spans(self, obj, blob, ctx=None):
        led = spans_mod.SpanLedger(len(blob), self.name)
        led.carry(0, len(blob), "dd2/body", reason=spans_mod.UNKNOWN,
                  detail="encoded configuration")
        return led.seal()

    def outline(self, obj, ctx=None):
        return OutlineNode(
            "Demo-disc configuration (encoded)", kind=outline.RAW, offset=0,
            size=len(obj.blob), grade=provenance.UNK, claim="dd2.opaque",
            detail="not decoded",
            fields=[("bytes", len(obj.blob)),
                    ("entropy (bits per byte)", round(obj.entropy, 3)),
                    ("share of bytes below 0x80", round(obj.below_80, 3)),
                    ("zero bytes", obj.zeros)], obj=obj)
