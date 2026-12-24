"""
srcsdk.codecs.rcxwrite — the substituting `.rcx`/`.rcf` writer.

**Substituting, not generating.** This module re-emits a player vehicle with
the fields the SDK models written *from the model* and every other byte carried
from the source. It does not build a vehicle from a triangle list; that is the
generating writer, specified in `PLAYER_VEHICLE_ENCODER_SPEC.md` §5.

The design is `psswrite.py`'s, applied to a format whose regions are already
enumerated: `rcx.spans()` assigns every byte an owner, an offset and an
editability, so `FIELDS` below is that ledger's writable half as data. A field
cannot be emitted without declaring its disposition, and `verify()` re-checks
the declaration against the bytes rather than trusting it.

    REBUILT    packed from a typed value the model holds
    DERIVED    recomputed from other model state, never copied
    CARRIED    the source bytes, with a reason

**Substitution is field-granular, and that is the point.** The writer copies
the source and overwrites only what the model can rebuild, so a sub-field no
reader has ever claimed — the 4 bytes after each `RwV3d`, `RwMatrix.flags`,
`mBBox`'s two unread words — survives untouched instead of being invented.
Rebuilding a region wholesale would force this writer to author bytes nobody
has read, which is the generating writer's problem and not this one's.

**Why `return car.blob` would be a worthless writer.** It passes a byte-exact
round trip trivially. The value of that test is that `pack(read(x)) == x` for
every REBUILT field, so the round trip measures the *representation*, not the
copy. Anything carried is declared as carried and counted, so the test can
never be strengthened by quietly widening what is copied.

Three carried regions are carried for a *measured* reason rather than an
assumed one, and each is a real limit on the generating writer:

* **matrices** — `_matrix` reads three floats per row and `RwMatrixTag` has
  four words per row. The fourth is `RwMatrix.flags` and its pads, and it is
  **non-zero on 36% of 1,276 corpus slots**, so the model cannot reproduce
  them. (The other hazard was checked and is not real: `_matrix` returns
  `None` for a zero basis, which would lose a position — and **0 of 662
  zero-basis slots carry one**.)
* **the header's pointer fields** — `mpTexture` is *probed* over a 40-byte
  window because the Xbox record shifts, so the model holds the pointer's
  target and not the slot it came from. Writing it back to a guessed slot
  would be a platform branch wearing a constant.
* **render payloads and texture payloads** — Tier 0/Tier 1 territory.
"""
import collections
import struct

from . import rcx
from ..core import spans as spans_mod
from ..validate.framework import Checker

REBUILT = "rebuilt"
DERIVED = "derived"
CARRIED = "carried"

#: One row per writable region. `offset` is either an int or a callable taking
#: the model, because the `mBBox` group moves with the revision and the writer
#: must follow the file rather than the platform — the same rule `_bbox`
#: follows when reading.
Field = collections.namedtuple("Field", "name disposition note")

FIELDS = (
    Field("header/scalars", REBUILT,
          "mxVersionNumber, mxLoadedState, munDataSize, mrObjectRadius, "
          "mrWheelRadii[6]"),
    Field("header/counts", REBUILT,
          "mn32NumMainObjects, NumFlying, NumWheels, NumShadowWheels"),
    Field("header/mrGlassOpacity", REBUILT, "one float at a fixed offset"),
    Field("header/mBBox", REBUILT,
          "sup at +0 and inf at +16 -- the file stores the MAXIMUM first"),
    Field("header/mnNumVerticesInCar", REBUILT, "anchored on the bbox group"),
    Field("header/mbBoundingHull", REBUILT, "anchored on the bbox group"),
    Field("header/maTags", REBUILT, "64 slots x 48 bytes, position and direction"),
    Field("header/tag_classes", DERIVED,
          "15 RaceCarPointOffset, packed from the tag ranges"),
    Field("header/pointers", CARRIED,
          "mpTexture is probed over a 40-byte window, so the model holds its "
          "target and not its slot"),
    Field("header/matrices", CARRIED,
          "RwMatrixTag row-4 word is unread and non-zero on 36% of slots"),
    Field("header/mMainMatrix", CARRIED, "runtime state; zero on 404 of 404"),
    Field("header/mapBSMTrees", CARRIED, "three pointers nothing decodes"),
    Field("header/mBoundingHull", CARRIED,
          "784 bytes; this substituting writer carries it, and the "
          "generating route re-derives it (model.rcxhull, RC22 C2)"),
    Field("header/mFlyingBBoxes", CARRIED,
          "carried here; re-derived by model.rcxhull on the generating "
          "route"),
    Field("header/pads", CARRIED, "mPad16, mnPad32_3"),
    Field("objects", CARRIED, "render-object records; Tier 0"),
    Field("payloads", CARRIED, "DMA chains; Tier 1"),
    Field("textures", CARRIED, "RwTexture, RwRaster, pixels and palette"),
)

BY_NAME = {f.name: f for f in FIELDS}

#: The proven container limits (`RCX_RCF_ROLE.md` §4, from `gpBuffers`). One
#: byte over does not truncate — it overruns the next car's buffer.
BUDGET = {".rcx": 409600, ".rcf": 819200}
RCX_BUDGET = BUDGET[".rcx"]
RCF_BUDGET = BUDGET[".rcf"]


class NotWritable(ValueError):
    """The model cannot be emitted, with the reason stated."""


class OverBudget(NotWritable):
    """The asset exceeds its container's fixed allocation.

    **A refusal is a correct outcome.** Trimming geometry silently changes the
    author's mesh; emitting anyway corrupts an unrelated vehicle's buffer, and
    the symptom then appears in a car nobody edited.
    """

    def __init__(self, kind, actual, budget, contributor=""):
        self.kind, self.actual, self.budget = kind, actual, budget
        self.excess = actual - budget
        self.contributor = contributor
        NotWritable.__init__(self, self._sentence())

    def _sentence(self):
        s = ("%s is %d bytes; the %s budget is %d, so it is over by %d "
             "(%.2f%%)" % (self.kind or "the asset", self.actual,
                           self.kind or "container", self.budget, self.excess,
                           100.0 * self.excess / self.budget))
        if self.contributor:
            s += ". Largest contributor: %s" % self.contributor
        return s


def budget_for(name):
    """The limit a filename's container imposes, or None if it names neither.

    Selected by extension because the *container* is what `gpBuffers` sizes --
    a `.rcf` gets two slots and a `.rcx` one, and nothing inside the file
    states which it is.
    """
    if not name:
        return None
    low = name.lower()
    for ext, limit in BUDGET.items():
        if low.endswith(ext):
            return limit
    return None


def largest_contributor(car):
    """The biggest single owner of bytes, for an over-budget message.

    A vehicle can be over budget with a small mesh and a large skin, so this
    asks the span ledger rather than assuming geometry is the cause.
    """
    best, best_n = "", 0
    try:
        led = rcx.RcxCodec().spans(car, car.blob)
    except Exception:                                    # noqa: BLE001
        return ""
    totals = collections.Counter()
    for s in led.spans():
        totals[s.owner] += s.length
    for owner, n in totals.most_common(1):
        best, best_n = owner, n
    return "%s, %d bytes" % (best, best_n) if best else ""


# ---------------------------------------------------------------- packing

def _pack(out, endian, offset, fmt, *values):
    struct.pack_into(endian + fmt, out, offset, *values)


def _pack_scalars(out, car, e):
    _pack(out, e, rcx.OFF_VERSION, "I", car.version)
    _pack(out, e, rcx.OFF_LOADED_STATE, "i", car.loaded_state)
    _pack(out, e, rcx.OFF_DATA_SIZE, "I", car.data_size)
    _pack(out, e, rcx.OFF_OBJECT_RADIUS, "f", car.object_radius)
    radii = list(car.wheel_radii)
    if len(radii) != rcx.MAX_WHEEL_MATRICES:
        raise NotWritable("mrWheelRadii holds %d values; the struct declares %d"
                          % (len(radii), rcx.MAX_WHEEL_MATRICES))
    _pack(out, e, rcx.OFF_WHEEL_RADII, "6f", *radii)


def _pack_counts(out, car, e):
    _pack(out, e, rcx.OFF_NUM_MAIN, "i", car.num_main)
    _pack(out, e, rcx.OFF_NUM_FLYING, "i", car.num_flying)
    _pack(out, e, rcx.OFF_NUM_WHEELS, "i", car.num_wheels)
    _pack(out, e, rcx.OFF_NUM_SHADOW_WHEELS, "i", car.num_shadow_wheels)


def _pack_bbox(out, car, e):
    """`mBBox`, at wherever the file put it.

    **The file stores the maximum corner first.** `_bbox` reads `sup` at +0 and
    `inf` at +16 and returns them as `(inf, sup)`, so packing the tuple in the
    order it is held writes the box inside out. The two words at +12 and +28
    are never read by anything and are left alone.
    """
    if car.bbox is None or car.bbox_offset is None:
        return
    inf, sup = car.bbox
    _pack(out, e, car.bbox_offset, "3f", *sup)
    _pack(out, e, car.bbox_offset + 16, "3f", *inf)


def _shift(car):
    """How far the bbox group moved, so the fields anchored on it follow."""
    if car.bbox_offset is None:
        return None
    return car.bbox_offset - rcx.OFF_BBOX


def _pack_anchored(out, car, e):
    shift = _shift(car)
    if shift is None:
        return
    _pack(out, e, rcx.OFF_NUM_VERTICES + shift, "i", car.num_vertices)
    _pack(out, e, rcx.OFF_BOUNDING_HULL_FLAG + shift, "i",
          car.bounding_hull_flag)


def _pack_tags(out, car, e):
    """`maTags[64]`.

    Writes the two `RwV3d` and the 16 reserved bytes; the words at +12 and +28
    are unclaimed by any reader and stay as they were. `reserved` is zero on
    25,856 of 25,856 corpus slots and is still written from the model rather
    than zeroed, because *nothing reads it* and *nothing may ever read it* are
    different claims.
    """
    for tag in car.tags:
        o = rcx.OFF_TAGS + tag.index * rcx.TAG_STRIDE
        if o + rcx.TAG_STRIDE > len(out):
            raise NotWritable("tag slot %d does not fit the file" % tag.index)
        _pack(out, e, o, "3f", *tag.position)
        _pack(out, e, o + 16, "3f", *tag.direction)
        if tag.reserved:
            n = min(len(tag.reserved), rcx.TAG_STRIDE - 32)
            out[o + 32:o + 32 + n] = tag.reserved[:n]


def _pack_tag_classes(out, car, e):
    """The fifteen `RaceCarPointOffset`, **derived** from the tag ranges.

    Never copied. `derive_tag_classes` reproduces every corpus file's records
    from the counts alone, using the measured `TAG_LAYOUT_ORDER` — which is
    not declaration order, and assuming it was put `mFrontLights` in slot 0 on
    the first file tested.
    """
    derived = rcx.derive_tag_classes(car.tags, car.tag_classes)
    for i, (_name, count, offset) in enumerate(derived):
        o = rcx.OFF_TAGS_CLASSES + i * 2
        if o + 2 > len(out):
            break
        _pack(out, e, o, "2b", count, offset)


# ---------------------------------------------------------------- emit

def emit(car, name=None, check_budget=True):
    """The vehicle as bytes, with every modeled field packed from the model.

    `name` selects the budget, because the container — not the content --
    is what `gpBuffers` sizes.
    """
    if getattr(car, "blob", None) is None:
        raise NotWritable("the model carries no source bytes, so there is "
                          "nothing to substitute into; a vehicle authored "
                          "from nothing needs the generating writer")
    if len(car.blob) < rcx.HEADER_SIZE:
        raise NotWritable("the source is %d bytes, shorter than the %d-byte "
                          "RaceCarStreamStructure" % (len(car.blob),
                                                      rcx.HEADER_SIZE))
    family = rcx.revision_family(car.version)
    if family is not None and family != rcx.FAMILY_PS2:
        raise NotWritable(
            "this writer emits PS2 vehicles; the file declares revision "
            "0x%04X, which is the %s family. Its record layout and payload "
            "differ and no writer has been validated for it"
            % (car.version & 0xFFFF, family))

    out = bytearray(car.blob)
    e = getattr(car, "endian", "<")
    _pack_scalars(out, car, e)
    _pack_counts(out, car, e)
    _pack(out, e, rcx.OFF_GLASS_OPACITY, "f", car.glass_opacity)
    _pack_bbox(out, car, e)
    _pack_anchored(out, car, e)
    _pack_tags(out, car, e)
    _pack_tag_classes(out, car, e)

    blob = bytes(out)
    if check_budget:
        limit = budget_for(name)
        if limit is not None and len(blob) > limit:
            raise OverBudget(name, len(blob), limit, largest_contributor(car))
    return blob


# ---------------------------------------------------------------- verify

def verify(car, out, name=None):
    """Check the emitted bytes against the claims `FIELDS` makes.

    Checks the *output*, never the code that produced it. The strongest of
    these is the re-parse: the writer never sees the reader's state, so a model
    recovered from the emitted bytes agreeing with the model that produced them
    is a genuine oracle for the packing.

    **`Checker.error` takes the PASSING condition first.** The first version of
    this function called it `c.error("CODE", "message")`, so every code was
    read as a truthy condition and **not one check could ever fire** — and the
    tests passed, because a verifier that reports nothing reports no errors.
    An instrument that mismeasures itself, inside the module written to check
    another one.
    """
    c = Checker("rcxwrite")
    src = car.blob or b""

    ok = c.error(len(out) == len(src), "SIZE_CHANGED",
                 "substitution changed the file length: %d -> %d"
                 % (len(src), len(out)))
    if not ok:
        return c.done()

    limit = budget_for(name)
    if limit is not None:
        c.error(len(out) <= limit, "OVER_BUDGET",
                "%d bytes against a %d-byte budget" % (len(out), limit))

    try:
        again = rcx.RcxCodec().parse(out)
    except Exception as exc:                             # noqa: BLE001
        c.error(False, "REPARSE_FAILED",
                "the emitted file does not parse: %s: %s"
                % (type(exc).__name__, exc))
        return c.done()

    for field in ("version", "data_size", "num_main", "num_flying",
                  "num_wheels", "num_shadow_wheels", "num_vertices",
                  "bounding_hull_flag", "object_radius", "glass_opacity",
                  "wheel_radii"):
        a, b = getattr(car, field), getattr(again, field)
        c.error(a == b, "REPARSE_AGREES",
                "%s differs after a round trip: %r -> %r" % (field, a, b))

    c.error(car.bbox == again.bbox, "BBOX_ROUND_TRIP",
            "mBBox differs after a round trip -- the file stores sup first, "
            "so packing (inf, sup) in order writes it inside out")

    if c.error(len(car.tags) == len(again.tags), "TAG_COUNT",
               "tag slots %d -> %d" % (len(car.tags), len(again.tags))):
        moved = sum(1 for x, y in zip(car.tags, again.tags)
                    if x.position != y.position or x.direction != y.direction)
        c.error(moved == 0, "TAG_ROUND_TRIP",
                "%d tag slots differ after a round trip" % moved)

    derived = rcx.derive_tag_classes(car.tags, car.tag_classes)
    for (nm, count, offset), got in zip(derived, again.tag_classes):
        c.error((count, offset) == (got.count, got.offset),
                "TAG_CLASS_DERIVED",
                "%s derived (%d @%d) but the emitted file reads (%d @%d)"
                % (nm, count, offset, got.count, got.offset))

    try:
        led = rcx.RcxCodec().spans(again, out)
        c.error(not led.overlaps(), "SPAN_OVERLAPS",
                "%d overlapping spans in the emitted file" % len(led.overlaps()))
        c.warn(not led.gaps(), "SPAN_GAPS",
               "%d gaps in the emitted file" % len(led.gaps()))
    except Exception as exc:                             # noqa: BLE001
        c.warn(False, "SPAN_LEDGER",
               "could not span the emitted file: %s" % exc)

    return c.done()


def build(car, ctx=None):
    """`Codec.build` entry point: emit and refuse rather than warn."""
    name = getattr(ctx, "source", None) if ctx is not None else None
    out = emit(car, name=name)
    report = verify(car, out, name=name)
    if not report.ok:
        raise NotWritable("the emitted vehicle failed its own verifier: %s"
                          % "; ".join(i.message for i in report.errors()))
    return out
