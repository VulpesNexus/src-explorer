r"""
srcsdk.model.vehicletagcheck — a carried tag anchor is measured against the
geometry it is a claim about, or the build is refused.

**The defect this closes (V-7), and it is a class rather than a car.**
TEST-0108's MUSCLE TYPE 1 CUSTOM shipped four `ExhaustPoints` **byte-identical
to retail `MSCLCAR1`'s**, and its boost flames fired 23.6-34.3 cm outboard of
its own pipe mouths. Nothing was wrong with the tag array: it was structurally
valid, every pointer resolved, every record round-tripped. It described a
different car.

The cause is that `carbuild._place_tags` is **opt-in**. A spec declaring
`tag_positions` has its anchors moved and checked; a spec declaring none
returns at that function's first line, and the carrier's anchors travel into a
vehicle whose geometry has nothing to do with them. So the invariant the writer
was missing is not *"are the tags valid?"* but:

    Any carried tag whose corresponding authored geometry moved must be
    measured against that authored geometry before the build can succeed.

An authored vehicle's geometry is never its carrier's, so **every** carried
anchor on a generated car is in that state. That is why this fires on kinds
nobody complained about as well as on the exhaust: the exhaust is the one
somebody happened to look at.

Why there is no distance gate
-----------------------------
The obvious check — *is this anchor near the geometry it belongs to?* — was
built, calibrated against the retail roster, and **refused**. Over 57 cars the
worst-anchor distance has a median of 5.85 cm, a p90 of 26.5 cm and a maximum
of **103 cm**, so any threshold catching MT1's 23.6 cm also refuses much of
what Criterion shipped. A rule the donor fails is a rule about us.

Why there is no lamp derivation either, and this one is a fresh result
----------------------------------------------------------------------
Deriving a lamp anchor from the authored car's own lamp geometry is the
obvious way to satisfy the invariant without asking the author for anything,
and it was implemented, calibrated against the roster, and **refused**.
`harnesses/tagderive/calibrate.py` derives each kind's anchors from the car's
own geometry and measures them against the anchors that car actually ships:

    rule          n   median     p90      max
    components   43   0.1215   4.3627   4.4971     one anchor per connected
                                                   component of the role
    sides        20   0.1483   4.3674   4.5008     split by the sign of x
    WRONG-ROLE   38   3.8745   4.3701   5.3797     <-- negative control

The control — deriving one kind's anchors from a *different* kind's
geometry — says the rule is locating something real: 12 cm against 3.87 m is
a factor of 32. It is still refused, on two measurements:

* **`GlassPoints` is refuted outright**, median **1.89 m**, max 2.25 m. Retail
  puts those anchors at the window centers and the `glass` role also covers
  headlamp lenses at the front of the car, so the components are not the
  windows. `MSCLCAR4` is the worst.
* **The indicators fail by meters**: `CUPECAR5` 4.36 m, `HEVYCAR2` 4.50 m. The
  failure mode is exact and it kills the premise: a car with a front lamp, a
  side repeater and a rear lamp has *three* indicator clusters and *two*
  anchors, so "a component is a lamp unit" is false on the cars that have a
  repeater, and the count test cannot see it because two of the three
  sometimes merge.

And the rule only ever applied to **43 of about 400** opportunities, because
it needs `mx16MeshFlags` to equal the role bit exactly. A derivation that is
right on a tenth of the roster and 4.5 m wrong on part of the rest is not one
to ship into every authored car. **Recorded here so it is not re-derived.**

The first negative control was worthless and the run said so
-------------------------------------------------------------
It was `sides` with the two sides swapped, and it scored **bit-for-bit
identically** to `sides` — because the measure pairs anchors by nearest, which
is order-blind. A control that varies something the instrument cannot see
measures nothing. What a control has to vary here is the *geometry*.

What IS derived, and it is calibrated
-------------------------------------
The two axle centers, from `maWheelMatrices`, which the spec authors
explicitly. Over the 66 retail cars carrying them: median **0.4 mm**, p90
**1.7 mm**, max **12.1 mm**, against a wrong-end control at **2.7 m** median.
Three orders of magnitude, so this one is a derivation rather than a guess.

Everything else is refused with its reason, and the refusal **quotes the
carrier's own coordinates**, so an author who means to keep them can state them
deliberately — which turns an invisible carry into an authored value that is
visible, diffable and editable. The Explorer's ADOPT CARRIER ANCHORS button
does it for them; `tools.vehicletags --adopt` is the same operation from a
terminal, for a script.
There is deliberately no `carried_tags: {"ExhaustPoints": "it's fine"}` escape:
that would put the defect back behind one word.

Stdlib-only. Layer 3.
"""
import collections

from ..codecs import bgvmodel


class TagStale(ValueError):
    """A carried tag this writer will not ship, carrying the reason."""


#: The two kinds derived from `maWheelMatrices`, and which end each takes.
AXLE_END = {"FrontAxleCentre": "front", "RearAxleCentre": "rear"}

#: How far apart two wheels' `z` may be and still be one axle.
#:
#: **Measured, and the two populations do not overlap.** Over the 67 retail
#: cars' 104 non-zero gaps between consecutive wheel `z` values: every gap
#: *within* an axle is at most **7.19 mm** (34 of them) and every gap *between*
#: axles is at least **1.214 m** (70 of them) — a factor of 169. This sits 14x
#: above the largest within-axle spread and 12x below the smallest between-axle
#: gap, so it is a reading of that separation rather than a threshold fitted to
#: make a case pass.
#:
#: It has to be a cluster and not an equality test: `MSCLCAR3`'s front wheels
#: sit at z 1.1519 and 1.1568, and comparing for equality put one of them in
#: the rear group and moved that car's rear axle center **0.89 m**.
AXLE_CLUSTER = 0.1

#: Why a kind cannot be derived, in the words a modeler needs — a refusal
#: that explains the wrong reason sends somebody to look in the wrong place.
#: Every tag kind that is not an axle center is in here, because the lamp
#: derivation was measured and refused; see the module docstring.
UNDERIVABLE = {
    "ExhaustPoints":
        "a pipe mouth is modelled inside the body shell and no mesh role names "
        "it, so nothing in the authored geometry says where the exhaust is. "
        "This is the anchor that fired 23.6-34.3 cm outboard on TEST-0108's "
        "MT1 (V-7).",
    "FrontLights":
        "deriving a lamp anchor from the lamp's own geometry was measured "
        "against the retail roster and refused: median 12 cm but 4.5 m on the "
        "cars with a side repeater, on 43 of about 400 opportunities.",
    "RearLights":
        "deriving a lamp anchor from the lamp's own geometry was measured "
        "against the retail roster and refused; see FrontLights.",
    "BrakeLights":
        "deriving a lamp anchor from the lamp's own geometry was measured "
        "against the retail roster and refused; see FrontLights.",
    "ReverseLights":
        "deriving a lamp anchor from the lamp's own geometry was measured "
        "against the retail roster and refused; see FrontLights.",
    "LeftIndicators":
        "a car with a front lamp, a side repeater and a rear lamp has three "
        "indicator clusters and two anchors, so no rule that counts clusters "
        "can place them -- 4.36 m out on CUPECAR5.",
    "RightIndicators":
        "a car with a front lamp, a side repeater and a rear lamp has three "
        "indicator clusters and two anchors, so no rule that counts clusters "
        "can place them -- 4.50 m out on HEVYCAR2.",
    "GlassPoints":
        "the `glass` mesh role covers headlamp lenses as well as windows, so "
        "the window centres cannot be recovered from it: median 1.89 m against "
        "retail's own anchors.",
    "RunningLights":
        "`EB4VehicleTags` has a RunningLights kind and `mx16MeshFlags` has no "
        "running-light bit, so the authored geometry cannot name the lamp.",
    "SteamPoints":
        "steam comes out of a radiator, which is not a mesh role.",
    "FirePoints":
        "a fire anchor is an engine-bay position and no mesh role names the "
        "engine bay.",
    "StrobePoints":
        "no Burnout 3 PS2 car authors this kind, so there is nothing measured "
        "to derive from.",
    "BluesAndTwos": "no Burnout 3 PS2 car authors this kind.",
    "RedsAndTwos": "no Burnout 3 PS2 car authors this kind.",
    "FrontArticulationPoint": "no Burnout 3 PS2 car authors this kind.",
    "RearArticulationPoint": "no Burnout 3 PS2 car authors this kind.",
}


def components(meshes):
    """Connected components of a set of meshes, as lists of vertex positions.

    Two vertices are connected when a triangle names both, and vertices are
    welded by exact position first because `carbuild._merge_by_material`
    concatenates several source meshes into one.

    **Nothing in the build path calls this.** It is what the lamp derivation
    was built on, it is kept because `harnesses/tagderive/calibrate.py` is the
    evidence for refusing that derivation, and a harness whose subject has been
    deleted proves nothing. It is also the right primitive if somebody finds a
    rule that survives the roster.
    """
    weld, points, remap = {}, [], []
    for mesh in meshes:
        base = []
        for v in mesh.vertices:
            key = (round(v[0], 6), round(v[1], 6), round(v[2], 6))
            idx = weld.get(key)
            if idx is None:
                idx = len(points)
                weld[key] = idx
                points.append(tuple(float(c) for c in v))
            base.append(idx)
        remap.append(base)

    parent = list(range(len(points)))

    def find(a):
        while parent[a] != a:
            parent[a] = parent[parent[a]]
            a = parent[a]
        return a

    for mesh, base in zip(meshes, remap):
        for tri in mesh.triangles:
            for x, y in ((tri[0], tri[1]), (tri[1], tri[2])):
                ra, rb = find(base[x]), find(base[y])
                if ra != rb:
                    parent[rb] = ra

    groups = collections.OrderedDict()
    for i in range(len(points)):
        groups.setdefault(find(i), []).append(points[i])
    return list(groups.values())


def axle_centre(wheel_matrices, end):
    """`(0, mean y, mean z)` of the wheels on one axle, or None.

    A `RwMatrixTag` is right, up, at, translation, so the translation is
    indices 9, 10, 11. Wheels are clustered by `z` at `AXLE_CLUSTER`; the
    **front** axle is the frontmost cluster and the **rear** is every wheel
    that is not in it, which is what puts a six-wheeled truck's rear center at
    the mean of its two rear axles. Measured on `HEVYCAR7`: retail states
    -2.5083 and the two rear axles sit at -3.1781 and -1.8383, whose mean is
    -2.5082.

    The x is **zero rather than the mean**: all 66 retail axle centers sit on
    the center line, and averaging two wheels that are not quite symmetric
    would put it fractionally off for no reason.
    """
    rows = [m for m in wheel_matrices or () if m is not None and len(m) >= 12]
    if len(rows) < 2:
        return None
    zs = sorted(m[11] for m in rows)
    if zs[-1] - zs[0] < AXLE_CLUSTER:
        return None                      # one axle: no front/rear to tell apart
    front_z = zs[-1]
    front = [m for m in rows if front_z - m[11] <= AXLE_CLUSTER]
    on = front if end == "front" else [m for m in rows if m not in front]
    if not on:
        return None
    return (0.0,
            sum(m[10] for m in on) / float(len(on)),
            sum(m[11] for m in on) / float(len(on)))


#: One row per tag kind the carrier declares anchors for. `state` is exactly
#: one of `AUTHORED`, `DERIVED`, `MISMATCH` or `STALE`; a `STALE` row is a
#: refusal and a `MISMATCH` is one the author can act on — it names both
#: counts and the two routes — and
#: carries the sentence that explains it.
Finding = collections.namedtuple("Finding", "kind state count reason positions")


def carried_by_kind(tail_carrier):
    """`{kind name: [tag, ...]}` for every kind the carrier declares."""
    out = collections.defaultdict(list)
    for tag in bgvmodel.tag_points(tail_carrier):
        out[bgvmodel.TAG_KINDS[tag.kind]].append(tag)
    return out


def findings(spec, tail_carrier):
    """One `Finding` per tag kind the tail carrier declares anchors for.

    Writes nothing and raises nothing: the caller decides what a `STALE` row
    means, so a reporting surface can list them all rather than stopping at the
    first one an author has to fix.
    """
    carried = carried_by_kind(tail_carrier)
    stated = set(spec.tag_positions or ())
    out = []
    for kind in bgvmodel.TAG_KINDS:
        rows = carried.get(kind) or []
        if not rows:
            continue
        if kind in stated:
            # **A count the carrier cannot take is a MISMATCH, not an
            # answer.** `model.carbuild._place_tags` refuses when the spec's
            # count differs from the carrier's — *"changing a count would
            # move the array"* — and this row said `AUTHORED` regardless,
            # so every reporting surface called it answered and the refusal
            # arrived out of the writer at build time.
            #
            # Measured on the SHIPPED reference example: its Blender
            # `authoring.json` places 2 BrakeLights, 2 ExhaustPoints and 1
            # GlassPoint where its own carrier CUPECAR1 declares 3, 4 and 6 --
            # so pressing *Import from Blender...* once, which merges those
            # decisions, made the example unbuildable and nothing said so
            # until `BuildRefused`.
            want = len(spec.tag_positions[kind])
            if want != len(rows):
                out.append(Finding(
                    kind, "MISMATCH", len(rows),
                    "this car places %d %s anchor(s) and the carrier declares "
                    "%d. The writer moves the anchors a carrier already has "
                    "and cannot change how many there are, so either place %d "
                    "of them, or choose a carrier that declares %d."
                    % (want, kind, len(rows), len(rows), want), None))
                continue
            out.append(Finding(
                kind, "AUTHORED", len(rows),
                "the spec states %d position(s) for this kind" % want, None))
            continue
        if kind in AXLE_END:
            centre = axle_centre(spec.wheel_matrices, AXLE_END[kind])
            if len(rows) != 1:
                out.append(Finding(
                    kind, "STALE", len(rows),
                    "the carrier declares %d %s and an axle has one centre -- "
                    "all 66 retail cars carrying this kind carry exactly one. "
                    "State them under `tag_positions`." % (len(rows), kind),
                    None))
                continue
            if centre is None:
                out.append(Finding(
                    kind, "STALE", 1,
                    "the carrier declares a %s and this car's wheel matrices "
                    "do not resolve two distinct axles, so there is nothing to "
                    "derive it from. State it under `tag_positions`." % kind,
                    None))
                continue
            out.append(Finding(
                kind, "DERIVED", 1,
                "derived from this car's own %s wheels: (0, %.4f, %.4f). "
                "Measured against the 66 retail cars carrying this kind, the "
                "rule reproduces Criterion's own value to a median of 0.4 mm "
                "(max 12.1 mm) against a wrong-end control at 2.7 m."
                % (AXLE_END[kind], centre[1], centre[2]), [centre]))
            continue
        why = UNDERIVABLE.get(kind, "no authored geometry names this kind")
        out.append(Finding(
            kind, "STALE", len(rows),
            "the carrier declares %d %s and %s So they are the carrier's "
            "coordinates in a car that did not author them, and this writer "
            "will not ship an anchor nothing has measured. State them under "
            "`tag_positions`; the carrier's own are %s, so keeping them is a "
            "decision you can write down."
            % (len(rows), kind, why,
               ", ".join("(%.4f, %.4f, %.4f)" % tuple(t.position)
                         for t in rows)),
            None))
    return out


def resolve(spec, tail_carrier):
    """`(tag_positions, report)` — every carried kind measured or refused.

    Returns the `tag_positions` mapping `carbuild.build` should use: whatever
    the spec stated, plus a derived entry for each axle center. Raises
    `TagStale` naming **every** stale kind at once rather than the first,
    because an author fixing them one build at a time is an author running
    seven builds.
    """
    rows = findings(spec, tail_carrier)
    stale = [f for f in rows if f.state == "STALE"]
    if stale:
        raise TagStale(
            "%d carried tag kind(s) describe geometry this car does not "
            "author:\n\n%s\n\nThis is the defect class behind V-7: a carried "
            "tag was never measured against its own geometry, so a valid array "
            "can point at another car's lamps. Nothing here is a format limit "
            "-- each one is a position you can state.\n\nTwo ways, and "
            "both of them are buttons: add an EMPTY per anchor in Blender's "
            "Burnout sidebar and set its Anchor, which puts them on your own "
            "bodywork; or press ADOPT CARRIER ANCHORS in the Vehicle "
            "authoring tab to keep this carrier's, deliberately and visibly "
            "in the project."
            % (len(stale),
               "\n\n".join("  %s -- %s" % (f.kind, f.reason) for f in stale)))

    positions = dict(spec.tag_positions or {})
    for f in rows:
        if f.state == "DERIVED":
            positions[f.kind] = f.positions
    report = [{"kind": f.kind, "state": f.state, "count": f.count,
               "reason": f.reason} for f in rows]
    return (positions or None), report
