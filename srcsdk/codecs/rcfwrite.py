"""
srcsdk.codecs.rcfwrite — the front-end vehicle writer's own contract.

**One geometry writer, two containers.** `.rcx` and `.rcf` share a header
struct, a record layout and a payload format, so `rcxwrite` packs both and this
module is deliberately *not* a second copy of it. What lives here is the part
that is genuinely the front-end container's: its budget, and the four
invariants that separate a front-end vehicle from a race one.

**`.rcf` is not "the high-poly `.rcx`".** It is a second complete vehicle,
authored separately, and the distinction is context rather than detail --
`CRace::SetupCars` passes `lbIsFrontEnd = 0` and asks for `.rcx` only, while
`CFrontEndCarBuffer::Update` is the sole requester of `.rcf` and is
demand-driven, one car at a time. Treating it as a detail level is what
`RCX_RCF_ROLE.md` was written to stop.

The invariants below are measured over **202 PS2 `.rcf` against 202 `.rcx`**,
every build the title profiles reach, and every one is 202/202 or 0/202 — no
exceptions, which is what makes them assertable rather than tendencies:

    mnNumWheels == 0                        .rcf 202/202   .rcx   0/202
    no rev-counter texture                  .rcf 202/202   .rcx   0/202
    mWheelMatrixCache entirely absent       .rcf 202/202   .rcx   0/202
    mWheelMatrixCache == mWheelMatrices     .rcf   0/202   .rcx 202/202

The last pair is one fact from both sides and it is the useful one: a race
vehicle's wheel cache is a **copy of its wheel matrices**, so a generating
writer derives it; a front-end vehicle's is **zero**, because nothing places
wheels it never draws. `mpWheelObject` is still non-null on 22/22 retail
`.rcf` and decodes **0 vertices** — the wheels are modeled into the body
(T320). *A live pointer to an empty object is not a wheel.*

`mbBoundingHull` is **not a boolean here**: `.rcx` reads 1 on 202/202 while
`.rcf` reads one of two large constants (185207048 on 158 files, 454695192 on
44). Carried, never derived, and never coerced to 0/1.
"""
from . import rcx, rcxwrite
from ..validate import framework

#: `gpBuffers` gives the front-end vehicle exactly two race slots.
BUDGET = rcxwrite.RCF_BUDGET

#: The two era constants `mbBoundingHull` takes in a `.rcf`. Recorded so a
#: writer can tell "a value we have seen" from "a value we invented"; the
#: field's meaning is still unestablished and it is carried either way.
HULL_FLAG_CONSTANTS = (185207048, 454695192)


class NotFrontEnd(rcxwrite.NotWritable):
    """The model does not satisfy the front-end container's contract."""


def is_front_end(car):
    """Does this model look like a front-end vehicle?

    Asked of the **model**, never of the filename, for the same reason the
    codec probes `mBBox` instead of switching on `ctx.platform`: the file
    states what it is. The filename still selects the *budget*, because a
    container's size is a property of the slot the engine loads it into and
    nothing inside the file states it.
    """
    return car.num_wheels == 0 and not any(
        t.role == "rev_counter" for t in getattr(car, "textures", ()))


def invariants(car):
    """Every measured `.rcf` invariant this model breaks, as sentences.

    Returned rather than raised so a caller can report all of them at once --
    a writer that stops at the first tells an author to fix one thing, run
    again, and be told about the next.
    """
    out = []
    if car.num_wheels != 0:
        out.append("mnNumWheels is %d; a front-end vehicle declares 0 on "
                   "202 of 202 corpus files, and CRaceCar::Draw uses it as a "
                   "draw count" % car.num_wheels)
    if any(t.role == "rev_counter" for t in getattr(car, "textures", ())):
        out.append("a rev counter is present; the front end draws no dial and "
                   "0 of 202 corpus .rcf carry one")
    cache = getattr(car, "wheel_matrix_cache", ())
    if cache and any(m is not None for m in cache):
        out.append("mWheelMatrixCache is populated; it is entirely absent on "
                   "202 of 202 corpus .rcf, because nothing places wheels the "
                   "front end never draws")
    return out


def derive_wheel_matrix_cache(car, front_end):
    """What `mWheelMatrixCache` must hold, per container.

    **Measured, and it is the one derivation that differs between the two
    containers.** A race vehicle's cache is its wheel matrices copied; a
    front-end vehicle's is zero. Returned as a list of matrices-or-None so it
    matches what the reader produces, which is what lets a round trip compare
    the two directly.

    Only a *generating* writer needs this — `rcxwrite` carries the matrix
    region, because `RwMatrixTag`'s fourth row-word is unread and non-zero on
    36% of corpus slots, so the model cannot reproduce those bytes.
    """
    if front_end:
        return [None] * rcx.MAX_WHEEL_MATRICES
    return list(car.wheel_matrices)


def emit(car, name=None, require_front_end=True):
    """The front-end vehicle as bytes.

    Refuses a model that breaks the container's contract rather than emitting
    a file the engine would load and draw wrongly. `require_front_end=False`
    exists for a caller deliberately round-tripping a race vehicle through the
    `.rcf` budget, and says so at the call site instead of silently passing.
    """
    if require_front_end:
        broken = invariants(car)
        if broken:
            raise NotFrontEnd(
                "this model is not a front-end vehicle: %s" % "; ".join(broken))
    return rcxwrite.emit(car, name=name or ".rcf")


def verify(car, out, name=None):
    """`rcxwrite`'s checks, plus the front-end invariants re-read from the
    emitted bytes."""
    report = rcxwrite.verify(car, out, name=name or ".rcf")
    try:
        again = rcx.RcxCodec().parse(out)
    except Exception:                                    # noqa: BLE001
        return report                                    # rcxwrite said so
    if is_front_end(car):
        broken = invariants(again)
        for sentence in broken:
            report.add(framework.issue(
                framework.ERROR, "RCF_INVARIANT",
                "the emitted file breaks a front-end invariant: %s" % sentence))
    return report


def build(car, ctx=None):
    name = getattr(ctx, "source", None) if ctx is not None else None
    out = emit(car, name=name)
    report = verify(car, out, name=name)
    if not report.ok:
        raise NotFrontEnd("the emitted vehicle failed its own verifier: %s"
                          % "; ".join(i.message for i in report.errors()))
    return out
