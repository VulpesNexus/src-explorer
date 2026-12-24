"""
srcsdk.knowledge.dwarfsource — what the compiler wrote down.

The `types` database role is the DWARF-1 recovery: 2,311 functions, 33,118
types, 214,540 members, 15,359 variables and 2,595 compile units, all *declared*
rather than inferred. That is evidence tier DECLARED, the second-strongest the
project recognizes, and it is why this source has a high priority: when DWARF
and a structural recovery disagree, DWARF's row should be the one at the top.

Inheritance and ownership do **not** come from this database. The sqlite drops
the 1,396 inheritance DIEs, so `model.inherit` and `intel.ownership` re-read the
`.debug` section directly. Both take about a second, so both are lazy: nothing
here parses `.debug` until a card actually needs an ancestry or a holder list.
*Correction, 2026-09-25 (SRC-XT-EXH, contradiction XC-07):* the stated reason is
stale; both stores now carry an `inherit` table (added by
`Software/dwarf1/add_inheritance.py`: `b2_dwarf.sqlite` 1,396 rows,
`b1_dwarf.sqlite` 5,128 rows, which are 103 and 40 distinct edges repeated per
compile unit). The lazy re-read may still be the right design; this paragraph no
longer explains why.

**There is no writer relation and this source does not fake one.** The SDK has
no call graph over the image — `intel.service._plan_writers` says so in those
words — so a field card reports writers as a named gap rather than showing an
empty list that reads like "nothing writes this".
"""
import contextlib

from ..core import db as _db
from ..core.capability import Availability
from . import naming
from .model import Ref, Source

_LIMIT = 4000


class DwarfSource(Source):
    """Declared functions, types, members, globals and translation units."""

    name = "dwarf"
    priority = 80

    def __init__(self, opened):
        Source.__init__(self, opened)
        self._counts = None
        self._hier = None
        self._own = None
        self._hier_tried = False
        self._own_tried = False
        self._fnkeys = None
        self._foreign = None

    # -- store ---------------------------------------------------------------
    def _con(self):
        t = self.opened.title
        return None if t is None else _db.open_role("types", None, t)

    def probe(self):
        t = self.opened.title
        if t is None:
            return Availability.absent("the image matched no declared title, "
                                       "so no type database applies")
        if t.database("types") is None:
            return Availability.absent(
                "title %s declares no 'types' database; this specimen has no "
                "recovered DWARF" % t.id)
        con = self._con()
        if con is None:
            return Availability.absent(
                "the 'types' database is declared but is not on disk")
        try:
            with contextlib.closing(con):
                q = con.execute
                self._counts = {
                    "function": q("select count(*) from function").fetchone()[0],
                    "type": q("select count(*) from type where name is not null "
                              "and name not like '@anon%'").fetchone()[0],
                    "field": q("select count(*) from member").fetchone()[0],
                    "global": q("select count(*) from variable where "
                                "kind='global'").fetchone()[0],
                    "source-file": q("select count(distinct name) from "
                                     "compile_unit").fetchone()[0],
                }
        except Exception as exc:                            # noqa: BLE001
            return Availability.unknown("type database unreadable: %s" % exc)
        return Availability.present(**self._counts)

    def describes_open_build(self):
        """Does this DWARF describe the image that is actually open?

        The `types` role is declared once per title, not per build, because
        only one build carries debug information — so on every *other* build
        the layouts still apply and **the addresses do not**. Getting this
        wrong would print an August 5 address on a retail card under the label
        "address", which is precisely the kind of quietly wrong fact this
        workbench exists to prevent.
        """
        if self._foreign is None:
            t, b = self.opened.title, self.opened.build
            ref = t.reference_build() if t else None
            self._foreign = not (ref is not None and b is not None
                                 and ref.id == b)
        return not self._foreign

    @property
    def address_label(self):
        if self.describes_open_build():
            return "address"
        ref = self.opened.title.reference_build()
        return "address in %s" % (ref.label or ref.id)

    def _address_note(self, card):
        if self.describes_open_build():
            return
        ref = self.opened.title.reference_build()
        card.note(
            "Addresses on this card come from %s, the only build that carries "
            "debug information. Layouts, types and names carry across; "
            "addresses do not. For this build's address see the crossbuild "
            "source." % (ref.label or ref.id))

    def _function_keys(self):
        """{canonical qualified name: the unqualified name DWARF stores}.

        Built once. This is the join that makes `function:CGame::Impact`
        resolve here as well as in the graph; see `knowledge.naming` for the
        measurement behind choosing the qualified spelling.
        """
        if self._fnkeys is not None:
            return self._fnkeys
        out = {}
        con = self._con()
        if con is None:
            self._fnkeys = out
            return out
        with contextlib.closing(con):
            for name, mangled in con.execute(
                    "select name, mangled from function where name is not null"):
                out.setdefault(naming.qualify(name, mangled), (name, mangled))
        self._fnkeys = out
        return out

    # -- lazy structural recoveries -----------------------------------------
    def hierarchy(self):
        """Declared inheritance, re-read from `.debug`. ~1s, once."""
        if not self._hier_tried:
            self._hier_tried = True
            try:
                from ..model import inherit
                self._hier = inherit.recover(self.opened.executable,
                                             build=self.opened.build or "")
            except Exception:                               # noqa: BLE001
                self._hier = None
        return self._hier

    def ownership(self):
        """Contains / references / array-of relations. ~1s, once."""
        if not self._own_tried:
            self._own_tried = True
            try:
                from ..intel import ownership
                self._own = ownership.recover(self.opened.executable,
                                              build=self.opened.build or "")
            except Exception:                               # noqa: BLE001
                self._own = None
        return self._own

    # -- listing -------------------------------------------------------------
    def kinds(self):
        if not self.usable:
            return ()
        return ("function", "type", "field", "global", "source-file")

    def count(self, kind):
        self.availability()
        return (self._counts or {}).get(kind)

    _LIST_SQL = {
        "type": "select distinct name from type where name is not null and "
                "name not like '@anon%' order by name",
        "global": "select distinct name from variable where kind='global' and "
                  "name is not null order by name",
        "source-file": "select distinct name from compile_unit where name is "
                       "not null order by name",
    }

    def list(self, kind, limit=None, offset=0):
        if not self.usable:
            return ()
        con = self._con()
        if con is None:
            return ()
        lim = _LIMIT if limit is None else limit
        if kind == "function":
            keys = sorted(self._function_keys())[offset:offset + lim]
            return [Ref(kind, k) for k in keys]
        with contextlib.closing(con):
            if kind == "field":
                rows = con.execute(
                    "select t.name || '::' || m.name from member m "
                    "join type t on t.id=m.type_id where t.name is not null "
                    "order by t.name, m.byte_offset limit ? offset ?",
                    (lim, offset)).fetchall()
            elif kind in self._LIST_SQL:
                rows = con.execute(self._LIST_SQL[kind] + " limit ? offset ?",
                                   (lim, offset)).fetchall()
            else:
                return ()
        return [Ref(kind, r[0]) for r in rows]

    def search(self, text, limit=50):
        if not self.usable or not text:
            return ()
        con = self._con()
        if con is None:
            return ()
        pat = "%" + text.replace("%", "").replace("_", "") + "%"
        low = text.lower()
        out = [Ref("function", k) for k in sorted(self._function_keys())
               if low in k.lower()][:limit]
        if len(out) >= limit:
            return out
        with contextlib.closing(con):
            for kind, sql in (
                ("type", "select distinct name from type where name like ? and "
                         "name not like '@anon%' order by length(name) limit ?"),
                ("global", "select distinct name from variable where "
                           "kind='global' and name like ? order by "
                           "length(name) limit ?"),
                ("source-file", "select distinct name from compile_unit where "
                                "name like ? order by length(name) limit ?"),
            ):
                if len(out) >= limit:
                    break
                for r in con.execute(sql, (pat, limit - len(out))):
                    out.append(Ref(kind, r[0]))
            if len(out) < limit and "::" in text:
                for r in con.execute(
                        "select t.name || '::' || m.name from member m join "
                        "type t on t.id=m.type_id where t.name || '::' || "
                        "m.name like ? limit ?", (pat, limit - len(out))):
                    out.append(Ref("field", r[0]))
        return out

    # -- cards ---------------------------------------------------------------
    def card(self, ref):
        if not self.usable:
            return None
        fn = getattr(self, "_card_" + ref.kind.replace("-", "_"), None)
        return fn(ref) if fn else None

    def _card_type(self, ref):
        con = self._con()
        if con is None:
            return None
        with contextlib.closing(con):
            row = con.execute(
                "select id, kind, byte_size from type where name=? "
                "order by (byte_size is null), byte_size desc limit 1",
                (ref.key,)).fetchone()
            if row is None:
                return None
            kind, size = row[1], row[2]
            # Union across every definition of the name. CodeWarrior emits the
            # class once per translation unit that includes its header, and
            # taking a single row would show whichever copy happened to sort
            # first rather than the fullest description available.
            members = con.execute(
                "select distinct m.name, m.type, m.byte_offset from member m "
                "join type t on t.id=m.type_id where t.name=? "
                "order by m.byte_offset", (ref.key,)).fetchall()
            defs = con.execute("select count(*) from type where name=?",
                               (ref.key,)).fetchone()[0]
        methods = sorted(k for k in self._function_keys()
                         if naming.owner_of(k) == ref.key)

        c = self.new_card(ref, ref.key, kind.replace("_", " "))
        c.row("declared kind", kind.replace("_", " "), self.name, "OBS", 2)
        if size is not None:
            c.row("sizeof", "%d bytes (0x%X)" % (size, size), self.name,
                  "OBS", 2)
        c.row("own members", "%d" % len(members), self.name, "OBS", 2)
        if defs > 1:
            c.row("definitions in the image", "%d" % defs, self.name, "OBS", 2)

        h = self.hierarchy()
        if h is not None and h.covers(ref.key):
            base = h.base_of(ref.key)
            if base:
                c.row("base class", base, self.name, "OBS", 2,
                      ref=Ref("type", base))
            else:
                c.row("base class", "(declares none)", self.name, "OBS", 2)
            chain = h.chain(ref.key)
            if len(chain) > 1:
                c.row("ancestry", " -> ".join(chain), self.name, "OBS", 2)
                c.link("ancestors", [Ref("type", x) for x in chain[1:]],
                       "dwarf/.debug")
            kids = h.children_of(ref.key)
            if kids:
                c.link("derived classes", [Ref("type", k) for k in sorted(kids)],
                       "dwarf/.debug")
        elif not self.opened.executable.has_debug_info:
            c.note("Inheritance is read from the `.debug` section and this "
                   "image has none, so no ancestry can be shown for it. The "
                   "reference build's hierarchy applies to the same classes; "
                   "it is simply not readable from here.")
        elif h is not None:
            c.note("The compiler described no base class for this type. That "
                   "is silence, not a statement that it has none.")

        c.link("own members", [Ref("field", "%s::%s" % (ref.key, m[0]))
                               for m in members if m[0]], self.name)
        # Inherited members are the reason a 3-member class is 16,640 bytes.
        # Single inheritance at offset 0 means the base's layout *is* the
        # object's prefix, so walking the chain is the true member list.
        if h is not None and h.covers(ref.key):
            for anc in h.chain(ref.key)[1:]:
                inh = self._members_of(anc)
                if inh:
                    c.link("inherited from %s" % anc,
                           [Ref("field", "%s::%s" % (anc, m)) for m in inh],
                           "dwarf/.debug")
        c.link("methods", [Ref("function", m) for m in methods[:400]],
               self.name, truncated=max(0, len(methods) - 400))

        o = self.ownership()
        if o is not None:
            held = o.held_by(ref.key)
            if held:
                c.link("held by", [Ref("type", r.holder) for r in held],
                       "dwarf/ownership",
                       note="classes that contain or point at this one")
        return c

    def _members_of(self, type_name):
        """Ordered own-member names of a type. Used to expand an ancestry."""
        con = self._con()
        if con is None:
            return ()
        with contextlib.closing(con):
            return [r[0] for r in con.execute(
                "select distinct m.name from member m join type t on "
                "t.id=m.type_id where t.name=? and m.name is not null "
                "order by m.byte_offset", (type_name,))]

    def _card_field(self, ref):
        if "::" not in ref.key:
            return None
        owner, field = ref.key.rsplit("::", 1)
        con = self._con()
        if con is None:
            return None
        with contextlib.closing(con):
            row = con.execute(
                "select m.type, m.byte_offset, m.bit_size, m.bit_offset "
                "from member m join type t on t.id=m.type_id "
                "where t.name=? and m.name=? limit 1",
                (owner, field)).fetchone()
            if row is None:
                return None
            declared = con.execute(
                "select byte_size from type where name=? and byte_size "
                "limit 1", (_bare_type(row[0]),)).fetchone()

        c = self.new_card(ref, field, "member of %s" % owner)
        c.row("owner", owner, self.name, "OBS", 2, ref=Ref("type", owner))
        c.row("declared type", row[0], self.name, "OBS", 2,
              ref=_type_ref(row[0]))
        c.row("offset", "+%d (0x%X)" % (row[1], row[1]), self.name, "OBS", 2)
        if row[2]:
            c.row("bitfield", "%d bits at bit %s" % (row[2], row[3]),
                  self.name, "OBS", 2)
        if declared:
            c.row("size of declared type", "%d bytes" % declared[0], self.name,
                  "OBS", 2)
        c.note("Writers of this field are not recoverable: the SDK has no call "
               "graph over the image. `intel.service` records this as a "
               "MISSING_CALLGRAPH gap; a runtime watchpoint would answer it at "
               "a stronger tier.")
        return c

    def _card_function(self, ref):
        entry = self._function_keys().get(ref.key)
        if entry is None:
            return None
        raw, mangled = entry
        con = self._con()
        if con is None:
            return None
        # Match on the mangled symbol when there is one: DWARF stores methods
        # unqualified, so `name` alone is ambiguous across classes.
        where = "f.mangled=?" if mangled else "f.name=? and f.mangled is null"
        arg = (mangled,) if mangled else (raw,)
        with contextlib.closing(con):
            row = con.execute(
                "select f.low_pc, f.high_pc, f.return_type, f.mangled, "
                "f.is_global, f.pure_virtual, c.name, f.id from function f "
                "left join compile_unit c on c.id=f.cu_id where %s limit 1"
                % where, arg).fetchone()
            if row is None:
                return None
            params = con.execute(
                "select name, type from variable where func_id=? and "
                "kind='param' order by id", (row[7],)).fetchall()
            locals_ = con.execute(
                "select count(*) from variable where func_id=? and "
                "kind='local'", (row[7],)).fetchone()[0]

        owner, method = naming.split(ref.key)
        c = self.new_card(ref, method, owner or "free function")
        if row[0] is not None:
            c.row(self.address_label, "0x%08X" % row[0], self.name, "OBS", 2)
            self._address_note(c)
        if row[0] is not None and row[1]:
            c.row("size", "%d bytes (%d instructions)"
                  % (row[1] - row[0], (row[1] - row[0]) // 4), self.name,
                  "OBS", 2)
        c.row("returns", row[2] or "(none declared)", self.name, "OBS", 2)
        if row[3]:
            c.row("mangled", row[3], self.name, "OBS", 2)
        c.row("linkage", "global" if row[4] else "static", self.name, "OBS", 2)
        if row[5]:
            c.row("pure virtual", "yes", self.name, "OBS", 2)
        for nm, ty in params:
            c.row("parameter", "%s %s" % (ty or "?", nm or "?"), self.name,
                  "OBS", 2, ref=_type_ref(ty))
        if locals_:
            c.row("local variables", "%d" % locals_, self.name, "OBS", 2)
        if owner:
            c.link("declaring class", [Ref("type", owner)], self.name)
        if row[6]:
            c.link("translation unit", [Ref("source-file", row[6])], self.name)
        return c

    def _card_global(self, ref):
        con = self._con()
        if con is None:
            return None
        with contextlib.closing(con):
            row = con.execute(
                "select v.type, v.loc_kind, v.loc_addr, c.name from variable v "
                "left join compile_unit c on c.id=v.cu_id where v.kind='global' "
                "and v.name=? order by (v.loc_addr is null) limit 1",
                (ref.key,)).fetchone()
        if row is None:
            return None
        c = self.new_card(ref, ref.key, "declared global")
        c.row("declared type", row[0], self.name, "OBS", 2, ref=_type_ref(row[0]))
        if row[2] is not None:
            c.row(self.address_label, "0x%08X" % row[2], self.name, "OBS", 2)
            self._address_note(c)
        c.row("location kind", row[1] or "?", self.name, "OBS", 2)
        if row[3]:
            c.link("declared in", [Ref("source-file", row[3])], self.name)
        return c

    def _card_source_file(self, ref):
        con = self._con()
        if con is None:
            return None
        with contextlib.closing(con):
            ids = [r[0] for r in con.execute(
                "select id from compile_unit where name=?", (ref.key,))]
            if not ids:
                return None
            qs = ",".join("?" * len(ids))
            fns = con.execute(
                "select distinct name, mangled from function where cu_id in "
                "(%s) and name is not null" % qs, ids).fetchall()
            gls = con.execute(
                "select distinct name from variable where cu_id in (%s) and "
                "kind='global' and name is not null order by name" % qs,
                ids).fetchall()
            producer = con.execute(
                "select producer from compile_unit where id=?",
                (ids[0],)).fetchone()
        c = self.new_card(ref, ref.key, "translation unit")
        c.row("compile units with this name", "%d" % len(ids), self.name,
              "OBS", 2)
        if producer and producer[0]:
            c.row("producer", producer[0], self.name, "OBS", 2)
        c.row("functions", "%d" % len(fns), self.name, "OBS", 2)
        c.link("functions", [Ref("function", naming.qualify(r[0], r[1]))
                             for r in sorted(fns)], self.name)
        c.link("globals", [Ref("global", r[0]) for r in gls], self.name)
        return c


def _bare_type(text):
    """`struct RwModuleInfo *` → `RwModuleInfo`. Best effort, never raises."""
    if not text:
        return ""
    t = text.replace("*", " ").replace("&", " ").replace("[]", " ").strip()
    for kw in ("const ", "volatile ", "struct ", "class ", "union ", "enum "):
        while t.startswith(kw):
            t = t[len(kw):]
    return t.split()[0] if t.split() else ""


def _type_ref(text):
    """A Ref to a declared type named inside a type string, when there is one."""
    bare = _bare_type(text)
    if not bare or bare in _PRIMITIVE:
        return None
    return Ref("type", bare)


#: DWARF's own base-type spellings. Linking these would produce dead ends.
_PRIMITIVE = frozenset((
    "void", "signed_integer", "unsigned_integer", "signed_char",
    "unsigned_char", "signed_short", "unsigned_short", "signed_long",
    "unsigned_long", "float", "double", "boolean", "char", "int", "long",
    "short", "unsigned", "signed",
))
