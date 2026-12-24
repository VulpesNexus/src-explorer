r"""
srcsdk.model.vehiclerig — derive a Generation 2 vehicle's twenty-bone main rig
from the geometry its author already stated.

    python -m srcsdk.tools.rigcertificate

**The rig was `CARRIED` because a measurement said it could not be derived,
and that measurement fitted the wrong thing.** `carbuild.write_main_rig`'s own
docstring records it: every bone's three components fitted against the body
box, the axles and the axle mean, trained on 33 cars and scored on the other
34, left **0 of 20 bones inside 0.05 world units**. That number is real and
the conclusion drawn from it is not, because it treats twenty bones as twenty
samples of one population. They are two populations:

    bones 0..7      EIGHT BODY BONES, in the car's own space
    bones 8 + 2k+j  SIX PART SLOTS x TWO, in **that part's** local space

Fitting a door's bone against the car's bounding box is fitting a quantity in
one coordinate system against a box in another, and it cannot work however
good the estimator is. `CB3VehicleDeform::Reset` says so in the executable --
it copies `+112` under a literal `slti ..,8` and then runs a second loop over
`8 + part*2 + j` — and the corpus says it from the other side: bones `8+2k`
and `9+2k` lie inside part slot `k`'s own decoded box on **375 of 375** part
instances.

WHAT THE EIGHT BODY BONES ARE
-----------------------------
They **are** `vehicledeform.ZONE_NAMES`, in index order. The optimal
bone-to-zone assignment is the identity on **65 of 65** cars carrying all
eight zones, against a 1-in-40,320 chance for a random permutation. That is
the single most useful fact in this module: the rig is not a skeleton in the
animation sense, it is one handle per deformation zone, and the zones are
already a partition of the body's box that this project measured years of
sprints ago.

WHAT A PART SLOT'S TWO BONES ARE
--------------------------------
A **two-link IK chain**, and the engine says so: the two-bone
circle-intersection solver at `0x003E4AA0` consumes their two
`marMainBoneLengths` entries as the link lengths. The two bones meet at a
joint — `tip(a) == tip(b)` on **375 of 375** retail part instances — which
is what an IK chain requires and what a pair of independent bones would not
satisfy.

HOW GOOD IT IS, AND THE NUMBER THAT DECIDES
-------------------------------------------
`tools.rigcertificate`, over all 67 retail cars and 1,340 populated bone
slots, a slot exact when all twelve components are within 1e-3:

    carrying a donor's rig, as SRC did           30 / 1340    2.2%
    derived from geometry alone                 907 / 1340   67.7%
    derived, two centerline scalars stated     1141 / 1340   85.1%

Rotation alone is exact on **97.7%** either way, and 23 of 67 whole cars come
out bit-for-bit. The comparison that matters is the first row against the
third: this is not a choice between a perfect rig and an imperfect one, it is
a choice between a car's own approximate rig and **a different car's**.

The `carried` arm gives each car the *next* car's rig, which is what naming a
donor is. That is deliberately the honest control rather than a flattering
one — a donor chosen for resemblance would score better, and a modder who
has not thought about it gets a stranger.

**And the donor baseline is a fact about the roster, not about donors.** Run
against the NTSC-J demo's 77-car folder, where near-duplicate variants sit
next to each other, `carried` scores 288 and the ratio falls from 30.2x to
2.9x — the derived arm barely moves. So quote the ratio with the build it
was measured on, and read a good `carried` score as *"this roster happens to
have a similar car adjacent"* rather than as *"carrying works"*.

WHAT DOES NOT DERIVE, AND IS THEREFORE ASKED FOR
------------------------------------------------
Six scalars: the height and the two reaches of the floor centerline segment,
and the same three for the roof. Nothing in the geometry fixes them — a
leave-one-out sweep over every candidate the body box offers does not beat
predicting the corpus median — so they are an **authored semantic input**
with a stated default, never a derivation dressed as one. In Blender they are
two 2-bone chains on the car's centerline, one under the floor and one at the
roof; only their height and their two reaches are read.

`STATED_DEFAULTS` is what an author gets for free, and `derive_main_rig`
reports which of the six it used, because a default silently standing in for a
decision is the thing this module exists not to do.

Stdlib-only. No codec import at module scope.
"""
import collections
import math

__all__ = ["Centreline", "STATED_DEFAULTS", "BODY_BONES", "PART_BONES",
           "NUM_BONES", "ZONE_ORDER", "RigRefused", "derive_main_rig",
           "frame", "box_of", "rows"]

#: `bgvmodel.GEN2_NUM_MAIN_BONES`, restated so this module imports no codec.
#: A test asserts the two agree.
NUM_BONES = 20

#: Body bones, then six slots of two.
NUM_BODY_BONES = 8
NUM_PART_SLOTS = 6

#: The eight body bones ARE the eight deformation zones, in index order.
#: Identity assignment on 65 of 65 cars carrying all eight.
ZONE_ORDER = ("rear section", "rear left", "rear right", "front section",
              "front left", "front right", "roof rear", "roof front")

_X = (1.0, 0.0, 0.0)
_Y = (0.0, 1.0, 0.0)
_Z = (0.0, 0.0, 1.0)


def _neg(v):
    return (-v[0], -v[1], -v[2])


#: The four corner bones that derive from the body box alone, with no author
#: input at all: `bone -> (fraction of the box, the axis it points along)`.
#: Bones 0, 3, 6 and 7 are the two centerline segments and are not here.
BODY_BONES = {
    1: ((1.00, 0.50, 0.00), _neg(_X)),
    2: ((0.00, 0.50, 0.00), _X),
    4: ((0.90, 0.40, 1.00), _neg(_X)),
    5: ((0.10, 0.40, 1.00), _X),
}

#: Bones 0 and 3 sit just **under** the box floor, 6 and 7 on its ceiling.
FLOOR_Y_FRAC = -0.02
ROOF_Y_FRAC = 1.00

#: The same two planes `vehicledeform` partitions the body with. Using its
#: numbers rather than new ones is the point: the bones are the zones, so a
#: bone's reach and a zone's boundary are one fact.
REAR_PLANE_FRAC = 0.25
FRONT_PLANE_FRAC = 0.75

#: `role -> (head A, head B, joint, right A, right B)`, every position a
#: fraction of the part's **own** local box. Roles are
#: `bgvmodel`'s body-part vocabulary in order: LeftDoor, RightDoor,
#: FrontBumper, RearBumper, Bonnet, Boot, Spoiler.
PART_BONES = {
    0: ((0.5, 0.0, 0.5), (0.5, 1.0, 0.5), (0.5, 0.5, 0.5), _X, _X),
    1: ((0.5, 0.0, 0.5), (0.5, 1.0, 0.5), (0.5, 0.5, 0.5), _X, _X),
    2: ((1.0, 0.4, 0.5), (0.0, 0.4, 0.5), (0.5, 0.4, 0.5), _Z, _neg(_Z)),
    3: ((1.0, 0.5, 0.5), (0.0, 0.5, 0.5), (0.5, 0.5, 0.5), _Z, _neg(_Z)),
    4: ((0.5, 1.0, 0.0), (0.5, 0.0, 1.0), (0.5, 0.7, 0.5), _X, _neg(_X)),
    5: ((0.5, 0.0, 0.0), (0.5, 1.0, 1.0), (0.5, 0.5, 0.5), _X, _neg(_X)),
    6: ((1.0, 0.5, 0.5), (0.0, 0.5, 0.5), (0.5, 0.5, 0.5), _Z, _neg(_Z)),
}

#: The six scalars nothing derives, as fractions of the body box.
#:
#: **These are defaults, not derivations, and the difference is the whole
#: reason they are a separate table.** `floor_z` and `roof_z` are the corpus
#: medians; the four reaches are the deformation partition's own planes, which
#: are exact on 38 and 40 of 67 cars respectively — better than chance and
#: nowhere near a rule. An author who states the real ones gets 88.3%; an
#: author who does not gets 69.8% and is told so.
STATED_DEFAULTS = {
    "floor_z": 0.420,
    "floor_rear_reach": 0.420 - REAR_PLANE_FRAC,
    "floor_front_reach": FRONT_PLANE_FRAC - 0.420,
    "roof_z": 0.429,
    "roof_rear_reach": 0.429 - REAR_PLANE_FRAC,
    "roof_front_reach": FRONT_PLANE_FRAC - 0.429,
}

#: What an author states. Every field is optional and a missing one takes its
#: default **and is reported**.
Centreline = collections.namedtuple(
    "Centreline",
    "floor_z floor_rear_reach floor_front_reach "
    "roof_z roof_rear_reach roof_front_reach")
Centreline.__new__.__defaults__ = (None,) * 6


class RigRefused(ValueError):
    """The rig cannot be derived, with the reason."""


# --------------------------------------------------------------- geometry --
def _sub(a, b):
    return (a[0] - b[0], a[1] - b[1], a[2] - b[2])


def _cross(a, b):
    return (a[1] * b[2] - a[2] * b[1],
            a[2] * b[0] - a[0] * b[2],
            a[0] * b[1] - a[1] * b[0])


def _length(v):
    return math.sqrt(v[0] * v[0] + v[1] * v[1] + v[2] * v[2])


def _normalise(v):
    n = _length(v)
    if n < 1e-12:
        return (0.0, 0.0, 1.0)
    return (v[0] / n, v[1] / n, v[2] / n)


def box_of(points):
    """`(lo, hi)` over `points`. Refuses an empty set rather than returning 0."""
    pts = list(points)
    if not pts:
        raise RigRefused("no points to take a bounding box of")
    lo = tuple(min(p[i] for p in pts) for i in range(3))
    hi = tuple(max(p[i] for p in pts) for i in range(3))
    return lo, hi


def frame(at, right):
    """`(right, up, at)` — an orthonormal basis pointing along `at`.

    **`up = at x right`, and then `right` is rebuilt from it.** The order
    matters and it is measured: `det > 0` on 750 of 750 shipped part bones and
    `up == at x right` on every one, so a frame built the other way round
    would mirror every bone and still look plausible in a viewer.
    """
    at = _normalise(at)
    up = _normalise(_cross(at, right))
    return (_normalise(_cross(up, at)), up, at)


def rows(bone):
    """A flat 12-tuple → `(right, up, at, pos)`, each a 3-tuple.

    **The output is flat because `carbuild.write_main_rig` requires it** --
    it refuses anything with `len(m) < 12`, and `bgvmodel._rw_matrix` returns
    the same flat shape on the way in. Reading a bone is easier in rows, so
    this exists rather than a second output format that a caller could pass
    to the writer by mistake.
    """
    return (tuple(bone[0:3]), tuple(bone[3:6]),
            tuple(bone[6:9]), tuple(bone[9:12]))


def _flat(basis, head):
    return tuple(basis[0]) + tuple(basis[1]) + tuple(basis[2]) + tuple(head)


def _at(lo, span, frac):
    return (lo[0] + frac[0] * span[0],
            lo[1] + frac[1] * span[1],
            lo[2] + frac[2] * span[2])


# ------------------------------------------------------------ derivation --
def derive_main_rig(body_points, parts=(), centreline=None):
    """`(bones, lengths, report)` for a car with no donor.

    `body_points` is the body mesh's vertices at the densest level, in the
    car's own space — the same set `vehicledeform.body_box` takes.

    `parts` is `[(role, points)]` per populated slot, **in that part's own
    local space**: do not apply `maBodyPartMatrices`, because the bones this
    produces are read in part-local space and applying the matrix twice is
    exactly the error that made the rig look underivable.

    `centreline` is a `Centreline`, or `None` for all six defaults.

    `report` names every default that stood in for an author's decision, so a
    caller can say so rather than presenting a default as a measurement.
    """
    lo, hi = box_of(body_points)
    span = _sub(hi, lo)
    if min(span) <= 0.0:
        raise RigRefused(
            "the body is flat on at least one axis (span %.4f, %.4f, %.4f), "
            "so it has no box to place bones in" % span)
    mid = ((lo[0] + hi[0]) / 2.0, (lo[1] + hi[1]) / 2.0, (lo[2] + hi[2]) / 2.0)

    bones = [None] * NUM_BONES
    lengths = [0.0] * NUM_BONES
    defaulted = []

    # -- the four corner bones: geometry alone, no author input ------------
    for index, (frac, axis) in BODY_BONES.items():
        head = _at(lo, span, frac)
        bones[index] = _flat(frame(axis, _cross(_Y, axis)), head)
        # It points at the centerline and stops there.
        lengths[index] = abs(head[0] - mid[0])

    # -- the two centerline segments: bones 0/3 (floor) and 6/7 (roof) -----
    stated = centreline or Centreline()
    for name, (a_index, b_index, y_frac) in (
            ("floor", (0, 3, FLOOR_Y_FRAC)),
            ("roof", (6, 7, ROOF_Y_FRAC))):
        z_key, rear_key, front_key = ("%s_z" % name, "%s_rear_reach" % name,
                                      "%s_front_reach" % name)
        z = getattr(stated, z_key, None)
        rear = getattr(stated, rear_key, None)
        front = getattr(stated, front_key, None)
        if z is None:
            z = lo[2] + STATED_DEFAULTS[z_key] * span[2]
            defaulted.append(z_key)
        if rear is None:
            rear = STATED_DEFAULTS[rear_key] * span[2]
            defaulted.append(rear_key)
        if front is None:
            front = STATED_DEFAULTS[front_key] * span[2]
            defaulted.append(front_key)
        head = (mid[0], lo[1] + y_frac * span[1], z)
        back = frame(_neg(_Z), _cross(_Y, _neg(_Z)))
        fore = frame(_Z, _cross(_Y, _Z))
        bones[a_index] = _flat(back, head)
        lengths[a_index] = abs(rear)
        bones[b_index] = _flat(fore, head)
        lengths[b_index] = abs(front)

    # -- twelve part bones, each pair a two-link IK chain ------------------
    for slot, entry in enumerate(parts):
        if slot >= NUM_PART_SLOTS:
            raise RigRefused(
                "a Generation 2 rig has %d body-part slots and %d were given"
                % (NUM_PART_SLOTS, len(parts)))
        role, points = entry
        recipe = PART_BONES.get(role)
        if recipe is None:
            raise RigRefused(
                "body-part role %r has no bone placement; the roles with one "
                "are %s" % (role, sorted(PART_BONES)))
        plo, phi = box_of(points)
        pspan = _sub(phi, plo)
        fa, fb, fm, ra, rb = recipe
        joint = _at(plo, pspan, fm)
        for j, (head_frac, right) in enumerate(((fa, ra), (fb, rb))):
            head = _at(plo, pspan, head_frac)
            direction = _sub(joint, head)
            index = NUM_BODY_BONES + 2 * slot + j
            bones[index] = _flat(frame(direction, right), head)
            lengths[index] = _length(direction)

    # **An unpopulated slot gets the identity, never zeros.** Every one of the
    # twenty is a real matrix on 240 of 240 shipped files, and
    # `carbuild.write_main_rig` already refuses a zeroed slot — so leaving a
    # hole here would move a refusal to the writer for no reason.
    for index in range(NUM_BONES):
        if bones[index] is None:
            bones[index] = _flat((_X, _Y, _Z), mid)
            lengths[index] = 0.0

    report = {
        "derived_from": "geometry",
        "defaulted": tuple(defaulted),
        "body_box": (lo, hi),
        "part_slots": len(parts),
        # The honest headline: what an author gains by stating the six.
        "expected_exact_fraction": 0.883 if not defaulted else 0.698,
    }
    return bones, lengths, report


def centreline_from_points(body_points, floor_chain=None, roof_chain=None):
    """A `Centreline` from two 2-bone chains, or `None` when neither is given.

    Each chain is `(head, rear_tip, front_tip)` in the car's own space. Only
    the head's height and the two reaches along Z are read: X and Y are
    overwritten by the derivation, because the segment is on the centerline
    by construction and stating it twice invites the two to disagree.
    """
    if floor_chain is None and roof_chain is None:
        return None
    values = {}
    for name, chain in (("floor", floor_chain), ("roof", roof_chain)):
        if chain is None:
            continue
        head, rear_tip, front_tip = chain
        values["%s_z" % name] = float(head[2])
        values["%s_rear_reach" % name] = abs(float(head[2]) -
                                             float(rear_tip[2]))
        values["%s_front_reach" % name] = abs(float(front_tip[2]) -
                                              float(head[2]))
    return Centreline(**values)
