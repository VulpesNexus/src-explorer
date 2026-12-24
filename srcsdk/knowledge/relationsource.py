"""
srcsdk.knowledge.relationsource — the relationship layer, as a Workbench store.

The knowledge audit found that `model.KINDS` declares 35 concepts and only 17
had a provider. The unfed ones were not obscure: `format`, `codec`, `asset`,
`algorithm`, `subsystem`, `platform`, `chunk_type` — the entire asset half of
the SDK's own vocabulary. The Workbench could browse 2,389 functions and could
not answer *"what is `.rcx`?"*.

Nothing new is needed to fix that. `knowledge.relations` already assembles every
one of those concepts, from the codec registry, the format catalog, the
knowledge graph, the shipped layout and the executable's own strings. This
module is the projection, and it is deliberately thin: it computes nothing, it
holds no table, and every row it emits names the producer that stated it.

**One index, built once.** The relation index is expensive enough to build (it
opens the graph) that a source rebuilding it per card would be noticeable, and
cheap enough that building it once per opened image is free. So it is cached on
the instance, which is also what makes `count()` answerable without a query.
"""
import collections

from ..core.capability import Availability
from . import relations as rel
from .model import Ref, Source

#: Kinds this source serves. Everything the relation index actually contains
#: that no other store lists — asked of the index rather than declared, so a
#: producer that starts stating a new kind is listed the day it does.
_NOT_OURS = ("function", "type", "field", "global", "vtable", "source-file",
             "member", "build", "region", "capability", "executable",
             "parameter", "investigation", "observation", "question", "task",
             "session")


class RelationSource(Source):
    """Formats, codecs, assets, algorithms and how they connect."""

    name = "relations"
    #: Below the type stores and above the corpus: this is the SDK describing
    #: its own understanding, which must not outrank the compiler's record of
    #: the game, and must outrank a filename convention.
    priority = 40

    def __init__(self, opened):
        Source.__init__(self, opened)
        self._index = None
        self._kinds = None

    # -- store ---------------------------------------------------------------
    def index(self):
        if self._index is None:
            ctx = rel.RelationContext(
                executable=getattr(self.opened, "executable", None)
                or self.opened,
                title=getattr(self.opened, "title", None))
            self._index = rel.index(ctx)
        return self._index

    def probe(self):
        try:
            idx = self.index()
        except Exception as exc:                            # noqa: BLE001
            return Availability.unknown(
                "the relationship index could not be built: %s" % exc)
        if not len(idx):
            return Availability.absent(
                "no producer stated a relationship for this image")
        return Availability.present(
            relations=len(idx), predicates=len(idx.by_predicate()),
            producers=len(idx.by_origin()))

    # -- listing -------------------------------------------------------------
    def _counts(self):
        if self._kinds is None:
            counts = collections.Counter()
            for ref in self.index().subjects():
                if ref.kind not in _NOT_OURS:
                    counts[ref.kind] += 1
            self._kinds = counts
        return self._kinds

    def kinds(self):
        self.availability()
        return tuple(sorted(self._counts()))

    def count(self, kind):
        self.availability()
        return self._counts().get(kind)

    def list(self, kind, limit=None, offset=0):
        refs = sorted((r for r in self.index().subjects() if r.kind == kind),
                      key=lambda r: r.key.lower())
        end = None if limit is None else offset + limit
        return refs[offset:end]

    def search(self, text, limit=50):
        want = (text or "").lower()
        if not want:
            return ()
        out = []
        for ref in self.index().subjects():
            if want in ref.key.lower():
                out.append(ref)
                if len(out) >= limit:
                    break
        return sorted(out, key=lambda r: (len(r.key), r.key.lower()))

    # -- cards ---------------------------------------------------------------
    def card(self, ref):
        """One concept and everything connected to it, both directions.

        Returns None when nothing is connected, rather than an empty card:
        a source that answers every question with a blank page makes the
        merged card longer without making it more informative.
        """
        links = self.index().about(ref)
        if not links:
            return None
        c = self.new_card(ref, ref.key, ref.kind)
        groups = collections.OrderedDict()
        for link in links:
            groups.setdefault((link.label, link.origin), []).append(link)
        for (label, origin), items in groups.items():
            note = items[0].note if len({i.note for i in items}) == 1 else \
                "%d of %d carry a note" % (
                    len([i for i in items if i.note]), len(items))
            c.link(label, [i.ref for i in items], "relations/%s" % origin,
                   note)
        c.row("connections", str(len(links)), self.name)
        return c
