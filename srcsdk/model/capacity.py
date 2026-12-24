"""
srcsdk.model.capacity — a capacity is DERIVED from content, never stored.

The Crash Mode capacity investigation found that the engine has no semantic
concept of "fifteen crash junctions". It has **eight independent compiled
assumptions**, none of which reads the others, and an enum with no runtime
presence at all. There is no authority; there are only consumers that happen to
agree because one compiler told them all the same number in 2002.

So the goal is not to raise a number. It is to **remove the executable's
knowledge of the number**, and to make the SDK the one place a capacity comes
from.

The one rule this module exists to enforce
------------------------------------------
**A `Capacity` holds no count.** It holds a *derivation* — a callable over
semantic content — and asking for a value without content raises. Anything
that stores the number is, by construction, a `Site`: a place in a build that
duplicates the answer and must eventually be eliminated.

That inversion is the whole design. A class with a `count` field would be a
sixteenth copy of the problem.

Roles, and why five
-------------------
A compiled number is not automatically a limit. The five roles are the only
distinctions that changed a decision during the investigation:

* `AUTHORITY` — the definition. Everything else should derive from it.
  **Crash zones have none**, which is precisely the finding.
* `CONSUMER` — reads the count to do work (a loop bound). Removing the count
  from it changes behavior.
* `CACHE` — an independently stored copy of the same number. Removing it
  changes nothing *if* the original is reachable, and silently diverges if not.
* `PRESENTATION` — affects only what is displayed. Cheapest to test, and the
  reason Flight 4 is safe.
* `DERIVED` — a `sizeof` or allocation the compiler computed *from* the count.
  These must move **before** any consumer widens, because being wrong here
  corrupts memory rather than misbehaving.

`Site.eliminable` encodes the ordering: a `DERIVED` site is not eliminable while
any consumer still assumes its extent.

Layer 3. Reads content, describes builds, writes nothing.

Stdlib-only.
"""
import collections

#: What a compiled number is doing. See the module docstring.
AUTHORITY = "authority"
CONSUMER = "consumer"
CACHE = "cache"
PRESENTATION = "presentation"
DERIVED = "derived"
ROLES = (AUTHORITY, CONSUMER, CACHE, PRESENTATION, DERIVED)

#: A role is a claim about behavior, so it needs a witness. `UNTESTED` is
#: honest and common; it is what a runtime experiment converts.
UNTESTED = "untested"
OBSERVED = "observed"


class Site(object):
    """One place in one build that duplicates a capacity's value."""

    __slots__ = ("build", "address", "form", "role", "owner", "evidence",
                 "witness", "note")

    def __init__(self, build, address, form, role, owner="", evidence="",
                 witness=UNTESTED, note=""):
        if role not in ROLES:
            raise ValueError("role must be one of %s, not %r"
                             % (", ".join(ROLES), role))
        if witness not in (UNTESTED, OBSERVED):
            raise ValueError("witness must be untested or observed")
        self.build = build
        self.address = address
        #: How the value appears — an instruction, an array extent, a sizeof.
        self.form = form
        self.role = role
        self.owner = owner
        self.evidence = evidence
        #: `OBSERVED` only once a runtime experiment has exercised this site.
        self.witness = witness
        self.note = note

    @property
    def eliminable(self):
        """Can this site stop storing the number, on its own?

        A `DERIVED` site cannot: something else assumes its extent, so it moves
        as part of a layout change, never alone. Everything else can, once the
        capacity is reachable at runtime.
        """
        return self.role != DERIVED

    def __repr__(self):
        return "Site(%s, 0x%08X, %s)" % (self.build, self.address, self.role)


class NotDerivable(Exception):
    """The capacity was asked for a value with nothing to derive it from."""


class Capacity(object):
    """A quantity the SDK derives from content and the engine merely executes.

    Deliberately **not** a number. `of(content)` computes; there is no field to
    read and no default to fall back on, because a default is how a derived
    capacity quietly becomes a stored one.
    """

    __slots__ = ("name", "concept", "derivation", "sites", "note")

    def __init__(self, name, concept, derivation, sites=(), note=""):
        self.name = name
        #: What the executable *should* consume — the sentence a generated
        #: instruction would be implementing. e.g. "registered crash zones".
        self.concept = concept
        #: callable(content) → int. The single source of truth.
        self.derivation = derivation
        self.sites = list(sites)
        self.note = note

    def of(self, content):
        """The capacity, computed. Raises rather than guessing."""
        if content is None:
            raise NotDerivable(
                "%s must be derived from content; it is not stored" % self.name)
        return self.derivation(content)

    # -- describing the build ------------------------------------------------
    def by_role(self):
        out = collections.defaultdict(list)
        for s in self.sites:
            out[s.role].append(s)
        return dict(out)

    def authority(self):
        """The site that DEFINES the value, or None.

        None is the interesting answer and the common one: a capacity with no
        authority is one every consumer re-states independently.
        """
        for s in self.sites:
            if s.role == AUTHORITY:
                return s
        return None

    def debt(self, build=None):
        """Sites that still store the number — the technical debt, counted.

        This is the progress measure the Generalization Program is scored on.
        It only falls when a site stops defining the capacity.
        """
        return [s for s in self.sites
                if build is None or s.build == build]

    def ordering(self):
        """Sites in the order they may safely be eliminated.

        `DERIVED` last, because widening a consumer before its allocation is
        the one change class that corrupts memory rather than misbehaving.
        Within a rank, `PRESENTATION` first: cheapest failure.
        """
        rank = {PRESENTATION: 0, CACHE: 1, CONSUMER: 2, AUTHORITY: 3,
                DERIVED: 4}
        return sorted(self.sites, key=lambda s: (rank[s.role], s.address))

    def unwitnessed(self):
        """Sites whose role is asserted and never exercised.

        A role is a claim about behavior. Until something has run, it is a
        hypothesis wearing a label.
        """
        return [s for s in self.sites if s.witness == UNTESTED]

    def __repr__(self):
        return "Capacity(%s, %d sites)" % (self.name, len(self.sites))


class Elimination(object):
    """One compiled assumption, and what would replace it.

    The unit of progress. An experiment that eliminates two of these at once
    cannot attribute its result to either, so `Plan`-style bundling is refused
    at the point of use rather than described in prose.
    """

    __slots__ = ("site", "replacement", "experiment", "risk", "eliminated")

    def __init__(self, site, replacement, experiment="", risk="",
                 eliminated=False):
        self.site = site
        #: The concept the instruction should consume instead of a literal.
        self.replacement = replacement
        #: The one experiment that validates this removal, and only this one.
        self.experiment = experiment
        self.risk = risk
        self.eliminated = eliminated

    def __repr__(self):
        return "Elimination(%r, %s)" % (self.replacement,
                                        "done" if self.eliminated else "open")


def progress(eliminations):
    """`(eliminated, total)` over a list of `Elimination`.

    The Generalization Program's measure: the executable should get less
    opinionated and the SDK more authoritative, and that is a ratio, not a
    feeling. It moves only when a runtime experiment has actually removed a
    compiled assumption.
    """
    els = list(eliminations)
    return len([e for e in els if e.eliminated]), len(els)
