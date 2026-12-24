"""
srcsdk.codecs.kfs — the `.kfs` slot table (Burnout 3 PS2/Xbox, Legends and
Dominator PSP).

Catalogued as "keyframe sequence" from the debug types `CB4KeyFrameTimeline`
and friends (`ENGINE_FILE_FORMAT_MATRIX.md`). What the bytes state, measured
2026-10-23 over every held `.kfs` (64; *observed*), corrected 2026-12-11:

    +0    u32   slot count       100 on 60 files, 106 on 2; two files are
                                 8 bytes of zero (an empty table)
    +4    u32   0
    +8    count x 16 bytes:
            u64  key             on 30 of 62 files the keys share their
                                 high word; no rule over all 62 is known
            u32  size            2048 on every slot of every file
            u32  offset          relative to **0x800**, and exactly the
                                 running sum of the sizes on 62 of 62
                                 (the slots tile)
    zero fill to 0x800           (62 of 62)
    +0x800 the slot data

**Corrected 2026-12-11: the slot data begins at 0x800, not at the end of the
table.** The earlier reading put slot 0 at `8 + 16 x count` (0x648 for 100
slots), which on every held file is inside the zero fill before 0x800. Read
from 0x800, **6,212 of 6,212** slots open with `{u32 1, u32 n, u32 32 x n}`
(n = 1..63); read from the end of the table, **0 of 6,212** do (*observed*;
receipt `fmt_kfs_corpus.json` of lane b3-native, external-recompilation sprint
of 2026-10-11). The directory has the same shape as `LOADSCRN.BIN`'s, whose
pictures also start at 0x800 (`codecs.loadscrn`).

**What a slot holds.** After the 12-byte opening above, 32-byte records. On
Burnout 3 NTSC-U the keys of `INTRO.KFS` are the 100 crash-junction stage
GtIDs of the `GAMEDATA.BGD` directories (100 of 100) and those of `AFTER.KFS`
are the GtIDs `000000000001`..`000000000100` (*observed*, same lane). That the
records are Crash mode camera keyframes read by
`CB3CameraEditor::LoadMungedKeyFrames` is an external native port's claim and
is not measured here, so the outline still calls them slots.

**The file stops inside its last slot.** The table declares `count x 2048`
bytes from 0x800 and the file holds fewer, by less than one slot on 62 of 62,
so the last slot is partial on disc. Read as a fact about the file, not a
defect: every file of every platform does it.

Stdlib-only.
"""
import collections
import struct

from ..core import outline as outline_mod
from ..core import provenance
from ..core import spans as spans_mod
from .base import Checker, Codec, OutlineNode, register

SLOT_RECORD = 16
TABLE_AT = 8
SLOT_SIZE = 2048
#: Where slot data begins: the end of a 2,048-byte directory, as in
#: `codecs.loadscrn`. Not `TABLE_AT + SLOT_RECORD * count` (corrected
#: 2026-12-11; see the module docstring).
DATA_START = 0x800

Slot = collections.namedtuple("Slot", "index key size offset present")


class SlotTable(object):

    def __init__(self, blob):
        self.blob = blob
        self.count = struct.unpack_from("<I", blob, 0)[0]
        self.table_end = TABLE_AT + SLOT_RECORD * self.count
        self.base = DATA_START if self.count else TABLE_AT
        self.slots = []
        for k in range(self.count):
            key, size, off = struct.unpack_from("<QII", blob,
                                                TABLE_AT + SLOT_RECORD * k)
            start = self.base + off
            present = max(0, min(size, len(blob) - start))
            self.slots.append(Slot(k, key, size, off, present))

    @property
    def tiles(self):
        run = 0
        for s in self.slots:
            if s.offset != run:
                return False
            run += s.size
        return True

    @property
    def declared_end(self):
        return self.base + sum(s.size for s in self.slots)


class KfsCodec(Codec):

    name = "kfs"
    ext = (".kfs",)
    title = "Slot table (.kfs)"

    def sniff(self, blob):
        if blob is None or len(blob) < 8:
            return False
        count, zero = struct.unpack_from("<2I", blob, 0)
        if zero:
            return False
        if count == 0:
            return len(blob) == 8
        if count > 4096 or TABLE_AT + SLOT_RECORD * count > len(blob):
            return False
        if TABLE_AT + SLOT_RECORD * count > DATA_START:
            return False                # the directory is one 2,048-byte block
        _key, size, off = struct.unpack_from("<QII", blob, TABLE_AT)
        return off == 0 and 0 < size <= 1 << 20

    def parse(self, blob, ctx=None):
        if len(blob) < 8:
            raise ValueError("a .kfs opens with an 8-byte count")
        return SlotTable(blob)

    def outline(self, obj, ctx=None):
        root = OutlineNode(
            "Slot table", kind=outline_mod.CONTAINER, offset=0,
            size=len(obj.blob), grade=provenance.OBS,
            detail="%d slots, %s; contents not established"
                   % (obj.count, "tiling" if obj.tiles else "NOT tiling"))
        for s in obj.slots:
            root.add(OutlineNode(
                "slot %d" % s.index, kind=outline_mod.LEAF,
                offset=obj.base + s.offset, size=s.present,
                grade=provenance.OBS,
                detail="key 0x%016x, %d of %d bytes on disc"
                       % (s.key, s.present, s.size)))
        return root

    def spans(self, obj, blob, ctx=None):
        led = spans_mod.SpanLedger(len(blob), self.name)
        led.own(0, obj.table_end, "kfs/table", grade=provenance.OBS)
        if obj.base > obj.table_end:
            led.own(obj.table_end, obj.base - obj.table_end, "kfs/zero fill",
                    grade=provenance.OBS)
        for s in obj.slots:
            if s.present:
                led.carry(obj.base + s.offset, s.present,
                          "kfs/slot%d" % s.index)
        return led.seal(reason=spans_mod.NOT_MODELLED,
                        owner="kfs/(unmodelled)")

    def validate(self, obj, ctx=None):
        c = Checker(self.name)
        c.error(obj.tiles, "SLOTS_DO_NOT_TILE",
                "slot offsets are not the running sum of their sizes, which "
                "they are on 62 of 62 held tables")
        short = obj.declared_end - len(obj.blob)
        c.warn(obj.count == 0 or 0 <= short < SLOT_SIZE, "SLOT_EXTENT",
               "the table declares %d bytes past the end of the file; every "
               "held table ends inside its last slot (under %d)"
               % (short, SLOT_SIZE))
        if obj.count and 0 < short < SLOT_SIZE:
            c.note("LAST_SLOT_PARTIAL",
                   "the last slot has %d of %d bytes on disc, as on every "
                   "held table" % (SLOT_SIZE - short, SLOT_SIZE))
        return c.done()

    def summary(self, obj, ctx=None):
        return "Slot table: %d slots of 2,048 bytes" % obj.count


register(KfsCodec)
