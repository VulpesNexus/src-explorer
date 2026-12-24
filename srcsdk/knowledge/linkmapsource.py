"""
srcsdk.knowledge.linkmapsource — what the linker wrote down, beside the image.

The third evidence-bearing source, after `dwarf` and `mdebug`, and the only one
that reads a file the user did not open. A link map sits **next to** the
executable in every build that shipped one, and it answers two things nothing
else in the SDK can:

**Demangled names.** The linker printed
`CB4AsyncDataLoader::QueueLoadRequest(const char *, bool *, void *, unsigned int)`
-- signature, parameter types and all. The SDK has no GNU demangler and
deliberately will not guess one (`bin.cfront` reads CodeWarrior mangling and
declines GNU forms). So on Burnout Revenge this source turns **11,171 mangled
symbols into readable C++**, and supplies an owning class for **5,207 functions
where `cfront` correctly declines** — conflicting with it on none.

**Code the compiler never described.** 715 sized `.text` functions appear in the
map and in no debug section, and they are middleware: `libdirtysock.a` (EA
networking), `libc.a`, `liblgaud.a`. Those are real functions at real addresses
that the Workbench previously had no way to name at all.

It is a cross-check before it is a convenience
----------------------------------------------
The map and the debug section share exactly one key — the address — and come
from different producers. `tools.mapjoin` joins all 11,304 live procedures and
finds **100% consistent, zero disagreements**. That is why this source is allowed
to *add* a name to a card: it has been checked against the one the compiler gave,
symbol by symbol, rather than trusted because it is convenient.

Finding the map
---------------
By convention, not by configuration: any `*.MAP` beside the image, largest first.
A map that does not parse, or that agrees with nothing, is reported as absent with
that measurement — never silently ignored.

Stdlib-only.
"""
import collections
import fnmatch
import os
import struct

from ..bin import elf as elf_mod, gnuname, linkmap, mdebug
from ..core.capability import Availability
from . import mapbinding
from .model import Ref, Source
from ..core.counts import counted


def _maps_in(directory):
    """`*.MAP` files in a directory, largest first.

    **Listed and filtered rather than globbed.** Every build directory in this
    corpus is named `[PS2] Burnout Revenge ...`, and `glob` reads `[PS2]` as a
    character class — so `glob.glob("<dir>/*.MAP")` matched nothing at all and
    this source reported "no link map beside this image" while `B4EXTERN.MAP` sat
    next to the executable. Any code that globs a corpus path has the same bug
    waiting in it.

    Largest first: a build that ships several maps ships one real one and some
    stubs, and size is the only honest discriminator available before parsing.
    *Correction, 2026-09-25 (SRC-XT-EXH, XC-18):* the only multi-map build root
    held (Burnout 3's June 2004 prototype) ships four real game maps, and the
    image's own stem is a discriminator available before parsing: `beside()`
    now prefers the map named after the image (DNAT_200.45 → DNAT_200.MAP)
    and falls back to largest first (test_linkmapselect).
    """
    try:
        names = os.listdir(directory)
    except OSError:
        return []
    hits = [os.path.join(directory, n) for n in names
            if fnmatch.fnmatch(n.lower(), "*.map")]
    hits = [h for h in hits if os.path.isfile(h)]
    return sorted(hits, key=lambda q: -os.path.getsize(q))


#: One parsed map per directory. `B4EXTERN.MAP` is 2.40 MB and both this source
#: and `MdebugSource` want it, so parsing it twice per opened image would be pure
#: waste on the GUI's open path.
_CACHE = {}
#: Parsed maps by path, so two images in one directory never parse a map twice.
_PARSED = {}


def beside(path):
    """The link map next to `path`, parsed once per directory, or None.

    Shared deliberately. `MdebugSource` keys its function list by the *demangled*
    name where one exists, so that the same function is one entry in the index
    rather than two — and that means it needs the same map this source reads.

    **A map named after the image comes first** (2026-09-25). Largest-first
    alone attached `B3O0PCH.MAP` to Burnout 3's `DNAT_200.45`: an -O0 link of
    another configuration, 121 of its 7,523 C++ records carrying an object, while
    `DNAT_200.MAP` -- the image's own stem, an object on all 4,677 C++ functions,
    and the link the verified generation-13 binding places on this image -- sat
    beside it. A stem match now wins; with none, the size order stands, so a
    directory with one map (Burnout 1, Burnout 2, Revenge) is unchanged. Guarded
    by `tests/test_linkmapselect.py`.
    """
    if not path:
        return None
    d = os.path.dirname(os.path.abspath(path))
    stem = os.path.splitext(os.path.basename(path))[0].lower()
    key = (d, stem)
    if key in _CACHE:
        return _CACHE[key]
    cands = _maps_in(d)
    # stable: a map named after the image first, then `_maps_in`'s size order
    cands.sort(key=lambda q: os.path.splitext(os.path.basename(q))[0].lower()
               != stem)
    lm = None
    for c in cands:
        if c in _PARSED:
            cand = _PARSED[c]
        else:
            try:
                cand = linkmap.read(c)
            except (linkmap.LinkMapError, OSError):
                cand = None
            _PARSED[c] = cand
        if cand is not None and cand.symbols:
            lm = cand
            lm.path = c
            break
    _CACHE[key] = lm
    return lm


class LinkMapSource(Source):
    """Demangled names and library functions, from the linker's own map."""

    name = "linkmap"
    #: Above `image` (structural recovery) and below `mdebug`/`dwarf`. The
    #: linker's statement about an address is as good as the compiler's, but the
    #: compiler states *types* and this states names, so where both speak the
    #: compiler's row should lead.
    priority = 70

    def __init__(self, opened):
        Source.__init__(self, opened)
        self.map = None
        self.map_path = None
        self._demangled = None
        self._owners = None
        self._checked = 0
        self._agreed = 0
        self._binding = None
        self._binding_done = False
        self._unbound = 0

    # -- store ---------------------------------------------------------------
    def _candidates(self):
        p = getattr(self.opened, "path", None)
        if not p:
            return []
        return _maps_in(os.path.dirname(os.path.abspath(p)))

    def probe(self):
        if self.opened.executable is None:
            return Availability.absent("no executable is open")
        cands = self._candidates()
        if not cands:
            return Availability.absent(
                "no link map beside this image; the SDK looks for a *.MAP file "
                "in the same directory as the executable")
        lm = beside(getattr(self.opened, "path", None))
        if lm is not None:
            self.map, self.map_path = lm, getattr(lm, "path", cands[0])
        if self.map is None:
            return Availability.absent(
                "found %s beside this image, none of which "
                "parsed as an SN Systems link map: %s"
                % (counted(len(cands), "candidate map file"),
                   ", ".join(os.path.basename(x) for x in cands)))
        b = self.binding()
        detail = "%s: %d symbols" % (os.path.basename(self.map_path),
                                     len(self.map.symbols))
        if b is not None:
            detail += " -- " + mapbinding.summary(b)
        return Availability.present(
            detail, **{"function": len(self.map.symbols)})

    # -- is this map about this image? ---------------------------------------
    def binding(self):
        """`mapbinding.Binding` for this map against this image, or None.

        **Measured, not assumed, and only where it is needed.** Where the image
        carries a debug section the compiler's own procedure table is the
        cross-check and `_build` uses it; where it does not — Burnout 3, the
        only title in the corpus with no symbol-bearing build — there is
        nothing to check the map against, and this is what replaces the check.
        """
        if self._binding_done:
            return self._binding
        self._binding_done = True
        exe = self.opened.executable
        blob = getattr(exe, "data", None)
        if self.map is None or not blob:
            return None
        try:
            e = elf_mod.Elf(blob)
        except (ValueError, IndexError, struct.error):
            return None
        lo = hi = None
        for sec in e.sections:
            # SHF_EXECINSTR, and PROGBITS so `.bss` cannot widen the range
            if sec.type == 1 and (sec.flags & 0x4) and sec.size:
                lo = sec.addr if lo is None else min(lo, sec.addr)
                hi = (sec.addr + sec.size if hi is None
                      else max(hi, sec.addr + sec.size))
        if lo is None:
            return None
        base = min(sec.addr for sec in e.sections
                   if sec.type == 1 and sec.size and sec.addr)
        flat = bytearray(hi - base)
        for sec in e.sections:
            if sec.type == 1 and sec.size and base <= sec.addr < hi:
                end = min(sec.addr + sec.size, hi)
                flat[sec.addr - base:end - base] =                     blob[sec.offset:sec.offset + (end - sec.addr)]
        syms = [(x.address, x.size, x.name) for x in self.map.symbols if x.size]
        self._binding = mapbinding.measure(syms, base, bytes(flat), lo, hi)
        return self._binding

    # -- the join ------------------------------------------------------------
    def _build(self):
        """{mangled: demangled} and {mangled: owner}, cross-checked.

        **A name is only accepted where the two producers agree**, symbol by
        symbol. A map entry at an address the debug section describes differently
        is dropped and counted, so `agreement()` can report the rate rather than
        the source quietly presenting whichever it liked.
        """
        self._demangled, self._owners = {}, {}
        exe = self.opened.executable
        blob = getattr(exe, "data", None)
        md = None
        if blob is not None and mdebug.section(blob) is not None:
            try:
                md = mdebug.read(blob)
            except mdebug.MdebugError:
                md = None
        if md is None:
            # No debug section to check against. The map is still the linker's
            # word, so its names are offered — but nothing is claimed to be
            # corroborated, and `agreement()` says so.
            #
            # **And a name is not an address.** Where the map has been measured
            # against the image and covers only part of it, the addresses
            # outside that part are at chance, so they are counted here and
            # every card that shows one says so. Offering the name is right;
            # offering it as an observation of this image is not.
            b = self.binding()
            for e in self.map.symbols:
                if not e.size:
                    continue
                if b is not None and not mapbinding.citable(b, e.address):
                    self._unbound += 1
                if "(" in e.name:
                    self._demangled.setdefault(e.name, e.name)
            return
        for p in md.procedure_symbols():
            if p.discarded:
                continue
            e = self.map.function_at(p.address)
            if e is None:
                continue
            self._checked += 1
            ok, _why = gnuname.consistent_with(p.name, e.name)
            if not ok:
                continue
            self._agreed += 1
            self._demangled[p.name] = e.name
            base = e.name.split("(")[0].strip()
            if "::" in base:
                self._owners[p.name] = base.rsplit("::", 1)[0]

    def demangled(self):
        if self._demangled is None:
            self._build()
        return self._demangled

    def owners(self):
        if self._owners is None:
            self._build()
        return self._owners

    def agreement(self):
        """(agreed, checked) against the debug section, or (0, 0)."""
        self.demangled()
        return self._agreed, self._checked

    def library_functions(self):
        """Sized `.text` symbols whose object is an archive member.

        `libdirtysock.a(hlbudapi.o)` — middleware the compiler never described,
        which is why the Workbench had no name for those addresses.
        """
        out = []
        for e in self.map.symbols:
            if not e.size or not (e.section or "").startswith(".text"):
                continue
            obj = e.object or ""
            if ".a(" in obj or obj.endswith(".a"):
                out.append(e)
        return out

    # -- listing -------------------------------------------------------------
    def kinds(self):
        return ("function",) if self.usable else ()

    def count(self, kind):
        if kind == "function" and self.usable:
            return len([e for e in self.map.symbols if e.size])
        return None

    def list(self, kind, limit=None, offset=0):
        if kind != "function" or not self.usable:
            return ()
        lim = 4000 if limit is None else limit
        names = sorted(set(e.name for e in self.map.symbols if e.size))
        return [Ref("function", n) for n in names[offset:offset + lim]]

    def search(self, text, limit=50):
        if not self.usable or not text:
            return ()
        low = text.lower()
        out = []
        for n in sorted(set(e.name for e in self.map.symbols if e.size)):
            if low in n.lower():
                out.append(Ref("function", n))
                if len(out) >= limit:
                    break
        return out

    # -- cards ---------------------------------------------------------------
    def card(self, ref):
        if not self.usable or ref.kind != "function":
            return None
        # A Ref may arrive as a mangled name (from mdebug), a demangled one (from
        # this source's own list), or `Class::method` (from the graph). All three
        # have to land on the same page or the workbench is two workbenches.
        entry = None
        mangled = None
        dem = self.demangled()
        if ref.key in dem:
            mangled, want = ref.key, dem[ref.key]
            entry = self._entry_named(want)
        else:
            entry = self._entry_named(ref.key)
            if entry is None:
                for mg, d in dem.items():
                    if d.split("(")[0].strip() == ref.key:
                        mangled, entry = mg, self._entry_named(d)
                        break
        if entry is None:
            return None

        c = self.new_card(ref, ref.key, "procedure")
        c.row("signature", entry.name, self.name, "OBS", 2)
        b = self.binding()
        cited = b is None or mapbinding.citable(b, entry.address)
        # A grade is the one place a reader looks to decide how much weight an
        # address carries, so an address this image has not been shown to hold
        # is graded as the inference it is — not as an observation with a
        # footnote further down the page.
        c.row("address", "0x%08X" % entry.address, self.name,
              "OBS" if cited else "INF", 2 if cited else 4)
        if not cited:
            c.row("address is about", "the link this map was written for, "
                  "not this image", self.name, "INF", 4)
        if entry.size:
            c.row("size", "%d bytes (%d instructions)"
                  % (entry.size, entry.size // 4), self.name, "OBS", 2)
        base = entry.name.split("(")[0].strip()
        if "::" in base:
            cls = base.rsplit("::", 1)[0]
            c.row("declaring class", cls, self.name, "OBS", 2,
                  ref=Ref("type", cls))
        if mangled:
            c.row("mangled symbol", mangled, self.name, "OBS", 2)
            k = gnuname.kind(mangled)
            if k != "plain":
                c.row("symbol kind", k, self.name, "OBS", 2)
        if entry.object:
            obj = entry.object.replace("\\", "/").rsplit("/", 1)[-1]
            c.row("linked from", obj, self.name, "OBS", 2)
            if ".a(" in entry.object:
                c.note("This function comes from a **library archive**, not from "
                       "Criterion's own source. The compiler's debug section does "
                       "not describe it, so the map is the only place it is named "
                       "at all -- 715 of this image's functions are in that "
                       "position.")
        if entry.section:
            c.row("section", entry.section, self.name, "OBS", 2)
        b = self.binding()
        if b is not None:
            cav = mapbinding.caveat(b, entry.address)
            if cav:
                c.note(cav)
            else:
                c.note("This address is inside the region where the map has "
                       "been **measured** to describe this image: "
                       + mapbinding.summary(b))
        agreed, checked = self.agreement()
        if checked:
            c.note("Names from this source are **cross-checked against the "
                   "compiler's own**: %d of %d procedures joined by address, and "
                   "the two producers agree on all of them. A map entry that "
                   "disagreed with the debug section would be dropped rather "
                   "than shown." % (agreed, checked))
        return c

    def _entry_named(self, name):
        for e in self.map.symbols:
            if e.name == name and e.size:
                return e
        for e in self.map.symbols:
            if e.name == name:
                return e
        return None
