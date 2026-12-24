"""
srcsdk.core.population — which set of files a count is about.

    p = population.Population(named=1171, identified=631, readable=631,
                              editable=52, note="628 files are both; 540 more "
                                                "named .xmv are ASF and 3 are "
                                                "zero-byte, while 3 xobX files "
                                                "wear .old or .new")
    p.render("readable")     -> "631"
    p.sentence()          -> "1,171 named, 631 identified, 631 readable, ..."

**The example is `codecs.xmv`'s own declaration, copied from it, and that is
deliberate.** An earlier version of this docstring illustrated the class with
`codecs.m2v`'s figures written out by hand — and they went stale the same
week, because the harness that produced them was counting `.srcsdk/` and the
correction landed in the codec and not here. A second copy of a number is a
second copy that drifts; `DeclaredByCodecsTests` reads every codec's
`video_population()` and this example is one of them, so it can be checked
rather than trusted.

**A count with no layer is an open question wearing a number.** `codecs.m2v`
published *"2,418 corpus files; every one the export would produce is its own
source"* in one method and *"2,336 corpus files parse"* in the next, with
nothing relating them. Both were true. They are different sets — the 82 in
between are Sony's DNAS authentication module wearing a `.m2v` name — and a
reader met two denominators for one format in adjacent methods and could only
conclude one of them was stale. The same shape had already cost `codecs.psmf` a
correction (*"732 of 733"*), and cost this project a wrong sentence during the
video freeze, where the *dispatch* population was written down as the *name*
population because the two numbers arrived from the same run.

The four layers
---------------
Named after the question each answers, outermost first::

    named        the filesystem: files carrying an extension this format claims
    identified   the bytes: files this format's reader is dispatched to
    readable     the parser: files satisfying the reader's structural laws
    editable     the writer: files an operation in the contract acts on

**They are not a ladder, and assuming they were is the second defect.** The
bottom three nest by construction — a file must be dispatched before it can
parse, and parse before it can be written — so those are checked. `named` does
not: `codecs.xmv` declares **no extension at all** and claims on a tag, so it
identifies files a name would miss and misses files a name would claim. Where
the two differ the difference must be *stated*, because an unexplained gap is
the thing this module exists to stop.

Not a census
------------
Nothing here measures anything. `core.attestation` already answers *"what does
this extension turn out to hold?"* from a corpus walk, and `validate.corpus`
answers *"what parses?"*; this is the vocabulary those answers are published
in, so a codec cannot state a number without saying which set it counted. A
fifth store restating their measurements is the defect, not the fix.

`None` is `UNMEASURED` and is never `0`. *"Nobody has counted this"* and *"we
counted and found none"* are different facts, and collapsing them is how a
capability recorded absent stops being re-checked.

Stdlib-only. Imports nothing from this package.
"""
import collections

#: The four questions, outermost first. Closed on purpose: a closed set can be
#: enumerated and reported as incomplete.
LAYERS = ("named", "identified", "readable", "editable")

#: The layers that nest by construction, each inside the one before it. `named`
#: is deliberately absent — see the module docstring.
NESTED = ("identified", "readable", "editable")

#: What a layer counts, in one line, for a report that prints the vocabulary.
MEANING = {
    "named": "files carrying an extension this format claims",
    "identified": "files this format's reader is dispatched to, by content "
                  "or by name",
    "readable": "files that satisfy the reader's own structural laws",
    "editable": "files an operation in this format's contract will act on",
}


class PopulationError(Exception):
    """A count that cannot be true, or one whose layer was not stated."""


class Population(collections.namedtuple("Population", " ".join(LAYERS)
                                        + " note")):
    """How many files, at each of the four layers. `None` is UNMEASURED.

    Refuses to construct where the nested layers contradict each other, and
    where `named` and `identified` differ with nothing saying why.
    """

    __slots__ = ()

    def __new__(cls, named=None, identified=None, readable=None,
                editable=None, note=""):
        for layer, value in (("named", named), ("identified", identified),
                             ("readable", readable), ("editable", editable)):
            if value is None:
                continue
            if not isinstance(value, int) or isinstance(value, bool):
                raise PopulationError(
                    "%s is %r; a population is a count or None for "
                    "unmeasured" % (layer, value))
            if value < 0:
                raise PopulationError("%s is %d" % (layer, value))
        # **Only the bottom three nest.** Checking `named >= identified` here
        # would refuse every magic-claiming codec, which is most of the video
        # ones — and refusing a correct measurement is worse than the defect.
        for outer, inner in zip(NESTED, NESTED[1:]):
            a, b = locals()[outer], locals()[inner]
            if a is not None and b is not None and b > a:
                raise PopulationError(
                    "%d files are %s and %d are %s. A file must be %s before "
                    "it can be %s, so the second cannot exceed the first."
                    % (a, outer, b, inner, outer, inner))
        if (named is not None and identified is not None
                and named != identified and not note):
            raise PopulationError(
                "%d files carry the name and %d are identified. That is an "
                "ordinary thing to measure and an unexplained one to publish: "
                "say what the %d in the difference are."
                % (named, identified, abs(named - identified)))
        return super(Population, cls).__new__(cls, named, identified, readable,
                                              editable, note)

    # -- reading ------------------------------------------------------------
    def count(self, layer):
        if layer not in LAYERS:
            raise PopulationError(
                "%r is not a population layer; the four are %s"
                % (layer, ", ".join(LAYERS)))
        return getattr(self, layer)

    def render(self, layer):
        """`"2,336"`, or `"unmeasured"` — never a bare `0` standing in."""
        n = self.count(layer)
        return "unmeasured" if n is None else "{:,}".format(n)

    def measured(self):
        return tuple(l for l in LAYERS if self.count(l) is not None)

    def unmeasured(self):
        return tuple(l for l in LAYERS if self.count(l) is None)

    def refused(self):
        """`identified - readable`: dispatched here and refused. `None` if
        either end is unmeasured."""
        if self.identified is None or self.readable is None:
            return None
        return self.identified - self.readable

    def sentence(self):
        """One line naming every layer that was counted, and the note."""
        parts = ["%s %s" % (self.render(l), l) for l in self.measured()]
        if not parts:
            return "no population of this format has been counted"
        out = ", ".join(parts)
        missing = self.unmeasured()
        if missing:
            out += " (%s unmeasured)" % ", ".join(missing)
        return out + ((" -- " + self.note) if self.note else "")

    def table(self):
        """`[(layer, rendered, meaning)]` — for a report printing all four."""
        return [(l, self.render(l), MEANING[l]) for l in LAYERS]


#: A population nobody has counted. Distinct from every count being zero.
UNCOUNTED = Population()
