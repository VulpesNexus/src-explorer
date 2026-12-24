"""
srcsdk.bin.container — what kind of executable this is, and how to read it.

`core.executable.Executable` is the **one model** the rest of the SDK and the
whole Explorer see: sections, symbols, an entry point, and addressed windows.
This module holds the part that differs per platform — the container format --
and nothing above it is allowed to care which one ran.

    blob -> reader.sniff() -> reader.parse() -> Executable

Before this, `Executable._parse()` *was* the ELF parser, so opening
`default.xbe` produced `"default.xbe: not an ELF"`. That string is a parser
implementation detail and it reached the Explorer's status bar, which is the
defect: **an Xbox executable failing to open is not an ELF problem, it is a
missing reader.** With readers separated, a container the SDK cannot read says
so in terms of the *container*, and adding Xbox support becomes a new reader
rather than a conditional in the GUI.

Readers implement two functions and no state:

    sniff(blob) -> bool      cheap magic test
    parse(blob, name) -> dict with keys the Executable model consumes

`parse` returns a plain dict rather than touching `Executable`, so a reader is
testable on bytes alone and cannot reach back into the model.

Stdlib-only.
"""
import collections
import struct

#: What a reader must return. Missing keys take the model's defaults.
#:
#:  format         a short id shown to nobody, recorded for evidence
#:  container      the family name a *person* would use: ELF, XBE, DOL
#:  machine        architecture id, when the container states one
#:  little_endian  byte order of the loaded image
#:  entry          entry point virtual address
#:  sections       [Section]
#:  windows        [(vaddr, size, file offset)] for addressed content
Parsed = collections.namedtuple(
    "Parsed", "format container machine little_endian entry sections windows")

Section = collections.namedtuple(
    "Section", "name type flags addr off size link entsize")

SHT_PROGBITS = 1
SHT_NOBITS = 8

ELF_MAGIC = b"\x7fELF"
XBE_MAGIC = b"XBEH"
XEX_MAGIC = b"XEX2"


class UnreadableContainer(ValueError):
    """The container was identified but this SDK cannot read it.

    Distinct from "unrecognised" on purpose: *"this is an Xbox 360 XEX and the
    SDK has no reader"* and *"this is not an executable"* are different answers
    and only one of them is a gap in the SDK.
    """


# ------------------------------------------------------------------ ELF -----
def elf_sniff(blob):
    return blob[:4] == ELF_MAGIC


def elf_parse(blob, name="<memory>"):
    """ELF32, either byte order.

    Big-endian was refused until 2026-08-04 with *"not supported yet"*, and the
    witness sweep found the two files it was refusing. The byte order is one
    byte of the header and the rest of the walk is identical, so the refusal
    was costing more than the support does — `DOL` in this same module has
    been big-endian since it was written.
    """
    if len(blob) < 52:
        raise UnreadableContainer("%s: truncated ELF header" % name)
    if blob[4] != 1:
        raise UnreadableContainer("%s: only ELF32 is supported" % name)
    if blob[5] not in (1, 2):
        raise UnreadableContainer("%s: ELF declares byte order %d, which is "
                                  "neither little (1) nor big (2)"
                                  % (name, blob[5]))
    little = (blob[5] == 1)
    e = "<" if little else ">"
    (_typ, machine, _ver, entry, _phoff, shoff, _flags,
     _ehsz, _phes, _phn, shes, shn, shstr) = struct.unpack_from(
        e + "HHIIIIIHHHHHH", blob, 16)
    if shes < 40 or shn == 0 or shoff + shn * shes > len(blob):
        raise UnreadableContainer("%s: ELF section table does not fit the file"
                                  % name)
    raw = [struct.unpack_from(e + "10I", blob, shoff + i * shes)
           for i in range(shn)]
    if shstr >= len(raw):
        raise UnreadableContainer("%s: bad section-header string index" % name)
    so, ss = raw[shstr][4], raw[shstr][5]
    strtab = blob[so:so + ss]
    sections = []
    for r in raw:
        end = strtab.find(b"\0", r[0])
        nm = strtab[r[0]:end].decode("latin1") if end >= 0 else ""
        sections.append(Section(nm, r[1], r[2], r[3], r[4], r[5], r[6], r[9]))
    windows = sorted((s.addr, s.size, s.off) for s in sections
                     if s.type == SHT_PROGBITS and s.addr and s.size)
    return Parsed("elf32-le" if little else "elf32-be", "ELF", machine, little,
                  entry, tuple(sections), windows)


# ------------------------------------------------------------------ XBE -----
#: The Xbox entry point and kernel thunk are XOR-obfuscated with a per-target
#: key. Retail and the two debug kits use different keys, so the right one is
#: the one that yields an address inside the image.
#: 0xE682F45B was labelled "chihiro" until 2026-10-11; it is the Xbox Live beta
#: kit key, and Chihiro's is 0x40B5C16E (see srcsdk.bin.xbe.ENTRY_KEYS).
XBE_ENTRY_KEYS = ((0xA8FC57AB, "retail"), (0x94859D4B, "debug"),
                  (0xE682F45B, "beta"), (0x40B5C16E, "chihiro"))


def xbe_sniff(blob):
    return blob[:4] == XBE_MAGIC


def xbe_parse(blob, name="<memory>"):
    """Xbox executable. Sections carry virtual address, size and raw offset.

    The XBE section table is richer than ELF's for our purpose — every entry
    is addressed and backed — so the window list is exact rather than filtered
    by section type.
    """
    if len(blob) < 0x184:
        raise UnreadableContainer("%s: truncated XBE header" % name)
    base = struct.unpack_from("<I", blob, 0x104)[0]
    entry_raw = struct.unpack_from("<I", blob, 0x128)[0]
    n_sections, sec_ptr = struct.unpack_from("<II", blob, 0x11C)

    entry = 0
    for key, _which in XBE_ENTRY_KEYS:
        candidate = entry_raw ^ key
        if base <= candidate < base + len(blob) * 4:
            entry = candidate
            break

    sections = []
    windows = []
    off = sec_ptr - base if sec_ptr >= base else 0
    for i in range(min(n_sections, 512)):
        rec = off + i * 0x38
        if rec + 0x38 > len(blob):
            break
        (flags, vaddr, vsize, raw_addr, raw_size,
         name_addr) = struct.unpack_from("<IIIIII", blob, rec)
        label = _xbe_string(blob, name_addr, base) or ".section%d" % i
        sections.append(Section(label, SHT_PROGBITS, flags, vaddr, raw_addr,
                                raw_size, 0, 0))
        if vaddr and raw_size:
            windows.append((vaddr, raw_size, raw_addr))
    if not sections:
        raise UnreadableContainer("%s: XBE declares no sections" % name)
    return Parsed("xbe", "XBE", None, True, entry, tuple(sections),
                  sorted(windows))


def _xbe_string(blob, addr, base):
    if not addr or addr < base:
        return ""
    off = addr - base
    end = blob.find(b"\0", off)
    if off >= len(blob) or end < 0 or end - off > 64:
        return ""
    return blob[off:end].decode("latin1", "replace")


# ------------------------------------------------------------------ DOL -----
#: A GameCube DOL has a fixed table: 7 text sections then 11 data sections,
#: each with an offset, an address and a size, then BSS and the entry point.
#: **Big-endian**, which is why the model had to stop assuming little.
DOL_TEXT, DOL_DATA = 7, 11


def dol_sniff(blob):
    """A DOL has no magic. It is identified by its header being consistent.

    That is weaker than a magic number and is treated as such: the check
    requires a plausible entry point, at least one sized section, and every
    declared section to fit inside the file. A file that passes all three and
    is not a DOL would have to be constructed deliberately.
    """
    if len(blob) < 0x100:
        return False
    try:
        offsets = struct.unpack_from(">18I", blob, 0)
        addrs = struct.unpack_from(">18I", blob, 0x48)
        sizes = struct.unpack_from(">18I", blob, 0x90)
        entry = struct.unpack_from(">I", blob, 0xE0)[0]
    except struct.error:
        return False
    if not (0x80000000 <= entry < 0x81800000):
        return False
    sized = 0
    for off, addr, size in zip(offsets, addrs, sizes):
        if not size:
            continue
        sized += 1
        if off + size > len(blob) or not (0x80000000 <= addr < 0x81800000):
            return False
    return sized > 0


def dol_parse(blob, name="<memory>"):
    offsets = struct.unpack_from(">18I", blob, 0)
    addrs = struct.unpack_from(">18I", blob, 0x48)
    sizes = struct.unpack_from(">18I", blob, 0x90)
    bss_addr, bss_size = struct.unpack_from(">II", blob, 0xD8)
    entry = struct.unpack_from(">I", blob, 0xE0)[0]

    sections, windows = [], []
    for i, (off, addr, size) in enumerate(zip(offsets, addrs, sizes)):
        if not size:
            continue
        label = (".text%d" % i) if i < DOL_TEXT else (".data%d" % (i - DOL_TEXT))
        sections.append(Section(label, SHT_PROGBITS, 0, addr, off, size, 0, 0))
        windows.append((addr, size, off))
    if bss_size:
        sections.append(Section(".bss", SHT_NOBITS, 0, bss_addr, 0, bss_size,
                                0, 0))
    if not windows:
        raise UnreadableContainer("%s: DOL declares no loadable section" % name)
    return Parsed("dol", "DOL", None, False, entry, tuple(sections),
                  sorted(windows))


# ------------------------------------------------------------------- PE -----
def pe_sniff(blob):
    from . import pe
    return pe.sniff(blob)


def _from_pe(image, fmt, container, name):
    """`Parsed` from a walked PE. Shared by the loose-`.pe` and XEX paths.

    Both produce the same object and must not describe it differently, so the
    conversion lives here once rather than in each caller.
    """
    sections = tuple(
        Section(s.name, SHT_NOBITS if not s.raw_size else SHT_PROGBITS,
                s.flags, image.image_base + s.vaddr, image._base_of(s),
                s.raw_size, 0, 0)
        for s in image.sections)
    windows = image.windows()
    if not windows:
        raise UnreadableContainer("%s: PE declares no backed section" % name)
    return Parsed(fmt, container, image.machine, image.little_endian,
                  image.image_base + image.entry, sections, windows)


def pe_parse(blob, name="<memory>"):
    """A loose PE. `B4Extern.pe` ships beside the Revenge Xbox 360 PDB.

    It is **not** the unpacked `default.xex` from the same folder — 0 of 17
    sections match and the timestamps differ by six days — so it has to be
    readable in its own right rather than treated as a duplicate.
    """
    from . import pe
    try:
        image = pe.parse(blob, name)
    except pe.PeError as exc:
        raise UnreadableContainer(str(exc))
    return _from_pe(image, "pe32", "PE", name)


# ------------------------------------------------------------------ XEX -----
def xex_sniff(blob):
    return blob[:4] == XEX_MAGIC


def xex_parse(blob, name="<memory>"):
    """Xbox 360. Unwrapped to the PE inside it — see `bin.xex`.

    This used to raise, with the note that reading a XEX was *"a real piece of
    work"*. That was an unmeasured estimate: every XEX in this corpus is
    AES-128-CBC over **basic** block compression, not LZX, and the reader is
    small. A XEX whose payload genuinely cannot be rebuilt still raises — but
    now the message says **which stage refused and why**, instead of announcing
    a missing reader that exists.
    """
    from . import xex
    image = xex.parse(blob, name)
    if not image.readable:
        raise UnreadableContainer(
            "%s: Xbox 360 XEX (%s, %s) -- %s"
            % (name, image.encryption_name, image.compression_name,
               image.refusal))
    return _from_pe(image.image, "xex2", "XEX", name)


# -------------------------------------------------------------- registry ----
Reader = collections.namedtuple("Reader", "name container sniff parse")

#: Order matters only where a sniff is weak. DOL is last because it has no
#: magic number and is recognized structurally. PE sits above DOL for the same
#: reason — its sniff checks three things, but a DOL is checked structurally
#: and a mis-ordered pair would let the weaker test win.
READERS = (
    Reader("elf", "ELF", elf_sniff, elf_parse),
    Reader("xbe", "XBE", xbe_sniff, xbe_parse),
    Reader("xex", "XEX", xex_sniff, xex_parse),
    Reader("pe", "PE", pe_sniff, pe_parse),
    Reader("dol", "DOL", dol_sniff, dol_parse),
)


def identify(blob):
    """The `Reader` for these bytes, or None. Never raises."""
    for reader in READERS:
        try:
            if reader.sniff(blob):
                return reader
        except Exception:                                    # noqa: BLE001
            continue
    return None


def parse(blob, name="<memory>"):
    """`Parsed` for any container the SDK reads.

    Raises `UnreadableContainer` with a message naming **the container**, never
    a format the file was never claiming to be.
    """
    reader = identify(blob)
    if reader is None:
        raise UnreadableContainer(
            "%s: not an executable container the SDK recognizes (looked for "
            "%s)" % (name, ", ".join(r.container for r in READERS)))
    return reader.parse(blob, name)


def containers():
    """Every container the SDK can identify, alphabetically by display name."""
    return tuple(sorted({r.container for r in READERS}))
