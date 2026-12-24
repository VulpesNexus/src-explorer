"""
srcsdk.knowledge.imagesource — the workbench source that needs no database.

Everything here comes from the image in front of us and from the capability
providers already resolved against it. That matters for one reason: it is the
only source that works on *every* specimen. Burnout 1 has no type database, no
knowledge graph and no cross-build map, and it still gets an executable card,
its load windows, its capability verdicts, its 3,615 named functions and the
vtables the object-model provider recovers structurally.

**Nothing is computed here that a provider already computes.** `vtables()`,
`chains()`, `function_starts()` all belong to `providers.objects`; this module
projects them into Refs. The one thing it does itself is naming — turning
`__vt__11CPlayerCar` into `CPlayerCar` — and even that delegates to
`bin.cfront`, the project's canonical demangler.

Cost discipline: `probe()` must stay cheap, because the Explorer runs it while
opening a file. Decoding the text window to find vtables is not cheap, so it
happens on first *use* and never during a probe. This is the mistake the
provider layer already made once and it is not repeated here.
"""
import collections

from ..bin import cfront
from ..core.capability import Availability
from ..bin import gnuname
from . import naming
from .model import Ref, Source

#: Symbols that are compiler bookkeeping rather than engine functions. Listing
#: them as browsable functions would bury the real ones.
_NOISE_PREFIX = ("__sinit_", "__sti__", "@")


class ImageSource(Source):
    """The executable itself: windows, symbols, capabilities, object model."""

    name = "image"
    priority = 100

    def __init__(self, opened):
        Source.__init__(self, opened)
        self._funcs = None
        self._map = None
        self._map_tried = False
        self._globals = None
        self._vt = None
        self._vt_names = None
        self._ctors = None

    # -- probe ---------------------------------------------------------------
    def probe(self):
        if not self.opened.ok:
            return Availability.absent("no executable is loaded")
        return Availability.present(
            symbols=len(self.opened.executable.symbols),
            windows=len(self.opened.executable.load_windows))

    @property
    def exe(self):
        return self.opened.executable

    # -- indexes -------------------------------------------------------------
    def _functions(self):
        """{canonical qualified name: Symbol}.

        Keyed by `naming.qualify` rather than by the raw symbol, so that
        `function:CGame::Impact` is the same Ref here, in DWARF and in the
        knowledge graph. The mangled symbol survives as a row on the card.
        """
        if self._funcs is None:
            out = {}
            if self.opened.ok:
                lm = self._linkmap()
                for s in self.exe.symbols_of("FUNC"):
                    if not s.name or s.name.startswith(_NOISE_PREFIX):
                        continue
                    out.setdefault(self._key(s, lm), s)
            self._funcs = out
        return self._funcs

    def _linkmap(self):
        """The link map beside the image, shared with the other sources."""
        if not self._map_tried:
            self._map_tried = True
            try:
                from . import linkmapsource
                self._map = linkmapsource.beside(
                    getattr(self.opened, "path", None))
            except Exception:                                # noqa: BLE001
                self._map = None
        return self._map

    def _key(self, sym, lm):
        """The canonical Ref key for a symbol.

        `naming.qualify` is the SDK's one canonicalization point, and it reads
        **CodeWarrior** mangling — so on a GNU-built image it returns the mangled
        symbol unchanged, and this source listed 11,882 functions under names like
        `Abort__18CB4AsyncDataLoaderUi` while `mdebug` and `linkmap` listed the
        same functions as `CB4AsyncDataLoader::Abort(unsigned int)`. One function,
        two entries in the index, and neither page knowing about the other.

        So where a link map beside the image names this address **and**
        `gnuname.consistent_with` confirms it is the same symbol, the demangled
        spelling is the key. Never a guess: an unconfirmed map name is not used.
        """
        if lm is not None and sym.addr:
            e = lm.function_at(sym.addr)
            if e is not None:
                ok, _why = gnuname.consistent_with(sym.name, e.name)
                if ok:
                    return e.name
        return naming.qualify(sym.name, sym.name)

    def _objects(self):
        if self._globals is None:
            out = {}
            if self.opened.ok:
                for s in self.exe.symbols_of("OBJECT"):
                    if s.name and not s.name.startswith("__vt__"):
                        out.setdefault(s.name, s)
            self._globals = out
        return self._globals

    def _vtables(self):
        """{key: (address, [slot targets])} — computed on first use only."""
        if self._vt is not None:
            return self._vt
        self._vt, self._vt_names = {}, {}
        prov = None
        if self.opened.capabilities is not None:
            prov = self.opened.capabilities.get("object-model")
        if prov is None:
            return self._vt
        try:
            found = prov.vtables()
        except Exception:                                   # noqa: BLE001
            return self._vt
        # Name what we can from the image's own `__vt__` symbols. A stripped
        # build names none of them, and then the address is the honest key.
        by_addr = {}
        if self.opened.ok:
            for s in self.exe.symbols:
                if s.name.startswith("__vt__"):
                    sym = cfront.demangle(s.name)
                    if sym.cls:
                        by_addr[s.addr] = sym.cls
        for addr, slots in found.items():
            cls = by_addr.get(addr) or by_addr.get(addr - 8)
            key = ("%s::vtable" % cls) if cls else "0x%08X" % addr
            self._vt[key] = (addr, slots)
            self._vt_names[addr] = key
        return self._vt

    def _constructors(self):
        """{vtable address: [(function key, displacement, chain)]}.

        A constructor stores its base's vptr and then its own at the same
        displacement, so `providers.objects.chains()` reads store order as the
        inheritance chain *with direction*. That is the one place the object
        model is recoverable from a stripped image, so it is worth the cost --
        but only when a card actually asks, never during a probe.
        """
        if self._ctors is not None:
            return self._ctors
        self._ctors = {}
        prov = None
        if self.opened.capabilities is not None:
            prov = self.opened.capabilities.get("object-model")
        if prov is None:
            return self._ctors
        try:
            chains = prov.chains()
        except Exception:                                   # noqa: BLE001
            return self._ctors
        by_addr = {}
        for key, s in self._functions().items():
            by_addr.setdefault(s.addr, key)
        for func, off, chain in chains:
            name = by_addr.get(func)
            for vt in chain:
                self._ctors.setdefault(vt, []).append((name, off, chain))
        return self._ctors

    # -- listing -------------------------------------------------------------
    def kinds(self):
        k = ["executable", "region", "capability"]
        if self._functions():
            k.append("function")
        if self._objects():
            k.append("global")
        return tuple(k) + ("vtable",)

    def count(self, kind):
        if kind == "executable":
            return 1 if self.opened.ok else 0
        if kind == "region":
            return (len(self.exe.load_windows) + len(self._named_sections())
                    if self.opened.ok else 0)
        if kind == "capability":
            return len(self.opened.report())
        if kind == "function":
            return len(self._functions())
        if kind == "global":
            return len(self._objects())
        if kind == "vtable":
            return len(self._vtables())
        return None

    def _named_sections(self):
        """ELF sections worth listing. Empty on a build whose table is gone.

        Kept alongside load windows rather than replacing them: a load window
        is what the hardware sees and always exists, a section is what the
        linker recorded and often does not. Both are regions, so both are
        `region` — and each says which of the two it is.
        """
        if not self.opened.ok:
            return []
        return [s for s in self.exe.sections if s.name and s.size]

    def list(self, kind, limit=None, offset=0):
        if kind == "executable":
            keys = ["image"] if self.opened.ok else []
        elif kind == "region":
            keys = ["%d" % i for i in range(len(self.exe.load_windows))] \
                if self.opened.ok else []
            keys += [s.name for s in self._named_sections()]
        elif kind == "capability":
            keys = [c for c, _a in self.opened.report()]
        elif kind == "function":
            keys = sorted(self._functions())
        elif kind == "global":
            keys = sorted(self._objects())
        elif kind == "vtable":
            keys = sorted(self._vtables())
        else:
            return ()
        keys = keys[offset:] if offset else keys
        if limit is not None:
            keys = keys[:limit]
        return [Ref(kind, k) for k in keys]

    def search(self, text, limit=50):
        t = text.lower()
        out = []
        for kind, index in (("function", self._functions()),
                            ("global", self._objects())):
            for nm in sorted(index):
                if t in nm.lower():
                    out.append(Ref(kind, nm))
                    if len(out) >= limit:
                        return out
        for key in sorted(self._vtables()):
            if t in key.lower():
                out.append(Ref("vtable", key))
                if len(out) >= limit:
                    break
        return out

    # -- cards ---------------------------------------------------------------
    def card(self, ref):
        fn = getattr(self, "_card_" + ref.kind.replace("-", "_"), None)
        return fn(ref) if fn else None

    def _card_executable(self, ref):
        if not self.opened.ok:
            return None
        e, o = self.exe, self.opened
        c = self.new_card(ref, o.headline(), o.title_name)
        c.row("title", o.title_name, self.name)
        if o.build_label:
            c.row("build", o.build_label, self.name,
                  ref=Ref("build", o.build) if o.build else None)
        c.row("toolchain", e.toolchain, self.name)
        c.row("entry", "0x%08X" % e.entry, self.name)
        c.row("image sha1", e.image_sha1, self.name)
        c.row("symbols", "%d" % len(e.symbols), self.name)
        # Which debug format, not only whether there is one: DWARF-1 and MIPS
        # `.mdebug` are read by different parsers, and a user weighing a build
        # needs to know which applies.
        fmts = e.debug_formats()
        c.row("debug info",
              ", ".join("%s (%s)" % (what, sec) for sec, what in fmts)
              if fmts else "none", self.name)
        c.row("relocations", "%d" % len(e.relocations), self.name)
        c.link("load windows", self.list("region"), self.name)
        c.link("capabilities", self.list("capability"), self.name)
        counts = []
        for kind in ("function", "global", "vtable"):
            n = self.count(kind) if kind != "vtable" else None
            if n:
                counts.append((kind, n))
        for kind, n in counts:
            c.row("%ss (symbol table)" % kind, "%d" % n, self.name)
        if not e.has_symbols:
            c.note("This image is stripped: it names nothing itself, so every "
                   "name shown comes from a correlated build and carries that "
                   "correlation's confidence band.")
        return c

    def _card_region(self, ref):
        if not self.opened.ok:
            return None
        try:
            i = int(ref.key)
        except ValueError:
            return self._card_section(ref)
        try:
            va, size, off = self.exe.load_windows[i]
        except IndexError:
            return None
        c = self.new_card(ref, "0x%08X - 0x%08X" % (va, va + size),
                          "load window %s" % ref.key)
        c.row("kind", "PT_LOAD segment -- what the hardware maps", self.name,
              "OBS", 3)
        c.row("virtual address", "0x%08X" % va, self.name, "OBS", 3)
        c.row("size", "%d bytes (%.1f KB)" % (size, size / 1024.0), self.name,
              "OBS", 3)
        c.row("file offset", "0x%08X" % off, self.name, "OBS", 3)
        tw = self.exe.text_window
        if tw and tw[0] == va:
            c.row("role", "executable code (text window)", self.name, "OBS", 3)
        c.link("sections inside it",
               [Ref("region", s.name) for s in self._named_sections()
                if va <= s.addr < va + size], self.name)
        return c

    def _card_section(self, ref):
        for s in self._named_sections():
            if s.name != ref.key:
                continue
            c = self.new_card(ref, s.name, "ELF section")
            c.row("kind", "section header -- what the linker recorded",
                  self.name, "OBS", 3)
            if s.addr:
                c.row("virtual address", "0x%08X" % s.addr, self.name,
                      "OBS", 3)
            c.row("size", "%d bytes (%.1f KB)" % (s.size, s.size / 1024.0),
                  self.name, "OBS", 3)
            c.row("file offset", "0x%08X" % s.off, self.name, "OBS", 3)
            c.row("type", "%d" % s.type, self.name, "OBS", 3)
            if s.addr:
                c.link("load window", [self._region_of(s.addr)], self.name)
            return c
        return None

    def _card_capability(self, ref):
        for name, av in self.opened.report():
            if name != ref.key:
                continue
            c = self.new_card(ref, ref.key, av.state.upper())
            c.row("state", av.state.upper(), self.name)
            if av.reason:
                c.row("reason", av.reason, self.name)
            for k in sorted(av.measured):
                c.row(k.replace("_", " "), "%s" % av.measured[k], self.name)
            if av.state != "present":
                c.note("This capability is not fully available on this "
                       "specimen. The reason above is a measurement, not a "
                       "configuration setting.")
            return c
        return None

    def _card_function(self, ref):
        s = self._functions().get(ref.key)
        if s is None:
            return None
        owner, method = naming.split(ref.key)
        c = self.new_card(ref, method, owner or "free function")
        c.row("address", "0x%08X" % s.addr, self.name, "OBS", 3)
        if s.size:
            c.row("size", "%d bytes (%d instructions)" % (s.size, s.size // 4),
                  self.name, "OBS", 3)
        c.row("symbol", s.name, self.name, "OBS", 3)
        if owner:
            c.row("declaring class", owner, self.name, "OBS", 3,
                  ref=Ref("type", owner))
        c.link("address range", [self._region_of(s.addr)], self.name)
        vt = self._vtable_holding(s.addr)
        if vt:
            c.link("dispatched through", vt, self.name,
                   note="this address appears as a vtable slot target")
        return c

    def _vtable_holding(self, addr):
        """Vtables with a slot pointing at `addr` — virtual dispatch, backward."""
        out = []
        for key, (_a, slots) in self._vtables().items():
            if addr in slots:
                out.append(Ref("vtable", key))
        return out

    def _card_type(self, ref):
        """The image knows one thing about a class the databases do not: which
        recovered vtable is its. Nothing else here — layout is DWARF's job."""
        key = "%s::vtable" % ref.key
        if key not in self._vtables():
            return None
        addr, slots = self._vtables()[key]
        c = self.new_card(ref, ref.key, "")
        c.row("vtable", "0x%08X, %d slots" % (addr, len(slots)), self.name,
              "OBS", 3, ref=Ref("vtable", key))
        c.link("vtable", [Ref("vtable", key)], self.name)
        return c

    def _card_global(self, ref):
        s = self._objects().get(ref.key)
        if s is None:
            return None
        c = self.new_card(ref, ref.key, "global (symbol table)")
        c.row("address", "0x%08X" % s.addr, self.name)
        if s.size:
            c.row("size", "%d bytes" % s.size, self.name)
        c.link("address range", [self._region_of(s.addr)], self.name)
        return c

    def _card_vtable(self, ref):
        vt = self._vtables().get(ref.key)
        if vt is None:
            return None
        addr, slots = vt
        cls = ref.key.split("::")[0] if "::" in ref.key else ""
        c = self.new_card(ref, ref.key, "%d slots" % len(slots))
        c.row("address", "0x%08X" % addr, self.name)
        c.row("slots", "%d" % len(slots), self.name)
        c.row("recovered by", "two-zero-word + code-pointer-run motif "
                              "(providers.objects)", self.name)
        if cls:
            c.row("class", cls, self.name, ref=Ref("type", cls))
        names = self._slot_names(slots)
        c.link("slot targets", names, self.name,
               note="" if names else "no symbol names any slot target")

        built_by = self._constructors().get(addr, [])
        if built_by:
            fns = [Ref("function", n) for n, _o, _ch in built_by if n]
            c.link("installed by", fns, "image/constructor-chain",
                   note="functions that store this vptr -- constructors, and "
                        "the derived constructors that overwrite it")
            for _n, off, chain in built_by[:1]:
                if len(chain) > 1:
                    order = " -> ".join(self._vt_names.get(v, "0x%08X" % v)
                                        for v in chain)
                    c.row("construction order at +%d" % off, order, self.name,
                          "SUP", 4)
                    c.note("Store order in a constructor is the inheritance "
                           "chain with direction: the base's vptr is written "
                           "first and the most-derived one last. That is "
                           "recovered from code, not declared, so it is "
                           "graded SUP rather than OBS.")
        if not cls:
            c.note("No `__vt__` symbol names this vtable, so it is keyed by "
                   "address. The layout is recovered structurally and holds "
                   "on stripped images; the class name does not.")
        return c

    def _slot_names(self, slots):
        out = []
        if not self.opened.ok:
            return out
        by_addr = {}
        for key, s in self._functions().items():
            by_addr.setdefault(s.addr, key)
        for target in slots:
            nm = by_addr.get(target)
            out.append(Ref("function", nm) if nm else None)
        return [r for r in out if r is not None]

    def _region_of(self, addr):
        if not self.opened.ok:
            return None
        for i, (va, size, _off) in enumerate(self.exe.load_windows):
            if va <= addr < va + size:
                return Ref("region", "%d" % i)
        return None


def vtable_index(source):
    """{class name: Ref} for every named vtable. Used to cross-link types."""
    out = collections.OrderedDict()
    for key in source._vtables():
        if key.endswith("::vtable"):
            out[key[:-len("::vtable")]] = Ref("vtable", key)
    return out
