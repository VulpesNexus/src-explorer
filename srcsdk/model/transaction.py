"""
srcsdk.model.transaction — a change to a build, as one explainable thing.

The project has been calling these "patches", and the word has been quietly
doing damage. A patch is a byte at an address: it does not know what it is for,
what else must be true for it to mean anything, or how to be undone. So every
change has had to be re-explained by whoever looked at it next, and nothing
could check that a set of edits was *complete*.

A `Transaction` is the same change with its reasons attached::

    intent      "add a crash junction"        -- what a person asked for
    operations  the edits, each reversible    -- what the SDK worked out
    validations what must hold afterward     -- how we would know

Three properties, and each exists because its absence has cost this project
something:

**Explainable.** `explain()` renders the whole thing as prose, from the intent
down. A change nobody can read is a change nobody can review, and this project
has already shipped a four-byte edit whose justification lived only in a
session log.

**Inspectable.** Every `Operation` carries `before` as well as `after`, so a
reader can see what is being displaced without opening the target. An operation
that cannot state its `before` is `additive` — and that distinction is the
whole point of the sprint that produced this module.

**Reversible.** `inverse()` returns the transaction that undoes this one, or
raises. It raises rather than returning a best effort, because a half-reversible
transaction is worse than an irreversible one: it invites a rollback that
silently leaves state behind.

What this is not
----------------
It is not a patch format and does not emit one. `knowledge` decides *what* a
transaction contains; a writer decides how to serialize it. Keeping those apart
is what lets the same transaction target a `.pnach`, an ISO rebuild, or a
future in-place writer without any of them knowing about the others.

It also does not execute. Nothing in `srcsdk` writes to a game.

Stdlib-only.
"""
import collections

# -- what an operation does to its target ------------------------------------
#: Creates something where nothing was. Fully reversible by deletion, and the
#: only kind that cannot displace existing content.
ADD = "add"
#: Overwrites something that was there. Reversible only if `before` is known.
REPLACE = "replace"
#: Changes a field in place — a table slot, a header word.
UPDATE = "update"
#: Removes something. Reversible only if `before` is known.
REMOVE = "remove"
OPERATIONS = (ADD, REPLACE, UPDATE, REMOVE)

# -- what the operation touches ----------------------------------------------
ASSET = "asset"                 # a file in the game's data
EXECUTABLE = "executable"       # bytes in the boot image
REGISTRY = "registry"           # a table the engine enumerates
SAVE = "save"                   # the on-card save layout
ARCHIVE = "archive"             # the container the assets live in
TARGETS = (ASSET, EXECUTABLE, REGISTRY, SAVE, ARCHIVE)


class NotReversible(Exception):
    """Raised by `inverse()` when an operation cannot state what it displaced."""


class Operation(object):
    """One edit, with what it displaces and why."""

    __slots__ = ("kind", "target", "locator", "before", "after", "why",
                 "evidence", "assumption", "validated_by")

    def __init__(self, kind, target, locator, after=None, before=None,
                 why="", evidence="", assumption="", validated_by=""):
        if kind not in OPERATIONS:
            raise ValueError("unknown operation %r (want one of %s)"
                             % (kind, ", ".join(OPERATIONS)))
        if target not in TARGETS:
            raise ValueError("unknown target %r (want one of %s)"
                             % (target, ", ".join(TARGETS)))
        self.kind = kind
        self.target = target
        #: Where — a path, an address, a table index. Rendered, never parsed.
        self.locator = locator
        self.after = after
        #: What is there now. `None` means "nothing was" for an ADD and
        #: "unknown" otherwise, and `reversible` tells those apart.
        self.before = before
        self.why = why
        self.evidence = evidence
        #: **The semantic assumption this operation rests on.** Not the same as
        #: `evidence`: evidence is what was measured, an assumption is what we
        #: believe follows from it. Naming it is what lets a *refuted*
        #: assumption enumerate every operation built on top of it — which is
        #: the difference between a model that learns from a failed experiment
        #: and one that merely records that it failed.
        self.assumption = assumption
        #: The experiment that turned that assumption into a fact, if one has.
        #: Empty means nothing has run, which is the honest default.
        self.validated_by = validated_by

    @property
    def verified(self):
        """Has an experiment confirmed the assumption this rests on?"""
        return bool(self.validated_by)

    @property
    def additive(self):
        """Does this create rather than displace?"""
        return self.kind == ADD

    @property
    def reversible(self):
        """An ADD is undone by removal; anything else needs its `before`."""
        if self.kind == ADD:
            return True
        return self.before is not None

    def inverse(self):
        """The operation that undoes this one."""
        if not self.reversible:
            raise NotReversible(
                "%s on %s cannot be reversed: it does not record what it "
                "displaced" % (self.kind, self.locator))
        if self.kind == ADD:
            return Operation(REMOVE, self.target, self.locator,
                             after=None, before=self.after,
                             why="undo: " + self.why, evidence=self.evidence,
                             assumption=self.assumption,
                             validated_by=self.validated_by)
        if self.kind == REMOVE:
            return Operation(ADD, self.target, self.locator,
                             after=self.before, before=None,
                             why="undo: " + self.why, evidence=self.evidence,
                             assumption=self.assumption,
                             validated_by=self.validated_by)
        return Operation(self.kind, self.target, self.locator,
                         after=self.before, before=self.after,
                         why="undo: " + self.why, evidence=self.evidence,
                         assumption=self.assumption,
                         validated_by=self.validated_by)

    def __repr__(self):
        return "Operation(%s %s %s)" % (self.kind, self.target, self.locator)


class Validation(object):
    """Something that must hold after the transaction, and how to check it."""

    __slots__ = ("statement", "how", "automatic")

    def __init__(self, statement, how="", automatic=False):
        self.statement = statement
        #: The check, in one clause. A validation nobody can run is a wish.
        self.how = how
        #: True when the SDK can check it without a running game.
        self.automatic = automatic

    def __repr__(self):
        return "Validation(%s)" % self.statement


class Transaction(object):
    """One semantic intent, and every change it implies."""

    __slots__ = ("intent", "subject", "target_build", "operations",
                 "validations", "notes", "source_build")

    def __init__(self, intent, subject, target_build, operations=(),
                 validations=(), notes=(), source_build=""):
        #: What a person asked for, in their words — "add a crash junction".
        self.intent = intent
        self.subject = subject
        self.target_build = target_build
        #: Where the content came from, when it came from another build. A
        #: migration's validity depends on a build the target does not
        #: contain, and a transaction that cannot name its source cannot be
        #: re-derived later.
        self.source_build = source_build
        self.operations = list(operations)
        self.validations = list(validations)
        self.notes = list(notes)

    def artifact(self):
        """The one artifact this transaction touches, or None if it spans two.

        Spanning is a defect, not a feature — see `Plan`. Returning None
        rather than raising lets a caller report the problem in context
        instead of losing the transaction.
        """
        kinds = set(ARTIFACT_OF[o.target] for o in self.operations)
        if len(kinds) == 1:
            return kinds.pop()
        return None

    def spans_artifacts(self):
        """True when this transaction claims an atomicity nothing delivers."""
        return len(self.operations) > 0 and self.artifact() is None

    def __len__(self):
        return len(self.operations)

    def __iter__(self):
        return iter(self.operations)

    def by_target(self):
        counts = collections.Counter(o.target for o in self.operations)
        return collections.OrderedDict((t, counts[t]) for t in TARGETS
                                       if counts[t])

    @property
    def additive(self):
        """True when nothing existing is displaced.

        The measure this project now cares most about. A transaction of five
        `ADD`s is additive; one `REPLACE` makes the whole thing not.
        """
        return all(o.additive for o in self.operations)

    def displaces(self):
        """Every operation that overwrites or removes something."""
        return [o for o in self.operations if not o.additive]

    @property
    def reversible(self):
        return all(o.reversible for o in self.operations)

    def irreversible(self):
        return [o for o in self.operations if not o.reversible]

    def inverse(self):
        """The transaction that undoes this one, in reverse order.

        Raises `NotReversible` naming **every** operation that blocks it, not
        just the first — a caller fixing one at a time would otherwise learn
        about the rest one failure at a time.
        """
        bad = self.irreversible()
        if bad:
            raise NotReversible(
                "%d of %d operations cannot be reversed: %s"
                % (len(bad), len(self.operations),
                   ", ".join(o.locator for o in bad)))
        return Transaction(
            "undo: " + self.intent, self.subject, self.target_build,
            [o.inverse() for o in reversed(self.operations)],
            notes=["reverses %s" % self.intent])

    def explain(self):
        """The whole change as prose, intent first."""
        out = ["%s -- %s, on %s" % (self.intent, self.subject,
                                    self.target_build)]
        out.append("  %s, %s, %d operation(s)"
                   % ("additive" if self.additive else "displaces %d"
                      % len(self.displaces()),
                      "reversible" if self.reversible else "NOT reversible",
                      len(self.operations)))
        for o in self.operations:
            out.append("  %-7s %-10s %s" % (o.kind, o.target, o.locator))
            if o.why:
                out.append("            %s" % o.why)
            if o.before is not None:
                out.append("            displaces: %s" % (o.before,))
        for v in self.validations:
            out.append("  check   %s%s"
                       % (v.statement, "" if v.automatic else "  (manual)"))
        for n in self.notes:
            out.append("  note    %s" % n)
        return "\n".join(out)

    def __repr__(self):
        return "Transaction(%s, %d op(s), %s)" % (
            self.intent, len(self.operations),
            "additive" if self.additive else "displacing")


#: What a transaction's operations all land on. **A transaction may not span
#: two of these**, and that restriction is the audit's main structural finding:
#: the build and the player's save are different artifacts, on different
#: devices, with independent lifetimes and independent rollbacks. A single
#: `Transaction` that owned both would claim an atomicity nothing can deliver.
BUILD = "build"          # the disc: assets, the executable, the archive
PROFILE = "profile"      # the player's save, which the SDK never ships
ARTIFACTS = (BUILD, PROFILE)

#: Which artifact each target belongs to.
ARTIFACT_OF = {
    ASSET: BUILD, EXECUTABLE: BUILD, REGISTRY: BUILD, ARCHIVE: BUILD,
    SAVE: PROFILE,
}


class Plan(object):
    """An intent, and the ordered transactions that satisfy it.

    **The layer the first version of this module was missing.** Three
    counterexamples put it here, and none of them is hypothetical:

    * **"add a sixteenth crash zone"** changes the build *and* migrates the
      player's existing save. Those are separate artifacts on separate devices
      with independent rollbacks; rebuilding the disc does not un-migrate a
      memory card. One transaction cannot own both without lying about
      atomicity.
    * **"add a car"** needs the registry entry before the menu can reference
      it, and the icon in the front-end dictionary before that dictionary is
      rebuilt. That is *ordering between* transactions, which a flat list of
      operations cannot express.
    * **"merge content from two builds"** reads from a source the target does
      not contain, so validity depends on a build the transaction does not
      name. `source_build` records it.

    So the hierarchy is `Intent → Planner → Plan → Transaction →
    Operation`, and a `Transaction` is scoped to **one artifact**.
    """

    __slots__ = ("intent", "subject", "transactions", "notes")

    def __init__(self, intent, subject, transactions=(), notes=()):
        self.intent = intent
        self.subject = subject
        self.transactions = list(transactions)
        self.notes = list(notes)

    def __len__(self):
        return len(self.transactions)

    def __iter__(self):
        return iter(self.transactions)

    def artifacts(self):
        """Every artifact this plan touches, in order."""
        out = []
        for t in self.transactions:
            a = t.artifact()
            if a and a not in out:
                out.append(a)
        return out

    @property
    def additive(self):
        return all(t.additive for t in self.transactions)

    @property
    def reversible(self):
        """Every transaction reverses **and** none of them is a profile change.

        A profile transaction is reported irreversible even when its operations
        record what they displaced, because the SDK does not hold the player's
        save and cannot promise to put it back. Claiming otherwise would be the
        most expensive kind of wrong.
        """
        return all(t.reversible and t.artifact() != PROFILE
                   for t in self.transactions)

    def unverified(self):
        """Operations whose assumption no experiment has confirmed."""
        return [o for t in self.transactions for o in t if not o.verified]

    def assumptions(self):
        """`{assumption: [Operation]}` — what the plan rests on.

        The query a refuted experiment needs: given an assumption that turned
        out to be false, which operations were built on it?
        """
        out = collections.OrderedDict()
        for t in self.transactions:
            for o in t:
                if o.assumption:
                    out.setdefault(o.assumption, []).append(o)
        return out

    def explain(self):
        out = ["%s -- %s" % (self.intent, self.subject),
               "  %d transaction(s) across %s; %s, %s"
               % (len(self.transactions), ", ".join(self.artifacts()) or "-",
                  "additive" if self.additive else "displacing",
                  "reversible" if self.reversible else "NOT reversible")]
        for t in self.transactions:
            for line in t.explain().splitlines():
                out.append("  " + line)
        for n in self.notes:
            out.append("  note    %s" % n)
        return "\n".join(out)

    def __repr__(self):
        return "Plan(%s, %d transaction(s), %s)" % (
            self.intent, len(self.transactions),
            "additive" if self.additive else "displacing")
