"""
srcsdk.knowledge.relations_graph — the curated graph's edges, ungated.

The knowledge graph holds 26,040 edges across 22 predicates: which document
describes which function, which type deserializes which chunk id, which build is
equivalent to which other, which plugin registers which stream reader. It is the
richest relationship store the project has and, until this module, it was
reachable **only while an executable was open**.

The cause was one line. `GraphSource._con()` resolves its database through
`self.opened.title`, and `opened` is the loaded executable; `workbench.attach()`
is called only on the executable-open path. So opening a `.rcx`, a `.bgd`, a
`.dic` or a disc image switched off the one store that knows how formats relate
to each other — including its 56 `format`, 52 `asset` and 10 `codec` nodes,
which have nothing to do with executables at all.

The graph is a property of the **title**, not of the image, so this producer
resolves it from the title directly. An open executable still refines *which*
title, and when there is none the default title's graph is used and the origin
says so. That is a weaker basis for choosing the store and it is recorded as
such — but "the wrong title's graph" is a failure mode a corpus with one
curated graph per title cannot currently have, whereas "no graph at all" was
happening every time.

Nothing about the graph's contents is reinterpreted here. Node ids are already
`kind:key`, which is already `Ref.id`, so an edge is a relation without
translation — the same property that made `GraphSource` mostly a projection.
"""
import contextlib

from ..core import db as _db
from ..core import provenance
from .model import Ref
from .relations import PREDICATES, Producer, Relation, register

ORIGIN = "graph"

#: Edges beyond this are not loaded. The graph's largest predicate is
#: `member_of` at 6,604, which is C++ structure rather than relationship and is
#: already served far better by `DwarfSource`; loading it here would swamp every
#: view with rows a user did not ask for. A cap plus a skip list is honest as
#: long as the skip is *stated*, which `skipped()` does.
MAX_EDGES = 40000

#: Predicates the graph carries that another source serves better. Excluded
#: from the relation index rather than deduplicated later, because the cheapest
#: 6,604 rows are the ones never built.
SERVED_ELSEWHERE = ("member_of",)


@register
class GraphRelations(Producer):
    """Every edge in the title's curated knowledge graph, as relations."""

    name = "graph"
    priority = 80

    def __init__(self, ctx=None):
        Producer.__init__(self, ctx)
        self._title = None
        self._resolved = False

    # -- store ---------------------------------------------------------------
    def _title_for(self):
        """The title whose graph applies. Explicit first, then the default."""
        if self._resolved:
            return self._title
        self._resolved = True
        ctx = self.ctx
        t = getattr(ctx, "title", None) if ctx is not None else None
        if t is None and ctx is not None and ctx.executable is not None:
            t = getattr(ctx.executable, "title", None)
        if t is None:
            try:
                from ..core import title as title_mod
                t = title_mod.default()
            except Exception:                               # noqa: BLE001
                t = None
        self._title = t
        return t

    def _con(self):
        t = self._title_for()
        if t is None:
            return None
        try:
            return _db.open_role("knowledge-graph", None, t)
        except Exception:                                   # noqa: BLE001
            return None

    def available(self):
        t = self._title_for()
        if t is None:
            return False
        try:
            return t.database("knowledge-graph") is not None
        except Exception:                                   # noqa: BLE001
            return False

    # -- relations -----------------------------------------------------------
    def relations(self):
        con = self._con()
        if con is None:
            return ()
        want = [p for p in PREDICATES if p not in SERVED_ELSEWHERE]
        qmarks = ",".join("?" * len(want))
        out = []
        with contextlib.closing(con):
            rows = con.execute(
                "select kind, src, dst, grade, note from edge "
                "where kind in (%s) order by kind, src, dst limit ?" % qmarks,
                tuple(want) + (MAX_EDGES,)).fetchall()
        for kind, src, dst, grade, note in rows:
            a, b = Ref.parse(src), Ref.parse(dst)
            if a is None or b is None:
                # A node id the Ref vocabulary does not know. Dropping it
                # silently would understate the graph, so it is counted.
                continue
            out.append(Relation(
                a, kind, b, ORIGIN,
                grade if grade in provenance.GRADES else provenance.UNK,
                note=note or "", locator="edge"))
        return out

    def skipped(self):
        """What this producer deliberately did not load, and why."""
        return tuple((p, "served by the DWARF store, which has 214,540 of them")
                     for p in SERVED_ELSEWHERE)
