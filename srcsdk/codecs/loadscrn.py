"""
srcsdk.codecs.loadscrn — loading-screen packs (`DATA/LOADSCRN.BIN`).

Burnout 3 (PS2, Xbox), Burnout Legends and Burnout Dominator (PSP) keep their
loading-screen pictures in one pack: a count, a table of {id, size, offset}
records, and from 0x800 the pictures, each a one-texture Criterion `.txd` (the
dictionary `codecs.txd` reads). Census 2026-10-23: 30 files.

    +0x00  u32  picture count (1 to 50)
    +0x04  u32  0
    +0x08  count x { u64 id, u32 size, u32 offset }
             id      eight bytes whose meaning is unmeasured (the high four
                     repeat across groups of pictures; two PSP records share
                     one id), shown raw
             size    133,120 or 67,584 on every record (0x20800 / 0x10800)
             offset  from 0x800; each record's offset is the previous
                     record's offset plus its size
    +0x800 the pictures

The last picture's stated size reaches past the end of the file on every
corpus file (by 0x0C0 to 0x700 bytes): the sizes are a whole number of
2,048-byte sectors and the file stops after the last texture. A member's bytes
are its stated range clipped to the file, and validation says by how much.

A picture's record is per platform and decoded per record: PS2 through
`txd.ps2_rgba`, Xbox (the D3D texture resource) and PSP (the GE record) through
`model.gen23raster` (`model.consoletexture`, now a re-export of it, until the
2026-10-24 merge). Each picture is a member (it opens as the `.txd` it
is) and a preview image.

Read-only. Stdlib-only.
"""
import struct

from .base import Codec, register
from ..bin.binio import BinaryError
from ..core import locator as locator_mod
from ..core import outline, preview, provenance
from ..core import spans as spans_mod
from ..core.outline import OutlineNode
from ..validate.framework import Checker

DATA_START = 0x800
RECORD = 16
TXD_MAGIC = b"\x00\x00\x3c\x54\x81\xed\xde\xbc"
MAX_COUNT = (DATA_START - 8) // RECORD

CLAIMS = (
    provenance.Claim(
        "loadscrn.layout",
        "Loading-screen pack: u32 count, u32 0, count x {u64 id, u32 size, "
        "u32 offset from 0x800}; each picture a one-texture Criterion .txd.",
        provenance.OBS, ("Burnout 3", "Legends", "Dominator"),
        "Census population 2026-10-23: 30 of 30 files; offsets are "
        "cumulative sizes on every record and a .txd magic opens every "
        "picture.",
        "python -m unittest srcsdk.tests.test_loadscrn",
        witnesses=(provenance.REVERSED,)),
)


class Picture(object):
    __slots__ = ("index", "id", "size", "offset", "extent", "record_offset",
                 "family", "width", "height", "name", "texture_offset",
                 "note")

    def __init__(self, index, id_, size, offset, record_offset):
        self.index = index
        self.id = id_
        self.size = size
        self.offset = offset              # absolute
        self.extent = 0                   # bytes inside the file
        self.record_offset = record_offset
        self.family = ""
        self.width = self.height = 0
        self.name = ""
        self.texture_offset = None        # absolute, of the texture record
        self.note = ""


class LoadScreenPack(object):
    def __init__(self, blob, pictures, length):
        self.blob = blob
        self.pictures = pictures
        self.length = length


def texture_family(blob, offset):
    """`ps2`, `psp`, `xbox` or `""` for a Criterion `.txd` record."""
    if offset + 0x108 > len(blob):
        return ""
    w0, w1 = struct.unpack_from("<II", blob, offset)
    if w0 == 0x00040001 and w1 == 0x80:
        return "xbox"
    if w0 == 0 and w1 > 0xA8:
        return "ps2"
    if w0 == 0 and w1 == 0 and struct.unpack_from(
            "<I", blob, offset + 0x38)[0] > 0x104:
        return "psp"
    return ""


def decode_record(blob, offset, size):
    """`(rgba, width, height)` of one `.txd` texture record, or raise."""
    from ..model import gen23raster as ct
    fam = texture_family(blob, offset)
    if fam == "ps2":
        from . import txd
        return txd.ps2_rgba(blob, offset)
    if fam == "xbox":
        rgba, w, h, _l = ct.xbox_rgba(blob, offset, size)
        return rgba, w, h
    if fam == "psp":
        rgba, w, h, _l = ct.psp_rgba(blob, offset, size)
        return rgba, w, h
    raise ValueError("the texture record at 0x%x matches none of the PS2, "
                     "PSP or Xbox record shapes" % offset)


def _sniff(blob):
    if blob is None or len(blob) < DATA_START + 8:
        return False
    count, zero = struct.unpack_from("<II", blob, 0)
    if not 1 <= count <= MAX_COUNT or zero:
        return False
    return bytes(blob[DATA_START:DATA_START + 8]) == TXD_MAGIC


def parse_pack(blob):
    blob = bytes(blob)
    n = len(blob)
    if n < DATA_START + 16:
        raise ValueError("a loading-screen pack holds its pictures from "
                         "0x800; this file is %d bytes" % n)
    count, zero = struct.unpack_from("<II", blob, 0)
    if not 1 <= count <= MAX_COUNT:
        raise ValueError("picture count %d is outside 1..%d, the records "
                         "that fit before 0x800" % (count, MAX_COUNT))
    if zero:
        raise ValueError("the word after the count is 0x%x, not 0" % zero)
    pics = []
    for i in range(count):
        ro = 8 + RECORD * i
        id_, size, off = struct.unpack_from("<QII", blob, ro)
        start = DATA_START + off
        if start >= n:
            raise ValueError("picture %d starts at 0x%x, past the %d-byte "
                             "file" % (i, start, n))
        p = Picture(i, id_, size, start, ro)
        p.extent = min(size, n - start)
        if blob[start:start + 8] != TXD_MAGIC:
            raise ValueError("picture %d at 0x%x does not open with the .txd "
                             "magic (found %s)" % (i, start,
                                                   blob[start:start + 8].hex(" ")))
        tcount, tarr = struct.unpack_from("<II", blob, start + 8)
        if tcount < 1 or start + tarr + 16 > n:
            raise ValueError("picture %d's .txd states %d textures" %
                             (i, tcount))
        rec = struct.unpack_from("<I", blob, start + tarr + 8)[0]
        p.texture_offset = start + rec
        p.family = texture_family(blob, p.texture_offset)
        try:
            if p.family in ("ps2", "psp"):
                p.width, p.height = struct.unpack_from(
                    "<II", blob, p.texture_offset + 12)
            elif p.family == "xbox":
                p.width, p.height = struct.unpack_from(
                    "<II", blob, p.texture_offset + 0x38)
        except struct.error:
            pass
        name_at = {"ps2": 0xA8, "psp": 0x8C, "xbox": 0x48}.get(p.family)
        if name_at is not None:
            raw = blob[p.texture_offset + name_at:
                       p.texture_offset + name_at + 32].split(b"\0", 1)[0]
            if raw and all(32 <= c < 127 for c in raw):
                p.name = raw.decode("ascii")
        pics.append(p)
    return LoadScreenPack(blob, pics, n)


@register
class LoadScreenCodec(Codec):
    name = "loadscrn"
    ext = ()
    weak_ext = (".bin",)
    magic = TXD_MAGIC              # nominal; `match_magic` reads the layout
    magic_offset = DATA_START
    platform = "any"
    title = "Loading-screen pack"
    needs_whole_file = True
    claims = CLAIMS

    def match_magic(self, blob):
        return _sniff(blob)

    def sniff(self, blob):
        return _sniff(blob)

    def parse(self, blob, ctx=None):
        return parse_pack(blob)

    def validate(self, obj, ctx=None):
        c = Checker("loadscrn")
        expect = 0
        for p in obj.pictures:
            c.error(p.offset - DATA_START == expect, "OFFSET",
                    "picture %d is at +0x%x; the running total of sizes is "
                    "0x%x" % (p.index, p.offset - DATA_START, expect),
                    "loadscrn.layout")
            expect += p.size
            c.error(bool(p.family), "TEXTURE_FAMILY",
                    "picture %d's texture record matches no known shape"
                    % p.index, "loadscrn.layout")
        last = obj.pictures[-1]
        short = last.size - last.extent
        if short:
            c.note("LAST_SIZE_PAST_END",
                   "the last picture's stated size runs %d bytes past the end "
                   "of the file (sector padding the file does not carry)"
                   % short, "loadscrn.layout")
        clipped = [p.index for p in obj.pictures[:-1] if p.extent < p.size]
        c.error(not clipped, "CLIPPED", "pictures %s end past the file"
                % clipped, "loadscrn.layout")
        c.count("pictures", len(obj.pictures))
        return c.done()

    def spans(self, obj, blob, ctx=None):
        led = spans_mod.SpanLedger(len(blob), self.name)
        led.own(0, 8, "loadscrn/header", claim="loadscrn.layout")
        for p in obj.pictures:
            led.own(p.record_offset, RECORD, "loadscrn/record/%d" % p.index,
                    claim="loadscrn.layout")
            led.carry(p.offset, p.extent, "loadscrn/picture/%d" % p.index,
                      reason=spans_mod.NOT_MODELLED,
                      detail="a one-texture .txd; codecs.txd reads it")
        return led.seal(reason=spans_mod.PADDING, owner="loadscrn/(padding)")

    def outline(self, obj, ctx=None):
        root = OutlineNode(
            "Loading-screen pack", kind=outline.CONTAINER, offset=0,
            size=obj.length, claim="loadscrn.layout",
            detail="%d pictures" % len(obj.pictures),
            fields=[("pictures", len(obj.pictures)),
                    ("data start", "0x%x" % DATA_START)], obj=obj)
        for p in obj.pictures:
            root.add(OutlineNode(
                p.name or "picture %d" % p.index, kind=outline.TEXTURE,
                offset=p.offset, size=p.extent, claim="loadscrn.layout",
                detail="%d x %d %s" % (p.width, p.height, p.family),
                fields=[("index", p.index),
                        ("id (meaning unmeasured)", "%016x" % p.id),
                        ("stated size", p.size), ("bytes in file", p.extent),
                        ("platform record", p.family),
                        ("texture name", p.name)], obj=p))
        return root

    def previews(self, obj, ctx=None):
        tracks = []
        for p in obj.pictures:
            size = p.offset + p.extent - p.texture_offset
            try:
                rgba, w, h = decode_record(obj.blob, p.texture_offset, size)
                note = ""
            except (ValueError, struct.error, BinaryError) as exc:
                rgba, w, h, note = None, p.width, p.height, str(exc)
            tracks.append(preview.ImageTrack(
                p.name or "picture %d" % p.index, width=w, height=h,
                rgba=rgba, note=note, obj=p))
        return {preview.IMAGE: tracks} if tracks else {}

    def members(self, obj, ctx=None):
        """Keyed by record index: the ids are not unique (two PSP records
        share one) and their meaning is unmeasured."""
        return [locator_mod.Member(
            str(p.index), label=p.name or "picture %d" % p.index,
            kind=outline.FILE, opens=p.extent > 0, size=p.extent,
            extent=(p.offset, p.extent), obj=p) for p in obj.pictures]

    def normalize_member_key(self, key):
        try:
            return str(int(key))
        except (TypeError, ValueError):
            return key
