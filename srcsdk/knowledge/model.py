"""
srcsdk.knowledge.model — what a browsable fact is.

The SDK already knows an enormous amount and almost none of it was reachable
from the Explorer, because every store had its own shape: DWARF is a schema, the
knowledge graph is nodes and edges, the global map is a correlation table, the
providers are live probes over an image. This module is the one vocabulary all
of them are projected into so that a person can *walk* between them.

Three ideas, and nothing else:

    Ref     an address in knowledge space — `type:CPlayerCar`. Identity, not a
            location: the same Ref means the same thing in every store, which is
            what makes cross-linking possible at all.

    Card    everything known about one Ref. Assembled from *several* sources and
            merged, so a class shows its DWARF members, its recovered vtable and
            its graph evidence on one page without any store knowing about the
            others.

    Source  one backing store, projected. A source never computes a fact; it
            reads one that the SDK already established, and says where it read
            it. That is the whole contract.

**Provenance is structural here, not decorative.** A `Row` cannot exist without
an `origin`, so a fact that reaches the screen can always answer "who says so?".
Where a store grades its own knowledge — the graph does — the grade rides along
and is shown. Where a store does not, the row says which store it was and stops;
inventing a confidence would be worse than having none.

Stdlib-only.
"""
import collections

#: The concept vocabulary. Closed on purpose — the same reasoning as
#: `core.capability.CAPABILITIES`: a closed set can be enumerated, counted, and
#: told what it does not contain.
#:
#: The first block is *shared*: several stores serve these kinds and their keys
#: are normalized so a Ref resolves across all of them. The second block is
#: contributed by the knowledge graph alone and is served verbatim, because
#: flattening it into a generic "concept" would throw away the distinction the
#: graph exists to record.
CORE_KINDS = (
    "executable",       # the open image itself
    "build",            # a declared build of a title
    "region",           # a load window / address range
    "capability",       # one probed capability and its verdict
    "function",         # key: name
    "type",             # key: class or struct name
    "field",            # key: Owner::member
    "global",           # key: name
    "vtable",           # key: Class::vtable
    "subsystem",        # key: declared resolver id, or a source directory
    "parameter",        # key: source/name  (Value Database)
    "source-file",      # key: normalized path
)

GRAPH_KINDS = (
    "algorithm", "format", "asset", "doc", "claim", "fact", "unknown",
    "codec", "test", "validation", "sdk_module", "chunk_type", "plugin_id",
    "assertion", "platform", "memory_region", "stream_record", "value_table",
)

#: **Authored** knowledge, contributed by `research.py` alone.
#:
#: Every other kind in this module is *derived*: a source reads a fact the SDK
#: already established and says where it read it. These five are the opposite --
#: a person wrote them down. That is not a lesser kind of knowledge, but it is a
#: **different** one, and the distinction has to survive to the screen: an
#: authored hypothesis must never be mistaken for a measurement, and
#: `ResearchSource.priority` is the lowest in the workbench for exactly that
#: reason.
RESEARCH_KINDS = (
    "investigation",    # key: slug — a question being worked on
    "observation",      # key: id   -- one reusable piece of evidence
    "question",         # key: id   -- something not yet known
    "task",             # key: id   -- work with dependencies
    "session",          # key: name — a saved workspace
)

KINDS = CORE_KINDS + GRAPH_KINDS + RESEARCH_KINDS

#: Graph node kinds whose name differs from ours. The graph is canonical for its
#: own contents; this is a projection, not a correction.
_GRAPH_ALIAS = {"member": "field", "source_file": "source-file"}
_GRAPH_UNALIAS = dict((v, k) for k, v in _GRAPH_ALIAS.items())


def from_graph_kind(kind):
    return _GRAPH_ALIAS.get(kind, kind)


def to_graph_kind(kind):
    return _GRAPH_UNALIAS.get(kind, kind)


class Ref(object):
    """`kind:key` — the identity of one browsable thing.

    Deliberately the same string form the knowledge graph already uses for its
    node ids, so a graph edge is a Ref without translation.
    """

    __slots__ = ("kind", "key")

    def __init__(self, kind, key):
        if kind not in KINDS:
            raise ValueError("unknown entity kind %r (known: %s)"
                             % (kind, ", ".join(KINDS)))
        self.kind = kind
        self.key = str(key)

    @classmethod
    def parse(cls, text):
        """`type:CPlayerCar` → Ref. None when it is not a ref at all.

        Splits on the *first* colon only: a key may contain colons
        (`field:CGame::mpCurrentGameMode`) and routinely does.
        """
        if not text or ":" not in text:
            return None
        kind, key = text.split(":", 1)
        kind = from_graph_kind(kind)
        if kind not in KINDS or not key:
            return None
        return cls(kind, key)

    @property
    def id(self):
        return "%s:%s" % (self.kind, self.key)

    @property
    def graph_id(self):
        """The same identity as the knowledge graph spells it."""
        return "%s:%s" % (to_graph_kind(self.kind), self.key)

    def __eq__(self, other):
        return isinstance(other, Ref) and other.id == self.id

    def __ne__(self, other):
        return not self.__eq__(other)

    def __hash__(self):
        return hash(self.id)

    def __str__(self):
        return self.id

    def __repr__(self):
        return "Ref(%s)" % self.id


class Row(object):
    """One displayed fact, and where it came from.

    `origin` is mandatory. A fact with no stated origin has no business on
    screen — the Explorer's whole claim is that everything it shows can be
    traced back, and an optional field would erode that one call site at a time.
    """

    __slots__ = ("label", "value", "origin", "grade", "tier", "ref")

    def __init__(self, label, value, origin, grade=None, tier=None, ref=None):
        if not origin:
            raise ValueError("row %r has no origin; every displayed fact must "
                             "name the store it came from" % (label,))
        self.label = label
        self.value = "" if value is None else value
        self.origin = origin
        self.grade = grade
        self.tier = tier
        #: When the *value* is itself navigable. Rows and links overlap on
        #: purpose: "declared type: CVector" is both a fact and a door.
        self.ref = ref

    def __repr__(self):
        return "Row(%s=%r <- %s)" % (self.label, self.value, self.origin)


class LinkGroup(object):
    """A named set of onward destinations, e.g. "members (34)"."""

    __slots__ = ("label", "refs", "origin", "note", "truncated")

    def __init__(self, label, refs, origin, note="", truncated=0):
        self.label = label
        self.refs = list(refs)
        self.origin = origin
        self.note = note
        #: How many were withheld. A truncated list must say so; silently
        #: showing the first 200 of 6,604 would be a lie about the corpus.
        self.truncated = truncated

    def __len__(self):
        return len(self.refs)

    def __repr__(self):
        return "LinkGroup(%s, %d refs)" % (self.label, len(self.refs))


class Card(object):
    """Everything known about one Ref, assembled from every source that knows.

    Merging is append-only and order-preserving: the first source to state a
    fact owns the row, and later sources add rather than overwrite. That keeps
    the highest-priority store's answer on top without ever discarding a second
    opinion — if two stores disagree, both rows appear, each naming its origin,
    and the disagreement is visible instead of resolved silently.
    """

    def __init__(self, ref, title="", subtitle="", grade=None):
        self.ref = ref
        self.title = title or ref.key
        self.subtitle = subtitle
        self.grade = grade
        self.rows = []
        self.links = []
        #: `(label, header, [line], origin)` — many similar items whose columns
        #: carry the meaning. A build list or a format catalog is a table and not
        #: a pile of rows; flattening one into `rows` loses the alignment that
        #: makes it readable, and turning each entry into a link would produce a
        #: hundred links to pages that do not exist.
        self.tables = []
        #: Limits, absences and open questions. Never hidden, never merged away.
        self.notes = []
        #: Which sources contributed. Shown, so an empty-looking card can be
        #: told apart from a card no store was able to open.
        self.contributors = []

    # -- assembly ----------------------------------------------------------
    def row(self, label, value, origin, grade=None, tier=None, ref=None):
        self.rows.append(Row(label, value, origin, grade, tier, ref))
        return self

    def link(self, label, refs, origin, note="", truncated=0):
        refs = [r for r in refs if r is not None]
        if refs or note:
            self.links.append(LinkGroup(label, refs, origin, note, truncated))
        return self

    def note(self, text):
        if text and text not in self.notes:
            self.notes.append(text)
        return self

    def merge(self, other):
        """Fold another source's card for the same Ref into this one."""
        if other is None:
            return self
        if other.ref != self.ref:
            raise ValueError("cannot merge %s into %s" % (other.ref, self.ref))
        if not self.subtitle:
            self.subtitle = other.subtitle
        # **A page is headed by its best name, not by the key it was reached
        # through.** A build arrived at as `gc-retail-pal` was titled
        # `gc-retail-pal`, because the first source to build the card had no better
        # name than the ref key — while a later source knew it as
        # `Burnout 2 (Retail) (PAL) (GameCube)`. The key is how you got here; the
        # title is what this is.
        if self.title == self.ref.key and other.title != other.ref.key:
            self.title = other.title
        if self.grade is None:
            self.grade = other.grade
        # Two stores stating the *same* fact is corroboration, and corroboration
        # is stronger evidence than one store's word — so it is shown as one row
        # naming both origins rather than as the same sentence twice. Two stores
        # stating *different* values still produce two rows, because that is a
        # disagreement and hiding it would be the one thing this card must never
        # do. `mdebug` and `image` independently recovering the same address is
        # the case that made this worth doing: it read as redundancy on screen
        # when it is the best news on the page.
        by_value = {}
        for r in self.rows:
            by_value.setdefault((r.label, r.value), r)
        for r in other.rows:
            key = (r.label, r.value)
            have = by_value.get(key)
            if have is None:
                self.rows.append(r)
                by_value[key] = r
            elif r.origin not in have.origin.split(" + "):
                have.origin = "%s + %s" % (have.origin, r.origin)
                # The stronger tier and grade win: corroboration cannot weaken a
                # fact, and a row that gained a witness should not lose its band.
                if have.tier is None or (r.tier is not None
                                         and r.tier < have.tier):
                    have.tier = r.tier
                if have.ref is None and r.ref is not None:
                    have.ref = r.ref
        self.links.extend(other.links)
        self.tables.extend(other.tables)
        for n in other.notes:
            self.note(n)
        for c in other.contributors:
            if c not in self.contributors:
                self.contributors.append(c)
        return self

    # -- presentation ------------------------------------------------------
    @property
    def empty(self):
        return not self.rows and not self.links and not self.tables

    def all_refs(self):
        out = []
        for g in self.links:
            out.extend(g.refs)
        for r in self.rows:
            if r.ref is not None:
                out.append(r.ref)
        return out

    def as_dict(self):
        return collections.OrderedDict([
            ("ref", self.ref.id),
            ("title", self.title),
            ("subtitle", self.subtitle),
            ("grade", self.grade),
            ("contributors", list(self.contributors)),
            ("rows", [collections.OrderedDict([
                ("label", r.label), ("value", r.value), ("origin", r.origin),
                ("grade", r.grade), ("ref", r.ref.id if r.ref else None),
            ]) for r in self.rows]),
            ("links", [collections.OrderedDict([
                ("label", g.label), ("origin", g.origin), ("note", g.note),
                ("truncated", g.truncated),
                ("refs", [r.id for r in g.refs]),
            ]) for g in self.links]),
            ("notes", list(self.notes)),
        ])

    def __repr__(self):
        return "Card(%s, %d rows, %d link groups)" % (
            self.ref.id, len(self.rows), sum(len(g) for g in self.links))


class Source(object):
    """One backing store, projected into Refs and Cards.

    A source is opened against an `OpenExecutable` and must answer `probe()`
    with a `core.capability.Availability` — the same contract providers use, and
    for the same reason: "Burnout 1 has no type database" is a measurement, and
    the workbench must be able to say it in those words rather than showing an
    empty list.

    Everything else is optional. A source that only serves one kind implements
    `kinds()` and `card()` and is done.
    """

    #: Shown as the row origin. Keep it short; it appears on every fact.
    name = "?"
    #: Higher contributes first, and so owns the headline rows.
    priority = 0

    def __init__(self, opened):
        #: `core.session.OpenExecutable`
        self.opened = opened
        self._probe = None

    # -- contract ----------------------------------------------------------
    def probe(self):
        raise NotImplementedError

    def kinds(self):
        """Kinds this source can list. Cards may still be served for others."""
        return ()

    def count(self, kind):
        """How many of `kind` exist here, or None when unknown/uncounted."""
        return None

    def list(self, kind, limit=None, offset=0):
        return ()

    def search(self, text, limit=50):
        return ()

    def card(self, ref):
        """A partial card, or None when this source knows nothing about `ref`."""
        return None

    # -- shared --------------------------------------------------------------
    def availability(self):
        if self._probe is None:
            from ..core.capability import Availability
            try:
                self._probe = self.probe()
            except Exception as exc:                        # noqa: BLE001
                from ..core import devlog
                devlog.exception(exc, "probing the %s store" % self.name)
                self._probe = Availability.unknown(
                    "the %s store could not be checked on this image (%s)"
                    % (self.name, exc))
        return self._probe

    @property
    def usable(self):
        return bool(self.availability())

    def new_card(self, ref, title="", subtitle="", grade=None):
        c = Card(ref, title, subtitle, grade)
        c.contributors.append(self.name)
        return c

    def __repr__(self):
        return "<%s %s>" % (type(self).__name__, self.availability().state)
