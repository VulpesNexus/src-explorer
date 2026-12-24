"""
srcsdk.codecs.textindex — two text-adjacent tables: Dominator's PSP string
index (`EACN/Locale/string.idx`) and Burnout 3's externalized assert table
(`B3DEBUG.AST`, `B3INTERN.AST`).

`strindex` — `string.idx`, beside an `English.loc` (a LOCH block, read by
`codecs.loch`) in the same folder. Census 2026-10-23: 12 files.

    +0x00  u32  0x20040519 on every file (meaning unmeasured; it reads as a
                date)
    +0x04  u32  entry count
    +0x08  count x { u32 key, u32 value }

  Keys ascend strictly on every file (a sorted table, *observed*); that they
  are hashes of string names is *inferred* from their spread. Values are
  small integers; that they index the sibling `English.loc`'s strings is
  tested against those files rather than assumed (`tests/test_textindex`).

`asserttab` — `.AST`: NUL-terminated ASCII strings, each starting on an
4-byte boundary and zero-padded to the next; some 4-byte slots are empty
(2 files, 3,541 and 3,669 strings). The strings are assert conditions and
messages; how they pair is unmeasured, so they are listed in file order with
their offsets.

Read-only. Stdlib-only.
"""
import struct

from .base import Codec, register
from ..core import outline, provenance
from ..core import spans as spans_mod
from ..core.outline import OutlineNode
from ..validate.framework import Checker

IDX_TAG = 0x20040519

IDX_CLAIMS = (
    provenance.Claim(
        "strindex.layout",
        "PSP string index: u32 0x20040519, u32 count, count x {u32 key, u32 "
        "value}, keys strictly ascending.",
        provenance.INF, ("Dominator PSP",),
        "Census population 2026-10-23: 12 of 12 files are exactly 8 + 8 x "
        "count bytes with ascending keys.",
        "python -m unittest srcsdk.tests.test_textindex",
        witnesses=(provenance.REVERSED,)),
)
AST_CLAIMS = (
    provenance.Claim(
        "asserttab.layout",
        "Assert table: NUL-terminated strings on 4-byte boundaries, zero "
        "padded, covering the file.",
        provenance.INF, ("Burnout 3",),
        "2 of 2 files: every byte is string text, its NUL, or zero padding "
        "before an 4-byte boundary.",
        "python -m unittest srcsdk.tests.test_textindex",
        witnesses=(provenance.REVERSED,)),
)


class StringIndex(object):
    def __init__(self, blob, tag, entries):
        self.blob = blob
        self.tag = tag
        self.entries = entries


def parse_idx(blob):
    blob = bytes(blob)
    if len(blob) < 8:
        raise ValueError("a string index is at least 8 bytes")
    tag, count = struct.unpack_from("<II", blob, 0)
    if tag != IDX_TAG:
        raise ValueError("not a string index: word 0 is 0x%08x, not "
                         "0x%08x" % (tag, IDX_TAG))
    if 8 + 8 * count != len(blob):
        raise ValueError("%d entries need %d bytes; the file is %d"
                         % (count, 8 + 8 * count, len(blob)))
    entries = [struct.unpack_from("<II", blob, 8 + 8 * i)
               for i in range(count)]
    return StringIndex(blob, tag, entries)


@register
class StringIndexCodec(Codec):
    name = "strindex"
    ext = (".idx",)
    magic = struct.pack("<I", IDX_TAG)
    platform = "psp"
    title = "String index (PSP)"
    claims = IDX_CLAIMS

    def parse(self, blob, ctx=None):
        return parse_idx(blob)

    def validate(self, obj, ctx=None):
        c = Checker("strindex")
        keys = [k for k, _v in obj.entries]
        c.error(all(a < b for a, b in zip(keys, keys[1:])), "ORDER",
                "keys do not ascend strictly", "strindex.layout")
        c.count("entries", len(obj.entries))
        return c.done()

    def spans(self, obj, blob, ctx=None):
        led = spans_mod.SpanLedger(len(blob), self.name)
        led.own(0, 8, "idx/header", grade=provenance.INF,
                claim="strindex.layout")
        if obj.entries:
            led.own(8, 8 * len(obj.entries), "idx/entries",
                    grade=provenance.INF, claim="strindex.layout")
        return led.seal()

    def outline(self, obj, ctx=None):
        root = OutlineNode(
            "String index", kind=outline.CONTAINER, offset=0,
            size=len(obj.blob), grade=provenance.INF,
            claim="strindex.layout", detail="%d entries" % len(obj.entries),
            fields=[("tag (meaning unmeasured)", "0x%08x" % obj.tag),
                    ("entries", len(obj.entries))], obj=obj)
        for i, (k, v) in enumerate(obj.entries[:4096]):
            root.add(OutlineNode("0x%08x" % k, offset=8 + 8 * i, size=8,
                                 grade=provenance.INF,
                                 claim="strindex.layout",
                                 detail="-> %d" % v,
                                 fields=[("key", "0x%08x" % k),
                                         ("value (string index, inferred)",
                                          v)]))
        return root


# ------------------------------------------------------------------ .AST ----
class AssertTable(object):
    def __init__(self, blob, strings):
        self.blob = blob
        self.strings = strings          # [(offset, text)]


def parse_ast(blob):
    blob = bytes(blob)
    strings = []
    o = 0
    n = len(blob)
    while o < n:
        if not any(blob[o:o + 4]):
            o += 4                      # an empty 4-byte slot
            continue
        end = blob.find(b"\0", o)
        if end < 0:
            raise ValueError("the string at 0x%x has no NUL before the end"
                             % o)
        raw = blob[o:end]
        if not raw or not all(32 <= c < 127 or c in (9, 10, 13) for c in raw):
            raise ValueError("bytes at 0x%x are not an ASCII string on an "
                             "4-byte boundary" % o)
        strings.append((o, raw.decode("ascii")))
        nxt = (end + 1 + 3) // 4 * 4
        if any(blob[end + 1:min(nxt, n)]):
            raise ValueError("the padding after the string at 0x%x is not "
                             "zero" % o)
        o = nxt
    if not strings:
        raise ValueError("no strings")
    return AssertTable(blob, strings)



@register
class AssertTableCodec(Codec):
    name = "asserttab"
    ext = (".ast",)
    platform = "ps2"
    title = "Externalized assert table"
    claims = AST_CLAIMS

    def parse(self, blob, ctx=None):
        return parse_ast(blob)

    def validate(self, obj, ctx=None):
        c = Checker("asserttab")
        c.count("strings", len(obj.strings))
        c.note("PAIRING", "how conditions and messages pair is unmeasured; "
               "strings are listed in file order", "asserttab.layout")
        return c.done()

    def spans(self, obj, blob, ctx=None):
        led = spans_mod.SpanLedger(len(blob), self.name)
        led.own(0, len(blob), "ast/strings", grade=provenance.INF,
                claim="asserttab.layout")
        return led.seal()

    def outline(self, obj, ctx=None):
        root = OutlineNode(
            "Assert table", kind=outline.CONTAINER, offset=0,
            size=len(obj.blob), grade=provenance.INF,
            claim="asserttab.layout",
            detail="%d strings" % len(obj.strings),
            fields=[("strings", len(obj.strings))], obj=obj)
        for i, (off, text) in enumerate(obj.strings):
            root.add(OutlineNode("%d" % i, offset=off, size=len(text) + 1,
                                 grade=provenance.INF,
                                 claim="asserttab.layout", detail=text))
        return root
