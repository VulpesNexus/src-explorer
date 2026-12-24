"""
srcsdk.knowledge.mdebugsource — what the compiler wrote down, in STABS.

`DwarfSource` reads Burnout 2's recovered DWARF out of a sqlite database. This is
its counterpart for the titles that carry **MIPS `.mdebug`** instead: Burnout
Revenge, Burnout Dominator, and NFS Most Wanted. Same evidence tier — DECLARED,
the compiler's own statement — and the same three things a workbench needs from
it: a name, a layout, and an owner.

Why this source matters to a user, not only to the SDK
------------------------------------------------------
Open Revenge's July 14 2005 prototype in Explorer before this existed and the
workbench reported **0 types**. There is no title profile for Revenge, so
`DwarfSource` correctly declines, and the image page showed 11,882 structurally
recovered functions with no idea what any of them operated on.

This source reads the types out of the executable itself. **No title profile, no
database, no prior indexing** — just the section that is already in the file. So
an image the SDK cannot even name still yields 2,135 declared aggregates, 1,849
of them with member offsets, 606 enums and 15,919 named procedures.

What it does differently from DWARF, and why
--------------------------------------------
* **Offsets are shown in bits as well as bytes.** STABS states them in bits, so a
  bitfield is exact rather than inferred. A member that is not byte-aligned is
  labeled as a bitfield on its own row, because that is a fact about the layout
  a reader would otherwise have to compute.
* **Every type card carries the stab that produced it.** A layout recovered from
  a grammar should be checkable against its source text without leaving the
  page; that is this project's evidence-citation rule applied to a parser.
* **A discarded procedure is labeled, loudly.** 4,615 of Revenge's 15,919 were
  compiled, described, and then dropped by the linker. They have no address and
  no code, and a card that showed `0xFFFFFFFF` without saying so would be worse
  than useless.
* **Fields are served but not listed.** A `field:Owner::member` card resolves;
  browsing every field in the build would mean parsing 310,051 stabs to fill a
  list nobody reads. The index says so rather than showing a zero.

Cost
----
The name index is one pass over the symbol table reading only as far as each
stab's first colon — **0.6 s for Revenge's 1,546,681 symbols**. Grammar parsing
happens per card. Built lazily, so `probe()` stays a header read and opening an
image that nobody asks types about costs nothing.

Stdlib-only.
"""
import collections
import struct

from ..bin import cfront, gnuname, mdebug, stabs
from ..core.capability import Availability
from .model import Ref, Source

#: How many names one `list()` page returns. Matches `dwarfsource._LIMIT`.
_LIMIT = 4000

#: Stab descriptors that declare a *type*, as opposed to a variable.
_TYPE_DESCRIPTORS = ("T", "t", "Tt")

#: Stab descriptors that declare a variable at file or global scope. Locals and
#: parameters are deliberately excluded: they belong to a function's frame, not
#: to the image, and listing 104,336 register variables as "globals" would be a
#: lie of categorization.
_GLOBAL_DESCRIPTORS = ("G", "S", "V")


class MdebugSource(Source):
    """Types, functions, globals and translation units, read from `.mdebug`."""

    name = "mdebug"
    #: One below `dwarf`. Both are the compiler's own statement and neither is
    #: weaker — but no image in the corpus carries both, so this ordering has
    #: never actually decided a row. If one ever does, DWARF wins because the
    #: project has validated it against a link map and this against `.symtab`.
    priority = 79

    def __init__(self, opened):
        Source.__init__(self, opened)
        self._md = None
        self._blob = None
        self._index = None          # name → (kind, ifd, isym)
        self._counts = None
        self._procs = None
        self._by_file = None
        self._map = None
        self._map_tried = False

    # -- store ---------------------------------------------------------------
    def probe(self):
        exe = self.opened.executable
        if exe is None:
            return Availability.absent("no executable is open")
        # `Executable.data` is the bytes already in memory. Re-reading the path
        # would mean a **second** 108 MB read for Revenge, on the open path, for
        # nothing — the kind of cost that turns "Explorer feels slow" into a
        # real complaint with no visible cause.
        blob = getattr(exe, "data", None)
        if blob is None:
            try:
                with open(self.opened.path, "rb") as fh:
                    blob = fh.read()
            except OSError as exc:
                return Availability.absent("the image could not be re-read "
                                           "for its debug section (%s)" % exc)
        if mdebug.section(blob) is None:
            return Availability.absent(
                "this image carries no .mdebug section, so the compiler left no "
                "STABS type information in it")
        try:
            md = mdebug.read(blob)
        except mdebug.MdebugError as exc:
            return Availability.unknown(".mdebug present but unreadable: %s" % exc)
        self._blob = blob
        self._md = md
        h = md.header
        # Counted from the header, which costs nothing. Type and global counts
        # need the index and are filled in by `count()` when something asks.
        return Availability.present(**{
            "function": h.ipdMax,
            "source-file": h.ifdMax,
        })

    # -- the name index ------------------------------------------------------
    def _build_index(self):
        """{name: (kind, ifd, isym)} over every declaring stab. One pass.

        Reads each stab string only as far as its first colon and its descriptor
        letters, which is all that is needed to bucket it. Parsing the grammar
        for 310,051 `N_LSYM` stabs would cost 24 s; this costs 0.6 s, and the
        grammar is then parsed for the one type a card actually asks about.

        **First declaration wins**, matching `Mdebug.layouts()` and for the same
        reason: every translation unit that includes a header redeclares its
        types with fresh ids, so the same struct appears hundreds of times and
        the declarations are identical.
        """
        md, blob = self._md, self._blob
        idx = {}
        counts = collections.Counter()
        if md is None:
            self._index, self._counts = idx, counts
            return
        base = md.rel + md.header.cbSymOffset
        ss = md.ss_at or 0
        declaring = frozenset(mdebug.STAB_DECLARING)
        find = blob.find
        unpack = struct.unpack_from
        for f in md.files():
            isym_base, csym, iss_base = f.isymBase, f.csym, f.issBase
            for k in range(csym):
                _iss, _value, bits = unpack("<iiI", blob,
                                            base + (isym_base + k) * 12)
                stab = (bits >> 12) & 0xFFFFF
                if (stab & mdebug.STAB_MASK) != mdebug.STAB_MARK:
                    continue
                if (stab & 0xFF) not in declaring:
                    continue
                iss, = unpack("<i", blob, base + (isym_base + k) * 12)
                at = ss + iss_base + iss
                # A stab name cannot plausibly exceed this, and bounding the
                # search keeps one malformed record from scanning 83 MB.
                end = find(b":", at, at + 512)
                if end < 0:
                    continue
                name = blob[at:end].decode("latin1", "replace")
                if not name or name in idx:
                    continue
                desc = blob[end + 1:end + 3].decode("latin1", "replace")
                if desc[:2] == "Tt":
                    kind = "type"
                elif desc[:1] in _TYPE_DESCRIPTORS:
                    kind = "type"
                elif desc[:1] in _GLOBAL_DESCRIPTORS:
                    kind = "global"
                else:
                    continue
                idx[name] = (kind, f.index, isym_base + k)
                counts[kind] += 1
        self._index = idx
        self._counts = counts

    def index(self):
        if self._index is None:
            self._build_index()
        return self._index

    def _procedures(self):
        """[Function], and {file index: [Function]}. Built once."""
        if self._procs is None:
            procs = self._md.procedure_symbols() if self._md else []
            by_file = collections.defaultdict(list)
            for p in procs:
                by_file[p.file.index].append(p)
            self._procs = procs
            self._by_file = by_file
        return self._procs, self._by_file

    def _stab_text(self, ifd, isym):
        """The raw stab string behind an index entry — the evidence citation.

        The whole string: a continued stab (ending in a backslash) is joined
        with its fragments (`File.stab_text`, 2026-09-26), so a card for a
        continued class or enum shows every member rather than the first
        fragment's (Dominator 2007-01-31: `TaskState` 124 enumerators, 38
        before).
        """
        return self._md.files()[ifd].stab_text(isym)

    def _type_at(self, ifd, isym):
        """(stabs.Field, File, raw text) for an index entry."""
        f = self._md.files()[ifd]
        raw = self._stab_text(ifd, isym)
        return stabs.parse(raw), f, raw

    # -- listing -------------------------------------------------------------
    def kinds(self):
        if not self.usable:
            return ()
        return ("type", "global", "function", "source-file")

    def count(self, kind):
        self.availability()
        if not self.usable:
            return None
        if kind == "function":
            return self._md.header.ipdMax
        if kind == "source-file":
            return self._md.header.ifdMax
        if kind in ("type", "global"):
            return self.index() and self._counts.get(kind, 0)
        return None

    def list(self, kind, limit=None, offset=0):
        if not self.usable:
            return ()
        lim = _LIMIT if limit is None else limit
        if kind in ("type", "global"):
            names = sorted(n for n, v in self.index().items() if v[0] == kind)
            return [Ref(kind, n) for n in names[offset:offset + lim]]
        if kind == "source-file":
            files = self._md.files()[offset:offset + lim]
            return [Ref("source-file", f.name) for f in files]
        if kind == "function":
            procs, _ = self._procedures()
            keys = sorted(set(self._fn_key(p) for p in procs))
            return [Ref("function", k) for k in keys[offset:offset + lim]]
        return ()

    def _linkmap(self):
        """The link map beside the image, if there is one. Shared and cached."""
        if not self._map_tried:
            self._map_tried = True
            from . import linkmapsource
            self._map = linkmapsource.beside(getattr(self.opened, "path", None))
        return self._map

    def _fn_key(self, proc):
        """The most readable name for a procedure that is still *its* name.

        Three sources of a key, best first:

        1. **The linker's demangled signature**, where a map sits beside the
           image and agrees with the compiler about this address --
           `CB4AsyncDataLoader::Update(void)`. Using the same key the link-map
           source uses is what makes one function **one entry** in the index
           instead of a mangled row and a demangled row that never meet.
        2. `Owner::method` from `cfront`, which resolves 27% of GNU names.
        3. The mangled symbol, which is honest and still searchable.

        Never a *guess*: a map name is used only where `gnuname.consistent_with`
        confirms it describes the same symbol the compiler named.
        """
        lm = self._linkmap()
        if lm is not None and not proc.discarded:
            e = lm.function_at(proc.address)
            if e is not None:
                ok, _why = gnuname.consistent_with(proc.name, e.name)
                if ok:
                    return e.name
        sym = cfront.demangle(proc.name)
        if sym.cls and sym.method and sym.method != proc.name:
            return "%s::%s" % (sym.cls, sym.method)
        return proc.name

    def search(self, text, limit=50):
        if not self.usable or not text:
            return ()
        low = text.lower()
        out = []
        for name, (kind, _ifd, _isym) in sorted(self.index().items()):
            if low in name.lower():
                out.append(Ref(kind, name))
                if len(out) >= limit:
                    return out
        procs, _ = self._procedures()
        for key in sorted(set(self._fn_key(p) for p in procs)):
            if low in key.lower():
                out.append(Ref("function", key))
                if len(out) >= limit:
                    return out
        for f in self._md.files():
            if low in f.name.lower():
                out.append(Ref("source-file", f.name))
                if len(out) >= limit:
                    break
        return out

    # -- cards ---------------------------------------------------------------
    def card(self, ref):
        if not self.usable:
            return None
        fn = getattr(self, "_card_" + ref.kind.replace("-", "_"), None)
        return fn(ref) if fn else None

    def _describe(self, t, f, depth=0):
        """A member's type as a C-like phrase, resolved in its file's scope.

        Scoping is not optional: a STABS type id is unique only within its
        translation unit, so `1372` means *this file's* 1372, and resolving it
        against any other file's table would produce a confidently wrong name.

        Written to read like a declaration rather than like a parse tree.
        `pointer (anonymous)` tells a user nothing; `void *` and `RwUInt8[2]`
        tell them what the field is.
        """
        if t is None:
            return "(unstated)"
        if not hasattr(t, "kind"):
            r = self._md.resolve(f, t)
            if r is None:
                # Say which kind of unknown this is. A STABS id is scoped to its
                # translation unit, and a member can legitimately refer to one
                # declared only in a *different* file's stab range — that is a
                # scoping limit, not a parse failure, and the two deserve
                # different words on screen.
                return "type id %s (not declared in this file's stabs)" % (t,)
            return self._describe(r, f, depth + 1)
        if depth > 4:
            return t.name or t.kind
        if t.kind == "pointer":
            return "%s *" % self._describe(t.target, f, depth + 1)
        if t.kind == "reference":
            return "%s &" % self._describe(t.target, f, depth + 1)
        if t.kind == "array":
            return "%s[%s]" % (self._describe(t.target, f, depth + 1),
                               t.count if t.count is not None else "")
        if t.kind == "function":
            return "%s (*)()" % self._describe(t.target, f, depth + 1)
        if t.name:
            if t.kind in ("struct", "union", "enum"):
                return "%s %s" % (t.kind, t.name)
            return t.name
        if t.kind == "alias":
            return self._describe(t.target, f, depth + 1)
        if t.kind == "cross-reference":
            return "%s (declared elsewhere)" % (t.target or "type")
        return t.kind

    #: Kinds worth offering as a navigable link. A scalar typedef is not one:
    #: nobody wants to click through to `float`, and following alias chains put
    #: `unsigned char` and `short unsigned int` in the same list as `RwaLLNode`.
    _LINKABLE = ("struct", "union", "enum", "cross-reference")

    def _named_types(self, t, f, depth=0):
        """Aggregate type names reachable from a member, for linking.

        Looks *through* pointers, references and arrays, because `CB4RaceCar
        *mpCar` should link to `CB4RaceCar` — a member's usefulness as a graph
        edge does not stop at one level of indirection. Does **not** follow
        aliases, which is what dragged scalars into the list.
        """
        if t is None or depth > 3:
            return []
        if not hasattr(t, "kind"):
            t = self._md.resolve(f, t)
            if t is None:
                return []
        out = []
        if t.name and t.kind in self._LINKABLE and t.name in self.index():
            out.append(t.name)
        if t.kind in ("pointer", "array", "reference"):
            out.extend(self._named_types(t.target, f, depth + 1))
        return out

    def _card_type(self, ref):
        hit = self.index().get(ref.key)
        if hit is None or hit[0] != "type":
            return None
        fld, f, raw = self._type_at(hit[1], hit[2])
        t = fld.type
        if not hasattr(t, "kind"):
            return None

        c = self.new_card(ref, ref.key, t.kind)
        c.row("declared kind", t.kind, self.name, "OBS", 2)
        if t.size is not None:
            c.row("sizeof", "%d bytes (0x%X)" % (t.size, t.size),
                  self.name, "OBS", 2)

        if t.kind == "enum":
            c.row("enumerators", "%d" % len(t.members), self.name, "OBS", 2)
            c.tables.append((
                "enumerators", ("name", "value"),
                [(e.name, "%d (0x%X)" % (e.value, e.value)
                  if e.value is not None else "?") for e in t.members],
                self.name))
        else:
            c.row("own members", "%d" % len(t.members), self.name, "OBS", 2)
            if t.members:
                lines = []
                for m in t.members:
                    off = ("+%d" % (m.bit_offset // 8)
                           if m.bit_offset is not None else "?")
                    if m.bit_offset is not None and m.bit_offset % 8:
                        off += ".%d" % (m.bit_offset % 8)
                    size = ("%d" % (m.bit_size // 8) if m.bit_size
                            and m.bit_size % 8 == 0
                            else ("%d bits" % m.bit_size if m.bit_size else "?"))
                    lines.append((off, size, m.name or "(anonymous)",
                                  self._describe(m.type, f),
                                  m.access or ""))
                c.tables.append(("layout",
                                 ("offset", "size", "member", "type", "access"),
                                 lines, self.name))
                # A member whose type is a named aggregate is a navigable edge --
                # including a **cross-reference** (`xsRwaLLNode:`), which is a
                # forward declaration and so names a type declared elsewhere in
                # the build. Following those is how a user walks an object graph
                # rather than reading one struct at a time.
                seen = []
                for m in t.members:
                    for nm in self._named_types(m.type, f):
                        if nm not in seen:
                            seen.append(nm)
                if seen:
                    c.link("member types", [Ref("type", n) for n in seen],
                           self.name)
            bits = t.bitfields()
            if bits:
                c.row("bitfields", ", ".join(
                    "%s (%d bits at bit %d)" % (m.name, m.bit_size or 0,
                                                m.bit_offset)
                    for m in bits), self.name, "OBS", 2)
            acc = t.accounted()
            if acc:
                covered, stated = acc
                if covered < stated:
                    c.row("trailing padding",
                          "%d bytes: members reach %d of a stated %d"
                          % (stated - covered, covered, stated),
                          self.name, "OBS", 2)
                elif covered == stated:
                    c.row("layout accounts for its sizeof",
                          "yes, %d bytes" % stated, self.name, "OBS", 2)

        if t.methods:
            c.row("methods", "%d" % len(t.methods), self.name, "OBS", 2)
            c.tables.append((
                "methods", ("name", "virtual", "access", "mangled fragment"),
                [(m.name or "?", m.virtual or "", m.access or "",
                  m.mangled or "") for m in t.methods], self.name))
        if t.bases:
            c.row("base classes", "%d" % len(t.bases), self.name, "OBS", 2)
            for b in t.bases:
                nm = getattr(b.type, "name", None)
                c.row("base", "%s%s at +%s"
                      % ("virtual " if b.virtual else "", nm or "?",
                         (b.bit_offset or 0) // 8),
                      self.name, "OBS", 2,
                      ref=Ref("type", nm) if nm and nm in self.index() else None)

        c.row("declared in", f.name, self.name, "OBS", 2,
              ref=Ref("source-file", f.name))
        c.row("STABS type id", "%s (scoped to that file only)" % (t.id,),
              self.name, "OBS", 2)
        # The citation, kept short on the page. A 600-character stab wrapped
        # over ten lines and dominated a card whose subject is the layout above
        # it; the full text is in `tools.mdebugdump --json` for anyone checking
        # the parse rather than reading the type.
        c.row("stab", raw if len(raw) <= 220 else raw[:220] + " ... (%d chars; "
              "full text in the JSON export)" % len(raw),
              self.name, "OBS", 1)

        c.note("Read from the image's MIPS `.mdebug` section, which carries "
               "**STABS encapsulated in ECOFF** rather than native MIPS type "
               "records (`REFUTATION_REGISTER.md` RF16). Offsets are stated by "
               "the compiler in **bits**, so this is the layout that was "
               "actually emitted, padding included -- not a layout inferred "
               "from a `sizeof`.")
        c.note("**A declared type is not an on-disc record.** This is the "
               "runtime struct. Where a file format stores the same data it may "
               "order, pack or omit fields differently, and a codec must be "
               "checked against the bytes rather than against this page.")
        if t.tail:
            c.note("This reader did not consume the whole declaration. The "
                   "unread remainder is preserved verbatim so a later reader "
                   "starts from evidence rather than from the executable: %r"
                   % (t.tail[:300],))
        return c

    def _card_field(self, ref):
        """`Owner::member`. Served, though fields are deliberately not listed."""
        if "::" not in ref.key:
            return None
        owner, _, member = ref.key.rpartition("::")
        hit = self.index().get(owner)
        if hit is None or hit[0] != "type":
            return None
        fld, f, _raw = self._type_at(hit[1], hit[2])
        t = fld.type
        if not hasattr(t, "kind"):
            return None
        for m in t.members:
            if m.name != member:
                continue
            c = self.new_card(ref, ref.key, "member of %s" % owner)
            if m.bit_offset is not None:
                c.row("byte offset", "+%d (0x%X)" % (m.bit_offset // 8,
                                                     m.bit_offset // 8),
                      self.name, "OBS", 2)
                c.row("bit offset", "%d" % m.bit_offset, self.name, "OBS", 2)
                if m.bit_offset % 8:
                    c.row("bitfield", "yes -- not byte-aligned",
                          self.name, "OBS", 2)
            if m.bit_size:
                c.row("size", "%d bits (%s)"
                      % (m.bit_size, "%d bytes" % (m.bit_size // 8)
                         if m.bit_size % 8 == 0 else "not a whole byte count"),
                      self.name, "OBS", 2)
            c.row("type", self._describe(m.type, f), self.name, "OBS", 2)
            if m.access:
                c.row("access", m.access, self.name, "OBS", 2)
            c.row("owner", owner, self.name, "OBS", 2, ref=Ref("type", owner))
            c.row("declared in", f.name, self.name, "OBS", 2,
                  ref=Ref("source-file", f.name))
            return c
        return None

    def _card_function(self, ref):
        """A card for a function named any of the three ways it can be named.

        A Ref may arrive as the **canonical key** (the linker's demangled
        signature, `CB4AsyncDataLoader::Update(void)`), as the **mangled symbol**
        (`Update__18CB4AsyncDataLoader`), or as **`Owner::method`** — the cfront
        spelling the knowledge graph and this project's own documentation use.
        All three must land on the same page, or a link written down last sprint
        stops working this one.
        """
        procs, _ = self._procedures()
        want = ref.key
        bare = want.split("(")[0].strip()
        hits = [p for p in procs
                if self._fn_key(p) == want
                or p.name == want
                or self._fn_key(p).split("(")[0].strip() == bare]
        if not hits:
            return None
        p = hits[0]
        sym = cfront.demangle(p.name)
        c = self.new_card(ref, ref.key, "procedure")
        c.row("symbol", p.name, self.name, "OBS", 2)
        if p.discarded:
            c.row("address", "none -- the linker discarded this procedure",
                  self.name, "OBS", 2)
            c.note("**This function is described but not present in the "
                   "image.** The compiler emitted a full description and the "
                   "linker then dropped the code -- dead-stripped, a duplicate "
                   "template instantiation, or inlined at every call site. "
                   "4,615 of this build's 15,919 procedures are in this state, "
                   "and no disassembler can show them because there is nothing "
                   "at any address to disassemble. `.mdebug` documents code "
                   "that is not in the executable.")
        else:
            c.row("address", "0x%08X" % p.address, self.name, "OBS", 2)
        c.row("linkage", "file-static" if p.static else "external",
              self.name, "OBS", 2)
        if p.pdr is not None:
            c.row("frame size", "%d bytes" % p.pdr.frameoffset,
                  self.name, "OBS", 2)
            c.row("frame register", "$%d" % p.pdr.framereg, self.name, "OBS", 2)
            c.row("return address register", "$%d" % p.pdr.pcreg,
                  self.name, "OBS", 2)
            # -1 is this producer's "not recorded". Printing it reads as a fact
            # -- "saved registers at offset -1", "source lines -1..-1" — when it
            # is the absence of one, and a plausible-looking wrong number is
            # worse on a workbench than a missing row.
            if p.pdr.regmask and p.pdr.regoffset != -1:
                c.row("saved registers", "mask 0x%08X at offset %d"
                      % (p.pdr.regmask & 0xFFFFFFFF, p.pdr.regoffset),
                      self.name, "OBS", 2)
            elif p.pdr.regmask:
                c.row("saved registers", "mask 0x%08X (offset not recorded)"
                      % (p.pdr.regmask & 0xFFFFFFFF), self.name, "OBS", 2)
            if p.pdr.lnLow > 0 or p.pdr.lnHigh > 0:
                c.row("source lines", "%d..%d" % (p.pdr.lnLow, p.pdr.lnHigh),
                      self.name, "OBS", 2)
        if sym.cls:
            # Deliberately the same label `ImageSource` uses. Two stores stating
            # the same class is corroboration, and `Card.merge` shows it as one
            # row naming both — which only happens if the labels agree.
            c.row("declaring class", sym.cls, self.name, "SUP", 3,
                  ref=Ref("type", sym.cls) if sym.cls in self.index() else None)
        else:
            c.note("The owning class could not be read from this symbol. "
                   "`bin.cfront` reads CodeWarrior/CFront mangling, where an "
                   "argument list opens with `F`; **GNU g++ 2.x omits the "
                   "`F`**, so most names in this build decline rather than "
                   "being guessed at. A wrong owner would silently reparent "
                   "the function everywhere it appears.")
        c.row("declared in", p.file.name, self.name, "OBS", 2,
              ref=Ref("source-file", p.file.name))
        if len(hits) > 1:
            c.row("definitions in the image", "%d" % len(hits),
                  self.name, "OBS", 2)
            c.note("More than one procedure carries this name -- a template "
                   "instantiated in several translation units. The linker keeps "
                   "one and discards the rest; the discarded copies are still "
                   "described here.")
        return c

    def _card_source_file(self, ref):
        files = [f for f in self._md.files() if f.name == ref.key]
        if not files:
            return None
        f = files[0]
        c = self.new_card(ref, ref.key, "translation unit")
        c.row("language", f.language(), self.name, "OBS", 2)
        c.row("symbols", "%d" % f.csym, self.name, "OBS", 2)
        c.row("procedures", "%d" % f.cpd, self.name, "OBS", 2)
        c.row("carries STABS", "yes" if f.uses_stabs() else "no",
              self.name, "OBS", 2)
        c.row("byte order recorded by the compiler",
              "big-endian" if f.fBigendian else "little-endian",
              self.name, "OBS", 2)
        if not f.uses_stabs():
            c.note("This translation unit has procedure records but **no type "
                   "information**: compiled without `-g`, or assembled rather "
                   "than compiled. 231 of this build's 1,129 files are in that "
                   "state, so an empty type list here is a fact about the "
                   "build and not a gap in the reader.")

        mine = sorted(n for n, (k, ifd, _i) in self.index().items()
                      if ifd == f.index and k == "type")
        if mine:
            c.link("types first declared here",
                   [Ref("type", n) for n in mine[:120]], self.name,
                   truncated=max(0, len(mine) - 120))
        _procs, by_file = self._procedures()
        here = by_file.get(f.index, [])
        if here:
            c.tables.append((
                "procedures", ("address", "name", "state"),
                [("0x%08X" % p.address if not p.discarded else "--",
                  p.name, "discarded by the linker" if p.discarded
                  else ("file-static" if p.static else ""))
                 for p in here], self.name))
        return c

    def _card_global(self, ref):
        hit = self.index().get(ref.key)
        if hit is None or hit[0] != "global":
            return None
        fld, f, raw = self._type_at(hit[1], hit[2])
        s = self._md.symbol(hit[2])
        c = self.new_card(ref, ref.key, "variable")
        c.row("declared as",
              stabs.DESCRIPTORS.get(fld.descriptor or "", fld.descriptor or "?"),
              self.name, "OBS", 2)
        c.row("type", self._describe(fld.type, f), self.name, "OBS", 2)
        c.row("value / address", "0x%08X" % (s.value & 0xFFFFFFFF),
              self.name, "OBS", 2)
        c.row("declared in", f.name, self.name, "OBS", 2,
              ref=Ref("source-file", f.name))
        c.row("stab", raw if len(raw) <= 400 else raw[:400] + " ...",
              self.name, "OBS", 1)
        return c
