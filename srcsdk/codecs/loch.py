"""
srcsdk.codecs.loch — Criterion's `LOCH` localization blocks (`.loc`).

Revenge and Dominator keep their memory-card and system messages in
`DATA/MEM/<LANGUAGE>.LOC` (PS2, Xbox, Xbox 360) and Dominator's EA layer in
`EACN/Locale/English.loc` (PSP). Census 2026-10-23: 118 files. Three chunks,
each `{four-character tag, u32 size from the tag}`:

    LOCH  +8 u32 the number of LOCI chunks (1, or 0 on the 20 PSP files that
          have none: *inferred* from that agreement on 118 of 118), +12 u32 1
          (meaning unmeasured), +16 u32 offset of LOCL
    LOCI  (optional) +8 u32 count, +12 u32 0, then count x {u16 id, u16
          string index}
    LOCL  +8 u32 (0 on the corpus; read as a language slot, *unmeasured*),
          +12 u32 count, then count x u32 offsets from the LOCL tag to
          NUL-terminated UTF-16 strings

Byte order is the file's own: a chunk size that only fits read one way
decides it (little-endian on every corpus file, Xbox 360 included).

The outline lists every message under its id; strings are shown as the file
states them, `%1`-style placeholders included.

Read-only. Stdlib-only.
"""
import struct

from .base import Codec, register
from ..core import outline, provenance
from ..core import spans as spans_mod
from ..core.outline import OutlineNode
from ..validate.framework import Checker
from ..core.counts import counted

CLAIMS = (
    provenance.Claim(
        "loch.layout",
        "LOCH block: LOCH header chunk, LOCI index of {u16 id, u16 string "
        "index}, LOCL table of offsets to UTF-16 strings.",
        provenance.INF, ("Revenge", "Dominator"),
        "Census population 2026-10-23: every chunk size lands on the next "
        "tag or the end of the file, and every LOCI index and LOCL offset "
        "resolves, on 118 of 118 files.",
        "python -m unittest srcsdk.tests.test_loch",
        witnesses=(provenance.REVERSED,)),
)


class Loch(object):
    def __init__(self, blob, endian):
        self.blob = blob
        self.endian = endian
        self.header = ()
        self.index = []           # [(id, string index)]
        self.language = 0
        self.strings = []         # [(offset, text)]
        self.chunks = []          # [(tag, offset, size)]


def _read(blob, e):
    U = lambda o: struct.unpack_from(e + "I", blob, o)[0]
    n = len(blob)
    chunks = []
    o = 0
    while o + 8 <= n:
        tag = blob[o:o + 4]
        size = U(o + 4)
        if tag not in (b"LOCH", b"LOCI", b"LOCL") or size < 8 or o + size > n:
            raise ValueError("chunk at 0x%x (%r, %d bytes) does not fit the "
                             "%d-byte file" % (o, tag, size, n))
        chunks.append((tag.decode("ascii"), o, size))
        o += size
    if o != n:
        raise ValueError("the chunks end at 0x%x; the file is %d bytes"
                         % (o, n))
    return chunks


def parse_loch(blob):
    blob = bytes(blob)
    if blob[:4] != b"LOCH":
        raise ValueError("not a LOCH block: the file begins %s"
                         % blob[:4].hex(" "))
    errors = []
    for e in ("<", ">"):
        try:
            chunks = _read(blob, e)
            break
        except (ValueError, struct.error) as exc:
            errors.append(str(exc))
    else:
        raise ValueError("the chunk sizes fit neither byte order: %s"
                         % "; ".join(errors))
    L = Loch(blob, e)
    L.chunks = chunks
    tags = [c[0] for c in chunks]
    if tags not in (["LOCH", "LOCI", "LOCL"], ["LOCH", "LOCL"]):
        raise ValueError("chunks are %s, not LOCH, [LOCI,] LOCL" % tags)
    _t, ho, hs = chunks[0]
    L.header = struct.unpack_from(e + "3I", blob, ho + 8)
    if L.header[0] != len(tags) - 2:
        raise ValueError("LOCH's first word is %d and the file has %s"
                         % (L.header[0], counted(len(tags) - 2, "LOCI chunk")))
    if len(tags) == 3:
        _t, io, isz = chunks[1]
        count = struct.unpack_from(e + "I", blob, io + 8)[0]
        if 16 + 4 * count != isz:
            raise ValueError("LOCI says %d entries; its %d bytes hold %d"
                             % (count, isz, (isz - 16) // 4))
        L.index = [struct.unpack_from(e + "HH", blob, io + 16 + 4 * i)
                   for i in range(count)]
    _t, lo, lsz = chunks[-1]
    if L.header[2] != lo:
        raise ValueError("LOCH points at 0x%x for LOCL, which is at 0x%x"
                         % (L.header[2], lo))
    L.language, n = struct.unpack_from(e + "II", blob, lo + 8)
    if 16 + 4 * n > lsz:
        raise ValueError("LOCL's %d offsets do not fit its %d bytes"
                         % (n, lsz))
    codec = "utf-16-le" if e == "<" else "utf-16-be"
    for i in range(n):
        off = struct.unpack_from(e + "I", blob, lo + 16 + 4 * i)[0]
        s = lo + off
        if not lo + 16 + 4 * n <= s < lo + lsz:
            raise ValueError("string %d at 0x%x lies outside LOCL" % (i, s))
        end = s
        while end + 1 < lo + lsz and blob[end:end + 2] != b"\0\0":
            end += 2
        L.strings.append((s, blob[s:end].decode(codec, "replace")))
    return L


@register
class LochCodec(Codec):
    name = "loch"
    ext = (".loc",)
    magic = b"LOCH"
    platform = "any"
    title = "LOCH localization block"
    claims = CLAIMS

    def parse(self, blob, ctx=None):
        return parse_loch(blob)

    def validate(self, obj, ctx=None):
        c = Checker("loch")
        bad = [i for i, (k, s) in enumerate(obj.index)
               if s >= len(obj.strings)]
        c.error(not bad, "INDEX", "%d LOCI entries name a string past the "
                "%d-string table" % (len(bad), len(obj.strings)),
                "loch.layout")
        ids = [k for k, _s in obj.index]
        c.warn(len(set(ids)) == len(ids), "DUPLICATE_ID",
               "%d ids repeat" % (len(ids) - len(set(ids))), "loch.layout")
        c.count("strings", len(obj.strings))
        return c.done()

    def spans(self, obj, blob, ctx=None):
        led = spans_mod.SpanLedger(len(blob), self.name)
        for tag, off, size in obj.chunks:
            led.own(off, size, "loch/%s" % tag, grade=provenance.INF,
                    claim="loch.layout")
        return led.seal()

    def outline(self, obj, ctx=None):
        root = OutlineNode(
            "LOCH localization block", kind=outline.CONTAINER, offset=0,
            size=len(obj.blob), grade=provenance.INF, claim="loch.layout",
            detail="%d messages" % len(obj.strings),
            fields=[("byte order", "big-endian" if obj.endian == ">"
                     else "little-endian"),
                    ("header words (meaning unmeasured)", obj.header[:2]),
                    ("LOCL slot (meaning unmeasured)", obj.language),
                    ("index entries", len(obj.index)),
                    ("strings", len(obj.strings))], obj=obj)
        by_index = {}
        for k, s in obj.index:
            by_index.setdefault(s, []).append(k)
        for i, (off, text) in enumerate(obj.strings):
            ids = by_index.get(i, [])
            root.add(OutlineNode(
                "id %s" % ", ".join(str(k) for k in ids) if ids
                else "string %d (no id)" % i,
                kind=outline.LEAF, offset=off, size=2 * len(text) + 2,
                grade=provenance.INF, claim="loch.layout", detail=text,
                fields=[("string index", i), ("text", text)]))
        return root
