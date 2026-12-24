"""
srcsdk.knowledge.paramsource — the Value Database, and the declared subsystems.

Two title-level capabilities that had no browsable surface at all.

**Parameters.** Burnout 2's paged parameter registry is the game's balance: 426
located tunables with legal minimum and maximum, each at a known address in the
shipping build. Burnout 1 has none, and that is a measurement rather than a
gap — `providers.knowledge.ParameterSystemProvider` counts zero registry
symbols among 3,615 named functions and says so. This source reports the same
verdict in the same words, because it asks the same provider.

**Subsystems.** A subsystem here is a declared resolver — root symbol, member,
protocol — that turns a name into a live address. The names are title data; the
resolution is engine code. Showing them matters because a subsystem is the entry
point to the running game: `gGame -> mpCurrentGameMode -> CGameMode` is how the
frame loop is reached, and until now that path existed only in a JSON file.

Neither half computes anything. Both read a provider that already exists, and
both surface the provider's own `Availability` when it cannot answer.
"""
import contextlib

from ..core import db as _db
from ..core.capability import Availability
from .model import Ref, Source


class ParameterSource(Source):
    """Named, ranged tunables from the parameter database."""

    name = "valuedb"
    priority = 70

    def __init__(self, opened):
        Source.__init__(self, opened)
        self._n = 0

    def _con(self):
        t, b = self.opened.title, self.opened.build
        return None if t is None else _db.open_role("parameters", b, t)

    def probe(self):
        caps = self.opened.capabilities
        if caps is not None:
            av = caps.explain("parameter-system")
            if not av.usable:
                # Reuse the provider's verdict verbatim. Two components must
                # never disagree about whether a title has a parameter system.
                return av
        con = self._con()
        if con is None:
            return Availability.absent(
                "no parameter database is declared for build %r"
                % (self.opened.build,))
        try:
            with contextlib.closing(con):
                self._n = con.execute(
                    "select count(*) from value where name is not null"
                ).fetchone()[0]
        except Exception as exc:                            # noqa: BLE001
            return Availability.unknown("parameter database unreadable: %s"
                                        % exc)
        return Availability.present(parameters=self._n)

    def kinds(self):
        return ("parameter",) if self.usable else ()

    def count(self, kind):
        self.availability()
        return self._n if kind == "parameter" else None

    def list(self, kind, limit=None, offset=0):
        if kind != "parameter":
            return ()
        con = self._con()
        if con is None:
            return ()
        with contextlib.closing(con):
            rows = con.execute(
                "select source, name from value where name is not null "
                "order by source, name limit ? offset ?",
                (-1 if limit is None else limit, offset)).fetchall()
        return [Ref("parameter", "%s/%s" % (r[0], r[1])) for r in rows]

    def search(self, text, limit=50):
        con = self._con()
        if con is None or not text:
            return ()
        pat = "%" + text.replace("%", "").replace("_", "") + "%"
        with contextlib.closing(con):
            rows = con.execute(
                "select source, name from value where name like ? or "
                "source like ? order by length(name) limit ?",
                (pat, pat, limit)).fetchall()
        return [Ref("parameter", "%s/%s" % (r[0], r[1])) for r in rows]

    def card(self, ref):
        if ref.kind != "parameter" or "/" not in ref.key:
            return None
        source, name = ref.key.split("/", 1)
        con = self._con()
        if con is None:
            return None
        with contextlib.closing(con):
            r = con.execute(
                "select addr, display, page_meaning, npages, stride, vmin, "
                "vmax, n_exact, n_close, confidence, method, oracle_values "
                "from value where source=? and name=? limit 1",
                (source, name)).fetchone()
        if r is None:
            return None
        c = self.new_card(ref, name, "parameter from %s" % source)
        c.row("table", source, self.name)
        if r[0] is not None:
            c.row("address", "0x%08X" % r[0], self.name, _grade(r[9]))
        else:
            c.row("address", "(not located)", self.name, "UNK")
        if r[1]:
            c.row("display name", r[1], self.name)
        if r[5] is not None or r[6] is not None:
            c.row("legal range", "%s .. %s" % (_num(r[5]), _num(r[6])),
                  self.name)
        if r[3]:
            c.row("pages", "%d (%s)" % (r[3], r[2] or "meaning unrecorded"),
                  self.name)
        if r[4]:
            c.row("stride", "%d bytes" % r[4], self.name)
        c.row("confidence", r[9] or "?", self.name, _grade(r[9]))
        if r[10]:
            c.row("how it was located", r[10], self.name)
        if r[7] is not None:
            c.row("oracle agreement", "%s exact, %s close"
                  % (r[7], r[8] if r[8] is not None else "?"), self.name)
        if r[0] is None:
            c.note("This parameter is named by the oracle but has not been "
                   "located in this image, so there is no address to inspect "
                   "or patch.")
        c.note("Editing is deliberately not offered here. The workbench "
               "browses; changing a default table is a patch, and a patch "
               "goes through the pnach pipeline where it can be verified.")
        return c


class SubsystemSource(Source):
    """Declared root-symbol resolvers: the entry points to the running game."""

    name = "subsystem"
    priority = 65

    def _provider(self):
        caps = self.opened.capabilities
        return None if caps is None else caps.get("subsystem")

    def probe(self):
        caps = self.opened.capabilities
        if caps is None:
            return Availability.absent("no capability set was resolved")
        return caps.explain("subsystem")

    def _declared(self):
        t = self.opened.title
        return list(t.subsystems) if t else []

    def kinds(self):
        return ("subsystem",) if self._declared() else ()

    def count(self, kind):
        return len(self._declared()) if kind == "subsystem" else None

    def list(self, kind, limit=None, offset=0):
        if kind != "subsystem":
            return ()
        subs = self._declared()[offset:]
        if limit is not None:
            subs = subs[:limit]
        return [Ref("subsystem", s.id) for s in subs]

    def search(self, text, limit=50):
        low = (text or "").lower()
        if not low:
            return ()
        return [Ref("subsystem", s.id) for s in self._declared()
                if low in s.id.lower() or low in (s.meaning or "").lower()][:limit]

    def card(self, ref):
        if ref.kind != "subsystem":
            return None
        for s in self._declared():
            if s.id != ref.key:
                continue
            c = self.new_card(ref, s.id, s.meaning or "declared resolver")
            c.row("root symbols", ", ".join(s.roots), self.name)
            if s.field:
                c.row("member", s.field, self.name)
            if s.protocol:
                c.row("protocol", s.protocol, self.name,
                      ref=Ref("type", s.protocol))
            prov = self._provider()
            fields = self.opened.capabilities.get("field-database") \
                if self.opened.capabilities else None
            resolved = None
            if prov is not None:
                try:
                    resolved = prov.resolve(s.id, fields)
                except Exception:                           # noqa: BLE001
                    resolved = None
            if resolved:
                root, off = resolved
                c.row("root address in this build", "0x%08X" % root, self.name,
                      "OBS", 3)
                if off is not None:
                    c.row("member offset", "+%d" % off, self.name, "OBS", 2)
                    c.row("object pointer read from", "0x%08X" % (root + off),
                          self.name, "INF")
            else:
                c.note("This resolver's root does not resolve in the open "
                       "image: either the build is stripped and no global map "
                       "names it, or this build does not have it.")
            if s.protocol:
                c.link("protocol", [Ref("type", s.protocol)], self.name)
            for r in s.roots:
                c.link("root symbol", [Ref("global", r)], self.name)
            return c
        return None


def _grade(conf):
    return {"confirmed": "OBS", "exact": "OBS", "strong": "SUP",
            "likely": "INF", "speculative": "SPEC"}.get((conf or "").lower())


def _num(v):
    if v is None:
        return "?"
    if float(v) == int(float(v)):
        return "%d" % int(float(v))
    return "%g" % v
