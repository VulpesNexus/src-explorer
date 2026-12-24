"""
srcsdk.model.experiment — the loop from a prediction to permanent knowledge.

The SDK could already *state* a prediction; it kept them in Markdown. That is
enough to be honest and not enough to learn: nothing could ask which belief was
weakest, nothing could say which operations rested on a belief that turned out
false, and nothing turned an observation into a test. The loop was closed in
prose and open in code.

This closes it::

    Hypothesis
      Assumption*     -- what we believe, and how strongly
        Prediction*   -- what we would see if it held
          Observation — what we actually saw
            -> the assumption is confirmed or refuted
            -> the confidence moves
            -> a regression is owed

Four decisions worth keeping
----------------------------
**Confidence is `core.provenance`'s grade vocabulary, not a new one.** OBS ·
SUP · INF · SPEC · UNK already means something everywhere else in this project;
inventing a second scale for experiments would create two answers to "how sure
are we?" and no way to compare them. This is the "no special cases" rule
applied to ourselves.

**An observation may only *move* confidence, never assert it.** `resolve()`
takes the grade the observation earns and refuses to record it as stronger than
the observation supports — a run that confirms a prediction makes an
assumption `OBS`, and a run that merely fails to contradict it does not.

**A refuted assumption names its dependents.** That is the whole reason
`Assumption.rests_on` exists: when something turns out false, the question is
never "was I wrong?" but "what else was I wrong about?".

**Information gain is computed, not judged.** `Experiment.weakest()` ranks
assumptions by uncertainty times how much rests on them, so the SDK can answer
*"which experiment would remove the most uncertainty?"* without anybody's
opinion in the loop.

Nothing here executes anything. An `Observation` is recorded by whoever ran the
engine; this module is the part that makes it count.

Stdlib-only.
"""
import collections

from ..core import provenance as prov

# -- how an observation relates to a prediction ------------------------------
#: The prediction happened. The assumptions behind it gain confidence.
CONFIRMS = "confirms"
#: Some of it happened. The assumption survives; something *else* is wrong,
#: and that something is usually the more interesting finding.
PARTIAL = "partial"
#: It did not happen, in a way the model said would rule the assumption out.
FALSIFIES = "falsifies"
#: Something happened that the model had no opinion about. Not a failure --
#: the most valuable outcome, because it names a concept nobody modeled.
REVEALS_GAP = "reveals-gap"
OUTCOMES = (CONFIRMS, PARTIAL, FALSIFIES, REVEALS_GAP)

#: What an assumption is currently worth.
HELD = "held"                # believed, untested
CONFIRMED = "confirmed"      # an experiment supported it
REFUTED = "refuted"          # an experiment contradicted it
STATUSES = (HELD, CONFIRMED, REFUTED)


class Assumption(object):
    """A belief the plan rests on, with how strongly it is held."""

    __slots__ = ("id", "statement", "confidence", "evidence", "rests_on",
                 "status", "refuted_by")

    def __init__(self, id, statement, confidence=prov.SPEC, evidence="",
                 rests_on=()):
        if confidence not in prov.GRADES:
            raise ValueError("confidence must be one of %s, not %r"
                             % (", ".join(prov.GRADES), confidence))
        self.id = id
        self.statement = statement
        self.confidence = confidence
        self.evidence = evidence
        #: Ids of assumptions this one depends on. A refutation propagates
        #: along these, which is the only reason the field exists.
        self.rests_on = tuple(rests_on)
        self.status = HELD
        self.refuted_by = ""

    @property
    def uncertainty(self):
        """0.0 for `OBS`, 1.0 for `UNK`. Used only for ranking."""
        order = list(prov.GRADES)
        return order.index(self.confidence) / float(len(order) - 1)

    def __repr__(self):
        return "Assumption(%s, %s, %s)" % (self.id, self.confidence,
                                           self.status)


class Prediction(object):
    """What we would see, and what each reading would mean."""

    __slots__ = ("statement", "tests", "outcome_if_absent", "observation",
                 "outcome")

    def __init__(self, statement, tests=(), outcome_if_absent=FALSIFIES):
        self.statement = statement
        #: Assumption ids this prediction tests. A prediction that tests
        #: nothing is a wish, and `Experiment.problems()` says so.
        self.tests = tuple(tests)
        #: What it means if the prediction does *not* hold. Usually
        #: `FALSIFIES`; `PARTIAL` where absence is survivable.
        if outcome_if_absent not in OUTCOMES:
            raise ValueError("unknown outcome %r" % (outcome_if_absent,))
        self.outcome_if_absent = outcome_if_absent
        self.observation = None
        self.outcome = None

    @property
    def answered(self):
        return self.observation is not None

    def __repr__(self):
        return "Prediction(%s%s)" % (self.statement[:40],
                                     ", answered" if self.answered else "")


class Observation(object):
    """What actually happened, and the grade it earns."""

    __slots__ = ("statement", "outcome", "grade", "detail", "source")

    def __init__(self, statement, outcome, grade=prov.OBS, detail="",
                 source=""):
        if outcome not in OUTCOMES:
            raise ValueError("unknown outcome %r (want one of %s)"
                             % (outcome, ", ".join(OUTCOMES)))
        if grade not in prov.GRADES:
            raise ValueError("unknown grade %r" % (grade,))
        self.statement = statement
        self.outcome = outcome
        #: How strongly this observation supports its reading. A run on one
        #: emulator on one build is not `OBS` for a claim about the engine in
        #: general, and the recorder is expected to say so.
        self.grade = grade
        self.detail = detail
        #: Who ran it, on what. An observation without a source cannot be
        #: reproduced and should not move anything.
        self.source = source

    def __repr__(self):
        return "Observation(%s, %s)" % (self.outcome, self.grade)


class Experiment(object):
    """One hypothesis, what it rests on, and what it would take to settle it."""

    __slots__ = ("name", "hypothesis", "assumptions", "predictions", "plan",
                 "notes")

    def __init__(self, name, hypothesis, assumptions=(), predictions=(),
                 plan=None, notes=()):
        self.name = name
        self.hypothesis = hypothesis
        self.assumptions = list(assumptions)
        self.predictions = list(predictions)
        #: The `model.transaction.Plan` that realizes it, if one exists.
        self.plan = plan
        self.notes = list(notes)

    # -- structure -----------------------------------------------------------
    def assumption(self, id):
        for a in self.assumptions:
            if a.id == id:
                return a
        return None

    def dependents(self, id):
        """Assumptions that rest on `id`, transitively."""
        out, frontier = [], [id]
        while frontier:
            cur = frontier.pop()
            for a in self.assumptions:
                if cur in a.rests_on and a not in out:
                    out.append(a)
                    frontier.append(a.id)
        return out

    def problems(self):
        """Structural faults in the experiment itself, before it is run.

        Adversarial by design: an experiment nobody can criticize is one
        nobody has read.
        """
        bad = []
        ids = set(a.id for a in self.assumptions)
        tested = set()
        for p in self.predictions:
            if not p.tests:
                bad.append("prediction tests no assumption: %s" % p.statement)
            for t in p.tests:
                if t not in ids:
                    bad.append("prediction names unknown assumption %r" % t)
                tested.add(t)
        for a in self.assumptions:
            if a.id not in tested:
                bad.append("assumption %r is never tested by any prediction"
                           % a.id)
            for r in a.rests_on:
                if r not in ids:
                    bad.append("assumption %r rests on unknown %r"
                               % (a.id, r))
        return bad

    # -- what to test next ---------------------------------------------------
    def weakest(self):
        """Assumptions ranked by how much removing their doubt would buy.

        `uncertainty x (1 + dependents)`. Not a judgment — the point is that
        the SDK can answer *"which experiment removes the most uncertainty?"*
        without anybody's opinion in the loop.
        """
        scored = []
        for a in self.assumptions:
            if a.status != HELD:
                continue
            scored.append((a.uncertainty * (1 + len(self.dependents(a.id))), a))
        scored.sort(key=lambda pair: -pair[0])
        return [a for _score, a in scored]

    def information_gain(self):
        """`(testable, total)` — how much of the doubt this run can remove."""
        held = [a for a in self.assumptions if a.status == HELD]
        tested = set()
        for p in self.predictions:
            tested.update(p.tests)
        return len([a for a in held if a.id in tested]), len(held)

    # -- the loop ------------------------------------------------------------
    def record(self, prediction_index, observation):
        """Attach an observation and move every assumption it bears on.

        Returns `[(assumption, before, after)]` so a caller can report exactly
        what changed rather than diffing the object afterward.
        """
        p = self.predictions[prediction_index]
        p.observation = observation
        p.outcome = observation.outcome
        changed = []
        for aid in p.tests:
            a = self.assumption(aid)
            if a is None:
                continue
            before = (a.confidence, a.status)
            if observation.outcome == CONFIRMS:
                # Never stronger than the observation itself supports.
                if prov.rank(observation.grade) < prov.rank(a.confidence):
                    a.confidence = observation.grade
                a.status = CONFIRMED
            elif observation.outcome == FALSIFIES:
                a.status = REFUTED
                a.refuted_by = observation.statement
                a.confidence = prov.UNK
                for dep in self.dependents(aid):
                    if dep.status != REFUTED:
                        dep.status = HELD
                        dep.confidence = prov.UNK
                        changed.append((dep, (dep.confidence, dep.status),
                                        (prov.UNK, HELD)))
            # PARTIAL and REVEALS_GAP deliberately move nothing: the
            # assumption survived, and something the model did not name is
            # what actually needs attention.
            changed.append((a, before, (a.confidence, a.status)))
        return changed

    def refuted(self):
        return [a for a in self.assumptions if a.status == REFUTED]

    def owed_regressions(self):
        """Assumptions an experiment settled that no test yet pins.

        The bridge from "we learned something" to "we cannot unlearn it".
        """
        return [a for a in self.assumptions
                if a.status in (CONFIRMED, REFUTED)]

    def by_status(self):
        counts = collections.Counter(a.status for a in self.assumptions)
        return collections.OrderedDict((s, counts[s]) for s in STATUSES
                                       if counts[s])

    @property
    def settled(self):
        return all(p.answered for p in self.predictions)

    def explain(self):
        out = ["%s" % self.name,
               "  hypothesis: %s" % self.hypothesis]
        gain, held = self.information_gain()
        out.append("  %d of %d held assumptions are testable by this run"
                   % (gain, held))
        for a in self.assumptions:
            mark = {HELD: " ", CONFIRMED: "+", REFUTED: "-"}[a.status]
            out.append("  %s [%-4s] %-22s %s"
                       % (mark, a.confidence, a.id, a.statement))
            if a.refuted_by:
                out.append("           refuted by: %s" % a.refuted_by)
        for p in self.predictions:
            state = p.outcome if p.answered else "unanswered"
            out.append("  predict %-12s %s" % (state, p.statement))
        for n in self.notes:
            out.append("  note    %s" % n)
        return "\n".join(out)

    def __repr__(self):
        gain, held = self.information_gain()
        return "Experiment(%s, %d assumption(s), %d/%d testable)" % (
            self.name, len(self.assumptions), gain, held)
