"""
srcsdk.knowledge.authorseverity — how bad is an authoring finding, really?

**The axis is what the PLAYER gets, not how sure the checker is.** Until
2026-09-02 every finding `model.carbuild.verify` produced went into one list
and `tools.carauthor.plan` raised on the first non-empty one, so a window
pane one shade too dark and a wheel a meter and a half out of place were the
same event: the car was not built and the modder was told to go and fix their
mesh. Measured that day over all 67 retail Burnout 3 PS2 vehicles re-authored
through the product's own path with no modeling at all: **37 of 67 refused,
and 7 of those 37 were refused for a glass opacity** — a difference nobody
would see without a screenshot comparison, blocking a car that was otherwise
correct.

This is not `validate.framework`'s ERROR/WARN/INFO and must not be folded into
it. That axis asks *is this file well-formed* and is a property of the bytes.
This one asks *what happens when somebody plays it* and is a property of the
console. The two are orthogonal: a perfectly well-formed `.bgv` can have its
wheels in the wrong place, and a file the decoder grumbles at can drive
perfectly.

The five tiers
--------------

Ranked by outcome, worst first. Each is defined by what the PS2 does, not by
how confident the check is:

``UNBOOTABLE``
    The console will not survive it. A pointer that leaves the payload, a
    record whose consumer builds it into a fixed stack array, a render chain
    the DMA walker cannot follow, a header size everything else is addressed
    from. There is nothing downstream worth attempting and no reason a person
    would want to. **Always blocks. Not overridable.**

``BROKEN``
    It loads and it is not a usable vehicle: geometry in the wrong place, a
    detail level that does not draw, an object the engine indexes by position
    that is not there. **Blocks by default, and the author may override** --
    somebody deliberately building a car with three wheels is doing something
    this module has no business refusing.

``DEGRADED``
    It drives, and something you would notice while driving is wrong: an
    exhaust flame from the wrong place, a panel that does not deform, a
    carried physics box that is not this car's. **Never blocks.**

``COSMETIC``
    It drives correctly and looks slightly different from what was asked for:
    a glass opacity, a blend flag, a shade. **Never blocks.**

``CARRIED``
    Not a defect. A value came from a donor because the author did not state
    one, and the report says so. **Never blocks.**

Why `BROKEN` is overridable and `UNBOOTABLE` is not
---------------------------------------------------

`UNBOOTABLE` findings are all statements about the *format's own consumers* --
they were derived from what the engine does with the bytes, and every one of
them was a crash somebody in this project actually met. `BROKEN` findings are
statements about what a vehicle normally is, and a modder is allowed to want
an abnormal one.

Stdlib-only.
"""
import collections

UNBOOTABLE = "UNBOOTABLE"
BROKEN = "BROKEN"
DEGRADED = "DEGRADED"
COSMETIC = "COSMETIC"
CARRIED = "CARRIED"

#: Worst first. `rank()` orders findings by this.
ORDER = (UNBOOTABLE, BROKEN, DEGRADED, COSMETIC, CARRIED)
_RANK = dict((t, i) for i, t in enumerate(ORDER))

#: The tiers that stop a build when nothing is overridden.
BLOCKING = (UNBOOTABLE, BROKEN)

#: The tier a person may knowingly build through.
OVERRIDABLE = (BROKEN,)

#: One line each, for a user-facing legend.
MEANING = collections.OrderedDict([
    (UNBOOTABLE, "the game will not load this"),
    (BROKEN, "it loads, and it is not a usable car"),
    (DEGRADED, "it drives, with something you would notice"),
    (COSMETIC, "it drives correctly and looks a little different"),
    (CARRIED, "not a fault: this came from the donor"),
])


#: Every finding `model.carbuild.verify` can produce, with the tier it earns
#: and WHY that tier — the consumer whose behavior decides it. A code with
#: no entry here is treated as `BROKEN` by `tier_of`, because an unclassified
#: finding is not evidence that nothing is wrong.
CATALOGUE = collections.OrderedDict([

    # ---- the console will not survive these -------------------------------
    ("PAYLOAD_DECODE", (UNBOOTABLE,
     "the ordinary decoder cannot read back what the writer just emitted, so "
     "nothing below has been checked at all")),
    ("HEADER_SIZE", (UNBOOTABLE,
     "every offset in the file is relative to the header the version "
     "declares; a header of the wrong size makes every pointer in the "
     "vehicle address the wrong bytes")),
    ("LOD_DECODE", (UNBOOTABLE,
     "the engine walks the same LOD chain this decoder just failed to walk")),
    ("RENDER_CHAIN_DEAD", (UNBOOTABLE,
     "the PS2's DMA walker follows these chains; one that does not walk is a "
     "pointer into nothing, followed at load")),
    ("TAIL_POINTER_INVALID", (UNBOOTABLE,
     "the value is not an offset into the payload at all, and it is "
     "dereferenced")),
    ("TAIL_POINTER_STALE", (UNBOOTABLE,
     "a carried pointer that was never relocated. This is the load-time "
     "crash of TEST-0088 through TEST-0095, and the two pointers at "
     "GEN2_TAIL_STRUCT_POINTERS are the ones a sentence in carbuild's own "
     "docstring used to omit")),
    ("TAIL_RECORD_OVERFLOW", (UNBOOTABLE,
     "the consumer builds these records into a fixed stack array; more of "
     "them than it has room for is a stack overrun")),
    ("PAYLOAD_OVER_SLOT", (UNBOOTABLE,
     "Burnout 3 holds player vehicles in six residency slots of 0x72000, and "
     "a record larger than its slot overwrites its neighbour. Corroborated "
     "by the corpus: retail's own largest vehicle, CUPECAR9, is 466,944 "
     "bytes exactly")),

    # ---- it loads and it is not a car ------------------------------------
    ("LOD_COUNT", (BROKEN,
     "a detail level that is not there is a car that vanishes at that "
     "distance")),
    ("LOD_OBJECTS", (BROKEN,
     "objects are indexed by position; one missing shifts every part after "
     "it")),
    ("RENDER_CHAIN_COUNT", (BROKEN,
     "geometry that was authored and is not in the file")),
    ("WHEEL_HUB", (BROKEN,
     "the corner matrix ADDS this offset to the wheel's placement, so the "
     "wheel is drawn that far from the corner it belongs to. The car drives; "
     "its wheels are beside it")),
    ("TEXTURE_DECODE", (BROKEN,
     "an undecodable texture is an untextured car")),

    # ---- it drives, and you would notice ---------------------------------
    ("BODY_PART_RADII", (DEGRADED,
     "marBodyPartRadii is read for culling and for the deformation bound; a "
     "donor's radii on this car's parts is a part that culls or deforms at "
     "the wrong distance")),
    ("TAG_COUNT", (DEGRADED,
     "tag points are the exhaust, lamp and fire anchors. The first car "
     "authored through this pipeline fired its flames 24 to 34 cm outboard")),
    ("TAG_UNAUTHORED", (DEGRADED,
     "an anchor the author did not place is the donor's, and it is in the "
     "donor's place")),

    # ---- it looks a little different -------------------------------------
    ("GLASS_OPACITY", (COSMETIC,
     "mu8SourceOpacity on a glass mesh decides how far through the window "
     "you can see. Retail's own range is 4 to 102 and 7 of 67 cars carry two "
     "different values, so this is a shade, not a structure")),
    ("OPACITY_PAIR", (COSMETIC,
     "mu8SourceOpacity and mu8CurrentOpacity both feed blending; a "
     "disagreement is a blend a shade off from the one asked for")),
    ("TRANSLUCENT_OPAQUE", (COSMETIC,
     "a translucent mesh drawn opaque")),
    ("OPAQUE_TRANSLUCENT", (COSMETIC,
     "an opaque mesh drawn translucent")),
    ("ALPHA", (COSMETIC,
     "mu8Alpha is a blend weight")),
    ("BLUR_DISC", (COSMETIC,
     "a motion-blur disc is drawn where one is not expected")),
    ("SHADOW_LOST", (COSMETIC,
     "the .bgv shadow proxy has no consumer in any shipped Burnout 3 "
     "executable searched: a proven negative over 9 retail executables, 8 "
     "distinct code images, 2 instruction sets (PS2, Xbox) "
     "(`experiments/shadowscan`), and the consumer Criterion wrote for it is "
     "named in the Gen 3 symbol tables and compiled out there (`gen3audit`). "
     "The shadow the player sees is built at run time from mBBox and the "
     "wheel positions "
     "(`the-shadow-in-the-file-is-not-the-shadow-on-the-road`), so losing "
     "the proxy costs bytes and nothing else. Not searched: prototypes, "
     "demos, Xbox 360, PSP, and no runtime watchpoint. Kept as a finding "
     "because the bytes were meant to be carried and were not")),

    # ---- what stops a task before it starts (`knowledge.workflow`) --------
    #
    # **The same scale, deliberately.** A preflight obstacle and a build
    # finding are both answers to "what will the player get", so ranking them
    # on two scales would make "worse" unanswerable across the pair. What is
    # different is only *when* they are knowable, and `Obstacle.stage` carries
    # that.
    ("NO_GAME", (BROKEN,
     "every stock profile, every carried region and the roster come out of "
     "the user's own copy; with no game there is nothing to carry and "
     "nothing to name")),
    ("GAME_GONE", (BROKEN,
     "a remembered folder that is not there is the same as no game, and the "
     "distinction matters only in the sentence")),
    ("GAME_INCOMPLETE", (BROKEN,
     "PVEH is where every vehicle and the roster live; without it nothing "
     "downstream can resolve a stock profile")),
    ("GAME_MODIFIED", (DEGRADED,
     "authoring against a modified game works and carries whatever is in it "
     "now, including somebody else's changes -- a fact about the result, not "
     "a reason to stop")),
    ("NO_NAME", (BROKEN,
     "the name is the CGtID: the roster stores it, the disc path is built "
     "from it and the parameter database is keyed on it")),
    ("NAME_REFUSED", (BROKEN,
     "`b3cardinality.name_refusal` states each clause against the mechanism "
     "that imposes it; a name it refuses is one no build can write")),
    ("NAME_TAKEN", (BROKEN,
     "one name is one car -- adding a second under an existing name is a "
     "ValueDatabaseRefused four steps later")),
    ("NOT_IN_GAME", (BROKEN,
     "replacing what a car is made of needs that car to exist; wanting one "
     "that does not is the other task")),
    ("NO_BLENDER", (DEGRADED,
     "everything up to the geometry step works without it, so this is a "
     "warning at task selection and a blocker only at Open in Blender")),
    ("PROJECT_GAP", (BROKEN,
     "`Project.readiness` already states these and they already block "
     "Build; carrying them here is what lets one surface show the whole "
     "distance to a finished mod")),
])


def tier_of(code):
    """The tier for a finding code. Unknown codes are `BROKEN`.

    **Unknown is not benign.** A finding nobody has classified is a finding
    nobody has reasoned about, and defaulting it to a warning would let a new
    check be added and silently stop mattering.
    """
    row = CATALOGUE.get(code)
    return row[0] if row else BROKEN


def why(code):
    """The sentence explaining the tier, or `""`."""
    row = CATALOGUE.get(code)
    return row[1] if row else ""


class Finding(str):
    """A verify complaint that also knows how bad it is.

    **A `str` subclass, deliberately.** Every caller written before
    2026-09-02 joins these, searches them and prints them, and none of that
    should have to change for a severity to start existing. `f.tier` and
    `f.code` are additions; `str(f)` is exactly the sentence it always was.
    """

    def __new__(cls, code, message):
        self = str.__new__(cls, message)
        self.code = code
        self.tier = tier_of(code)
        return self

    def __repr__(self):
        return "<%s %s: %s>" % (self.tier, self.code, str.__str__(self))


def finding(code, message):
    """One classified finding."""
    return Finding(code, message)


def rank(findings):
    """`findings` worst-first, stable within a tier."""
    return sorted(findings, key=lambda f: _RANK.get(f.tier, len(ORDER)))


def blocking(findings, allow=()):
    """The findings that stop a build.

    `allow` is a collection of tiers the author has knowingly accepted;
    `UNBOOTABLE` is not in `OVERRIDABLE` and is never dropped, whatever is
    passed.
    """
    ok = set(t for t in allow if t in OVERRIDABLE)
    return [f for f in findings if f.tier in BLOCKING and f.tier not in ok]


def counts(findings):
    """`{tier: n}` over every tier, including the empty ones."""
    out = collections.OrderedDict((t, 0) for t in ORDER)
    for f in findings:
        out[f.tier] = out.get(f.tier, 0) + 1
    return out


def summary(findings, allow=()):
    """One sentence a panel can show above the list."""
    c = counts(findings)
    stop = blocking(findings, allow)
    parts = ["%d %s" % (c[t], t) for t in ORDER if c[t]]
    if not parts:
        return "nothing to report"
    if stop:
        return "%s -- the car was not built" % ", ".join(parts)
    return "%s -- the car was built" % ", ".join(parts)
