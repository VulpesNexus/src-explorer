"""
srcsdk.core.semantic — the authoring objects that existed before the compiler
fragmented them.

`core.ecology` says which *concept* a format projects. `core.worldcompiler` says
which *stage* produced it. Neither answers the question this module exists for:

    *Which runtime files were one thing before the build system split them?*

`.sgd` and `.sid` are the demonstration. They are two files, one per track
segment, and they were never two things: one program emitted both from one
LightWave scene, one holds records and the other holds those records' names, and
their counts agree to the unit on 159 of 159 file pairs. Treating them as two
formats is an artifact of how the compiler wrote its output.

The danger, and the bar
-----------------------
The failure mode of this idea is obvious and seductive: **merge anything that
looks related.** A `Car1.bgv` sits beside `Car1.hwd`, `Car1.hdt`, `Car1.hsm` and
five more, and it is tempting to call that a Vehicle. Measured, it is a
*directory convention*: `.bgv` shares a stem with **eight** different formats
produced by **different pipeline stages**, which is what a naming scheme looks
like, not what a compilation unit looks like.

So a merge requires **two independent kinds of evidence**, at least one of them
`MEASURED`, and the module refuses to construct an object that does not have
them. Candidates below the bar are recorded as `REFUSED` with the reason — a
refusal is a finding and deleting it would invite the same wrong merge later.

The discriminator that does most of the work is **exclusivity**. `.sid` pairs
with `.sgd` and with nothing else, 159 times. `.rcx` pairs with `.rcf` and
nothing else, 158 times. `.bgv` pairs with eight things. A concentrated partner
distribution is the signature of one tool writing two files; a diffuse one is
the signature of a folder.

What a semantic object is not
-----------------------------
**Not a container for everything about a subject.** A `.rcx` *names* its skin,
and the skin lives in a shared `.dic` that several cars reference. That is a
reference, not a part, and `Part.kind` keeps them separate — `COMPOSED` for
what the object is made of, `REFERENCED` for what it points at. Collapsing the
two would make a Vehicle own a texture dictionary it shares with twenty other
vehicles.

Stdlib-only. No I/O.
"""
import collections

from .ignorance import Claim, Grade, claim


class Basis(object):
    """Kinds of evidence that two formats were one authoring object.

    Independent in the sense that matters: each could hold while the others
    fail, so agreement between two of them is not one fact counted twice.
    """

    #: Files pair by filename stem, and the partner distribution is
    #: **concentrated** — measured with `validate.ecology.partners`.
    EXCLUSIVE_STEM = "exclusive-stem"

    #: A count in one file equals a count in the other, across the corpus.
    COUNT_PARITY = "count-parity"

    #: One reconstructed compiler stage emits both.
    SINGLE_PRODUCER = "single-producer"

    #: Each holds what the other lacks, and neither is complete alone.
    COMPLEMENTARY = "complementary"

    #: One is physically embedded in the other.
    EMBEDDING = "embedding"

    #: One file names the other by content, not by path.
    NAME_REFERENCE = "name-reference"

    #: One code site loads both.
    EXECUTABLE_PAIRING = "executable-pairing"

    #: The pairing holds on more than one console.
    CROSS_PLATFORM = "cross-platform"

    ALL = frozenset((EXCLUSIVE_STEM, COUNT_PARITY, SINGLE_PRODUCER,
                     COMPLEMENTARY, EMBEDDING, NAME_REFERENCE,
                     EXECUTABLE_PAIRING, CROSS_PLATFORM))


class Kind(object):
    """How tightly the parts are bound.

    `COMPILATION_UNIT` is the strong claim: one stage emitted every part, so
    the object is what that stage consumed. `AGGREGATE` is weaker and still
    real: the parts share an identity but come from *different* stages, so the
    object existed in somebody's head and in a directory, not in one tool's
    output. Conflating them would let a folder masquerade as a build artifact.
    """

    COMPILATION_UNIT = "compilation-unit"
    AGGREGATE = "aggregate"

    ALL = frozenset((COMPILATION_UNIT, AGGREGATE))


class Status(object):
    EXISTS = "exists"          # the SDK models it today
    PARTIAL = "partial"        # some parts modeled, some not
    FRAGMENTED = "fragmented"  # no model; the formats stand separate
    REFUSED = "refused"        # proposed and rejected on the evidence

    ALL = frozenset((EXISTS, PARTIAL, FRAGMENTED, REFUSED))


class Role(object):
    """What a format contributes to the object."""

    RECORDS = "records"            # the data itself
    NAMES = "names"                # identifiers the runtime discarded
    GEOMETRY = "geometry"
    APPEARANCE = "appearance"
    SOUND = "sound"
    INDEX = "index"                # a table of contents over another part
    DETAIL_LEVEL = "detail-level"
    PROVENANCE = "provenance"      # where it came from

    ALL = frozenset((RECORDS, NAMES, GEOMETRY, APPEARANCE, SOUND, INDEX,
                     DETAIL_LEVEL, PROVENANCE))


#: One format's membership. `kind` separates what the object *is made of* from
#: what it *points at*.
COMPOSED = "composed"
REFERENCED = "referenced"

Part = collections.namedtuple("Part", "fmt role kind note")


def part(fmt, role, kind=COMPOSED, note=""):
    if role not in Role.ALL:
        raise ValueError("bad role %r" % (role,))
    if kind not in (COMPOSED, REFERENCED):
        raise ValueError("bad part kind %r" % (kind,))
    return Part(fmt, role, kind, note)


class SemanticObject(object):
    """One authoring object, and the evidence that it was one."""

    def __init__(self, oid, name, what, parts, basis, kind, status,
                 titles=(), claims=(), falsifications=(), unknowns=(),
                 stages=(), note=""):
        self.id = oid
        self.name = name
        #: What the object *was*, in the terms whoever authored it would use.
        self.what = what
        self.parts = tuple(parts)
        self.basis = tuple(basis)
        self.kind = kind
        self.status = status
        self.titles = tuple(titles)
        self.claims = tuple(claims)
        self.falsifications = tuple(falsifications)
        self.unknowns = tuple(unknowns)
        #: Compiler stages that create it. Phase II's rule: no semantic object
        #: exists outside the compiler graph.
        self.stages = tuple(stages)
        self.note = note

        for b in self.basis:
            if b not in Basis.ALL:
                raise ValueError("%s: bad basis %r" % (oid, b))
        if kind not in Kind.ALL:
            raise ValueError("%s: bad kind %r" % (oid, kind))
        if status not in Status.ALL:
            raise ValueError("%s: bad status %r" % (oid, status))
        if status != Status.REFUSED:
            if len(set(self.basis)) < 2:
                raise ValueError(
                    "%s: a merge needs **two independent kinds of evidence**; "
                    "this has %d. Record it as REFUSED instead of asserting it."
                    % (oid, len(set(self.basis))))
            if not any(c.grade == Grade.MEASURED for c in self.claims):
                raise ValueError(
                    "%s: a merge needs at least one MEASURED claim" % oid)
            if not self.stages:
                raise ValueError(
                    "%s: no semantic object may exist outside the compiler "
                    "graph -- name the stage(s) that create it" % oid)

    @property
    def composed(self):
        return tuple(p for p in self.parts if p.kind == COMPOSED)

    @property
    def referenced(self):
        return tuple(p for p in self.parts if p.kind == REFERENCED)

    @property
    def formats(self):
        return tuple(sorted({p.fmt for p in self.parts}))

    def __repr__(self):
        return "<SemanticObject %s>" % self.id


def _f(attempt, result):
    return (attempt, result)


# ---------------------------------------------------------------------------
# The objects.
# ---------------------------------------------------------------------------

_OBJECTS = [

    SemanticObject(
        "track-segment", "Track Segment",
        "One streamable piece of a track, as a designer built it: a stretch of "
        "road with its lanes, triggers, checkpoints, hotspots, traffic lights "
        "and the LightWave objects they were placed on.",
        parts=[
            part(".sgd", Role.RECORDS,
                 note="typed fixed-stride blocks, 12 record kinds"),
            part(".sid", Role.NAMES,
                 note="one 32-byte slot per authored object, plus the source path"),
        ],
        basis=[Basis.EXCLUSIVE_STEM, Basis.COUNT_PARITY, Basis.SINGLE_PRODUCER,
               Basis.COMPLEMENTARY],
        kind=Kind.COMPILATION_UNIT, status=Status.FRAGMENTED,
        titles=["Burnout 1"], stages=["export-logical"],
        claims=[
            claim("`.sid` pairs with `.sgd` **159 times and with nothing "
                  "else** -- the partner distribution is completely "
                  "concentrated", support="validate.ecology.partners"),
            claim("`.sid`'s `Node` count equals `.sgd`'s header count slot 1 on "
                  "**159 of 159** pairs", support="sid_vs_sgd.py"),
            claim("`.sgd` contains **no** human name and `.sid` contains "
                  "**only** names -- neither is complete alone",
                  support="string scan of EU21.SGD"),
            claim("`.sid`'s slots carry `strcpy` overwrite residue on 55 of 55 "
                  "multi-token slots, so one program wrote them mechanically",
                  support="overwrite-residue test"),
        ],
        falsifications=[
            _f("Could a person have maintained `.sid` by hand beside a "
               "separately-built `.sgd`?",
               "No. The counts agree to the unit across 159 files while the "
               "contents are disjoint, and the overwrite residue is machine "
               "behaviour, not editing."),
            _f("Is this just a file and its debug symbols, rather than one "
               "authoring object?",
               "That reading is compatible with the evidence and is *the same "
               "claim*: the authoring object is what the compiler consumed, "
               "and both files are projections of it."),
        ],
        unknowns=["Which of `.sgd`'s remaining 11 count slots the unnamed "
                  "records occupy."],
        note="**The template.** Everything in this module is calibrated "
             "against this case, because it is the one where all four kinds of "
             "evidence are available at once."),

    SemanticObject(
        "vehicle-b2", "Vehicle (Burnout 2)",
        "One car as it was assembled: its race model and its front-end "
        "model (two different meshes), with its engine sound model baked in "
        "and its skin named by content.",
        parts=[
            part(".rcx", Role.GEOMETRY, note="relocated RaceCarStreamStructure"),
            part(".rcf", Role.DETAIL_LEVEL,
                 note="the front-end model: the same RaceCarStreamStructure "
                      "holding a different mesh from the .rcx (measured "
                      "RC21: 2 of 26-31 objects agree per car), so an edit "
                      "to one is not an edit to the other"),
            part(".bsm", Role.SOUND, kind=REFERENCED,
                 note="the standalone file belongs to `engine-sound-model`; "
                      "what the Vehicle *composes* is the baked copy inside "
                      "`.rcx` at offset 3292, which is not a separate file"),
            part(".dic", Role.APPEARANCE, kind=REFERENCED,
                 note="named by `mpTexture`; the dictionary is shared"),
        ],
        basis=[Basis.EXCLUSIVE_STEM, Basis.SINGLE_PRODUCER, Basis.EMBEDDING,
               Basis.CROSS_PLATFORM],
        kind=Kind.COMPILATION_UNIT, status=Status.PARTIAL,
        titles=["Burnout 2"], stages=["export-vehicle", "bake-sound-model"],
        claims=[
            claim("`.rcx` pairs with `.rcf` **158 times and with nothing "
                  "else**", support="validate.ecology.partners"),
            claim("`.bsm` is byte-identical to the copy inside `.rcx` minus a "
                  "4-byte version word in **14 of 16** comparisons",
                  support="bsm-sound-model"),
            claim("A car names its skin identically on all three platforms "
                  "while the rasters differ in size and depth",
                  support="texture-identity-portable"),
        ],
        falsifications=[
            _f("Should the texture dictionary be *part* of the vehicle?",
               "No. One `.dic` serves many cars. Making it a part would give "
               "every vehicle ownership of a shared asset, which is why "
               "`Part.kind` distinguishes COMPOSED from REFERENCED."),
        ],
        unknowns=["What a car's second morph target means.",
                  "Why the Xbox car is a different mesh (5,441 vertices on PS2, "
                  "7,974 on Xbox)."],
        note="`model/mesh.py` and `model/appearance.py` already hold the "
             "geometry and material halves, which is why this is PARTIAL "
             "rather than FRAGMENTED."),

    SemanticObject(
        "vehicle-b1", "Vehicle (Burnout 1)",
        "The same car one game earlier, as six relocated blobs: three "
        "play-car detail levels and three AI-car detail levels, with its "
        "handling parameters in readable text beside them.",
        parts=[
            part(".pcf", Role.GEOMETRY), part(".pc1", Role.DETAIL_LEVEL),
            part(".pc2", Role.DETAIL_LEVEL), part(".ac2", Role.DETAIL_LEVEL),
            part(".ac3", Role.DETAIL_LEVEL), part(".ac4", Role.DETAIL_LEVEL),
            part(".cfg", Role.RECORDS, note="handling parameters, as text"),
            part(".esm", Role.SOUND, note="'Src Engine Model Definition'"),
        ],
        basis=[Basis.EXCLUSIVE_STEM, Basis.SINGLE_PRODUCER,
               Basis.CROSS_PLATFORM],
        kind=Kind.COMPILATION_UNIT, status=Status.FRAGMENTED,
        titles=["Burnout 1"], stages=["export-vehicle"],
        claims=[
            claim("The six geometry formats pair with each other **18 times "
                  "each**, and `.pcf` additionally with `.cfg` (9) and `.esm` "
                  "(9)", support="validate.ecology.partners"),
            claim("Every one is a relocated blob whose word 0 is a PS2 EE "
                  "address on PS2 builds and a big-endian GameCube MEM1 "
                  "address on the GameCube build",
                  support="byext.py over 216 files"),
        ],
        falsifications=[
            _f("Are the AI forms a separate object from the play-car forms?",
               "The evidence says no: `.ac2` and `.pc2` share word 0 exactly "
               "(`0x01CDD090` on 27 of 27 PS2 files), so the loader places "
               "them at one address -- one slot, one object."),
        ],
        unknowns=["Whether the LOD chain was authored or decimated by a tool."],
        note=""),

    SemanticObject(
        "track-world", "Track World",
        "The visible world of one track, split by the compiler into the part "
        "that is always resident and the part that streams.",
        parts=[
            part(".pss", Role.RECORDS, note="the static half"),
            part(".psw", Role.RECORDS, note="the streamed half"),
        ],
        basis=[Basis.EXCLUSIVE_STEM, Basis.COMPLEMENTARY,
               Basis.SINGLE_PRODUCER],
        kind=Kind.COMPILATION_UNIT, status=Status.PARTIAL,
        titles=["Burnout 1", "Burnout 2"], stages=["optimise-geometry"],
        claims=[
            claim("`.pss` and `.psw` are each other's top stem partner (208 "
                  "pairs), and `.psw` pairs with `.p2w` 224 times",
                  support="validate.ecology.partners"),
            claim("Burnout 3 collapses the names into one directory as "
                  "`static.dat` and `streamed.dat` -- the split survives the "
                  "rename", support="core.formats stem roles"),
        ],
        falsifications=[
            _f("Is `.p2w` a third part rather than a generation?",
               "A generation. The executable lists `.p1w`, `.p2w` and `.psw` "
               "as three consecutive entries of **one suffix table** with an "
               "`Out of date stream` error beside them -- the loader tries "
               "them in turn."),
        ],
        unknowns=["Whether the static/streamed cut was authored or computed."],
        note="`model/mesh.py` decodes both halves; nothing joins them into one "
             "world."),

    SemanticObject(
        "traffic-vehicle-b1", "Traffic Vehicle (Burnout 1)",
        "A background car: a plain RenderWare model plus the indexed points "
        "where lights, exhausts and damage anchors attach to it.",
        parts=[
            part(".dff", Role.GEOMETRY),
            part(".tag", Role.RECORDS, note="indexed 3-vectors"),
        ],
        basis=[Basis.EXCLUSIVE_STEM, Basis.COMPLEMENTARY],
        kind=Kind.COMPILATION_UNIT, status=Status.FRAGMENTED,
        titles=["Burnout 1"], stages=["export-vehicle"],
        claims=[
            claim("`.tag` pairs with `.dff` **41 times**, its dominant "
                  "partner, and both live only in `TRAFCARS/`",
                  support="validate.ecology.partners"),
            claim("`.tag` holds two counts then 16-byte groups of "
                  "{index, float, float, float} -- positions addressed by "
                  "index into something else", grade=Grade.INFERRED,
                  support="hex dump of BUSE.TAG"),
        ],
        falsifications=[
            _f("Could `.tag` index something other than the `.dff`?",
               "Not ruled out. The stem pairing is strong and the semantics of "
               "the index are inferred, which is why the second basis is "
               "COMPLEMENTARY rather than COUNT_PARITY -- no count has been "
               "joined."),
        ],
        unknowns=["What the indices index.",
                  "Why `.tag` exists in only 2 of 95 builds, both 2001."],
        note="The weakest confirmed merge here, and deliberately kept because "
             "refusing it would leave `.tag` unexplained rather than "
             "provisional."),

    SemanticObject(
        "engine-sound-model", "Engine Sound Model",
        "One car's engine note: layers crossfaded against RPM, each naming a "
        "wave in a companion dictionary.",
        parts=[
            part(".bsm", Role.SOUND, note="the layer tree and its RPM points"),
            part(".rws", Role.SOUND, kind=REFERENCED,
                 note="the waves the layers name"),
        ],
        basis=[Basis.EXCLUSIVE_STEM, Basis.NAME_REFERENCE],
        kind=Kind.AGGREGATE, status=Status.PARTIAL,
        titles=["Burnout 2"], stages=["author-sound-model"],
        claims=[
            claim("`.bsm` pairs with `.rws` **96 times and with nothing "
                  "else**", support="validate.ecology.partners"),
            claim("Layer records open with a NUL-terminated wave name that "
                  "resolves in the companion `.RWS` dictionary; layer names "
                  "are self-describing (`fund`, `char`, `exh1`..`exh3`) and "
                  "numeric ones are RPM points", support="bsm-sound-model"),
        ],
        falsifications=[
            _f("Is the wave dictionary part of the sound model?",
               "No -- REFERENCED, not COMPOSED. The `.rws` holds waves other "
               "systems also play, and `.bsm` reaches them by name."),
        ],
        unknowns=["What the third `mapBSMTrees` slot is for."],
        note="`AGGREGATE`, not `COMPILATION_UNIT`: `codecs/bsm.py` reads the "
             "model and `codecs/rwaudio.py` the dictionary, and no single "
             "stage emits both."),

    SemanticObject(
        "track-build-b1-xbox", "Track Build (Burnout 1 Xbox)",
        "Everything the build produced for one track on one console: the "
        "world, its collision, its stream index, its racing line and its "
        "texture dictionary, bound together by a shared identifier.",
        parts=[
            part(".xbw", Role.GEOMETRY), part(".hit", Role.RECORDS),
            part(".sri", Role.INDEX), part(".sth", Role.RECORDS),
            part(".crs", Role.RECORDS), part(".eds", Role.RECORDS),
            part(".dic", Role.APPEARANCE, kind=REFERENCED),
        ],
        basis=[Basis.EXCLUSIVE_STEM, Basis.CROSS_PLATFORM],
        kind=Kind.AGGREGATE, status=Status.FRAGMENTED,
        titles=["Burnout 1"], stages=["optimise-geometry",
                                      "build-collision-bsp",
                                      "partition-streaming"],
        claims=[
            claim("All seven pair by stem 14-16 times, mutually, and nowhere "
                  "else", support="validate.ecology.partners"),
            claim("**Word 0 of `.xbw`, `.hit`, `.sth`, `.crs` and `.sri` is "
                  "the same small integer for the same track** (EU2 = 0x30, "
                  "EU3 = 0x33, EUM = 0x64)", support="profile.py"),
            claim("The GameCube build carries the same set with `.sr2` and "
                  "`.si2` byte-reversed", support="profile.py"),
        ],
        falsifications=[
            _f("Is this one compilation unit?",
               "**No, and that is why it is an AGGREGATE.** Its parts come "
               "from at least three different stages. The shared word "
               "identifies the *track*, not the producer -- which is also why "
               "`.crs`, `.eds` and `.sth` remain the pipeline's only uncovered "
               "formats."),
        ],
        unknowns=["Which stage emits `.crs`, `.eds` and `.sth`."],
        note="The honest middle ground: a real object that existed in a "
             "directory and in somebody's head, but not in one tool's output."),

    # -- proposed and rejected --------------------------------------------

    SemanticObject(
        "vehicle-b3-bundle", "Vehicle bundle (Burnout 3) -- REFUSED",
        "`Car1.bgv` + `Car1.btv` + `Car1.hwd` + `Car1.lwd` + `Car1.hdt` + "
        "`Car1.hsm` + `Car1.lsm` + `Car1.hwm`, proposed as one Vehicle.",
        parts=[part(".bgv", Role.GEOMETRY)],
        basis=[], kind=Kind.AGGREGATE, status=Status.REFUSED,
        titles=["Burnout 3"], stages=[],
        claims=[
            claim("`.bgv` shares a stem with **eight** different formats "
                  "(`.hwd` 760, `.lwd` 760, `.hdt` 415, `.ldt` 307, `.btv` "
                  "187, `.hwm` 108, `.hwb` 90, `.hsm` 73)",
                  support="validate.ecology.partners"),
        ],
        note="**Refused on one kind of evidence.** Shared stem alone is a "
             "*naming convention*, and the distribution is diffuse rather "
             "than concentrated -- the opposite of `.sid`/`.sgd`. The parts "
             "are produced by different pipeline stages (`export-vehicle` and "
             "`convert-audio`), so no single tool consumed one object. Revisit "
             "if a count parity or an embedding is ever measured between the "
             "geometry and the audio."),

    SemanticObject(
        "track-b2", "Track (Burnout 2) -- REFUSED",
        "`.bgd` + its replay cameras + its world, proposed as one Track.",
        parts=[part(".bgd", Role.RECORDS)],
        basis=[], kind=Kind.AGGREGATE, status=Status.REFUSED,
        titles=["Burnout 2"], stages=[],
        claims=[
            claim("**`.bgd` has no stem partner at all**, and neither does "
                  "`.bcd`", support="validate.ecology.partners"),
        ],
        note="**Refused for want of any pairing evidence.** Burnout 2's "
             "logical track data stands alone -- where `.sgd` had `.sid`, "
             "`.bgd` has nothing. Replay cameras are addressed by *game mode* "
             "through `CReplayCameraData::Setup`, not by a shared stem, so "
             "there is no measured binding to build on. A Track object almost "
             "certainly existed; the corpus does not currently show it."),
]

_BY_ID = collections.OrderedDict((o.id, o) for o in _OBJECTS)


# ---------------------------------------------------------------------------
# Queries
# ---------------------------------------------------------------------------

def objects():
    return list(_OBJECTS)


def get(oid):
    return _BY_ID.get(oid)


def confirmed():
    return [o for o in _OBJECTS if o.status != Status.REFUSED]


def refused():
    return [o for o in _OBJECTS if o.status == Status.REFUSED]


def by_status(status):
    return [o for o in _OBJECTS if o.status == status]


def for_format(ext):
    """[(object, part)] — every object a format belongs to."""
    ext = (ext or "").lower()
    return [(o, p) for o in confirmed() for p in o.parts if p.fmt == ext]


def assigned_formats():
    return {p.fmt for o in confirmed() for p in o.composed}


def basis_strength():
    """{object id: how many independent kinds of evidence}."""
    return dict((o.id, len(set(o.basis))) for o in _OBJECTS)


def summary():
    return {
        "objects": len(_OBJECTS),
        "confirmed": len(confirmed()),
        "refused": len(refused()),
        "status": dict(collections.Counter(o.status for o in _OBJECTS)),
        "kind": dict(collections.Counter(o.kind for o in confirmed())),
        "composed_formats": len(assigned_formats()),
        "falsifications": sum(len(o.falsifications) for o in _OBJECTS),
        "unknowns": sum(len(o.unknowns) for o in _OBJECTS),
    }
