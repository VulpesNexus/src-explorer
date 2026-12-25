"""
srcsdk.codecs.foreign — other companies' data carried on the Burnout discs.

Demo compilations and cover-disc extras put other games' files on the Burnout
media: NFL Street 2 and Need for Speed Underground demos on the Revenge and
Burnout 3 PS2 discs, and five titles on the Burnout Legends PSP demo
(Virtua Tennis World Tour, TOCA Race Driver 2, Lemmings, Mercury, WipEout
Pure, MediEvil Resurrection). None of it is Criterion's, and none of it speaks
for the Burnout engine. This module **identifies every such file, lists the
members of the archives, and decodes what is standard or self-describing**;
encrypted files are shown as encrypted.

=====================  ======  ==============================================
format (codec)         corpus  what is read (all checks observed on the corpus,
                               `test_foreign`)
=====================  ======  ==============================================
`TERF` (`terf`)        96      EA Tiburon chunked container (NFL Street 2):
                               {tag, u32 size} chunks walk the file exactly
                               (TERF, DIR1, DATA, COMP, HSH1); DIR1 lists
                               {u32 offset from DATA, u32 size} members
`QL01` (`qkl`)         4       NFL Street 2 pack: FILS (48-byte names), DTLS
                               {u32 file<<16 | kind, u32, u32 offset}; each
                               file's kind-0 entry points at a `TERF` inside
                               the DATA chunk, bounded by its own chunk walk
NFSU (`nfsu`)          25      NFS Underground volumes, identified by magic:
                               ZDIR (directory), MOIR, JDLZ (EA compression;
                               sizes read), SCHl (EA audio stream; its blocks
                               walked), the 0xB3300000 bundle; not decoded
`MOIK` (`xom`)         37      Team17 XOM object files (Lemmings): TYPE table
                               (name, count, GUID), GUID, SCHM, STRS string
                               table (decoded), CTNR data (carried)
PAQ (`paq`)            2       Mercury archive: u32 2001, count, data start,
                               {hash, size, offset, size}; members contiguous
                               to the end of the file
WAD (`wad`)            3       WipEout Pure: u32 1, count, {hash, offset, size,
                               size}; members inside the file, 64-aligned
`TOCS` (`tocs`)        1       MediEvil Resurrection: six group tables
                               {name[32], u32 size, u32 offset}, listed with
                               the record tags they carry
`.ste` (`lemmings`)    8       Lemmings level preview: u32 1, u32 0, u32 256,
                               u32 64, u32 (unmeasured), 256 x 64 A1BGR5
                               pixels -- decoded
`.paw` (`lemmings`)    8       Lemmings level data: a zero-filled head, then
                               16-bit pixel-like words; layout unmeasured
`.sbr`, `.sbk`         4       not claimed here: Lemmings sound, read by
                               `codecs.xomsound` (the sound package)
`txet` (`vtwt-text`)   5       Virtua Tennis text tables: 'text' tag, u32 size
                               == file, u32 offsets, UTF-16LE strings -- decoded
VTWT data (`vtwt`)     370     the other Virtua Tennis files: named by their
                               folder and file names, leading words shown;
                               layouts not decoded
RD2 `.zig`/`.dat`      16      TOCA Race Driver 2: encrypted (no plaintext
(`rd2-enc`)                    header, constant 28-byte lead on the `.ZIG`);
                               not decrypted
`.jbf` (`jbf`)         3       Paint Shop Pro browser cache: magic, version,
                               the folder it describes, and a small JPEG of
                               each picture that was in it -- decoded
=====================  ======  ==============================================

Read-only; stdlib only.
"""
import math
import re
import struct

from . import jpeg
from .base import Codec, DECLARED, MAGIC as MAGIC_CONF, Match, register
from ..core import locator as locator_mod
from ..core import outline, preview, provenance
from ..core import spans as spans_mod
from ..core.outline import OutlineNode
from ..validate.framework import Checker

TEXT = getattr(preview, "TEXT", "text")

CLAIMS = (
    provenance.Claim(
        "foreign.terf", "TERF: {tag, u32 size} chunks to the end of the file; "
        "DIR1 {offset from DATA, size} member list.", provenance.OBS,
        ("Revenge PS2 (NFL Street 2 demo)",),
        "96 of 96 TERF files walk to EOF; every DIR1 member lies in DATA.",
        "python -m unittest srcsdk.tests.test_foreign",
        witnesses=(provenance.REVERSED,)),
    provenance.Claim(
        "foreign.archives", "QL01, PAQ, WAD, TOCS, XOM and AFS directory "
        "layouts as read here.", provenance.INF, ("Legends PSP demo",
                                                  "Revenge PS2"),
        "Directories land inside their files and members are disjoint on "
        "every corpus file.",
        "python -m unittest srcsdk.tests.test_foreign",
        witnesses=(provenance.REVERSED,)),
    provenance.Claim(
        "foreign.images", "Lemmings .ste: 20-byte head and 256 x 64 A1BGR5; "
        "VTWT text tables: offsets to UTF-16LE strings.", provenance.INF,
        ("Legends PSP demo",),
        "Sizes hold on 8 of 8 .ste (renders show level art) and 5 of 5 text "
        "tables (strings end on NUL at the next offset).",
        "python -m unittest srcsdk.tests.test_foreign",
        witnesses=(provenance.REVERSED,)),
)

FOREIGN = ("foreign data: not Criterion's format, and it does not speak for "
           "the Burnout engine")


def _norm(path):
    return "/" + (path or "").replace("\\", "/").lstrip("/")


def _base(path):
    return _norm(path).rsplit("/", 1)[-1]


def entropy(blob):
    if not blob:
        return 0.0
    counts = [0] * 256
    for b in blob:
        counts[b] += 1
    n = float(len(blob))
    return -sum(c / n * math.log(c / n, 2) for c in counts if c)


class Item(object):
    """A member or a listed record: label, byte range, note."""
    __slots__ = ("key", "label", "offset", "size", "note")

    def __init__(self, key, label, offset, size, note=""):
        self.key = key
        self.label = label
        self.offset = offset
        self.size = size
        self.note = note


class Foreign(object):
    """The common model: what the file is, its fields, items, pictures."""

    def __init__(self, kind, length, fields=(), items=(), regions=(),
                 notes=(), pictures=(), text=None, owner=""):
        self.kind = kind
        self.length = length
        self.fields = list(fields)
        self.items = list(items)        # members (or listings)
        self.regions = list(regions)    # [(label, offset, size, owned)]
        self.notes = list(notes)
        self.pictures = list(pictures)  # [(label, w, h, rgba)]
        self.text = text
        self.owner = owner


class _ForeignCodec(Codec):
    #: Other games' data on a Burnout disc: identified and listed, never
    #: authored (decided 2026-10-23). `tools.assetexport` says so.
    foreign = True
    claims = CLAIMS
    claim = "foreign.archives"

    def validate(self, obj, ctx=None):
        c = Checker(self.name)
        c.note("FOREIGN", "%s (%s)" % (FOREIGN, obj.owner or obj.kind))
        for code, msg in obj.notes:
            c.note(code, msg, self.claim)
        c.count("items", len(obj.items))
        return c.done()

    def spans(self, obj, blob, ctx=None):
        led = spans_mod.SpanLedger(len(blob), self.name)
        taken = []
        for label, off, size, owned in obj.regions:
            if size <= 0 or off + size > len(blob):
                continue
            if any(off < b and a < off + size for a, b in taken):
                continue
            taken.append((off, off + size))
            if owned:
                led.own(off, size, "%s/%s" % (self.name, label),
                        grade=provenance.INF, claim=self.claim)
            else:
                led.carry(off, size, "%s/%s" % (self.name, label),
                          reason=spans_mod.NOT_MODELLED)
        return led.seal()

    def outline(self, obj, ctx=None):
        root = OutlineNode(
            "%s (%s)" % (self.title, obj.owner) if obj.owner else self.title,
            kind=outline.CONTAINER, offset=0, size=obj.length,
            grade=provenance.INF, claim=self.claim, detail=FOREIGN,
            fields=obj.fields, obj=obj)
        for label, off, size, owned in obj.regions:
            if not any(i.offset == off for i in obj.items):
                root.add(OutlineNode(label, kind=outline.LEAF, offset=off,
                                     size=size, grade=provenance.INF,
                                     detail="read" if owned else "carried"))
        for i in obj.items[:2000]:
            root.add(OutlineNode(i.label, kind=outline.FILE if i.size else
                                 outline.LEAF, offset=i.offset, size=i.size,
                                 grade=provenance.INF, claim=self.claim,
                                 detail=i.note, obj=i))
        return root

    def previews(self, obj, ctx=None):
        out = {}
        if obj.pictures:
            out[preview.IMAGE] = [preview.ImageTrack(lbl, width=w, height=h,
                                                     rgba=rgba)
                                  for lbl, w, h, rgba in obj.pictures]
        if obj.text:
            from . import plaintext
            out[TEXT] = [plaintext.TextTrack(
                "strings", text=obj.text, encoding="utf-8",
                lines=obj.text.count("\n") + 1, obj=obj)]
        return out


class _ForeignArchive(_ForeignCodec):
    """A foreign codec whose items are members. Only these are locator
    resolvers: a codec with nothing to address must not declare
    `members()` (`codecs.base.register`)."""

    def members(self, obj, ctx=None):
        return [locator_mod.Member(
            i.key, label=i.label, kind=outline.FILE,
            opens=bool(i.size) and i.offset is not None, size=i.size,
            extent=(i.offset, i.size) if i.size and i.offset is not None
            else None, obj=i) for i in obj.items]


def _unique_keys(items):
    seen = {}
    for i in items:
        seen[i.key] = seen.get(i.key, 0) + 1
    for n, i in enumerate(items):
        if seen[i.key] > 1 or not i.key:
            i.key = "#%d" % n
    return items


# ------------------------------------------------------------ TERF ----
def terf_chunks(blob, start=0, end=None):
    """`[(tag, offset, size)]` walking {tag, u32 size} chunks, and the
    position the walk stopped at."""
    end = len(blob) if end is None else end
    pos = start
    out = []
    while pos + 8 <= end:
        tag = blob[pos:pos + 4]
        size = struct.unpack_from("<I", blob, pos + 4)[0]
        if size < 8 or pos + size > end or not re.match(rb"^[A-Z0-9]{4}$",
                                                        tag):
            break
        out.append((tag.decode("latin-1"), pos, size))
        pos += size
    return out, pos


def parse_terf(blob):
    blob = bytes(blob)
    if blob[:4] != b"TERF":
        raise ValueError("not a TERF container: the file begins %s"
                         % blob[:4].hex(" "))
    chunks, stop = terf_chunks(blob)
    if stop != len(blob):
        raise ValueError("the TERF chunk walk stops at %d of %d bytes"
                         % (stop, len(blob)))
    items = []
    dirs = [c for c in chunks if c[0] == "DIR1"]
    data = [c for c in chunks if c[0] == "DATA"]
    if dirs and data:
        _, dp, ds = dirs[0]
        _, ap, asz = data[0]
        for i in range((ds - 16) // 8):
            off, size = struct.unpack_from("<II", blob, dp + 16 + 8 * i)
            if not size:
                continue
            if off + size > asz:
                raise ValueError("DIR1 entry %d (%d bytes at %d) runs past "
                                 "the DATA chunk" % (i, size, off))
            head = blob[ap + off:ap + off + 4]
            note = head.decode("latin-1") if re.match(rb"^[ -~]{4}$", head) \
                else head.hex(" ")
            items.append(Item("%d" % i, "entry %d" % i, ap + off, size,
                              "begins %s" % note))
    head = blob[8:16]
    return Foreign("terf", len(blob),
                   [("chunks", ", ".join(t for t, _, _ in chunks)),
                    ("head bytes 8-15 (unmeasured)", head.hex(" ")),
                    ("members", len(items))], items,
                   [(t, o, 8, True) for t, o, s in chunks],
                   owner="EA Tiburon, NFL Street 2")


@register
class TerfCodec(_ForeignArchive):
    name = "terf"
    title = "TERF container"
    magic = b"TERF"
    weak_ext = (".dat",)
    platform = "ps2"
    needs_whole_file = True
    claim = "foreign.terf"

    def parse(self, blob, ctx=None):
        return parse_terf(blob)


# ------------------------------------------------------------ QL01 ----
def parse_qkl(blob):
    blob = bytes(blob)
    if blob[:4] != b"QL01" or len(blob) < 24:
        raise ValueError("not a QL01 pack: the file begins %s"
                         % blob[:4].hex(" "))
    hsize, total = struct.unpack_from("<II", blob, 4)
    if blob[12:16] != b"FILS":
        raise ValueError("no FILS chunk at +12")
    fsize, fcount = struct.unpack_from("<II", blob, 16)
    if 24 + 48 * fcount != 12 + fsize:
        raise ValueError("FILS holds %d names of 48 bytes; its size %d says "
                         "otherwise" % (fcount, fsize))
    names = [blob[24 + 48 * i:72 + 48 * i].split(b"\0", 1)[0]
             .decode("latin-1") for i in range(fcount)]
    dp = 12 + fsize
    if blob[dp:dp + 4] != b"DTLS":
        raise ValueError("no DTLS chunk after FILS (at %d)" % dp)
    dsize, dcount = struct.unpack_from("<II", blob, dp + 4)
    if 12 + 12 * dcount != dsize or dp + dsize != total:
        raise ValueError("DTLS (%d entries, %d bytes) does not end at the "
                         "data start %d" % (dcount, dsize, total))
    if blob[total:total + 4] != b"DATA":
        raise ValueError("no DATA chunk at %d" % total)
    items = []
    for i in range(dcount):
        a, b, c = struct.unpack_from("<III", blob, dp + 12 + 12 * i)
        if a & 0xFFFF or b:
            continue
        fi = a >> 16
        at = total + c
        if fi >= len(names) or blob[at:at + 4] != b"TERF":
            raise ValueError("DTLS entry %d does not point at a TERF for a "
                             "named file" % i)
        chunks, stop = terf_chunks(blob, at)
        items.append(Item(names[fi], names[fi], at, stop - at,
                          "TERF, %d chunks" % len(chunks)))
    return Foreign("qkl", len(blob),
                   [("files named", len(names)), ("DTLS entries", dcount),
                    ("data start", total), ("TERF members", len(items))],
                   _unique_keys(items),
                   [("head", 0, 12, True), ("FILS", 12, fsize, True),
                    ("DTLS", dp, dsize, True)],
                   notes=[("DTLS", "entries of kind 1 and 2 point inside "
                           "the TERF members; listed by kind 0 only")],
                   owner="EA Tiburon, NFL Street 2")


@register
class QklCodec(_ForeignArchive):
    name = "qkl"
    title = "QL01 pack"
    ext = (".qkl",)
    magic = b"QL01"
    platform = "ps2"
    needs_whole_file = True
    member_tree = False

    def parse(self, blob, ctx=None):
        return parse_qkl(blob)


# ------------------------------------------------------------ NFSU ----
NFSU_KINDS = {b"\xb3\xb5\xef\x01": "ZDIR directory",
              b"MOIR": "MOIR block", b"JDLZ": "JDLZ-compressed block",
              b"SCHl": "EA SCHl audio stream",
              b"\x00\x000\xb3": "0xB3300000 bundle"}


def parse_nfsu(blob):
    blob = bytes(blob)
    kind = NFSU_KINDS.get(blob[:4])
    if kind is None:
        raise ValueError("not a known NFS Underground volume head (%s)"
                         % blob[:4].hex(" "))
    fields = [("first block", kind)]
    regions = [("head", 0, 16, True)]
    if blob[:4] == b"JDLZ":
        a, b, un, co = struct.unpack_from("<BBxxII", blob, 4)
        fields += [("JDLZ version bytes", "%d, 0x%02X" % (a, b)),
                   ("first block unpacked", un), ("first block packed", co)]
    elif blob[:4] == b"SCHl":
        tags = {}
        pos = 0
        while pos + 8 <= len(blob) and blob[pos:pos + 2] == b"SC":
            t = blob[pos:pos + 4].decode("latin-1")
            s = struct.unpack_from("<I", blob, pos + 4)[0]
            if s < 8:
                break
            tags[t] = tags.get(t, 0) + 1
            pos += s
            if t == "SCEl":
                break
        fields += [("first stream blocks", ", ".join(
            "%s x%d" % kv for kv in sorted(tags.items()))),
                   ("first stream ends", pos)]
        regions = [("first stream", 0, pos, True)]
    elif blob[:4] == b"MOIR":
        fields += [("words 1-4 (unmeasured)", " ".join(
            "0x%X" % w for w in struct.unpack_from("<4I", blob, 4)))]
    return Foreign("nfsu", len(blob), fields, (), regions,
                   notes=[("VOLUME", "a volume addressed by ZDIR; its "
                           "segmentation is not decoded")],
                   owner="EA Black Box, NFS Underground demo")


@register
class NfsuCodec(_ForeignCodec):
    name = "nfsu"
    title = "NFS Underground demo volume"
    platform = "ps2"
    needs_whole_file = False

    def match(self, path=None, blob=None):
        if blob is None or "/nfsunder/" not in _norm(path).lower():
            return None
        if bytes(blob[:4]) in NFSU_KINDS:
            return Match(self, MAGIC_CONF, "NFSUNDER/ volume with a known "
                                           "head")
        return None

    def parse(self, blob, ctx=None):
        return parse_nfsu(blob)


# ------------------------------------------------------------- XOM ----
def parse_xom(blob):
    blob = bytes(blob)
    if blob[:4] != b"MOIK" or len(blob) < 0x40:
        raise ValueError("not a XOM (MOIK) file: it begins %s"
                         % blob[:4].hex(" "))
    ntypes = struct.unpack_from("<I", blob, 0x18)[0]
    pos = 0x40
    types = []
    for i in range(ntypes):
        if blob[pos:pos + 4] != b"TYPE":
            raise ValueError("type record %d at %d is not 'TYPE'" % (i, pos))
        count = struct.unpack_from("<I", blob, pos + 8)[0]
        guid = blob[pos + 16:pos + 32].hex()
        name = blob[pos + 32:pos + 64].split(b"\0", 1)[0].decode("latin-1")
        types.append((name, count, guid))
        pos += 0x40
    if blob[pos:pos + 4] != b"GUID" or blob[pos + 16:pos + 20] != b"SCHM":
        raise ValueError("GUID and SCHM do not follow the type table at %d"
                         % pos)
    sp = pos + 32
    if blob[sp:sp + 4] != b"STRS":
        raise ValueError("no STRS string table at %d" % sp)
    scount, ssize = struct.unpack_from("<II", blob, sp + 4)
    base = sp + 12 + 4 * scount
    if base + ssize > len(blob):
        raise ValueError("STRS (%d strings, %d bytes) runs past the file"
                         % (scount, ssize))
    offs = struct.unpack_from("<%dI" % scount, blob, sp + 12)
    strings = []
    for o in offs:
        if o >= ssize:
            raise ValueError("string offset %d is outside the %d-byte table"
                             % (o, ssize))
        end = blob.find(b"\0", base + o, base + ssize)
        strings.append(blob[base + o:end if end >= 0 else base + ssize]
                       .decode("latin-1"))
    cp = base + ssize
    ctnr = blob[cp:cp + 4] == b"CTNR"
    items = [Item("type/%d" % i, "%s x%d" % (n, c), 0x40 + 0x40 * i, 0x40,
                  "GUID %s" % g) for i, (n, c, g) in enumerate(types)]
    return Foreign("xom", len(blob),
                   [("types", ntypes), ("objects", sum(t[1] for t in types)),
                    ("strings", scount),
                    ("container data", "CTNR at %d" % cp if ctnr else
                     "none")], items,
                   [("head", 0, 0x40, True),
                    ("types", 0x40, 0x40 * ntypes, True),
                    ("GUID+SCHM", pos, 32, True),
                    ("STRS", sp, 12 + 4 * scount + ssize, True),
                    ("CTNR objects", cp, len(blob) - cp, False)],
                   notes=[("CTNR", "object containers are carried, not "
                           "decoded")],
                   text="\n".join(strings), owner="Team17, Lemmings")


@register
class XomCodec(_ForeignCodec):
    name = "xom"
    title = "Team17 XOM object file (MOIK)"
    ext = (".xom", ".bdl")
    magic = b"MOIK"
    platform = "psp"
    needs_whole_file = True

    def match(self, path=None, blob=None):
        # A MOIK `.sbk` is a sound bank: `codecs.xomsound` reads its audio,
        # and the magic alone must not take it from that reader.
        if _base(path).lower().endswith(".sbk"):
            return None
        return Codec.match(self, path, blob)

    def parse(self, blob, ctx=None):
        return parse_xom(blob)


# ------------------------------------------------- PAQ / WAD / TOCS ----
def parse_paq(blob):
    blob = bytes(blob)
    if len(blob) < 16:
        raise ValueError("a PAQ head is 16 bytes")
    magic, count, start, zero = struct.unpack_from("<4I", blob, 0)
    if magic != 2001 or start != 16 + 16 * count:
        raise ValueError("not a Mercury PAQ: magic %d (2001 expected) and "
                         "data start %d (16 + 16 x %d expected)"
                         % (magic, start, count))
    items = []
    expect = start
    for i in range(count):
        h, size, off, size2 = struct.unpack_from("<4I", blob, 16 + 16 * i)
        if off != expect or off + size > len(blob):
            raise ValueError("PAQ entry %d is at %d; the packing puts it at "
                             "%d" % (i, off, expect))
        items.append(Item("%08x" % h, "%08x" % h, off, size,
                          "%d bytes (second size %d)" % (size, size2)))
        expect = off + size
    if expect != len(blob):
        raise ValueError("PAQ members end at %d; the file is %d bytes"
                         % (expect, len(blob)))
    return Foreign("paq", len(blob), [("members", count)],
                   _unique_keys(items), [("table", 0, start, True)],
                   owner="Archer Maclean's Mercury")


@register
class PaqCodec(_ForeignArchive):
    name = "paq"
    title = "Mercury PAQ archive"
    ext = (".paq",)
    platform = "psp"
    needs_whole_file = True

    def parse(self, blob, ctx=None):
        return parse_paq(blob)


def parse_wad(blob):
    blob = bytes(blob)
    if len(blob) < 8:
        raise ValueError("a WAD head is 8 bytes")
    one, count = struct.unpack_from("<II", blob, 0)
    table = 8 + 16 * count
    if one != 1 or table > len(blob):
        raise ValueError("not a WipEout Pure WAD: word 0 is %d and %d "
                         "entries do not fit" % (one, count))
    items = []
    spans = []
    for i in range(count):
        h, off, size, size2 = struct.unpack_from("<4I", blob, 8 + 16 * i)
        if off < table or off + size > len(blob):
            raise ValueError("WAD entry %d (%d bytes at %d) is outside the "
                             "file's data area" % (i, size, off))
        items.append(Item("%08x" % h, "%08x" % h, off, size,
                          "%d bytes (second size %d)" % (size, size2)))
        spans.append((off, off + size))
    spans.sort()
    for (a0, a1), (b0, b1) in zip(spans, spans[1:]):
        if b0 < a1:
            raise ValueError("WAD members overlap at %d" % b0)
    return Foreign("wad", len(blob), [("members", count)],
                   _unique_keys(items), [("table", 0, table, True)],
                   owner="SCE Studio Liverpool, WipEout Pure")


@register
class WadCodec(_ForeignArchive):
    name = "wad"
    title = "WipEout Pure WAD archive"
    ext = (".wad",)
    platform = "psp"
    needs_whole_file = True

    def parse(self, blob, ctx=None):
        return parse_wad(blob)


def parse_tocs(blob):
    blob = bytes(blob)
    if blob[:4] != b"TOCS":
        raise ValueError("not a TOCS archive: it begins %s"
                         % blob[:4].hex(" "))
    count, toc_size, one = struct.unpack_from("<III", blob, 4)
    if 16 + 40 * count > toc_size or toc_size > len(blob):
        raise ValueError("%d group records do not fit the %d-byte table area"
                         % (count, toc_size))
    recs = []
    for i in range(count):
        at = 16 + 40 * i
        name = blob[at:at + 32].split(b"\0", 1)[0].decode("latin-1")
        word, off = struct.unpack_from("<II", blob, at + 32)
        if off and not 16 + 40 * count <= off < toc_size:
            raise ValueError("group table %r starts at %d, outside the table "
                             "area" % (name, off))
        recs.append((i, name, word, off))
    starts = sorted(set(o for _, _, _, o in recs if o)) + [toc_size]
    items = []
    for i, name, word, off in recs:
        if not off:
            items.append(Item(name or "#%d" % i, name, None, 0,
                              "no table (offset 0)"))
            continue
        end = starts[starts.index(off) + 1]
        tags = {}
        for m in re.finditer(rb"([A-Z]{3})\0", blob[off:end]):
            t = m.group(1).decode()
            tags[t] = tags.get(t, 0) + 1
        items.append(Item(name, name, off, end - off, "word %d; %s" % (
            word, ", ".join("%s x%d" % kv for kv in sorted(tags.items()))
            or "no tags")))
    return Foreign("tocs", len(blob),
                   [("group tables", count), ("table area", toc_size)],
                   _unique_keys(items),
                   [("head", 0, 16 + 40 * count, True)],
                   notes=[("GROUPS", "a group table runs to the next one; "
                           "its records (three-letter type tags) are not "
                           "decoded, and each record's word is unmeasured")],
                   owner="SCE Cambridge, MediEvil Resurrection")


@register
class TocsCodec(_ForeignArchive):
    name = "tocs"
    title = "MediEvil TOCS archive"
    magic = b"TOCS"
    weak_ext = (".bin",)
    platform = "psp"

    def parse(self, blob, ctx=None):
        return parse_tocs(blob)


# --------------------------------------------------------- Lemmings ----
def a1bgr5(v):
    return bytes(((v & 31) * 255 // 31, ((v >> 5) & 31) * 255 // 31,
                  ((v >> 10) & 31) * 255 // 31, 255))


def parse_lemmings(blob, ext):
    blob = bytes(blob)
    n = len(blob)
    if ext == ".ste":
        if n < 20:
            raise ValueError("a .ste head is 20 bytes")
        one, zero, w, h, x = struct.unpack_from("<5I", blob, 0)
        if one != 1 or not w or not h or 20 + 2 * w * h != n:
            raise ValueError("a .ste is a 20-byte head and width x height "
                             "16-bit pixels; %d x %d does not give %d bytes"
                             % (w, h, n))
        words = struct.unpack_from("<%dH" % (w * h), blob, 20)
        rgba = b"".join(a1bgr5(v) for v in words)
        return Foreign("ste", n, [("width", w), ("height", h),
                                  ("word 4 (unmeasured)", x)], (),
                       [("head", 0, 20, True), ("pixels", 20, n - 20, True)],
                       pictures=[("level preview", w, h, rgba)],
                       owner="Team17, Lemmings")
    if ext == ".sbr":
        if n < 32 or blob[:16].count(0) != 16:
            raise ValueError("a Lemmings .sbr begins with a 16-byte zero "
                             "block")
        return Foreign("sbr", n, [("ADPCM blocks", n // 16)], (),
                       [("zero block", 0, 16, True)],
                       notes=[("AUDIO", "raw SPU ADPCM blocks, no header: "
                               "the sample rate is not stated; decoding is "
                               "the sound codecs' subject")],
                       owner="Team17, Lemmings")
    if ext == ".paw":
        first = next((i for i, b in enumerate(blob) if b), n)
        return Foreign("paw", n, [("zero-filled head", first),
                                  ("16-bit words after it", (n - first) // 2)],
                       (), [("zero head", 0, first, True)] if first else (),
                       notes=[("UNMEASURED", "level data; the words after "
                               "the zero head look like 16-bit pixels "
                               "(bit 15 set); the layout is unmeasured")],
                       owner="Team17, Lemmings")
    raise ValueError("no Lemmings layout for %r" % ext)


@register
class LemmingsCodec(_ForeignCodec):
    name = "lemmings"
    title = "Lemmings PSP data"
    platform = "psp"
    claim = "foreign.images"

    def match(self, path=None, blob=None):
        p = _norm(path).lower()
        # `.sbr` sound is `codecs.xomsound`'s (raw SPU ADPCM, decoded there).
        if "/lemmings/" in p and p.endswith((".ste", ".paw")):
            return Match(self, DECLARED, "a Lemmings data file by folder and "
                                         "extension")
        return None

    def parse(self, blob, ctx=None):
        src = _norm(getattr(ctx, "source", "")).lower()
        ext = src[src.rfind("."):] if "." in src else ""
        return parse_lemmings(blob, ext)


# ---------------------------------------------------- Virtua Tennis ----
def parse_vtwt_text(blob):
    blob = bytes(blob)
    if blob[:4] != b"txet" or len(blob) < 12:
        raise ValueError("not a VTWT text table: it begins %s"
                         % blob[:4].hex(" "))
    size, first = struct.unpack_from("<II", blob, 4)
    if size != len(blob) or first < 12 or (first - 8) % 4:
        raise ValueError("size word %d / first offset %d do not describe "
                         "the %d-byte file" % (size, first, len(blob)))
    count = (first - 8) // 4
    offs = struct.unpack_from("<%dI" % count, blob, 8)
    strings = []
    for i, a in enumerate(offs):
        if not a:
            strings.append(None)
            continue
        if not first <= a < len(blob):
            raise ValueError("string %d's offset %d is outside the string "
                             "area" % (i, a))
        end = a
        while end + 1 < len(blob) and blob[end:end + 2] != b"\0\0":
            end += 2
        strings.append(blob[a:end].decode("utf-16-le", "replace"))
    return Foreign("vtwt-text", len(blob), [("strings", count),
                                            ("encoding", "UTF-16LE")], (),
                   [("head", 0, first, True), ("strings", first,
                                               len(blob) - first, True)],
                   text="\n".join("%3d  %s" % (i, s)
                                  for i, s in enumerate(strings)
                                  if s is not None),
                   owner="Sumo Digital / SEGA, Virtua Tennis World Tour")


@register
class VtwtTextCodec(_ForeignCodec):
    name = "vtwt-text"
    title = "Virtua Tennis text table"
    magic = b"txet"
    weak_ext = (".bin",)
    platform = "psp"
    claim = "foreign.images"

    def parse(self, blob, ctx=None):
        return parse_vtwt_text(blob)


VTWT_ROLES = (("SPRITE_", "sprite data"), ("SE_", "sound effects"),
              ("SND_", "sound"), ("VOICE", "voice"), ("PSP_PLAYER", "player"),
              ("PSP_RACKET", "racket"), ("PSP_SCOREBOARD", "scoreboard"),
              ("FACE", "face"), ("EMOT", "emotion"), ("_SAVE", "save data"),
              ("ICONS", "icons"), ("LETTER", "letter"))


def parse_vtwt(blob, name):
    blob = bytes(blob)
    up = name.upper()
    role = next((r for k, r in VTWT_ROLES if k in up), "data")
    words = struct.unpack_from("<%dI" % min(4, len(blob) // 4), blob, 0)
    return Foreign("vtwt", len(blob),
                   [("role (by file name)", role)] +
                   [("word %d (unmeasured)" % i, "0x%08X" % w)
                    for i, w in enumerate(words)], (),
                   notes=[("UNDECODED", "a Virtua Tennis data file; its "
                           "layout is not decoded")],
                   owner="Sumo Digital / SEGA, Virtua Tennis World Tour")


@register
class VtwtCodec(_ForeignCodec):
    name = "vtwt"
    title = "Virtua Tennis World Tour data"
    platform = "psp"

    def match(self, path=None, blob=None):
        p = _norm(path).upper()
        if "/VTWT/" in p and not p.endswith((".AFS", ".PRX", ".PNG", ".DIR",
                                                    ".TXT", ".INI")):
            return Match(self, DECLARED, "a file in the Virtua Tennis demo "
                                         "folder")
        return None

    def parse(self, blob, ctx=None):
        return parse_vtwt(blob, _base(getattr(ctx, "source", "")))


# -------------------------------------------------------- RD2 / JBF ----
@register
class Rd2Codec(_ForeignCodec):
    name = "rd2-enc"
    title = "TOCA Race Driver 2 encrypted file"
    platform = "psp"

    def match(self, path=None, blob=None):
        p = _norm(path).upper()
        if "/RD2DEMO/" in p and p.endswith((".ZIG", ".DAT")):
            return Match(self, DECLARED, "an encrypted file in the Race "
                                         "Driver 2 demo folder")
        return None

    def parse(self, blob, ctx=None):
        blob = bytes(blob)
        if not blob:
            raise ValueError("empty file")
        ent = entropy(blob[:65536])
        floor = min(7.5, math.log(len(blob), 2) - 1.3)
        if ent < floor:
            raise ValueError("%.2f bits per byte: too regular to be the "
                             "encrypted files this codec names" % ent)
        return Foreign("rd2", len(blob),
                       [("entropy", "%.2f bits per byte" % ent),
                        ("lead bytes", blob[:8].hex(" "))], (),
                       notes=[("ENCRYPTED", "no plaintext header; encrypted "
                               "and not decrypted (no key is held)")],
                       owner="Codemasters, TOCA Race Driver 2")


def parse_rd2_font(blob):
    """TOCA Race Driver 2 debug font descriptor (`.PCF`; not Criterion's).

    u32 3, u32 glyph count, u32 cell height, u32 cell width, u32 2, u32 0,
    then 256 u16 entries, one per character code: the glyph index, or
    0xFFFF for none. The rest (glyph metrics) is carried. The glyphs are in
    the sibling `FONT.DDS` / `GUIFONT.DDS`."""
    blob = bytes(blob)
    if len(blob) < 24 + 512:
        raise ValueError("shorter than the 24-byte head and character map")
    ver, count, h, w, two, zero = struct.unpack_from("<6I", blob, 0)
    if ver != 3 or not 0 < count <= 256 or not 0 < h <= 128 \
            or not 0 < w <= 128:
        raise ValueError("not a Race Driver 2 font descriptor: head words "
                         "%d, %d, %d, %d" % (ver, count, h, w))
    cmap = struct.unpack_from("<256H", blob, 24)
    used = [(c, g) for c, g in enumerate(cmap) if g != 0xFFFF]
    if any(g >= count for _c, g in used):
        raise ValueError("a character maps past the %d glyphs" % count)
    shown = "".join(chr(c) for c, _g in used if 32 <= c < 127)
    return Foreign("rd2-font", len(blob),
                   [("glyphs", count), ("cell", "%d x %d" % (w, h)),
                    ("characters mapped", len(used)),
                    ("printable characters", shown)], (),
                   [("head", 0, 24, True), ("character map", 24, 512, True)],
                   notes=[("METRICS", "the bytes after the character map "
                           "are carried")],
                   owner="Codemasters, TOCA Race Driver 2 (debug font)")


@register
class Rd2FontCodec(_ForeignCodec):
    name = "rd2-font"
    title = "Race Driver 2 debug font descriptor (.PCF; not a vehicle)"
    platform = "psp"
    claim = "foreign.images"

    def match(self, path=None, blob=None):
        p = _norm(path).upper()
        if "/RD2DEMO/" not in p or not p.endswith(".PCF") or blob is None:
            return None
        try:
            parse_rd2_font(bytes(blob[:1024]))
        except (ValueError, struct.error):
            return None
        return Match(self, MAGIC_CONF, "head 3, glyph count, cell size and "
                                       "a character map in range")

    def parse(self, blob, ctx=None):
        return parse_rd2_font(blob)


JBF_HEAD, JBF_ENTRY = 1024, 48


def _jbf_picture(jpg):
    def rgba():
        return jpeg.decode_jpeg(jpeg.parse_jpeg(jpg))
    return rgba


def parse_jbf(blob):
    """Paint Shop Pro 7's cache of the pictures of one folder.

    The name "JASC BROWS FILE" and a zero, u16 major and u16 minor version
    with the high byte first, u32 count, then the folder's path; the head is
    1,024 bytes, and what follows the path in it is what the memory held, the
    words "humbnail: None" among it. Per picture: u32 length and the file's
    name; its time as a FILETIME; u32 kind (28 is PNG), width, height, bits a
    pixel, bytes unpacked, bytes on disk, 2, 1, 0xFFFFFFFF, and the length of
    the JPEG that follows [observed: the entries tile the file, and width x
    height x bits is the unpacked size of both].

    A cache of version 1 packs its pictures another way, and none is held:
    its head alone is read."""
    blob = bytes(blob)
    if not blob.startswith(b"JASC BROWS FILE\0") or len(blob) < 24:
        raise ValueError("not a Paint Shop Pro browser cache: it begins %r"
                         % blob[:16])
    major, minor = struct.unpack_from(">2H", blob, 15)
    count, = struct.unpack_from("<I", blob, 19)
    folder = blob[23:JBF_HEAD].split(b"\0", 1)[0].decode("latin-1")
    regions, pictures, notes, listed = [("head", 0, 23 + len(folder), True)], [], [], []
    at = JBF_HEAD
    for k in range(count if major == 2 else 0):
        size, = struct.unpack_from("<I", blob, at) if at + 4 <= len(blob) else (0,)
        words = at + 4 + size
        if not 0 < size <= 260 or words + JBF_ENTRY > len(blob):
            notes.append(("TRUNCATED", "the cache says %d pictures and ends "
                          "in number %d" % (count, k + 1)))
            break
        name = blob[at + 4:words].decode("latin-1")
        wide, high, bits = struct.unpack_from("<3I", blob, words + 12)
        length, = struct.unpack_from("<I", blob, words + 44)
        jpg = blob[words + JBF_ENTRY:words + JBF_ENTRY + length]
        try:
            head = jpeg.parse_jpeg(jpg) if len(jpg) == length else None
        except ValueError:
            head = None
        if head is None:
            notes.append(("PICTURE", "the small picture of %s is damaged" % name))
        else:
            pictures.append((name, head.width, head.height, _jbf_picture(jpg)))
        listed.append((name, "%d x %d, %d bits a pixel" % (wide, high, bits)))
        regions += [(name, at, words + JBF_ENTRY - at, True),
                    ("small picture of %s" % name, words + JBF_ENTRY, len(jpg),
                     head is not None)]
        at = words + JBF_ENTRY + length
    if major != 2:
        notes.append(("VERSION", "version %d packs its pictures another way, "
                      "which is not read" % major))
    return Foreign("jbf", len(blob),
                   [("version", "%d.%d" % (major, minor)),
                    ("folder", folder), ("pictures", count)] + listed, (),
                   regions, notes, pictures,
                   text="\n".join([folder] + [n for n, _said in listed]),
                   owner="Jasc Paint Shop Pro (a tool's cache)")


@register
class JbfCodec(_ForeignCodec):
    name = "jbf"
    title = "Paint Shop Pro browser cache"
    ext = (".jbf",)
    magic = b"JASC BROWS FILE\0"
    platform = "any"

    def parse(self, blob, ctx=None):
        return parse_jbf(blob)
