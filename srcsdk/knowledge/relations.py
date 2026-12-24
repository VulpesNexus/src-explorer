"""
srcsdk.knowledge.relations — the one place a relationship between two things
is expressed.

Every audit of this project has found the same shape: the SDK already knows how
two things are connected, and the connection lives in a docstring, a claim
string, a graph edge or one subsystem's private code. `.rcx` decodes
`munTex0Index` and prints it; `texdict` decodes the dictionary that index points
into; nothing joins them. `codecs/bsm.py` states — with a fixture test — that
its payload is baked at offset 3292 of every `.rcx`; `codecs/rcx.py` has never
heard of it. `export/assets.py` builds a full model/material/texture ownership
graph and only its own test consumes it.

The defect is not any one of those. It is that there was no vocabulary in which
a relationship could be *stated*, so every relationship had to be re-discovered
by whoever needed it, in whatever shape that consumer happened to want.

The model
---------
A `Relation` is a triple with provenance:

    Relation(subject, predicate, object, origin, grade, note)

`subject` and `object` are `model.Ref` — deliberately the same identity the
knowledge graph, the workbench and the research store already use, so a relation
is a graph edge without translation and a card link without conversion.

A `Producer` answers exactly one question: **what relationships do I know?** It
is the `Source` contract narrowed to edges, and it carries the same rule --

    A producer never invents a relationship. It reads one the SDK already
    established and says where it read it.

which is why most of the producers in `relations_*` modules are *promotions*:
the codec registry already declares which format it decodes, the graph already
holds 26,040 edges, a parsed `.dff` already names the texture each material
uses. Those were knowledge nobody could reach. Promoting them is not inference
and must not be graded as if it were.

Direction
---------
Relations are directed and every predicate has a reading in reverse, because a
consumer almost always arrives from the wrong end: a user opening a texture
wants "which models use me?", which nobody stores. `about()` returns both
directions, tagged, so a view never has to know which way round a producer
happened to record it.

Layering
--------
This is Layer 3 (knowledge). It reads Layer 2 (codecs) and Layer 1 (containers)
and is read by Layer 4 (the Explorer). Nothing below imports it, so a codec
never has to know it is participating in a relationship — which is what keeps
"adding a parser requires no Explorer work" true for relationships too.

Stdlib-only.
"""
import collections

from ..core import provenance
from .model import Ref

# --------------------------------------------------------------- predicates --
#: Every relationship the SDK may state, and how it reads in reverse.
#:
#: Closed, for the same reason `model.KINDS` and `capability.CAPABILITIES` are
#: closed: a vocabulary that can be enumerated can also be told what it does not
#: contain, and an audit can ask "which predicates has nothing ever produced?".
#:
#: The first block is the knowledge graph's own edge vocabulary, kept verbatim
#: so its 26,040 edges project with no translation at all. The second block is
#: what the graph had no way to say because it predates the codecs.
PREDICATES = collections.OrderedDict([
    # -- the graph's vocabulary ------------------------------------------
    ("documents", "documented by"),
    ("member_of", "has member"),
    ("part_of", "has part"),
    ("defined_in", "defines"),
    ("references", "referenced by"),
    ("owns", "owned by"),
    ("tests", "tested by"),
    ("evidence_for", "supported by"),
    ("implements", "implemented by"),
    ("validates", "validated by"),
    ("unlocks", "unlocked by"),
    ("decodes", "decoded by"),
    ("encodes", "encoded by"),
    ("describes", "described by"),
    ("blocks", "blocked by"),
    ("constructs", "constructed by"),
    ("deserializes", "deserialized by"),
    ("asserts", "asserted by"),
    ("equivalent_to", "equivalent to"),
    ("contradicts", "contradicted by"),
    ("converted_from", "converted to"),
    ("diverges_from", "diverged from by"),

    # -- what the asset half needs and the graph could not say ------------
    ("loads", "loaded by"),             # function/executable → format/asset
    ("stored_in", "holds"),             # format → directory
    ("named_by", "names"),              # format → a printf template
    ("contains", "contained in"),       # container → entry
    ("textured_by", "textures"),        # mesh/material → texture
    ("embeds", "embedded in"),          # .rcx → its baked .bsm
    ("sounded_by", "sounds"),           # sound model layer → wave
    ("variant_of", "has variant"),      # .rcf ↔ .rcx, .psw ↔ .p2w
])

#: Predicates whose *object* is the more specific end. Used only for display
#: ordering, never for meaning.
_SPECIFIC_LAST = ("part_of", "member_of", "defined_in", "stored_in")


def inverse(predicate):
    """How `predicate` reads from the object's side."""
    return PREDICATES.get(predicate, predicate.replace("_", " "))


class Relation(object):
    """One stated connection between two Refs, with who says so.

    `origin` is mandatory for the same reason `model.Row.origin` is: a
    relationship that reaches the screen must be able to answer *"who says
    so?"*. A relation with no origin is not a weaker relation, it is an
    unattributable one, and this class refuses to build it.
    """

    __slots__ = ("subject", "predicate", "object", "origin", "grade", "note",
                 "locator")

    def __init__(self, subject, predicate, object, origin, grade=provenance.UNK,
                 note="", locator=""):
        if predicate not in PREDICATES:
            raise ValueError("unknown predicate %r (known: %s)"
                             % (predicate, ", ".join(PREDICATES)))
        if not isinstance(subject, Ref) or not isinstance(object, Ref):
            raise TypeError("a relation connects two Refs, got %r -> %r"
                            % (subject, object))
        if not origin:
            raise ValueError("a relation must say who states it")
        self.subject = subject
        self.predicate = predicate
        self.object = object
        self.origin = origin
        self.grade = grade
        self.note = note
        self.locator = locator

    @property
    def id(self):
        return "%s|%s|%s" % (self.subject.id, self.predicate, self.object.id)

    def reversed_reading(self):
        """`(subject, label, object)` as the *object* would say it."""
        return (self.object, inverse(self.predicate), self.subject)

    def __eq__(self, other):
        return isinstance(other, Relation) and other.id == self.id

    def __ne__(self, other):
        return not self.__eq__(other)

    def __hash__(self):
        return hash(self.id)

    def __repr__(self):
        return "Relation(%s %s %s <%s>)" % (self.subject.id, self.predicate,
                                            self.object.id, self.origin)


#: One side of a relation as a consumer sees it: the thing at the other end,
#: how it reads from here, and where the statement came from.
Link = collections.namedtuple("Link", "ref label predicate origin grade note "
                                      "outgoing")


class Producer(object):
    """One store of relationships, projected.

    Mirrors `model.Source` and carries its rule: a producer reads a
    relationship the SDK already established. It does not compute one, except
    where the whole point of the producer is a measurement — and then it says
    so in `origin` and grades it honestly.
    """

    #: Shown as the origin on every relation. Keep it short.
    name = "?"
    #: Higher runs first. Only affects display order; never meaning.
    priority = 0

    def __init__(self, ctx=None):
        #: A `RelationContext`, or None for producers that need no subject.
        self.ctx = ctx

    def available(self):
        """False when this producer has nothing to work with. Never raises."""
        return True

    def relations(self):
        """Every relation this producer can state. An iterable of `Relation`."""
        return ()

    def __repr__(self):
        return "<%s %s>" % (type(self).__name__, self.name)


class RelationContext(object):
    """What the producers are being asked about.

    Every field is optional, and a producer that needs one it did not get
    reports `available() is False` rather than failing. That is what lets the
    same registry serve "nothing is open" (the registry-only producers still
    speak) and "a .rcx is open in a known build" (all of them do).
    """

    __slots__ = ("path", "blob", "model", "codec", "executable", "build",
                 "title", "siblings")

    def __init__(self, path="", blob=b"", model=None, codec=None,
                 executable=None, build=None, title=None, siblings=()):
        self.path = path
        self.blob = blob
        self.model = model
        self.codec = codec
        self.executable = executable
        self.build = build
        self.title = title
        #: `[(name, path)]` — files beside this one. Supplied by the caller,
        #: because *finding* them is storage's job and this is Layer 3.
        self.siblings = tuple(siblings)

    def sibling(self, name):
        """The sibling whose basename matches `name`, case-insensitively."""
        want = (name or "").lower()
        for nm, path in self.siblings:
            if nm.lower() == want:
                return path
        return None

    def __repr__(self):
        return "<RelationContext %s%s>" % (
            self.path or "(none)",
            " +%d siblings" % len(self.siblings) if self.siblings else "")


EMPTY = RelationContext()


# ---------------------------------------------------------------- registry --
_PRODUCERS = []


def register(cls):
    """Class decorator: add a Producer to the registry."""
    _PRODUCERS.append(cls)
    return cls


def producers():
    """Every registered producer class, strongest first."""
    return sorted(_PRODUCERS, key=lambda c: -getattr(c, "priority", 0))


class RelationIndex(object):
    """Every relation available for one context, indexed both ways.

    Built once and asked many times, because a view typically wants "everything
    about this" and then "everything about the thing I just navigated to".
    """

    def __init__(self, relations=(), unavailable=()):
        self._all = []
        self._by_subject = collections.defaultdict(list)
        self._by_object = collections.defaultdict(list)
        self._seen = set()
        self.unavailable = list(unavailable)
        for rel in relations:
            self.add(rel)

    def add(self, rel):
        """Add one relation. Duplicates from two producers collapse to one.

        The first producer to state a relation owns it, which is why
        `producers()` is priority-ordered: a promotion from the codec registry
        outranks the same fact copied into a document.
        """
        if rel.id in self._seen:
            return False
        self._seen.add(rel.id)
        self._all.append(rel)
        self._by_subject[rel.subject.id].append(rel)
        self._by_object[rel.object.id].append(rel)
        return True

    def __len__(self):
        return len(self._all)

    def all(self):
        return list(self._all)

    def outgoing(self, ref):
        return list(self._by_subject.get(_key(ref), ()))

    def incoming(self, ref):
        return list(self._by_object.get(_key(ref), ()))

    def about(self, ref):
        """Every relation touching `ref`, as `Link`s, both directions.

        Sorted for determinism: predicate, then the other end's id. A view that
        renders this must not have to sort it again — the same rule
        `core.formats.all_formats()` follows.
        """
        out = []
        for rel in self.outgoing(ref):
            out.append(Link(rel.object, rel.predicate.replace("_", " "),
                            rel.predicate, rel.origin, rel.grade, rel.note,
                            True))
        for rel in self.incoming(ref):
            out.append(Link(rel.subject, inverse(rel.predicate),
                            rel.predicate, rel.origin, rel.grade, rel.note,
                            False))
        out.sort(key=lambda l: (not l.outgoing, l.label, l.ref.id))
        return out

    def subjects(self):
        """Every Ref that appears at either end, deduplicated."""
        seen, out = set(), []
        for rel in self._all:
            for ref in (rel.subject, rel.object):
                if ref.id not in seen:
                    seen.add(ref.id)
                    out.append(ref)
        return out

    def by_predicate(self):
        counts = collections.Counter(r.predicate for r in self._all)
        return collections.OrderedDict(
            (p, counts[p]) for p in PREDICATES if counts[p])

    def by_origin(self):
        counts = collections.Counter(r.origin for r in self._all)
        return collections.OrderedDict(sorted(counts.items()))

    def unproduced(self):
        """Predicates nothing has stated. The audit question, answerable."""
        used = {r.predicate for r in self._all}
        return tuple(p for p in PREDICATES if p not in used)


def _key(ref):
    return ref.id if isinstance(ref, Ref) else str(ref)


#: The last few indexes built, newest last. **Two is enough and the size is
#: the point**: this is a redundancy guard, not a cache with a policy.
#:
#: Measured on the shipped RC, opening one retail car: `index()` was called
#: **four times per open** — `explorer_gui._fill_previews`, `imagepanel`, and
#: `viewport` twice — and each call re-read, re-identified and re-parsed
#: **all 29 sibling files** in the folder, at 2.5 s of an 18.9 s open. Nothing
#: between the four calls can change the answer: they run inside one
#: synchronous open, on one path, with one sibling list.
#:
#: `core.content.Content.relations()` already caches per content and its own
#: docstring already says why — *"building it parses siblings"* — and these
#: four sites bypass it. Fixing them one at a time would leave the fifth
#: caller to rediscover this, so the guard is here, at the one owner.
_RECENT = []
_RECENT_MAX = 2


def _cache_key(ctx):
    """`None` when this context must not be cached.

    A context with no path is `EMPTY` or something a tool built by hand; both
    are cheap and neither is the repeated case.
    """
    path = getattr(ctx, "path", None)
    if not path:
        return None
    siblings = getattr(ctx, "siblings", None) or ()
    try:
        return (path, tuple(siblings))
    except TypeError:
        return None


def forget_indexes():
    """Drop the guard. For tests, and for a caller that changed the tree."""
    del _RECENT[:]


def index(ctx=None):
    """Build a `RelationIndex` for `ctx`. Never raises.

    A producer that fails is recorded in `unavailable` and skipped. One broken
    store must not be able to take the whole relationship view down with it --
    the same reasoning as `Workbench.unavailable`.

    **Repeats within one open return the same index.** See `_RECENT`. The
    model is compared by identity rather than by value: two different opens of
    one path are two different questions, and answering the second from the
    first would be caching across the event this index describes.
    """
    from ..core import devlog
    ctx = ctx or EMPTY
    key = _cache_key(ctx)
    model = getattr(ctx, "model", None)
    if key is not None:
        for cached_key, cached_model, cached in _RECENT:
            if cached_key == key and cached_model is model:
                return cached
    rels, bad = [], []
    for cls in producers():
        try:
            prod = cls(ctx)
            if not prod.available():
                continue
            rels.extend(prod.relations())
        except Exception as exc:                            # noqa: BLE001
            try:
                devlog.exception(exc, "producing relations from %s"
                                 % getattr(cls, "name", cls.__name__))
            except Exception:                               # noqa: BLE001
                pass
            bad.append((getattr(cls, "name", cls.__name__), str(exc)))
    built = RelationIndex(rels, bad)
    if key is not None:
        _RECENT.append((key, model, built))
        del _RECENT[:-_RECENT_MAX]
    return built


def about(ref, ctx=None):
    """Shorthand: every `Link` touching one Ref."""
    return index(ctx).about(ref)


# Producers self-register on import, exactly as codecs do. Imported at the
# bottom so the module body above is fully defined first.
from . import relations_registry     # noqa: E402,F401
from . import relations_graph        # noqa: E402,F401
from . import relations_asset        # noqa: E402,F401
from . import relations_image        # noqa: E402,F401
from . import relations_crash        # noqa: E402,F401
from . import relations_dwarf        # noqa: E402,F401
