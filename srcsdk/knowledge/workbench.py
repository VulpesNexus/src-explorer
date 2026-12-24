"""
srcsdk.knowledge.workbench — every store, one namespace, one walk.

The Workbench opens an executable and asks every source what it can contribute.
It owns three operations and nothing else:

    index()      what kinds exist here, and how many of each
    search(q)    a Ref for anything whose name matches
    card(ref)    every source's answer for one Ref, merged

Merging is the whole point. `type:CPlayerCar` is one page carrying DWARF's 34
declared members, `.debug`'s ancestry (`CPlayerCar -> CAICar -> CRaceCar`), the
structurally recovered vtable, the graph's grade and evidence, and the retail
address the correlation carried across — assembled from five stores that know
nothing about each other and joined only by the Ref.

**No source is privileged and none is authoritative.** Cards merge in priority
order so the strongest store's row lands on top, but a weaker store's disagreeing
row is kept rather than dropped, each naming its own origin. Where the stores
conflict, the conflict is what you see.

**Absence is reported, never rendered as emptiness.** `unavailable()` lists every
source that could not open, with the measurement behind it, so "Burnout 1 has no
type database" reaches the screen as a sentence instead of as a blank list.

Stdlib-only. Nothing here computes a fact; every fact is read from a store the
SDK already built.
"""
import collections

from ..core import diagnostics
from ..core import progress
from .model import KINDS, Card, Ref
from .buildsource import CrossBuildSource
from .dwarfsource import DwarfSource
from .graphsource import GraphSource
from .imagesource import ImageSource
from .corpussource import CorpusSource
from .linkmapsource import LinkMapSource
from .mdebugsource import MdebugSource
from .paramsource import ParameterSource, SubsystemSource
from .relationsource import RelationSource
from .research import ResearchSource
from .supersetsource import SupersetSource

#: How large a population may be before the index stops enumerating it to
#: reconcile two sources' counts. 214,540 fields must not be listed to
#: produce a number; 42 builds must.
_UNION_LIMIT = 5000

#: Order is presentation only; `Source.priority` decides who owns a row.
SOURCES = (ImageSource, GraphSource, DwarfSource, MdebugSource,
           LinkMapSource, ParameterSource, SubsystemSource, CrossBuildSource,
           SupersetSource, RelationSource, CorpusSource, ResearchSource)

#: How the index is grouped for a reader. Kinds absent from every source are
#: not shown; kinds present but empty are, with their zero.
SECTIONS = (
    ("The image", ("executable", "build", "region", "capability")),
    ("Code", ("function", "vtable", "source-file")),
    ("Data", ("type", "field", "global", "parameter", "subsystem")),
    ("Engine knowledge", ("algorithm", "format", "codec", "asset",
                          "chunk_type", "stream_record", "plugin_id",
                          "value_table", "memory_region", "platform")),
    ("Evidence", ("claim", "fact", "doc", "test", "validation", "assertion",
                  "unknown", "sdk_module")),
    # Authored, not derived — and its own section so that is visible at a
    # glance rather than inferred from a row's origin.
    ("Research", ("investigation", "observation", "question", "task",
                  "session")),
)


class Workbench(object):
    """The recovered SDK, browsable, for one open executable."""

    def __init__(self, opened, sources=None):
        #: `core.session.OpenExecutable`
        self.opened = opened
        classes = SOURCES if sources is None else sources
        self.sources = [c(opened) for c in classes]
        self._index = None

    # -- sources -------------------------------------------------------------
    @property
    def active(self):
        """Sources that opened, strongest first."""
        return sorted((s for s in self.sources if s.usable),
                      key=lambda s: -s.priority)

    def unavailable(self):
        """[(source name, Availability)] for every source that did not open.

        This is a first-class result, not an error list. A workbench over
        Burnout 1 is *mostly* this, and each entry is a measured statement
        about the specimen rather than about the software.
        """
        return [(s.name, s.availability()) for s in self.sources
                if not s.usable]

    def source(self, name):
        for s in self.sources:
            if s.name == name:
                return s
        return None

    # -- index ---------------------------------------------------------------
    def index(self, report=None):
        """{kind: total count} over every active source.

        617 ms on Burnout Revenge and 378 ms on the August 5 prototype, and the
        cost is **not** evenly spread: one source builds a 30,000-name index
        while the rest answer from a header. So the reporting is per source,
        because "indexing" for half a second says less than "mdebug: counting
        declared types".
        """
        if self._index is not None:
            return self._index
        report = progress.of(report)
        out = collections.OrderedDict()
        counts = {}
        srcs = list(self.active)
        serving = collections.defaultdict(list)
        for i, s in enumerate(srcs):
            report("%s: counting what it holds" % s.name, i, len(srcs))
            for kind in s.kinds():
                serving[kind].append(s)
                n = s.count(kind)
                if n is None:
                    continue
                counts[kind] = max(counts.get(kind, 0), n)
        # **A count must match what expanding the row produces.** `list()` unions
        # every source's refs while this took the maximum, so a kind two sources
        # serve with different keys showed "42" and expanded to 68 — the tree
        # contradicting itself, which is exactly the kind of quietly wrong number
        # this workbench exists to avoid. Where more than one source serves a kind
        # and the population is small enough to enumerate, count the union.
        for kind, owners in serving.items():
            if len(owners) < 2 or counts.get(kind, 0) > _UNION_LIMIT:
                continue
            keys = set()
            for s in owners:
                keys.update(r.key for r in s.list(kind, _UNION_LIMIT, 0))
            if keys:
                counts[kind] = len(keys)
        for kind in KINDS:
            if kind in counts:
                out[kind] = counts[kind]
        report("indexed %d entries across %d concepts"
               % (sum(out.values()), len(out)), len(srcs), len(srcs))
        self._index = out
        return out

    def sections(self):
        """[(section label, [(kind, count)])] — the index, grouped."""
        idx = self.index()
        out = []
        placed = set()
        for label, kinds in SECTIONS:
            rows = [(k, idx[k]) for k in kinds if k in idx]
            placed.update(k for k, _n in rows)
            if rows:
                out.append((label, rows))
        rest = [(k, n) for k, n in idx.items() if k not in placed]
        if rest:
            out.append(("Other", rest))
        return out

    def providers_of(self, kind):
        return [s.name for s in self.active if kind in s.kinds()]

    # -- listing -------------------------------------------------------------
    def list(self, kind, limit=None, offset=0):
        """Refs of one kind, de-duplicated across sources, in stable order."""
        seen = collections.OrderedDict()
        for s in self.active:
            if kind not in s.kinds():
                continue
            try:
                for r in s.list(kind, limit, offset):
                    seen.setdefault(r.id, r)
            except Exception:                               # noqa: BLE001
                continue
            if limit is not None and len(seen) >= limit:
                break
        out = list(seen.values())
        return out[:limit] if limit is not None else out

    # -- search --------------------------------------------------------------
    def search(self, text, limit=60):
        """Refs whose name matches, best-first.

        An exact hit outranks a prefix, which outranks a substring; ties break
        on brevity. That ordering is the difference between typing `CGame` and
        getting `CGame` versus getting `CGameModeAttractSequence`.
        """
        text = (text or "").strip()
        if not text:
            return []
        direct = Ref.parse(text)
        found = collections.OrderedDict()
        if direct is not None and self.card(direct) is not None:
            found[direct.id] = direct
        for s in self.active:
            try:
                for r in s.search(text, limit):
                    found.setdefault(r.id, r)
            except Exception:                               # noqa: BLE001
                continue
        low = text.lower()

        def rank(ref):
            k = ref.key.lower()
            tail = k.rsplit("::", 1)[-1]
            if k == low or tail == low:
                return (0, len(k))
            if k.startswith(low) or tail.startswith(low):
                return (1, len(k))
            return (2, len(k))

        return sorted(found.values(), key=rank)[:limit]

    # -- cards ---------------------------------------------------------------
    def card(self, ref):
        """Every source's answer for one Ref, merged. None when nobody knows."""
        if isinstance(ref, str):
            ref = Ref.parse(ref)
        if ref is None:
            return None
        merged = None
        for s in self.active:
            try:
                part = s.card(ref)
            except Exception as exc:                        # noqa: BLE001
                # A store that fails must not take the page down with it. The
                # failure becomes a visible note, which is more useful than a
                # traceback and far more useful than silence.
                from ..core import devlog
                devlog.exception(exc, "reading %s from the %s store"
                                 % (ref.id, s.name))
                part = Card(ref)
                part.contributors.append(s.name)
                part.note("The %s store failed while reading this entry, so "
                          "whatever it knows is missing from this page (%s). "
                          "%s" % (s.name, exc, diagnostics.SEE_LOG))
            if part is None:
                continue
            merged = part if merged is None else merged.merge(part)
        if merged is not None:
            self._annotate(merged)
        return merged

    def _annotate(self, card):
        """Add what the workbench itself knows: which stores stayed silent."""
        silent = [s.name for s in self.active
                  if s.name not in card.contributors
                  and card.ref.kind in s.kinds()]
        if silent:
            card.note("No entry for this in: %s. Those stores cover this kind "
                      "of thing but do not contain this one."
                      % ", ".join(sorted(silent)))

    # -- convenience ---------------------------------------------------------
    def home(self):
        """The card to open on: the executable itself."""
        return self.card(Ref("executable", "image"))

    def __repr__(self):
        return "<Workbench %s, %d/%d sources, %d kinds>" % (
            self.opened.headline(), len(self.active), len(self.sources),
            len(self.index()))


class History(object):
    """Back/forward over visited Refs. The browser half of a browser.

    Kept in the SDK rather than in the GUI so the command line behaves the same
    way and so it can be tested without a display.
    """

    def __init__(self, limit=200):
        self._back = []
        self._forward = []
        self.current = None
        self.limit = limit

    def visit(self, ref):
        if ref is None or ref == self.current:
            return self.current
        if self.current is not None:
            self._back.append(self.current)
            del self._back[:-self.limit]
        self._forward = []
        self.current = ref
        return ref

    @property
    def can_back(self):
        return bool(self._back)

    @property
    def can_forward(self):
        return bool(self._forward)

    def back(self):
        if not self._back:
            return self.current
        self._forward.append(self.current)
        self.current = self._back.pop()
        return self.current

    def forward(self):
        if not self._forward:
            return self.current
        self._back.append(self.current)
        self.current = self._forward.pop()
        return self.current

    def trail(self):
        return list(self._back) + ([self.current] if self.current else [])
