r"""
srcsdk.model.assetcapability — what the SDK can do with **one file**, per stage
and per field category.

    cap = tra.capability(lib)
    cap.reached          # 5 of 8
    cap.stage(EXPORT)    # Answer(ok=True, why="...")
    cap.category("placement")

Why this is not `model.ladder`
------------------------------
`model.ladder` grades a **codec**, and that is the right subject for *"can this
SDK write a `.pss`?"*. It is the wrong subject for every question a modder
actually asks, because a codec spans variants: `codecs.tra` reads Burnout 2 PS2
byte-exactly, reads Xbox without geometry, refuses Burnout 2 GameCube, reads
Burnout 1 PS2 through a completely different header and refuses Burnout 1
GameCube. One rung cannot say that, and a single `round_trip_proven` flag told a
GameCube user their file was editable.

This is the per-**file** answer. It stores nothing and derives nothing on its
own — a codec fills it in from its own measurements, exactly as `model.ladder`
defers to the module that owns each fact.

Why the stages are these stages
-------------------------------
They are the questions a user asks in the order they ask them, and each one can
genuinely be the first `no`:

===========  ===========================================================
IMPORT       a codec claims these bytes at all
DECODE       the header reads
INSPECT      the per-item records read — the thing the file is *for*
PROJECT      those records become geometry, placements and a scene
EDIT         some modeled field can be changed
EXPORT       a writer will emit the result
ROUND_TRIP   emitting an unedited file reproduces it byte for byte
RUNTIME      the engine has loaded something this SDK wrote
===========  ===========================================================

`INSPECT` and `PROJECT` are deliberately apart: Burnout 2's Xbox traffic library
decodes all 26 records and yields **no meshes**, because its render payload is a
vertex+index buffer rather than a DMA chain. Collapsing them would either claim
geometry it does not have or hide 26 records it does.

`ROUND_TRIP` and `EXPORT` are apart for the reason `codecs.psswrite` had to
learn: a writer that returns its input passes an identity test and is not a
writer. `EXPORT` says something will be emitted; `ROUND_TRIP` says it was
measured against the corpus.

**`RUNTIME` is declared, never derived, and it is false everywhere an
observation has not been filed.** No static analysis proves a file ran, so
nothing in this repository may set it from a measurement — the same rule
`model.ladder` applies to its own runtime rungs. One observation exists
(`codecs.bgv`, T409 / RC-T7, 2026-09-11) and it reaches the stage only for
the population it was made on — a file the writer can emit, of the version
and platform that was loaded — because `REQUIRES` says an engine can only
have loaded something the SDK could write, and `problems()` reported 3,805 of
7,039 corpus vehicles contradicting that while the reach was unconditional
(measured 2026-09-12). It is a stage rather than a footnote because a matrix
whose last column is missing reads as a matrix that does not know the question.

Categories
----------
A stage answers for the file; a **category** answers for one kind of content in
it — `placement`, `glass`, `bounds`. They exist because "editable" is not one
fact: a Burnout 2 PS2 traffic library can move a flying piece and cannot touch
its tags, and a user who is told "editable" and then refused has learned the
rule by bumping into it, which is the defect `enabled implies appliable` names.

Every category carries a **kind** saying *why* it is not writable, because the
four have four different prices and collapsing them hides the cheap one:

  * ``AUTHORED``   -- modeled and writable. The authoring surface.
  * ``DERIVED``    -- computed from something else; repaired, never authored.
  * ``STRUCTURAL`` — a count or a pointer; changing it needs a relayout.
  * ``RUNTIME_ONLY`` — the engine writes it; authoring it ships invented state.
  * ``UNREAD``     -- nobody has modeled it, so it is carried verbatim.
  * ``ABSENT``     -- this variant does not have it at all.

`ABSENT` is not a gap. Generation 0's traffic library has no glass opacity
because a Generation 0 traffic slot is an `RpClump` and carries no such field;
reporting that as `UNREAD` would book research for a field that does not exist.

Stdlib-only.
"""
import collections

# ---- stages -----------------------------------------------------------------
IMPORT = "IMPORT"
DECODE = "DECODE"
INSPECT = "INSPECT"
PROJECT = "PROJECT"
EDIT = "EDIT"
EXPORT = "EXPORT"
ROUND_TRIP = "ROUND_TRIP"
RUNTIME = "RUNTIME"

#: Display order, which is the order a user meets them in.
STAGES = (IMPORT, DECODE, INSPECT, PROJECT, EDIT, EXPORT, ROUND_TRIP, RUNTIME)

#: What each stage genuinely needs before it can be true. **A graph, not a
#: ladder**, and the corpus is what forced that.
#:
#: Two measured counterexamples killed the line:
#:
#:   * Burnout 2's **Xbox** traffic library decodes every record, changes every
#:     property and re-emits byte-exactly while producing **no geometry at
#:     all** — its render payload is a vertex+index buffer rather than a DMA
#:     chain. A ladder with PROJECT below EDIT reported *"EDIT passes but
#:     PROJECT before it does not"* about three files that edit perfectly well.
#:   * Burnout 1's **PS2** library is the mirror image: it projects 135 meshes
#:     and has **no authored property at all**, because a Generation 0 slot is
#:     an `RpClump` pointer. It still exports, and byte-exactly.
#:
#: So seeing an asset, changing it, and writing it back are three capabilities
#: that each need the records read and do not need each other.
REQUIRES = collections.OrderedDict([
    (IMPORT, None),
    (DECODE, IMPORT),
    (INSPECT, DECODE),
    (PROJECT, INSPECT),
    (EDIT, INSPECT),
    (EXPORT, INSPECT),
    (ROUND_TRIP, EXPORT),
    # An engine can only have loaded something the SDK could write.
    (RUNTIME, EXPORT),
])

#: What each stage means, in a sentence a modder can read. The Explorer renders
#: these; nothing restates them, so there is one wording to keep true.
STAGE_MEANING = collections.OrderedDict([
    (IMPORT, "the SDK recognises these bytes"),
    (DECODE, "the file's header reads"),
    (INSPECT, "the items inside it read, and you can look at their properties"),
    (PROJECT, "those items become geometry you can see and export"),
    (EDIT, "at least one property can be changed"),
    (EXPORT, "the SDK will write the file back out"),
    (ROUND_TRIP, "writing it back unchanged reproduces it byte for byte"),
    (RUNTIME, "something the SDK wrote has been loaded by the game"),
])

# ---- why a category is not writable -----------------------------------------
AUTHORED = "authored"
DERIVED = "derived"
STRUCTURAL = "structural"
RUNTIME_ONLY = "runtime-only"
UNREAD = "unread"
ABSENT = "absent"

KINDS = (AUTHORED, DERIVED, STRUCTURAL, RUNTIME_ONLY, UNREAD, ABSENT)

#: What each kind means for the person holding the file, and **what would
#: change it**. A reason with no next step is a reason a user cannot act on.
KIND_MEANING = collections.OrderedDict([
    (AUTHORED, ("you can change this", "")),
    (DERIVED, ("the SDK recomputes this from what you change",
               "it is not edited directly because two sources for one value "
               "drift")),
    (STRUCTURAL, ("this is a count or a pointer and changing it would move "
                  "every byte after it",
                  "it needs a relayout of the whole file")),
    (RUNTIME_ONLY, ("the game fills this in when it loads",
                    "writing it would ship state the exporter never produced")),
    (UNREAD, ("the SDK has not modelled this, so it is copied through "
              "untouched",
              "it needs somebody to read the field")),
    (ABSENT, ("this variant of the format does not have this at all",
              "nothing is missing -- there is nothing to read")),
])

#: `ok` is what the Explorer gates on; `why` is what it prints when `ok` is
#: false. A false answer with an empty `why` is a bug and `Capability.problems`
#: reports it, because *"unsupported"* with no reason is the state this whole
#: module exists to abolish.
Answer = collections.namedtuple("Answer", "ok why")

#: One kind of content: `name` is the user's word for it, `kind` is why it is
#: or is not writable, `detail` is the specific thing.
Category = collections.namedtuple("Category", "name kind detail")


class Capability(object):
    """What this SDK can do with one file. Built by a codec, read by surfaces.

    Nothing here measures anything. A codec constructs one and fills it from
    what it has already established about *these bytes*, which keeps the
    measurement with its owner and lets a surface treat every format alike.
    """

    __slots__ = ("format", "variant", "title", "platform", "revision",
                 "_stages", "_categories", "notes")

    def __init__(self, format, variant, title="", platform="", revision=None):
        #: The codec's name — `"tra"`, `"bgv"`.
        self.format = format
        #: The variant key this answer is *about*. Never a platform on its own:
        #: Burnout 1 PS2 and Burnout 2 PS2 are both `ps2` and are two formats.
        self.variant = variant
        self.title = title
        self.platform = platform
        #: The revision the file declares, or None when it declares none --
        #: which is itself a fact worth carrying, because it is why a
        #: structural test had to decide.
        self.revision = revision
        self._stages = collections.OrderedDict(
            (s, Answer(False, "")) for s in STAGES)
        self._categories = collections.OrderedDict()
        self.notes = []

    # -- building ------------------------------------------------------------
    def reach(self, stage, ok, why=""):
        """Record one stage. Returns self so a codec can chain."""
        if stage not in self._stages:
            raise KeyError("%s is not a stage; stages are %s"
                           % (stage, ", ".join(STAGES)))
        self._stages[stage] = Answer(bool(ok), why)
        return self

    def declare(self, name, kind, detail=""):
        """Record one content category."""
        if kind not in KINDS:
            raise KeyError("%s is not a category kind; kinds are %s"
                           % (kind, ", ".join(KINDS)))
        self._categories[name] = Category(name, kind, detail)
        return self

    def note(self, text):
        self.notes.append(text)
        return self

    # -- reading -------------------------------------------------------------
    @property
    def stages(self):
        """`[(stage, Answer)]` in order."""
        return list(self._stages.items())

    def stage(self, name):
        return self._stages[name]

    def ok(self, name):
        return self._stages[name].ok

    @property
    def categories(self):
        return list(self._categories.values())

    def category(self, name):
        return self._categories.get(name)

    def by_kind(self, kind):
        return [c for c in self._categories.values() if c.kind == kind]

    @property
    def authorable(self):
        """The categories a user may actually change. The authoring surface."""
        return self.by_kind(AUTHORED)

    def supported(self, name):
        """Are this stage's prerequisites all true?

        A stage whose prerequisite failed is false *for an inherited reason*,
        and telling that apart from a stage that could have been true and is
        not is the difference between "your file cannot be read" and "your file
        reads and this part is not built yet".
        """
        need = REQUIRES.get(name)
        while need is not None:
            if not self._stages[need].ok:
                return False
            need = REQUIRES.get(need)
        return True

    @property
    def reached(self):
        """How many stages are true. Counted, not a prefix.

        A prefix would need a line, and these are a graph — see `REQUIRES`. A
        variant with no geometry is not thereby stalled, so counting the trues
        is the honest summary and the graph is what stops it flattering: a
        stage cannot be true unless its prerequisites are, and `problems()`
        fails the build if a codec says otherwise.
        """
        return sum(1 for a in self._stages.values() if a.ok)

    @property
    def stopped_at(self):
        """The first stage that is false **and could have been true**.

        Never an inherited failure: if the records did not read, the answer is
        `INSPECT`, not `ROUND_TRIP`. That is the stage whose reason a surface
        should show.
        """
        for name in STAGES:
            if not self._stages[name].ok and self.supported(name):
                return name
        return None

    @property
    def why(self):
        """The reason for the first `no` — the sentence a surface shows."""
        stop = self.stopped_at
        return self._stages[stop].why if stop else ""

    def problems(self):
        """Contradictions in this answer. Empty is the healthy result.

        These are not measurements; they are ways a codec can fill this in
        incoherently, and each has bitten this project in some other module:

          * a `no` with no reason is *"unsupported"* with nothing to act on;
          * a later stage passing after an earlier one failed means the two
            were derived from different things;
          * claiming EDIT with nothing `AUTHORED` is a button that refuses,
            which is the *enabled implies appliable* defect exactly.
        """
        out = []
        # **Only a stage that could have been true must explain itself.** A
        # stage whose prerequisite failed is false for an inherited reason, and
        # demanding a sentence from each would make a codec restate one fact
        # five times — which is how five copies of a fact come to disagree.
        for name in STAGES:
            answer = self._stages[name]
            if answer.ok or not self.supported(name) or answer.why:
                continue
            out.append("%s is false, could have been true, and gives no reason"
                       % name)
        for name, need in REQUIRES.items():
            if need and self._stages[name].ok and not self._stages[need].ok:
                out.append("%s is true but %s, which it needs, is not"
                           % (name, need))
        if self.ok(EDIT) and not self.authorable:
            out.append("EDIT is true and no category is authored, so every "
                       "edit would be refused")
        if self.ok(ROUND_TRIP) and not self.ok(EXPORT):
            out.append("ROUND_TRIP is true without EXPORT")
        return out

    def summary(self):
        """`STAGE=yes/no ...` — one line, for a report or a field."""
        return " ".join("%s=%s" % (n, "yes" if a.ok else "no")
                        for n, a in self._stages.items())

    def __repr__(self):
        return "<Capability %s/%s %d/%d>" % (self.format, self.variant,
                                             self.reached, len(STAGES))


def matrix(caps, columns=STAGES):
    """`[[header], [row], ...]` for a set of capabilities. Presentation-free.

    Returns rows of strings so a Markdown writer, a GUI table and a test can
    all render the same answer without any of them deciding what it is.
    """
    head = ["Variant"] + [c.replace("_", "-").title() for c in columns] + \
           ["Reason / notes"]
    rows = [head]
    for cap in caps:
        row = [cap.variant]
        for col in columns:
            row.append("yes" if cap.ok(col) else "no")
        row.append(cap.why or "")
        rows.append(row)
    return rows
