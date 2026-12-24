"""
srcsdk.codecs.ttf — TrueType / OpenType fonts (.ttf, .otf): tables and names.

The sfnt container is published (Apple's TrueType Reference Manual and the
OpenType specification). Burnout Revenge's PS2 `EACN/` folders ship 14 `.TTF`
files, EA's front-end fonts. This codec reads what identifies a font without
rendering it:

* the table directory — tag, checksum, offset, length — with each checksum
  recomputed and compared (the `head` table's with its `checkSumAdjustment`
  word taken as zero, as the specification defines), and the whole-font
  adjustment checked against `0xB1B0AFBA`;
* the `name` table: every record, decoded as UTF-16BE for the Unicode and
  Windows platforms and Mac Roman for Macintosh Roman, with the standard
  name-ID meanings (family, style, version, copyright, ...); other encodings
  are shown as hex and named, not guessed;
* from `head`, `maxp` and `OS/2`: units per em, the glyph count, and the
  embedding permission word.

Glyphs are not rasterized; there is no image view.

Measured 2026-10-23 over the census population (14 files): **14 parse**, 0
refused, 0 fail.

Stdlib-only.
"""
import struct

from .base import Codec, register
from ..core import outline, provenance
from ..core import spans as spans_mod
from ..core.outline import OutlineNode
from ..validate.framework import Checker

VERSIONS = {b"\x00\x01\x00\x00": "TrueType", b"true": "TrueType (Apple)",
            b"OTTO": "OpenType (CFF)"}
NAME_IDS = {0: "copyright", 1: "family", 2: "subfamily", 3: "unique ID",
            4: "full name", 5: "version", 6: "PostScript name",
            7: "trademark", 8: "manufacturer", 9: "designer",
            10: "description", 11: "vendor URL", 12: "designer URL",
            13: "license", 14: "license URL", 16: "typographic family",
            17: "typographic subfamily", 18: "compatible full name",
            19: "sample text", 20: "PostScript CID name",
            21: "WWS family", 22: "WWS subfamily"}
PLATFORMS = {0: "Unicode", 1: "Macintosh", 2: "ISO", 3: "Windows"}
FONT_MAGIC = 0xB1B0AFBA

CLAIMS = (
    provenance.Claim(
        "ttf.sfnt",
        "sfnt: a version tag, a table count and a 16-byte directory record "
        "per table (tag, checksum, offset, length); the name table holds "
        "12-byte name records over a string area.",
        provenance.OBS, ("Revenge PS2",),
        "Census population 2026-10-23: 14 of 14 parse, every table lies "
        "inside the file and every recomputed table checksum matches.",
        "python -m unittest srcsdk.tests.test_ttf",
        witnesses=(provenance.OFFICIAL, provenance.REVERSED)),
)


def table_checksum(data):
    data = bytes(data) + b"\0" * (-len(data) % 4)
    return sum(struct.unpack(">%dI" % (len(data) // 4), data)) & 0xFFFFFFFF


class Table(object):
    __slots__ = ("tag", "checksum", "offset", "length", "computed")

    def __init__(self, tag, checksum, offset, length, computed):
        self.tag = tag
        self.checksum = checksum
        self.offset = offset
        self.length = length
        self.computed = computed

    @property
    def checksum_ok(self):
        return self.computed == self.checksum

    def __repr__(self):
        return "Table(%s @%d +%d)" % (self.tag, self.offset, self.length)


class NameRecord(object):
    __slots__ = ("platform", "encoding", "language", "name_id", "text",
                 "raw", "decoded")

    def __init__(self, platform, encoding, language, name_id, raw):
        self.platform = platform
        self.encoding = encoding
        self.language = language
        self.name_id = name_id
        self.raw = raw
        if platform in (0, 3):
            self.text, self.decoded = raw.decode("utf-16-be", "replace"), True
        elif platform == 1 and encoding == 0:
            self.text, self.decoded = raw.decode("mac_roman", "replace"), True
        else:
            self.text = "(platform %d encoding %d: %s)" % (
                platform, encoding, raw.hex(" "))
            self.decoded = False

    @property
    def meaning(self):
        return NAME_IDS.get(self.name_id, "name %d" % self.name_id)


class Font(object):
    def __init__(self, version, tables, names, length, units_per_em=None,
                 glyphs=None, fs_type=None, adjustment=None,
                 font_sum_ok=None):
        self.version = version
        self.tables = tables
        self.names = names
        self.length = length
        self.units_per_em = units_per_em
        self.glyphs = glyphs
        self.fs_type = fs_type
        self.adjustment = adjustment
        self.font_sum_ok = font_sum_ok

    def table(self, tag):
        for t in self.tables:
            if t.tag == tag:
                return t
        return None

    def name(self, name_id):
        """The preferred record's text: Windows, then Unicode, then Mac."""
        for platform in (3, 0, 1):
            for r in self.names:
                if r.name_id == name_id and r.platform == platform \
                        and r.decoded:
                    return r.text
        return None

    @property
    def full_name(self):
        return self.name(4) or self.name(1) or ""

    def __repr__(self):
        return "Font(%r, %d tables)" % (self.full_name, len(self.tables))


def parse_font(blob):
    blob = bytes(blob)
    n = len(blob)
    tag = blob[:4]
    if tag not in VERSIONS:
        raise ValueError("not an sfnt font: the file begins %s, not "
                         "00 01 00 00, 'true' or 'OTTO'" % tag.hex(" "))
    if n < 12:
        raise ValueError("an sfnt header is 12 bytes; the file is %d" % n)
    count = struct.unpack_from(">H", blob, 4)[0]
    if 12 + 16 * count > n:
        raise ValueError("%d table records do not fit the %d-byte file"
                         % (count, n))
    tables = []
    for i in range(count):
        ttag, csum, off, length = struct.unpack_from(">4sIII", blob,
                                                     12 + 16 * i)
        name = ttag.decode("latin-1")
        if off + length > n:
            raise ValueError("table %r spans %d..%d, past the %d-byte file"
                             % (name, off, off + length, n))
        data = blob[off:off + length]
        if ttag == b"head" and length >= 12:
            data = data[:8] + b"\0\0\0\0" + data[12:]
        tables.append(Table(name, csum, off, length, table_checksum(data)))
    font = Font(VERSIONS[tag], tables, [], n)
    head = font.table("head")
    if head is not None and head.length >= 20:
        font.adjustment = struct.unpack_from(">I", blob, head.offset + 8)[0]
        font.units_per_em = struct.unpack_from(">H", blob,
                                               head.offset + 18)[0]
        whole = bytearray(blob)
        whole[head.offset + 8:head.offset + 12] = b"\0\0\0\0"
        font.font_sum_ok = ((FONT_MAGIC - table_checksum(whole))
                            & 0xFFFFFFFF) == font.adjustment
    maxp = font.table("maxp")
    if maxp is not None and maxp.length >= 6:
        font.glyphs = struct.unpack_from(">H", blob, maxp.offset + 4)[0]
    os2 = font.table("OS/2")
    if os2 is not None and os2.length >= 10:
        font.fs_type = struct.unpack_from(">H", blob, os2.offset + 8)[0]
    name = font.table("name")
    if name is not None:
        font.names = _names(blob, name)
    return font


def _names(blob, table):
    base, end = table.offset, table.offset + table.length
    if table.length < 6:
        raise ValueError("the name table is %d bytes" % table.length)
    _fmt, count, storage = struct.unpack_from(">HHH", blob, base)
    if 6 + 12 * count > table.length:
        raise ValueError("%d name records do not fit the %d-byte name table"
                         % (count, table.length))
    out = []
    for i in range(count):
        pid, eid, lid, nid, length, off = struct.unpack_from(
            ">HHHHHH", blob, base + 6 + 12 * i)
        s0 = base + storage + off
        if s0 + length > end:
            raise ValueError("name record %d (id %d) runs past the name "
                             "table" % (i, nid))
        out.append(NameRecord(pid, eid, lid, nid, blob[s0:s0 + length]))
    return out


@register
class TtfCodec(Codec):
    name = "ttf"
    ext = (".ttf", ".otf")
    platform = "any"
    title = "TrueType font"
    claims = CLAIMS

    def sniff(self, blob):
        """Structure, not magic: a version tag of 00 01 00 00 is too common to
        claim a file by itself, so it counts only beside a sane table count
        and the derived `searchRange` word the specification fixes
        (16 x the largest power of two <= the count) — and only as
        STRUCTURAL evidence."""
        if blob is None or len(blob) < 28 or bytes(blob[:4]) not in VERSIONS:
            return False
        count, search = struct.unpack_from(">HH", blob, 4)
        if not 0 < count < 64:
            return False
        tag = bytes(blob[12:16])
        return (search == 16 * (1 << (count.bit_length() - 1))
                and all(32 <= b < 127 for b in tag))

    def parse(self, blob, ctx=None):
        return parse_font(blob)

    def validate(self, obj, ctx=None):
        c = Checker("ttf")
        bad = [t.tag for t in obj.tables if not t.checksum_ok]
        c.error(not bad, "TABLE_CHECKSUM", "table checksums differ: %s"
                % ", ".join(bad), "ttf.sfnt")
        for req in ("cmap", "head", "name"):
            c.error(obj.table(req) is not None, "MISSING_TABLE",
                    "no %r table" % req, "ttf.sfnt")
        if obj.font_sum_ok is not None:
            c.warn(obj.font_sum_ok, "FONT_CHECKSUM",
                   "head.checkSumAdjustment does not balance the file",
                   "ttf.sfnt")
        undecoded = sum(1 for r in obj.names if not r.decoded)
        c.warn(not undecoded, "NAME_ENCODING",
               "%d name records use an encoding shown as hex" % undecoded,
               "ttf.sfnt")
        c.count("tables", len(obj.tables))
        c.count("names", len(obj.names))
        return c.done()

    def spans(self, obj, blob, ctx=None):
        led = spans_mod.SpanLedger(len(blob), self.name)
        led.own(0, 12 + 16 * len(obj.tables), "ttf/directory",
                claim="ttf.sfnt")
        for t in sorted(obj.tables, key=lambda t: t.offset):
            if not t.length:
                continue
            if t.tag == "name":
                led.own(t.offset, t.length, "ttf/name", claim="ttf.sfnt")
            else:
                led.carry(t.offset, t.length, "ttf/%s" % t.tag,
                          reason=spans_mod.NOT_MODELLED,
                          detail="checksummed, not interpreted")
        return led.seal(reason=spans_mod.PADDING, owner="ttf/(padding)")

    def outline(self, obj, ctx=None):
        root = OutlineNode(
            "Font", kind=outline.CONTAINER, offset=0, size=obj.length,
            grade=provenance.OBS, claim="ttf.sfnt",
            detail="%s (%s)" % (obj.full_name, obj.version),
            fields=[("family", obj.name(1)), ("style", obj.name(2)),
                    ("full name", obj.name(4)), ("version", obj.name(5)),
                    ("format", obj.version), ("tables", len(obj.tables)),
                    ("glyphs", obj.glyphs),
                    ("units per em", obj.units_per_em),
                    ("embedding (OS/2 fsType)", "0x%04X" % obj.fs_type
                     if obj.fs_type is not None else "-")],
            obj=obj)
        names = root.add(OutlineNode("name table", kind=outline.CONTAINER,
                                     claim="ttf.sfnt",
                                     detail="%d records" % len(obj.names)))
        nt = obj.table("name")
        if nt is not None:
            names.offset, names.size = nt.offset, nt.length
        for r in obj.names:
            names.add(OutlineNode(
                r.meaning, kind=outline.LEAF, claim="ttf.sfnt",
                detail=r.text[:120],
                fields=[("text", r.text), ("name ID", r.name_id),
                        ("platform", PLATFORMS.get(r.platform, r.platform)),
                        ("encoding", r.encoding),
                        ("language", "0x%04X" % r.language)]))
        tables = root.add(OutlineNode("tables", kind=outline.CONTAINER,
                                      claim="ttf.sfnt",
                                      detail="%d" % len(obj.tables)))
        for t in obj.tables:
            tables.add(OutlineNode(
                t.tag, kind=outline.LEAF, offset=t.offset, size=t.length,
                claim="ttf.sfnt",
                detail="%d bytes, checksum %s" % (
                    t.length, "ok" if t.checksum_ok else "DIFFERS"),
                fields=[("checksum", "0x%08X" % t.checksum),
                        ("recomputed", "0x%08X" % t.computed)]))
        return root
