"""
srcsdk.core.ignorance — the vocabulary for managing what the SDK does *not*
know about a format.

`core.formats` is the catalog: it answers *what is this file?* for the formats
somebody has already characterized. It is a good answer table and a bad
worklist, because a format it has never heard of is indistinguishable from a
format that does not exist. The 2026-08-01 sweep measured the cost of that:
**113 extensions and 4,072 files — 19.4% of the corpus — were present on disc
and absent from the catalog**, and the standing coverage document described 66
of them as a 180-file tail not worth the effort. The tail was measured against a
corpus of 8,362 files. The corpus is now 21,013.

The defect was never that those formats were undecoded. It is that an undecoded
format had nowhere to *live*: no owner, no discovery date, no record of what was
tried, no statement of what would unlock it. A format nobody has entered cannot
be prioritized, cannot be re-found, and will be re-discovered from scratch by
whoever trips over it next.

So this module defines the types that let ignorance be stated as precisely as
knowledge:

`Status`
    Where a format sits on the ladder from `KNOWN` to `UNCLASSIFIABLE`. It is
    deliberately seven-valued and not a boolean. "We can name it" and "we can
    parse it" and "we can rebuild it" are three different achievements, and a
    two-valued field forces two of them to lie.

`Blocker`
    **Why** a format is still unknown, from a closed set. This is the field the
    whole module exists for. "Unknown" is not a finding; "unknown because the
    only three samples are 8 bytes long and all-constant" is. A blocker of
    `NOBODY_LOOKED` is an invitation; a blocker of `NO_SAMPLES` is a
    procurement problem; a blocker of `BLOCKED_BY_FORMAT` is a dependency edge
    and belongs in the ordering.

`Claim`
    One statement about a format, carrying **how it is known**: measured,
    inferred, speculative or external. A registry that renders a measurement and
    a guess in the same typeface is worse than no registry, because it launders
    the guess. `Grade` exists so a reader can always separate the two.

`Hypothesis`
    A question that was asked, and what happened to it. **A refuted hypothesis
    is a permanent asset** — it is the only thing that stops the same wrong idea
    being re-derived every six months. This project has already paid for that
    lesson twice (see `REFUTATION_REGISTER.md`), so refutations are first-class
    here rather than a note in prose.

`Edge`
    A typed relationship between two formats. Ancestry, platform twins,
    containment and adjacency are all different and a single "related" link
    merges them into mush.

Nothing in this module reads the disc or names a real format. The records live
in `core.formatregistry`; the instrument that checks them against the corpus
lives in `validate.hunt`. Keeping the vocabulary separate from the data is what
lets a test assert the *shape* of an entry without importing 200 of them.

Stdlib-only.
"""
import collections


class Status(object):
    """Where a format sits on the ladder of understanding.

    Ordered worst-to-best by `RANK` so a report can sort without a lookup table
    of its own. `UNCLASSIFIABLE` is deliberately *outside* the ordering's good
    end: it means the question has been answered and the answer is "this is not
    one format" — as true of `.dat` and `.old` as it is useless to a decoder.
    """

    UNKNOWN = "unknown"            # bytes seen, nothing established
    SUSPECTED = "suspected"        # a hypothesis exists, no evidence yet
    RECOGNISED = "recognised"      # identified as *a* format (magic, family)
    PARTIAL = "partial"            # some fields measured, layout incomplete
    MOSTLY = "mostly"              # layout known, residue unexplained
    KNOWN = "known"                # layout established; a codec could be written
    UNCLASSIFIABLE = "unclassifiable"  # the extension does not name one format

    #: Worst first. `UNCLASSIFIABLE` sorts last because it is terminal, not good.
    RANK = (UNKNOWN, SUSPECTED, RECOGNISED, PARTIAL, MOSTLY, KNOWN,
            UNCLASSIFIABLE)

    ALL = frozenset(RANK)

    @classmethod
    def rank(cls, status):
        try:
            return cls.RANK.index(status)
        except ValueError:
            return -1


class Blocker(object):
    """Why a format is still not understood. A closed set, on purpose.

    The brief this module answers asks a specific question of every unknown --
    *why is this still unknown?* — and free text answers it in a way nothing can
    count. A closed set makes the answer aggregatable, so "how much of our
    ignorance is a tooling problem?" becomes a query rather than a reading
    exercise.

    `NONE` is a real value: a format can be fully understood, in which case it
    has no blocker, and forcing a blocker onto it would produce a fiction.
    """

    NONE = "none"
    NOBODY_LOOKED = "nobody-looked"        # never entered, never opened
    NOT_REVISITED = "not-revisited"        # opened once, parked, never returned
    BELIEVED_IRRELEVANT = "believed-irrelevant"  # deprioritised by a judgment
    BLOCKED_BY_FORMAT = "blocked-by-format"      # needs another format first
    BLOCKED_BY_TOOLING = "blocked-by-tooling"    # needs a parser/decoder we lack
    NO_SAMPLES = "no-samples"              # too few, or degenerate, specimens
    NO_PLATFORM_KNOWLEDGE = "no-platform-knowledge"  # console-specific gap
    MISNAMED = "misnamed"                  # the name actively misleads
    FOREIGN = "foreign"                    # somebody else's format, out of scope
    NO_CODE_PATH = "no-code-path"          # nothing in any executable loads it

    ALL = frozenset((NONE, NOBODY_LOOKED, NOT_REVISITED, BELIEVED_IRRELEVANT,
                     BLOCKED_BY_FORMAT, BLOCKED_BY_TOOLING, NO_SAMPLES,
                     NO_PLATFORM_KNOWLEDGE, MISNAMED, FOREIGN, NO_CODE_PATH))

    #: Blockers that describe *our* conduct rather than the evidence. These are
    #: the ones a sprint can retire by deciding to; the others need new evidence,
    #: a new tool or a new sample. Separating them is what makes the register a
    #: worklist instead of a lament.
    OURS = frozenset((NOBODY_LOOKED, NOT_REVISITED, BELIEVED_IRRELEVANT,
                      MISNAMED))

    #: Blockers that stay true after the format is understood, and must therefore
    #: be legal on a `KNOWN` record.
    #:
    #: Most blockers describe a *state of the work* and are retired by doing the
    #: work. Two do not. `FOREIGN` is a fact about ownership: decoding EA's
    #: `BIGF` would not make it Criterion's. `MISNAMED` is a fact about the
    #: name: `.xma` is a PlayStation 2 link map and `.rle` is a rules table, and
    #: **understanding them does not stop the next reader being misled by the
    #: extension**. Keeping these queryable after the fact is the point — the
    #: set of formats whose names lie is a permanent hazard list, not a backlog.
    PERSISTENT = frozenset((NONE, FOREIGN, MISNAMED))


class Kind(object):
    """**Why** something is blocked, as a class of problem rather than a cause.

    `Blocker` already answers *what stopped us* in eleven concrete ways. It does
    not answer the question that decides what to do next: **is the answer
    obtainable, and from where?** "The algorithm has never been studied by
    anyone" and "the algorithm is in `ctbuild.c`, which nobody has opened" are
    the same `Blocker.BLOCKED_BY_TOOLING` and completely different problems --
    one is research, the other is an afternoon.

    The 2026-08-02 audit measured the cost of not distinguishing them: three
    declared blockers were retired by reading first-party source that had been
    in the repository the whole time, and one of them (`pvs`) had been recorded
    as *impossible*. See `blockers-do-not-expire`.

    Ordered nearest-to-resolved by `ORDER`, matching the convention
    `model.migration.Requirement` already uses, so a worklist sorts without a
    table of its own.
    """

    NONE = "none"                    # not blocked
    UNVALIDATED = "unvalidated"      # written; nothing has proven it
    UNREAD = "unread"                # the answer is in something we hold
    UNIMPLEMENTED = "unimplemented"  # understood; nobody wrote it
    EXTERNAL = "external"            # needs something outside the repository
    UNKNOWN = "unknown"              # searched, and the answer was not found
    UNKNOWABLE = "unknowable"        # not recoverable from any obtainable evidence

    #: Nearest-to-resolved first.
    ORDER = (NONE, UNVALIDATED, UNREAD, UNIMPLEMENTED, EXTERNAL, UNKNOWN,
             UNKNOWABLE)

    ALL = frozenset(ORDER)

    #: Kinds a sprint can retire by deciding to. `UNREAD` is here and `UNKNOWN`
    #: is not, which is the entire point of separating them.
    OURS = frozenset((UNVALIDATED, UNREAD, UNIMPLEMENTED))

    @classmethod
    def rank(cls, kind):
        try:
            return cls.ORDER.index(kind)
        except ValueError:
            return -1


#: Default `Blocker` → `Kind`. A default, not a verdict: a record may override
#: it, and several deliberately should. `NO_PLATFORM_KNOWLEDGE` maps to `UNREAD`
#: because the PS2, GameCube and Xbox SDKs are all in this repository — if that
#: is wrong for a particular format, the record must say so explicitly rather
#: than leaving the optimistic default standing.
KIND_OF_BLOCKER = {
    Blocker.NONE: Kind.NONE,
    Blocker.MISNAMED: Kind.NONE,           # persistent hazard, not an obstacle
    Blocker.FOREIGN: Kind.NONE,            # out of scope, not unknown
    Blocker.NOBODY_LOOKED: Kind.UNREAD,
    Blocker.NOT_REVISITED: Kind.UNREAD,
    Blocker.BELIEVED_IRRELEVANT: Kind.UNREAD,
    Blocker.NO_PLATFORM_KNOWLEDGE: Kind.UNREAD,
    Blocker.BLOCKED_BY_FORMAT: Kind.UNIMPLEMENTED,
    Blocker.BLOCKED_BY_TOOLING: Kind.UNIMPLEMENTED,
    Blocker.NO_SAMPLES: Kind.EXTERNAL,
    Blocker.NO_CODE_PATH: Kind.UNKNOWN,
}


class Corpus(object):
    """The trees an investigation can be searched against.

    A closed set so "what have we not looked at?" is a set difference rather
    than a reading exercise. Every name is a place that actually exists in this
    repository or a named outside resort — an aspirational entry would make
    `Scope.unsearched()` lie.
    """

    EXECUTABLE = "executable"          # the game images themselves
    ASSETS = "assets"                  # shipped disc content
    SYMBOLS = "symbols"                # DWARF, .mdebug, STABS, PDB
    MAP = "map"                        # linker map files
    RW_SOURCE = "renderware-source"    # rwsdk runtime source
    RW_TOOLKIT = "renderware-toolkit"  # exporters, Studio, GPM, tools
    PS2_SDK = "ps2-sdk"
    GAMECUBE_SDK = "gamecube-sdk"
    XBOX_SDK = "xbox-sdk"
    INTERNAL_DOCS = "internal-docs"    # this project's own documentation
    EXTERNAL_DOCS = "external-docs"    # vendor manuals, community writing
    INTERNET = "internet"

    ORDER = (EXECUTABLE, ASSETS, SYMBOLS, MAP, RW_SOURCE, RW_TOOLKIT, PS2_SDK,
             GAMECUBE_SDK, XBOX_SDK, INTERNAL_DOCS, EXTERNAL_DOCS, INTERNET)

    ALL = frozenset(ORDER)

    #: Trees that are *in this repository*, so searching them costs reading
    #: time and nothing else. A blocker that has not searched these has no
    #: standing to call itself `Kind.UNKNOWN`.
    LOCAL = frozenset((EXECUTABLE, ASSETS, SYMBOLS, MAP, RW_SOURCE, RW_TOOLKIT,
                       PS2_SDK, GAMECUBE_SDK, XBOX_SDK, INTERNAL_DOCS))


class Scope(collections.namedtuple("Scope", "searched when note")):
    """Which corpora an investigation actually looked at, and when.

    **This is the field the whole 2026-08-02 audit argued for.** A blocker that
    does not record its search scope cannot expire: it goes on looking true
    forever, because nothing distinguishes "we looked everywhere and found
    nothing" from "we looked at the executable in 2025 and never came back".
    The `pvs` encoder was recorded *impossible* on the strength of a Burnout 1
    negative-space scan that was never re-scoped to the middleware sitting in
    `RW310/rwsdk/plugin/pvs/`.

    `when` is a bare date string and may be empty; `searched` is the load-bearing
    field.
    """

    __slots__ = ()

    def unsearched(self, local_only=False):
        """The corpora nobody has looked at. The SDK's answer to *what next?*"""
        pool = Corpus.LOCAL if local_only else Corpus.ALL
        return tuple(c for c in Corpus.ORDER
                     if c in pool and c not in self.searched)

    def covers(self, *corpora):
        return all(c in self.searched for c in corpora)

    @property
    def fraction(self):
        return len(self.searched) / float(len(Corpus.ORDER))

    @property
    def exhaustive_locally(self):
        """True when every in-repository tree has been searched."""
        return not self.unsearched(local_only=True)


#: The scope of an investigation nobody has recorded one for. Deliberately not
#: `None`: an absent scope and an empty scope mean the same thing — nothing has
#: been searched — and having one representation stops every consumer writing
#: its own null check.
UNSEARCHED = Scope(frozenset(), "", "no search recorded")


def scope(*corpora, **kw):
    """Build a `Scope`. `scope(Corpus.EXECUTABLE, Corpus.MAP, when="2026-08-02")`."""
    unknown = [c for c in corpora if c not in Corpus.ALL]
    if unknown:
        raise ValueError("unknown corpus %r -- add it to Corpus, do not "
                         "invent one at the call site" % (unknown,))
    return Scope(frozenset(corpora), kw.pop("when", ""), kw.pop("note", ""))


class Grade(object):
    """How a claim is known. The project's existing grades, narrowed.

    `MEASURED` means a program counted it over stated files and the count is
    reproducible. `INFERRED` means it follows from something measured plus a
    stated assumption. `SPECULATIVE` means somebody thought it plausible.
    `EXTERNAL` means a source outside the corpus asserts it and the corpus has
    not confirmed it — kept separate from `SPECULATIVE` because an external
    claim is checkable and a guess is not.
    """

    MEASURED = "measured"
    INFERRED = "inferred"
    SPECULATIVE = "speculative"
    EXTERNAL = "external"

    ALL = frozenset((MEASURED, INFERRED, SPECULATIVE, EXTERNAL))

    #: Grades that may be repeated as fact elsewhere in the SDK without a hedge.
    HARD = frozenset((MEASURED,))


class Verdict(object):
    """What became of a hypothesis.

    `REFUTED` carries as much weight as `CONFIRMED` and costs less to establish,
    which is why both are stored and neither is discarded when the entry is
    updated.
    """

    OPEN = "open"
    CONFIRMED = "confirmed"
    REFUTED = "refuted"
    SUPERSEDED = "superseded"

    ALL = frozenset((OPEN, CONFIRMED, REFUTED, SUPERSEDED))


class Edge(object):
    """Typed relationships between formats.

    Every predicate has a reading in reverse, because a consumer usually arrives
    from the wrong end — the same rule `knowledge.relations` follows, and the
    reason `formatregistry.about()` returns both directions.
    """

    ANCESTOR_OF = "ancestor-of"        # earlier generation of the same role
    PLATFORM_TWIN = "platform-twin"    # same data, another console
    CONTAINS = "contains"              # this format embeds that one
    PAIRED_WITH = "paired-with"        # always ships beside, same stem
    INDEXES = "indexes"                # a table of contents for that one
    SUPERSEDED_BY = "superseded-by"    # replaced in a later title
    SAME_MAGIC = "same-magic"          # shares a signature, layout may differ
    AUTHORING_FORM_OF = "authoring-form-of"  # source form of baked data
    VARIANT_OF = "variant-of"          # same format, different role/detail

    #: predicate → how to read the edge backward.
    REVERSE = {
        ANCESTOR_OF: "descendant-of",
        PLATFORM_TWIN: "platform-twin",
        CONTAINS: "contained-by",
        PAIRED_WITH: "paired-with",
        INDEXES: "indexed-by",
        SUPERSEDED_BY: "supersedes",
        SAME_MAGIC: "same-magic",
        AUTHORING_FORM_OF: "baked-form-of",
        VARIANT_OF: "variant-of",
    }

    ALL = frozenset(REVERSE)


#: One statement about a format. `support` names the files, counts or documents
#: that back it — a claim whose support is empty is not a claim, it is a mood.
Claim = collections.namedtuple("Claim", "text grade support")

#: A question that was asked of a format, and what happened to it. `note` on a
#: REFUTED hypothesis must say what killed it, so the refutation survives the
#: person who performed it.
Hypothesis = collections.namedtuple("Hypothesis", "text verdict note")

#: A typed link to another format, by registry key.
Link = collections.namedtuple("Link", "predicate other note")

#: A proposed experiment. `unlocks` names registry keys it would advance, which
#: is what lets the ordering be computed rather than opinionated.
#:
#: `done` is empty while the experiment is outstanding and, once it has run,
#: **names what ran it** — a module, a harness or a document. **Added
#: 2026-09-03, and the omission was the defect it fixes.** The record used to
#: be defined as *"an experiment that has not been run"*, so the only way to
#: retire one was to delete it: the proposal, its cost and what it was expected
#: to unlock all went with the result. Two of them had in fact been run by a
#: codec that shipped weeks earlier (`codecs/pcf.py`, `codecs/tra.py`) and both
#: were still queued, still counted by `unlock_counts()` and still scoring in
#: `worklist()` — an ignorance register overstating its own ignorance. By the
#: same argument that makes a refuted `Hypothesis` a permanent asset, a
#: **completed** experiment is one too: it is the record that the question was
#: asked and by what it was answered.
Experiment = collections.namedtuple("Experiment", "text cost unlocks done")


def claim(text, grade=Grade.MEASURED, support=""):
    if grade not in Grade.ALL:
        raise ValueError("unknown grade %r" % (grade,))
    return Claim(text, grade, support)


def hypothesis(text, verdict=Verdict.OPEN, note=""):
    if verdict not in Verdict.ALL:
        raise ValueError("unknown verdict %r" % (verdict,))
    if verdict == Verdict.REFUTED and not note:
        raise ValueError("a refuted hypothesis must record what refuted it")
    return Hypothesis(text, verdict, note)


def link(predicate, other, note=""):
    if predicate not in Edge.ALL:
        raise ValueError("unknown predicate %r" % (predicate,))
    return Link(predicate, other, note)


def experiment(text, cost="medium", unlocks=(), done=""):
    """`done` names what ran it, or is empty while it is still outstanding.

    A bare `done=True` is refused on purpose: *"somebody ran this"* with no
    module, harness or document behind it is the shape of claim this whole
    module exists to make impossible to write down.
    """
    if done is True:
        raise ValueError("an experiment marked done must name what ran it")
    return Experiment(text, cost, tuple(unlocks), done or "")


class Obstacle(object):
    """One unresolved thing, classified by `Kind` and carrying its search scope.

    This is the record `Blocker` alone could not be. It exists to make four
    statements impossible to write down without their justification:

    * **`UNREAD` must name where the answer is.** An unread blocker whose
      `where` is empty is not unread, it is a hope. Naming the file is what lets
      somebody else finish the job in an afternoon.
    * **`UNKNOWN` must have searched something.** This is the rule the audit
      paid for. "Unknown" with an empty scope is `UNREAD` wearing a lab coat --
      the claim is about our reading, not about the evidence.
    * **`UNKNOWABLE` must carry an argument.** It is the strongest claim
      available and the only one that cannot be retired by work, so it needs a
      reason why no obtainable evidence would settle it. *"Which stripification
      Criterion's tool chose is not recoverable from its output"* qualifies;
      *"we could not find it"* does not.
    * **`EXTERNAL` must name what is needed**, or it cannot be procured.

    `advice()` turns the record into the next action, which is what stops this
    being another field nobody reads.
    """

    def __init__(self, subject, kind, where="", needs="", why="",
                 searched=UNSEARCHED, blocker=Blocker.NONE, note=""):
        self.subject = subject
        self.kind = kind
        #: For `UNREAD`: the path or document holding the answer.
        self.where = where
        #: For `EXTERNAL`: what must be obtained.
        self.needs = needs
        #: For `UNKNOWABLE`: why no obtainable evidence settles it.
        self.why = why
        self.searched = searched or UNSEARCHED
        self.blocker = blocker
        self.note = note

        if kind not in Kind.ALL:
            raise ValueError("%s: unknown kind %r" % (subject, kind))
        if blocker not in Blocker.ALL:
            raise ValueError("%s: unknown blocker %r" % (subject, blocker))
        if kind == Kind.UNREAD and not where:
            raise ValueError(
                "%s: an UNREAD obstacle must name where the answer is. If you "
                "cannot name it, the kind is UNKNOWN and the scope must say "
                "what was searched." % subject)
        if kind == Kind.UNKNOWN and not self.searched.searched:
            raise ValueError(
                "%s: an UNKNOWN obstacle must record what was searched. "
                "Without a scope it cannot expire, and an unexpiring blocker "
                "is this repository's dominant failure mode." % subject)
        if kind == Kind.UNKNOWABLE and not why:
            raise ValueError(
                "%s: an UNKNOWABLE obstacle must argue why no obtainable "
                "evidence would settle it." % subject)
        if kind == Kind.EXTERNAL and not needs:
            raise ValueError(
                "%s: an EXTERNAL obstacle must name what is needed." % subject)

    @property
    def ours(self):
        """True when this is retired by our own effort, not by new evidence."""
        return self.kind in Kind.OURS

    def stale(self):
        """Is this claim resting on an incomplete search?

        Returns the in-repository corpora never searched. **A non-empty result
        on an `UNKNOWN` obstacle means the claim is not yet earned** — not that
        it is wrong, but that it has not been tested against material we hold.
        """
        return self.searched.unsearched(local_only=True)

    def advice(self):
        """The next action, in one line."""
        if self.kind == Kind.NONE:
            return "nothing outstanding"
        if self.kind == Kind.UNREAD:
            return "read %s" % self.where
        if self.kind == Kind.UNIMPLEMENTED:
            return "write it -- the algorithm is settled"
        if self.kind == Kind.UNVALIDATED:
            return "run it against a case that could fail"
        if self.kind == Kind.EXTERNAL:
            return "obtain %s" % self.needs
        if self.kind == Kind.UNKNOWABLE:
            return "do not spend time here: %s" % self.why
        remaining = self.stale()
        if remaining:
            return "search %s before calling this unknown" % ", ".join(remaining)
        return "genuinely open -- every local tree searched"

    def __repr__(self):
        return "<Obstacle %s %s>" % (self.subject, self.kind)


def kind_of(blocker, override=None):
    """Classify a `Blocker` into a `Kind`, honoring an explicit override."""
    if override is not None:
        if override not in Kind.ALL:
            raise ValueError("unknown kind %r" % (override,))
        return override
    return KIND_OF_BLOCKER.get(blocker, Kind.UNKNOWN)
