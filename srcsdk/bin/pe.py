"""
srcsdk.bin.pe — Portable Executable / COFF, the container Microsoft platforms use.

Two artifacts in this corpus are PE images and neither could be opened before:
the executable reconstructed out of an Xbox 360 `XEX2` (`bin.xex`), and the
loose `B4Extern.pe` shipped beside the Burnout Revenge Xbox 360 prototype's PDB.
They are **different binaries** — 0 of 17 sections match and their timestamps
differ by six days — so the loose one is not a convenience copy and has to be
readable in its own right.

What this reader is for
-----------------------
Inspection, not execution. It answers the questions `core.witness` asks of every
executable: architecture, build timestamp, sections, imports, exports, and where
the addressed content lives. It does **not** disassemble, relocate or load.

Endianness, which is the trap
-----------------------------
An Xbox 360 PE targets a **big-endian PowerPC**, and its *headers are still
little-endian* — PE is a Microsoft file format wherever it runs. Read the
headers LE always; report the machine's byte order separately. Getting this
backward produces a plausible-looking section table full of nonsense.

Stdlib-only.
"""
import collections
import datetime
import struct

__all__ = ["sniff", "parse", "PeError", "PeImage", "MACHINES", "machine_name",
           "DebugEntry", "CodeView", "DEBUG_TYPES", "format_guid"]

DOS_MAGIC = b"MZ"
PE_MAGIC = b"PE\x00\x00"

PE32 = 0x10B
PE32PLUS = 0x20B

#: `IMAGE_FILE_MACHINE_*`. Only the ones this corpus can contain are named; an
#: unknown id is reported as a number rather than guessed at.
MACHINES = {
    0x014C: ("i386", True),
    0x0166: ("mips-r4000", True),
    0x01A2: ("sh3", True),
    0x01C0: ("arm", True),
    0x01C4: ("armnt", True),
    0x01F0: ("powerpc", True),
    0x01F1: ("powerpc-fp", True),
    0x01F2: ("powerpc-be", False),      # Xbox 360 / Xenon
    0x0200: ("ia64", True),
    0x8664: ("x86-64", True),
    0xAA64: ("arm64", True),
}

#: Data-directory slots this reader uses. The rest are recorded, not read.
DIR_EXPORT = 0
DIR_IMPORT = 1
DIR_DEBUG = 6

#: `IMAGE_DEBUG_TYPE_*`. Only `codeview` is interpreted; the rest are reported
#: by name so that *"this image carries something else as well"* is visible
#: rather than silently dropped.
DEBUG_TYPES = {
    0: "unknown", 1: "coff", 2: "codeview", 3: "fpo", 4: "misc",
    5: "exception", 6: "fixup", 7: "omap-to-src", 8: "omap-from-src",
    9: "borland", 10: "reserved10", 11: "clsid", 12: "vc-feature",
    13: "pogo", 14: "iltcg", 15: "mpx", 16: "repro",
}
DEBUG_TYPE_CODEVIEW = 2

#: The CodeView signature this reader understands. `NB10` (PDB 2.0) carries a
#: 32-bit signature instead of a GUID and is reported unparsed rather than
#: squeezed into the same shape, because the two are different identifiers.
CV_RSDS = b"RSDS"


class PeError(ValueError):
    """These bytes are not a PE this reader can walk."""


Section = collections.namedtuple(
    "Section", "name vaddr vsize raw_off raw_size flags")

Import = collections.namedtuple("Import", "library symbol ordinal")
Export = collections.namedtuple("Export", "name ordinal rva")

#: One `IMAGE_DEBUG_DIRECTORY` record, as the file states it.
DebugEntry = collections.namedtuple(
    "DebugEntry", "type type_name timestamp major minor size rva raw_off")

#: The CodeView record a linker leaves behind so a debugger can find the PDB
#: that belongs to **this exact link**. `guid` and `age` together are the
#: symbol-server key; `pdb` is the author's own path at build time.
CodeView = collections.namedtuple("CodeView", "signature guid age pdb")


def format_guid(raw):
    """A 16-byte CodeView GUID as its canonical text, or `""`.

    **The byte order is mixed and getting it wrong is silent.** A GUID's first
    three fields are stored little-endian and the last two big-endian, so a
    straight hex dump of the sixteen bytes produces a plausible-looking
    identifier that matches no PDB. Written out here rather than through
    `uuid.UUID(bytes_le=...)` so the layout is visible at the one place that
    depends on it.
    """
    if len(raw) != 16:
        return ""
    d1, d2, d3 = struct.unpack_from("<IHH", raw, 0)
    return "%08x-%04x-%04x-%s-%s" % (d1, d2, d3, raw[8:10].hex(),
                                     raw[10:16].hex())


def machine_name(machine):
    """A readable architecture, or `machine 0x1234` when nobody has named it."""
    got = MACHINES.get(machine)
    return got[0] if got else "machine 0x%04X" % (machine or 0)


def sniff(blob):
    """`MZ`, a plausible `e_lfanew`, and `PE\\0\\0` where it points.

    All three, because `MZ` alone matches every DOS stub ever written and this
    reader has nothing useful to say about one.
    """
    if len(blob) < 0x40 or blob[:2] != DOS_MAGIC:
        return False
    try:
        off = struct.unpack_from("<I", blob, 0x3C)[0]
    except struct.error:
        return False
    return 0 < off < len(blob) - 4 and blob[off:off + 4] == PE_MAGIC


#: Where a section's bytes actually are, in the buffer we hold.
#:
#: A PE on disk stores each section at `PointerToRawData`. A PE that has been
#: **loaded** — or reconstructed by `bin.xex`, which produces exactly that --
#: stores each section at its RVA, with the gaps zero-filled. The two layouts
#: share a section table and disagree about every offset in it, so a reader
#: that assumes one silently returns the wrong bytes for the other.
#:
#: This was measured, not assumed: the Revenge Xbox 360 prototype's rebuilt
#: payload is **14,286,848 bytes — exactly its declared `image_size`** — while
#: the loose `B4Extern.pe` beside it is 7,356,416, and `.text` matches between
#: them only when the first is indexed by RVA and the second by raw offset.
FILE_LAYOUT = "file"
IMAGE_LAYOUT = "image"


class PeImage(object):
    """A parsed PE. Everything is read from the bytes; nothing is configured."""

    def __init__(self, blob, name="<memory>", layout=FILE_LAYOUT):
        self.data = blob
        self.name = name
        self.layout = layout
        self.sections = ()
        self.imports = ()
        self.exports = ()
        self.image_base = 0
        self.entry = 0
        self.machine = 0
        self.timestamp = 0
        self.characteristics = 0
        self.subsystem = 0
        self.pe32plus = False
        self.directories = ()
        self._parse()

    # -- parsing -----------------------------------------------------------
    def _parse(self):
        b = self.data
        if not sniff(b):
            raise PeError("%s: not a PE image" % self.name)
        pe = struct.unpack_from("<I", b, 0x3C)[0]
        (self.machine, nsec, self.timestamp, _symoff, _nsyms,
         optsz, self.characteristics) = struct.unpack_from("<HHIIIHH", b, pe + 4)
        opt = pe + 24
        if optsz < 2 or opt + optsz > len(b):
            raise PeError("%s: optional header does not fit" % self.name)
        magic = struct.unpack_from("<H", b, opt)[0]
        if magic not in (PE32, PE32PLUS):
            raise PeError("%s: unknown optional-header magic 0x%03X"
                          % (self.name, magic))
        self.pe32plus = (magic == PE32PLUS)

        self.entry = struct.unpack_from("<I", b, opt + 16)[0]
        if self.pe32plus:
            self.image_base = struct.unpack_from("<Q", b, opt + 24)[0]
            dir_off, self.subsystem = opt + 112, struct.unpack_from(
                "<H", b, opt + 68)[0]
            ndirs = struct.unpack_from("<I", b, opt + 108)[0]
        else:
            self.image_base = struct.unpack_from("<I", b, opt + 28)[0]
            dir_off, self.subsystem = opt + 96, struct.unpack_from(
                "<H", b, opt + 68)[0]
            ndirs = struct.unpack_from("<I", b, opt + 92)[0]

        dirs = []
        for i in range(min(ndirs, 16)):
            o = dir_off + i * 8
            if o + 8 > len(b):
                break
            dirs.append(struct.unpack_from("<II", b, o))
        self.directories = tuple(dirs)

        so = opt + optsz
        secs = []
        for i in range(nsec):
            o = so + i * 40
            if o + 40 > len(b):
                break
            raw = b[o:o + 8]
            nm = raw.split(b"\x00")[0].decode("latin1", "replace")
            vs, va, rs, pr = struct.unpack_from("<4I", b, o + 8)
            flags = struct.unpack_from("<I", b, o + 36)[0]
            secs.append(Section(nm or ".sect%d" % i, va, vs, pr, rs, flags))
        if not secs:
            raise PeError("%s: PE declares no sections" % self.name)
        self.sections = tuple(secs)
        self.imports = self._read_imports()
        self.exports = self._read_exports()

    # -- address space -----------------------------------------------------
    def _base_of(self, section):
        """Where this section's bytes start in `self.data`."""
        return section.vaddr if self.layout == IMAGE_LAYOUT else section.raw_off

    def rva_to_offset(self, rva):
        """Buffer offset for a relative virtual address, or None if unbacked."""
        for s in self.sections:
            if s.raw_size and s.vaddr <= rva < s.vaddr + max(s.vsize,
                                                             s.raw_size):
                delta = rva - s.vaddr
                if delta < s.raw_size:
                    return self._base_of(s) + delta
                return None
        return None

    def at_rva(self, rva, n):
        off = self.rva_to_offset(rva)
        if off is None or off + n > len(self.data):
            return b""
        return self.data[off:off + n]

    def cstring_at_rva(self, rva, limit=512):
        off = self.rva_to_offset(rva)
        if off is None:
            return ""
        end = self.data.find(b"\x00", off, off + limit)
        if end < 0:
            return ""
        return self.data[off:end].decode("latin1", "replace")

    def windows(self):
        """`(vaddr, size, file offset)` for every backed section.

        Virtual addresses are absolute — `image_base + rva` — because that is
        what every address in a map, a PDB or a debugger will be quoted in.
        """
        out = []
        for s in self.sections:
            if s.raw_size and s.vaddr:
                start = self._base_of(s)
                size = min(s.raw_size, s.vsize or s.raw_size)
                if start + size > len(self.data):
                    size = max(0, len(self.data) - start)
                if size:
                    out.append((self.image_base + s.vaddr, size, start))
        return sorted(out)

    # -- debug directory ---------------------------------------------------
    def debug_entries(self):
        """Every `IMAGE_DEBUG_DIRECTORY` record, in file order.

        The debug directory is 28 bytes a record and is the only place a PE
        states *which build it is* in a form that survives being stripped of
        everything else. An image with none returns `()`, which is a true
        statement about the file.
        """
        if len(self.directories) <= DIR_DEBUG:
            return ()
        rva, size = self.directories[DIR_DEBUG]
        if not rva or not size or size > 28 * 64:
            return ()
        out = []
        for i in range(size // 28):
            rec = self.at_rva(rva + i * 28, 28)
            if len(rec) < 28:
                break
            (_flags, ts, major, minor, kind, dsz, daddr,
             dptr) = struct.unpack("<IIHHIIII", rec)
            out.append(DebugEntry(kind, DEBUG_TYPES.get(kind, "0x%X" % kind),
                                  ts, major, minor, dsz, daddr, dptr))
        return tuple(out)

    @property
    def codeview(self):
        """The `RSDS` CodeView record, or `None`.

        **This is the strongest single build identifier a PE carries.** A link
        timestamp can repeat — two links started in the same second share one
        — and a media id belongs to the disc rather than to the program. The
        PDB GUID is generated per link, so two images with the same GUID came
        out of the same link and two with different GUIDs did not, whatever
        else agrees.

        The payload is addressed by `AddressOfRawData` when this buffer is an
        image and by `PointerToRawData` when it is a file, because those are
        the two things the same record means under the two layouts.
        """
        for entry in self.debug_entries():
            if entry.type != DEBUG_TYPE_CODEVIEW or not entry.size:
                continue
            blob = self.at_rva(entry.rva, entry.size)
            if not blob and entry.raw_off:
                blob = self.data[entry.raw_off:entry.raw_off + entry.size]
            if blob[:4] != CV_RSDS or len(blob) < 24:
                continue
            return CodeView(
                signature=blob[:4].decode("latin1"),
                guid=format_guid(blob[4:20]),
                age=struct.unpack_from("<I", blob, 20)[0],
                pdb=blob[24:].split(b"\x00")[0].decode("latin1", "replace"))
        return None

    @property
    def link_time(self):
        """The COFF timestamp as `YYYY-MM-DD HH:MM:SS` UTC, or `""`.

        UTC and stated as such: a link timestamp compared against another one
        read in local time is how two images six minutes apart come to look
        like two images an hour apart.
        """
        if not self.timestamp:
            return ""
        return datetime.datetime.fromtimestamp(
            self.timestamp, datetime.timezone.utc).strftime(
                "%Y-%m-%d %H:%M:%S")

    # -- imports / exports -------------------------------------------------
    def _read_imports(self):
        """Classic PE import descriptors.

        **An Xbox 360 XEX normally has none of these** — its imports live in a
        XEX optional header instead, which `bin.xex` reads. Returning an empty
        tuple here is a true statement about the PE, not a failure.
        """
        if len(self.directories) <= DIR_IMPORT:
            return ()
        rva, size = self.directories[DIR_IMPORT]
        if not rva or not size:
            return ()
        out = []
        for i in range(1024):
            rec = self.at_rva(rva + i * 20, 20)
            if len(rec) < 20:
                break
            lookup, _ts, _fwd, name_rva, first = struct.unpack("<5I", rec)
            if not (lookup or name_rva or first):
                break
            lib = self.cstring_at_rva(name_rva, 128) or "?"
            thunks = lookup or first
            for j in range(4096):
                word = self.at_rva(thunks + j * 4, 4)
                if len(word) < 4:
                    break
                v = struct.unpack("<I", word)[0]
                if not v:
                    break
                if v & 0x80000000:
                    out.append(Import(lib, "", v & 0xFFFF))
                else:
                    out.append(Import(lib, self.cstring_at_rva(v + 2, 256), 0))
            if len(out) > 20000:
                break
        return tuple(out)

    def _read_exports(self):
        if len(self.directories) <= DIR_EXPORT:
            return ()
        rva, size = self.directories[DIR_EXPORT]
        if not rva or not size:
            return ()
        head = self.at_rva(rva, 40)
        if len(head) < 40:
            return ()
        (_flags, _ts, _mj, _mn, name_rva, ordinal_base, n_funcs, n_names,
         funcs_rva, names_rva, ords_rva) = struct.unpack("<IIHHIIIIIII", head)
        # **Validate the directory before believing it.** An Xbox 360 title's
        # `.edata` holds an `XDBF` metadata blob, not a PE export table, and
        # walking it anyway produced "exports" like `" aftertouch force
        # factor"` — fragments of unrelated strings, printed with a straight
        # face. A directory that does not describe itself consistently is not
        # an export table.
        if (n_names > 65536 or n_funcs > 65536
                or (n_names and not (names_rva and ords_rva))
                or (n_funcs and not funcs_rva)):
            return ()
        for r in (name_rva, funcs_rva, names_rva, ords_rva):
            if r and self.rva_to_offset(r) is None:
                return ()
        out = []
        for i in range(min(n_names, 65536)):
            nr = self.at_rva(names_rva + i * 4, 4)
            orr = self.at_rva(ords_rva + i * 2, 2)
            if len(nr) < 4 or len(orr) < 2:
                break
            nm = self.cstring_at_rva(struct.unpack("<I", nr)[0], 256)
            idx = struct.unpack("<H", orr)[0]
            fr = self.at_rva(funcs_rva + idx * 4, 4)
            addr = struct.unpack("<I", fr)[0] if len(fr) == 4 else 0
            out.append(Export(nm, ordinal_base + idx, addr))
        if not out and n_funcs:
            for i in range(min(n_funcs, 65536)):
                fr = self.at_rva(funcs_rva + i * 4, 4)
                if len(fr) < 4:
                    break
                addr = struct.unpack("<I", fr)[0]
                if addr:
                    out.append(Export("", ordinal_base + i, addr))
        return tuple(out)

    # -- summary -----------------------------------------------------------
    @property
    def architecture(self):
        return machine_name(self.machine)

    @property
    def little_endian(self):
        got = MACHINES.get(self.machine)
        return got[1] if got else True

    def __repr__(self):
        return "<PeImage %s %s %d sections>" % (
            self.name, self.architecture, len(self.sections))


def parse(blob, name="<memory>", layout=FILE_LAYOUT):
    """`PeImage` for these bytes, or raise `PeError`.

    Pass `layout=IMAGE_LAYOUT` for a buffer that is already a loaded image --
    that is what `bin.xex` reconstructs.
    """
    return PeImage(blob, name, layout)
