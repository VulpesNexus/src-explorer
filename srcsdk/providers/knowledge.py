"""
Providers for the title-declared and cross-build capabilities.

`SubsystemProvider` is the generalization of the hardcoded mode-pointer table
that used to live in `intel.service`: the *names* are title data, the resolution
mechanism is engine code.

`ParameterSystemProvider` is the case that drove the whole design. Burnout 2 has
a paged parameter registry; Burnout 1 has none. The provider decides by counting
marker symbols and reports `ABSENT` with the count, so nobody has to maintain a
support matrix by hand.
"""
import contextlib
import os

from ..core import db as _db
from ..core.capability import Availability, Provider, register


@register
class SymbolGlobalMapProvider(Provider):
    """Address ↔ name from the image's own symbol table."""

    capability = "global-map"
    priority = 20

    def probe(self):
        e = self.executable
        if e is None:
            return Availability.absent("no executable loaded")
        objs = e.symbols_of("OBJECT")
        if not objs:
            return Availability.absent(
                "image carries no symbol table, so no names of its own",
                symbols=0)
        return Availability.present(globals=len(objs))

    def names(self):
        return {s.addr: s.name for s in self.executable.symbols_of("OBJECT")}

    def address_of(self, name):
        return self.executable.address_of(name)


@register
class CrossBuildGlobalMapProvider(Provider):
    """Names carried onto a stripped build from a correlated reference build."""

    capability = "global-map"
    priority = 10

    def probe(self):
        if self.title is None or self.build is None:
            return Availability.absent(
                "cross-build naming needs a title and a build id")
        con = _db.open_role("globals", self.build, self.title)
        if con is None:
            p = self.title.database("globals", self.build)
            if p is None:
                return Availability.absent(
                    "title %s declares no global map for build %r"
                    % (self.title.id, self.build))
            return Availability.absent(
                "global map for %r is declared but not built (%s)"
                % (self.build, os.path.basename(p)))
        try:
            with contextlib.closing(con):
                row = con.execute(
                    "select count(*), sum(band in ('anchored','stable')) "
                    "from gmap").fetchone()
        except Exception as exc:                            # noqa: BLE001
            return Availability.unknown("global map unreadable: %s" % exc)
        total, strong = row[0], row[1] or 0
        if not strong:
            return Availability.partial(
                "global map has no high-confidence rows", rows=total)
        return Availability.present(rows=total, high_confidence=strong)

    def names(self):
        con = _db.open_role("globals", self.build, self.title)
        if con is None:
            return {}
        with contextlib.closing(con):
            return {r[0]: r[1] for r in con.execute(
                "select dst_addr, name from gmap "
                "where band in ('anchored','stable') and name != ''")}


@register
class SubsystemProvider(Provider):
    """Resolvers declared by the title: root symbol → member → object.

    The descriptors are data; walking them is engine code. A title that declares
    none simply has no subsystem capability, which is a statement about our
    knowledge of that title rather than about the engine.
    """

    capability = "subsystem"

    def probe(self):
        if self.title is None:
            return Availability.absent("no title profile supplied")
        subs = self.title.subsystems
        if not subs:
            return Availability.absent(
                "title %s declares no subsystem resolvers" % self.title.id)
        e = self.executable
        resolvable = [s for s in subs if self._root(s) is not None] if e else []
        if e is None:
            return Availability.partial(
                "declared, but no executable to resolve against",
                declared=len(subs))
        if not resolvable:
            return Availability.partial(
                "none of the %d declared roots resolve in this image "
                "(stripped, or a different build)" % len(subs),
                declared=len(subs), resolvable=0)
        return Availability.present(declared=len(subs),
                                    resolvable=len(resolvable))

    def _root(self, sub):
        """Root address from the image's own symbols, else from the global map.

        A stripped build has no symbol table, but a cross-build global map names
        its globals anyway — so a subsystem declared once resolves on the
        prototypes *and* on the shipped builds without being declared twice.
        """
        e = self.executable
        if e is not None:
            a = e.address_of(*sub.roots)
            if a is not None:
                return a
        gm = self.sibling("global-map")
        if gm is not None and hasattr(gm, "names"):
            by_name = {}
            for addr, nm in gm.names().items():
                by_name.setdefault(nm, addr)
            for r in sub.roots:
                if r in by_name:
                    return by_name[r]
        return None

    def declared(self):
        return self.title.subsystems if self.title else ()

    def resolve(self, subsystem_id, fields=None):
        """(root address, field offset) for one declared subsystem.

        `fields` is any object exposing `offset_of(type, field)` — normally the
        field-database provider. Without it only the root is resolved.
        """
        for s in self.declared():
            if s.id != subsystem_id:
                continue
            root = self._root(s)
            if root is None:
                return None
            off = None
            if fields is not None and s.field:
                owner = self._owner_type(s)
                if owner:
                    off = fields.offset_of(owner, s.field)
            return (root, off)
        return None

    def _owner_type(self, sub):
        """The class whose member list holds the declared field.

        By convention the root symbol is an instance of a class named like it
        (`gGame` → `CGame`); a title may also name the root directly.
        """
        for r in sub.roots:
            if r.startswith("C"):
                return r
            if r.startswith("g") and len(r) > 1:
                return "C" + r[1:]
        return ""


@register
class ParameterSystemProvider(Provider):
    """Named, ranged, possibly paged tunables.

    Presence is measured, not declared. The markers are the symbol names the
    registry generates; a title whose profile lists markers but whose image has
    none of them genuinely has no parameter system, and the probe says so with
    the counts that prove it.
    """

    capability = "parameter-system"
    DEFAULT_MARKERS = ("gValueTable", "UValue", "RegisterValues__",
                       "RegisterDBValues__")

    def _markers(self):
        if self.title is None:
            return self.DEFAULT_MARKERS
        spec = getattr(self.title, "_raw_parameter_system", None)
        return self.DEFAULT_MARKERS if not spec else spec

    def probe(self):
        e = self.executable
        con = _db.open_role("parameters", self.build, self.title) \
            if self.title else None
        hits = 0
        named = 0
        if e is not None and e.symbols:
            named = len(e.symbols_of("FUNC"))
            for s in e.symbols:
                if any(m in s.name for m in self._markers()):
                    hits += 1
        if con is not None:
            try:
                with contextlib.closing(con):
                    n = con.execute("select count(*) from value").fetchone()[0]
            except Exception:                               # noqa: BLE001
                n = 0
            if n:
                return Availability.present(parameters=n, marker_symbols=hits)
        if e is None or not e.symbols:
            return Availability.unknown(
                "no parameter database for this build and no symbol table to "
                "probe for one")
        if hits:
            return Availability.partial(
                "%d registry symbols present but no parameter database built "
                "for this build" % hits, marker_symbols=hits)
        return Availability.absent(
            "no registry symbols (%s) among %d named functions; this title has "
            "no parameter system" % ("/".join(self._markers()[:2]), named),
            marker_symbols=0, named_functions=named)

    def parameters(self):
        con = _db.open_role("parameters", self.build, self.title) \
            if self.title else None
        if con is None:
            return ()
        with contextlib.closing(con):
            return [(r["name"], r["addr"], r["source"]) for r in con.execute(
                "select name, addr, source from value where addr is not null")]


@register
class RuntimeStateProvider(Provider):
    """A live, attached engine. Nothing here attaches one by itself."""

    capability = "runtime-state"

    def __init__(self, *a, **k):
        Provider.__init__(self, *a, **k)
        self.session = None

    def probe(self):
        if self.session is None:
            return Availability.absent(
                "no live engine is attached; start the emulator's debug server "
                "and attach a session")
        return Availability.present()
