"""
srcsdk.bin.mdebug — MIPS third-eye (`.mdebug`) symbolic debug information.

**An unusually information-rich executable is not another executable. It is
documentation**, and this module exists because the project has been carrying
one for three sprints without being able to read it.

Burnout Revenge's July 14 2005 prototype is `SLUS_212.42`: **103.8 MB**, against
4.2 MB for the retail build of the same game. The difference is almost entirely
one ELF section, `.mdebug`, which holds the MIPS/SGI symbolic debug format that
CodeWarrior and the SN Systems toolchain emit. `ENGINE_EVIDENCE_SURVEY.md` has
recorded it as *"1,129 source files, 15,919 procs"* and as one of the two missing
parsers gating most of the corpus's newest evidence.

Searched before written
-----------------------
This format is documented, and every structure below comes from the
documentation rather than from staring at bytes:

* binutils `include/coff/sym.h` — `HDRR`, `FDR`, `PDR`, `SYMR`, `EXTR`, `RNDXR`,
  `TIR`, `AUXU`, field by field.
* binutils `include/coff/symconst.h` — the `st`, `sc`, `bt`, `tq` and `lang`
  enumerations with their numeric values.
* *MIPS Mdebug Debugging Information*, David Anderson, 1996; the Tru64 UNIX
  *Object File and Symbol Table Format Specification*; and Peter Rowell's note on
  Third Eye Software, which is the origin of the format and of the `0x7009`
  magic.
* `chaoticgd/ccc` (MIT), an independent implementation aimed at PS2 titles
  specifically — a **witness** that the problem is solvable this way, consulted
  and not copied.

**And then every documented number was measured against the file**, because a
documented size is a claim about a format, not about this producer. Revenge's own
count/offset pairs give the strides exactly: PDR 52, SYMR 12, AUXU 4, FDR 72,
RFD 4, EXTR 16, one byte per string index. The section's last table ends on the
section's last byte. Nothing here is inferred.

The layout, and what is in it
-----------------------------
`.mdebug` opens with an `HDRR` — a magic, a version stamp, then **23 signed
longs** in count/offset pairs, one pair per table:

    ilineMax  / cbLineOffset     packed line numbers (cbLine bytes)
    idnMax    / cbDnOffset       dense numbers
    ipdMax    / cbPdOffset       procedure descriptors, 52 B
    isymMax   / cbSymOffset      local symbols, 12 B
    ioptMax   / cbOptOffset      optimization symbols
    iauxMax   / cbAuxOffset      auxiliary type records, 4 B
    issMax    / cbSsOffset       the local string table
    issExtMax / cbSsExtOffset    the external string table
    ifdMax    / cbFdOffset       file descriptors, 72 B
    crfd      / cbRfdOffset      relative file descriptors, 4 B
    iextMax   / cbExtOffset      external symbols, 16 B

**It is STABS, not native MIPS type information.** That is a measured fact, not
an assumption: every file's symbol range opens with the literal `@stabs` marker
(`st=stNil`, `sc=scInfo`, `value=-1`) that binutils documents as the flag for
encapsulation, 979 times in this build, and 72.7% of all 1,546,681 symbols carry
the `0x8F300` stab mark in `SYMR.index`. Read that way the codes come out as
twelve standard stab types, 99.91% of occurrences — including 269,407 `N_LBRAC`
against **exactly** 269,407 `N_RBRAC`, which is the arithmetic oracle that
settles the reading. The grammar of the strings themselves is `bin.stabs`.

So there are two symbol vocabularies in one section, and both are useful: native
ECOFF `stProc`/`stStaticProc`/`stEnd` records give **15,919 procedures with
addresses and frame layouts**, and the encapsulated STABS give **types with
member offsets**. `bin.stabs` reads the second; this module reads the first and
hands over the strings for the second.

Self-validating
---------------
The header is checked rather than trusted: the magic must be `0x7009`, and every
declared table must lie inside the file. A `.mdebug` whose offsets point outside
itself is not a `.mdebug`, and saying so is cheaper than reading garbage.

Stdlib-only.
"""
import collections
import re
import struct

#: `HDRR.magic`. The one structural constant in the format.
MAGIC = 0x7009

#: A STABS declaration: `Name:t<id>=<definition>` for a typedef, `:T<id>=` for a
#: struct, union or enum tag.
_STABS = re.compile(r"([A-Za-z_][A-Za-z0-9_:]*):([tT])(\d+)=(.*)$", re.S)

#: The 23 signed longs after `magic` and `vstamp`, in order. Named so a caller
#: reads `hdr.cbSsOffset` rather than `hdr[15]`.
HDRR_FIELDS = (
    "ilineMax", "cbLine", "cbLineOffset",
    "idnMax", "cbDnOffset",
    "ipdMax", "cbPdOffset",
    "isymMax", "cbSymOffset",
    "ioptMax", "cbOptOffset",
    "iauxMax", "cbAuxOffset",
    "issMax", "cbSsOffset",
    "issExtMax", "cbSsExtOffset",
    "ifdMax", "cbFdOffset",
    "crfd", "cbRfdOffset",
    "iextMax", "cbExtOffset",
)

HDRR_SIZE = 4 + 4 * len(HDRR_FIELDS)

#: On-disk record sizes, from binutils' external ECOFF forms — **and confirmed
#: against Revenge's own count/offset arithmetic to four decimal places**, which
#: is the only reason to believe them of this producer.
FDR_SIZE = 72
PDR_SIZE = 52
SYMR_SIZE = 12
EXTR_SIZE = 16
AUX_SIZE = 4
RFD_SIZE = 4
DNR_SIZE = 8

#: Every table, as (count field, offset field, record size). The record size is
#: None where the table is a packed byte stream rather than an array.
#:
#: This exists because the previous pairing was positional — "a field not
#: starting with `cb` followed by one that does" — and that mispaired the line
#: table with `cbLine`, a **byte count**, instead of `cbLineOffset`. So the line
#: table's real offset was never bounds-checked, and a size was validated as
#: though it were an address. Naming the pairs makes that class of mistake
#: impossible rather than unlikely.
TABLES = (
    ("ilineMax", "cbLineOffset", None),
    ("idnMax", "cbDnOffset", DNR_SIZE),
    ("ipdMax", "cbPdOffset", PDR_SIZE),
    ("isymMax", "cbSymOffset", SYMR_SIZE),
    ("ioptMax", "cbOptOffset", None),
    ("iauxMax", "cbAuxOffset", AUX_SIZE),
    ("issMax", "cbSsOffset", 1),
    ("issExtMax", "cbSsExtOffset", 1),
    ("ifdMax", "cbFdOffset", FDR_SIZE),
    ("crfd", "cbRfdOffset", RFD_SIZE),
    ("iextMax", "cbExtOffset", EXTR_SIZE),
)

#: `SYMR.st` — what kind of thing a symbol is (symconst.h).
ST_NAMES = {
    0: "stNil", 1: "stGlobal", 2: "stStatic", 3: "stParam", 4: "stLocal",
    5: "stLabel", 6: "stProc", 7: "stBlock", 8: "stEnd", 9: "stMember",
    10: "stTypedef", 11: "stFile", 12: "stRegReloc", 13: "stForward",
    14: "stStaticProc", 15: "stConstant", 16: "stStaParam", 26: "stStruct",
    27: "stUnion", 28: "stEnum", 34: "stIndirect", 60: "stStr", 61: "stNumber",
    62: "stExpr", 63: "stType",
}

#: `SYMR.sc` — which storage the symbol lives in (symconst.h).
SC_NAMES = {
    0: "scNil", 1: "scText", 2: "scData", 3: "scBss", 4: "scRegister",
    5: "scAbs", 6: "scUndefined", 7: "scCdbLocal", 8: "scBits",
    9: "scDbx", 10: "scRegImage", 11: "scInfo", 12: "scUserStruct",
    13: "scSData", 14: "scSBss", 15: "scRData", 16: "scVar", 17: "scCommon",
    18: "scSCommon", 19: "scVarRegister", 20: "scVariant", 21: "scSUndefined",
    22: "scInit", 23: "scBasedVar", 24: "scXData", 25: "scPData", 26: "scFini",
    27: "scRConst",
}

#: `TIR.bt` — the basic types of native MIPS type information (symconst.h).
#: Present for completeness and because a producer that emitted native types
#: instead of STABS would need them; **this build emits STABS**, so the auxiliary
#: table here is nearly empty (32,967 entries against 1.5 M symbols).
BT_NAMES = {
    0: "btNil", 1: "btAdr", 2: "btChar", 3: "btUChar", 4: "btShort",
    5: "btUShort", 6: "btInt", 7: "btUInt", 8: "btLong", 9: "btULong",
    10: "btFloat", 11: "btDouble", 12: "btStruct", 13: "btUnion", 14: "btEnum",
    15: "btTypedef", 16: "btRange", 17: "btSet", 18: "btComplex",
    19: "btDComplex", 20: "btIndirect", 21: "btFixedDec", 22: "btFloatDec",
    23: "btString", 24: "btBit", 25: "btPicture", 26: "btVoid",
    27: "btLongLong", 28: "btULongLong",
}

#: `TIR.tq0..tq5` — type qualifiers, applied outermost-first (symconst.h).
TQ_NAMES = {0: "tqNil", 1: "tqPtr", 2: "tqProc", 3: "tqArray", 4: "tqFar",
            5: "tqVol", 6: "tqConst"}

#: `FDR.lang` (symconst.h). Note 9 is both `langStdc` and `langCplusplus`, which
#: is the header's own ambiguity and not a transcription error.
LANG_NAMES = {0: "C", 1: "Pascal", 2: "Fortran", 3: "Assembler", 4: "Machine",
              5: "Nil", 6: "Ada", 7: "PL/1", 8: "Cobol", 9: "stdc / C++",
              10: "C++ v2"}

#: Stabs encapsulated in ECOFF: the assembler stores the stab type in
#: `SYMR.index`, offset by this mark. binutils spells it
#: `MIPS_MARK_STAB(code) ((code)+0x8F300)`, with `MIPS_IS_STAB` testing
#: `(index & 0xFFF00) == 0x8F300`.
STAB_MARK = 0x8F300
STAB_MASK = 0xFFF00

#: The name of the marker symbol that declares a file's symbols to be stabs.
STABS_SYMBOL = "@stabs"

#: The stab types this build actually emits, measured. The wider stabs space is
#: much larger; listing only what occurs keeps an unexpected code visible as
#: `None` rather than hiding it behind a plausible name.
STAB_CODES = {
    0x00: "@stabs", 0x20: "N_GSYM", 0x24: "N_FUN", 0x26: "N_STSYM",
    0x28: "N_LCSYM", 0x2C: "N_ROSYM", 0x40: "N_RSYM", 0x44: "N_SLINE",
    0x64: "N_SO", 0x80: "N_LSYM", 0x82: "N_BINCL", 0x84: "N_SOL",
    0xA0: "N_PSYM", 0xA2: "N_EINCL", 0xC0: "N_LBRAC", 0xE0: "N_RBRAC",
}

#: The stab codes that carry a type or variable declaration — i.e. the ones
#: whose string `bin.stabs` can read. `N_SO`/`N_SOL` carry file names and
#: `N_LBRAC`/`N_RBRAC` carry scope, so they are excluded deliberately.
STAB_DECLARING = (0x20, 0x24, 0x26, 0x28, 0x2C, 0x40, 0x80, 0xA0)

#: The stab codes that can carry a *procedure-local* declaration.
#: `N_LSYM` is on this list because GNU emits both a file's typedefs and its
#: block-scope locals under it; the descriptor, not the code, says which.
STAB_LOCAL_CODES = {0x40: "N_RSYM", 0x80: "N_LSYM", 0xA0: "N_PSYM"}

#: `N_FUN` opens a procedure's stab run and, with an empty name, closes it.
STAB_FUN = 0x24
STAB_LBRAC = 0xC0
STAB_RBRAC = 0xE0

#: Where a stab descriptor says the datum lives. This is the *documented*
#: reading (stabs.pdf §"Variables"), and it is what makes `Local.value` mean
#: anything: a stack local's value is a frame-relative byte offset and a
#: register variable's value is a register number, and storing both in one
#: column without saying which is how a byte offset gets read as `$a0`.
#:
#: The descriptors that declare something *not* local to a procedure — `t`,
#: `T`, `Tt` (types), `G`, `S`, `V` (data with static storage) — are absent on
#: purpose: they already have tables of their own.
LOCAL_STORAGE = {
    "":  "stack",        # a block-scope local, frame-relative
    "p": "stack",        # a parameter passed on the stack
    "v": "stack",        # a reference variable
    "P": "register",     # a parameter passed in a register
    "r": "register",     # a register variable
    "a": "register",     # a reference parameter held in a register
    "c": "constant",     # value is in the stab text, not in SYMR.value
}

#: Which of those are parameters rather than variables.
LOCAL_PARAM_DESCRIPTORS = ("p", "P", "a", "v")

#: Which register file a `register` local's number names, as (low, high, name).
#:
#: **Measured, and the same in both Gen 3 builds.** The 89 distinct register
#: numbers a local ever carries fall into three disjoint runs — `0` and `2..25`
#: and `30`, then `38..69` (exactly 32 values), then `80..110` (exactly 31) —
#: and each run carries one class of declared type and no other:
#:
#:     0/2-25/30   RwInt32, RwUInt32, RwUInt64, bool, enums, `this`
#:     38-69       RwReal 1,680 and float 117, and nothing else
#:     80-110      u_long128 3,477, CGtV3dArg, CGtV4dArg, CGtRGBA
#:
#: The low run's *gaps* are the corroboration, and they are why this is a
#: measurement rather than a guess: nothing is ever allocated in `$1` (the
#: assembler's temporary), `$26`/`$27` (kernel-reserved), `$28` (`$gp`), `$29`
#: (`$sp`) or `$31` (`$ra`). A numbering that was not MIPS' own would not skip
#: precisely the registers a MIPS compiler is forbidden to allocate.
#:
#: 38 as the FPU base is GCC's documented `mips_dbx_regno`. The 80..110 run is
#: **inferred** to be the PS2's 128-bit COP2/VU0 file: the type evidence is
#: unambiguous, but the base is not pinned — the run is 31 wide, one short of a
#: register file, which is what excluding a hardwired `$vf0` would look like
#: and is not proof that that is what happened.
LOCAL_REGISTER_BANDS = ((0, 31, "gpr"), (38, 69, "fpu"), (80, 111, "vector"))


def register_file(value):
    """Which register file a `register` local's number names, or None."""
    for lo, hi, name in LOCAL_REGISTER_BANDS:
        if lo <= value <= hi:
            return name
    return None


class MdebugError(Exception):
    """The section is not a readable `.mdebug`."""


Symbol = collections.namedtuple("Symbol", "iss value st sc index")

Procedure = collections.namedtuple(
    "Procedure",
    "adr isym iline regmask regoffset iopt fregmask fregoffset frameoffset "
    "framereg pcreg lnLow lnHigh cbLineOffset")

External = collections.namedtuple("External", "jmptbl cobol_main weakext ifd sym")

Stab = collections.namedtuple("Stab", "code name value ifd isym")

Function = collections.namedtuple("Function",
                                  "name address file pdr static discarded")
Function.__doc__ = """One procedure, named, addressed and attributed.

`discarded` is True where the procedure's symbol value is -1. For compiled
code that means the linker dropped the function after the compiler had already
described it. For an assembler object linked whole it does not: `klib.s`'s
"discarded" procedures are in the image with no symbol (corrected 2026-09-23)
-- see `Mdebug.procedure_symbols`.
"""

Line = collections.namedtuple(
    "Line", "ifd ipd proc ordinal offset line n_instructions")
Line.__doc__ = """One entry of the packed line-number stream.

`offset` is a byte offset from the procedure's entry point, not an address:
`Mdebug.line_numbers` cannot know whether the procedure survived the link, and
4,615 of Revenge's 15,919 did not. `proc` is the naming `Function` where one was
found, so a caller that wants an address adds `proc.address + offset` and a
caller that wants a source position does not have to care.

`n_instructions` is how many instruction words the line covers -- the low nibble
plus one -- which is what makes the stream's own arithmetic checkable.
"""

Local = collections.namedtuple(
    "Local",
    "ifd isym ordinal func code descriptor name type_ref value storage "
    "is_param depth literal reg_file")
Local.__doc__ = """One procedure-local declaration: a parameter or a variable.

`value` means different things per `storage` and that is the format's doing, not
this reader's: a byte offset for `stack`, a MIPS register number for `register`,
and nothing at all for `constant` (whose value is in `literal`). `LOCAL_STORAGE`
is the mapping and it is keyed on the stab descriptor. `reg_file` says *which*
register file the number names — `gpr`, `fpu` or `vector` — and is None for a
datum that is not in a register; see `LOCAL_REGISTER_BANDS`.

`func` is the *name* of the enclosing procedure, taken from the `N_FUN` stab
that opened the run, or None where the record precedes any procedure. A name is
used rather than an index because the stab stream and the ECOFF procedure table
are two different orderings of the same build, and joining them is the caller's
decision to make explicitly.
"""



class Header(object):
    """One `HDRR`, with its fields named and its tables bounds-checked."""

    __slots__ = ("magic", "vstamp") + HDRR_FIELDS

    def __init__(self, blob, base=0):
        if len(blob) < base + HDRR_SIZE:
            raise MdebugError(
                "section is %d bytes; an HDRR needs %d"
                % (len(blob) - base, HDRR_SIZE))
        self.magic, self.vstamp = struct.unpack_from("<hh", blob, base)
        if self.magic != MAGIC:
            raise MdebugError(
                "not a .mdebug: magic is 0x%04X, expected 0x%04X"
                % (self.magic & 0xFFFF, MAGIC))
        vals = struct.unpack_from("<%di" % len(HDRR_FIELDS), blob, base + 4)
        for name, v in zip(HDRR_FIELDS, vals):
            setattr(self, name, v)

    def tables(self):
        """[(count field, count, offset)] for every declared table."""
        return [(cnt, getattr(self, cnt), getattr(self, off))
                for cnt, off, _size in TABLES]

    def strides(self):
        """[(count field, count, offset, stride, documented)] — the oracle.

        The gap to the next table divided by the entry count must equal the
        documented record size. That is an arithmetic check on the *format*
        performed with nothing but the file's own header, and it is what promoted
        these sizes from "binutils says so" to measured.
        """
        doc = dict((cnt, size) for cnt, _off, size in TABLES)
        live = sorted([(getattr(self, off), cnt, getattr(self, cnt))
                       for cnt, off, _s in TABLES
                       if getattr(self, cnt) and getattr(self, off)])
        out = []
        for i, (off, cnt, count) in enumerate(live):
            nxt = live[i + 1][0] if i + 1 < len(live) else None
            stride = (float(nxt - off) / count) if nxt else None
            out.append((cnt, count, off, stride, doc[cnt]))
        return out

    def check(self, limit):
        """Offsets that fall outside `limit` bytes. Empty is good.

        **`limit` is the whole file, not the section**, and that is a measured
        fact rather than a convenience. Burnout Revenge's `.mdebug` sits at
        0x40FD3C and is 103,644,773 bytes long, yet its `cbSsExtOffset` is
        0x661B6D3 — 107 MB, past the end of the section and inside the file. This
        producer writes **file-relative** offsets.

        The format permits either and different toolchains choose differently,
        which is why `_table` probes both and why this check is deliberately the
        looser of the two. Validating against the section size alone rejected a
        perfectly good 103 MB debug section on the first attempt.
        """
        bad = []
        for name, count, off in self.tables():
            if count and not (0 <= off <= limit):
                bad.append("%s: %d entries at 0x%X, past the end" %
                           (name, count, off))
        return bad

    def __repr__(self):
        return ("Header(vstamp=0x%04X, files=%d, procs=%d, symbols=%d, "
                "local strings=%d B, external strings=%d B)"
                % (self.vstamp & 0xFFFF, self.ifdMax, self.ipdMax,
                   self.isymMax, self.issMax, self.issExtMax))


def section(blob, name=b".mdebug"):
    """(offset, size) of an ELF section by name, or None.

    Deliberately minimal: enough ELF to find one section, because the SDK
    already has a full reader in `bin.elf` and this module is about what is
    *inside* the section.
    """
    if blob[:4] != b"\x7fELF":
        return None
    e_shoff, = struct.unpack_from("<I", blob, 0x20)
    e_shentsize, e_shnum, e_shstrndx = struct.unpack_from("<3H", blob, 0x2E)
    if not e_shoff or not e_shnum:
        return None
    strtab_hdr = e_shoff + e_shstrndx * e_shentsize
    str_off, = struct.unpack_from("<I", blob, strtab_hdr + 0x10)
    for i in range(e_shnum):
        h = e_shoff + i * e_shentsize
        sh_name, = struct.unpack_from("<I", blob, h)
        nm_at = str_off + sh_name
        nm = blob[nm_at:blob.find(b"\0", nm_at)]
        if nm == name:
            sh_off, sh_size = struct.unpack_from("<2I", blob, h + 0x10)
            return sh_off, sh_size
    return None


class File(object):
    """One `FDR`: a translation unit, and the slice of every table it owns.

    An FDR is what makes the symbol table navigable. Without it there are 1.5
    million symbols in one heap; with it there are 1,129 source files each owning
    a contiguous run of symbols, procedures, auxiliaries and strings.

    It also solves a problem STABS creates: **type ids are only unique within a
    translation unit.** `RwaAsyncLoadStatus` is `:t10205` in one file and
    `:t10331` in the next, and a member that refers to `1372` means *this file's*
    1372. Any attempt to resolve a member's type without knowing its owning file
    is guesswork; with the FDR it is arithmetic.
    """

    __slots__ = ("index", "adr", "rss", "issBase", "cbSs", "isymBase", "csym",
                 "ilineBase", "cline", "ioptBase", "copt", "ipdFirst", "cpd",
                 "iauxBase", "caux", "rfdBase", "crfd", "lang", "fMerge",
                 "fReadin", "fBigendian", "glevel", "cbLineOffset", "cbLine",
                 "_md")

    def __init__(self, md, i, blob, at):
        self._md = md
        self.index = i
        (self.adr, self.rss, self.issBase, self.cbSs, self.isymBase, self.csym,
         self.ilineBase, self.cline, self.ioptBase,
         self.copt) = struct.unpack_from("<10i", blob, at)
        self.ipdFirst, self.cpd = struct.unpack_from("<Hh", blob, at + 40)
        (self.iauxBase, self.caux, self.rfdBase,
         self.crfd) = struct.unpack_from("<4i", blob, at + 44)
        bits, self.cbLineOffset, self.cbLine = struct.unpack_from(
            "<I2i", blob, at + 60)
        # Bitfield packing is the natural little-endian order, which is what this
        # producer emits and what `fBigendian` then confirms by reading 0 on an
        # image whose ELF header already says little-endian.
        self.lang = bits & 0x1F
        self.fMerge = bool(bits & 0x20)
        self.fReadin = bool(bits & 0x40)
        self.fBigendian = bool(bits & 0x80)
        self.glevel = (bits >> 8) & 3

    @property
    def name(self):
        """The source file, as the compiler recorded its path."""
        return self._md.string(self.issBase + self.rss)

    def language(self):
        return LANG_NAMES.get(self.lang, "lang%d" % self.lang)

    def symbols(self):
        """Every `SYMR` this file owns, in order."""
        return [self._md.symbol(self.isymBase + k) for k in range(self.csym)]

    def symbol_name(self, sym):
        return self._md.string(self.issBase + sym.iss)

    def procedures(self):
        """Every `PDR` this file owns."""
        return [self._md.procedure(self.ipdFirst + k) for k in range(self.cpd)]

    def stabs(self, join=True):
        """Every encapsulated stab this file owns, as `Stab`.

        **Continued strings are joined** (`join=False` gives one record per
        symbol). A stab string ending in a backslash goes on in the file's next
        stab (`stabs.join_continuations`), so the joined record carries the
        whole declaration under the first fragment's code, value and `isym`,
        and the fragments after it are not listed on their own. Before
        2026-09-26 every fragment was its own record: a continued class kept
        its first fragment only and the rest parsed as a junk stab (Revenge
        2005-07-14: 1,992 continued strings; Dominator 2007-01-31: 157).
        """
        from srcsdk.bin.stabs import CONTINUATION
        out = []
        pending = None
        for k in range(self.csym):
            s = self._md.symbol(self.isymBase + k)
            if (s.index & STAB_MASK) != STAB_MARK:
                continue
            rec = Stab(s.index & 0xFF, self._md.string(self.issBase + s.iss),
                       s.value, self.index, self.isymBase + k)
            if pending is not None:
                pending = pending._replace(name=pending.name[:-1] + rec.name)
                if not rec.name.endswith(CONTINUATION):
                    out.append(pending)
                    pending = None
                continue
            if join and rec.name.endswith(CONTINUATION):
                pending = rec
                continue
            out.append(rec)
        if pending is not None:
            out.append(pending)
        return out

    def stab_text(self, isym):
        """The whole string of the stab at symbol `isym`, continuations joined.

        What a citation of one declaration should show: `symbol_name` of a
        continued stab is only its first fragment.
        """
        from srcsdk.bin.stabs import CONTINUATION
        k = isym - self.isymBase
        text = self.symbol_name(self._md.symbol(isym))
        while text.endswith(CONTINUATION):
            k += 1
            while k < self.csym and (self._md.symbol(self.isymBase + k).index & STAB_MASK) != STAB_MARK:
                k += 1
            if k >= self.csym:
                break
            text = text[:-1] + self.symbol_name(self._md.symbol(self.isymBase + k))
        return text

    def uses_stabs(self):
        """Whether this file carries the `@stabs` marker.

        231 of the 1,129 files do not. That is not a defect: a translation unit
        compiled without `-g`, or an assembly file, has native ECOFF procedure
        records and no stabs, and Explorer should say so rather than show an
        empty type list and let the user guess.

        Scans the file's whole symbol range. Checking only the first few was
        faster and wrong — it found 898 markers where the whole-table census
        counts 979, because the marker is not always the second symbol.
        """
        for k in range(self.csym):
            s = self._md.symbol(self.isymBase + k)
            if (s.index & STAB_MASK) == STAB_MARK and (s.index & 0xFF) == 0 \
                    and self._md.string(self.issBase + s.iss) == STABS_SYMBOL:
                return True
        return False

    def __repr__(self):
        return ("File(%d, %r, %s, %d symbols, %d procedures)"
                % (self.index, self.name, self.language(), self.csym, self.cpd))


class Mdebug(object):
    """A parsed `.mdebug`: its header, its tables and its string spaces."""

    def __init__(self, blob, base, size):
        self.blob = blob
        self.base = base
        self.size = size
        self.header = Header(blob, base)
        bad = self.header.check(len(blob))
        if bad:
            raise MdebugError("HDRR table offsets are inconsistent: "
                              + "; ".join(bad))
        h = self.header
        # Offsets in an HDRR are **section-relative in some producers and
        # file-relative in others.** Rather than guess, try section-relative and
        # fall back, checking that the result actually looks like a string table.
        self.ss_at = self._locate(blob, h.cbSsOffset, h.issMax)
        self.ss_ext_at = self._locate(blob, h.cbSsExtOffset, h.issExtMax)
        self.local_strings = (blob[self.ss_at:self.ss_at + h.issMax]
                              if self.ss_at is not None else b"")
        self.ext_strings = (blob[self.ss_ext_at:self.ss_ext_at + h.issExtMax]
                            if self.ss_ext_at is not None else b"")
        #: Whichever base the string table resolved to is the base every other
        #: table uses. Deciding it once, from the one table whose contents can be
        #: recognized, avoids asking the same question per table and getting
        #: different answers.
        self.rel = 0 if (self.ss_at is None or self.ss_at == h.cbSsOffset) else base
        self._files = None

    def _locate(self, blob, off, count):
        """Where a string table really is: file-relative, or section-relative.

        Returns the absolute offset, or None. Decided by *reading* the candidate
        rather than by trusting either convention, because both exist in the wild
        and getting it wrong reads plausible garbage instead of failing.
        """
        if not count:
            return None
        for cand in (off, self.base + off):
            if 0 <= cand and cand + count <= len(blob):
                chunk = blob[cand:cand + 4096]
                printable = sum(1 for c in bytearray(chunk)
                                if 32 <= c < 127 or c == 0)
                if printable > len(chunk) * 0.9:
                    return cand
        return None

    # -- record access ------------------------------------------------------
    def string(self, iss):
        """One NUL-terminated name from the local string table.

        `iss` is a byte index, and in this producer it is an index into one flat
        table shared by every file (`FDR.issBase` is 0 throughout). The general
        form `issBase + iss` is used anyway, because a producer that does scope
        its strings per file would otherwise be read wrongly and silently.
        """
        if self.ss_at is None or iss < 0:
            return ""
        a = self.ss_at + iss
        if a >= len(self.blob):
            return ""
        e = self.blob.find(b"\0", a)
        if e < 0:
            e = len(self.blob)
        return self.blob[a:e].decode("latin1", "replace")

    def symbol(self, i):
        """One `SYMR` by index."""
        iss, value, bits = struct.unpack_from(
            "<iiI", self.blob, self.rel + self.header.cbSymOffset + i * SYMR_SIZE)
        return Symbol(iss, value, bits & 0x3F, (bits >> 6) & 0x1F,
                      (bits >> 12) & 0xFFFFF)

    def procedure(self, i):
        """One `PDR` by index."""
        at = self.rel + self.header.cbPdOffset + i * PDR_SIZE
        v = struct.unpack_from("<9i2h3i", self.blob, at)
        return Procedure(*v)

    def external(self, i):
        """One `EXTR` by index — a symbol visible to the linker."""
        at = self.rel + self.header.cbExtOffset + i * EXTR_SIZE
        flags, ifd = struct.unpack_from("<Hh", self.blob, at)
        iss, value, bits = struct.unpack_from("<iiI", self.blob, at + 4)
        return External(bool(flags & 1), bool(flags & 2), bool(flags & 4), ifd,
                        Symbol(iss, value, bits & 0x3F, (bits >> 6) & 0x1F,
                               (bits >> 12) & 0xFFFFF))

    def aux(self, i):
        """One `AUXU`, as its raw word. Interpretation depends on context.

        Left raw on purpose. An `AUXU` is a union whose meaning comes from the
        symbol that referred to it, so decoding one in isolation would be
        inventing a reading. In a STABS-bearing build this table is nearly empty
        anyway.
        """
        return struct.unpack_from(
            "<I", self.blob, self.rel + self.header.cbAuxOffset + i * AUX_SIZE)[0]

    def files(self):
        """Every `FDR`, in order. Built once and cached."""
        if self._files is None:
            at = self.rel + self.header.cbFdOffset
            self._files = [File(self, i, self.blob, at + i * FDR_SIZE)
                           for i in range(self.header.ifdMax)]
        return self._files

    def file_of(self, isym):
        """Which file owns a local symbol index, or None.

        A linear scan would be 1,129 comparisons per lookup; the ranges are
        sorted and contiguous, so this bisects.
        """
        fs = self.files()
        lo, hi = 0, len(fs) - 1
        while lo <= hi:
            mid = (lo + hi) // 2
            f = fs[mid]
            if isym < f.isymBase:
                hi = mid - 1
            elif isym >= f.isymBase + f.csym:
                lo = mid + 1
            else:
                return f
        return None

    def externals(self):
        """Every `EXTR` with its name — the build's global symbol table.

        12,949 entries here, with addresses. This is the table that can be joined
        against `B4EXTERN.MAP`, and agreement between them is two independent
        witnesses to the same address.
        """
        out = []
        for i in range(self.header.iextMax):
            e = self.external(i)
            a = self.ss_ext_at
            nm = ""
            if a is not None and 0 <= e.sym.iss:
                at = a + e.sym.iss
                end = self.blob.find(b"\0", at)
                nm = self.blob[at:end if end >= 0 else len(self.blob)].decode(
                    "latin1", "replace")
            out.append((nm, e))
        return out

    def procedure_symbols(self):
        """[Function] for every procedure the ECOFF side declares.

        Native ECOFF, not STABS: a `PDR` per procedure, paired with the `stProc`
        or `stStaticProc` symbol that names it. 15,919 of them, which is a name
        and an address for every function in the build — the same product a link
        map gives, from a different table, in the same file.

        Three details, each measured against the ELF `.symtab` in the same image
        rather than assumed, because an address is the one thing in this project
        that is never characterized from a single table:

        * **`PDR.isym` is file-relative.** `isymBase + isym` names an `stProc`
          symbol for all 15,919; the absolute reading names the wrong symbol.
        * **`PDR.adr` is relative to `FDR.adr`.** On its own it agrees with
          `.symtab` **zero** times; added to the file's address it agrees 11,167
          times. `SYMR.value` is already absolute and agrees 11,170 times, so
          that is what this returns.
        * **`value == -1` marks a procedure that is not in the image.** 4,615 of
          the 15,919: dead-stripped functions, duplicate template instantiations,
          and inlined accessors that were compiled, described, and then never
          emitted. `.mdebug` therefore documents code that **is not in the
          executable**, which for a project that catalogs cut content is a
          feature rather than noise.
          **Not for an assembler object linked whole** (corrected 2026-09-23):
          every `value == -1` procedure of `klib.s` -- 79 on Revenge, 82 on
          Dominator, and 76 on NFS Most Wanted Alpha 124 -- is present at the
          address its line table predicts (`FDR.adr` plus four bytes per
          decoded word before it), as the `addiu v1,zero,N; syscall; jr ra;
          nop` stub of its own syscall, and carries no `.symtab` name at all.
          "Its own" is checked by identity, not by shape: where the name
          states a number (a kernel name, or the digits of `RFUnnn`), the
          stub's `N` equals it, 71 of 71 over the three builds, and 0 of 71
          at the neighboring stubs 16 bytes either side. For those,
          `discarded` means "no symbol value", not "no code". Checked on
          2026-09-23; pinned by `tests/test_mdebug_q15_claims.py`.

        `PDR.adr` is the *wrong* discriminator, and the two disagree on 559
        procedures — worth stating because `PDR.adr == -1` was the obvious
        choice and it is not the right one. Those 559 have `value == -1` yet a
        large positive `PDR.adr`, and three things about them line up: the
        address is **not 4-aligned**, so it cannot be a MIPS entry point;
        several procedures share one value; and the names are almost all trivial
        accessors (`GetStageLogic`, `SetNumLaps`, `HasStageFinished`). That is
        consistent with inlining, and `discarded` reports them as absent because
        that much is measured. What `PDR.adr` holds for them is **not known** and
        the field is preserved so the question stays answerable.
        """
        out = []
        for f in self.files():
            for k in range(f.cpd):
                pdr = self.procedure(f.ipdFirst + k)
                i = f.isymBase + pdr.isym
                if not (0 <= i < self.header.isymMax):
                    continue
                s = self.symbol(i)
                if s.st not in (6, 14):                  # stProc, stStaticProc
                    continue
                out.append(Function(self.string(f.issBase + s.iss),
                                    s.value & 0xFFFFFFFF, f, pdr,
                                    s.st == 14, s.value == -1))
        return out

    def stab_census(self):
        """{stab code: count} over every symbol — cheap, and diagnostic.

        `N_LBRAC` and `N_RBRAC` must come out **equal**: every opened scope is
        closed. That is a whole-table oracle costing one pass, and it is what
        confirmed the 0x8F300 mark rather than a plausible alternative.
        """
        c = collections.Counter()
        blob, at = self.blob, self.rel + self.header.cbSymOffset
        for i in range(self.header.isymMax):
            bits, = struct.unpack_from("<I", blob, at + i * SYMR_SIZE + 8)
            idx = (bits >> 12) & 0xFFFFF
            if (idx & STAB_MASK) == STAB_MARK:
                c[idx & 0xFF] += 1
        return dict(c)

    # -- the line-number stream ---------------------------------------------
    def line_table_at(self):
        """Absolute offset of the packed line stream, or None if it is absent.

        Uses the same `rel` base every other table uses, decided once from the
        string table. Returns None rather than 0 when `cbLine` is 0, because a
        producer that emitted no line numbers and a producer whose line table
        starts at offset 0 are different facts.
        """
        h = self.header
        if not h.cbLine:
            return None
        a = self.rel + h.cbLineOffset
        return a if 0 <= a and a + h.cbLine <= len(self.blob) else None

    def line_numbers(self, ifd=None):
        """[Line] decoded from the packed byte stream, per procedure.

        The encoding, from binutils `include/coff/sym.h` and gdb's
        `mdebugread.c:parse_lines`: one byte per entry, low nibble = instruction
        words covered minus one, high nibble = a **signed** line delta. Nibble 8
        reads as -8 and is an escape meaning "the delta is the next two bytes,
        big-endian". Deltas accumulate from `PDR.lnLow`.

        Measured, not assumed
        ---------------------
        Two oracles inside the file itself, and they are independent of the
        decode:

        * **`PDR.iline` is a running instruction index, file-relative.** Walking
          a file's procedures in order and summing the decoded `n_instructions`
          must reproduce each next procedure's `iline`. It does, **146 of 146**
          on Revenge and 146 of 146 on Dominator.
        * **`PDR.lnLow`/`lnHigh` bound the result.** Every decoded line falls
          inside them for 146 of 146, and the first procedure of `crt0.s` opens
          on exactly 354 and closes on exactly 524, which are its stated bounds.

        `FDR.cline` is *not* usable as a third oracle and that is a fact about
        the producer: it agrees for `crt0.s`, `klib.s` and `tlbtrap.s` and reads
        4 for `mipsstack.s`, whose four bytes decode to six instructions and
        whose own second `PDR.iline` is 3. `HDRR.ilineMax` is the sum of
        `cline`, so it inherits the same two-instruction understatement — 909
        against a decoded 911. The PDR fields are believed over the FDR ones
        because two of them agree with each other and with the bytes.

        The two-byte escape never fires in the two **Burnout** builds (0
        escapes over Revenge and Dominator). **It fires once in NFS Most Wanted
        Alpha 124** (corrected 2026-09-23): `crt0.s` `_start`, entry 126, file
        offset 5,633,066, bytes `80 00 17`. Read big-endian, as this does, the
        delta is +23 and the procedure's largest line is exactly its `lnHigh`,
        239; read little-endian it would be +5,888 and leave the procedure's
        bounds. That is the first real-data exercise of the escape's byte
        order, and it supports the big-endian reading (correlated -- one
        record). This paragraph used to say the escape never fired anywhere
        in the corpus; that was stated for two builds, not measured for
        three. Checked on 2026-09-23; pinned by
        `tests/test_mdebug_q15_claims.py`.

        What is actually here is small and the smallness is the finding: **878
        entries covering 911 instructions**, over **4 of 1,129** translation
        units on Revenge and 4 of 341 on Dominator, all of them hand-written
        assembly (`crt0.s`, `mipsstack.s`, `klib.s`, `tlbtrap.s`) — the same
        four files, the same 878 bytes, on both builds. No C++ unit carries a
        line number in either build, because this producer encapsulates STABS
        and emits **zero** `N_SLINE` stabs. Line-to-address mapping for game
        code is not in this file to be extracted.

        **878 is the entry count and 909 is not.** The two are different
        measurements of the same region and an earlier draft of this docstring
        conflated them: 909 is `HDRR.ilineMax` = the sum of `FDR.cline`, a
        declared count of *instructions*; 878 is the number of one-byte records
        decoded. Every byte is accounted for — `sum(FDR.cline)`'s regions are
        138 + 4 + 552 + 184 = 878 bytes, consumed exactly, and `HDRR.cbLine` is
        880 because the section pads the region to a 4-byte boundary. Stated at
        this length because a count that is 3.5% off looks like a decoder that
        drops records, and it is not one.
        """
        base0 = self.line_table_at()
        out = []
        if base0 is None:
            return out
        named = {}
        for fn in self.procedure_symbols():
            named.setdefault(getattr(fn.file, "index", fn.file), {})[
                fn.pdr.adr, fn.pdr.isym] = fn
        files = ([self.files()[ifd]] if ifd is not None else self.files())
        blob = self.blob
        for f in files:
            if not f.cbLine:
                continue
            fbase = base0 + f.cbLineOffset
            pdrs = [self.procedure(f.ipdFirst + k) for k in range(f.cpd)]
            for j, pdr in enumerate(pdrs):
                if pdr.iline == -1 or pdr.lnLow == -1 or pdr.lnHigh == -1:
                    continue
                nxt = pdrs[j + 1].cbLineOffset if j + 1 < len(pdrs) else f.cbLine
                i = fbase + pdr.cbLineOffset
                halt = min(fbase + nxt, base0 + self.header.cbLine)
                proc = named.get(f.index, {}).get((pdr.adr, pdr.isym))
                lineno, word, ordinal = pdr.lnLow, 0, 0
                while i < halt:
                    b = blob[i]
                    i += 1
                    count = b & 0x0F
                    delta = b >> 4
                    if delta >= 8:
                        delta -= 16
                    if delta == -8:                  # escape: two more bytes
                        if i + 2 > halt:
                            break
                        delta = (blob[i] << 8) | blob[i + 1]
                        if delta >= 0x8000:
                            delta -= 0x10000
                        i += 2
                    lineno += delta
                    out.append(Line(f.index, f.ipdFirst + j, proc, ordinal,
                                    word * 4, lineno, count + 1))
                    word += count + 1
                    ordinal += 1
        return out

    # -- the STABS layer ----------------------------------------------------
    def locals(self, ifd=None):
        """[Local] — every parameter and block-scope variable, per procedure.

        This is the half of the STABS stream that `declarations()` throws away.
        A stab's descriptor decides which table it belongs in: `t`/`T`/`Tt` are
        types, `G`/`S`/`V` are statics, and everything else on a `N_RSYM`,
        `N_LSYM` or `N_PSYM` is local to the procedure that `N_FUN` opened.
        224,401 records across the two Gen 3 builds, against 30,108 functions
        that until now had a mangled signature and no argument names.

        Attribution is by position in the stab stream, which is how the format
        expresses it: a named `N_FUN` opens a procedure, parameters follow, then
        `N_LBRAC` ... locals ... `N_RBRAC`, then an `N_FUN` with an **empty**
        name closes it carrying the procedure's size in its value. So `func` is
        the last named `N_FUN` still open. 114,087 of Revenge's 116,077 records
        land inside one and 1,990 do not; the orphans keep `func=None` rather
        than being dropped, because a record whose owner could not be determined
        is evidence about the stream, not noise. (corrected 2026-09-26,
        SRC-RTC-SDKFIX lane A: those 1,990 orphans, and Dominator's 157, were
        fragments of continued stab strings read as locals, and 2 more fragments
        sat inside procedures; with continuations joined Revenge holds 114,085
        records and Dominator 108,167, 222,252 in all, and every one lands inside
        a procedure. The rule for an orphan stands.)

        `depth` is `N_LBRAC` nesting at the point of declaration, so a parameter
        is depth 0 and a variable in a nested block is 2 or more. That is what
        distinguishes two same-named locals in sibling scopes, which is
        otherwise impossible to tell apart.

        Scoped by `ifd` for the same reason `declarations()` is: the whole build
        is a few hundred thousand stab strings and one file is a few hundred.
        """
        from srcsdk.bin import stabs
        files = ([self.files()[ifd]] if ifd is not None else self.files())
        out = []
        for f in files:
            func, depth, ordinal = None, 0, 0
            # `f.stabs()` joins continued strings (2026-09-26); a local's type
            # may be long enough to be continued (Revenge has one `N_RSYM`).
            for s in f.stabs():
                code = s.code
                if code == STAB_FUN:
                    nm = s.name
                    # An empty name is the closing marker, not a procedure.
                    func = nm.split(":", 1)[0] if nm else None
                    depth, ordinal = 0, 0
                    continue
                if code == STAB_LBRAC:
                    depth += 1
                    continue
                if code == STAB_RBRAC:
                    depth = max(0, depth - 1)
                    continue
                if code not in STAB_LOCAL_CODES:
                    continue
                fld = stabs.parse(s.name)
                desc = fld.descriptor or ""
                if desc not in LOCAL_STORAGE:
                    continue                       # a type or a static: not ours
                out.append(Local(
                    f.index, s.isym, ordinal, func, code, desc,
                    fld.name, stabs.typeref(fld.type), s.value,
                    LOCAL_STORAGE[desc], desc in LOCAL_PARAM_DESCRIPTORS,
                    depth, fld.value if desc == "c" else None,
                    register_file(s.value)
                    if LOCAL_STORAGE[desc] == "register" else None))
                ordinal += 1
        return out

    def declarations(self, ifd=None):
        """[(File, stabs.Field)] for every declaring stab.

        Scoped to one file when `ifd` is given, which is the way to use it: the
        whole build is 310,051 `N_LSYM` stabs and parsing all of them costs
        minutes, while one file costs milliseconds and is usually the question.
        """
        from srcsdk.bin import stabs
        files = ([self.files()[ifd]] if ifd is not None else self.files())
        out = []
        for f in files:
            for s in f.stabs():
                if s.code in STAB_DECLARING:
                    out.append((f, stabs.parse(s.name)))
        return out

    def layouts(self, ifd=None):
        """{name: stabs.Type} for every aggregate declared, first wins.

        "First wins" is deliberate and is the same rule `types()` uses. Every
        translation unit that includes a header redeclares its types with fresh
        ids, so the same struct appears hundreds of times; the declarations are
        identical, and keeping the first keeps the count meaningful.
        """
        out = {}
        for _f, fld in self.declarations(ifd):
            t = fld.type
            if getattr(t, "kind", None) in ("struct", "union", "enum") \
                    and fld.name and fld.name not in out:
                out[fld.name] = t
        return out

    def resolve(self, f, tid, depth=0):
        """A type id, in one file's scope → `stabs.Type`, or None.

        STABS ids are per translation unit, so resolution *must* be scoped to a
        file. This walks that file's declaring stabs to find the id's definition.
        Linear per call and cached per file, because a file declares a few
        hundred types and building the whole build's map costs far more than any
        caller needs.
        """
        from srcsdk.bin import stabs
        key = ("_idmap", f.index)
        cache = getattr(self, "_idcache", None)
        if cache is None:
            cache = self._idcache = {}
        if key not in cache:
            m = {}
            for s in f.stabs():
                if s.code not in STAB_DECLARING:
                    continue
                fld = stabs.parse(s.name)
                # **Nested definitions count.** `__pfn:25=*22,32,32;` declares id
                # 25 inside a member, and most scalar and pointer ids exist only
                # that way — indexing top-level declarations alone left members
                # rendering as "type id 25" with nothing to resolve them to.
                # Method types count too (`methods=True`): the `this` pointer and
                # many argument types are defined only inside a method's type.
                for t in stabs.walk(fld.type, methods=True):
                    if t.id is not None and t.id not in m:
                        m[t.id] = t
            cache[key] = m
        return cache[key].get(tid)

    def names(self):
        """Every NUL-separated name in both string tables, deduplicated."""
        out = set()
        for tab in (self.local_strings, self.ext_strings):
            for s in tab.split(b"\0"):
                if len(s) >= 3:
                    try:
                        out.add(s.decode("latin1"))
                    except Exception:                    # noqa: BLE001
                        pass
        return out

    def search(self, pattern):
        """Names matching a regular expression, sorted."""
        rx = re.compile(pattern)
        return sorted(n for n in self.names() if rx.search(n))

    def source_files(self):
        """Names that look like source paths — the build's own file tree."""
        return sorted(n for n in self.names()
                      if re.search(r"\.(?:c|cpp|cc|h|hpp|s|asm)$", n, re.I))

    def types(self):
        """{name: STABS definition} for every declared type, deduplicated.

        `.mdebug` carries **STABS** in its string table, so a name is not just a
        name: `Foo:T12=s48bar:1,0,32;baz:2,32,16;;` is a struct called `Foo` of
        `sizeof` 48 with two fields at stated bit offsets. That is strictly more
        than a C header gives, because a header does not tell you what the
        compiler actually laid out.

        Deduplication matters and is not cosmetic. Every translation unit that
        includes a type redeclares it with a different type id, so
        `RwaAsyncLoadStatus` appears **thousands** of times as
        `RwaAsyncLoadStatus:t10205`, `:t10331`, `:t10528`… A raw name search
        reported 16,805 "matches" for `Rwa` where there are **122 distinct
        types**. Keyed by name, the id is discarded and the count becomes
        meaningful.
        """
        out = {}
        for n in self.names():
            m = _STABS.match(n)
            if m and m.group(1) not in out:
                out[m.group(1)] = m.group(4)
        return out

    def structs(self):
        """{name: sizeof} for every STABS struct or union with a stated size.

        The single most useful projection of a `.mdebug`: a size is a fact a
        parser can be checked against, and this project's whole method is
        checking a declared number against a measured one.
        """
        out = {}
        for name, defn in self.types().items():
            m = re.match(r"[su](\d+)", defn)
            if m:
                out[name] = int(m.group(1))
        return out

    def enums(self):
        """{name: [(member, value)]} for every STABS enumeration."""
        out = {}
        for name, defn in self.types().items():
            if not defn.startswith("e"):
                continue
            members = []
            for part in defn[1:].split(","):
                if ":" in part:
                    k, _, v = part.partition(":")
                    try:
                        members.append((k, int(v)))
                    except ValueError:
                        pass
            if members:
                out[name] = members
        return out

    def prefixes(self, n=24):
        """Commonest identifier prefixes: a cheap map of the namespace."""
        c = collections.Counter()
        for nm in self.names():
            m = re.match(r"([A-Za-z_][A-Za-z0-9_]{1,7})", nm)
            if m:
                c[m.group(1)] += 1
        return c.most_common(n)

    def __repr__(self):
        return "Mdebug(%r, %d local / %d external string bytes)" % (
            self.header, len(self.local_strings), len(self.ext_strings))


def read(blob):
    """An ELF image → `Mdebug`, or raise `MdebugError`."""
    loc = section(blob)
    if loc is None:
        raise MdebugError("no .mdebug section in this image")
    off, size = loc
    return Mdebug(blob, off, size)
