"""
srcsdk.codecs.codepage — Sony NETGUI code-page tables `JIS2UCS.BIN` and
`UCS2JIS.BIN` (Burnout 3 and Revenge PS2, `NETGUI/`). Census 2026-10-23: 32
files, all 131,072 bytes.

Each is 65,536 little-endian u16 entries, entry `i` the code point that `i`
converts to: JIS to UCS-2 in one, UCS-2 to JIS in the other. Entries 0..0x7E
map to themselves and 0x7F to 0 in both (*observed*, 32 of 32; the 32 files
are 16 copies of one pair). The JIS side is JIS X 0208 in its row-cell form
(0x2121..0x7E7E), plus 63 single-byte sources 0x80..0xFF (half-width kana).
Which direction a file is cannot be read from its size, so it is read from
the content: the CJK unified ideographs (U+4E00-U+9FFF) are on the UCS side,
so a table that maps into them is JIS-to-UCS and one that maps out of them
UCS-to-JIS.

Independent witness: Python's `cp932` codec (Microsoft's Shift-JIS table,
written from the published mappings). Every row-cell entry is converted to
Shift-JIS and decoded: **6,952 of 6,952** comparable entries agree, including
the six where CP932 and plain JIS X 0208 differ (the wave dash, U+FF5E, and
five others), so the table follows the Microsoft convention; 628 entries sit
in rows CP932 leaves undefined and are listed, not judged. The two tables
invert each other on 7,640 of the 7,643 mapped JIS entries (three UCS-2
targets are reached from two JIS codes each). `tests/test_codepage` holds
these numbers.
Read-only. Stdlib-only.
"""
import struct

from .base import Codec, register
from ..core import outline, provenance
from ..core import spans as spans_mod
from ..core.outline import OutlineNode
from ..validate.framework import Checker

SIZE = 0x20000
CLAIMS = (
    provenance.Claim(
        "codepage.table",
        "65,536 u16 entries; entry i is the code i converts to (JIS to UCS-2 "
        "or UCS-2 to JIS); 0..0x7E map to themselves, 0x7F to 0.",
        provenance.SUP, ("Burnout 3", "Revenge"),
        "Census population 2026-10-23: 32 of 32 files; the two directions "
        "invert each other and agree with Python's cp932 codec on the "
        "entries both define.",
        "python -m unittest srcsdk.tests.test_codepage",
        witnesses=(provenance.REVERSED, provenance.COMMUNITY)),
)


class CodePage(object):
    def __init__(self, blob, table, direction):
        self.blob = blob
        self.table = table
        self.direction = direction          # "jis->ucs", "ucs->jis" or ""

    def mapped(self):
        """`[(source, target)]` for every entry outside ASCII that maps to
        something other than zero."""
        return [(i, v) for i, v in enumerate(self.table)
                if i >= 0x80 and v]

    def ranges(self):
        """Contiguous runs of mapped sources, as `[(first, last)]`."""
        out = []
        for i, _v in self.mapped():
            if out and out[-1][1] == i - 1:
                out[-1][1] = i
            else:
                out.append([i, i])
        return [tuple(r) for r in out]


def _direction(table):
    srcs = [i for i, v in enumerate(table) if i >= 0x80 and v]
    if not srcs:
        return ""
    # The CJK unified ideographs (U+4E00-U+9FFF) are on the UCS side: a
    # JIS-to-UCS table maps into them, a UCS-to-JIS table maps out of them.
    # (Byte ranges cannot decide it: kana, U+30xx, look like row-cell codes.)
    cjk = lambda c: 0x4E00 <= c <= 0x9FFF
    into = sum(1 for i in srcs if cjk(table[i]))
    out_of = sum(1 for i in srcs if cjk(i))
    return "jis->ucs" if into > out_of else "ucs->jis"


def parse_codepage(blob):
    blob = bytes(blob)
    if len(blob) != SIZE:
        raise ValueError("a code-page table is 131,072 bytes (65,536 u16); "
                         "this file is %d" % len(blob))
    table = struct.unpack("<65536H", blob)
    if any(table[i] != i for i in range(1, 0x7F)):
        raise ValueError("entries 1..0x7E do not map to themselves, which "
                         "every code-page table here does")
    return CodePage(blob, table, _direction(table))


def _sniff(blob):
    if blob is None or len(blob) < 256:
        return False
    head = struct.unpack_from("<128H", bytes(blob[:256]))
    return all(head[i] == i for i in range(127)) and head[127] in (0, 127)


@register
class CodePageCodec(Codec):
    name = "codepage"
    weak_ext = (".bin",)
    platform = "ps2"
    title = "Code-page table (JIS / UCS-2)"
    claims = CLAIMS

    def sniff(self, blob):
        return _sniff(blob)

    def match(self, path=None, blob=None):
        from .base import Match, MAGIC
        # The identity prefix (u16 0, 1, .. 126) is the signature. The size
        # cannot be part of it: identification reads a 64 KiB window and the
        # table is 128 KiB, so `parse` checks the size instead.
        if blob is not None and _sniff(blob):
            return Match(self, MAGIC, "opens 0, 1, .. 126 as u16")
        return None

    def parse(self, blob, ctx=None):
        return parse_codepage(blob)

    def validate(self, obj, ctx=None):
        c = Checker("codepage")
        c.warn(bool(obj.direction), "DIRECTION",
               "no entry outside ASCII is mapped", "codepage.table")
        c.count("mapped", len(obj.mapped()))
        return c.done()

    def spans(self, obj, blob, ctx=None):
        led = spans_mod.SpanLedger(len(blob), self.name)
        led.own(0, len(blob), "codepage/table", claim="codepage.table")
        return led.seal()

    def outline(self, obj, ctx=None):
        mapped = obj.mapped()
        label = {"jis->ucs": "JIS to UCS-2", "ucs->jis": "UCS-2 to JIS"}.get(
            obj.direction, "unmapped")
        root = OutlineNode(
            "Code-page table", kind=outline.CONTAINER, offset=0,
            size=len(obj.blob), claim="codepage.table",
            detail="%s, %d mapped" % (label, len(mapped)),
            fields=[("direction (from the content)", label),
                    ("entries", 65536), ("mapped outside ASCII",
                                         len(mapped)),
                    ("source runs", len(obj.ranges()))], obj=obj)
        for first, last in obj.ranges()[:512]:
            text = ""
            if obj.direction == "jis->ucs":
                text = "".join(chr(obj.table[i]) for i in
                               range(first, min(last, first + 31) + 1))
            root.add(OutlineNode(
                "0x%04X-0x%04X" % (first, last), offset=2 * first,
                size=2 * (last - first + 1), claim="codepage.table",
                detail=text, fields=[("first target", "0x%04X"
                                      % obj.table[first])]))
        return root
