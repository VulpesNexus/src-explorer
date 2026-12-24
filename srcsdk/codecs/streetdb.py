"""
srcsdk.codecs.streetdb — the tagged database Burnout Revenge ships as
`STREET/DATA/MORE/STREAMED.DB`.

Catalogued as "Track world, streamed (B3+)" by its file name, **which is
wrong**: it holds no unit, no seek table and no geometry. It is a directory of
26 four-character sections — `CHIN`, `CHPG`, `CRPY`, `CRTM`, `CDPL`, `CDRL`,
`EXPL`, `FMAK`, `LGER`, `MGDT`, `NFDP`, `PRGR`, `SKLC`, `SADP`, `SAIN`,
`SASK`, `SPFC`, `SFNM`, `SLNM`, `RNTC`, `STNM`, `STEV`, `STPY`, `STEM`,
`TINF`, `TUPL` — whose names read as the game's street/online records
(*inferred* from the names only; no section is decoded).

What the bytes state, measured 2026-10-23 on the two held copies (Revenge
retail PS2 NTSC-U SLUS-21242 and Asia SLAJ-25066, byte-identical; *observed*):

    +0    "DB"                  magic
    +2    u16 big-endian 8      version (*inferred* from position)
    +4    u32 0
    +8    u32                   the file's own length (170,480 = 170,480)
    +12   u32 0
    +16   u32 26                section count
    +20   u32                   a hash or checksum (not verified)
    +24   26 x { char[4] tag (stored little-endian), u32 offset }
          offsets relative to the end of the directory, ascending, the
          first 0; a section runs to the next offset, the last to EOF

Stdlib-only.
"""
import collections
import struct

from ..core import outline as outline_mod
from ..core import provenance
from ..core import spans as spans_mod
from .base import Checker, Codec, OutlineNode, register

MAGIC = b"DB"
DIRECTORY = 24
ENTRY = 8

Section = collections.namedtuple("Section", "index tag offset size")


class StreetDatabase(object):

    def __init__(self, blob):
        self.blob = blob
        self.version = struct.unpack_from(">H", blob, 2)[0]
        self.stated_size = struct.unpack_from("<I", blob, 8)[0]
        self.count = struct.unpack_from("<I", blob, 16)[0]
        self.checksum = struct.unpack_from("<I", blob, 20)[0]
        self.base = DIRECTORY + ENTRY * self.count
        raw = []
        for k in range(self.count):
            at = DIRECTORY + ENTRY * k
            tag = blob[at:at + 4][::-1].decode("latin-1")
            raw.append((tag, struct.unpack_from("<I", blob, at + 4)[0]))
        self.sections = []
        for k, (tag, off) in enumerate(raw):
            end = raw[k + 1][1] if k + 1 < len(raw) else len(blob) - self.base
            self.sections.append(Section(k, tag, off, end - off))

    @property
    def cut_short(self):
        """`(bytes it should hold at least, bytes held)` of a cut file, or None."""
        return (self.stated_size, len(self.blob)) \
            if self.stated_size > len(self.blob) else None

    @property
    def ascending(self):
        offs = [s.offset for s in self.sections]
        return offs == sorted(offs) and (not offs or offs[0] == 0)


class StreetDbCodec(Codec):

    name = "streetdb"
    ext = ()
    weak_ext = (".db",)
    title = "Tagged street database (Revenge STREAMED.DB)"

    def sniff(self, blob):
        if blob is None or len(blob) < DIRECTORY or blob[:2] != MAGIC:
            return False
        count = struct.unpack_from("<I", blob, 16)[0]
        if not 0 < count < 1024:
            return False
        if DIRECTORY + ENTRY * min(count, 4) > len(blob):
            return False
        # Every tag is four printable ASCII characters.
        return all(all(32 <= c < 127 for c in
                       blob[DIRECTORY + ENTRY * k:DIRECTORY + ENTRY * k + 4])
                   for k in range(min(count, (len(blob) - DIRECTORY) // ENTRY)))

    def parse(self, blob, ctx=None):
        if blob[:2] != MAGIC:
            raise ValueError("not a tagged street database (no 'DB' magic)")
        db = StreetDatabase(blob)
        if db.base > len(blob):
            raise ValueError("a %d-section directory runs past the file"
                             % db.count)
        return db

    def outline(self, obj, ctx=None):
        root = OutlineNode(
            "Tagged database", kind=outline_mod.CONTAINER, offset=0,
            size=len(obj.blob), grade=provenance.OBS,
            detail="version %d, %d sections; section contents not decoded"
                   % (obj.version, obj.count))
        for s in obj.sections:
            root.add(OutlineNode(
                s.tag, kind=outline_mod.LEAF, offset=obj.base + s.offset,
                size=s.size, grade=provenance.OBS,
                detail="%s bytes" % format(s.size, ",")))
        return root

    def spans(self, obj, blob, ctx=None):
        led = spans_mod.SpanLedger(len(blob), self.name)
        led.own(0, obj.base, "streetdb/directory", grade=provenance.OBS)
        for s in obj.sections:
            if s.size > 0:
                led.carry(obj.base + s.offset, s.size,
                          "streetdb/%s" % s.tag)
        return led.seal(reason=spans_mod.NOT_MODELLED,
                        owner="streetdb/(unmodelled)")

    def validate(self, obj, ctx=None):
        c = Checker(self.name)
        c.error(obj.stated_size == len(obj.blob), "STATED_SIZE",
                "the header states %d bytes and the file has %d"
                % (obj.stated_size, len(obj.blob)))
        c.error(obj.ascending, "SECTION_ORDER",
                "section offsets do not ascend from 0")
        c.error(all(s.size >= 0 for s in obj.sections), "SECTION_EXTENT",
                "a section runs past the next one or the end of the file")
        return c.done()

    def summary(self, obj, ctx=None):
        return "Tagged database: %d sections (%s ...)" % (
            obj.count, ", ".join(s.tag for s in obj.sections[:4]))


register(StreetDbCodec)
