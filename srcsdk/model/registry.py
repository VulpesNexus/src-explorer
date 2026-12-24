"""
srcsdk.model.registry — registration as a semantic subsystem.

`Appearance` answers *what does this look like?* and `Mesh` answers *what shape
is it?*. Nothing answered **how does the engine know this exists?** — and that
turned out to be the question standing between the SDK and additive content.
It has been handled as scattered executable patches, which is the same mistake
`Mesh.materials = [str]` was: a real subsystem represented as a side effect.

So this models it. A `Registry` is one thing the engine enumerates — crash
zones, cars, tracks — described by facets, each with a state and the
measurement behind it.

The facets
----------
Closed, and each one is a question that has bitten this project at least once::

    IDENTITY      what names an entry, and is that name stable?
    ENUMERATION   how does the engine walk the set?
    OWNERSHIP     who allocates and holds it?
    CAPACITY      how many can there be, and what fixes that?
    DISCOVERY     how does a *new* entry become visible?
    REFERENCES    what else points at an entry by index or name?
    DEPENDENCIES  what must exist for an entry to be usable?
    MENU          how does a person reach it?
    UNLOCKS       what gates it?
    SAVE          does it participate in the save, and at what width?
    LOOKUP        how is an entry resolved at runtime?

A registry that cannot answer `CAPACITY` cannot be grown safely; one that
cannot answer `SAVE` will corrupt somebody's memory card. Naming them is what
makes the gaps countable.

Why an obstacle needs a *kind*, not a severity
----------------------------------------------
The brief's rule — *do not assume a hardcoded constant is a design limitation*
-- only becomes operational if "hardcoded" and "impossible" are different
words. So an `Obstacle` carries one of::

    ENGINE          the engine genuinely cannot express this
    IMPLEMENTATION  this build compiled a choice in; another build differs
    SERIALISATION   a format cannot represent it, whatever the engine thinks
    SDK             we have not written the code
    UNKNOWN         nobody has checked which of the above it is

**`IMPLEMENTATION` is the finding that matters**, and it is established the
same way every time: *another build already does it*. Fifteen crash zones read
as an engine limit until the Xbox and GameCube builds turned out to run thirty
on the same code. `costed()` reports whether an obstacle has a price attached,
because an obstacle with a price is work and one without is a wall.

Stdlib-only.
"""
import collections

# -- facets ------------------------------------------------------------------
IDENTITY = "identity"
ENUMERATION = "enumeration"
OWNERSHIP = "ownership"
CAPACITY = "capacity"
DISCOVERY = "discovery"
REFERENCES = "references"
DEPENDENCIES = "dependencies"
MENU = "menu"
UNLOCKS = "unlocks"
SAVE = "save"
LOOKUP = "lookup"

#: Ordered as a reader needs them: what a thing is, then how it is reached,
#: then what it costs to add one.
FACETS = (IDENTITY, ENUMERATION, OWNERSHIP, LOOKUP, REFERENCES, DEPENDENCIES,
          MENU, UNLOCKS, SAVE, DISCOVERY, CAPACITY)

# -- what kind of set this is ------------------------------------------------
#: **Measured, not assumed.** 59 enums in the August 5 DWARF terminate in a
#: count sentinel, and they are emphatically not all registries: `ECollisionTag`
#: has 39 entries and no per-entry asset, menu or save participation, while
#: `EOnePlayerCrashState` is a state machine and `ELanguage` is a multiplier.
#: The first version of this module applied eleven facets to all of them, which
#: is why `growable=None` existed — a tri-state papering over a missing
#: distinction.
CONTENT = "content"          # entries are instances: ECarID, ETrackID, ECrashZone
VOCABULARY = "vocabulary"    # entries are kinds: ECollisionTag, ETriggerType
STATE = "state"              # a state machine: EOnePlayerCrashState
DIMENSION = "dimension"      # multiplies other sets: ELanguage, EVehicleColour
TOOLING = "tooling"          # developer surfaces: EDebugModes, ECPUMonitorPage
SET_KINDS = (CONTENT, VOCABULARY, STATE, DIMENSION, TOOLING)

#: Which facets can meaningfully apply to which kind.
#:
#: This is what stops `Registry` needing subclasses. A facet outside its kind's
#: set is **inapplicable**, not unanswered — and reporting inapplicable facets
#: as blind spots would make every vocabulary look like a research backlog.
APPLICABLE = {
    CONTENT: FACETS,
    VOCABULARY: (IDENTITY, ENUMERATION, OWNERSHIP, LOOKUP, REFERENCES,
                 CAPACITY),
    STATE: (IDENTITY, ENUMERATION, OWNERSHIP, LOOKUP),
    DIMENSION: (IDENTITY, ENUMERATION, REFERENCES, CAPACITY),
    TOOLING: (IDENTITY, ENUMERATION, OWNERSHIP),
}

# -- obstacle kinds ----------------------------------------------------------
ENGINE = "engine"
IMPLEMENTATION = "implementation"
SERIALISATION = "serialisation"
SDK = "sdk"
UNKNOWN = "unknown"
#: Ordered most-tractable first, so a list of obstacles reads as a work queue.
OBSTACLES = (SDK, SERIALISATION, IMPLEMENTATION, UNKNOWN, ENGINE)

OBSTACLE_MEANING = {
    SDK: "we have not written the code",
    SERIALISATION: "a format cannot represent it, whatever the engine thinks",
    IMPLEMENTATION: "this build compiled a choice in; another build differs",
    UNKNOWN: "nobody has checked which kind of obstacle this is",
    ENGINE: "the engine genuinely cannot express this",
}


class Facet(object):
    """One answered question about a registry."""

    __slots__ = ("name", "answer", "evidence", "growable")

    def __init__(self, name, answer, evidence="", growable=None):
        if name not in FACETS:
            raise ValueError("unknown registration facet %r (want one of %s)"
                             % (name, ", ".join(FACETS)))
        self.name = name
        self.answer = answer
        #: What was measured. A facet asserted without evidence is a guess.
        self.evidence = evidence
        #: Tri-state: True this facet permits growth, False it blocks it,
        #: None it does not bear on growth. `None` is not "don't know" --
        #: an unchecked facet is an `Obstacle` of kind UNKNOWN instead.
        self.growable = growable

    def __repr__(self):
        return "Facet(%s)" % self.name


class Obstacle(object):
    """Something in the way of adding an entry, and what kind of thing it is."""

    __slots__ = ("what", "kind", "evidence", "price", "precedent")

    def __init__(self, what, kind, evidence="", price="", precedent=""):
        if kind not in OBSTACLES:
            raise ValueError("unknown obstacle kind %r (want one of %s)"
                             % (kind, ", ".join(OBSTACLES)))
        self.what = what
        self.kind = kind
        self.evidence = evidence
        #: What it would cost to clear, in one clause. Empty means nobody has
        #: priced it — which is different from it being expensive.
        self.price = price
        #: The build or subsystem that already does this. **The only thing
        #: that justifies `IMPLEMENTATION`**: without a precedent, "another
        #: build differs" is an assertion.
        self.precedent = precedent

    @property
    def costed(self):
        """Has anyone said what clearing this would take?"""
        return bool(self.price)

    @property
    def meaning(self):
        return OBSTACLE_MEANING[self.kind]

    def __repr__(self):
        return "Obstacle(%s, %s)" % (self.what, self.kind)


class Registry(object):
    """One set the engine enumerates."""

    __slots__ = ("name", "build", "count", "facets", "obstacles", "notes",
                 "kind", "multiplied_by")

    def __init__(self, name, build, count=0, facets=(), obstacles=(),
                 notes=(), kind=CONTENT, multiplied_by=()):
        if kind not in SET_KINDS:
            raise ValueError("unknown set kind %r (want one of %s)"
                             % (kind, ", ".join(SET_KINDS)))
        self.name = name
        self.build = build
        #: Which of the five kinds of enumerated set this is. Decides which
        #: facets even apply.
        self.kind = kind
        #: Dimensions that multiply this set's per-entry cost. `ELanguage`
        #: is why "add one zone" costs *fifteen strings in six languages* --
        #: a cost the model could not express until this field existed.
        self.multiplied_by = tuple(multiplied_by)
        #: How many entries ship. Not a capacity — `CAPACITY` says what fixes
        #: it, and the two are routinely different.
        self.count = count
        self.facets = list(facets)
        self.obstacles = list(obstacles)
        self.notes = list(notes)

    def facet(self, name):
        for f in self.facets:
            if f.name == name:
                return f
        return None

    def applicable(self):
        """The facets that can meaningfully apply to a set of this kind."""
        return APPLICABLE[self.kind]

    def unanswered(self):
        """Applicable facets nothing has described — the real blind spots.

        Deliberately excludes facets that do not apply to this kind of set. A
        vocabulary has no menu and no save participation, and reporting those
        as gaps would turn a complete description into a permanent backlog.
        """
        known = set(f.name for f in self.facets)
        return tuple(f for f in self.applicable() if f not in known)

    def inapplicable(self):
        """Facets that do not apply here, so a reader can see the difference."""
        return tuple(f for f in FACETS if f not in self.applicable())

    def misapplied(self):
        """Facets answered that should not apply to this kind.

        A `Registry` that answers `MENU` for a vocabulary is describing
        something other than what it claims to be, and that is worth catching.
        """
        allowed = set(self.applicable())
        return tuple(f.name for f in self.facets if f.name not in allowed)

    def by_kind(self):
        counts = collections.Counter(o.kind for o in self.obstacles)
        return collections.OrderedDict((k, counts[k]) for k in OBSTACLES
                                       if counts[k])

    def blockers(self):
        """Obstacles that stop growth, most tractable first."""
        order = dict((k, i) for i, k in enumerate(OBSTACLES))
        return sorted(self.obstacles, key=lambda o: order[o.kind])

    @property
    def growable(self):
        """Can an entry be added at all?

        `False` only when something is genuinely an `ENGINE` obstacle. An
        `IMPLEMENTATION` obstacle costs work and does not make the answer no,
        and conflating the two is exactly the mistake this class exists to
        prevent.
        """
        return not any(o.kind == ENGINE for o in self.obstacles)

    def verdict(self):
        """One sentence a reader can act on."""
        if not self.obstacles:
            return ("nothing measured stands in the way of adding an entry to "
                    "%s" % self.name)
        engine = [o for o in self.obstacles if o.kind == ENGINE]
        if engine:
            return ("%s cannot grow: %s" % (self.name, engine[0].what))
        costed = [o for o in self.obstacles if o.costed]
        return ("%s can grow; %d obstacle(s), %d priced. Hardest kind: %s"
                % (self.name, len(self.obstacles), len(costed),
                   self.blockers()[-1].kind))

    def __repr__(self):
        return "Registry(%s, %d entries, %d obstacle(s))" % (
            self.name, self.count, len(self.obstacles))
