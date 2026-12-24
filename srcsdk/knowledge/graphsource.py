"""
srcsdk.knowledge.graphsource — the curated model, with its evidence attached.

`Software/graph/b2_graph.sqlite` is the project's canonical knowledge model:
12,157 nodes, 23,505 edges and 48,271 evidence records spanning things no other
store holds — algorithms, file formats, assets, codecs, tests, documentation,
open unknowns and the claims that connect them. Crucially it is the only store
that **grades** what it knows (OBS / SUP / INF / UNK) and the only one that
records *why* it knows it.

That makes this source the workbench's provenance backbone. DWARF supplies depth
-- 214,540 members against the graph's 6,604 — and the graph supplies the
evidence chain and the connections to everything that is not a C++ declaration.
The two meet on shared keys: types agree 1,006/1,006 and functions agree
2,300/2,300 once names are canonicalized (`knowledge.naming`).

Node ids are already `kind:key`, which is exactly `Ref.id`. So an edge is a link
with no translation at all — the graph was built in the shape a browser wants,
and this module is mostly a projection rather than a conversion.
"""
import contextlib
import json

from ..core import db as _db
from ..core.capability import Availability
from .model import Ref, Source, from_graph_kind

#: Edge kinds worth reading in reverse, and what the reverse reads as. An edge
#: the graph states as "A documents B" is, from B's side, "documented by A".
_INVERSE = {
    "member_of": "members",
    "part_of": "parts",
    "documents": "documented by",
    "defined_in": "defines",
    "references": "referenced by",
    "owns": "owned by",
    "tests": "tested by",
    "evidence_for": "supported by",
    "implements": "implemented by",
    "validates": "validated by",
    "unlocks": "unlocked by",
    "decodes": "decoded by",
    "describes": "described by",
    "blocks": "blocked by",
    "encodes": "encoded by",
    "constructs": "constructed by",
    "deserializes": "deserialized by",
    "asserts": "asserted by",
    "equivalent_to": "equivalent to",
    "contradicts": "contradicted by",
    "converted_from": "converted to",
    "diverges_from": "diverged from by",
}

_MAX_LINKS = 300


class GraphSource(Source):
    """Nodes, edges, grades and evidence from the curated knowledge graph."""

    name = "graph"
    priority = 90

    def __init__(self, opened):
        Source.__init__(self, opened)
        self._kinds = None

    # -- store ---------------------------------------------------------------
    def _con(self):
        t = self.opened.title
        return None if t is None else _db.open_role("knowledge-graph", None, t)

    def probe(self):
        t = self.opened.title
        if t is None:
            return Availability.absent(
                "the image matched no declared title, so no knowledge graph "
                "applies")
        if t.database("knowledge-graph") is None:
            return Availability.absent(
                "title %s declares no knowledge graph; nothing has been "
                "curated for this specimen" % t.id)
        con = self._con()
        if con is None:
            return Availability.absent(
                "the knowledge graph is declared but is not on disk")
        try:
            with contextlib.closing(con):
                nodes = con.execute("select count(*) from node").fetchone()[0]
                edges = con.execute("select count(*) from edge").fetchone()[0]
                ev = con.execute("select count(*) from evidence").fetchone()[0]
                self._kinds = dict(
                    (from_graph_kind(k), n) for k, n in
                    con.execute("select kind, count(*) from node group by kind"))
        except Exception as exc:                            # noqa: BLE001
            return Availability.unknown("knowledge graph unreadable: %s" % exc)
        return Availability.present(nodes=nodes, edges=edges, evidence=ev)

    # -- listing -------------------------------------------------------------
    def kinds(self):
        self.availability()
        return tuple(sorted(self._kinds or {}))

    def count(self, kind):
        self.availability()
        return (self._kinds or {}).get(kind)

    def list(self, kind, limit=None, offset=0):
        con = self._con()
        if con is None:
            return ()
        with contextlib.closing(con):
            rows = con.execute(
                "select id from node where kind=? order by id limit ? offset ?",
                (_g(kind), -1 if limit is None else limit, offset)).fetchall()
        return [r for r in (Ref.parse(x[0]) for x in rows) if r is not None]

    def search(self, text, limit=50):
        con = self._con()
        if con is None or not text:
            return ()
        pat = "%" + text.replace("%", "").replace("_", "") + "%"
        with contextlib.closing(con):
            rows = con.execute(
                "select id from node where id like ? or name like ? "
                "order by length(id) limit ?", (pat, pat, limit)).fetchall()
        return [r for r in (Ref.parse(x[0]) for x in rows) if r is not None]

    # -- cards ---------------------------------------------------------------
    def card(self, ref):
        con = self._con()
        if con is None:
            return None
        gid = ref.graph_id
        with contextlib.closing(con):
            node = con.execute(
                "select kind, name, grade, summary, attrs from node where id=?",
                (gid,)).fetchone()
            if node is None:
                return None
            out_edges = con.execute(
                "select kind, dst, grade, note from edge where src=? "
                "order by kind, dst", (gid,)).fetchall()
            in_edges = con.execute(
                "select kind, src, grade, note from edge where dst=? "
                "order by kind, src", (gid,)).fetchall()
            evidence = con.execute(
                "select source, locator, note, recovered from evidence "
                "where owner=? order by source", (gid,)).fetchall()

        c = self.new_card(ref, node[1] or ref.key, node[0], node[2])
        if node[3]:
            c.row("summary", node[3], self.name, node[2])
        c.row("grade", _grade_text(node[2]), self.name, node[2])
        for k, v in _attrs(node[4]):
            c.row(k, v, self.name, node[2])

        self._add_edges(c, out_edges, reverse=False)
        self._add_edges(c, in_edges, reverse=True)

        for src, locator, note, recovered in evidence:
            bits = [b for b in (locator, note) if b]
            c.row("evidence: %s" % src, " -- ".join(bits) or "(no locator)",
                  "graph/evidence", node[2])
        if not evidence:
            c.note("The graph records no evidence rows for this node. Its "
                   "grade still applies, but the supporting locators were "
                   "never captured.")
        return c

    def _add_edges(self, card, rows, reverse):
        groups = {}
        for kind, other, grade, note in rows:
            label = _INVERSE.get(kind, kind) if reverse \
                else kind.replace("_", " ")
            groups.setdefault(label, []).append((other, grade, note))
        for label in sorted(groups):
            items = groups[label]
            refs = [r for r in (Ref.parse(o) for o, _g_, _n in items)
                    if r is not None]
            note = ""
            notes = [n for _o, _g_, n in items if n]
            if notes:
                note = notes[0] if len(set(notes)) == 1 \
                    else "%d of %d carry a note" % (len(notes), len(items))
            card.link(label, refs[:_MAX_LINKS], "graph/edge", note,
                      truncated=max(0, len(refs) - _MAX_LINKS))


def _g(kind):
    from .model import to_graph_kind
    return to_graph_kind(kind)


def _grade_text(grade):
    return {
        "OBS": "OBS -- observed directly in an image or a dump",
        "SUP": "SUP -- strongly supported by several independent witnesses",
        "INF": "INF -- inferred; consistent with evidence, not witnessed",
        "SPEC": "SPEC -- speculative; plausible and untested",
        "UNK": "UNK -- unknown",
    }.get(grade, grade or "(ungraded)")


def _attrs(raw):
    """Flatten a node's JSON attrs into displayable pairs. Never raises."""
    if not raw:
        return ()
    try:
        data = json.loads(raw)
    except Exception:                                       # noqa: BLE001
        return (("attrs", raw[:200]),)
    if not isinstance(data, dict):
        return (("attrs", str(data)[:200]),)
    out = []
    for k in sorted(data):
        v = data[k]
        # A null attribute is the graph saying nothing, not saying "None".
        if v is None or v == "" or v == []:
            continue
        if isinstance(v, (list, tuple)):
            v = ", ".join(str(x) for x in v[:12]) + \
                (" (+%d more)" % (len(v) - 12) if len(v) > 12 else "")
        elif isinstance(v, bool):
            v = "yes" if v else "no"
        elif isinstance(v, int) and k.startswith("addr"):
            v = "0x%08X" % v
        out.append((k.replace("_", " "), str(v)))
    return out
