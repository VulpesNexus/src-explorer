"""
Providers for the C++ object model and the type/field databases.

The object model is recovered structurally — vtables from a data motif,
inheritance from constructor store order — so it works on stripped images. The
type and field databases prefer declared information where an image carries it.
"""
import collections
import contextlib

from ..core import db as _db
from ..core import mips
from ..core.capability import Availability, Provider, register


@register
class ObjectModelProvider(Provider):
    """Vtables, vptr offsets and inheritance chains, from the image alone.

    A vtable here is two zero words followed by a run of >= MIN_SLOTS pointers
    to function starts — the cfront-lineage layout CodeWarrior emits. That
    two-slot floor is a real limit and the probe reports it: 19 % of Burnout 1's
    vtables have a single slot against 5 % of Burnout 2's, which is why the same
    detector scores 53.5 % on one and 84.8 % on the other. The difference is the
    specimen's class design, not a defect, and callers are told so.
    """

    capability = "object-model"
    MIN_SLOTS = 2

    def __init__(self, *a, **k):
        Provider.__init__(self, *a, **k)
        self._vt = None
        self._starts = None
        self._stores = None
        self._words = None
        self._limit = None

    def _decoded(self):
        """(base, words, code limit) — decoded once per provider."""
        if self._words is None:
            e = self.executable
            a, n, _o = e.text_window
            self._words = (a, e.words(a, a + n))
            self._limit = mips.code_limit(self._words[1], a)
        return self._words[0], self._words[1], self._limit

    def probe(self):
        e = self.executable
        if e is None:
            return Availability.absent("no executable loaded")
        if e.toolchain != "codewarrior-mips":
            return Availability.unknown(
                "vtable layout is a toolchain fact and this image reports "
                "toolchain %r; the two-zero-word motif is unverified there"
                % e.toolchain)
        vt = self.vtables()
        if not vt:
            return Availability.absent(
                "no two-zero-word + code-pointer-run motif anywhere; this "
                "image has no cfront-style vtables")
        # A probe stays cheap: it counts vtables, it does not walk every
        # constructor. `chains()` is available to callers that want it.
        m = dict(vtables=len(vt), slots=sum(len(v) for v in vt.values()))
        floor = self._single_slot_share()
        if floor is not None:
            m["single_slot_share"] = round(floor, 4)
            m["recall_ceiling"] = round(1.0 - floor, 4)
            if floor > 0.10:
                return Availability.partial(
                    "%.0f%% of declared vtables have fewer than %d slots and "
                    "are below the detector floor" % (100.0 * floor,
                                                      self.MIN_SLOTS), **m)
        return Availability.present(**m)

    def _single_slot_share(self):
        """Share of declared vtables below the detector floor, when knowable."""
        e = self.executable
        vt = [s for s in e.symbols if s.name.startswith("__vt__") and s.size]
        if not vt:
            return None
        small = sum(1 for s in vt if (s.size - 8) // 4 < self.MIN_SLOTS)
        return float(small) / len(vt)

    # -- the capability ----------------------------------------------------
    def function_starts(self):
        if self._starts is None:
            a, words, hi = self._decoded()
            self._starts = mips.function_starts(words, a, self.executable.entry, hi)
        return self._starts

    def vtables(self):
        """{address: [slot targets]}."""
        if self._vt is not None:
            return self._vt
        a, words, hi = self._decoded()
        starts = self.function_starts()
        out = {}
        i, total = 0, len(words)
        while i < total - 2:
            if words[i] == 0 and words[i + 1] == 0:
                j = i + 2
                while j < total and words[j] in starts:
                    j += 1
                if j - (i + 2) >= self.MIN_SLOTS and a + 4 * i >= hi:
                    out[a + 4 * i] = list(words[i + 2:j])
                    i = j
                    continue
            i += 1
        self._vt = out
        return out

    def vptr_stores(self):
        """{function: [(vtable, displacement)]} in program order."""
        if self._stores is not None:
            return self._stores
        e = self.executable
        a, words, hi = self._decoded()
        vt = self.vtables()
        starts = sorted(s for s in self.function_starts() if e.entry <= s < hi)
        bounds = dict(zip(starts, starts[1:] + [hi]))
        out = {}
        for f in starts:
            reg, got = {}, []
            for k in range((f - a) // 4, (bounds[f] - a) // 4):
                x = words[k]
                o = mips.op(x)
                if o == mips.OP_LUI:
                    reg[mips.rt(x)] = mips.imm16(x) << 16
                elif o in (mips.OP_ADDIU, mips.OP_ORI) and mips.rs(x) in reg:
                    v = reg[mips.rs(x)]
                    reg[mips.rt(x)] = (v + mips.simm16(x)) if o == mips.OP_ADDIU \
                        else (v | mips.imm16(x))
                elif o == 43 and reg.get(mips.rt(x)) in vt:
                    got.append((reg[mips.rt(x)], mips.simm16(x)))
            if got:
                out[f] = got
        self._stores = out
        return out

    def chains(self):
        """[(function, displacement, [vtable, ...])] — base first.

        A derived constructor stores its base's vptr then its own at the same
        displacement, so store order is the inheritance chain with direction.
        Segmented on slot disagreement: a static-init thunk that builds many
        unrelated objects at one displacement would otherwise read as one long
        false chain.
        """
        vt = self.vtables()

        def shares(x, y):
            A, B = vt.get(x, []), vt.get(y, [])
            k = min(len(A), len(B))
            return any(A[i] == B[i] for i in range(k))

        out = []
        for f, stores in sorted(self.vptr_stores().items()):
            per = collections.OrderedDict()
            for v, off in stores:
                per.setdefault(off, [])
                if not per[off] or per[off][-1] != v:
                    per[off].append(v)
            for off, seq in per.items():
                if len(seq) < 2:
                    continue
                cur = [seq[0]]
                segs = []
                for v in seq[1:]:
                    if shares(cur[-1], v):
                        cur.append(v)
                    else:
                        segs.append(cur)
                        cur = [v]
                segs.append(cur)
                for s in segs:
                    if len(s) > 1:
                        out.append((f, off, s))
        return out


@register
class DwarfTypeProvider(Provider):
    """Classes and sizes from a declared type database."""

    capability = "type-database"
    priority = 10


    def probe(self):
        con = self._con()
        if con is None:
            role = "types"
            t = self.title
            return Availability.absent(
                "title %s declares no %r database"
                % (t.id if t else "?", role) if not t or
                not t.database("types") else
                "the %r database is declared but not built" % role)
        try:
            with contextlib.closing(con):
                n = con.execute("select count(*) from type "
                                "where name is not null").fetchone()[0]
        except Exception as exc:                            # noqa: BLE001
            return Availability.unknown("type database unreadable: %s" % exc)
        return Availability.present(types=n)

    def _con(self):
        """A fresh read-only connection, or None. Callers must close it."""
        return None if self.title is None else _db.open_role(
            "types", None, self.title)

    def types(self):
        con = self._con()
        if con is None:
            return ()
        with contextlib.closing(con):
            return [(r[0], r[1]) for r in con.execute(
                "select name, byte_size from type where name is not null")]

    def size_of(self, name):
        con = self._con()
        if con is None:
            return None
        with contextlib.closing(con):
            r = con.execute("select byte_size from type where name=? and "
                            "byte_size order by byte_size desc limit 1",
                            (name,)).fetchone()
        return r[0] if r else None


@register
class DwarfFieldProvider(Provider):
    """Members, offsets and declared types."""

    capability = "field-database"
    priority = 10


    def probe(self):
        con = self._con()
        if con is None:
            return Availability.absent(
                "no type database, so no declared member information")
        try:
            with contextlib.closing(con):
                n = con.execute("select count(*) from member").fetchone()[0]
        except Exception as exc:                            # noqa: BLE001
            return Availability.unknown("member table unreadable: %s" % exc)
        return Availability.present(members=n)

    def _con(self):
        """A fresh read-only connection, or None. Callers must close it."""
        return None if self.title is None else _db.open_role(
            "types", None, self.title)

    def members(self, type_name):
        con = self._con()
        if con is None:
            return ()
        with contextlib.closing(con):
            return [(r[0], r[1], r[2]) for r in con.execute(
                "select m.name, m.type, m.byte_offset from member m "
                "join type t on t.id=m.type_id where t.name=? "
                "order by m.byte_offset", (type_name,))]

    def offset_of(self, type_name, field):
        for nm, _t, off in self.members(type_name):
            if nm == field:
                return off
        return None
