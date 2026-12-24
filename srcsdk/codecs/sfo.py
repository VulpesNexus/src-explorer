"""
srcsdk.codecs.sfo — Sony PSF / SFO system description tables (PARAM.SFO).

A PSP disc's `PSP_GAME/PARAM.SFO`, its update partition's
`PSP_GAME/SYSDIR/UPDATE/PARAM.SFO`, the `UMD_VIDEO` / `UMD_AUDIO` copies and the
table embedded in a `.pbp` package are all one documented Sony format: a
key/value table. Nothing Criterion; nothing to guess.

    +0x00  "\\0PSF"
    +0x04  u32 LE   version (0x00000101 on every corpus file: 1.1)
    +0x08  u32 LE   key table start
    +0x0C  u32 LE   data table start
    +0x10  u32 LE   entry count
    +0x14  count x { u16 key offset, u16 format, u32 length, u32 max length,
                     u32 data offset }      (`<HHIII`, not `<IHHII`)

Formats: 0x0404 is a 32-bit little-endian integer, 0x0204 a NUL-terminated UTF-8
string, 0x0004 UTF-8 "special" (not NUL-terminated). Any other format word is
shown as raw bytes and named, never interpreted.

`srcsdk.bin.discimage.parse_sfo` reads the same table leniently (it returns `{}`
on anything unexpected, which is right for disc identification). This codec is
the strict reader: every offset is checked against the file, and a table that
does not fit is refused with the field that failed.

Measured 2026-10-23 over the census population (33 files named `PARAM.SFO`):
**31 parse**, **2 are all-zero placeholders that decline to Hex** — the
update-partition copies on Burnout
Dominator ULUS-10236 and Burnout Legends ULUS-10025 v1.00, which are entirely
zero bytes (2,080 and 1,732 of them) and carry no signature. 0 fail.

Stdlib-only.
"""
import struct

from .base import Codec, register
from ..bin.binio import BinaryError
from ..core import outline, provenance
from ..core import spans as spans_mod
from ..core.outline import OutlineNode
from ..validate.framework import Checker

MAGIC = b"\x00PSF"
HEADER = 20
INDEX = 16
FMT_INT32 = 0x0404
FMT_UTF8 = 0x0204
FMT_UTF8S = 0x0004
FORMATS = {FMT_INT32: "int32", FMT_UTF8: "utf8", FMT_UTF8S: "utf8-special"}

CLAIMS = (
    provenance.Claim(
        "sfo.table",
        "PSF: '\\0PSF', version, key table start, data table start, count, "
        "then 16-byte <HHIII index records (key offset, format, length, max "
        "length, data offset).",
        provenance.OBS, ("Legends PSP", "Dominator PSP"),
        "Census population 2026-10-23: 31 of 31 signed files parse with "
        "every key and value inside the file and length <= max length.",
        "python -m unittest srcsdk.tests.test_sfo",
        witnesses=(provenance.COMMUNITY, provenance.REVERSED)),
)


class SfoEntry(object):
    __slots__ = ("index", "key", "fmt", "length", "max_length", "value",
                 "raw", "record_offset", "key_offset", "data_offset")

    def __init__(self, index, key, fmt, length, max_length, value, raw,
                 record_offset, key_offset, data_offset):
        self.index = index
        self.key = key
        self.fmt = fmt
        self.length = length
        self.max_length = max_length
        self.value = value
        self.raw = raw
        self.record_offset = record_offset
        self.key_offset = key_offset      # absolute
        self.data_offset = data_offset    # absolute

    @property
    def format_name(self):
        return FORMATS.get(self.fmt, "unknown 0x%04X" % self.fmt)

    def __repr__(self):
        return "SfoEntry(%s=%r)" % (self.key, self.value)


class Sfo(object):
    def __init__(self, version, key_table, data_table, entries, length,
                 key_end):
        self.version = version
        self.key_table = key_table
        self.data_table = data_table
        self.entries = entries
        self.length = length
        self.key_end = key_end

    @property
    def version_text(self):
        return "%d.%d" % (self.version & 0xFF, (self.version >> 8) & 0xFF)

    def as_dict(self):
        return dict((e.key, e.value) for e in self.entries)

    def get(self, key, default=None):
        for e in self.entries:
            if e.key == key:
                return e.value
        return default

    def __repr__(self):
        return "Sfo(%d keys)" % len(self.entries)


def parse_sfo(blob):
    """`Sfo`, or raise `ValueError` naming the field that does not fit."""
    blob = bytes(blob)
    n = len(blob)
    if blob[:4] != MAGIC:
        if n and not blob.strip(b"\0"):
            raise BinaryError(
                "all %d bytes are zero; this update-partition placeholder "
                "has no PSF signature or table" % n, 0, "sfo/header")
        raise ValueError("not a PSF table: the file begins %s, not '\\0PSF'"
                         % blob[:4].hex(" "))
    if n < HEADER:
        raise ValueError("PSF header is 20 bytes; the file is %d" % n)
    version, key_table, data_table, count = struct.unpack_from("<IIII",
                                                               blob, 4)
    index_end = HEADER + count * INDEX
    if index_end > key_table or key_table > n:
        raise ValueError("PSF index of %d entries ends at %d, after the key "
                         "table start %d (file %d bytes)"
                         % (count, index_end, key_table, n))
    if data_table < key_table or data_table > n:
        raise ValueError("PSF data table start %d is outside %d..%d"
                         % (data_table, key_table, n))
    entries = []
    key_end = key_table
    for i in range(count):
        rec = HEADER + i * INDEX
        koff, fmt, length, maxlen, doff = struct.unpack_from("<HHIII",
                                                             blob, rec)
        k0 = key_table + koff
        k1 = blob.find(b"\0", k0, data_table)
        if k0 >= data_table or k1 < 0:
            raise ValueError("PSF entry %d: key at %d has no NUL before the "
                             "data table at %d" % (i, k0, data_table))
        key = blob[k0:k1].decode("latin-1")
        key_end = max(key_end, k1 + 1)
        d0 = data_table + doff
        if d0 + maxlen > n or length > maxlen:
            raise ValueError("PSF entry %d (%s): value %d..%d (length %d, max "
                             "%d) does not fit the %d-byte file"
                             % (i, key, d0, d0 + maxlen, length, maxlen, n))
        raw = blob[d0:d0 + length]
        if fmt == FMT_INT32:
            if length != 4:
                raise ValueError("PSF entry %d (%s): int32 with length %d"
                                 % (i, key, length))
            value = struct.unpack("<I", raw)[0]
        elif fmt in (FMT_UTF8, FMT_UTF8S):
            text = raw.split(b"\0", 1)[0] if fmt == FMT_UTF8 else raw
            value = text.decode("utf-8", "replace")
        else:
            value = raw.hex(" ")
        entries.append(SfoEntry(i, key, fmt, length, maxlen, value, raw, rec,
                                k0, d0))
    return Sfo(version, key_table, data_table, entries, n, key_end)


def outline_nodes(sfo, base=0, label="PARAM.SFO"):
    """The table as an outline subtree; `base` shifts offsets (for `.pbp`)."""
    root = OutlineNode(label, kind=outline.CONTAINER, offset=base,
                       size=sfo.length, grade=provenance.OBS,
                       claim="sfo.table",
                       detail="%d keys, PSF %s" % (len(sfo.entries),
                                                   sfo.version_text),
                       fields=[("version", sfo.version_text),
                               ("keys", len(sfo.entries)),
                               ("key table", sfo.key_table),
                               ("data table", sfo.data_table)], obj=sfo)
    for e in sfo.entries:
        shown = e.value if e.fmt != FMT_INT32 else "%d (0x%X)" % (e.value,
                                                                  e.value)
        root.add(OutlineNode(
            e.key, kind=outline.LEAF, offset=base + e.data_offset,
            size=e.max_length, grade=provenance.OBS, claim="sfo.table",
            detail=str(shown),
            fields=[("value", shown), ("format", e.format_name),
                    ("length", e.length), ("max length", e.max_length)],
            obj=e))
    return root


def check_sfo(c, sfo):
    keys = [e.key for e in sfo.entries]
    c.error(len(set(keys)) == len(keys), "DUPLICATE_KEY",
            "%d keys repeat" % (len(keys) - len(set(keys))), "sfo.table")
    c.warn(keys == sorted(keys), "KEY_ORDER",
           "keys are not in ascending order", "sfo.table")
    unknown = [e.key for e in sfo.entries if e.fmt not in FORMATS]
    c.warn(not unknown, "UNKNOWN_FORMAT",
           "format word not interpreted for: %s" % ", ".join(unknown),
           "sfo.table")
    c.count("keys", len(keys))


@register
class SfoCodec(Codec):
    name = "sfo"
    ext = (".sfo",)
    magic = MAGIC
    platform = "psp"
    claims = CLAIMS

    def match(self, path=None, blob=None):
        # Update partitions can contain a zero-filled PARAM.SFO placeholder.
        # A filename alone must not claim bytes with no PSF signature or table.
        if blob is not None and len(blob) and not any(blob):
            return None
        return super().match(path=path, blob=blob)

    def parse(self, blob, ctx=None):
        return parse_sfo(blob)

    def validate(self, obj, ctx=None):
        c = Checker("sfo")
        check_sfo(c, obj)
        return c.done()

    def spans(self, obj, blob, ctx=None):
        led = spans_mod.SpanLedger(len(blob), self.name)
        led.own(0, HEADER, "sfo/header", claim="sfo.table")
        if obj.entries:
            led.own(HEADER, len(obj.entries) * INDEX, "sfo/index",
                    claim="sfo.table")
        for e in obj.entries:
            if e.max_length:
                led.own(e.data_offset, e.max_length, "sfo/value/%s" % e.key,
                        claim="sfo.table")
        if obj.key_end > obj.key_table:
            led.own(obj.key_table, obj.key_end - obj.key_table, "sfo/keys",
                    claim="sfo.table")
        return led.seal(reason=spans_mod.PADDING, owner="sfo/(padding)")

    def outline(self, obj, ctx=None):
        return outline_nodes(obj)
