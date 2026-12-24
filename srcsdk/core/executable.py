"""
srcsdk.core.executable — one loadable image, however it was built.

The project grew five independent ELF readers — `archaeology/b2img.Img`,
`retail/image.Image`, `retail/globals.Image`, `archaeology/nodwarf/wb.Elf` and
`archaeology/ecology.Img` — each re-deriving the same section walk because each
needed one thing the others did not expose. This is the superset, so the sixth
title does not add a sixth reader.

What it deliberately does NOT expose is a "which section is this address in?"
query. Retail PS2 images have no usable section table — one unnamed PROGBITS
blob, `.comment`, `.reginfo` — so any code built on section names works on the
prototypes and fails on the builds players actually run. The address-space view
is load windows plus a *structurally derived* code region.

Everything here is derived from the bytes. Nothing is configured.

Stdlib-only.
"""
import bisect
import collections
import hashlib
import os
import struct

# ELF section types we care about
SHT_SYMTAB = 2
SHT_STRTAB = 3
SHT_NOBITS = 8
SHT_REL = 9

STT = {0: "NOTYPE", 1: "OBJECT", 2: "FUNC", 3: "SECTION", 4: "FILE"}
STB = {0: "LOCAL", 1: "GLOBAL", 2: "WEAK"}

#: CodeWarrior emits DWARF 1 into singular `.debug`/`.line`; GCC/SN emit neither.
#: Sections that carry type-bearing debug information, in the order a reader
#: should prefer them.
#:
#: `.mdebug` and `.stab` were missing, and the consequence reached the screen:
#: Burnout Revenge's 108 MB prototype — 103.6 MB of which is one `.mdebug`
#: section holding 2,135 declared structures — displayed **"debug info: no"** on
#: its own executable card, beside a Workbench index listing 3,197 types read out
#: of that very section. A wrong fact with a correct-looking provenance is the
#: one thing this Explorer must not print.
_DEBUG_SECTIONS = (".debug", ".line", ".mdebug", ".stab", ".stabstr")

#: Which of them this image actually has, for a card that wants to say *which*
#: rather than only *whether*. `.debug` is DWARF-1 (Burnout 1 and 2); `.mdebug`
#: is MIPS third-eye/STABS (Burnout Revenge, Dominator, NFS Most Wanted).
_DEBUG_SECTION_NAMES = {
    ".debug": "DWARF-1",
    ".line": "DWARF-1 line numbers",
    ".mdebug": "MIPS .mdebug (STABS)",
    ".stab": "STABS",
    ".stabstr": "STABS strings",
}


#: One definition, in the reader layer, re-exported here because half the SDK
#: imports it from this module. Two namedtuples with the same fields are two
#: types, and an `isinstance` check somewhere would eventually notice.
from ..bin.container import Section, SHT_PROGBITS as _SHT_PROGBITS


class Symbol(object):
    __slots__ = ("name", "addr", "size", "type", "bind", "shndx")

    def __init__(self, name, addr, size, type_, bind, shndx):
        self.name, self.addr, self.size = name, addr, size
        self.type, self.bind, self.shndx = type_, bind, shndx

    def __repr__(self):
        return "<%s %s 0x%08X+%d>" % (self.type, self.name, self.addr, self.size)


Reloc = collections.namedtuple("Reloc", "offset symbol type")


class NotAnExecutable(ValueError):
    pass


class Executable(object):
    """A loaded executable image.

    Construct with `Executable.load(path)`, or `Executable(blob, name)` when the
    bytes came from somewhere other than the filesystem (an ISO, a fixture).
    """

    # -- construction -----------------------------------------------------
    def __init__(self, blob, name="<memory>", path=None):
        self.data = blob
        self.name = name
        self.path = path
        self.format = None
        self.container = ""
        self.machine = None
        self.little_endian = True
        self.entry = 0
        self.sections = ()
        self._by_name = {}
        self._windows = []          # sorted [(addr, size, off)]
        self._starts = []
        self._symbols = None        # lazy
        self._relocs = None         # lazy
        self._words = {}            # window index → tuple of u32
        self._parse()

    @classmethod
    def load(cls, path):
        with open(path, "rb") as fh:
            return cls(fh.read(), os.path.basename(path), path)

    def _parse(self):
        """Fill the model from whichever container reader claims these bytes.

        **This method used to be the ELF parser.** That is why opening
        `default.xbe` produced `"default.xbe: not an ELF"` — a sentence about a
        format the file never claimed to be, written by the only parser the
        model had. Container knowledge now lives in `bin.container`; this method
        knows that executables have sections and windows, and nothing about how
        any particular platform spells them.
        """
        from ..bin import container
        try:
            parsed = container.parse(self.data, self.name)
        except container.UnreadableContainer as exc:
            raise NotAnExecutable(str(exc))
        self.format = parsed.format
        self.container = parsed.container
        self.machine = parsed.machine
        self.little_endian = parsed.little_endian
        self.entry = parsed.entry
        self.sections = parsed.sections
        for sec in self.sections:
            # A name may repeat (retail has an unnamed PROGBITS); first wins.
            self._by_name.setdefault(sec.name, sec)
        self._windows = sorted(parsed.windows)
        self._starts = [w[0] for w in self._windows]
        if not self._windows:
            raise NotAnExecutable("%s: no addressed content" % self.name)

    # -- identity ---------------------------------------------------------
    @property
    def sha1(self):
        return hashlib.sha1(self.data).hexdigest()

    @property
    def image_sha1(self):
        """Hash of the loadable content only — stable across header churn."""
        h = hashlib.sha1()
        for a, n, o in self._windows:
            h.update(self.data[o:o + n])
        return h.hexdigest()

    def section(self, name):
        return self._by_name.get(name)

    def section_bytes(self, name):
        s = self.section(name)
        if not s or not s.size:
            return b""
        if s.type == SHT_NOBITS:
            return b""
        return self.data[s.off:s.off + s.size]

    # -- derived toolchain facts (measured, never declared) ---------------
    @property
    def comment(self):
        b = self.section_bytes(".comment")
        return b.split(b"\0")[0].decode("latin1") if b else ""

    @property
    def toolchain(self):
        """Best-effort toolchain id from the compiler stamp."""
        c = self.comment
        if "MW MIPS C Compiler" in c:
            return "codewarrior-mips"
        if "GCC" in c or "GNU" in c:
            return "gcc"
        return "unknown"

    @property
    def has_debug_info(self):
        return bool(self.debug_formats())

    def debug_formats(self):
        """[(section, what it is)] for every debug section present.

        `has_debug_info` answers *whether*; this answers *which*, because "DWARF-1"
        and "MIPS .mdebug (STABS)" are read by different parsers and a user
        deciding what a build is worth needs to know which one applies.
        """
        out = []
        for n in _DEBUG_SECTIONS:
            s = self.section(n)
            if s and s.size:
                out.append((n, _DEBUG_SECTION_NAMES.get(n, n)))
        return out

    @property
    def has_symbols(self):
        s = self.section(".symtab")
        return bool(s and s.size)

    @property
    def has_relocations(self):
        return any(s.type == SHT_REL and s.size for s in self.sections)

    # -- address space ----------------------------------------------------
    @property
    def load_windows(self):
        return tuple(self._windows)

    @property
    def base(self):
        return self._windows[0][0]

    @property
    def limit(self):
        a, n, _o = self._windows[-1]
        return a + n

    def _window(self, va):
        i = bisect.bisect_right(self._starts, va) - 1
        if i < 0:
            return None
        a, n, o = self._windows[i]
        return (a, n, o) if va < a + n else None

    def contains(self, va, n=1):
        w = self._window(va)
        return bool(w) and (va + n) <= (w[0] + w[1])

    def read(self, va, n):
        w = self._window(va)
        if not w or va + n > w[0] + w[1]:
            raise KeyError("0x%08X+%d not mapped in %s" % (va, n, self.name))
        o = w[2] + (va - w[0])
        return self.data[o:o + n]

    def word(self, va):
        """u32 at `va`, or None when unmapped — callers scan freely."""
        w = self._window(va)
        if not w or va + 4 > w[0] + w[1]:
            return None
        o = w[2] + (va - w[0])
        return struct.unpack_from("<I", self.data, o)[0]

    def words(self, lo=None, hi=None):
        """Instruction words over [lo, hi), defaulting to the largest window.

        Returned as a tuple so callers may index and slice cheaply; the per
        window decode is cached because every structural pass wants it.
        """
        if lo is None:
            a, n, _o = self.text_window
            lo, hi = a, a + n
        if hi is None:
            w = self._window(lo)
            hi = w[0] + w[1] if w else lo
        w = self._window(lo)
        if not w:
            return ()
        key = w[0]
        if key not in self._words:
            self._words[key] = struct.unpack_from(
                "<%dI" % (w[1] // 4), self.data, w[2])
        buf = self._words[key]
        a = (lo - w[0]) // 4
        b = min(len(buf), (min(hi, w[0] + w[1]) - w[0]) // 4)
        if a == 0 and b == len(buf):
            return buf                      # whole window: hand back the cache
        return buf[a:b] if b > a else ()

    @property
    def text_window(self):
        """The largest addressed PROGBITS window — code plus interleaved rodata.

        Retail images have exactly one; the prototypes' `main` is also the
        largest. Named `text_window` rather than `.text` because no such section
        exists in a shipped build.
        """
        return max(self._windows, key=lambda w: w[1])

    # -- symbols ----------------------------------------------------------
    @property
    def symbols(self):
        if self._symbols is None:
            self._symbols = self._read_symbols()
        return self._symbols

    def _read_symbols(self):
        st = self.section(".symtab")
        if not st or not st.size:
            return ()
        strs = self.sections[st.link] if st.link < len(self.sections) else None
        sb = self.data[strs.off:strs.off + strs.size] if strs else b""
        out = []
        for i in range(st.size // 16):
            nm, val, sz, info, _o, shndx = struct.unpack_from(
                "<IIIBBH", self.data, st.off + i * 16)
            end = sb.find(b"\0", nm)
            name = sb[nm:end].decode("latin1") if end >= 0 else ""
            out.append(Symbol(name, val, sz, STT.get(info & 0xF, str(info & 0xF)),
                              STB.get(info >> 4, str(info >> 4)), shndx))
        return tuple(out)

    def symbols_of(self, type_):
        return tuple(s for s in self.symbols if s.type == type_)

    def symbol(self, name):
        for s in self.symbols:
            if s.name == name:
                return s
        return None

    def symbol_at(self, addr):
        """Symbols starting exactly at `addr`."""
        return tuple(s for s in self.symbols if s.addr == addr)

    def address_of(self, *names):
        for n in names:
            s = self.symbol(n)
            if s is not None:
                return s.addr
        return None

    # -- relocations ------------------------------------------------------
    @property
    def relocations(self):
        """Every SHT_REL entry, symbol-attributed. Empty when stripped."""
        if self._relocs is None:
            out = []
            for s in self.sections:
                if s.type != SHT_REL or not s.size:
                    continue
                for i in range(s.size // 8):
                    off, info = struct.unpack_from("<II", self.data, s.off + i * 8)
                    out.append(Reloc(off, info >> 8, info & 0xFF))
            self._relocs = tuple(out)
        return self._relocs

    def __repr__(self):
        return ("<Executable %s %s entry=0x%08X windows=%d sym=%s dbg=%s rel=%s>"
                % (self.name, self.toolchain, self.entry, len(self._windows),
                   self.has_symbols, self.has_debug_info, self.has_relocations))


def load(path):
    return Executable.load(path)


def image_digest(path):
    """sha1 of a file's loadable content, without holding the file in memory.

    Identification compares an opened image against every build a profile
    declares, so this reads section headers and then only the addressed
    PROGBITS ranges. A Burnout 1 debug build is 30 MB on disk but 2.2 MB
    loadable, and only the 2.2 MB is hashed.

    Returns None when the file is not an ELF32 we can read — a caller
    identifying an arbitrary dropped file must not get an exception.
    """
    try:
        with open(path, "rb") as fh:
            head = fh.read(52)
            if len(head) < 52 or head[:4] != b"\x7fELF" or head[4] != 1 \
                    or head[5] != 1:
                return None
            shoff = struct.unpack_from("<I", head, 32)[0]
            shes, shn = struct.unpack_from("<HH", head, 46)
            if not shn or shes < 40:
                return None
            fh.seek(shoff)
            table = fh.read(shes * shn)
            if len(table) < shes * shn:
                return None
            windows = []
            for i in range(shn):
                r = struct.unpack_from("<10I", table, i * shes)
                if r[1] == _SHT_PROGBITS and r[3] and r[5]:
                    windows.append((r[3], r[4], r[5]))
            if not windows:
                return None
            windows.sort()
            h = hashlib.sha1()
            for _addr, off, size in windows:
                fh.seek(off)
                remaining = size
                while remaining > 0:
                    chunk = fh.read(min(1 << 20, remaining))
                    if not chunk:
                        break
                    h.update(chunk)
                    remaining -= len(chunk)
            return h.hexdigest()
    except (OSError, struct.error):
        return None
