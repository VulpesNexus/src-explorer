"""
srcsdk.knowledge.supersetsource — the same entity, seen in three builds at once.

The merge database joins the July 27, July 29 and August 5 prototypes into one
model: 2,389 functions, 1,133 types, 129 vtables with 2,270 slots across the
three, and — the part worth browsing — **1,160 recorded conflicts**, places
where the builds disagree about a signature, a size or a slot.

Those conflicts are the most interesting rows in the SDK and had no surface at
all. A class whose `byte_size` changed between two prototypes a week apart is
a design decision caught in the act, and the workbench should let someone find
it by clicking rather than by writing SQL.

This source is deliberately *additive on top of* the others: it never restates a
sizeof that DWARF already gave, it states how that sizeof **varied**. Its rows
are labeled per build so nothing here can be mistaken for the open image.
"""
import contextlib

from ..core import db as _db
from ..core.capability import Availability
from . import naming
from .model import Ref, Source


class SupersetSource(Source):
    """Per-build presence, drift and recorded conflicts."""

    name = "crossbuild-merge"
    priority = 50

    def __init__(self, opened):
        Source.__init__(self, opened)
        self._builds = None
        self._fnkeys = None

    def _con(self):
        t = self.opened.title
        return None if t is None else _db.open_role("types-superset", None, t)

    def probe(self):
        t = self.opened.title
        if t is None:
            return Availability.absent("no title matched")
        if t.database("types-superset") is None:
            return Availability.absent(
                "title %s declares no merged cross-build database" % t.id)
        con = self._con()
        if con is None:
            return Availability.absent(
                "the merged cross-build database is declared but not on disk")
        try:
            with contextlib.closing(con):
                self._builds = dict(
                    (r[0], r[1]) for r in con.execute(
                        "select id, name from build"))
                n = con.execute("select count(*) from conflict").fetchone()[0]
                f = con.execute("select count(*) from function").fetchone()[0]
        except Exception as exc:                            # noqa: BLE001
            return Availability.unknown("merge database unreadable: %s" % exc)
        return Availability.present(builds=len(self._builds), functions=f,
                                    conflicts=n)

    def _build_names(self):
        self.availability()
        return self._builds or {}

    def _function_keys(self):
        """{canonical name: function id} — the join into the merge database."""
        if self._fnkeys is not None:
            return self._fnkeys
        self._fnkeys = {}
        con = self._con()
        if con is None:
            return self._fnkeys
        with contextlib.closing(con):
            for fid, name, mangled in con.execute(
                    "select fb.function_id, fb.name, fb.mangled "
                    "from function_build fb"):
                self._fnkeys.setdefault(naming.qualify(name, mangled), fid)
        return self._fnkeys

    # -- listing -------------------------------------------------------------
    def kinds(self):
        return ()          # contributes to other sources' kinds, lists none

    def card(self, ref):
        if not self.usable:
            return None
        if ref.kind == "type":
            return self._card_type(ref)
        if ref.kind == "function":
            return self._card_function(ref)
        if ref.kind == "vtable":
            return self._card_vtable(ref)
        return None

    # -- cards ---------------------------------------------------------------
    def _card_type(self, ref):
        con = self._con()
        if con is None:
            return None
        names = self._build_names()
        with contextlib.closing(con):
            row = con.execute("select id from type where name=?",
                              (ref.key,)).fetchone()
            if row is None:
                return None
            per = con.execute(
                "select build_id, byte_size, n_members, size_variants "
                "from type_build where type_id=? order by build_id",
                (row[0],)).fetchall()
            conflicts = con.execute(
                "select field, build, value from conflict where etype='type' "
                "and key=? order by field, build", (ref.key,)).fetchall()

        c = self.new_card(ref, ref.key, "across %d prototypes" % len(per))
        sizes = set()
        for bid, size, nmem, variants in per:
            c.row("in %s" % names.get(bid, bid),
                  "%s bytes, %s members" % (size, nmem), self.name, "OBS", 2)
            if size is not None:
                sizes.add(size)
            if variants and variants not in ("[%s]" % size, "[]"):
                c.row("size variants in %s" % names.get(bid, bid), variants,
                      self.name, "OBS", 2)
        if len(sizes) > 1:
            c.row("layout changed between builds",
                  "sizes seen: %s" % ", ".join(str(s) for s in sorted(sizes)),
                  self.name, "OBS", 2)
            c.note("This class is not the same size in every prototype. Any "
                   "offset taken from one build must not be applied to "
                   "another without checking.")
        elif len(per) > 1:
            c.row("layout stable across builds", "%d bytes in all %d"
                  % (sizes.pop() if sizes else "?", len(per)), self.name,
                  "OBS", 2)
        self._add_conflicts(c, conflicts)
        return c

    def _card_function(self, ref):
        fid = self._function_keys().get(ref.key)
        if fid is None:
            return None
        con = self._con()
        if con is None:
            return None
        names = self._build_names()
        with contextlib.closing(con):
            per = con.execute(
                "select build_id, low_pc, high_pc, nparams, return_type, "
                "mangled, name from function_build where function_id=? "
                "order by build_id", (fid,)).fetchall()
            key = per[0][5] or per[0][6] if per else None
            conflicts = con.execute(
                "select field, build, value from conflict where "
                "etype='function' and key=? order by field, build",
                (key,)).fetchall() if key else []

        c = self.new_card(ref, ref.key, "in %d prototypes" % len(per))
        moved = set()
        for bid, lo, hi, npar, ret, _m, _n in per:
            c.row("in %s" % names.get(bid, bid),
                  "0x%08X, %d bytes, %s params" % (lo or 0, (hi or 0) - (lo or 0),
                                                   npar), self.name, "OBS", 2)
            if lo is not None:
                moved.add(lo)
        if len(per) > 1:
            c.row("address stable across builds",
                  "no" if len(moved) > 1 else "yes", self.name, "OBS", 2)
        self._add_conflicts(c, conflicts)
        return c

    def _card_vtable(self, ref):
        cls = ref.key.split("::")[0]
        con = self._con()
        if con is None:
            return None
        names = self._build_names()
        with contextlib.closing(con):
            row = con.execute("select id from vtable where class=?",
                              (cls,)).fetchone()
            if row is None:
                return None
            slots = con.execute(
                "select build_id, idx, target_sym from vtable_slot "
                "where vtable_id=? order by idx, build_id", (row[0],)).fetchall()
        if not slots:
            return None
        per_idx = {}
        for bid, idx, sym in slots:
            per_idx.setdefault(idx, {})[bid] = sym
        c = self.new_card(ref, ref.key, "slots across %d prototypes"
                          % len(names))
        differing = []
        for idx in sorted(per_idx):
            syms = per_idx[idx]
            if len(set(syms.values())) > 1:
                differing.append(idx)
                c.row("slot %d differs" % idx,
                      "; ".join("%s: %s" % (names.get(b, b), s or "(none)")
                                for b, s in sorted(syms.items())),
                      self.name, "OBS", 2)
        c.row("slots", "%d" % len(per_idx), self.name, "OBS", 2)
        c.row("slots that differ between builds", "%d" % len(differing),
              self.name, "OBS", 2)
        if differing:
            c.note("A slot that changes target between prototypes is a method "
                   "that was added, removed or reordered. Slot indices from "
                   "one build cannot be reused on another here.")
        return c

    def _add_conflicts(self, card, conflicts):
        if not conflicts:
            return
        by_field = {}
        for field, build, value in conflicts:
            by_field.setdefault(field, []).append((build, value))
        for field in sorted(by_field):
            card.row("builds disagree on %s" % field,
                     "; ".join("%s = %s" % (b, v)
                               for b, v in by_field[field]),
                     self.name, "OBS", 2)
        card.note("%d recorded conflict%s: the merge found the builds stating "
                  "different things about this entity, and kept both rather "
                  "than picking one."
                  % (len(conflicts), "" if len(conflicts) == 1 else "s"))
