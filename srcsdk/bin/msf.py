"""
srcsdk.bin.msf — Microsoft MSF containers, and the PDB inside them.

**Corpus infrastructure, not a Burnout feature.** The register asked for this as
*"read `B4Extern.pdb`"*, which is one file; the corpus actually holds **68**
`Microsoft C/C++ MSF 7.00` files totaling 213 MB, and **65 of them belong to
RenderWare Studio 2.0.1** — the middleware authoring suite. A reader written
for one Burnout prototype would have been the wrong shape. This one is written
for the container.

Two layers, deliberately separate
---------------------------------
`Msf` is the **container**: a paged file with a stream directory. It knows
nothing about debug information and would happily hold anything.
`Pdb` is the **content**: named streams, modules, type records, symbols. A
future MSF-like artifact that is not a PDB still gets `Msf` for free.

Why the register's estimate was wrong
-------------------------------------
`TODO.md` T69 called an MSF reader *"a subsystem rather than a task"* and ranked
it below everything with visible payoff. The superblock is six integers, the
directory is a page list of a page list, and the module table is a fixed 64-byte
head followed by two strings. Everything up to and including *"which source
files went into this binary"* is a few hundred lines. Only the **CodeView type
records** are genuinely large, and this module reads their shape and their names
rather than pretending to model them.

Stdlib-only.
"""
import collections
import struct

__all__ = ["sniff", "parse", "MsfError", "Msf", "Pdb", "MAGIC7"]

MAGIC7 = b"Microsoft C/C++ MSF 7.00\r\n\x1aDS\x00\x00\x00"
MAGIC2 = b"Microsoft C/C++ program database 2.00\r\n\x1aJG\x00\x00"

#: Fixed stream numbers every PDB uses.
STREAM_ROOT = 0
STREAM_PDB = 1
STREAM_TPI = 2
STREAM_DBI = 3
STREAM_IPI = 4

NIL = 0xFFFFFFFF

#: CodeView leaf kinds that carry a name. Everything else is counted, not read
#: -- a histogram of kinds is an honest description of a stream this module does
#: not model, and inventing a partial type graph would be worse than saying so.
NAMED_LEAVES = {
    0x1503: "LF_ARRAY",
    0x1504: "LF_CLASS",
    0x1505: "LF_STRUCTURE",
    0x1506: "LF_UNION",
    0x1507: "LF_ENUM",
}

LEAF_NAMES = {
    0x0001: "LF_MODIFIER_16t", 0x1001: "LF_MODIFIER", 0x1002: "LF_POINTER",
    0x1008: "LF_PROCEDURE", 0x1009: "LF_MFUNCTION", 0x100A: "LF_COBOL0",
    0x1201: "LF_ARGLIST", 0x1203: "LF_FIELDLIST", 0x1205: "LF_BITFIELD",
    0x1206: "LF_METHODLIST", 0x1207: "LF_DIMCONU", 0x150D: "LF_MEMBER",
    0x1503: "LF_ARRAY", 0x1504: "LF_CLASS", 0x1505: "LF_STRUCTURE",
    0x1506: "LF_UNION", 0x1507: "LF_ENUM", 0x1601: "LF_FUNC_ID",
    0x1602: "LF_MFUNC_ID", 0x1603: "LF_BUILDINFO", 0x1604: "LF_SUBSTR_LIST",
    0x1605: "LF_STRING_ID", 0x1606: "LF_UDT_SRC_LINE",
    0x000A: "LF_VTSHAPE",
}

#: Symbol record kinds this reader names. Public symbols are the valuable ones
#: -- they are what a map file would give and what an address resolves to.
S_PUB32 = 0x110E
S_LDATA32 = 0x110C
S_GDATA32 = 0x110D
S_LPROC32 = 0x110F
S_GPROC32 = 0x1110
S_PROCREF = 0x1125
S_LPROCREF = 0x1127
S_OBJNAME = 0x1101
S_COMPILE2 = 0x1116
S_REGREL32 = 0x1111
S_SECTION = 0x1136
S_COFFGROUP = 0x1137
S_EXPORT = 0x1138

#: Kind code -> name. **Every entry below 0x113C was confirmed by decoding the
#: records in `B4Extern.pdb` and reading the strings back**, not from a
#: remembered header, because two of the previous entries were wrong: `0x1136`
#: was labelled `S_ENVBLOCK` and is `S_SECTION` (its records name `.rdata`,
#: `.pdata`, `.text`), and the game modules were reported as carrying
#: `S_COMPILE3` when the record they carry is `S_COMPILE2` (0x1116). A wrong
#: name in a histogram is worse than a hex code, so a kind stays hex until a
#: record has been read.
SYMBOL_NAMES = {
    0x0006: "S_END",
    0x1012: "S_FRAMEPROC",
    S_OBJNAME: "S_OBJNAME",
    0x1102: "S_THUNK32", 0x1103: "S_BLOCK32", 0x1105: "S_LABEL32",
    0x1106: "S_REGISTER", 0x1107: "S_CONSTANT", 0x1108: "S_UDT",
    0x110B: "S_BPREL32",
    S_LDATA32: "S_LDATA32", S_GDATA32: "S_GDATA32", S_PUB32: "S_PUB32",
    S_LPROC32: "S_LPROC32", S_GPROC32: "S_GPROC32",
    S_REGREL32: "S_REGREL32",
    S_COMPILE2: "S_COMPILE2",
    0x1124: "S_UNAMESPACE",
    S_PROCREF: "S_PROCREF", S_LPROCREF: "S_LPROCREF",
    0x112C: "S_TRAMPOLINE", 0x1132: "S_SEPCODE",
    S_SECTION: "S_SECTION", S_COFFGROUP: "S_COFFGROUP", S_EXPORT: "S_EXPORT",
    0x113C: "S_COMPILE3", 0x113D: "S_ENVBLOCK", 0x113E: "S_LOCAL",
}

#: Offset of the NUL-terminated name inside a symbol record's body, for the
#: kinds whose layout this reader has verified against real records. A kind not
#: in this table is counted but never named -- guessing a name offset produces
#: a plausible string from the middle of a structure.
_NAME_AT = {
    S_OBJNAME: 4,        # signature(4) name
    S_COMPILE2: 18,      # flags(4) machine(2) fe maj/min/build(6) be(6) name
    S_EXPORT: 4,         # ordinal(2) flags(2) name
    S_GPROC32: 35, S_LPROC32: 35,
    S_REGREL32: 10,      # offset(4) typind(4) reg(2) name
    S_SECTION: 16,       # isec(2) align(1) pad(1) rva(4) cb(4) charac(4) name
    S_COFFGROUP: 14,     # cb(4) charac(4) off(4) seg(2) name
    S_PUB32: 10, S_LDATA32: 10, S_GDATA32: 10,
}

#: `S_COMPILE2` flag bits, from bit 8 upward (bits 0-7 are the language).
#: `fNoDbgInfo` is the one that matters here: it is the **compiler's own
#: statement** that the translation unit was built without debug information,
#: which is why a module can be present, named, and carry no line table.
COMPILE_FLAGS = ("fEC", "fNoDbgInfo", "fLTCG", "fNoDataAlign",
                 "fManagedPresent", "fSecurityChecks", "fHotPatch",
                 "fCVTCIL", "fMSILModule")

#: C13 debug subsection kinds. A module's line information lives in
#: `DEBUG_S_LINES`; `DEBUG_S_FILECHKSMS` is the per-module file table those
#: line blocks index into.
C13_SUBSECTIONS = {
    0xF1: "DEBUG_S_SYMBOLS", 0xF2: "DEBUG_S_LINES",
    0xF3: "DEBUG_S_STRINGTABLE", 0xF4: "DEBUG_S_FILECHKSMS",
    0xF5: "DEBUG_S_FRAMEDATA", 0xF6: "DEBUG_S_INLINEELINES",
    0xF7: "DEBUG_S_CROSSSCOPEIMPORTS", 0xF8: "DEBUG_S_CROSSSCOPEEXPORTS",
    0xF9: "DEBUG_S_IL_LINES", 0xFA: "DEBUG_S_FUNC_MDTOKEN_MAP",
    0xFB: "DEBUG_S_TYPE_MDTOKEN_MAP", 0xFC: "DEBUG_S_MERGED_ASSEMBLYINPUT",
    0xFD: "DEBUG_S_COFF_SYMBOL_RVA",
}

#: `LF_STRUCTURE`/`LF_CLASS`/`LF_UNION`/`LF_ENUM` property bits that decide
#: whether a record is a **declaration** or a **definition**. A forward
#: reference names a type and describes nothing, so counting names without
#: separating these two overstates what a TPI can answer by about 40%.
CV_PROP_FWDREF = 0x0080


class MsfError(ValueError):
    """These bytes are not an MSF this reader can walk."""


#: A translation unit. The four trailing fields were added 2026-09-03 and
#: default, so `Module(name, obj, stream)` keeps working: they are the DBI's own
#: declaration of how much debug information the module carries, which answers
#: *"does this unit have a line table?"* without walking a single stream.
Module = collections.namedtuple(
    "Module",
    "name object_file sym_stream sym_bytes c11_bytes c13_bytes source_files")
Module.__new__.__defaults__ = (0, 0, 0, 0)

Symbol = collections.namedtuple("Symbol", "name kind section offset")
TypeName = collections.namedtuple("TypeName", "index leaf name")

#: One record out of a module's own symbol substream. `name` is `""` for kinds
#: whose name offset this reader has not verified -- see `_NAME_AT`.
ModSymbol = collections.namedtuple("ModSymbol", "code kind name")

#: What the compiler wrote about itself into one translation unit.
CompileInfo = collections.namedtuple(
    "CompileInfo", "language cpu frontend backend flags banner")

#: One contiguous run of line records: `lines` is the count, not the records.
LineBlock = collections.namedtuple(
    "LineBlock", "section section_offset code_size file_id lines")

#: A named type record, with the two facts that decide whether it is a layout.
TypeRecord = collections.namedtuple(
    "TypeRecord", "index leaf name forward_ref size members field")

#: One field of a `LF_FIELDLIST`. `offset` is a member offset in bytes for
#: `LF_MEMBER` and an enumerator value for `LF_ENUMERATE`.
Field = collections.namedtuple("Field", "kind name offset")


def sniff(blob):
    """MSF 7.00 only. The 2.00 (`JG`) container is recognized and refused."""
    return blob[:len(MAGIC7)] == MAGIC7


def sniff_any(blob):
    return sniff(blob) or blob[:len(MAGIC2)] == MAGIC2


# ------------------------------------------------------------- container ----
class Msf(object):
    """A paged MSF file: superblock, page map, stream directory, streams."""

    def __init__(self, blob, name="<memory>"):
        self.data = blob
        self.name = name
        if blob[:len(MAGIC2)] == MAGIC2:
            raise MsfError("%s: MSF 2.00 (JG) -- this reader implements 7.00 "
                           "(DS) only" % name)
        if not sniff(blob):
            raise MsfError("%s: not an MSF 7.00 container" % name)
        (self.page_size, self.free_page_map, self.num_pages, self.dir_bytes,
         _reserved, self.dir_map_page) = struct.unpack_from("<6I", blob, 32)
        if not self.page_size or self.page_size & (self.page_size - 1):
            raise MsfError("%s: page size %d is not a power of two"
                           % (name, self.page_size))
        # The superblock states the file's own length. Checking it costs one
        # comparison and catches a truncated download before it becomes a
        # confusing stream-directory error a thousand lines later.
        expect = self.page_size * self.num_pages
        if expect != len(blob):
            raise MsfError("%s: superblock says %d bytes (%d x %d), file is %d"
                           % (name, expect, self.page_size, self.num_pages,
                              len(blob)))
        self.streams = self._directory()

    def _page(self, n):
        off = n * self.page_size
        return self.data[off:off + self.page_size]

    def _pages(self, nums):
        return b"".join(self._page(n) for n in nums)

    def _directory(self):
        n_pages = -(-self.dir_bytes // self.page_size)
        head = self._page(self.dir_map_page)
        if n_pages * 4 > len(head):
            raise MsfError("%s: directory page map does not fit one page"
                           % self.name)
        nums = struct.unpack_from("<%dI" % n_pages, head, 0)
        blob = self._pages(nums)[:self.dir_bytes]
        if len(blob) < 4:
            raise MsfError("%s: empty stream directory" % self.name)
        count = struct.unpack_from("<I", blob, 0)[0]
        if count > 1 << 20:
            raise MsfError("%s: %d streams is not credible"
                           % (self.name, count))
        sizes = struct.unpack_from("<%dI" % count, blob, 4)
        out = []
        off = 4 + 4 * count
        for size in sizes:
            if size == NIL:
                out.append((0, ()))
                continue
            n = -(-size // self.page_size)
            pgs = struct.unpack_from("<%dI" % n, blob, off)
            off += 4 * n
            out.append((size, pgs))
        return tuple(out)

    def stream(self, index):
        """Bytes of one stream. An absent or empty stream returns `b""`."""
        if not 0 <= index < len(self.streams):
            return b""
        size, pages = self.streams[index]
        if not size:
            return b""
        return self._pages(pages)[:size]

    def stream_size(self, index):
        return self.streams[index][0] if 0 <= index < len(self.streams) else 0

    def __len__(self):
        return len(self.streams)

    def __repr__(self):
        return "<Msf %s %d streams, %d-byte pages>" % (
            self.name, len(self.streams), self.page_size)


# ------------------------------------------------------------------ PDB -----
class Pdb(object):
    """The debug database inside an MSF: modules, types, symbols, metadata.

    Every accessor is lazy. A 12 MB PDB has a 2.8 MB type stream and most
    callers want the module list, so parsing everything eagerly would make the
    common question expensive.
    """

    def __init__(self, msf):
        self.msf = msf
        self.name = msf.name
        self._named = None
        self._modules = None
        self._dbi = None
        self._types = None
        self._symbols = None
        self._contribs = None
        self._contrib_index = None
        self._modstreams = None
        self._srcfiles = None
        self._records = None
        self._fieldlists = None

    # -- stream 1: identity and named streams ------------------------------
    @property
    def guid(self):
        b = self.msf.stream(STREAM_PDB)
        if len(b) < 28:
            return ""
        d1, d2, d3 = struct.unpack_from("<IHH", b, 12)
        rest = b[20:28]
        return "%08X-%04X-%04X-%s-%s" % (d1, d2, d3, rest[:2].hex().upper(),
                                         rest[2:].hex().upper())

    @property
    def age(self):
        b = self.msf.stream(STREAM_PDB)
        return struct.unpack_from("<I", b, 8)[0] if len(b) >= 12 else 0

    @property
    def signature(self):
        b = self.msf.stream(STREAM_PDB)
        return struct.unpack_from("<I", b, 4)[0] if len(b) >= 8 else 0

    def named_streams(self):
        """`{name: stream index}` from stream 1's string table and hash map.

        The map is a sparse hash with present/deleted bitsets. Rather than
        reimplement the hash, this walks the bitset — the entries are stored in
        slot order and only the present ones are written, which is enough to
        recover every pair without knowing the hash function.
        """
        if self._named is not None:
            return self._named
        out = collections.OrderedDict()
        b = self.msf.stream(STREAM_PDB)
        self._named = out
        if len(b) < 32:
            return out
        try:
            str_size = struct.unpack_from("<I", b, 28)[0]
            strings = b[32:32 + str_size]
            off = 32 + str_size
            size, capacity = struct.unpack_from("<2I", b, off)
            off += 8
            present_words = struct.unpack_from("<I", b, off)[0]
            off += 4
            present = struct.unpack_from("<%dI" % present_words, b, off)
            off += 4 * present_words
            deleted_words = struct.unpack_from("<I", b, off)[0]
            off += 4 + 4 * deleted_words
            slots = [i for i in range(capacity)
                     if present[i // 32] >> (i % 32) & 1]
            for _ in slots[:size]:
                name_off, index = struct.unpack_from("<2I", b, off)
                off += 8
                end = strings.find(b"\x00", name_off)
                if end < 0:
                    continue
                out[strings[name_off:end].decode("latin1", "replace")] = index
        except (struct.error, IndexError):
            return out
        return out

    # -- stream 3: modules and the build's own metadata ---------------------
    def _read_dbi(self):
        if self._dbi is not None:
            return self._dbi
        b = self.msf.stream(STREAM_DBI)
        self._dbi = {}
        if len(b) < 64:
            return self._dbi
        (sig, ver, age, gs, build, ps, _dllver, sym_stream, _rbld,
         mod_size, sc_size, sm_size, src_size, tsm_size, _mfc,
         dbg_size, ec_size, flags, machine) = struct.unpack_from(
            "<iIIHHHHHHiiiiiIiiHH", b, 0)
        self._dbi = dict(signature=sig, version=ver, age=age, machine=machine,
                         build=build, sym_stream=sym_stream,
                         global_stream=gs, public_stream=ps, flags=flags,
                         mod_size=mod_size, sc_size=sc_size, sm_size=sm_size,
                         src_size=src_size, tsm_size=tsm_size,
                         dbg_size=dbg_size, ec_size=ec_size)
        return self._dbi

    @property
    def machine(self):
        return self._read_dbi().get("machine", 0)

    @property
    def toolchain_build(self):
        """The linker's build number, as `major.minor`, or `""`.

        Packed as `major << 8 | minor` with the top bit meaning "new format".
        It is the closest thing a PDB has to a compiler banner.
        """
        v = self._read_dbi().get("build", 0)
        if not v:
            return ""
        return "%d.%d" % ((v >> 8) & 0x7F, v & 0xFF)

    def modules(self):
        """Every translation unit, with its object file and symbol stream.

        The names are the build's own paths — this is what makes a PDB a
        provenance document even when its symbols are somebody else's.
        """
        if self._modules is not None:
            return self._modules
        dbi = self._read_dbi()
        b = self.msf.stream(STREAM_DBI)
        out = []
        size = dbi.get("mod_size", 0)
        blob = b[64:64 + size] if size > 0 else b""
        off = 0
        while off + 64 <= len(blob):
            sym_stream = struct.unpack_from("<H", blob, off + 34)[0]
            sym_b, c11_b, c13_b = struct.unpack_from("<3I", blob, off + 36)
            n_src = struct.unpack_from("<H", blob, off + 48)[0]
            e = blob.find(b"\x00", off + 64)
            if e < 0:
                break
            f = blob.find(b"\x00", e + 1)
            if f < 0:
                break
            out.append(Module(blob[off + 64:e].decode("latin1", "replace"),
                              blob[e + 1:f].decode("latin1", "replace"),
                              sym_stream if sym_stream != 0xFFFF else -1,
                              sym_b, c11_b, c13_b, n_src))
            off = (f + 1 + 3) & ~3
        self._modules = tuple(out)
        return self._modules

    # -- per-module streams: symbols, compiler banner, line tables ----------
    #
    # A PDB keeps a symbol stream **per translation unit** in addition to the
    # global one, and it is a different population: the global stream holds
    # publics and globals, while a module stream holds that unit's procedures
    # with their frames, its stack-relative locals (`S_REGREL32` -- parameter
    # names and offsets), and its line table. Reading only the global stream
    # and reporting "the PDB carries names, not signatures" describes the
    # stream that was read, not the file.

    def _module_stream(self, index):
        mods = self.modules()
        if not 0 <= index < len(mods):
            return b""
        m = mods[index]
        if m.sym_stream < 0:
            return b""
        if self._modstreams is None:
            self._modstreams = {}
        if index not in self._modstreams:
            self._modstreams[index] = self.msf.stream(m.sym_stream)
        return self._modstreams[index]

    def module_symbols(self, index):
        """Every record in one module's own symbol substream.

        The substream is `sym_bytes` long and opens with a 4-byte signature
        (`4` = C13 on every module of `B4Extern.pdb`); the line tables that
        follow it are `module_lines`.
        """
        mods = self.modules()
        if not 0 <= index < len(mods):
            return ()
        blob = self._module_stream(index)
        end = mods[index].sym_bytes
        if end < 4 or end > len(blob):
            return ()
        return _walk_module_symbols(blob[4:end])

    def module_compile(self, index):
        """The `S_COMPILE2` record of one module, or `None`.

        **This is where a module states that it has no debug information.** The
        `fNoDbgInfo` flag is the compiler's own record, so "this unit carries no
        line table" is an observation rather than an inference from absence.
        """
        mods = self.modules()
        if not 0 <= index < len(mods):
            return None
        blob = self._module_stream(index)
        end = mods[index].sym_bytes
        if end < 4 or end > len(blob):
            return None
        body = _find_record(blob[4:end], S_COMPILE2)
        if body is None or len(body) < 18:
            return None
        flags = struct.unpack_from("<I", body, 0)[0]
        cpu, fe_ma, fe_mi, fe_bu, ma, mi, bu = struct.unpack_from("<7H", body, 4)
        e = body.find(b"\x00", 18)
        return CompileInfo(
            flags & 0xFF, cpu,
            "%d.%d.%d" % (fe_ma, fe_mi, fe_bu), "%d.%d.%d" % (ma, mi, bu),
            tuple(n for i, n in enumerate(COMPILE_FLAGS)
                  if flags >> (8 + i) & 1),
            body[18:e].decode("latin1", "replace") if e >= 0 else "")

    def module_c13_kinds(self, index):
        """Histogram of the C13 debug subsections one module carries."""
        return collections.Counter(k for k, _ in self._c13(index))

    def module_lines(self, index):
        """`LineBlock`s from one module's `DEBUG_S_LINES` subsections.

        Returns `()` for a module with no line table -- which on
        `B4Extern.pdb` is every module the game itself compiled. A caller must
        not read that `()` as a parser failure without checking
        `Module.c13_bytes`, which is the file's own declaration.

        **C11 line information is not read.** `B4Extern.pdb` has zero C11 bytes
        in all 935 modules, so implementing it here would be untested code; the
        RenderWare Studio PDBs in the corpus are C11 and would need it.
        """
        out = []
        for kind, body in self._c13(index):
            if kind != 0xF2 or len(body) < 12:
                continue
            sec_off, seg, _flags, code_size = struct.unpack_from("<IHHI", body, 0)
            p = 12
            while p + 12 <= len(body):
                file_id, n_lines, block = struct.unpack_from("<3I", body, p)
                if block < 12:
                    break
                out.append(LineBlock(seg, sec_off, code_size, file_id, n_lines))
                p += block
        return tuple(out)

    def _c13(self, index):
        mods = self.modules()
        if not 0 <= index < len(mods):
            return ()
        m = mods[index]
        if m.c13_bytes <= 0:
            return ()
        blob = self._module_stream(index)
        start = m.sym_bytes + m.c11_bytes
        c13 = blob[start:start + m.c13_bytes]
        out = []
        off = 0
        while off + 8 <= len(c13):
            kind, length = struct.unpack_from("<2I", c13, off)
            out.append((kind, c13[off + 8:off + 8 + length]))
            off += 8 + ((length + 3) & ~3)
        return tuple(out)

    def source_files(self):
        """Per-module source file lists, from the DBI file-info substream.

        `(paths_for_module_0, paths_for_module_1, ...)` — the compiler's record
        of every file that went into each translation unit, headers included.
        A module compiled without debug information contributes an empty
        tuple, so an empty entry is a fact about that unit and not a gap here.
        """
        if self._srcfiles is not None:
            return self._srcfiles
        dbi = self._read_dbi()
        b = self.msf.stream(STREAM_DBI)
        start = (64 + max(dbi.get("mod_size", 0), 0)
                 + max(dbi.get("sc_size", 0), 0) + max(dbi.get("sm_size", 0), 0))
        size = dbi.get("src_size", 0)
        n_mods = len(self.modules())
        out = [()] * n_mods
        self._srcfiles = tuple(out)
        if size <= 4 or start + size > len(b):
            return self._srcfiles
        fi = b[start:start + size]
        try:
            n_declared, _n_files = struct.unpack_from("<2H", fi, 0)
            off = 4 + 2 * n_declared               # skip the module indices
            counts = struct.unpack_from("<%dH" % n_declared, fi, off)
            off += 2 * n_declared
            total = sum(counts)
            offsets = struct.unpack_from("<%dI" % total, fi, off)
            names = fi[off + 4 * total:]
            cache, cursor = {}, 0
            for i, n in enumerate(counts):
                if i >= n_mods:
                    break
                paths = []
                for o in offsets[cursor:cursor + n]:
                    if o not in cache:
                        e = names.find(b"\x00", o)
                        cache[o] = (names[o:e] if e >= 0 else names[o:]
                                    ).decode("latin1", "replace")
                    paths.append(cache[o])
                out[i] = tuple(paths)
                cursor += n
        except (struct.error, IndexError):
            return self._srcfiles
        self._srcfiles = tuple(out)
        return self._srcfiles

    def contributions(self):
        """`[(section, offset, size, module_index)]` — who owns which bytes.

        **The linker's own record of which object file produced which address
        range**, from the DBI Section Contribution substream. Added 2026-09-03,
        because without it a symbol cannot be attributed to a translation unit
        and the question *"which subsystem is this code in?"* has no answer
        from a PDB at all.

        That mattered immediately. `B4Extern.pdb` carries 935 modules and
        28,035 symbols, and the module symbol streams of the **game** modules
        hold only `S_OBJNAME` + `S_COMPILE2` — 160 bytes each, no line data.
        (The record is `S_COMPILE2` 0x1116, not `S_COMPILE3`, which this file
        does not contain at any offset in any of its 929 module streams; the
        earlier spelling here is corrected, and `tests/test_pdbmodstreams.py`
        asserts the exact kind set so it cannot drift back.) So the per-module
        streams cannot say who owns a symbol; the 32,534 contributions can, and
        they bind 27,928 of the 28,035.

        Two shapes exist. `0xF12EBA2D` (V60) is 28 bytes per entry;
        `0xF13151E4` (V2) adds a 4-byte coff-section index. Both are read; the
        version word is the first 4 bytes of the substream.

        **A caller must expect COMDAT folding.** A header-defined or inline
        member is emitted into whichever translation unit instantiated it
        first, so attributing by majority is right and attributing by a single
        contribution is not. On this PDB 225 game scopes appear in more than
        one unit for exactly that reason.
        """
        if self._contribs is not None:
            return self._contribs
        dbi = self._read_dbi()
        b = self.msf.stream(STREAM_DBI)
        start = 64 + max(dbi.get("mod_size", 0), 0)
        size = dbi.get("sc_size", 0)
        out = []
        if size > 4 and start + size <= len(b):
            blob = b[start:start + size]
            ver = struct.unpack_from("<I", blob, 0)[0]
            stride = 32 if ver == 0xF13151E4 else 28
            off = 4
            while off + stride <= len(blob):
                sec, _pad, o, sz, _ch, mod = struct.unpack_from(
                    "<hhiiIh", blob, off)
                out.append((sec, o, sz, mod))
                off += stride
        self._contribs = tuple(out)
        return self._contribs

    def owner_of(self, section, offset):
        """The module index owning `(section, offset)`, or -1.

        Linear over the contributions the first time, then bisected. A symbol
        carries `(section, offset)`; this turns that into a translation unit.
        """
        if self._contrib_index is None:
            idx = {}
            for sec, o, sz, mod in self.contributions():
                idx.setdefault(sec, []).append((o, o + sz, mod))
            for sec in idx:
                idx[sec].sort()
            self._contrib_index = idx
        rows = self._contrib_index.get(section)
        if not rows:
            return -1
        import bisect
        i = bisect.bisect_right(rows, (offset, float("inf"), 0)) - 1
        if i < 0:
            return -1
        lo, hi, mod = rows[i]
        return mod if lo <= offset < hi else -1

    # -- stream 2: types ----------------------------------------------------
    def type_range(self):
        """`(first, last, record bytes)` from the TPI header."""
        b = self.msf.stream(STREAM_TPI)
        if len(b) < 20:
            return (0, 0, 0)
        _ver, hdr, lo, hi, nbytes = struct.unpack_from("<5I", b, 0)
        return (lo, hi, nbytes)

    @property
    def type_count(self):
        lo, hi, _ = self.type_range()
        return max(0, hi - lo)

    def types(self, limit=None):
        """Named type records: `(index, leaf, name)`.

        Only the five leaves that carry a name are decoded. This is not a type
        model and does not pretend to be one — see `type_kinds()` for what else
        is in there.
        """
        if self._types is not None and limit is None:
            return self._types
        b = self.msf.stream(STREAM_TPI)
        if len(b) < 20:
            return ()
        _ver, hdr, lo, _hi, nbytes = struct.unpack_from("<5I", b, 0)
        out = []
        off, index = hdr, lo
        end = min(len(b), hdr + nbytes)
        while off + 4 <= end:
            length = struct.unpack_from("<H", b, off)[0]
            if length < 2:
                break
            leaf = struct.unpack_from("<H", b, off + 2)[0]
            body = b[off + 4:off + 2 + length]
            if leaf in NAMED_LEAVES:
                nm = _leaf_name(leaf, body)
                if nm:
                    out.append(TypeName(index, NAMED_LEAVES[leaf], nm))
            off += 2 + length
            index += 1
            if limit and len(out) >= limit:
                return tuple(out)
        if limit is None:
            self._types = tuple(out)
        return tuple(out)

    def type_records(self):
        """Named type records with the fields that decide what they answer.

        `types()` returns names. This returns `TypeRecord`s, which additionally
        carry `forward_ref`, `size`, `members` and `field` — and that
        distinction is the whole question a TPI census turns on. A forward
        reference is a **declaration**: it names a type and describes nothing.
        Counting both together answers "how many type names" when the question
        asked was "how many layouts", and the two differ by 3,807 records on
        `B4Extern.pdb`.
        """
        if self._records is not None:
            return self._records
        b = self.msf.stream(STREAM_TPI)
        if len(b) < 20:
            self._records = ()
            return self._records
        _ver, hdr, lo, _hi, nbytes = struct.unpack_from("<5I", b, 0)
        out = []
        off, index = hdr, lo
        end = min(len(b), hdr + nbytes)
        while off + 4 <= end:
            length = struct.unpack_from("<H", b, off)[0]
            if length < 2:
                break
            leaf = struct.unpack_from("<H", b, off + 2)[0]
            body = b[off + 4:off + 2 + length]
            if leaf in (0x1504, 0x1505, 0x1506, 0x1507):
                out.append(_named_leaf(index, leaf, body))
            off += 2 + length
            index += 1
        self._records = tuple(r for r in out if r is not None)
        return self._records

    def field_list(self, index):
        """Members of an `LF_FIELDLIST`, so a layout claim can be checked.

        Walks `LF_MEMBER` and `LF_ENUMERATE` and **stops at the first
        subrecord kind whose size it cannot compute**, returning what it has.
        That is deliberate: a field list is a packed stream with no per-record
        length, so mis-sizing one subrecord silently desynchronises the rest
        and would emit member names at invented offsets. A short answer is
        checkable; a resynchronised guess is not.
        """
        if self._fieldlists is None:
            self._fieldlists = {}
        if index in self._fieldlists:
            return self._fieldlists[index]
        b = self.msf.stream(STREAM_TPI)
        out = ()
        if len(b) >= 20:
            _ver, hdr, lo, _hi, nbytes = struct.unpack_from("<5I", b, 0)
            off, i = hdr, lo
            end = min(len(b), hdr + nbytes)
            while off + 4 <= end and i <= index:
                length = struct.unpack_from("<H", b, off)[0]
                if length < 2:
                    break
                if i == index:
                    leaf = struct.unpack_from("<H", b, off + 2)[0]
                    if leaf == 0x1203:            # LF_FIELDLIST
                        out = _walk_fieldlist(b[off + 4:off + 2 + length])
                    break
                off += 2 + length
                i += 1
        self._fieldlists[index] = out
        return out

    def type_kinds(self):
        """Histogram of every leaf kind in the type stream."""
        b = self.msf.stream(STREAM_TPI)
        if len(b) < 20:
            return {}
        _ver, hdr, _lo, _hi, nbytes = struct.unpack_from("<5I", b, 0)
        hist = collections.Counter()
        off, end = hdr, min(len(b), hdr + nbytes)
        while off + 4 <= end:
            length = struct.unpack_from("<H", b, off)[0]
            if length < 2:
                break
            leaf = struct.unpack_from("<H", b, off + 2)[0]
            hist[LEAF_NAMES.get(leaf, "0x%04X" % leaf)] += 1
            off += 2 + length
        return dict(hist)

    # -- symbols ------------------------------------------------------------
    def symbols(self):
        """Public and global symbols with a section-relative address."""
        if self._symbols is not None:
            return self._symbols
        dbi = self._read_dbi()
        idx = dbi.get("sym_stream", 0xFFFF)
        out = []
        if idx != 0xFFFF:
            out = _walk_symbols(self.msf.stream(idx))
        self._symbols = tuple(out)
        return self._symbols

    def source_paths(self):
        """Distinct directory-bearing paths named by the module table.

        A module names its own object file and the library it came from, so the
        set of directories is the build tree — which is the question
        `core.witness` asks and the one a PDB answers best.
        """
        out = collections.OrderedDict()
        for m in self.modules():
            for s in (m.name, m.object_file):
                if s and ("\\" in s or "/" in s):
                    out[s] = None
        return tuple(out)

    def __repr__(self):
        return "<Pdb %s %d streams %d modules>" % (
            self.name, len(self.msf), len(self.modules()))


# --------------------------------------------------------------- helpers ----
def _numeric(body, off):
    """A CodeView numeric leaf: inline below 0x8000, otherwise typed."""
    if off + 2 > len(body):
        return 0, off
    v = struct.unpack_from("<H", body, off)[0]
    if v < 0x8000:
        return v, off + 2
    sizes = {0x8000: 1, 0x8001: 2, 0x8002: 2, 0x8003: 2, 0x8004: 4,
             0x8005: 4, 0x8006: 4, 0x8007: 8, 0x8008: 8, 0x8009: 8}
    return 0, off + 2 + sizes.get(v, 0)


def _leaf_name(leaf, body):
    """The name a named leaf carries, after its fixed fields."""
    try:
        if leaf in (0x1504, 0x1505, 0x1506):          # class/struct/union
            off = 16 if leaf != 0x1506 else 8
            _size, off = _numeric(body, off)
        elif leaf == 0x1507:                          # enum
            off = 12
        elif leaf == 0x1503:                          # array
            off = 8
            _size, off = _numeric(body, off)
        else:
            return ""
        end = body.find(b"\x00", off)
        if end < 0:
            return ""
        return body[off:end].decode("latin1", "replace")
    except (struct.error, IndexError):
        return ""


def _named_leaf(index, leaf, body):
    """A `TypeRecord` for one class/struct/union/enum leaf, or `None`."""
    try:
        count, prop = struct.unpack_from("<2H", body, 0)
        if leaf in (0x1504, 0x1505):              # class / structure
            field = struct.unpack_from("<I", body, 4)[0]
            size, off = _numeric(body, 16)
        elif leaf == 0x1506:                      # union
            field = struct.unpack_from("<I", body, 4)[0]
            size, off = _numeric(body, 8)
        else:                                     # enum
            field = struct.unpack_from("<I", body, 8)[0]
            size, off = 0, 12
        end = body.find(b"\x00", off)
        if end < 0:
            return None
        return TypeRecord(index, NAMED_LEAVES[leaf],
                          body[off:end].decode("latin1", "replace"),
                          bool(prop & CV_PROP_FWDREF), size, count, field)
    except (struct.error, IndexError, KeyError):
        return None


#: Field-list subrecords this reader can size. Everything else terminates the
#: walk -- see `Pdb.field_list`.
_FIELD_KNOWN = {0x150D: "LF_MEMBER", 0x1502: "LF_ENUMERATE"}


def _walk_fieldlist(blob):
    out = []
    off = 0
    while off + 4 <= len(blob):
        leaf = struct.unpack_from("<H", blob, off)[0]
        if leaf not in _FIELD_KNOWN:
            break
        try:
            # LF_MEMBER:    attr(2) type(4) offset(numeric) name
            # LF_ENUMERATE: attr(2)         value(numeric)  name
            p = off + 2 + (2 + 4 if leaf == 0x150D else 2)
            value, p = _numeric(blob, p)
            end = blob.find(b"\x00", p)
            if end < 0:
                break
            out.append(Field(_FIELD_KNOWN[leaf],
                             blob[p:end].decode("latin1", "replace"), value))
            off = end + 1
            while off < len(blob) and 0xF0 < blob[off] <= 0xF3:
                off += 1                          # LF_PAD alignment bytes
        except (struct.error, IndexError):
            break
    return tuple(out)


def _find_record(blob, want):
    """Body of the first record of kind `want` in a symbol substream."""
    off = 0
    while off + 4 <= len(blob):
        length = struct.unpack_from("<H", blob, off)[0]
        if length < 2:
            return None
        if struct.unpack_from("<H", blob, off + 2)[0] == want:
            return blob[off + 4:off + 2 + length]
        off += 2 + length
    return None


def _walk_module_symbols(blob):
    """`ModSymbol`s for one module substream. Unknown kinds are counted."""
    out = []
    off = 0
    while off + 4 <= len(blob):
        length = struct.unpack_from("<H", blob, off)[0]
        if length < 2:
            break
        kind = struct.unpack_from("<H", blob, off + 2)[0]
        body = blob[off + 4:off + 2 + length]
        name = ""
        at = _NAME_AT.get(kind)
        if at is not None and len(body) > at:
            end = body.find(b"\x00", at)
            if end >= 0:
                name = body[at:end].decode("latin1", "replace")
        out.append(ModSymbol(kind, SYMBOL_NAMES.get(kind, "0x%04X" % kind),
                             name))
        off += 2 + length
    return tuple(out)


def _walk_symbols(blob):
    out = []
    off = 0
    n = len(blob)
    while off + 4 <= n:
        length = struct.unpack_from("<H", blob, off)[0]
        if length < 2:
            break
        kind = struct.unpack_from("<H", blob, off + 2)[0]
        body = blob[off + 4:off + 2 + length]
        try:
            if kind == S_PUB32 and len(body) >= 10:
                flags, offset, section = struct.unpack_from("<IIH", body, 0)
                nm = body[10:].split(b"\x00")[0]
                # Bit 1 of the public-symbol flags is `cvpsfFunction`. The
                # format states whether a public is code; deriving it from the
                # section index instead would be an inference.
                out.append(Symbol(nm.decode("latin1", "replace"),
                                  "S_PUB32_FUNC" if flags & 0x2 else "S_PUB32",
                                  section, offset))
            elif kind in (S_GPROC32, S_LPROC32) and len(body) >= 35:
                offset, section = struct.unpack_from("<IH", body, 28)
                nm = body[35:].split(b"\x00")[0]
                out.append(Symbol(nm.decode("latin1", "replace"),
                                  SYMBOL_NAMES[kind], section, offset))
            elif kind in (S_GDATA32, S_LDATA32) and len(body) >= 10:
                offset, section = struct.unpack_from("<IH", body, 4)
                nm = body[10:].split(b"\x00")[0]
                out.append(Symbol(nm.decode("latin1", "replace"),
                                  SYMBOL_NAMES[kind], section, offset))
        except (struct.error, IndexError):
            pass
        off += 2 + length
    return out


def parse(blob, name="<memory>"):
    """`Pdb` for these bytes. Raises `MsfError` when the container is not one."""
    return Pdb(Msf(blob, name))
