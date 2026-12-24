"""
srcsdk.core.provenance — graded claims, and the ledger that carries them.

PROJECT_CALIBRATION's evidentiary rules, made executable. Every fact a codec
relies on — "the chunk header is 12 bytes", "chunk 0x0809 is RenderWare Audio",
"the .ivs word at +4 is the total file size" — is a *claim* with a grade, the
build(s) it was observed on, the evidence, and a command that reproduces it.

A claim carries three independent axes, and keeping them apart is the point:

  * **grade** — how sure are we? (OBS .. UNK)
  * **tier** — on what basis? (runtime observation .. human interpretation)
  * **witness** — who states it? (official, Burnout, community, reversed, ...)

The third axis arrived 2026-07-29 with the RenderWare source and documentation.
Until then every codec fact was either read out of an image or borrowed from a
community tool, and two axes covered it. Now a fact can be *specified by the
vendor* and *measured in Burnout*, which is a stronger position than either
alone — and, more importantly, a vendor specification alone is weaker than it
looks, because RenderWare's source describes a family of builds and Criterion
shipped one of them, modified. `witness_ceiling` enforces that.

Why this is infrastructure and not bookkeeping: a codec that declares its claims
can be asked "what would break if this turned out wrong?" and "which of your
layout knowledge is [OBS] versus [INF]?". Explorer and the patch manifest print
that; the validation harness can refuse to author a format whose *serializing*
claims are weaker than a threshold. It is the structural guard against the
project's recurring failure mode — an inference hardening into an assumed fact
somewhere downstream of where it was made.

Stdlib-only. No I/O at import time.
"""
import collections
import json

# Confidence grades, strongest first. Matches the project standard.
OBS = "OBS"     # observed directly in an image / a dump
SUP = "SUP"     # strongly supported: multiple independent indirect witnesses
INF = "INF"     # inferred: consistent with evidence, not directly witnessed
SPEC = "SPEC"   # speculative: plausible, untested
UNK = "UNK"     # unknown / placeholder

GRADES = (OBS, SUP, INF, SPEC, UNK)
_RANK = {g: i for i, g in enumerate(GRADES)}

# ---------------------------------------------------------------------------
# Evidence tiers: *where* a claim came from, as distinct from how sure of it we
# are. Two claims can both be [OBS] and still not be equally authoritative --
# a value read out of a running engine and a value read out of a symbol table
# are different kinds of knowing, and when they disagree the running engine
# wins. The grade answers "how sure?"; the tier answers "sure on what basis?".
#
# Lower is stronger. When a fact is available at a stronger tier, the weaker
# source does not get stacked underneath it — it is demoted to corroboration.
# ---------------------------------------------------------------------------
RUNTIME = 1       # observed while the engine was executing
DECLARED = 2      # the compiler or linker wrote it down: DWARF, RTTI, map
METADATA = 3      # object metadata: ELF symbols, relocations, sections
STRUCTURAL = 4    # reconstruction over metadata: protocols, ownership, layout
BEHAVIOURAL = 5   # inference from behavior: agreement rules, clustering
INTERPRETED = 6   # a person concluded it: notes, documentation, judgment

TIERS = (RUNTIME, DECLARED, METADATA, STRUCTURAL, BEHAVIOURAL, INTERPRETED)

TIER_NAMES = {
    RUNTIME: "runtime observation",
    DECLARED: "compiler declaration",
    METADATA: "object metadata",
    STRUCTURAL: "structural reconstruction",
    BEHAVIOURAL: "behavioural inference",
    INTERPRETED: "human interpretation",
}

#: The strongest grade a tier can honestly support. A conclusion a person
#: reached is not "observed", however confident the person was.
_TIER_CEILING = {
    RUNTIME: OBS, DECLARED: OBS, METADATA: OBS,
    STRUCTURAL: SUP, BEHAVIOURAL: SUP, INTERPRETED: INF,
}


def tier_name(tier):
    return TIER_NAMES.get(tier, "undeclared")


# ---------------------------------------------------------------------------
# Witness classes: *who states it*, as distinct from how sure we are (grade) and
# what kind of evidence established it (tier). A third axis, and it is genuinely
# orthogonal: "the PS2 raster's format field is 16 bits" is stated by Criterion's
# own driver source (OFFICIAL) *and* measured in Burnout's files (BURNOUT), and
# knowing both is what makes it settled rather than merely believed.
#
# Added 2026-07-29. Before the RenderWare source and documentation entered the
# corpus every codec fact was either read out of an image or borrowed from a
# community tool, so a two-axis model was enough. It no longer is: the project
# now holds first-party specifications, and a specification is a different kind
# of witness from a measurement — see the rule under OFFICIAL.
# ---------------------------------------------------------------------------
OFFICIAL = "official"        # the vendor's own source, headers or documentation
BURNOUT = "burnout"          # a Burnout image, its debug info, or its own data
COMMUNITY = "community"      # an independent third-party implementation/write-up
REVERSED = "reversed"        # this project read it out of an artifact itself
INFERENCE = "inference"      # this project concluded it; nothing states it
UNWITNESSED = "unwitnessed"  # nothing in the corpus speaks to it

WITNESSES = (OFFICIAL, BURNOUT, COMMUNITY, REVERSED, INFERENCE, UNWITNESSED)

WITNESS_NAMES = {
    OFFICIAL: "officially specified",
    BURNOUT: "Burnout-specified",
    COMMUNITY: "community-corroborated",
    REVERSED: "reverse-engineered",
    INFERENCE: "inference",
    UNWITNESSED: "unwitnessed",
}

#: A specification on its own cannot support [OBS].
#:
#: COMMUNITY_EVIDENCE_REGISTER.md S18's rule, made executable: a specification
#: proves that a layout *exists*, not that *this engine uses it*. RenderWare's
#: source describes a family of builds; Criterion shipped one of them, modified.
#: So a claim whose only witness is the vendor may be [SUP] at best — promoting
#: it needs a second witness that looked at Burnout. Deliberately not symmetric:
#: BURNOUT and REVERSED *are* observations of the artifact in question.
_WITNESS_CEILING = {
    OFFICIAL: SUP,
    COMMUNITY: SUP,
    INFERENCE: INF,
    UNWITNESSED: UNK,
}


def witness_name(witness):
    return WITNESS_NAMES.get(witness, "undeclared")


def witness_ceiling(witnesses):
    """The strongest grade this set of witnesses can honestly support.

    A set is as strong as its *strongest* member, which is why corroboration
    works: `(OFFICIAL, BURNOUT)` has no ceiling because BURNOUT has none.
    """
    if not witnesses:
        return None
    ceilings = [_WITNESS_CEILING.get(w) for w in witnesses]
    if any(c is None for c in ceilings):
        return None
    return min(ceilings, key=rank)


def rank(grade):
    """Lower is stronger. Unknown grade strings sort as weakest."""
    return _RANK.get(grade, len(GRADES))


def at_least(grade, floor):
    """True if `grade` is at least as strong as `floor`."""
    return rank(grade) <= rank(floor)


class Claim(object):
    """One graded, attributable statement of fact.

    `tier` says which kind of evidence established it, and `about` names the
    subject — normally an entity URI — so that claims about the same thing
    can be found and ranked against each other without anyone maintaining a
    list. That pairing is what lets the environment notice, by itself, that it
    is holding a conclusion at a weaker tier than one it could now reach.
    """

    __slots__ = ("id", "statement", "grade", "builds", "evidence", "reproduce",
                 "tier", "about", "supersedes", "witnesses")

    def __init__(self, id, statement, grade, builds=(), evidence="",
                 reproduce="", tier=None, about="", supersedes=(),
                 witnesses=()):
        if grade not in GRADES:
            raise ValueError("unknown grade %r (want one of %s)"
                             % (grade, ", ".join(GRADES)))
        if tier is not None and tier not in TIERS:
            raise ValueError("unknown evidence tier %r (want 1..%d)"
                             % (tier, len(TIERS)))
        if tier is not None and rank(grade) < rank(_TIER_CEILING[tier]):
            raise ValueError(
                "claim %r is graded %s but rests on %s, which cannot support "
                "better than %s" % (id, grade, tier_name(tier),
                                    _TIER_CEILING[tier]))
        witnesses = tuple(witnesses)
        for w in witnesses:
            if w not in WITNESSES:
                raise ValueError("unknown witness class %r (want one of %s)"
                                 % (w, ", ".join(WITNESSES)))
        ceiling = witness_ceiling(witnesses)
        if ceiling is not None and rank(grade) < rank(ceiling):
            raise ValueError(
                "claim %r is graded %s but its only witnesses are %s, which "
                "cannot support better than %s -- a specification proves a "
                "layout exists, not that this engine uses it (S18)"
                % (id, grade, ", ".join(witness_name(w) for w in witnesses),
                   ceiling))
        self.id = id
        self.statement = statement
        self.grade = grade
        self.builds = tuple(builds)
        self.evidence = evidence
        self.reproduce = reproduce
        self.tier = tier
        self.about = about
        self.supersedes = tuple(supersedes)
        self.witnesses = witnesses

    def stronger_than(self, other):
        """Tier decides; grade breaks a tie. Undeclared tiers lose to declared."""
        mine = len(TIERS) + 1 if self.tier is None else self.tier
        theirs = len(TIERS) + 1 if other.tier is None else other.tier
        if mine != theirs:
            return mine < theirs
        return rank(self.grade) < rank(other.grade)

    def as_dict(self):
        return collections.OrderedDict([
            ("id", self.id),
            ("statement", self.statement),
            ("grade", self.grade),
            ("tier", self.tier),
            ("tier_name", tier_name(self.tier)),
            ("about", self.about),
            ("builds", list(self.builds)),
            ("witnesses", list(self.witnesses)),
            ("witness_names", [witness_name(w) for w in self.witnesses]),
            ("evidence", self.evidence),
            ("reproduce", self.reproduce),
            ("supersedes", list(self.supersedes)),
        ])

    def __repr__(self):
        return "Claim(%s, %s, tier=%s)" % (self.id, self.grade, self.tier)

    def __str__(self):
        b = (" {%s}" % ", ".join(self.builds)) if self.builds else ""
        t = (" <%s>" % tier_name(self.tier)) if self.tier else ""
        w = (" (%s)" % ", ".join(witness_name(x) for x in self.witnesses)
             if self.witnesses else "")
        return "[%s]%s %s: %s%s%s" % (self.grade, t, self.id, self.statement,
                                      b, w)


class Ledger(object):
    """An ordered, de-duplicated set of claims backing one artifact."""

    def __init__(self, claims=()):
        self._claims = collections.OrderedDict()
        for c in claims:
            self.add(c)

    def add(self, claim):
        prev = self._claims.get(claim.id)
        if prev is not None and prev.statement != claim.statement:
            raise ValueError("claim id %r reused with a different statement"
                             % claim.id)
        self._claims[claim.id] = claim
        return claim

    def extend(self, claims):
        for c in claims:
            self.add(c)
        return self

    def __len__(self):
        return len(self._claims)

    def __iter__(self):
        return iter(self._claims.values())

    def __contains__(self, claim_id):
        return claim_id in self._claims

    def get(self, claim_id):
        return self._claims.get(claim_id)

    def by_grade(self, grade):
        return [c for c in self if c.grade == grade]

    def by_witness(self, witness):
        return [c for c in self if witness in c.witnesses]

    def unwitnessed(self):
        """Claims that never say who states them.

        Not a defect — most of the SDK's claims predate the witness axis — but
        it is the worklist for the next pass, and it is better to be able to ask
        than to assume the absence means anything.
        """
        return [c for c in self if not c.witnesses]

    def weakest(self):
        """The claim the artifact is least sure of; None if the ledger is empty."""
        if not self._claims:
            return None
        return max(self._claims.values(), key=lambda c: rank(c.grade))

    def meets(self, floor):
        """True if *every* claim is at least `floor` strong."""
        return all(at_least(c.grade, floor) for c in self)

    def below(self, floor):
        """Claims weaker than `floor` — i.e. the reasons `meets` said no."""
        return [c for c in self if not at_least(c.grade, floor)]

    # -- evidence hierarchy ---------------------------------------------
    def subjects(self):
        """Every subject any claim in this ledger speaks about."""
        return sorted(set(c.about for c in self if c.about))

    def about(self, subject):
        """Claims about one subject, strongest evidence first."""
        found = [c for c in self if c.about == subject]
        found.sort(key=lambda c: (len(TIERS) + 1 if c.tier is None else c.tier,
                                  rank(c.grade), c.id))
        return found

    def chain(self, subject):
        """The evidence chain for one subject: what is believed, and on what.

        The first entry is the claim the environment stands on; everything
        after it corroborates. That ordering is the whole point — a reader can
        see at a glance whether a conclusion rests on a running engine or on a
        clustering rule, without reading the code that produced it.
        """
        return self.about(subject)

    def best_tier(self, subject):
        """Strongest tier any claim reaches for `subject`, or None."""
        tiers = [c.tier for c in self if c.about == subject and c.tier]
        return min(tiers) if tiers else None

    def corroborating(self, subject):
        """Claims about `subject` that a stronger one has demoted.

        Not deleted: a weaker independent witness is worth keeping precisely
        because it can disagree. It just stops being the reason to believe.
        """
        found = self.about(subject)
        return found[1:] if len(found) > 1 else []

    def demotable(self):
        """Where the environment is standing on weaker evidence than it holds.

        For each subject, if the claim currently doing the work is not the
        strongest one available, say so. This is the check that keeps running
        after it is written: it needs no list of known problems, so a new
        stronger source demotes its predecessors the moment it is declared.
        """
        out = []
        for s in self.subjects():
            found = self.about(s)
            if len(found) < 2:
                continue
            best, rest = found[0], found[1:]
            weaker = [c for c in rest if best.stronger_than(c)]
            if weaker:
                out.append((s, best, weaker))
        return out

    def undeclared_tier(self):
        """Claims that never said what kind of evidence they rest on.

        Evidence debt, listed rather than assumed away: an undeclared tier is
        not a weak claim, it is an unmeasured one.
        """
        return [c for c in self if c.tier is None]

    def by_tier(self, tier):
        return [c for c in self if c.tier == tier]

    def weakest_tier(self):
        """The tier the whole ledger is only as good as."""
        tiers = [c.tier for c in self if c.tier]
        return max(tiers) if tiers else None

    def to_json(self, indent=2):
        return json.dumps([c.as_dict() for c in self], indent=indent)

    def summary(self):
        """'4 OBS, 2 SUP, 1 INF' — the one-line honesty statement."""
        counts = collections.Counter(c.grade for c in self)
        return ", ".join("%d %s" % (counts[g], g) for g in GRADES if counts[g])

    def tier_summary(self):
        """'2 compiler declaration, 3 behavioral inference, 1 undeclared'."""
        counts = collections.Counter(c.tier for c in self)
        parts = ["%d %s" % (counts[t], tier_name(t)) for t in TIERS if counts[t]]
        if counts[None]:
            parts.append("%d undeclared" % counts[None])
        return ", ".join(parts)

    def __repr__(self):
        return "Ledger(%d claims: %s)" % (len(self), self.summary() or "-")
