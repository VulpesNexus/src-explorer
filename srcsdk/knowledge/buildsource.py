"""
srcsdk.knowledge.buildsource — the same engine seen in more than one build.

Two stores, one idea. The `crossbuild-map` role carries 791 retail functions
named by correlation against the August 5 reference build; the `globals` role
carries the retail global map, whose confidence bands were calibrated by
leave-one-out over 439 held-out anchors. Both answer the same question — *where
did this thing move to?* — so both live here.

**Confidence is not decoration in this source, it is the payload.** A `stable`
global is 99.6% exact and a `shifted` one is 27.8% exact, and an interface that
showed both as "0x003602F0" without saying which would be actively misleading.
Every address row therefore carries its band, and `extrapolated` rows say in
words that they are uncalibrated and must not be used.

The build list itself also comes from here, because a build is a browsable thing:
which image, which platform, whether the file is present on this machine.
"""
import contextlib

from ..core import db as _db
from ..core.capability import Availability
from . import naming
from .model import Ref, Source

#: What each band means, measured. `RETAIL_GLOBAL_MAP.md` is the authority.
_BAND = {
    "anchored": ("the address is itself a correlation equation", "OBS"),
    "stable": ("interpolated inside a run with zero net growth -- "
               "99.6% exact on held-out anchors, worst miss 176 bytes", "SUP"),
    "shifted": ("interpolated inside a run that changed size -- 27.8% exact, "
                "93.8% within the stated bound", "INF"),
    "extrapolated": ("outside the anchor span -- UNCALIBRATED, do not use",
                     "SPEC"),
}


class CrossBuildSource(Source):
    """Builds, and the per-build addresses of functions and globals."""

    name = "crossbuild"
    priority = 60

    def __init__(self, opened):
        Source.__init__(self, opened)
        self._have_globals = False
        self._have_map = False
        self._fnmap = None

    # -- store ---------------------------------------------------------------
    def _globals_con(self):
        t, b = self.opened.title, self.opened.build
        return None if (t is None or b is None) else \
            _db.open_role("globals", b, t)

    def _map_con(self):
        t, b = self.opened.title, self.opened.build
        return None if (t is None or b is None) else \
            _db.open_role("crossbuild-map", b, t)

    def probe(self):
        t = self.opened.title
        if t is None:
            return Availability.absent("no title matched, so no build data")
        m = dict(builds=len(t.builds))
        g, f = self._globals_con(), self._map_con()
        if g is not None:
            self._have_globals = True
            try:
                with contextlib.closing(g):
                    m["globals"] = g.execute(
                        "select count(*) from gmap where name != ''"
                    ).fetchone()[0]
            except Exception:                               # noqa: BLE001
                self._have_globals = False
        if f is not None:
            self._have_map = True
            try:
                with contextlib.closing(f):
                    m["functions"] = f.execute(
                        "select count(*) from map where name is not null"
                    ).fetchone()[0]
            except Exception:                               # noqa: BLE001
                self._have_map = False
        if not (self._have_globals or self._have_map):
            b = self.opened.build
            if b is None:
                return Availability.partial(
                    "the image was not matched to a declared build, so no "
                    "correlation data can be selected", **m)
            return Availability.partial(
                "build %r is the reference or is uncorrelated: it carries its "
                "own names, so nothing is carried onto it" % b, **m)
        return Availability.present(**m)

    # -- listing -------------------------------------------------------------
    def kinds(self):
        return ("build",)

    def count(self, kind):
        if kind == "build":
            t = self.opened.title
            return len(t.builds) if t else 0
        return None

    def list(self, kind, limit=None, offset=0):
        if kind != "build":
            return ()
        t = self.opened.title
        if t is None:
            return ()
        ids = list(t.builds)[offset:]
        if limit is not None:
            ids = ids[:limit]
        return [Ref("build", i) for i in ids]

    def search(self, text, limit=50):
        t = self.opened.title
        if t is None or not text:
            return ()
        low = text.lower()
        return [Ref("build", b.id) for b in t.builds.values()
                if low in b.id.lower() or low in (b.label or "").lower()][:limit]

    # -- cards ---------------------------------------------------------------
    def card(self, ref):
        if ref.kind == "build":
            return self._card_build(ref)
        if ref.kind == "global":
            return self._card_global(ref)
        if ref.kind == "function":
            return self._card_function(ref)
        return None

    def _card_build(self, ref):
        import os
        t = self.opened.title
        if t is None:
            return None
        b = t.build(ref.key)
        if b is None:
            return None
        c = self.new_card(ref, b.label or b.id, "%s build of %s"
                          % (getattr(b, "platform", "?"), t.name))
        c.row("id", b.id, self.name)
        for attr in ("platform", "region", "role", "label"):
            v = getattr(b, attr, None)
            if v:
                c.row(attr, v, self.name)
        if b.image:
            c.row("image", os.path.basename(b.image), self.name)
            c.row("present on this machine", "yes" if b.exists else "no",
                  self.name)
        if self.opened.build == b.id:
            c.note("This is the build currently open.")
        for role in t.database_roles():
            p = t.database(role, b.id)
            if p:
                c.row("database: %s" % role, os.path.basename(p), self.name)
        return c

    def _card_global(self, ref):
        con = self._globals_con()
        if con is None:
            return None
        with contextlib.closing(con):
            row = con.execute(
                "select aug5_addr, dst_addr, name, aug5_size, band, bound, "
                "votes, functions from gmap where name=? "
                "order by (band='anchored') desc limit 1",
                (ref.key,)).fetchone()
        if row is None:
            return None
        band = row[4] or ""
        meaning, grade = _BAND.get(band, ("", None))
        c = self.new_card(ref, ref.key, "global, carried onto %s"
                          % (self.opened.build_label or self.opened.build))
        c.row("address in this build", "0x%08X" % row[1], self.name, grade)
        c.row("address in the reference build", "0x%08X" % row[0], self.name,
              "OBS")
        c.row("confidence band", band, self.name, grade)
        if meaning:
            c.row("what that band means", meaning, self.name, grade)
        if row[3]:
            c.row("size in the reference build", "%d bytes" % row[3], self.name)
        if row[6]:
            c.row("independent voters", "%d across %d matched functions"
                  % (row[6], row[7] or 0), self.name)
        if band == "extrapolated":
            c.note("This address is EXTRAPOLATED: it lies outside the anchor "
                   "span and is uncalibrated. Do not patch against it.")
        elif band == "shifted":
            c.note("This address was interpolated inside a run that changed "
                   "size. Only 27.8%% of such rows are exact; %s"
                   % ("the stated bound is %d bytes." % row[5] if row[5]
                      else "no bound was recorded."))
        return c

    def _function_map(self):
        """{canonical name: row}. Built once — the map is only ~791 rows, but
        rescanning it for every card visited would still be wasteful."""
        if self._fnmap is not None:
            return self._fnmap
        self._fnmap = {}
        con = self._map_con()
        if con is None:
            return self._fnmap
        with contextlib.closing(con):
            for r in con.execute(
                    "select retail_addr, retail_end, aug5_addr, name, mangled, "
                    "confidence, level, insns, calls, calls_ok from map "
                    "where name is not null"):
                # The map stores the reference build's spelling of the name;
                # canonicalize so it joins with every other source.
                self._fnmap.setdefault(naming.qualify(r[3], r[4]), r)
        return self._fnmap

    def _card_function(self, ref):
        r = self._function_map().get(ref.key)
        if r is not None:
            c = self.new_card(ref, ref.key, "correlated onto %s"
                              % (self.opened.build_label or self.opened.build))
            c.row("address in this build", "0x%08X" % r[0], self.name,
                  _conf_grade(r[5]))
            c.row("address in the reference build", "0x%08X" % r[2], self.name,
                  "OBS")
            c.row("correlation confidence", r[5] or "?", self.name,
                  _conf_grade(r[5]))
            if r[6]:
                c.row("match level", r[6], self.name)
            if r[7]:
                c.row("instructions", "%d" % r[7], self.name)
            if r[8]:
                c.row("call sites", "%d (%d verified)" % (r[8], r[9] or 0),
                      self.name)
            if (r[5] or "").lower() in ("speculative", "weak"):
                c.note("This correlation is not confirmed. Treat the address "
                       "as a lead, not as a fact.")
            return c
        return None


def _conf_grade(conf):
    return {"confirmed": "OBS", "strong": "SUP", "likely": "INF",
            "speculative": "SPEC"}.get((conf or "").lower())
