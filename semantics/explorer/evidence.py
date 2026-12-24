"""
semantics.explorer.evidence — the Explorer's only route to a fact.

**The knowledge graph is authoritative; the Explorer is not.** Every semantic
property the Explorer shows is looked up here, by graph entity id, and comes
back with the citations behind it. Nothing in the presentation layer is allowed
to hold a fact of its own — if a field cannot be resolved to a graph entity,
the Explorer shows it as unresolved rather than inventing a value.

The store is read, not rebuilt: `Software/graph/b2_graph.sqlite` is a generated
artifact and reading it costs milliseconds. When it is absent the view degrades
to empty rather than failing, and `available` says so — the same rule the
corpus validator follows. An Explorer with no graph is an Explorer that shows
structure and admits it cannot explain it, which is the honest failure.

Stdlib-only.
"""
import collections
import os
import sqlite3

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..", ".."))
STORE = os.path.join(ROOT, "Software", "graph", "b2_graph.sqlite")

Citation = collections.namedtuple("Citation", "source locator note recovered")
Record = collections.namedtuple(
    "Record", "id kind name grade summary citations attrs")
Link = collections.namedtuple("Link", "kind entity name grade note")


class GraphView(object):
    """A read-only view of the knowledge graph, cached per process."""

    def __init__(self, path=None):
        self.path = path or STORE
        self._db = None
        self._nodes = {}
        self._unknowns = {}
        self._sources = {}
        self._loaded = False

    # ---- lifecycle ---------------------------------------------------------
    @property
    def available(self):
        return os.path.exists(self.path)

    def _load(self):
        if self._loaded:
            return
        self._loaded = True
        if not self.available:
            return
        self._db = sqlite3.connect(self.path)
        self._db.row_factory = sqlite3.Row
        for row in self._db.execute("SELECT * FROM source"):
            self._sources[row["key"]] = dict(row)
        for row in self._db.execute("SELECT * FROM unknown"):
            self._unknowns[row["id"]] = dict(row)

    def close(self):
        if self._db is not None:
            self._db.close()
            self._db = None

    # ---- lookup ------------------------------------------------------------
    def node(self, entity_id):
        """One entity with its citations, or None."""
        self._load()
        if self._db is None:
            return None
        if entity_id in self._nodes:
            return self._nodes[entity_id]
        row = self._db.execute("SELECT * FROM node WHERE id=?",
                               (entity_id,)).fetchone()
        if row is None:
            self._nodes[entity_id] = None
            return None
        cites = [Citation(r["source"], r["locator"], r["note"], r["recovered"])
                 for r in self._db.execute(
                     "SELECT * FROM evidence WHERE owner_kind='node' AND "
                     "owner=? ORDER BY source, locator", (entity_id,))]
        import json
        try:
            attrs = json.loads(row["attrs"] or "{}")
        except ValueError:
            attrs = {}
        rec = Record(row["id"], row["kind"], row["name"], row["grade"],
                     row["summary"], tuple(cites), attrs)
        self._nodes[entity_id] = rec
        return rec

    def claim(self, claim_id):
        return self.node("claim:" + claim_id)

    def codec(self, name):
        return self.node("codec:" + name)

    def fmt(self, ext):
        return self.node("format:" + ext)

    def unknown(self, unknown_id):
        self._load()
        return self._unknowns.get(unknown_id)

    def source(self, key):
        self._load()
        return self._sources.get(key)

    def source_label(self, key):
        src = self.source(key)
        return src["label"] if src else key

    def source_kind(self, key):
        src = self.source(key)
        return src["kind"] if src else "?"

    # ---- navigation --------------------------------------------------------
    def out(self, entity_id, kind=None):
        self._load()
        if self._db is None:
            return []
        sql = "SELECT * FROM edge WHERE src=?"
        args = [entity_id]
        if kind:
            sql += " AND kind=?"
            args.append(kind)
        return [self._link(r, r["dst"]) for r in self._db.execute(sql, args)]

    def into(self, entity_id, kind=None):
        self._load()
        if self._db is None:
            return []
        sql = "SELECT * FROM edge WHERE dst=?"
        args = [entity_id]
        if kind:
            sql += " AND kind=?"
            args.append(kind)
        return [self._link(r, r["src"]) for r in self._db.execute(sql, args)]

    def _link(self, row, other):
        node = self.node(other)
        return Link(row["kind"], other, node.name if node else other,
                    row["grade"], row["note"])

    def rests_on(self, claim_id):
        """What breaks if this claim is wrong."""
        return [l for l in self.into("claim:" + claim_id, "references")]

    def tested_by(self, entity_id):
        return self.into(entity_id, "tests") + self.into(entity_id, "validates")

    # ---- evidence classes the milestone asks each fact to expose -----------
    KIND_ORDER = ("executable", "debug_info", "runtime", "corpus", "sdk",
                  "validation", "doc", "external")

    def evidence_classes(self, citations):
        """Group citations into the classes the inspector must show.

        Returns an ordered dict of class → [(label, locator)], so a caller can
        answer "is there executable evidence for this?" without parsing text.
        """
        out = collections.OrderedDict((k, []) for k in self.KIND_ORDER)
        for c in citations:
            kind = self.source_kind(c.source)
            out.setdefault(kind, []).append(
                (self.source_label(c.source), c.locator))
        return collections.OrderedDict(
            (k, v) for k, v in out.items() if v)

    def has_executable_evidence(self, citations):
        return any(self.source_kind(c.source) in ("executable", "debug_info",
                                                  "runtime")
                   for c in citations)

    def cross_platform(self, citations):
        """Which platforms independently corroborate this."""
        seen = []
        for c in citations:
            src = self.source(c.source)
            if not src or not src["build"]:
                continue
            plat = src["build"].split("-")[0]
            if plat not in seen:
                seen.append(plat)
        return seen


_VIEW = None


def view():
    """The process-wide graph view. Opened once, reused."""
    global _VIEW
    if _VIEW is None:
        _VIEW = GraphView()
    return _VIEW


def resolve(entity_id):
    return view().node(entity_id)


def describe_claim(claim_id):
    """A claim rendered for display: statement, grade, evidence, exposure."""
    v = view()
    rec = v.claim(claim_id)
    if rec is None:
        return None
    return {
        "id": claim_id,
        "entity": "claim:" + claim_id,
        "grade": rec.grade,
        "statement": rec.summary,
        "builds": rec.attrs.get("builds", []),
        "evidence": v.evidence_classes(rec.citations),
        "executable_backed": v.has_executable_evidence(rec.citations),
        "platforms": v.cross_platform(rec.citations),
        "rests_on_it": [l.name for l in v.rests_on(claim_id)],
        "tested": bool(v.tested_by("claim:" + claim_id)),
    }


def describe_unknown(unknown_id):
    v = view()
    u = v.unknown(unknown_id)
    if u is None:
        return None
    return {
        "id": unknown_id,
        "entity": "unknown:" + unknown_id,
        "title": u["title"],
        "gap": u["gap"],
        "status": u["status"],
        "value": u["value"],
        "difficulty": u["difficulty"],
        "dependents": u["dependents"],
        "confidence_gain": u["confidence_gain"],
        "why": u["why"],
        "detail": u["detail"],
        "blocked_by": [x for x in (u["blocked_by"] or "").split(",") if x],
        "unlocks": [x for x in (u["unlocks"] or "").split(",") if x],
        "docs": [x for x in (u["docs"] or "").split(",") if x],
    }
