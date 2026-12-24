"""
srcsdk.codecs.hsmlsm — Burnout 3's per-vehicle `.hsm` / `.lsm` pair.

Catalogued as "model shape, high/low detail", and **that reading is refuted**
twice over: the project measured the two byte-for-byte the same size in every
pair (`ENGINE_FILE_FORMAT_MATRIX.md`), and the bytes hold no geometry at all —
no vertex, index or matrix anywhere, only small parameter records. What they
*are* is not established: `ENGINE_ECOLOGY.md` places them as Burnout 3's
engine sound model (B1 `.esm`, B2 `.bsm`), and the header's floats read like
an RPM range (1000, 9000, 6000, 9000) — **hypothesis**, correlated only.

What is measured, 2026-10-23, over every held file (79 `.hsm` + 79 `.lsm`,
Burnout 3 PS2 64 + Xbox 15 each; *observed*):

    +0    u32   3                  version, on 158 of 158
    +4    u32   0xCCCCCCCC         MSVC's uninitialised-stack fill: the
                                   exporter wrote a field it never set
    +8    float x 4                header parameters (unnamed)
    +24   48 bytes                 zero on every .lsm and 48 of 79 .hsm
    +72   12 blocks of 560 bytes:
            8 records of 68 bytes:
              u8 kind, u8 sub, u8 id, u8 0xCC   (0xCC on 15,168 of 15,168)
              float x 16                         (unnamed parameters)
            16-byte trailer
    = 6,792 bytes, the size of every file

`kind` 0 with `sub` 255 is an empty slot (3,234 of 7,584 `.hsm` records,
6,632 of 7,584 `.lsm`); the others take the values 2 to 7. Nothing here names
a field, so the parameters travel as numbers and the codec claims the framing
and nothing else. Stdlib-only.
"""
import collections
import struct

from ..core import outline as outline_mod
from ..core import provenance
from ..core import spans as spans_mod
from .base import Checker, Codec, OutlineNode, register

VERSION = 3
FILL = 0xCCCCCCCC
HEADER = 72
BLOCKS = 12
BLOCK = 560
RECORDS = 8
RECORD = 68
TRAILER = 16
SIZE = HEADER + BLOCKS * BLOCK          # 6,792

Record = collections.namedtuple("Record", "block index offset kind sub ident "
                                          "values")


class ParameterGraph(object):
    """One `.hsm` or `.lsm`: its header floats and its 96 record slots."""

    def __init__(self, blob):
        self.blob = blob
        self.header = struct.unpack_from("<4f", blob, 8)
        self.records = []
        for k in range(BLOCKS):
            base = HEADER + BLOCK * k
            for j in range(RECORDS):
                at = base + RECORD * j
                kind, sub, ident, pad = blob[at:at + 4]
                values = struct.unpack_from("<16f", blob, at + 4)
                self.records.append(Record(k, j, at, kind, sub, ident,
                                           values))

    @property
    def used(self):
        return [r for r in self.records if not (r.kind == 0 and r.sub == 255)]


class HsmLsmCodec(Codec):

    name = "hsmlsm"
    ext = (".hsm", ".lsm")
    title = "Burnout 3 vehicle parameter graph (.hsm/.lsm)"

    def sniff(self, blob):
        """Version 3, the 0xCC fill, and the exact size the framing implies."""
        if blob is None or len(blob) < 8:
            return False
        version, fill = struct.unpack_from("<2I", blob, 0)
        # The file is 6,792 bytes, smaller than any identification window,
        # so the whole file is what a sniff sees.
        return version == VERSION and fill == FILL and len(blob) == SIZE

    def parse(self, blob, ctx=None):
        if len(blob) != SIZE:
            raise ValueError("an .hsm/.lsm is %d bytes on every held file; "
                             "this one is %d" % (SIZE, len(blob)))
        return ParameterGraph(blob)

    def outline(self, obj, ctx=None):
        root = OutlineNode(
            "Vehicle parameter graph", kind=outline_mod.CONTAINER, offset=0,
            size=len(obj.blob), grade=provenance.OBS,
            detail="version 3; %d of %d record slots used; header %s"
                   % (len(obj.used), len(obj.records),
                      ", ".join("%g" % v for v in obj.header)))
        for k in range(BLOCKS):
            recs = [r for r in obj.records if r.block == k
                    and not (r.kind == 0 and r.sub == 255)]
            node = OutlineNode(
                "block %d" % k, kind=outline_mod.CONTAINER,
                offset=HEADER + BLOCK * k, size=BLOCK, grade=provenance.OBS,
                detail="%d records used of %d" % (len(recs), RECORDS))
            for r in recs:
                node.add(OutlineNode(
                    "record %d: kind %d, id %d" % (r.index, r.kind, r.ident),
                    kind=outline_mod.LEAF, offset=r.offset, size=RECORD,
                    grade=provenance.UNK,
                    detail="sub %d; parameters %s"
                           % (r.sub, ", ".join("%g" % v for v in r.values
                                               if v))))
            root.add(node)
        return root

    def spans(self, obj, blob, ctx=None):
        led = spans_mod.SpanLedger(len(blob), self.name)
        led.own(0, HEADER, "hsmlsm/header", grade=provenance.OBS)
        for k in range(BLOCKS):
            base = HEADER + BLOCK * k
            led.carry(base, RECORDS * RECORD, "hsmlsm/block%d.records" % k)
            led.carry(base + RECORDS * RECORD, TRAILER,
                      "hsmlsm/block%d.trailer" % k)
        return led.seal(reason=spans_mod.NOT_MODELLED,
                        owner="hsmlsm/(unmodelled)")

    def validate(self, obj, ctx=None):
        c = Checker(self.name)
        bad = [r.offset for r in obj.records
               if obj.blob[r.offset + 3] != 0xCC]
        c.error(not bad, "RECORD_PAD",
                "%d records do not end their tag in 0xCC (15,168 of 15,168 "
                "held records do): %s" % (len(bad), bad[:6]))
        c.note("PARAMETERS",
               "%d record slots used; field meanings are not established"
               % len(obj.used))
        return c.done()

    def summary(self, obj, ctx=None):
        return ("Burnout 3 vehicle parameter graph: %d of %d record slots "
                "used" % (len(obj.used), len(obj.records)))


register(HsmLsmCodec)
