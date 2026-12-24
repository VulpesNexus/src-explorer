"""
srcsdk.bin.linkmap — SN Systems linker maps.

A link map is an independent witness. It is produced by the **linker**, from the
same objects the compiler described, and it answers the one question a debug
section answers badly: what the final image actually contains, at what address,
under what name.

`B4EXTERN.MAP` (2.40 MB) ships beside Burnout Revenge's July 14 2005 prototype.
Its format is the SN Systems `ps2link` map, four indentation levels deep:

    Address  Size     Align Out     In      File    Symbol
    00100240 00332dd4    40 .text                              ← segment
    00100240 00000010     8         .text                      ← section
    00100250 00000718     8                 ...B4AsyncDataLoader.obj
    00100250 0000004c     0                         CB4AsyncDataLoader::Construct(void)

The level is the indentation of the name, and it is exact: 1, 9, 17 or 25 spaces
after the align column. Nothing here guesses at nesting.

Why this matters more than "another list of addresses"
------------------------------------------------------
**The map is demangled.** `CB4AsyncDataLoader::QueueLoadRequest(const char *,
bool *, void *, unsigned int)` — the linker printed the signature, parameter
types included. The SDK cannot produce that: `bin.cfront` reads CodeWarrior
mangling and this build is GNU g++ 2.x, which mangles differently
(`two-mangling-dialects`). So joining `.mdebug`'s **mangled** procedure names to
this file's **demangled** ones *by address* hands the SDK a demangled name table
for 12,000 functions without a demangler existing.

That join is also the cross-check. Two producers, two tables, one address each:
agreement raises both, and a disagreement is a finding rather than a rounding
error.

It also lists what the debug section cannot
-------------------------------------------
`UNDEFINED` names the imports the image expects from the runtime (`scePadInit`
and friends). And the map carries **VU microcode symbols** — `.vu.3`,
`_$SkinningLoop`, `_$ADLoDupBatchRestart` — which is the naming for the
`.DVP.overlay` sections nothing else in the corpus explains.

Stdlib-only. No I/O at import time.
"""
import collections
import re
import struct

#: One entry line: address, size, align, then a name whose indentation says what
#: kind of thing it is. Align is **hexadecimal** — `eb` occurs, and requiring
#: decimal silently dropped 2,391 lines including every VU microcode symbol.
#: (Re-measured 2026-09-03: this comment had said "2,399"; the drop is exactly
#: 2,391 rows, align `eb` 2,282 / `e9` 75 / `e8` 32 / `ea` 2, all at level 25.)
_ENTRY = re.compile(r"^([0-9a-fA-F]{8}) ([0-9a-fA-F]{8})\s+([0-9a-fA-F]+)( +)(\S.*?)\s*$")

#: Indentation of the name field → what the name is. Measured, not assumed: the
#: histogram over `B4EXTERN.MAP` is exactly {1: 85, 9: 107, 17: 5090, 25: 20023}.
#:
#: 2026-09-03 — this line read `25: 17632` and contradicted its own code. 17,632
#: is the level-25 count *before* the hex-align fix two lines above; the fix
#: recovered 2,391 rows and nobody re-ran the histogram. Re-measured with
#: `_ENTRY` as it stands: {1: 85, 9: 107, 17: 5090, 25: 20023}, 25,305 matched
#: lines and 8 unmatched banner lines over the 2,396,710-byte file. The stale
#: 17,632 is still the live answer of `Software/symbols/linkmaps.py`, which is
#: a second implementation that never got the fix — corrected the same day.
LEVELS = {1: "segment", 9: "section", 17: "object", 25: "symbol"}


class LinkMapError(Exception):
    """The text is not a link map this reader understands."""


Entry = collections.namedtuple("Entry", "address size align level name object section")


class LinkMap(object):
    """A parsed SN Systems link map."""

    def __init__(self, text):
        self.segments = []
        self.sections = []
        self.objects = []
        self.symbols = []
        self.undefined = []
        #: Every build path the map states. Populated by `_parse` from the
        #: object column; `MetrowerksLinkMap` fills it from `.cpp` names
        #: instead. **Added 2026-09-03** — `core.witness.source_paths()` reads
        #: `self._map.sources` and this attribute existed only on the
        #: Metrowerks subclass, so the capability matrix published
        #: `paths 0` for `B4EXTERN.MAP` and the three B3 binary maps while
        #: their readers held 1,322 / 494 / 486 / 515 distinct object paths.
        #: The reader had been fixed; the surface that publishes it had not.
        self.sources = set()
        self._by_address = None
        self._parse(text)

    def _parse(self, text):
        section = obj = None
        in_undefined = False
        seen = 0
        for raw in text.split("\n"):
            line = raw.rstrip("\r")
            if not line.strip():
                continue
            stripped = line.strip()
            if stripped == "UNDEFINED":
                in_undefined = True
                continue
            m = _ENTRY.match(line)
            if m is None:
                # The UNDEFINED block is names with no address, indented to the
                # symbol column. Anything else unmatched is a banner.
                if in_undefined and line.startswith(" "):
                    self.undefined.append(stripped)
                continue
            in_undefined = False
            seen += 1
            addr = int(m.group(1), 16)
            size = int(m.group(2), 16)
            align = int(m.group(3), 16)
            level = LEVELS.get(len(m.group(4)))
            name = m.group(5)
            if level is None:
                continue
            e = Entry(addr, size, align, level, name, obj, section)
            if level == "segment":
                self.segments.append(e)
                section = obj = None
            elif level == "section":
                section = name
                self.sections.append(e)
                obj = None
            elif level == "object":
                obj = name
                self.objects.append(e)
                self.sources.add(name)
            else:
                self.symbols.append(e)
        if not seen:
            raise LinkMapError("no address/size/align entries found; this does "
                               "not look like an SN Systems link map")

    # -- lookups -------------------------------------------------------------
    def by_address(self):
        """{address: [Entry]} over symbols only.

        A list rather than one entry, because several symbols legitimately share
        an address: `__gnu_compiled_cplusplus` is a zero-size marker emitted at
        the start of every translation unit, and a zero-size label sits on top of
        whatever follows it. Collapsing them would silently pick one.
        """
        if self._by_address is None:
            d = collections.defaultdict(list)
            for e in self.symbols:
                d[e.address].append(e)
            self._by_address = dict(d)
        return self._by_address

    def function_at(self, address):
        """The best symbol naming code at `address`, or None.

        Prefers a symbol with a non-zero size: at a translation unit's first
        address there is also a zero-size `__gnu_compiled_cplusplus` marker, and
        returning that instead of the function would be worse than returning
        nothing.
        """
        hits = self.by_address().get(address)
        if not hits:
            return None
        sized = [e for e in hits if e.size]
        return (sized or hits)[0]

    def objects_by_stem(self):
        """{lowercased object basename without extension: Entry}.

        The join to a `.mdebug` file descriptor: the linker names
        `...\\B4AsyncDataLoader.obj` where the compiler names
        `<BUILD_SOURCE>/B4AsyncDataLoader.cpp`. Same translation unit,
        two spellings, and the stem is what they share.
        """
        out = {}
        for e in self.objects:
            base = e.name.replace("\\", "/").rsplit("/", 1)[-1]
            stem = base.rsplit(".", 1)[0].lower()
            out.setdefault(stem, e)
        return out

    def __repr__(self):
        return ("LinkMap(%d segments, %d sections, %d objects, %d symbols, "
                "%d undefined)" % (len(self.segments), len(self.sections),
                                   len(self.objects), len(self.symbols),
                                   len(self.undefined)))


#: --- the binary dialect -------------------------------------------------
#:
#: Burnout 3's June 8 2004 prototype ships **three** maps that are not text at
#: all: `B3O0PCH.MAP`, `B3DEBUG.MAP`, `B3INTERN.MAP` — three link
#: configurations of one game, 31,320 records between them. They had been
#: cataloged as link maps and never read, because opening one shows mostly
#: `0xCD`.
#:
#: The layout closes exactly on all three:
#:
#:     +0  u32   version = 1
#:     +4  u32   record count
#:     +8  record[count], stride 264:
#:           +0   u32   address
#:           +4   u32   size
#:           +8   char[256]  "name" or "name\t(object)", NUL-terminated,
#:                           **0xCD-filled** to the end of the record
#:
#: `8 + count * 264 == filesize` on B3O0PCH (12,193), B3DEBUG (9,488) and
#: B3INTERN (9,639), which is what promotes the stride from a guess to a read.
#:
#: **The 0xCD fill names the tool.** It is MSVC's debug-heap "uninitialised"
#: byte, so these were written on Windows by a program that emitted a fixed
#: struct straight out of an unzeroed buffer — the same fingerprint the Value
#: Database analysis found in `.bgv` allocator slack. It is padding, never data.
#:
#: Like the text dialect, **the names are demangled**: `operator delete(void*)`,
#: `std::exception::~exception()`,
#: `__DecodeUnsignedNumber(char*,unsigned int*)`.
BINARY_STRIDE = 264
BINARY_VERSION = 1
BINARY_PAD = 0xCD


def _looks_binary(blob):
    """True when `blob` is the binary dialect, decided by arithmetic only.

    Deliberately not a magic test — there is no magic. A four-byte 1 is a
    terrible signature on its own (`RF4`), so the version is required to agree
    with a record count that accounts for **every remaining byte**.
    """
    if len(blob) < 8:
        return False
    version, count = struct.unpack_from("<II", blob, 0)
    if version != BINARY_VERSION or not count:
        return False
    return 8 + count * BINARY_STRIDE == len(blob)


class BinaryLinkMap(LinkMap):
    """The binary dialect, presented through the same interface as the text one.

    Two honest differences from `LinkMap`, both consequences of the format:

    * **No alignment column.** `align` is 0 throughout; the format does not
      record it. Zero here means *absent*, not *byte-aligned*.
    * **No nesting, and none is invented.** The text dialect infers an
      object from the preceding indented line; here every record carries its
      own `(object)` field, so the attribution is read rather than inferred.
      `.text (LIBGRAPH.A graph002.o/)` is followed by records belonging to
      `graph003.o`, so a run-based reading would have been wrong — which is
      why grouping is not attempted.
      *Correction, 2026-09-25 (SRC-XT-EXH, XC-16):* "every record carries its
      own `(object)` field" is true of C and assembler records only. In the
      three Burnout 3 binary maps every demangled C++ name has no token unless
      it was cut at 127 characters (4,735 of 8,350 function records in
      B3DEBUG, 4,738 of 8,419 in B3INTERN, 7,402 of 11,049 in B3O0PCH); their
      owners are recovered, labeled inferred, in atlas class
      `b3_object_graph_v1` (`dbgq fn` shows them), not by this reader.

    `segments` is always empty: the format names sections and symbols only.
    """

    def __init__(self, blob):
        self.segments = []
        self.sections = []
        self.objects = []
        self.symbols = []
        self.undefined = []
        self.sources = set()          # see LinkMap.__init__, 2026-09-03
        self._by_address = None
        self._parse_binary(blob)

    def _parse_binary(self, blob):
        if not _looks_binary(blob):
            raise LinkMapError(
                "not the binary link-map dialect: expected version 1 and a "
                "record count covering the file exactly (8 + n*%d)"
                % BINARY_STRIDE)
        count = struct.unpack_from("<I", blob, 4)[0]
        seen_objects = {}
        for i in range(count):
            off = 8 + i * BINARY_STRIDE
            address, size = struct.unpack_from("<II", blob, off)
            field = blob[off + 8:off + BINARY_STRIDE]
            end = field.find(b"\x00")
            text = field[:end if end >= 0 else len(field)].decode("latin-1")
            name, _, obj = text.partition("\t")
            obj = obj.strip().strip("()").strip() or None
            # A name beginning with '.' is a section record — measured, not
            # assumed: 358 of B3O0PCH's 12,193 records, every one of them a
            # linker section name.
            level = "section" if name.startswith(".") else "symbol"
            e = Entry(address, size, 0, level, name, obj, None)
            if level == "section":
                self.sections.append(e)
            else:
                self.symbols.append(e)
            if obj is not None and obj not in seen_objects:
                seen_objects[obj] = Entry(address, 0, 0, "object", obj,
                                          None, None)
                self.sources.add(obj)
        self.objects = list(seen_objects.values())


#: The Metrowerks dialect's own header, and its two data shapes.
#:
#:     # Link map of ENTRYPOINT
#:       3] name (func,global) found in Source.cpp      ← reference tree
#:     # Unreferenced symbols:
#:     #>001000E0          _stack (linker command file)  ← linker-defined
#:       001000E0 00000024 .text  mwInit\t(mwUtils_PS2.c)  ← the address table
_MW_HEADER = "# Link map of"
_MW_ENTRY = re.compile(
    r"^  ([0-9A-Fa-f]{8}) ([0-9A-Fa-f]{8}) (\S+)\s+(.*?)(?:\t\((.*?)\s*\))?\s*$")
_MW_REF = re.compile(r"^\s*(\d+)\] (.*?) \((\w+),(\w+)\) found in (.*?)\s*$")
_MW_LINKER = re.compile(r"^#>([0-9A-Fa-f]{8})\s+(\S+)")


class MetrowerksLinkMap(LinkMap):
    """The CodeWarrior/Metrowerks dialect — a **fourth**, and the richest.

    `bin.linkmap`'s note records three dialects: Burnout 3's binary maps,
    `B4EXTERN.MAP`, and "the CodeWarrior tree". This is that third one actually
    read, and it turned out to be the most informative artifact of the four:
    every symbol arrives with an address, a size, a section, **a demangled C++
    signature** and the source file it came from --

        00200
        9F0 00000194 .text CSoundCar::Setup(ESoundCarType,ECarID,CRaceCar*,int)
                                                              (SoundCar.cpp)

    -- plus a reference tree saying *why* each object was linked in, a list of
    symbols the linker discarded, and the linker-defined symbols that fix the
    heap and stack.

    **This was found by the witness sweep, not by looking for it.** `read()`
    handed `SLUS_204.MAP` to the SN Systems parser, which correctly reported
    that it saw no `address size align` lines, and the project's single richest
    attribution artifact had been unreadable by the SDK the whole time. A
    reader in `archaeology/mapfile.py` does parse it and is not part of the
    SDK; it also still names the corpus directory the 2026-07-29
    reorganization retired, so it cannot open the file today either.
    """

    def __init__(self, text):
        self.references = []
        self.unreferenced = []
        self.linker_defined = []
        self.sources = set()
        LinkMap.__init__(self, text)

    def _parse(self, text):
        section_of = {}
        #: `(v_addr, p_addr, size, name)` rows of the trailing "# Memory map:"
        #: table. They have the shape of an address-table line and were read
        #: as symbols until 2026-12-11 (three pseudo-symbols on the Burnout 3
        #: June 2004 map, two each on the Burnout 1 and Burnout 2 maps).
        self.memory_map = []
        in_memory_map = False
        for raw in text.split("\n"):
            line = raw.rstrip("\r")
            if line.startswith("# Memory map:"):
                in_memory_map = True
                continue
            if in_memory_map:
                parts = line.split()
                if len(parts) == 4 and all(len(p) == 8 for p in parts[:3]):
                    try:
                        self.memory_map.append(
                            (int(parts[0], 16), int(parts[1], 16),
                             int(parts[2], 16), parts[3]))
                    except ValueError:
                        pass
                    continue
                if line.startswith("# "):
                    in_memory_map = False
            if not line or line.startswith("# "):
                continue
            m = _MW_LINKER.match(line)
            if m:
                self.linker_defined.append(
                    Entry(int(m.group(1), 16), 0, 0, "symbol", m.group(2),
                          "linker command file", None))
                continue
            m = _MW_REF.match(line)
            if m:
                self.references.append((int(m.group(1)), m.group(2),
                                        m.group(3), m.group(4), m.group(5)))
                self.sources.add(m.group(5))
                continue
            m = _MW_ENTRY.match(line)
            if m:
                addr = int(m.group(1), 16)
                size = int(m.group(2), 16)
                sec = m.group(3)
                name = m.group(4).rstrip()
                src = (m.group(5) or "").strip()
                if src:
                    self.sources.add(src)
                e = Entry(addr, size, 0, "symbol", name, src or None, sec)
                self.symbols.append(e)
                if sec not in section_of:
                    section_of[sec] = e
                continue
            if line.startswith("\t"):
                self.unreferenced.append(line.strip())
        self.sections = [Entry(e.address, 0, 0, "section", n, None, n)
                         for n, e in sorted(section_of.items())]
        if not self.symbols and not self.references:
            raise LinkMapError("Metrowerks link map header present but no "
                               "entries parsed")

    @property
    def source_files(self):
        """Distinct source files named anywhere in the map."""
        return tuple(sorted(self.sources))


def read(path):
    """Read a link map from disk, whichever dialect it is.

    Latin-1 for the text dialects: these files carry Windows paths.
    """
    with open(path, "rb") as fh:
        blob = fh.read()
    if _looks_binary(blob):
        return BinaryLinkMap(blob)
    text = blob.decode("latin-1")
    if text.startswith(_MW_HEADER):
        return MetrowerksLinkMap(text)
    return LinkMap(text)


def parse(text):
    return LinkMap(text)
