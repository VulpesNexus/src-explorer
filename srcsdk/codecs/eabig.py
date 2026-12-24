"""
srcsdk.codecs.eabig — EA `BIGF` archives (.big): a directory and its members.

Not a Criterion format. `BIGF` is Electronic Arts' long-published archive, and
it reaches the corpus through EA's own pipeline: `EACN/` on the Burnout Revenge
PS2 discs and `PSP_GAME/USRDIR/EACN/bundle.big` on the Burnout Dominator PSP
discs. The Burnout Legends PSP discs carry a second population under
`PSP_GAME/USRDIR/RD2DEMO/` with the same four-byte magic and a **different
directory layout**. Both are read here, and every file says which one it is.

**Layout `bigf` (EA's classic directory).** All fields big-endian except one:

    +0x00  "BIGF"
    +0x04  u32 LE   archive size                 == file size on 30 of 30
    +0x08  u32 BE   entry count
    +0x0C  u32 BE   header size (directory end; first member at or after it)
    +0x10  count x { u32 BE offset, u32 BE size, NUL-terminated name }
    then a short directory trailer (8 bytes on every corpus file, beginning
    `L2`) up to the header size, which this codec carries and does not read

The little-endian size word beside big-endian counts is the published quirk of
the format, and the corpus agrees with it rather than the codec assuming it.

**Layout `bigf-le24` (Legends' `RD2DEMO` directory).** Little-endian, fixed
24-byte records, offsets relative to a data start:

    +0x00  "BIGF"
    +0x04  u32 LE   entry count
    +0x08  u32 LE   data start (a multiple of the alignment)
    +0x0C  u32 LE   alignment (0x20 or 0x800 on corpus files)
    +0x10  20 bytes NUL-terminated ASCII text, meaning **unmeasured**
    +0x24  count x { char name[16], u32 LE size, u32 LE offset }

Nothing published names this layout, so it is held to a self-check that a wrong
reading cannot pass: each member's offset is the previous member's end rounded
up to the alignment, the first is 0, and the last one's rounded end is the end
of the file. Measured 2026-10-23 over the census population (134 files): the
self-check holds on **104 of 104** `bigf-le24` files and the classic checks on
**30 of 30** `bigf` files; 0 files are refused and 0 fail.

**Members** are keyed by the name the directory states, which is a path
(`account/...` on `bundle.big`), so the archive forms a tree. A member opens to
exactly its byte range, and a member that is itself an archive (`bundle.big`
holds `main.big`, `mainHUD.big`, ...) is claimed by this codec again.

Read-only: no writer is offered, so `build()` stays refused.

Stdlib-only.
"""
import struct

from .base import Codec, register
from ..core import locator as locator_mod
from ..core import outline, provenance
from ..core import spans as spans_mod
from ..core.outline import OutlineNode
from ..validate.framework import Checker

MAGIC = b"BIGF"
CLASSIC = "bigf"
LE24 = "bigf-le24"

LE24_HEAD = 0x24
LE24_RECORD = 24
LE24_NAME = 16
LE24_TAG = (0x10, 20)

CLAIMS = (
    provenance.Claim(
        "big.bigf",
        "Classic EA BIGF: 'BIGF', a little-endian archive size, then a "
        "big-endian entry count and header size, then {u32 BE offset, u32 BE "
        "size, NUL-terminated name} records.",
        provenance.OBS, ("Revenge PS2", "Dominator PSP"),
        "Census population 2026-10-23: 30 of 30 classic files have the LE "
        "size word equal to the file size, every record inside the header and "
        "every member inside the file.",
        "python -m unittest srcsdk.tests.test_eabig",
        witnesses=(provenance.COMMUNITY, provenance.REVERSED)),
    provenance.Claim(
        "big.le24",
        "Legends RD2DEMO BIGF: little-endian count, data start and alignment, "
        "a 20-byte text field whose meaning is unmeasured, then 24-byte "
        "{name[16], size, offset} records with offsets relative to the data "
        "start.",
        provenance.INF, ("Legends PSP",),
        "Census population 2026-10-23: on 104 of 104 files every offset is "
        "the previous member's end rounded up to the alignment and the last "
        "rounded end is the file size exactly.",
        "python -m unittest srcsdk.tests.test_eabig",
        witnesses=(provenance.REVERSED,)),
)


class BigEntry(object):
    __slots__ = ("index", "name", "offset", "size", "record_offset",
                 "record_size")

    def __init__(self, index, name, offset, size, record_offset, record_size):
        self.index = index
        self.name = name
        self.offset = offset            # absolute, in the archive
        self.size = size
        self.record_offset = record_offset
        self.record_size = record_size

    @property
    def end(self):
        return self.offset + self.size

    def __repr__(self):
        return "BigEntry(%r @%d +%d)" % (self.name, self.offset, self.size)


class BigArchive(object):
    """The directory of one `BIGF` file, in the layout it was read as."""

    def __init__(self, layout, entries, length, declared_size=None,
                 header_size=0, data_start=0, alignment=0, tag=b"",
                 trailer=(0, 0)):
        self.layout = layout
        self.entries = entries
        self.length = length            # bytes handed to parse()
        self.declared_size = declared_size
        self.header_size = header_size
        self.data_start = data_start
        self.alignment = alignment
        self.tag = tag
        self.trailer = trailer          # (offset, size) carried verbatim

    def entry(self, name):
        for e in self.entries:
            if e.name == name:
                return e
        return None

    def __repr__(self):
        return "BigArchive(%s, %d entries)" % (self.layout, len(self.entries))


def _tree_path(name):
    """`name` when every `/`-segment is non-empty, else `""`."""
    return name if name and all(name.split("/")) else ""


def _decode_name(raw):
    return raw.decode("latin-1").replace("\\", "/")


def _parse_classic(blob):
    """The classic layout, or a sentence naming the check that failed."""
    n = len(blob)
    if n < 16:
        return None, "shorter than the 16-byte classic header"
    declared = struct.unpack_from("<I", blob, 4)[0]
    count, header = struct.unpack_from(">II", blob, 8)
    if header > n or header < 16:
        return None, ("classic header size %d is outside the %d-byte file"
                      % (header, n))
    if count * 9 > header - 16:
        return None, ("classic entry count %d cannot fit in a %d-byte header"
                      % (count, header))
    entries = []
    pos = 16
    for i in range(count):
        if pos + 9 > header:
            return None, "classic record %d runs past the header" % i
        off, size = struct.unpack_from(">II", blob, pos)
        end = blob.find(b"\0", pos + 8, header)
        if end < 0:
            return None, "classic record %d has no NUL-terminated name" % i
        name = _decode_name(blob[pos + 8:end])
        if off + size > n:
            return None, ("classic record %d (%r) spans %d..%d, past the "
                          "%d-byte file" % (i, name, off, off + size, n))
        if size and off < header:
            return None, ("classic record %d (%r) starts at %d, inside the "
                          "%d-byte header" % (i, name, off, header))
        entries.append(BigEntry(i, name, off, size, pos, end + 1 - pos))
        pos = end + 1
    return BigArchive(CLASSIC, entries, n, declared_size=declared,
                      header_size=header, trailer=(pos, header - pos)), ""


def _parse_le24(blob):
    """The Legends 24-byte-record layout, or a sentence naming the failure."""
    n = len(blob)
    if n < LE24_HEAD:
        return None, "shorter than the 36-byte bigf-le24 header"
    count, start, align = struct.unpack_from("<III", blob, 4)
    if align == 0 or align & (align - 1):
        return None, "bigf-le24 alignment %d is not a power of two" % align
    table_end = LE24_HEAD + count * LE24_RECORD
    if table_end > start or start > n:
        return None, ("bigf-le24 table of %d records (ends %d) does not fit "
                      "before data start %d in a %d-byte file"
                      % (count, table_end, start, n))
    if start % align:
        return None, ("bigf-le24 data start %d is not a multiple of the "
                      "alignment %d" % (start, align))
    entries = []
    expect = 0
    for i in range(count):
        pos = LE24_HEAD + i * LE24_RECORD
        raw = blob[pos:pos + LE24_NAME]
        name = _decode_name(raw.split(b"\0", 1)[0])
        size, off = struct.unpack_from("<II", blob, pos + LE24_NAME)
        if off != expect:
            return None, ("bigf-le24 record %d (%r) is at relative offset %d; "
                          "the packing rule puts it at %d"
                          % (i, name, off, expect))
        if start + off + size > n:
            return None, ("bigf-le24 record %d (%r) ends at %d, past the "
                          "%d-byte file" % (i, name, start + off + size, n))
        entries.append(BigEntry(i, name, start + off, size, pos,
                                LE24_RECORD))
        expect = (off + size + align - 1) // align * align
    if count and start + expect != n:
        return None, ("bigf-le24 members end (aligned) at %d; the file is %d "
                      "bytes" % (start + expect, n))
    tag = blob[LE24_TAG[0]:LE24_TAG[0] + LE24_TAG[1]]
    return BigArchive(LE24, entries, n, header_size=table_end,
                      data_start=start, alignment=align, tag=tag), ""


def parse_big(blob):
    """`BigArchive`, or raise `ValueError` with a sentence."""
    blob = bytes(blob[:]) if not isinstance(blob, bytes) else blob
    if blob[:4] != MAGIC:
        raise ValueError("not an EA BIGF archive: the file begins %s, not "
                         "'BIGF'" % blob[:4].hex(" "))
    le4 = struct.unpack_from("<I", blob, 4)[0] if len(blob) >= 8 else -1
    # The classic size word names the file; when it does, that is the layout.
    order = ((_parse_classic, _parse_le24) if le4 == len(blob)
             else (_parse_le24, _parse_classic))
    why = []
    for fn in order:
        arc, reason = fn(blob)
        if arc is not None:
            return arc
        why.append(reason)
    raise ValueError("BIGF magic present but neither directory layout fits: "
                     + "; ".join(why))


@register
class BigCodec(Codec):
    name = "big"
    ext = (".big",)
    magic = MAGIC
    platform = "any"
    member_tree = True
    needs_whole_file = True
    claims = CLAIMS

    def parse(self, blob, ctx=None):
        return parse_big(blob)

    def validate(self, obj, ctx=None):
        c = Checker("big")
        if obj.layout == CLASSIC:
            c.error(obj.declared_size == obj.length, "SIZE_WORD",
                    "the archive-size word says %s bytes; %d were read"
                    % (obj.declared_size, obj.length), "big.bigf")
        names = [e.name for e in obj.entries]
        c.error(len(set(names)) == len(names), "DUPLICATE_NAME",
                "%d member names repeat" % (len(names) - len(set(names))),
                "big.%s" % ("bigf" if obj.layout == CLASSIC else "le24"))
        ordered = sorted(obj.entries, key=lambda e: e.offset)
        overlap = [b.name for a, b in zip(ordered, ordered[1:])
                   if a.size and b.size and b.offset < a.end]
        c.error(not overlap, "OVERLAP",
                "members overlap: %s" % ", ".join(overlap[:5]))
        unusable = [e.index for e in obj.entries if not _tree_path(e.name)]
        c.error(not unusable, "MEMBER_PATH",
                "records %s have an empty name or an empty path segment; "
                "they are keyed '#<record>' and sit outside the tree"
                % unusable[:10])
        c.count("members", len(obj.entries))
        c.count("member_bytes", sum(e.size for e in obj.entries))
        if obj.layout == LE24:
            c.note("UNMEASURED_FIELD", "the 20-byte text field at +0x10 is "
                   "carried; its meaning is unmeasured", "big.le24")
        return c.done()

    def spans(self, obj, blob, ctx=None):
        led = spans_mod.SpanLedger(len(blob), self.name)
        claim = "big.bigf" if obj.layout == CLASSIC else "big.le24"
        grade = provenance.OBS if obj.layout == CLASSIC else provenance.INF
        if obj.layout == CLASSIC:
            led.own(0, 16, "big/header", grade=grade, claim=claim)
        else:
            led.own(0, 16, "big/header", grade=grade, claim=claim)
            led.carry(16, 20, "big/text-field", reason=spans_mod.UNKNOWN,
                      detail="20 bytes of text, meaning unmeasured")
        for e in obj.entries:
            led.own(e.record_offset, e.record_size, "big/record/%d" % e.index,
                    grade=grade, claim=claim, detail=e.name)
            if e.size:
                led.carry(e.offset, e.size, "big/member/%d" % e.index,
                          reason=spans_mod.NOT_MODELLED,
                          detail="%s -- a member; its own codec reads it"
                                 % e.name)
        off, size = obj.trailer
        if size > 0:
            led.carry(off, size, "big/trailer", reason=spans_mod.UNKNOWN,
                      detail="directory trailer, not read")
        return led.seal(reason=spans_mod.PADDING, owner="big/(padding)")

    def outline(self, obj, ctx=None):
        claim = "big.bigf" if obj.layout == CLASSIC else "big.le24"
        grade = provenance.OBS if obj.layout == CLASSIC else provenance.INF
        fields = [("layout", obj.layout), ("members", len(obj.entries)),
                  ("member bytes", sum(e.size for e in obj.entries))]
        if obj.layout == CLASSIC:
            fields += [("archive size word", obj.declared_size),
                       ("header size", obj.header_size)]
        else:
            fields += [("data start", obj.data_start),
                       ("alignment", obj.alignment),
                       ("text field (+0x10, meaning unmeasured)",
                        obj.tag.split(b"\0", 1)[0].decode("latin-1"))]
        root = OutlineNode("EA BIGF archive", kind=outline.CONTAINER,
                           offset=0, size=obj.length, grade=grade,
                           claim=claim, fields=fields, obj=obj,
                           detail="%d members (%s)" % (len(obj.entries),
                                                       obj.layout))
        for e in obj.entries:
            root.add(OutlineNode(
                e.name, kind=outline.FILE, offset=e.offset, size=e.size,
                grade=grade, claim=claim, detail="%d bytes" % e.size,
                fields=[("index", e.index), ("offset", e.offset),
                        ("size", e.size)], obj=e))
        return root

    def members(self, obj, ctx=None):
        """Keyed by the stated name. A record whose name is empty or has an
        empty path segment (none in the corpus) is keyed `#<record index>`
        and carries no path, and validation names it: a tree row cannot be
        made of it, and inventing a name would mint an address the file does
        not state."""
        out = []
        for e in obj.entries:
            path = _tree_path(e.name)
            key = e.name if path else "#%d" % e.index
            out.append(locator_mod.Member(
                key, label=e.name or key, kind=outline.FILE, path=path,
                opens=e.size > 0, size=e.size, extent=(e.offset, e.size),
                obj=e))
        return out
