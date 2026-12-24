"""
srcsdk.model.maturity — how far is each asset kind, along each axis, and what
measured it?

    from srcsdk.model import maturity
    for row in maturity.matrix():
        print(row.kind.id, row.score("blender"))

**A score with no denominator is an opinion with a number attached.** This
project has been misled three times by a judgment recorded without the
measurement that justified it, and the last instance was inside the *generated*
maturity report itself: `Cross-platform support` printed

    len({p for k in kinds for p in ()}) or 3

which is `set() or 3`, i.e. the literal **3**, wearing a comprehension so it
would read as derived. Nothing in the document said so. That is the failure
this module exists to make structurally impossible: a `Score` cannot be
constructed without a denominator and the name of what produced it.

Three states, not two
---------------------
`MEASURED` carries `value / of`. `UNMEASURED` carries neither and is **not
zero** — "nobody has looked" and "we looked and found none" are different
facts, and a report that renders them alike is how a blocker becomes invisible.
`NOT_APPLICABLE` is for an axis a kind cannot have: a disc image has no Blender
projection and never will, and scoring it 0 would drag an average toward a
conclusion nobody holds.

The dimensions are the questions a person actually asks
-------------------------------------------------------
    reverse-engineering  can the bytes be read at all?
    understanding        does anything name what the fields MEAN?
    explorer             can a user open it in the GUI?
    blender              can a user get it into a 3D editor?
    editing              can a change be expressed?
    validation           can the SDK say whether a file is well formed?
    round-trip           does it come back byte-identical?
    console              has the result run on hardware?

`console` is `UNMEASURED` for every kind and this module will not compute it.
Booting is an observation about the world; only an observation may change it,
and `tools.authoring` holds that claim already.

Nothing here is declared
------------------------
Every value is a join over `core.assetkind`, `core.worldobject`,
`codecs.base.registry()` and `tools.assetexport`. Adding a codec, a semantic
object or a projection moves these numbers with no edit to this file — which
is the only way a maturity report stays true for longer than the afternoon it
was written.

Stdlib-only.
"""
import collections

from ..core import assetkind, worldobject


#: A score's state. `UNMEASURED` is not a low score.
MEASURED = "measured"
UNMEASURED = "unmeasured"
NOT_APPLICABLE = "n/a"

#: The axes, ordered as a person walks them: read the bytes, understand them,
#: see them, edit them, prove them, run them.
DIMENSIONS = ("reverse-engineering", "understanding", "explorer", "blender",
              "editing", "validation", "round-trip", "console")

#: What each axis asks, for the report's column header.
QUESTION = {
    "reverse-engineering": "can the bytes be read at all?",
    "understanding": "does anything name what the fields mean?",
    "explorer": "can a user open it in the GUI?",
    "blender": "can a user get it into a 3D editor?",
    "editing": "can a change be expressed?",
    "validation": "can the SDK judge a file well formed?",
    "round-trip": "does it come back byte-identical?",
    "console": "has the result run on hardware?",
}


class Score(object):
    """One cell. Refuses to exist without a denominator and a basis.

    `basis` names the code that produced the number, so a reader can check it
    rather than trust it. A `Score` whose basis is prose is a judgment, and
    the constructor rejects an empty one.
    """

    __slots__ = ("state", "value", "of", "basis", "note")

    def __init__(self, state, value=None, of=None, basis="", note=""):
        if state == MEASURED:
            if of is None or value is None:
                raise ValueError("a measured score needs value and of")
            if of < 0 or value < 0 or value > of:
                raise ValueError("%r/%r is not a fraction" % (value, of))
        if not basis:
            raise ValueError("a score must name what measured it")
        self.state = state
        self.value = value
        self.of = of
        self.basis = basis
        self.note = note

    @property
    def fraction(self):
        """`0.0..1.0`, or None when nothing was measured.

        None rather than 0.0 deliberately: a caller averaging these must be
        forced to decide what to do about ignorance rather than have it
        silently counted as failure.
        """
        if self.state != MEASURED or not self.of:
            return None
        return float(self.value) / self.of

    def bar(self, width=10):
        """`██████░░░░`, or a word when there is nothing to draw."""
        f = self.fraction
        if f is None:
            return ("-" * width if self.state == NOT_APPLICABLE
                    else "?" * width)
        filled = int(round(f * width))
        return "█" * filled + "░" * (width - filled)

    def __repr__(self):
        if self.state != MEASURED:
            return "<Score %s>" % self.state
        return "<Score %d/%d>" % (self.value, self.of)


def _unmeasured(basis, note=""):
    return Score(UNMEASURED, basis=basis, note=note)


def _na(basis, note=""):
    return Score(NOT_APPLICABLE, basis=basis, note=note)


class KindMaturity(object):
    """Every dimension for one asset kind, derived on construction."""

    __slots__ = ("kind", "scores")

    def __init__(self, kind, scores):
        self.kind = kind
        self.scores = scores

    def score(self, dimension):
        return self.scores[dimension]

    def measured(self):
        return [d for d in DIMENSIONS
                if self.scores[d].state == MEASURED]

    def weakest(self):
        """The lowest measured dimension, or None if nothing is measured.

        Ties break on `DIMENSIONS` order, which walks from reading toward
        running — so the earliest stage wins, and that is the one to work on.
        """
        best = None
        for d in DIMENSIONS:
            f = self.scores[d].fraction
            if f is None:
                continue
            if best is None or f < best[1]:
                best = (d, f)
        return best[0] if best else None

    def __repr__(self):
        return "<KindMaturity %s>" % self.kind.id


# ---------------------------------------------------------------------------
# The derivations. One function per axis, each naming its own source.
# ---------------------------------------------------------------------------
def _codec_objects(kind):
    """`assetkind.codecs()` returns *names*; this resolves them.

    Names travel across a module boundary without importing the registry,
    which is why the kind stores them that way. Every consumer here needs the
    object, so the lookup happens once, in one place.
    """
    from ..codecs import base as codec_base
    from .. import codecs                                    # noqa: F401
    return [c for c in (codec_base.get_codec(n) for n in kind.codecs())
            if c is not None]


def _objects_of(kind):
    """The world objects this kind claims, by id."""
    by_id = {o.id: o for o in worldobject.objects()}
    return [by_id[i] for i in kind.object_ids if i in by_id]


def _reverse_engineering(kind):
    """Root extensions with something that decodes them.

    The kind's own `decoders()` — codecs plus the readers that live outside
    the codec contract, which is why the executable does not read as opaque.
    """
    roots = [e.lower() for e in kind.root]
    if not roots:
        return _unmeasured("`assetkind.root` is empty for this kind")
    claimed = set()
    for codec in _codec_objects(kind):
        claimed.update(e.lower() for e in codec.ext)
    covered = sum(1 for e in roots if e in claimed) + \
        (len(roots) if kind.readers and not kind.codecs() else 0)
    covered = min(covered, len(roots))
    return Score(MEASURED, covered, len(roots),
                 basis="`assetkind.decoders()` against `assetkind.root`",
                 note="%d decoder(s)" % len(kind.decoders()))


def _understanding(kind):
    """World objects claimed by this kind whose decoder is complete.

    A kind claiming *no* objects scores 0 of 1 rather than `UNMEASURED`: the
    absence has been looked for and found, and it is the single largest gap in
    the SDK (`T121`). Reporting it as unmeasured would hide it.
    """
    objs = _objects_of(kind)
    if not objs:
        return Score(MEASURED, 0, 1,
                     basis="`assetkind.object_ids` joined to "
                           "`worldobject.objects()`",
                     note="no semantic object names what this kind is made of")
    complete = sum(1 for o in objs if o.decoder == "complete")
    return Score(MEASURED, complete, len(objs),
                 basis="`worldobject.decoder == 'complete'`",
                 note="%d object(s) modelled" % len(objs))


def _explorer(kind):
    """Codecs that show a user the *content*, not a hex dump.

    **Not "does a codec claim it".** The first version of this axis measured
    root extensions against the registry, which is what `reverse-engineering`
    already measures — and the two agreed on 13 of 13 kinds. A dimension that
    never disagrees with another is not a dimension, it is a second printing of
    one, and the whole point of this matrix is to tell axes apart.

    So this asks what the Explorer actually needs in order to render something:
    a structure tree **and** at least one preview track. A codec with an
    outline and no previews gives a navigable tree of offsets, which is real
    and is not the same as seeing the asset.
    """
    from ..codecs import base as codec_base
    codecs_ = _codec_objects(kind)
    if not codecs_:
        if kind.readers:
            # Read outside the codec contract — `bin.container` opens the
            # executable and the Workbench renders it. Reachability is the
            # question, not which layer answered it.
            return Score(MEASURED, 1, 1,
                         basis="`assetkind.readers` (outside the codec "
                               "registry)",
                         note=", ".join(kind.readers))
        return Score(MEASURED, 0, 1,
                     basis="`codecs.base.registry()`",
                     note="no codec claims this kind, so it shows as hex")
    viewable = sum(1 for c in codecs_
                   if type(c).outline is not codec_base.Codec.outline
                   and type(c).previews is not codec_base.Codec.previews)
    return Score(MEASURED, viewable, len(codecs_),
                 basis="`outline()` and `previews()` both overridden",
                 note="%d of %d codecs render content rather than structure "
                      "alone" % (viewable, len(codecs_)))


def _blender(kind):
    """Does this kind reach a 3D editor, and by which route?

    Three outcomes and they are not a scale: it has its own projection, it is
    carried inside another kind's bundle (`VIA`), or it is unprojected with a
    named blocker. Carried scores full — a crash junction genuinely arrives in
    Blender -- because the question is whether a user can get it there.
    """
    from ..tools import assetexport
    if kind.id in assetexport.PROJECTIONS:
        return Score(MEASURED, 1, 1,
                     basis="`assetexport.PROJECTIONS`",
                     note="its own projection")
    if kind.id in assetexport.VIA:
        host, why = assetexport.VIA[kind.id]
        return Score(MEASURED, 1, 1, basis="`assetexport.VIA`",
                     note="carried in the %s bundle -- %s" % (host, why))
    blocked = assetexport.unprojected()
    return Score(MEASURED, 0, 1, basis="`assetexport.unprojected()`",
                 note=blocked.get(kind.id, "no projection registered"))


def _editing(kind):
    """World objects this kind claims that have an encoder.

    The same 0-of-1 rule as `understanding`, and for the same reason: a kind
    with nothing to write is not unmeasured, it is unwritable.
    """
    objs = _objects_of(kind)
    if not objs:
        return Score(MEASURED, 0, 1,
                     basis="`worldobject.writable`",
                     note="nothing models this kind, so nothing can write it")
    return Score(MEASURED, sum(1 for o in objs if o.writable), len(objs),
                 basis="`worldobject.writable`")


def _validation(kind):
    """Codecs for this kind that declare invariants.

    Asked of the class: a codec inheriting the base `validate` emits
    `NO_VALIDATOR` and is not validating anything, which the matrix used to
    render identically to a clean pass.
    """
    codecs_ = _codec_objects(kind)
    if not codecs_:
        return _unmeasured("no codec claims this kind's root extensions",
                           note="%d reader(s) outside the codec contract"
                                % len(kind.readers) if kind.readers else "")
    from ..codecs import base as codec_base
    declared = sum(1 for c in codecs_
                   if type(c).validate is not codec_base.Codec.validate)
    return Score(MEASURED, declared, len(codecs_),
                 basis="`type(codec).validate` overridden")


def _round_trip(kind):
    """Codecs with a proven byte-exact round trip.

    `round_trip_proven` is the codec's own gate on `build()`, so this counts
    write paths the SDK will actually take — not formats it merely reads.
    """
    codecs_ = _codec_objects(kind)
    if not codecs_:
        return _unmeasured("no codec claims this kind's root extensions")
    proven = sum(1 for c in codecs_
                 if getattr(c, "round_trip_proven", False))
    return Score(MEASURED, proven, len(codecs_),
                 basis="`codec.round_trip_proven`")


def _console(kind):
    """Always `UNMEASURED`, deliberately and permanently.

    Nothing this pipeline produces has been run on hardware or in an emulator.
    A number here would be the single most misleading figure the SDK could
    print, so this function computes nothing and says so.
    """
    return _unmeasured("nothing measures this; booting is an observation "
                       "about the world",
                       note="`tools.authoring` reports PCSX2 boot as UNKNOWN "
                            "and a test asserts it stays UNKNOWN")


DERIVATIONS = collections.OrderedDict([
    ("reverse-engineering", _reverse_engineering),
    ("understanding", _understanding),
    ("explorer", _explorer),
    ("blender", _blender),
    ("editing", _editing),
    ("validation", _validation),
    ("round-trip", _round_trip),
    ("console", _console),
])


# ---------------------------------------------------------------------------
# Queries
# ---------------------------------------------------------------------------
def for_kind(kind):
    if not hasattr(kind, "id"):
        kind = assetkind.get(kind)
    return KindMaturity(kind, collections.OrderedDict(
        (d, fn(kind)) for d, fn in DERIVATIONS.items()))


def matrix():
    """Every kind, every dimension. The SDK's completeness picture."""
    return [for_kind(k) for k in assetkind.kinds()]


def by_dimension():
    """`{dimension: [(kind_id, Score)]}` — the matrix read down its columns.

    The useful direction for planning: it answers "which kinds are blocked on
    the same thing?", which is what decides whether a project unlocks one kind
    or six.
    """
    rows = matrix()
    return collections.OrderedDict(
        (d, [(r.kind.id, r.score(d)) for r in rows]) for d in DIMENSIONS)


def totals():
    """`{dimension: (value, of, unmeasured_kinds)}` summed across kinds.

    The third element is the honesty budget: a dimension summed over ten kinds
    where three were never measured is not a fraction of ten.
    """
    out = collections.OrderedDict()
    for dim, cells in by_dimension().items():
        value = sum(s.value for _, s in cells if s.state == MEASURED)
        of = sum(s.of for _, s in cells if s.state == MEASURED)
        unmeasured = sum(1 for _, s in cells if s.state == UNMEASURED)
        out[dim] = (value, of, unmeasured)
    return out


def blocked_on(dimension):
    """Kinds scoring zero on this axis, with the reason each gives.

    The planning query. `blocked_on('understanding')` is the argument for T121
    stated as data rather than as prose.
    """
    return collections.OrderedDict(
        (kid, s.note or s.basis)
        for kid, s in by_dimension()[dimension]
        if s.fraction == 0.0)


def summary():
    rows = matrix()
    return collections.OrderedDict([
        ("kinds", len(rows)),
        ("dimensions", len(DIMENSIONS)),
        ("cells", len(rows) * len(DIMENSIONS)),
        ("measured", sum(len(r.measured()) for r in rows)),
        ("unmeasured", sum(1 for r in rows for d in DIMENSIONS
                           if r.score(d).state == UNMEASURED)),
    ])
