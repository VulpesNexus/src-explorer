"""
srcsdk.bin.elf — ELF32 little-endian loader for PS2 EE executables and IOP (IRX)
modules. Generalizes Software/dwarf1/elf_sections.py and Software/retail/image.py:
section access by name, symtab, and virtual-address ↔ file-offset mapping.
Also reads Sony PSP relocatable executables (PRX, e_type 0xFFA0): their
relocation sections (type 0x700000A0), the module info, and the import stubs
with their NIDs. Stdlib-only.
"""
import struct
import collections

Section = collections.namedtuple(
    "Section", "name type flags addr offset size link info addralign entsize")
Sym = collections.namedtuple("Sym", "name value size info shndx")
Segment = collections.namedtuple(
    "Segment", "type offset vaddr paddr filesz memsz flags align")

# ---- Sony PSP PRX (relocatable executable) ----
#
# Each entry of a SHT_PRXRELOC section is an Elf32_Rel {r_offset, r_info}, but
# r_info is not the standard MIPS split: its low byte is the MIPS relocation
# type, the next byte the index of the program segment r_offset is relative to
# (ofs_base), and the byte above it the index of the segment the stored value
# is relative to (addr_base). The patched word lives at
# segment[ofs_base].p_vaddr + r_offset; the target is the stored value plus
# segment[addr_base].p_vaddr plus the load base. Read off the 2005-2007 Burnout
# PSP images and consistent with the public PSP loaders; the table carries no
# symbol, so a HI16 must be paired with its LO16 by the code itself.
SHT_PRXRELOC = 0x700000A0
ET_PSP_PRX = 0xFFA0
R_MIPS_32, R_MIPS_26, R_MIPS_HI16, R_MIPS_LO16 = 2, 4, 5, 6

PrxReloc = collections.namedtuple(
    "PrxReloc", "section index site type ofs_base addr_base")
#: One decoded relocation. `target` is absolute for load base 0. `pairing`
#: says how a LO16 found its HI16: "register" (the most recent HI16 whose
#: `lui` writes the LO16's base register), "fallback" (no such HI16 live, so
#: the most recent HI16 of any register) or "unpaired"; a HI16 is "consumed"
#: once a LO16 pairs with it (its target is its first consumer's) or "orphan".
PrxRef = collections.namedtuple(
    "PrxRef", "site kind target pairing hi_site section")
PrxModuleInfo = collections.namedtuple(
    "PrxModuleInfo", "attr version name gp ent_top ent_end stub_top stub_end")
#: One import library. `nids` and `stubs` are parallel: function i is the
#: 8-byte stub at stubs[i] and the kernel resolves it by nids[i].
#: `nid_table` is the address of the NID array, which lies in a
#: `.rodata.sceNid` section.
PrxImport = collections.namedtuple(
    "PrxImport", "library version attr nids stubs var_nids nid_table entry")
#: One function of a PRX's code (`Elf.prx_functions`): [start, end) for load
#: base 0 and the evidence that names `start` (see that method for the tiers).
PrxFunction = collections.namedtuple("PrxFunction", "start end tiers")


class Elf:
    def __init__(self, data, path=None):
        if data[:4] != b"\x7fELF":
            raise ValueError("not an ELF file")
        if data[4] != 1 or data[5] != 1:
            raise ValueError("only ELF32 little-endian supported (EE/IOP)")
        self.data = data
        self.path = path
        (self.e_type, self.e_machine, _v, self.e_entry, self.e_phoff, self.e_shoff,
         self.e_flags, self.e_ehsize, self.e_phentsize, self.e_phnum,
         self.e_shentsize, self.e_shnum, self.e_shstrndx) = struct.unpack(
            "<HHIIIIIHHHHHH", data[16:52])
        self.sections = self._read_sections()
        self._by_name = {s.name: s for s in self.sections}

    @classmethod
    def load(cls, path):
        with open(path, "rb") as f:
            return cls(f.read(), path)

    def _read_sections(self):
        raw = []
        for i in range(self.e_shnum):
            o = self.e_shoff + i * self.e_shentsize
            raw.append(struct.unpack("<IIIIIIIIII", self.data[o:o + 40]))
        shstr_off = raw[self.e_shstrndx][4]

        def nm(o):
            e = self.data.index(b"\0", shstr_off + o)
            return self.data[shstr_off + o:e].decode("latin1")
        return [Section(nm(r[0]), *r[1:]) for r in raw]

    def section(self, name):
        return self._by_name.get(name)

    def sections_named(self, name):
        """Every section called `name`, in table order.

        `section()` keeps the last one only, and names repeat: the Legends
        prototype (2005-06-06) has two `.rodata.sceNid` sections, and its import
        table points into the first while `section()` returns the second.
        """
        return [s for s in self.sections if s.name == name]

    def section_bytes(self, name):
        s = self._by_name.get(name)
        if s is None:
            return None
        return self.data[s.offset:s.offset + s.size]

    def has_debug(self):
        s = self._by_name.get(".debug")
        return s is not None and s.size > 0

    # ---- address mapping (relies on the loadable code/data sections) ----
    def va_to_off(self, va):
        """Map a virtual address to a file offset via the containing PROGBITS section."""
        for s in self.sections:
            if s.type == 1 and s.size and s.addr <= va < s.addr + s.size:
                return s.offset + (va - s.addr)
        return None

    def read(self, va, n):
        off = self.va_to_off(va)
        if off is None:
            return None
        return self.data[off:off + n]

    # ---- symbols ----
    def symbols(self):
        st = self._by_name.get(".symtab")
        if st is None or st.size == 0:
            return []
        strtab = self._by_name.get(".strtab")
        stroff = strtab.offset if strtab else 0

        def nm(o):
            e = self.data.index(b"\0", stroff + o)
            return self.data[stroff + o:e].decode("latin1")
        out = []
        for o in range(st.offset, st.offset + st.size, 16):
            name, value, size, info, other, shndx = struct.unpack(
                "<IIIBBH", self.data[o:o + 16])
            out.append(Sym(nm(name), value, size, info, shndx))
        return out

    # ---- program segments ----
    def segments(self):
        """The program header table as Segment tuples ([] when there is none)."""
        cached = self.__dict__.get("_segments")
        if cached is not None:
            return cached
        out = []
        if self.e_phoff and self.e_phnum:
            for i in range(self.e_phnum):
                o = self.e_phoff + i * self.e_phentsize
                out.append(Segment(*struct.unpack("<IIIIIIII",
                                                  self.data[o:o + 32])))
        self._segments = out
        return out

    def seg_va_to_off(self, va):
        """Map a virtual address to a file offset via the containing loadable
        segment's file image. A PRX's relocation sites are segment-relative, so
        its addresses are resolved this way rather than through sections."""
        for s in self.segments():
            if s.type == 1 and s.vaddr <= va < s.vaddr + s.filesz:
                return s.offset + (va - s.vaddr)
        return None

    # ---- PSP PRX relocations ----
    def is_prx(self):
        return self.e_type == ET_PSP_PRX or any(
            s.type == SHT_PRXRELOC for s in self.sections)

    def prx_relocations(self):
        """Every SHT_PRXRELOC entry as PrxReloc, in section then table order.

        `site` is the absolute address of the patched word for load base 0, or
        None when ofs_base names no segment. An ELF with no such section (every
        PS2 EE or IOP image) gives [].
        """
        segs = self.segments()
        out = []
        for s in self.sections:
            if s.type != SHT_PRXRELOC:
                continue
            for i in range(s.size // 8):
                r_offset, r_info = struct.unpack_from(
                    "<II", self.data, s.offset + i * 8)
                ob, ab = (r_info >> 8) & 0xFF, (r_info >> 16) & 0xFF
                site = segs[ob].vaddr + r_offset if ob < len(segs) else None
                out.append(PrxReloc(s.name, i, site, r_info & 0xFF, ob, ab))
        return out

    def _word(self, va):
        o = self.seg_va_to_off(va) if va is not None else None
        if o is None or o + 4 > len(self.data):
            return None
        return struct.unpack_from("<I", self.data, o)[0]

    def prx_references(self, order="address", segment_match=True):
        """Decode every PRX relocation into a PrxRef (targets for load base 0).

        HI16/LO16 pairing: a LO16 is paired with the most recent HI16 whose
        `lui` destination register (rt) equals the LO16 instruction's base
        register (rs) and, with `segment_match`, whose addr_base equals the
        LO16's; if none is live, with the most recent HI16 of the same addr_base
        (of any, without `segment_match`), flagged "fallback". "Most recent" is
        by address with `order="address"` and by table position with
        `order="table"`.

        The defaults are measured, not assumed. The tables are not in address
        order (a HI16 entry often follows its first LO16), so table order pairs
        such a LO16 with an older `lui` of the same register; and both halves of
        one address are relative to one segment, so a cross-segment pair is a
        mispairing. On the Legends prototype (2005-06-06) the table-order,
        register-only rule — `order="table", segment_match=False`, the LEG lane
        decoder's, reproduced entry for entry — leaves 215 of 82,441 LO16
        targets outside every section; the default leaves none. The list keeps
        table order. An entry whose site is outside every segment's file image
        is skipped, as the loader cannot patch it either.
        """
        if order not in ("address", "table"):
            raise ValueError("order must be 'address' or 'table'")
        segs = self.segments()
        rels = []
        for r in self.prx_relocations():
            w = self._word(r.site)
            if w is not None:
                rels.append((r, w))

        def base_of(r):
            return segs[r.addr_base].vaddr if r.addr_base < len(segs) else 0
        seq = [i for i, (r, w) in enumerate(rels)
               if r.type in (R_MIPS_HI16, R_MIPS_LO16)]
        if order == "address":
            seq.sort(key=lambda i: rels[i][0].site)
        pairs = {}          # LO16 position -> (HI16 position, pairing, target)
        first_use = {}      # HI16 position -> target of its first LO16
        live = {}           # (lui rt, segment key) -> latest HI16 position
        last_hi = {}        # segment key -> latest HI16 position
        for i in seq:
            r, w = rels[i]
            key = r.addr_base if segment_match else None
            if r.type == R_MIPS_HI16:
                live[((w >> 16) & 0x1F, key)] = last_hi[key] = i
                continue
            rs = (w >> 21) & 0x1F
            if (rs, key) in live:
                hi_i, pairing = live[(rs, key)], "register"
            elif key in last_hi:
                hi_i, pairing = last_hi[key], "fallback"
            else:
                continue
            lo = w & 0xFFFF
            lo = lo - 0x10000 if lo & 0x8000 else lo
            tgt = (((rels[hi_i][1] & 0xFFFF) << 16) + lo + base_of(r)) \
                & 0xFFFFFFFF
            pairs[i] = (hi_i, pairing, tgt)
            first_use.setdefault(hi_i, tgt)
        out = []
        for i, (r, w) in enumerate(rels):
            base = base_of(r)
            if r.type == R_MIPS_HI16:
                if i in first_use:
                    out.append(PrxRef(r.site, "hi16", first_use[i], "consumed",
                                      None, r.section))
                else:
                    out.append(PrxRef(r.site, "hi16", None, "orphan", None,
                                      r.section))
            elif r.type == R_MIPS_LO16:
                if i in pairs:
                    hi_i, pairing, tgt = pairs[i]
                    out.append(PrxRef(r.site, "lo16", tgt, pairing,
                                      rels[hi_i][0].site, r.section))
                else:
                    out.append(PrxRef(r.site, "lo16", None, "unpaired", None,
                                      r.section))
            elif r.type == R_MIPS_32:
                out.append(PrxRef(r.site, "word32", (w + base) & 0xFFFFFFFF,
                                  "n/a", None, r.section))
            elif r.type == R_MIPS_26:
                op = w >> 26
                kind = "jal" if op == 3 else ("j" if op == 2 else "r26")
                out.append(PrxRef(r.site, kind,
                                  ((w & 0x03FFFFFF) << 2) + base, "n/a", None,
                                  r.section))
            else:
                out.append(PrxRef(r.site, "type%d" % r.type, None, "n/a", None,
                                  r.section))
        return out

    def relocated_image(self, base=0):
        """The file bytes with every PRX relocation applied for load `base`.

        Each relocation adds base + segment[addr_base].p_vaddr, so at base 0
        only the entries relative to a later segment change anything. A HI16
        becomes the high half, with carry, of the target of the first LO16
        prx_references() pairs with it (by address); one no LO16 pairs with
        takes its carry from the next LO16 in table order, as the public PSP
        loaders do for every HI16. The result has the input's length, so
        `Elf(elf.relocated_image())` reads pointers and targets directly.
        """
        segs = self.segments()
        b = bytearray(self.data)
        rels = self.prx_relocations()
        hi_target = {r.site: r.target for r in self.prx_references()
                     if r.kind == "hi16" and r.target is not None}
        next_lo = {}
        pending = []
        for r in rels:
            if r.type == R_MIPS_HI16:
                pending.append(r.site)
            elif r.type == R_MIPS_LO16 and pending:
                w = self._word(r.site)
                if w is not None:
                    lo = w & 0xFFFF
                    for s in pending:
                        next_lo[s] = lo - 0x10000 if lo & 0x8000 else lo
                pending = []
        for r in rels:
            if r.addr_base >= len(segs):
                continue
            delta = (base + segs[r.addr_base].vaddr) & 0xFFFFFFFF
            o = self.seg_va_to_off(r.site) if r.site is not None else None
            if not delta or o is None:
                continue
            w = struct.unpack_from("<I", self.data, o)[0]
            if r.type == R_MIPS_32:
                w = (w + delta) & 0xFFFFFFFF
            elif r.type == R_MIPS_26:
                w = (w & 0xFC000000) | \
                    (((w & 0x03FFFFFF) + (delta >> 2)) & 0x03FFFFFF)
            elif r.type == R_MIPS_HI16:
                if r.site in hi_target:
                    full = hi_target[r.site] + base
                elif r.site in next_lo:
                    full = ((w & 0xFFFF) << 16) + next_lo[r.site] + delta
                else:
                    continue
                w = (w & 0xFFFF0000) | (((full + 0x8000) >> 16) & 0xFFFF)
            elif r.type == R_MIPS_LO16:
                w = (w & 0xFFFF0000) | (((w & 0xFFFF) + delta) & 0xFFFF)
            else:
                continue
            struct.pack_into("<I", b, o, w)
        return bytes(b)

    # ---- PSP module info and imports ----
    def prx_module_info(self):
        """The module's SceModuleInfo, or None.

        Located by the first segment's p_paddr (its file offset, the loader's
        convention for e_type 0xFFA0) and otherwise by `.rodata.sceModuleInfo`.
        Pointers are raw stored values, which are absolute for load base 0 when
        they are relative to segment 0 (every Burnout PSP image held).
        """
        o = None
        segs = self.segments()
        if self.e_type == ET_PSP_PRX and segs and segs[0].paddr:
            o = segs[0].paddr
        else:
            s = self._by_name.get(".rodata.sceModuleInfo")
            o = s.offset if s is not None else None
        if o is None or o + 52 > len(self.data):
            return None
        attr, ver = struct.unpack_from("<HH", self.data, o)
        name = self.data[o + 4:o + 32].split(b"\0")[0].decode("latin1")
        gp, et, ee, st, se = struct.unpack_from("<IIIII", self.data, o + 32)
        return PrxModuleInfo(attr, ver, name, gp, et, ee, st, se)

    def prx_imports(self, relocated=None):
        """The import libraries (SceLibraryStubTable entries) as PrxImport.

        Walks stub_top..stub_end of the module info over the base-0 relocated
        image (pass `relocated` to reuse one). Entry: {u32 name, u16 version,
        u16 attr, u8 size in words, u8 variable count, u16 function count,
        u32 NID table, u32 stub table}; the NID table holds the function NIDs
        followed by the variable NIDs.
        """
        mi = self.prx_module_info()
        if mi is None or not mi.stub_top or mi.stub_end <= mi.stub_top:
            return []
        img = Elf(relocated if relocated is not None
                  else self.relocated_image(), self.path)

        def u32(va):
            return img._word(va)

        def cstr(va):
            o = img.seg_va_to_off(va)
            if o is None:
                return None
            e = img.data.find(b"\0", o, o + 256)
            return img.data[o:e if e >= 0 else o + 256].decode("latin1")
        out = []
        a = mi.stub_top
        while a < mi.stub_end:
            o = img.seg_va_to_off(a)
            if o is None or o + 20 > len(img.data):
                break
            name_p, ver, attr, size, nvar, nfunc, nid_p, stub_p = \
                struct.unpack_from("<IHHBBHII", img.data, o)
            nids = tuple(u32(nid_p + 4 * i) for i in range(nfunc + nvar))
            out.append(PrxImport(cstr(name_p) if name_p else None, ver, attr,
                                 nids[:nfunc],
                                 tuple(stub_p + 8 * i for i in range(nfunc)),
                                 nids[nfunc:], nid_p, a))
            a += (size or 5) * 4
        return out

    def prx_import_stubs(self, relocated=None):
        """{stub address: (library, NID)} for every imported function."""
        out = {}
        for imp in self.prx_imports(relocated):
            for stub, nid in zip(imp.stubs, imp.nids):
                out[stub] = (imp.library, nid)
        return out

    # ---- PSP PRX function inventory ----
    def prx_functions(self):
        """Every function of the PRX's code sections, from its relocations.

        A start is named by at least one tier: "jal" (an R_MIPS_26 `jal`
        target), "ptr_data" (an R_MIPS_32 code pointer whose relocation is not
        in `.rel.rodata`: vtables, callback tables, init arrays), "ptr_code" (a
        HI16/LO16 pair, default pairing, that composes a code address in code)
        or "entry" (the module's export table). An R_MIPS_32 in `.rel.rodata`
        is a jump-table case label and never a start. A target reached only by
        `j` is a start only when the instruction pair before it ends a function
        (`jr $ra` or `j` plus its delay slot, or two zero words), since `j` also
        makes long intra-function jumps; it then carries the tier "j". An
        extent runs to the next start with trailing zero words trimmed.

        Code sections are the executable, non-writable PROGBITS sections other
        than `.sceStub.text*` (import stubs). Measured on the Dominator
        ULES-00703 image: 10,209 functions (corrected 2026-09-25 by deriving
        the full population again: these are the starts a relocation refers
        to, and at least 12,183 functions are present); the
        pair before a start ends a function for 10,204 of them against 0.9% of
        jump-table labels and 1.1% of random words, and 99.94% of functions
        that open a stack frame close it. [] for an image with no PRX
        relocations (every PS2 EE or IOP image).
        """
        refs = self.prx_references() if self.is_prx() else []
        if not refs:
            return []
        code = [(s.addr, s.addr + s.size) for s in self.sections
                if s.type == 1 and s.size and s.flags & 0x4 and
                not s.flags & 0x1 and not s.name.startswith(".sceStub")]
        if not code:
            return []

        def in_code(a):
            return a is not None and any(lo <= a < hi for lo, hi in code)
        img = Elf(self.relocated_image(), self.path)
        tiers = collections.defaultdict(set)
        for r in refs:
            t = r.target
            if not in_code(t):
                continue
            if r.kind in ("jal", "j") and in_code(r.site):
                tiers[t].add(r.kind)
            elif r.kind == "word32" and r.section != ".rel.rodata":
                tiers[t].add("ptr_data")
            elif r.kind == "lo16" and in_code(r.site):
                tiers[t].add("ptr_code")
        mi = self.prx_module_info()
        if mi is not None and mi.ent_end > mi.ent_top:
            a = mi.ent_top
            while a < mi.ent_end:
                o = img.seg_va_to_off(a)
                if o is None or o + 16 > len(img.data):
                    break
                _n, _v, _at, size, nvar, nfunc, tab = struct.unpack_from(
                    "<IHHBBHI", img.data, o)
                for i in range(nfunc):
                    v = img._word(tab + 4 * (nvar + nfunc + i))
                    if in_code(v):
                        tiers[v].add("entry")
                a += (size or 4) * 4

        def ends_before(a):
            if any(a == lo for lo, _hi in code):
                return True
            w1, w2 = img._word(a - 8), img._word(a - 4)
            if w1 == 0x03E00008 or (w1 is not None and w1 >> 26 == 2):
                return True
            return w1 == 0 and w2 == 0
        starts = []
        for a, ts in tiers.items():
            if ts - {"j"} or ends_before(a):
                starts.append(a)
        starts.sort()
        out = []
        for i, s in enumerate(starts):
            hi = next(h for lo, h in code if lo <= s < h)
            e = starts[i + 1] if i + 1 < len(starts) and starts[i + 1] < hi \
                else hi
            while e - 4 > s and img._word(e - 4) == 0 and \
                    img._word(e - 8) == 0:
                e -= 4
            out.append(PrxFunction(s, e, frozenset(tiers[s])))
        return out
