"""
srcsdk.codecs.consolesys — console system files that sit beside the games:
GameCube `boot.bin`, `bi2.bin`, `fst.bin` and `apploader.img`, the Xbox
`.xbx` save image, Xbox 360 packages (`PIRS`/`LIVE`/`CON `), Windows/Xbox 360
PE images, MSF 7.00 program databases, and zero-filled placeholders.

None of these is Criterion's. Each layout is a published one (Nintendo's
GameCube disc header as documented by YAGCD and Dolphin, Microsoft's PE/COFF
and MSF, the Free60 STFS header, the Xbox `XPR0` resource header) and each is
held to a check on the corpus files that a wrong reading would fail. Where the
SDK already has a reader (`bin.pe`, `bin.msf`, `bin.stfs`) this module is only
the codec around it.

=================  ======  ===================================================
file               corpus  check (observed, `test_consolesys`)
=================  ======  ===================================================
GC `boot.bin`      5       1,088 bytes, magic C2339F3D at +0x1C; the DOL and
                           FST offsets it states lie on the disc
GC `bi2.bin`       5       8,192 bytes; read as the documented fields
GC `fst.bin`       5       root entry is a directory whose count covers the
                           table; every name offset lands in the string table
GC `apploader.img` 5       `0x20 + size + trailer == file size`; date text
Xbox `.xbx`        10      moved to `codecs.xbx` (2026-10-23), which reads,
                           rebuilds and edits it; re-exported here
X360 `PIRS`,       58      `bin.stfs` reads the header and lists the files;
`LIVE`                     every block of every file has the SHA-1 the
                           package states for it
PE `.pe`           1       `bin.pe` reads it; sections inside the file
MSF `.pdb`         1       `bin.msf`: page size x page count == file size
zero-filled        5       every byte is 0 (PSP `BOOT.BIN` / `EBOOT.BIN`
                           placeholders); shown as such
`INTRO2*.M2V`,     78      not video: 57 directory packs (Burnout 3,
`INTRO3.M2V`               Legends; record 0 a PS2 ELF at +2048) and 21
                           opaque files (Revenge; no MPEG start code in the
                           whole file, 8.0 bits/byte), formerly refused by
                           `m2v`
binary link maps   4       Burnout 3's three `.MAP` (little-endian) and
                           Revenge X360 `B4Extern.pmf` (the same dialect,
                           big-endian): `8 + count x 264 == file size`
=================  ======  ===================================================

The GameCube `fst.bin` file offsets address the **disc**, not this file, so
its files are listed as members with `opens=False` -- addressable, not
openable from here. The PE's sections and the PDB's streams open.

Read-only; stdlib only.
"""
import math
import re
import struct

from .base import Codec, DECLARED, MAGIC, Match, register
from ..bin import msf as msf_mod
from ..bin import pe as pe_mod
from ..bin import stfs as stfs_mod
from ..core import locator as locator_mod
from ..core import outline, preview, provenance
from ..core import spans as spans_mod
from ..core.outline import OutlineNode
from ..validate.framework import Checker

GC_MAGIC = b"\xc2\x33\x9f\x3d"

CLAIMS = (
    provenance.Claim(
        "gc.disc", "GameCube disc header, bi2, FST and apploader per the "
        "published layout.", provenance.OBS, ("Burnout 1-2 GameCube",),
        "boot.bin magic at +0x1C on 5 of 5; FST string offsets land inside "
        "the table on 5 of 5; apploader sizes sum to the file on 5 of 5.",
        "python -m unittest srcsdk.tests.test_consolesys",
        witnesses=(provenance.COMMUNITY, provenance.REVERSED)),
    # `xbox.xpr` moved with the codec to `codecs.xbx` (2026-10-23).
)


def _base(path):
    return (path or "").replace("\\", "/").rsplit("/", 1)[-1].lower()


def _leaf(label, off, size, grade=provenance.OBS, claim="", detail="",
          fields=None):
    return OutlineNode(label, kind=outline.LEAF, offset=off, size=size,
                       grade=grade, claim=claim, detail=detail, fields=fields)


class Record(object):
    """A small fixed-layout file: named fields with their offsets."""

    def __init__(self, kind, fields, length, regions=(), extra=None):
        self.kind = kind
        self.fields = fields            # [(label, value, offset, size)]
        self.length = length
        self.regions = list(regions)
        self.extra = extra

    def value(self, label):
        for f in self.fields:
            if f[0] == label:
                return f[1]
        return None


class _RecordCodec(Codec):
    claims = CLAIMS
    claim = ""

    def validate(self, obj, ctx=None):
        c = Checker(self.name)
        for code, ok, msg in getattr(obj, "checks", ()):
            c.error(ok, code, msg, self.claim)
        return c.done()

    def spans(self, obj, blob, ctx=None):
        led = spans_mod.SpanLedger(len(blob), self.name)
        for label, value, off, size in obj.fields:
            if size:
                led.own(off, size, "%s/%s" % (self.name, label),
                        grade=provenance.OBS, claim=self.claim)
        for label, off, size in obj.regions:
            if size:
                led.carry(off, size, "%s/%s" % (self.name, label),
                          reason=spans_mod.NOT_MODELLED)
        return led.seal()

    def outline(self, obj, ctx=None):
        root = OutlineNode(self.title, kind=outline.CONTAINER, offset=0,
                           size=obj.length, grade=provenance.OBS,
                           claim=self.claim,
                           fields=[(f[0], f[1]) for f in obj.fields], obj=obj)
        for label, value, off, size in obj.fields:
            if size:
                root.add(_leaf(label, off, size, claim=self.claim,
                               detail=str(value)))
        for label, off, size in obj.regions:
            root.add(_leaf(label, off, size, provenance.INF,
                           detail="carried"))
        return root


# --------------------------------------------------------- GameCube ----
def parse_gc_boot(blob):
    blob = bytes(blob)
    if len(blob) != 0x440 or blob[0x1C:0x20] != GC_MAGIC:
        raise ValueError("not a GameCube boot.bin: it is 1,088 bytes with "
                         "C2 33 9F 3D at +0x1C (this is %d bytes, %s there)"
                         % (len(blob), blob[0x1C:0x20].hex(" ")))
    u = lambda o: struct.unpack_from(">I", blob, o)[0]      # noqa: E731
    f = [("game code", blob[0:4].decode("latin-1"), 0, 4),
         ("maker code", blob[4:6].decode("latin-1"), 4, 2),
         ("disc number", blob[6], 6, 1), ("version", blob[7], 7, 1),
         ("audio streaming", blob[8], 8, 1),
         ("stream buffer size", blob[9], 9, 1),
         ("magic", "C2339F3D", 0x1C, 4),
         ("game name", blob[0x20:0x400].split(b"\0", 1)[0]
          .decode("latin-1"), 0x20, 0x3E0),
         ("debug monitor offset", "0x%X" % u(0x400), 0x400, 4),
         ("debug monitor address", "0x%08X" % u(0x404), 0x404, 4),
         ("DOL offset", "0x%X" % u(0x420), 0x420, 4),
         ("FST offset", "0x%X" % u(0x424), 0x424, 4),
         ("FST size", u(0x428), 0x428, 4),
         ("FST maximum size", u(0x42C), 0x42C, 4),
         ("user position", "0x%08X" % u(0x430), 0x430, 4),
         ("user length", u(0x434), 0x434, 4)]
    rec = Record("gc-boot", f, len(blob))
    rec.checks = [("FST_SIZE", u(0x428) <= u(0x42C),
                   "the FST size exceeds its stated maximum")]
    return rec


@register
class GcBootCodec(_RecordCodec):
    name = "gc-boot"
    title = "GameCube disc header (boot.bin)"
    magic = GC_MAGIC
    magic_offset = 0x1C
    platform = "gc"
    claim = "gc.disc"

    def match(self, path=None, blob=None):
        # The magic is a whole GameCube disc's too; only the 1,088-byte
        # header file is this codec's, never a disc image's first window.
        if blob is not None and len(blob) == 0x440 and self.match_magic(blob):
            return Match(self, MAGIC, "C2 33 9F 3D at +0x1C, 1,088 bytes")
        return None

    def parse(self, blob, ctx=None):
        return parse_gc_boot(blob)


def parse_gc_bi2(blob):
    blob = bytes(blob)
    if len(blob) != 0x2000:
        raise ValueError("a GameCube bi2.bin is 8,192 bytes; this is %d"
                         % len(blob))
    u = lambda o: struct.unpack_from(">I", blob, o)[0]      # noqa: E731
    f = [("debug monitor size", u(0), 0, 4),
         ("simulated memory size", "0x%X" % u(4), 4, 4),
         ("argument offset", "0x%X" % u(8), 8, 4),
         ("debug flag", u(0x0C), 0x0C, 4),
         ("track location", "0x%X" % u(0x10), 0x10, 4),
         ("track size", u(0x14), 0x14, 4),
         ("country code", u(0x18), 0x18, 4),
         ("word at 0x1C (not known)", u(0x1C), 0x1C, 4),
         ("word at 0x20 (not known)", u(0x20), 0x20, 4),
         ("word at 0x24 (not known)", u(0x24), 0x24, 4),
         ("word at 0x28 (not known)", "0x%X" % u(0x28), 0x28, 4)]
    rec = Record("gc-bi2", f, len(blob), [("rest", 0x2C, 0x2000 - 0x2C)])
    rec.checks = [("MEMORY", u(4) in (0x01800000, 0x03000000),
                   "simulated memory 0x%X is neither 24 nor 48 MB" % u(4))]
    return rec


@register
class GcBi2Codec(_RecordCodec):
    name = "gc-bi2"
    title = "GameCube disc header information (bi2.bin)"
    platform = "gc"
    claim = "gc.disc"

    def match(self, path=None, blob=None):
        if _base(path) == "bi2.bin" and (blob is None or len(blob) == 0x2000):
            return Match(self, DECLARED, "file name bi2.bin, 8,192 bytes")
        return None

    def parse(self, blob, ctx=None):
        return parse_gc_bi2(blob)


class FstEntry(object):
    __slots__ = ("index", "is_dir", "name", "path", "offset", "size",
                 "parent", "next")

    def __init__(self, index, is_dir, name, offset, size):
        self.index = index
        self.is_dir = is_dir
        self.name = name
        self.path = ""
        self.offset = offset            # disc offset (file) or parent (dir)
        self.size = size                # file size or next index (dir)


class Fst(object):
    def __init__(self, entries, strings_offset, length):
        self.entries = entries
        self.strings_offset = strings_offset
        self.length = length

    def files(self):
        return [e for e in self.entries[1:] if not e.is_dir]


def parse_gc_fst(blob):
    blob = bytes(blob)
    n = len(blob)
    if n < 12 or blob[0] != 1:
        raise ValueError("not a GameCube FST: the root entry is not a "
                         "directory")
    count = struct.unpack_from(">I", blob, 8)[0]
    strings = 12 * count
    if count < 1 or strings > n:
        raise ValueError("the root entry counts %d entries; %d of 12 bytes do "
                         "not fit a %d-byte table" % (count, count, n))
    entries = []
    for i in range(count):
        word, off, size = struct.unpack_from(">III", blob, 12 * i)
        is_dir, name_off = word >> 24, word & 0xFFFFFF
        if is_dir not in (0, 1):
            raise ValueError("entry %d has type %d, neither file nor "
                             "directory" % (i, is_dir))
        name = ""
        if i:
            at = strings + name_off
            end = blob.find(b"\0", at)
            if at >= n or end < 0:
                raise ValueError("entry %d's name offset %d leaves the table"
                                 % (i, name_off))
            name = blob[at:end].decode("latin-1")
        entries.append(FstEntry(i, bool(is_dir), name, off, size))
    # Paths: a directory spans entries up to its `next` index.
    stack = [(0, count, "")]
    for e in entries[1:]:
        while stack and e.index >= stack[-1][1]:
            stack.pop()
        prefix = stack[-1][2] if stack else ""
        e.path = prefix + e.name
        if e.is_dir:
            if not e.index < e.size <= count:
                raise ValueError("directory %r (entry %d) ends at entry %d, "
                                 "outside 1..%d" % (e.name, e.index, e.size,
                                                    count))
            stack.append((e.index, e.size, e.path + "/"))
    return Fst(entries, strings, n)


@register
class GcFstCodec(Codec):
    name = "gc-fst"
    title = "GameCube file system table (fst.bin)"
    platform = "gc"
    member_tree = True
    claims = CLAIMS

    def match(self, path=None, blob=None):
        if _base(path) != "fst.bin":
            return None
        if blob is not None and (len(blob) < 12 or blob[0] != 1):
            return None
        return Match(self, DECLARED, "file name fst.bin, root directory "
                                     "entry")

    def parse(self, blob, ctx=None):
        return parse_gc_fst(blob)

    def validate(self, obj, ctx=None):
        c = Checker(self.name)
        c.count("files", len(obj.files()))
        c.count("directories", sum(1 for e in obj.entries if e.is_dir) - 1)
        c.note("DISC_OFFSETS", "file offsets address the disc, not this "
               "table; the files are listed, not opened from here", "gc.disc")
        return c.done()

    def spans(self, obj, blob, ctx=None):
        led = spans_mod.SpanLedger(len(blob), self.name)
        led.own(0, obj.strings_offset, "fst/entries", grade=provenance.OBS,
                claim="gc.disc")
        if obj.length > obj.strings_offset:
            led.own(obj.strings_offset, obj.length - obj.strings_offset,
                    "fst/strings", grade=provenance.OBS, claim="gc.disc")
        return led.seal()

    def outline(self, obj, ctx=None):
        root = OutlineNode(
            "GameCube file system table", kind=outline.CONTAINER, offset=0,
            size=obj.length, grade=provenance.OBS, claim="gc.disc",
            detail="%d files" % len(obj.files()),
            fields=[("entries", len(obj.entries)),
                    ("files", len(obj.files()))], obj=obj)
        for e in obj.entries[1:]:
            root.add(_leaf(e.path + ("/" if e.is_dir else ""), 12 * e.index,
                           12, claim="gc.disc",
                           detail=("directory" if e.is_dir else
                                   "%d bytes at disc offset 0x%X"
                                   % (e.size, e.offset))))
        return root

    def members(self, obj, ctx=None):
        return [locator_mod.Member(e.path, label=e.name, kind=outline.FILE,
                                   path=e.path, opens=False, size=e.size,
                                   obj=e) for e in obj.files()]


def parse_gc_apploader(blob):
    blob = bytes(blob)
    if len(blob) < 0x20 or not (blob[4:5] == b"/" and blob[7:8] == b"/"):
        raise ValueError("not a GameCube apploader: no 'YYYY/MM/DD' date at "
                         "+0")
    entry, size, trailer = struct.unpack_from(">III", blob, 0x10)
    f = [("date", blob[:10].decode("latin-1"), 0, 16),
         ("entry point", "0x%08X" % entry, 0x10, 4),
         ("size", size, 0x14, 4), ("trailer size", trailer, 0x18, 4),
         ("reserved", struct.unpack_from(">I", blob, 0x1C)[0], 0x1C, 4)]
    rec = Record("gc-apploader", f, len(blob),
                 [("code", 0x20, size), ("trailer", 0x20 + size, trailer)])
    if 0x20 + size + trailer != len(blob):
        raise ValueError("0x20 + size %d + trailer %d is %d; the file is %d "
                         "bytes" % (size, trailer, 0x20 + size + trailer,
                                    len(blob)))
    return rec


@register
class GcApploaderCodec(_RecordCodec):
    name = "gc-apploader"
    title = "GameCube apploader (apploader.img)"
    platform = "gc"
    claim = "gc.disc"

    def match(self, path=None, blob=None):
        if _base(path) == "apploader.img":
            return Match(self, DECLARED, "file name apploader.img")
        return None

    def parse(self, blob, ctx=None):
        return parse_gc_apploader(blob)


# ------------------------------------------------------------- XPR ----
# **Moved to `codecs.xbx` (2026-10-23)**, which reads the save image field by
# field, rebuilds it byte-exact and writes an edited PNG back. Re-exported so
# importing this module still registers `xpr` and the names below still
# resolve.
from .xbx import D3DFMT, XPR0, Xpr, XprCodec, parse_xpr  # noqa: F401,E402


# ------------------------------------------------------------ STFS ----
class XboxPackage(stfs_mod.Package):
    """The header of a package, with the files it holds."""

    files, damage, blob = (), "", b""

    def path(self, entry):
        """The file's name with its folders in front."""
        parts, seen = [entry.name], set()
        while 0 <= entry.parent < len(self.files) and entry.parent not in seen:
            seen.add(entry.parent)
            entry = self.files[entry.parent]
            parts.insert(0, entry.name)
        return "/".join(parts)


@register
class StfsCodec(Codec):
    name = "stfs"
    title = "Xbox 360 package (PIRS / LIVE / CON)"
    platform = "x360"
    needs_whole_file = True
    claims = CLAIMS

    def match(self, path=None, blob=None):
        if blob is not None and stfs_mod.sniff(blob) and len(blob) >= 0x971A:
            return Match(self, MAGIC, "magic %r at +0" % bytes(blob[:4]))
        return None

    def parse(self, blob, ctx=None):
        blob = bytes(blob)
        out = XboxPackage(*stfs_mod.parse(blob))
        out.blob = blob
        try:
            out.files = tuple(stfs_mod.files(blob))
        except (ValueError, IndexError, struct.error) as exc:
            out.damage = str(exc)
        return out

    def validate(self, obj, ctx=None):
        c = Checker(self.name)
        c.count("bytes", obj.size)
        c.count("files", len(obj.files))
        c.warn(not obj.damage, "FILE_LIST",
               "the list of files in this package cannot be read: %s"
               % obj.damage)
        return c.done()

    def spans(self, obj, blob, ctx=None):
        led = spans_mod.SpanLedger(len(blob), self.name)
        led.own(0, 0x971A, "stfs/header", grade=provenance.OBS)
        return led.seal()

    def outline(self, obj, ctx=None):
        v = lambda x: "%d.%d.%d.%d" % (x >> 28, (x >> 24) & 15,  # noqa: E731
                                       (x >> 8) & 0xFFFF, x & 0xFF)
        root = OutlineNode(
            "Xbox 360 package (%s)" % obj.magic.strip(),
            kind=outline.CONTAINER, offset=0, size=obj.size,
            grade=provenance.OBS,
            detail="%s, version %s" % (obj.content_type_name, v(obj.version)),
            fields=[("magic", obj.magic), ("content type",
                                           obj.content_type_name),
                    ("content size", obj.content_size),
                    ("version", v(obj.version)),
                    ("base version", v(obj.base_version)),
                    ("title id", "%08X" % obj.title_id),
                    ("media id", "%08X" % obj.media_id),
                    ("display name", obj.display_name),
                    ("title name", obj.title_name),
                    ("payload offset", "0x%X" % obj.payload_offset)],
            obj=obj)
        for entry in obj.files:
            root.add(OutlineNode(
                obj.path(entry), kind=outline.FILE, size=entry.size,
                grade=provenance.OBS,
                detail="a folder" if entry.folder else
                "%d bytes, from block %d" % (entry.size, entry.block)))
        return root

    def members(self, obj, ctx=None):
        return [locator_mod.Member(obj.path(entry), label=entry.name,
                                   kind=outline.FILE,
                                   opens=entry.size > 0, size=entry.size,
                                   obj=entry)
                for entry in obj.files if not entry.folder]

    def member_source(self, obj, source, member, ctx=None):
        if member is None or member.obj is None:
            return None
        try:
            data = stfs_mod.read_file(obj.blob, member.obj)
        except (ValueError, IndexError, struct.error):
            return None
        return locator_mod.BytesSource(data, derived_from=source)


# -------------------------------------------------------------- PE ----
@register
class PeCodec(Codec):
    name = "pe"
    title = "PE image (Windows / Xbox 360 pre-XEX)"
    ext = (".pe",)
    platform = "any"
    needs_whole_file = True
    claims = CLAIMS

    def sniff(self, blob):
        # Only by the `.pe` name: an `.exe` or `.dll` belongs to the
        # executable page, and claiming every MZ file here would move it.
        return False

    def parse(self, blob, ctx=None):
        return pe_mod.parse(bytes(blob))

    def validate(self, obj, ctx=None):
        c = Checker(self.name)
        n = len(obj.data)
        out = [s.name for s in obj.sections if s.raw_off + s.raw_size > n]
        c.error(not out, "SECTION_BOUNDS",
                "sections %s run past the file" % out)
        c.count("sections", len(obj.sections))
        c.note("CODE_NOT_READ", "the PE headers and sections are listed; the "
               "code is not disassembled here")
        return c.done()

    def spans(self, obj, blob, ctx=None):
        led = spans_mod.SpanLedger(len(blob), self.name)
        for s in obj.sections:
            if s.raw_size and s.raw_off + s.raw_size <= len(blob):
                led.carry(s.raw_off, s.raw_size, "pe/%s" % s.name,
                          reason=spans_mod.NOT_MODELLED,
                          detail="a section; a member")
        return led.seal(reason=spans_mod.NOT_MODELLED, owner="pe/(headers)")

    def outline(self, obj, ctx=None):
        root = OutlineNode(
            "PE image", kind=outline.CONTAINER, offset=0, size=len(obj.data),
            grade=provenance.OBS,
            detail="%s, %d sections" % (pe_mod.machine_name(obj.machine),
                                        len(obj.sections)),
            fields=[("machine", pe_mod.machine_name(obj.machine)),
                    ("timestamp", obj.timestamp),
                    ("image base", "0x%X" % obj.image_base),
                    ("entry", "0x%X" % obj.entry),
                    ("sections", len(obj.sections)),
                    ("imports", len(obj.imports))], obj=obj)
        for s in obj.sections:
            root.add(OutlineNode(
                s.name, kind=outline.FILE, offset=s.raw_off, size=s.raw_size,
                grade=provenance.OBS,
                detail="RVA 0x%X, %d bytes in memory" % (s.vaddr, s.vsize),
                fields=[("flags", "0x%08X" % s.flags)]))
        return root

    def members(self, obj, ctx=None):
        out = []
        seen = {}
        for i, s in enumerate(obj.sections):
            key = s.name if s.name not in seen else "#%d" % i
            seen[s.name] = True
            ok = s.raw_size and s.raw_off + s.raw_size <= len(obj.data)
            out.append(locator_mod.Member(
                key, label=s.name, kind=outline.FILE, opens=bool(ok),
                size=s.raw_size, extent=(s.raw_off, s.raw_size) if ok
                else None, obj=s))
        return out


# ------------------------------------------------------------- MSF ----
@register
class MsfCodec(Codec):
    name = "msf7"
    title = "Microsoft MSF 7.00 program database (PDB)"
    ext = (".pdb",)
    magic = msf_mod.MAGIC7
    platform = "any"
    needs_whole_file = True
    claims = CLAIMS

    def parse(self, blob, ctx=None):
        return msf_mod.parse(bytes(blob))

    def validate(self, obj, ctx=None):
        c = Checker(self.name)
        c.count("streams", len(obj.msf.streams))
        return c.done()

    def spans(self, obj, blob, ctx=None):
        led = spans_mod.SpanLedger(len(blob), self.name)
        led.own(0, 56, "msf/superblock", grade=provenance.OBS)
        return led.seal(reason=spans_mod.NOT_MODELLED,
                        owner="msf/(pages; streams are members)")

    def _names(self, obj):
        try:
            named = obj.named_streams()
        except Exception:                                    # noqa: BLE001
            named = {}
        return {v: k for k, v in named.items()}

    def outline(self, obj, ctx=None):
        m = obj.msf
        names = self._names(obj)
        fixed = {0: "old directory", 1: "PDB info", 2: "TPI (types)",
                 3: "DBI (modules)", 4: "IPI"}
        root = OutlineNode(
            "MSF 7.00 program database", kind=outline.CONTAINER, offset=0,
            size=len(m.data), grade=provenance.OBS,
            detail="%d streams, %d-byte pages" % (len(m.streams),
                                                  m.page_size),
            fields=[("page size", m.page_size), ("pages", m.num_pages),
                    ("streams", len(m.streams)), ("GUID", obj.guid),
                    ("age", obj.age)], obj=obj)
        for i, (size, pages) in enumerate(m.streams[:400]):
            root.add(_leaf("stream %d" % i, None, size,
                           detail=names.get(i, fixed.get(i, "")) or
                           "%d pages" % len(pages)))
        return root

    def members(self, obj, ctx=None):
        names = self._names(obj)
        return [locator_mod.Member("stream/%d" % i,
                                   label=names.get(i, "stream %d" % i),
                                   kind=outline.FILE, opens=size > 0,
                                   size=size, obj=i)
                for i, (size, pages) in enumerate(obj.msf.streams)]

    def member_source(self, obj, source, member, ctx=None):
        if member is None or not member.key.startswith("stream/"):
            return None
        idx = int(member.key.split("/", 1)[1])
        data = obj.msf.stream(idx)
        return locator_mod.BytesSource(data, derived_from=source) if data \
            else None


# ----------------------------------------------------- INTRO2 packs ----
#: The `INTRO2*.M2V` / `INTRO3.M2V` files are not MPEG-2 (`codecs.m2v`
#: refused all 78). Burnout 3 and Legends (57): a 2,048-byte directory of
#: {u64 id, u32 size, u32 offset from +2048} records, packed contiguously;
#: record 0 (1,703,936 bytes where present) is a PS2 ELF. Revenge (21): no
#: MPEG start code anywhere in the file and 8.0 bits per byte -- encrypted or
#: compressed, not decrypted.
DNAS_PROGRAM = 1703936
INTRO2_NAME = re.compile(r"^intro[23][a-z]{0,2}\.m2v$", re.I)


class Intro2(object):
    def __init__(self, kind, records, length, entropy=0.0):
        self.kind = kind                # "pack" | "opaque"
        self.records = records          # [(index, id, size, offset)]
        self.length = length
        self.entropy = entropy

    def about(self):
        """What a person who expected a movie needs to be told."""
        if self.kind == "opaque":
            return ("Not a movie, whatever its name says. The file is "
                    "encrypted and the key is not on the disc.")
        if any(size == DNAS_PROGRAM for _i, _id, size, _off in self.records):
            return ("Not a movie, whatever its name says. It holds %d parts "
                    "of Sony's online sign-in (DNAS), the largest a PlayStation "
                    "2 program." % len(self.records))
        return ("Not a movie, whatever its name says. It holds %d parts, and "
                "what they are for is not known." % len(self.records))


def _intro2_records(blob, whole=True):
    """The pack directory, or a sentence why these bytes are not one. Not
    `whole`, the records may run past the window `blob` is."""
    if len(blob) < 2048 + 16:
        return None, "shorter than the 2,048-byte directory"
    count, zero = struct.unpack_from("<II", blob, 0)
    if not 1 <= count <= 64 or zero or 8 + 16 * count > 2048:
        return None, "a record count of %d does not fit the directory" % count
    recs = []
    expect = 0
    for i in range(count):
        ident, size, off = struct.unpack_from("<QII", blob, 8 + 16 * i)
        if off != expect or not size:
            return None, ("record %d is at %d; the packing puts it at %d"
                          % (i, off, expect))
        recs.append((i, ident, size, off))
        expect = off + size
    if whole and 2048 + expect > len(blob):
        return None, ("the records end at %d, past the %d-byte file"
                      % (2048 + expect, len(blob)))
    if blob[8 + 16 * count:2048].strip(b"\0"):
        return None, "the directory's tail is not zero"
    return recs, ""


def _no_start_code(blob):
    return blob.find(b"\x00\x00\x01") < 0


@register
class Intro2Codec(Codec):
    name = "intro2"
    title = "INTRO2 pack (named .m2v; not MPEG video)"
    platform = "ps2"
    needs_whole_file = True
    claims = CLAIMS

    def match(self, path=None, blob=None):
        if blob is None or not INTRO2_NAME.match(_base(path)):
            return None
        recs, _why = _intro2_records(bytes(blob[:65536]), whole=False)
        if recs is not None or (len(blob) >= 4096 and _no_start_code(
                bytes(blob[:65536])) and _entropy(blob[:65536]) > 7.9):
            return Match(self, MAGIC, "an INTRO pack directory, or no MPEG "
                                      "start code at all")
        return None

    def parse(self, blob, ctx=None):
        blob = bytes(blob)
        recs, why = _intro2_records(blob)
        if recs is not None:
            return Intro2("pack", recs, len(blob))
        if _no_start_code(blob):
            ent = _entropy(blob[:65536])
            if ent > 7.9:
                return Intro2("opaque", [], len(blob), ent)
        raise ValueError("not an INTRO pack (%s) and not opaque data" % why)

    def validate(self, obj, ctx=None):
        c = Checker(self.name)
        if obj.kind == "opaque":
            c.note("ENCRYPTED", "no MPEG start code in %d bytes and %.2f bits "
                   "per byte: encrypted or compressed; not decrypted"
                   % (obj.length, obj.entropy))
        c.count("records", len(obj.records))
        return c.done()

    def spans(self, obj, blob, ctx=None):
        led = spans_mod.SpanLedger(len(blob), self.name)
        if obj.kind == "pack":
            led.own(0, 8 + 16 * len(obj.records), "intro2/directory",
                    grade=provenance.OBS)
            for i, ident, size, off in obj.records:
                led.carry(2048 + off, size, "intro2/record/%d" % i,
                          reason=spans_mod.NOT_MODELLED)
        else:
            led.carry(0, len(blob), "intro2/opaque",
                      reason=spans_mod.PLATFORM_UNRECOVERED,
                      detail="encrypted or compressed")
        return led.seal(reason=spans_mod.PADDING)

    def outline(self, obj, ctx=None):
        root = OutlineNode(
            "INTRO pack" if obj.kind == "pack" else "INTRO data (opaque)",
            kind=outline.CONTAINER, offset=0, size=obj.length,
            grade=provenance.OBS,
            detail=("%d records" % len(obj.records) if obj.kind == "pack"
                    else "encrypted or compressed; not MPEG; not decrypted"),
            fields=[("what this is", obj.about()), ("kind", obj.kind),
                    ("records", len(obj.records))],
            obj=obj)
        for i, ident, size, off in obj.records:
            root.add(OutlineNode(
                "record %d" % i, kind=outline.FILE, offset=2048 + off,
                size=size, grade=provenance.OBS,
                detail="id %016X" % ident, fields=[("index", i)]))
        return root

    def members(self, obj, ctx=None):
        return [locator_mod.Member("%d" % i, label="record %d" % i,
                                   kind=outline.FILE, opens=True, size=size,
                                   extent=(2048 + off, size))
                for i, ident, size, off in obj.records]


def _entropy(blob):
    if not blob:
        return 0.0
    counts = [0] * 256
    for b in bytes(blob):
        counts[b] += 1
    n = float(len(blob))
    return -sum(c / n * math.log(c / n, 2) for c in counts if c)


# --------------------------------------------------- binary link maps ----
#: The binary link-map dialect `bin.linkmap` documents for Burnout 3's three
#: `.MAP` files (u32 version 1, u32 count, count x 264-byte {u32 address,
#: u32 size, char name[256]} records, 0xCD-filled), here in **both byte
#: orders**: Revenge's Xbox 360 `B4Extern.pmf` is the same dialect written
#: big-endian (`8 + 25,524 x 264 == 6,738,344`, the file size exactly). That
#: file was refused by `psmf` (its extension) and offered to `gen2streamed`;
#: the three Burnout 3 maps were *validated* by `gen2streamed` until its
#: sniff was tightened (2026-10-23) and then fell to nobody.
BINMAP_STRIDE = 264


def _binmap_head(blob):
    """`(endian, count)` when the head is the dialect's, else None."""
    if len(blob) < 8 + BINMAP_STRIDE:
        return None
    for e in ("<", ">"):
        version, count = struct.unpack_from(e + "II", blob, 0)
        if version == 1 and count:
            return e, count
    return None


def _printable_name(blob, off):
    field = blob[off + 8:off + BINMAP_STRIDE]
    name = field.split(b"\0", 1)[0]
    return bool(name) and re.match(rb"^[\t -~]+$", name) is not None


class BinaryMap(object):
    def __init__(self, endian, records, length):
        self.endian = endian
        self.records = records          # [(offset, address, size, name)]
        self.length = length

    @property
    def sections(self):
        return [r for r in self.records if r[3].startswith(".")]


def parse_binary_map(blob):
    blob = bytes(blob)
    head = _binmap_head(blob)
    if head is None:
        raise ValueError("not a binary link map: expected version 1 and a "
                         "record count in either byte order")
    e, count = head
    if 8 + count * BINMAP_STRIDE != len(blob):
        raise ValueError("%d records of %d bytes give %d bytes; the file is "
                         "%d" % (count, BINMAP_STRIDE, 8 + count *
                                 BINMAP_STRIDE, len(blob)))
    recs = []
    for i in range(count):
        off = 8 + i * BINMAP_STRIDE
        address, size = struct.unpack_from(e + "II", blob, off)
        field = blob[off + 8:off + BINMAP_STRIDE]
        end = field.find(b"\0")
        recs.append((off, address, size,
                     field[:end if end >= 0 else len(field)]
                     .decode("latin-1")))
    return BinaryMap(e, recs, len(blob))


@register
class BinaryMapCodec(Codec):
    name = "binmap"
    title = "Binary link map (264-byte records)"
    platform = "any"
    needs_whole_file = True
    claims = CLAIMS

    def match(self, path=None, blob=None):
        base = _base(path)
        if blob is None or not base.endswith((".map", ".pmf")):
            return None
        blob = bytes(blob[:65536 + 8]) if len(blob) > 65544 else bytes(blob)
        head = _binmap_head(blob)
        if head is None:
            return None
        e, count = head
        exact = 8 + count * BINMAP_STRIDE == len(blob)
        window = len(blob) >= 65536 and 8 + count * BINMAP_STRIDE > len(blob)
        if (exact or window) and _printable_name(blob, 8) \
                and _printable_name(blob, 8 + BINMAP_STRIDE):
            return Match(self, MAGIC, "version 1, %s record count, named "
                                      "264-byte records"
                         % ("little-endian" if e == "<" else "big-endian"))
        return None

    def parse(self, blob, ctx=None):
        return parse_binary_map(blob)

    def validate(self, obj, ctx=None):
        c = Checker(self.name)
        c.count("records", len(obj.records))
        c.count("sections", len(obj.sections))
        return c.done()

    def spans(self, obj, blob, ctx=None):
        led = spans_mod.SpanLedger(len(blob), self.name)
        led.own(0, len(blob), "binmap/records", grade=provenance.OBS)
        return led.seal()

    def outline(self, obj, ctx=None):
        root = OutlineNode(
            "binary link map", kind=outline.CONTAINER, offset=0,
            size=obj.length, grade=provenance.OBS,
            detail="%d records, %s" % (len(obj.records), "little-endian"
                                       if obj.endian == "<" else
                                       "big-endian"),
            fields=[("records", len(obj.records)),
                    ("sections", len(obj.sections)),
                    ("byte order", "little" if obj.endian == "<" else "big")],
            obj=obj)
        for off, address, size, name in obj.records[:500]:
            root.add(_leaf(name, off, BINMAP_STRIDE,
                           detail="0x%08X, %d bytes" % (address, size)))
        return root

    def previews(self, obj, ctx=None):
        from . import plaintext
        lines = ["%08X %8d  %s" % (a, s, n) for _o, a, s, n in obj.records]
        return {getattr(preview, "TEXT", "text"): [plaintext.TextTrack(
            "records", text="\n".join(lines), encoding="latin-1",
            lines=len(lines), obj=obj)]}


# --------------------------------------------------------- zero fill ----
class ZeroFill(object):
    def __init__(self, length):
        self.length = length


@register
class ZeroFillCodec(Codec):
    name = "zerofill"
    title = "Zero-filled placeholder"
    platform = "any"
    claims = CLAIMS

    def match(self, path=None, blob=None):
        # Named system placeholders only: a zero window elsewhere is a
        # truncated read as often as it is a placeholder.
        if blob is None or len(blob) < 16 or blob.count(0) != len(blob):
            return None
        if _base(path) in ("boot.bin", "eboot.bin"):
            return Match(self, DECLARED, "a PSP boot file whose bytes are all "
                                         "zero")
        return None

    def parse(self, blob, ctx=None):
        blob = bytes(blob)
        if not blob or blob.count(0) != len(blob):
            raise ValueError("not zero-filled: the first non-zero byte is at "
                             "%d" % next(i for i, b in enumerate(blob) if b))
        return ZeroFill(len(blob))

    def validate(self, obj, ctx=None):
        c = Checker(self.name)
        c.note("PLACEHOLDER", "every one of the %d bytes is zero" % obj.length)
        return c.done()

    def spans(self, obj, blob, ctx=None):
        led = spans_mod.SpanLedger(len(blob), self.name)
        led.own(0, len(blob), "zero", grade=provenance.OBS)
        return led.seal()

    def outline(self, obj, ctx=None):
        return OutlineNode("zero-filled placeholder", kind=outline.LEAF,
                           offset=0, size=obj.length, grade=provenance.OBS,
                           detail="%d zero bytes" % obj.length)
