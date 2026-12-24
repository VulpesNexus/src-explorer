"""
srcsdk.bin.xbe — the Xbox executable, read in full.

`bin.container.xbe_parse` reads what every container reader must read: the
section table and the addressed windows. That is the right amount for identity
(`core.program`) and the wrong amount for archaeology. **Everything a
development build says about itself lives in the parts `container` skips** --
the certificate, the library-version table, the kernel thunk, the two debug
name fields and the linker's CodeView record.

This module reads those. It does not replace `container`; it composes with it,
and `parse()` returns the same section geometry so the two never disagree.

The layout, and the two traps in it
-----------------------------------
An XBE is a PE that `imagebld` rewrote: a 0x178-byte header, a 256-byte digital
signature inside it, a certificate, a section table of 0x38-byte entries, and
the PE image body unchanged behind them.

**Trap 1 — two different XOR keys.** The entry point (`0x128`) and the kernel
thunk (`0x158`) are both obfuscated, and *they do not share a key*. Using the
entry-point key on the thunk yields an address that is plausibly inside the
image and completely wrong, so the import list comes out as garbage ordinals
rather than as an error. Both key sets are below, and each field is de-obfuscated
with its own; the chosen key is reported, because **which key works is
evidence** — the same reasoning `bin.xex` applies to its session key.

**Trap 2 — a virtual address is not a file offset.** Everything the header
points at is given as a virtual address, and only the header region itself is
mapped identically. The section table, the debug strings and the certificate all
live below `size_headers` and resolve by subtracting the base; **the kernel
thunk does not** — it sits in `.rdata`, whose file offset and virtual address
differ by tens of kilobytes. Subtracting the base there yields an offset that is
inside the file, reads as zero, and reports an image with no imports at all.
`_va_to_off` consults the section table first and falls back to the identity map
only inside the headers.

**Trap 3 — the section digest is not a plain SHA-1.** Each section header
carries 20 bytes at `+0x24`, and it is `SHA1(u32 length || body)` — the
length-prefixed variant the Xbox kernel's `XcSHA*` uses. Hashing the body alone
disagrees with every section of every image in the corpus, which looks like
tampering and is really a missing four bytes. `Section.digest_ok` compares the
linker's claim against the bytes present; a genuine mismatch is a fact about the
file rather than a parse failure — an image whose certificate was rewritten by
hand keeps its old section digests and they still verify, because the
certificate is not in any section.

What this reader will not do
----------------------------
Disassemble x86, or resolve a PDB. It answers *what is this, what was it built
from, what does it import, and what did the linker leave behind* — the same
brief as `bin.pe`.

Stdlib-only.
"""
import collections
import hashlib
import os
import re
import struct

__all__ = ["sniff", "parse", "XbeError", "XbeImage", "Section", "Library",
           "Certificate", "CodeView", "kernel_export_names",
           "ENTRY_KEYS", "THUNK_KEYS", "INIT_FLAGS", "MEDIA_FLAGS",
           "REGION_FLAGS"]

XBE_MAGIC = b"XBEH"

#: The entry point at `0x128`, XOR-obfuscated. Which key yields an address
#: inside the image names the kernel family the image was built for.
#: Correction 2026-10-11 (external-recompilation harvest, lane b2-exec, C1/C2):
#: 0xE682F45B / 0x46437DCD were labelled "chihiro" here; they are the Xbox Live
#: *beta* kit keys (timftw21/burnout2-recompilation facts.json "beta"; ImHex
#: xbeh.hexpat "beta"; idaxex xbe_keys.hpp kXbeXor*_XBLBeta). Sega Chihiro's
#: keys are 0x40B5C16E / 0x2290059D (Cxbx-Reloaded Xbe.h XOR_EP/KT_CHIHIRO).
#: No held XBE (90 checked) uses either pair, so no corpus verdict changes.
ENTRY_KEYS = ((0xA8FC57AB, "retail"), (0x94859D4B, "debug"),
              (0xE682F45B, "beta"), (0x40B5C16E, "chihiro"))

#: The kernel thunk at `0x158`, XOR-obfuscated with a **different** constant.
#: Sharing the entry-point key here is the single easiest way to produce a
#: confident, wrong import list.
THUNK_KEYS = ((0x5B6D40B6, "retail"), (0xEFB1F152, "debug"),
              (0x46437DCD, "beta"), (0x2290059D, "chihiro"))

#: XBE header `0x124`. Bit 2 is the one that matters to archaeology: an image
#: that limits itself to 64 MB is asking for the *retail* memory map on a
#: development kit that has 128 MB.
INIT_FLAGS = ((0x00000001, "MountUtilityDrive"),
              (0x00000002, "FormatUtilityDrive"),
              (0x00000004, "Limit64MB"),
              (0x00000008, "DontSetupHarddisk"))

MEDIA_FLAGS = ((0x00000001, "HARD_DISK"), (0x00000002, "DVD_X2"),
               (0x00000004, "DVD_CD"), (0x00000008, "CD"),
               (0x00000010, "DVD_5_RO"), (0x00000020, "DVD_9_RO"),
               (0x00000040, "DVD_5_RW"), (0x00000080, "DVD_9_RW"),
               (0x00000100, "DONGLE"), (0x00000200, "MEDIA_BOARD"),
               (0x40000000, "NONSECURE_HARD_DISK"),
               (0x80000000, "NONSECURE_MODE"))

REGION_FLAGS = ((0x00000001, "NA"), (0x00000002, "JAPAN"),
                (0x00000004, "REST_OF_WORLD"), (0x80000000, "MANUFACTURING"))

#: Section header `+0x00`.
SECTION_FLAGS = ((0x00000001, "WRITABLE"), (0x00000002, "PRELOAD"),
                 (0x00000004, "EXECUTABLE"), (0x00000008, "INSERTED_FILE"),
                 (0x00000010, "HEAD_PAGE_RO"), (0x00000020, "TAIL_PAGE_RO"))

#: Library-version flags word `+0x0E`. The low 13 bits are the QFE number; bit
#: 15 is set on a **debug** library. `XAPILIBD` vs `XAPILIB` says the same thing
#: in the name, and the corpus contains both spellings, so both are read.
LIB_DEBUG_BIT = 0x8000

_PRINTABLE = re.compile(rb"[\x20-\x7e]{4,}")


class XbeError(ValueError):
    """These bytes are not a readable XBE."""


Library = collections.namedtuple(
    "Library", "name major minor build qfe approved debug")

CodeView = collections.namedtuple(
    "CodeView", "kind offset guid age path")


class Section(object):
    """One entry of the XBE section table, with its declared and actual digest."""

    __slots__ = ("index", "name", "flags", "vaddr", "vsize", "raw", "size",
                 "declared_digest", "actual_digest")

    def __init__(self, index, name, flags, vaddr, vsize, raw, size,
                 declared_digest, actual_digest):
        self.index = index
        self.name = name
        self.flags = flags
        self.vaddr = vaddr
        self.vsize = vsize
        self.raw = raw
        self.size = size
        self.declared_digest = declared_digest
        self.actual_digest = actual_digest

    @property
    def flag_names(self):
        return tuple(n for bit, n in SECTION_FLAGS if self.flags & bit)

    @property
    def digest_ok(self):
        """Whether the linker's SHA-1 still describes the bytes present.

        `None` when the header declares no digest (a zero field), which some
        early XDK builds do — absence is not disagreement.
        """
        if not self.declared_digest or self.declared_digest == "00" * 20:
            return None
        return self.declared_digest == self.actual_digest

    def __repr__(self):
        return "<Section %s va=%08X size=%d>" % (self.name, self.vaddr,
                                                 self.size)


class Certificate(object):
    """The XBE certificate: who this image claims to be, and to which kernel."""

    __slots__ = ("offset", "size", "timedate", "title_id", "title_name",
                 "alt_title_ids", "media", "region", "ratings", "disk_number",
                 "version", "lan_key", "signature_key", "alt_signature_keys")

    def __init__(self, **kw):
        for k in self.__slots__:
            setattr(self, k, kw.get(k))

    @property
    def catalogue(self):
        """`AC-025` — the publisher catalog number the title id spells.

        The Xbox title id is two ASCII publisher letters followed by a 16-bit
        number. That is not a convention this project invented: it is checked
        against every Xbox and Xbox 360 build in the corpus in
        `CORPUS_IDENTITY_ARCHITECTURE_FINAL.md` and it held 19/19. Returns
        `""` when the high half is not two printable letters, which is what a
        devkit placeholder (`02782BF6`) and an unset field (`00000000`) both
        look like.
        """
        tid = self.title_id or 0
        hi = bytes(((tid >> 24) & 0xFF, (tid >> 16) & 0xFF))
        if not re.match(rb"^[A-Z]{2}$", hi):
            return ""
        return "%s-%03d" % (hi.decode("ascii"), tid & 0xFFFF)

    @property
    def media_names(self):
        return tuple(n for bit, n in MEDIA_FLAGS if (self.media or 0) & bit)

    @property
    def region_names(self):
        return tuple(n for bit, n in REGION_FLAGS if (self.region or 0) & bit)

    @property
    def is_test_key(self):
        """Whether the signature key is the XDK's `TESTTESTTESTTEST` placeholder."""
        return self.signature_key == b"TESTTESTTESTTEST".hex()


class XbeImage(object):
    """A parsed XBE. Every field is read from the file; none is inferred."""

    __slots__ = ("name", "size", "base", "size_headers", "size_image",
                 "timedate", "init_flags", "entry", "entry_key",
                 "thunk", "thunk_key", "tls", "pe_base", "pe_size",
                 "pe_checksum", "pe_timedate", "debug_path", "debug_filename",
                 "debug_unicode_filename", "sections", "libraries",
                 "kernel_library", "xapi_library", "ordinals", "certificate",
                 "logo_size", "signature", "codeview")

    def __init__(self, **kw):
        for k in self.__slots__:
            setattr(self, k, kw.get(k))

    # -- derived -----------------------------------------------------------
    @property
    def init_flag_names(self):
        return tuple(n for bit, n in INIT_FLAGS if (self.init_flags or 0) & bit)

    @property
    def limits_to_64mb(self):
        return bool((self.init_flags or 0) & 0x00000004)

    @property
    def configuration(self):
        """`"Debug"`, `"Release with Debug"`, `"Release"` or `""`.

        Read from the **build system's own directory name**, which every XBE
        carries in its debug path as `<project>___<configuration>`. That is a
        statement by the toolchain rather than a guess from a filename, which
        is the whole reason this field is worth having: on the 2003-03-28
        Burnout 2 carrier two files named `b2_xbox` and `default` both declare
        `b2_xbox___Xbox_Debug`, and their filenames say neither.
        """
        path = (self.debug_path or "").replace("/", "\\")
        m = re.search(r"___([A-Za-z0-9_]+)\\", path + "\\")
        if not m:
            return ""
        token = m.group(1).lower()
        for needle, label in (("release_with_debug", "Release with Debug"),
                              ("release_no_ltcg", "Release"),
                              ("debug", "Debug"),
                              ("release", "Release")):
            if needle in token:
                return label
        return m.group(1)

    @property
    def source_root(self):
        """The build tree the linker ran in — `d:\\projects\\...`, `O:\\...`.

        The prefix up to the project directory, which is what moves when a
        studio reorganizes and is therefore datable evidence in its own right.
        """
        path = (self.debug_path or "").replace("/", "\\")
        cut = path.lower().find("___")
        if cut < 0:
            return os.path.dirname(path)
        return os.path.dirname(path[:cut])

    @property
    def debug_libraries(self):
        return tuple(l for l in (self.libraries or ()) if l.debug)

    @property
    def section(self):
        return {s.name: s for s in (self.sections or ())}

    def section_at(self, vaddr):
        """The section containing a virtual address, or `None`."""
        for s in (self.sections or ()):
            if s.vaddr <= vaddr < s.vaddr + max(s.vsize, s.size):
                return s
        return None

    def section_of_offset(self, off):
        """The section containing a **file** offset, or `None`."""
        for s in (self.sections or ()):
            if s.raw <= off < s.raw + s.size:
                return s
        return None

    def offset_to_vaddr(self, off):
        s = self.section_of_offset(off)
        return None if s is None else s.vaddr + (off - s.raw)

    def __repr__(self):
        return "<XbeImage %s %d section(s) %s>" % (
            self.name, len(self.sections or ()),
            (self.certificate.title_name if self.certificate else ""))


# ---------------------------------------------------------------- reading --
def sniff(blob):
    return blob[:4] == XBE_MAGIC


def _u32(blob, off):
    return struct.unpack_from("<I", blob, off)[0]


def _va_to_off(vaddr, base, size_headers, recs):
    """Virtual address → file offset, or `None`.

    `recs` is `[(flags, vaddr, vsize, raw, size, name_addr)]` straight from the
    section table, so this works during parsing, before `Section` objects exist.
    """
    if not vaddr or vaddr < base:
        return None
    for _f, sva, svsize, sraw, ssize, _n in recs:
        if sva <= vaddr < sva + max(svsize, ssize):
            off = sraw + (vaddr - sva)
            return off if off >= 0 else None
    rel = vaddr - base
    return rel if rel < max(size_headers, 0x1000) else None


def _cstr(blob, off, limit=512):
    """A NUL-terminated Latin-1 string at a **file offset**, or `""`."""
    if off is None or off < 0 or off >= len(blob):
        return ""
    end = blob.find(b"\x00", off)
    if end < 0 or end - off > limit:
        return ""
    return blob[off:end].decode("latin1", "replace")


def _wstr(blob, off, n):
    raw = blob[off:off + n * 2]
    try:
        text = raw.decode("utf-16-le", "replace")
    except Exception:                                        # noqa: BLE001
        return ""
    return text.split("\x00")[0]


def _deobfuscate(raw, keys, base, limit):
    """`(value, key_name)` — the key whose result lands inside the image.

    Returns `(raw, "")` when no key does. That is a real outcome on a truncated
    or hand-edited image and it must not be silently turned into an address.
    """
    for key, which in keys:
        candidate = raw ^ key
        if base <= candidate < base + limit:
            return candidate, which
    return raw, ""


def _certificate(blob, off):
    if off is None or off + 0x1D0 > len(blob):
        return None
    size, timedate, title_id = struct.unpack_from("<III", blob, off)
    alt = struct.unpack_from("<16I", blob, off + 0x5C)
    media, region, ratings, disk, version = struct.unpack_from(
        "<5I", blob, off + 0x9C)
    return Certificate(
        offset=off, size=size, timedate=timedate, title_id=title_id,
        title_name=_wstr(blob, off + 0x0C, 40),
        alt_title_ids=tuple(a for a in alt if a),
        media=media, region=region, ratings=ratings, disk_number=disk,
        version=version,
        lan_key=blob[off + 0xB0:off + 0xC0].hex(),
        signature_key=blob[off + 0xC0:off + 0xD0].hex(),
        alt_signature_keys=tuple(
            blob[off + 0xD0 + i * 16:off + 0xE0 + i * 16].hex()
            for i in range(16)))


def _libraries(blob, off, count):
    out = []
    if off is None:
        return tuple(out)
    for i in range(min(count, 64)):
        rec = off + i * 0x10
        if rec + 0x10 > len(blob):
            break
        name = blob[rec:rec + 8].rstrip(b"\x00").decode("latin1", "replace")
        major, minor, build, flags = struct.unpack_from("<4H", blob, rec + 8)
        out.append(Library(name, major, minor, build, flags & 0x1FFF,
                           bool(flags & 0x4000), bool(flags & LIB_DEBUG_BIT)))
    return tuple(out)


def _ordinals(blob, off, limit=1024):
    """Kernel imports, as a sorted tuple of ordinals.

    The thunk is a NUL-terminated array of dwords; an entry with the high bit
    set is an ordinal import, and every Xbox kernel import is one — the kernel
    exports no names.
    """
    if off is None:
        return ()
    out = []
    for i in range(limit):
        p = off + i * 4
        if p + 4 > len(blob):
            break
        v = _u32(blob, p)
        if v == 0:
            break
        if v & 0x80000000:
            out.append(v & 0x7FFFFFFF)
    return tuple(sorted(set(out)))


def _codeview(blob):
    """The linker's CodeView record, or `None`.

    `NB10` (PDB 2.0, VC6-era) is `sig, offset, signature:u32, age:u32, path`.
    `RSDS` (PDB 7.0) is `sig, guid:16, age:u32, path`. Both end in a
    NUL-terminated path. **The `signature`/`guid` plus `age` is the key a PDB
    must match**, so it is the one field here worth more than the path: a
    filename can be guessed, a GUID cannot.

    Located by scanning rather than by a debug-directory pointer, because an
    XBE has no PE debug directory to point with — `imagebld` drops it and
    leaves the record itself in place.
    """
    for m in re.finditer(rb"NB10|RSDS", blob):
        off = m.start()
        if m.group(0) == b"NB10":
            if off + 16 > len(blob):
                continue
            _o, sig, age = struct.unpack_from("<III", blob, off + 4)
            guid = "%08X" % sig
            path_off = off + 16
        else:
            if off + 24 > len(blob):
                continue
            d1, d2, d3 = struct.unpack_from("<IHH", blob, off + 4)
            rest = blob[off + 12:off + 20]
            age = _u32(blob, off + 20)
            guid = "%08X-%04X-%04X-%s-%s" % (
                d1, d2, d3, rest[:2].hex().upper(), rest[2:].hex().upper())
            path_off = off + 24
        end = blob.find(b"\x00", path_off)
        if end < 0 or end - path_off > 260:
            continue
        path = blob[path_off:end].decode("latin1", "replace")
        if not path or not _PRINTABLE.match(path.encode("latin1", "replace")):
            continue
        return CodeView(m.group(0).decode("ascii"), off, guid, age, path)
    return None


def parse(blob, name="<memory>"):
    """Read an XBE in full. Raises `XbeError` on anything unreadable."""
    if len(blob) < 0x184 or not sniff(blob):
        raise XbeError("%s: not an XBE" % name)
    base = _u32(blob, 0x104)
    size_headers = _u32(blob, 0x108)
    size_image = _u32(blob, 0x10C)
    timedate = _u32(blob, 0x114)
    cert_addr = _u32(blob, 0x118)
    n_sections = _u32(blob, 0x11C)
    sec_addr = _u32(blob, 0x120)
    init_flags = _u32(blob, 0x124)
    entry_raw = _u32(blob, 0x128)
    tls = _u32(blob, 0x12C)
    pe_base, pe_size, pe_checksum, pe_timedate = struct.unpack_from(
        "<4I", blob, 0x13C)
    dbg_path_a, dbg_file_a, dbg_uni_a = struct.unpack_from("<3I", blob, 0x14C)
    thunk_raw = _u32(blob, 0x158)
    n_libs = _u32(blob, 0x160)
    libs_addr = _u32(blob, 0x164)
    krnl_addr = _u32(blob, 0x168)
    xapi_addr = _u32(blob, 0x16C)
    logo_size = _u32(blob, 0x174)

    # The image is larger than the file: `size_image` covers BSS. Bound the
    # de-obfuscation by the declared image, not by the file, or a legitimate
    # entry point near the end of a big .bss reads as "no key matched".
    span = max(size_image, len(blob))
    entry, entry_key = _deobfuscate(entry_raw, ENTRY_KEYS, base, span)
    thunk, thunk_key = _deobfuscate(thunk_raw, THUNK_KEYS, base, span)

    # Pass one: the raw section records, which every other pointer needs before
    # it can be resolved. The table itself lives in the identity-mapped header.
    recs = []
    soff = sec_addr - base if sec_addr >= base else 0
    for i in range(min(n_sections, 512)):
        rec = soff + i * 0x38
        if rec + 0x38 > len(blob):
            break
        recs.append((struct.unpack_from("<6I", blob, rec), rec))
    if not recs:
        raise XbeError("%s: XBE declares no sections" % name)
    geom = [r for r, _o in recs]

    def at(vaddr):
        return _va_to_off(vaddr, base, size_headers, geom)

    # Pass two: names — resolvable now — and the digest the linker declared.
    sections = []
    for i, (fields, rec) in enumerate(recs):
        flags, vaddr, vsize, raw, size, name_addr = fields
        body = blob[raw:raw + size]
        sections.append(Section(
            i, _cstr(blob, at(name_addr), 64) or ".section%d" % i,
            flags, vaddr, vsize, raw, size,
            blob[rec + 0x24:rec + 0x38].hex(),
            hashlib.sha1(struct.pack("<I", size) + body).hexdigest()
            if size else ""))

    uni_off = at(dbg_uni_a)
    return XbeImage(
        name=name, size=len(blob), base=base, size_headers=size_headers,
        size_image=size_image, timedate=timedate, init_flags=init_flags,
        entry=entry, entry_key=entry_key, thunk=thunk, thunk_key=thunk_key,
        tls=tls, pe_base=pe_base, pe_size=pe_size, pe_checksum=pe_checksum,
        pe_timedate=pe_timedate,
        debug_path=_cstr(blob, at(dbg_path_a)),
        debug_filename=_cstr(blob, at(dbg_file_a)),
        debug_unicode_filename=_wstr(blob, uni_off, 128) if uni_off else "",
        sections=tuple(sections),
        libraries=_libraries(blob, at(libs_addr), n_libs),
        kernel_library=_libraries(blob, at(krnl_addr), 1),
        xapi_library=_libraries(blob, at(xapi_addr), 1),
        ordinals=_ordinals(blob, at(thunk)),
        certificate=_certificate(blob, at(cert_addr)),
        logo_size=logo_size, signature=blob[0x004:0x104].hex(),
        codeview=_codeview(blob))


def load(path):
    with open(path, "rb") as fh:
        return parse(fh.read(), os.path.basename(path))


# -------------------------------------------------------- kernel ordinals --
#: `xboxkrnl.exe.def` inside the held nxdk checkout. The ordinal-to-name map is
#: **not knowledge this project derived** — the XBE stores ordinals and no
#: names, so naming them requires an external table, and the honest thing is to
#: read one the corpus actually holds rather than to recite one. CC0-licensed.
_DEF_RELPATH = os.path.join("Reversing", "Documentation", "Community Tools",
                            "nxdk-master", "lib", "xboxkrnl",
                            "xboxkrnl.exe.def")
#: A fastcall export is decorated `@Name@N` in the .def file (28 of the 375
#: ordinals, e.g. `@KfRaiseIrql@4 @ 160`). The leading `@` is optional here;
#: without it those exports were silently dropped, so KfRaiseIrql, KfLowerIrql,
#: ObfDereferenceObject and the Interlocked* family showed as unnamed ordinals.
#: Found by the 2026-10-11 external-recompilation harvest (lane b2-exec).
_DEF_RE = re.compile(r"^\s*@?([A-Za-z_][A-Za-z0-9_]*)(?:@\d+)?\s+@\s*(\d+)")
_names_cache = {}


def kernel_export_names(repo_root=None):
    """`{ordinal: name}` for `xboxkrnl.exe`, or `{}` if the table is not held.

    An empty mapping is a supported outcome, not a failure: ordinals are
    measured from the image and names are an annotation on top of them. A
    caller that cannot get names still has the imports.
    """
    if repo_root is None:
        from ..core import db
        repo_root = db.repo_root()
    key = os.path.abspath(repo_root)
    if key in _names_cache:
        return _names_cache[key]
    out = {}
    path = os.path.join(repo_root, _DEF_RELPATH)
    try:
        with open(path, "r", encoding="utf-8", errors="replace") as fh:
            for line in fh:
                if line.lstrip().startswith(";"):
                    continue
                m = _DEF_RE.match(line)
                if m:
                    out[int(m.group(2))] = m.group(1)
    except OSError:
        out = {}
    _names_cache[key] = out
    return out
