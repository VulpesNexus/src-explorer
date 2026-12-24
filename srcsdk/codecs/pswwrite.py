r"""
srcsdk.codecs.pswwrite — the substituting `.psw` collision writer.

**One subsystem, named exactly.** This is not "a `.psw` writer". It re-emits a
streamed world with **one unit's collision sector** replaced from the model and
every other byte carried from the source. Two further span substitutions were
added beside it, `apply_corona` (a corona's position, reached from a bundle by
`tools.trackimport`, `test_coronas`) and `apply_instance`. Render payloads, the
PVS, the unit headers and the texture arena are untouched and unreachable from
here — `model.encoders` grades a generating `.psw` writer
`ps2-dma-chain`, Category A / `Missing.VALIDATION` since 2026-09-03 (it read
*"Category C with byte-exactness `Kind.UNKNOWABLE`"* before), and **nothing in
this module moves it**: the chain writer is `model/tier1.py` and the placer is
`codecs/pswrelayout.py`, neither of which is reached from here.

What it is for
--------------
::

    decode .psw -> edit a collision sector -> write -> decode again
                -> the edit survived, and nothing else moved

The three arrays a sector is made of already have byte-exact encoders in
`model.collision` (`vertex_bytes`, `poly_bytes`, `tree_bytes`), proven on
22,618 of 22,618 trees since the day the tree walk closed. **They had nowhere
to put their output.** This module is that destination and almost nothing else:
placement comes from `codecs.psw.PswCodec.spans`, which already owns every
collision extent, and the file is rebuilt by running that ledger backward.

The authoring surface, and why it stops where it does
-----------------------------------------------------
`EDITABLE` here means *the writer will place it*, and every other field of a
sector is a refusal with a reason:

``tag``     `SRCCollisionPoly`'s low half-word — the surface kind.
            **Safe unconditionally**: the BSP partitions polygons by their
            *index*, so changing an attribute of a polygon cannot invalidate
            any node of the tree. 13–16 distinct values per retail track.

``flags``   the high half-word. Same argument, same guarantee. Four distinct
            values per track.

``position``  a vertex's x/y/z. **Safe only with the branch bounds repaired**,
            which `repair_bounds` does — see below. The fourth float is
            carried, never authored: nothing has read it.

Everything else is refused, and the refusals are of two different kinds, which
`REFUSALS` keeps apart:

* *"writing this independently would create an invalid world"* — adding or
  removing a vertex or a polygon, changing a polygon's vertex indices,
  reordering polygons, or editing the tree. Each of these changes what the
  leaves partition, and a leaf addresses its polygons as a **contiguous index
  range**; the partition was chosen by `ctbuild.c`'s plane search for the old
  geometry and only that search can choose a new one. **B1B2-14.**
* *"nobody has read this"* — `RpCollBSPTree.pad` and the revision-B
  `stale_leaf_ptr`. They are carried verbatim and the writer will not author
  what it cannot restore faithfully.

Why moving a vertex is safe once the bounds are repaired
--------------------------------------------------------
A branch stores `leftValue` and `rightValue`, and they **overlap** — RW 3.1's
own comment in `plugin/collis/ctbsp.c` says so: *"Note: leftValue > rightValue
as these mean value for left and right sector respectively."* Measured over
**28,457 of 28,457 branches** across a Burnout 1 and a Burnout 2 retail track:

    leftValue  >= max(axis coordinate over the LEFT subtree's polygons)   100.00%
    rightValue <= min(axis coordinate over the RIGHT subtree's polygons)  100.00%

They are bounds, and they are **not tight** — 4% of them are slack by up to
215 world units. So they cannot be *regenerated*; the original slack is a
choice `FindDividingPlane` made and this module has no business reproducing it.
What it does instead is **repair**: raise `leftValue` and lower `rightValue`
only as far as the moved geometry requires, carrying the slack.

That direction is the safe one, and `ctbsp.c` proves it rather than suggesting
it. `RpCollBSPTreeForAllIntersectionsBBox` descends::

    if (GETCOORD(box->inf, branch->type) < branch->leftValue) {
        go left;
        if (GETCOORD(box->sup, branch->type) >= branch->rightValue)
            also visit right;
    } else {
        /* Must be completely on right */
        go right;
    }

Raising `leftValue` moves cases **into** the left branch and **out of** the
`else` that visits only the right; lowering `rightValue` adds the right side to
more queries. Both widen what is visited and neither can remove a subtree from
a query that used to reach it. The line traversal has the same shape. So a
repaired tree is **conservative**: it may test a few more polygons than
Criterion's would, and it can never miss one.

**It is therefore not byte-exact after a vertex edit, and that is correct.**
A mutation test that demanded byte locality here would be demanding that a
derived field not follow its source.

**Nothing this module writes has been run.** Not on hardware, not in an
emulator. Every claim above is static, and two of them are first-party source
rather than inference; none of that is a boot.
"""
import struct

from ..bin.binio import BinaryError
from ..core import spans as spans_mod
from ..model import collision as collision_mod


class CollisionNotWritable(BinaryError):
    """An edit this writer will not place, and the message says which kind.

    Its own class because the two failure modes downstream are different: a
    caller may show a user *"the SDK cannot do this yet"* and *"doing this
    would break the world"* very differently, and `model.registry` grades them
    `sdk` and `engine` respectively.
    """


#: The fields of a `CollisionSector` this writer will place, with what makes
#: each safe. Read by `refusal_for` and by the documentation generator, so the
#: contract cannot be stated twice and drift.
EDITABLE_FIELDS = {
    "tag": "SRCCollisionPoly's low half-word. The BSP partitions polygons by "
           "index, so a per-polygon attribute cannot invalidate any node",
    "flags": "the high half-word; identical argument to `tag`",
    "position": "a vertex's x/y/z, with the branch bounds repaired "
                "conservatively -- see the module docstring",
}

#: What the writer refuses, and **why** — `semantic` when writing it would
#: produce an invalid world, `unread` when nobody has decoded it.
#:
#: **The distinction is the deliverable.** *"I do not know how to write this"*
#: and *"writing this alone would break the world"* look the same from a
#: caller and have opposite futures: the first is implementation work, the
#: second is `ctbuild.c` and stays refused until a builder exists (**B1B2-14**).
REFUSALS = {
    "vertex_count": ("semantic",
                     "adding or removing a vertex changes the array's extent, "
                     "and every pointer after it in the unit is fixed"),
    "polygon_count": ("semantic",
                      "the leaves address polygons as contiguous index ranges; "
                      "changing how many there are changes what they partition"),
    "indices": ("semantic",
                "a polygon's a/b/c decide which triangle it is, so the leaf it "
                "was sorted into was chosen for a different triangle"),
    "polygon_order": ("semantic",
                      "a leaf is (first_polygon, count) -- reordering the array "
                      "silently re-assigns polygons to leaves"),
    "tree": ("semantic",
             "the partition is `ctbuild.c`'s plane search over the old "
             "geometry; only that search can choose a new one (B1B2-14)"),
    "revision": ("semantic",
                 "the revision is how the file stores its leaves, not a "
                 "preference -- the loader's arithmetic decides it"),
    "pad": ("unread",
            "RpCollBSPTree.pad is uninitialised exporter scratch; carried "
            "verbatim and never authored"),
    "stale_leaf_ptr": ("unread",
                       "what a revision-B tree happens to hold in leafNodes; "
                       "carried for the same reason as `pad`"),
}


def _span_owner(unit_index, part):
    return "psw/unit[%d]/collision/%s" % (unit_index, part)


def source_sector(world, unit_index):
    """The sector as the **file** states it, or None.

    Read fresh from `world.blob` every time rather than cached, so a caller
    that has already applied one edit compares against the current bytes and
    not against a snapshot from before it.
    """
    for unit in world.units:
        if unit.index == unit_index:
            return unit.collision_sector(world)
    return None


def _unit(world, unit_index):
    for unit in world.units:
        if unit.index == unit_index:
            return unit
    raise CollisionNotWritable("this world has no unit %d" % unit_index,
                               path="psw/collision")


def refusal_for(source, edited):
    """`(field, kind, reason)` for the first structural difference, or None.

    **Checked against the source sector, never against a schema.** The
    question is not *"is this a well-formed sector?"* but *"is this the same
    sector with different values in the places the writer may place?"* — and
    only the file can answer that.
    """
    if len(edited.vertices) != len(source.vertices):
        return ("vertex_count",) + REFUSALS["vertex_count"]
    if len(edited.polys) != len(source.polys):
        return ("polygon_count",) + REFUSALS["polygon_count"]
    for i, (a, b) in enumerate(zip(source.polys, edited.polys)):
        if a.indices() != b.indices():
            kind, why = REFUSALS["indices"]
            return ("indices", kind,
                    "%s -- polygon %d reads %r and the file states %r"
                    % (why, i, b.indices(), a.indices()))
    st, et = source.tree, edited.tree
    if (st is None) != (et is None):
        return ("tree",) + REFUSALS["tree"]
    if st is not None:
        if st.revision != et.revision:
            return ("revision",) + REFUSALS["revision"]
        if len(st.branches) != len(et.branches) or \
                len(st.leaves) != len(et.leaves):
            return ("tree",) + REFUSALS["tree"]
        if list(st.leaves) != list(et.leaves):
            return ("polygon_order",) + REFUSALS["polygon_order"]
        # Everything of a branch except its two float bounds is structure.
        for i, (a, b) in enumerate(zip(st.branches, et.branches)):
            if a[:5] != b[:5]:
                kind, why = REFUSALS["tree"]
                return ("tree", kind,
                        "%s -- branch %d changed shape" % (why, i))
        if st.pad != et.pad:
            return ("pad",) + REFUSALS["pad"]
        if st.stale_leaf_ptr != et.stale_leaf_ptr:
            return ("stale_leaf_ptr",) + REFUSALS["stale_leaf_ptr"]
    return None


def _subtree_extent(tree, sector, node, is_leaf, axis):
    """`(min, max)` of one axis under a node — `model.collision`'s answer.

    Kept as a name here because this module's docstring and `repair_bounds`
    both talk about it, and delegating rather than restating is why a second
    caller (`model.collisionbuild.bounds_hold`, which asks the *inverse*
    question about a generated tree) cannot drift from this one. `tree` is
    accepted and ignored: it is `sector.tree`, and taking both would let a
    caller pass a tree that is not the sector's.
    """
    del tree
    return collision_mod.subtree_extent(sector, node, is_leaf, axis)


def repair_bounds(sector):
    """Widen every branch bound that the sector's geometry has outgrown.

    Returns the number of branches changed. **Only ever widens** — `leftValue`
    rises and `rightValue` falls — so the original slack is carried and the
    tree stays conservative under `ctbsp.c`'s traversal. Tightening would be
    the unsafe direction and this function cannot express it.
    """
    tree = sector.tree
    if tree is None:
        return 0
    changed = 0
    for i, (axis, l_leaf, r_leaf, l_idx, r_idx, lv, rv) in \
            enumerate(tree.branches):
        _lo, l_hi = _subtree_extent(tree, sector, l_idx, l_leaf, axis)
        r_lo, _hi = _subtree_extent(tree, sector, r_idx, r_leaf, axis)
        new_lv = lv if l_hi == float("-inf") else max(lv, l_hi)
        new_rv = rv if r_lo == float("inf") else min(rv, r_lo)
        # float32 round trip: the file stores singles, so a value that only
        # differs below float32 resolution is the same value and rewriting it
        # would report a change nobody made.
        new_lv = struct.unpack("<f", struct.pack("<f", new_lv))[0]
        new_rv = struct.unpack("<f", struct.pack("<f", new_rv))[0]
        if new_lv != lv or new_rv != rv:
            tree.branches[i] = (axis, l_leaf, r_leaf, l_idx, r_idx,
                                new_lv, new_rv)
            changed += 1
    return changed


def apply_sector(world, unit_index, edited, repair=True, ring=True):
    """Place an edited `CollisionSector` into `world.blob`. Returns a summary.

    Mutates the blob in place, so `build()` picks the change up through the
    ledger with no further plumbing — the idiom `codecs.bgd` and `codecs.sgd`
    both use.

    **Every check runs before any byte is written.** A refused edit leaves the
    file byte-identical, which is what makes an import reversible by
    construction rather than by a backup copy.

    **A place is what gets edited, not a ring slot** — and the first version of
    this function wrote one slot. A Generation 0 `.psw` re-streams each unit
    three or four times so the DVD head never seeks back across a lap, and
    `world.collision_sectors()` correctly reports **one sector per place**; so a
    sector arrives keyed by its place's *canonical* unit index and writing only
    that unit leaves the other copies holding the old surface. Measured on
    `EU2.PSW` place 0: the edit landed on unit 0 and units **47, 94 and 141**
    kept the original tag — a track whose collision changes depending which
    lap you are on. The test suite could not see it, because it re-reads the
    same place it wrote.

    So the edit is applied to the canonical unit **and every unit that repeats
    it**. `ring=False` writes one slot, for a caller that genuinely means one.
    Generation 1 is unaffected either way: 0 of its 4,785 units repeat.
    """
    from .psw import require_authorable
    require_authorable(world, 'apply_sector')
    unit = _unit(world, unit_index)
    if ring:
        copies = [u.index for u in world.units if u.repeat_of == unit.index]
        if copies:
            # Validate against the canonical unit first, so a refusal still
            # leaves the file byte-identical rather than half-written.
            out = apply_sector(world, unit.index, edited, repair=repair,
                               ring=False)
            for other in copies:
                apply_sector(world, other, edited, repair=repair, ring=False)
            out["ring_copies"] = len(copies)
            return out
    source = unit.collision_sector(world)
    if source is None:
        raise CollisionNotWritable(
            "unit %d declares no collision sector" % unit_index,
            path="psw/collision")
    refusal = refusal_for(source, edited)
    if refusal is not None:
        field, kind, why = refusal
        raise CollisionNotWritable(
            "%s cannot be written: %s%s"
            % (field, why,
               "" if kind == "semantic" else " (nobody has read this field)"),
            path=_span_owner(unit_index, field))

    fields = unit.collision or {}
    vertex_at = unit.offset + unit.rel(fields.get("vertices") or 0)
    poly_at = unit.offset + unit.rel(fields.get("polys") or 0)
    tree_at = unit.offset + unit.rel(unit.collision_tree or 0)

    moved = [i for i, (a, b) in enumerate(zip(source.vertices, edited.vertices))
             if tuple(a[:3]) != tuple(b[:3])]
    # **The fourth float is carried, never authored.** Nothing has read it, and
    # a caller supplying a whole sector should not be able to change it by
    # accident — so it comes from the source on every vertex.
    edited.vertices = [tuple(list(b[:3]) + [a[3] if len(a) > 3 else 0.0])
                       for a, b in zip(source.vertices, edited.vertices)]

    repaired = 0
    if moved and repair:
        repaired = repair_bounds(edited)

    blob = world.blob
    if not isinstance(blob, bytearray):
        blob = bytearray(blob)
        world.blob = blob

    e = world.endian
    _splice(blob, vertex_at, collision_mod.vertex_bytes(edited, e))
    _splice(blob, poly_at, collision_mod.poly_bytes(edited, e))
    if edited.tree is not None and unit.collision_tree:
        # `tree_bytes` takes the pointer **as the file stores it** — absolute
        # on Burnout 1, unit-relative on Burnout 2 — because both revisions
        # write `branchNodes` back out as a pointer of the same kind. Passing
        # the resolved offset would round-trip Burnout 1 wrongly.
        _splice(blob, tree_at,
                collision_mod.tree_bytes(edited, unit.collision_tree, e))

    return {"unit": unit_index, "vertices_moved": len(moved),
            "branches_repaired": repaired,
            "polygons": len(edited.polys), "vertices": len(edited.vertices)}


#: The `B2CoronaTag` members this writer will place, with what makes each
#: safe. Read by `apply_corona` and by `model.trackedit`, so the contract is
#: stated once.
#:
#: **Every one of these is safe for the same structural reason**, and it is a
#: much shorter argument than collision's: a corona array is a fixed-length
#: run of 48-byte records at an offset the unit states, nothing indexes into a
#: tag, and no other structure is derived from one. So a field write can
#: invalidate nothing — there is no tree to repair, no partition to preserve
#: and no length to relayout. That is why coronas are authorable while
#: collision needed `repair_bounds` and still refuses six things.
CORONA_EDITABLE_FIELDS = {
    "flash_type": "mnFlashType. Writable because its DOMAIN is closed and "
                  "integral -- exactly {0, 1, 2, 3, 4} over 74,306 tags in "
                  "five PS2 builds, with no value outside it anywhere. What "
                  "each value DOES is still unmeasured and no enumeration is "
                  "declared for it in any build's DWARF, so a caller picks one "
                  "by copying a corona whose behavior they want. A value "
                  "outside the domain is REFUSED, not noted -- the opposite of "
                  "u1, because this one is an integer with five observed "
                  "states rather than a float something compares",
    "u1": "Criterion's own name for an anonymous union at +20, and a union "
          "has no single meaning to give it a better one. Writable because "
          "its DOMAIN is measured rather than its meaning: over 74,306 tags "
          "in five PS2 builds every value is a finite float, and the "
          "population is conditioned on corona type -- a seven-value palette "
          "on coronaspotglow, three values on coronastar, a continuous "
          "1.56..12.05 on coronareflected. A value outside the type's own "
          "population is noted and written, not refused",
    "position": "mPos. A corona is a placement and this is the placement; "
                "moving one moves a light bloom and nothing else",
    "view_distance": "mrViewDistance, the cull range. 8 distinct values over "
                     "167,148 corpus tags (100..800), so it is an authored "
                     "choice from a small palette rather than a computed one",
    "size_x": "mrSizeX, the sprite size. 14 distinct values, 1..15",
    "colour": "mrRed/mrGreen/mrBlue, written together because a color is "
              "one gesture. **0..128, not 0..255** -- the GS convention, and "
              "no corpus tag exceeds 128 on any channel",
    "flash_frequency": "mrFlashFrequency. Criterion's own name, and the "
                       "value is a plain scalar the engine reads",
    "flash_phase": "mrFlashPhase, likewise",
}

#: What the corona writer refuses, on the same two grounds as `REFUSALS`.
#:
#: **Both are `unread`, and neither is `semantic`** — which is the useful
#: part. Nothing about a corona is unsafe to write; what is missing is
#: *knowledge of what two of its fields mean*. Both rows become editable the
#: day somebody measures them, and no builder has to be written first.
CORONA_REFUSALS = {
    "type": ("semantic",
             "which of `mnNumCoronas[4]`/`mpCoronas[4]` this tag lives in. "
             "Changing it means moving the record between two counted arrays, "
             "which changes both their lengths -- a relayout, not a "
             "field write"),
    "index": ("semantic", "the tag's position inside its own array; same "
                          "argument as `type`"),
}


def apply_corona(world, unit_index, corona_type, index, edited):
    """Place edited fields of one `B2CoronaTag` into `world.blob`.

    Identity is `(unit, type, index)` — what the file states — never the
    row's position in a bundle list, which changes the moment any earlier
    array grows.

    Mutates the blob in place so `build()` picks the change up through the
    ledger, the same idiom `apply_sector` uses. **Every check runs before any
    byte is written**, so a refused edit leaves the file byte-identical.

    Unlike `apply_sector` there is no ring argument: coronas are Generation 1
    only (`psw.StreamedWorld.declares_coronas`) and **0 of 4,785 Burnout 2
    units repeat**, so there is no second slot to keep in step. If a
    Generation 0 corona format is ever read, that assumption has to be
    revisited rather than inherited.
    """
    from .psw import require_authorable
    require_authorable(world, 'apply_corona')
    from . import psw as psw_mod

    unknown = [k for k in edited if k not in psw_mod.CORONA_SCHEMA]
    if unknown:
        kind, why = CORONA_REFUSALS.get(
            unknown[0], ("unread", "no member of B2CoronaTag is called this"))
        raise CollisionNotWritable(
            "cannot write corona field %r (%s): %s" % (unknown[0], kind, why),
            path="psw/coronas")

    tag = None
    for candidate in world.corona_tags():
        if (candidate.unit == unit_index and candidate.type == corona_type
                and candidate.index == index):
            tag = candidate
            break
    if tag is None:
        raise CollisionNotWritable(
            "no corona (unit %d, type %d, index %d) in this world"
            % (unit_index, corona_type, index), path="psw/coronas")

    # **No span check is needed here, and an earlier revision of this comment
    # claimed one that was never written.** `build()` checks that every
    # collision array has a span because a *replacement part* is keyed by
    # owner; this writer instead mutates `world.blob` in place, and
    # `SpanLedger.reconstruct` copies each span's bytes straight out of the
    # blob it is handed. `verify()` refuses a ledger with a gap, so every byte
    # of the file is inside some span and a corona edit is carried by whichever
    # span covers it whether or not `psw/unit[N]/coronas[k]` was claimed
    # separately. The no-gaps invariant is what makes that true; without it
    # this would need the check the old comment described.
    # **`u1` is bounded, not named.** It is an anonymous union, so there is no
    # single meaning to check a value against — but there is a measured
    # domain per corona type, and a value outside it is worth saying out loud.
    # Noted rather than refused, for the reason the fade pair is: this is a
    # float something compares, not an enumeration.
    notes = []
    if "u1" in edited:
        try:
            u = float(edited["u1"])
        except (TypeError, ValueError):
            raise CollisionNotWritable(
                "corona field 'u1' takes a float; the union's float arm is "
                "the one all 74,306 shipped tags use", path="psw/coronas")
        attested = psw_mod.CORONA_U1_ATTESTED.get(corona_type, ())
        span = psw_mod.CORONA_U1_RANGE.get(corona_type)
        if attested and u not in attested:
            notes.append(
                "u1 %g is not one of the %d values %s carries in the corpus "
                "(%s)" % (u, len(attested),
                          psw_mod.CORONA_TYPES[corona_type]
                          if corona_type < len(psw_mod.CORONA_TYPES)
                          else corona_type,
                          ", ".join("%g" % v for v in attested)))
        elif span and not (span[0] <= u <= span[1]):
            notes.append("u1 %g is outside the %g..%g this corona type "
                         "spans in the corpus" % (u, span[0], span[1]))
        elif attested is None and span is None:
            notes.append("u1 written on corona type %d, which carries no tag "
                         "anywhere in the corpus" % corona_type)

    if "flash_type" in edited:
        try:
            ft = int(edited["flash_type"])
        except (TypeError, ValueError):
            raise CollisionNotWritable(
                "corona field 'flash_type' takes an integer",
                path="psw/coronas")
        if ft not in psw_mod.CORONA_FLASH_TYPES:
            raise CollisionNotWritable(
                "mnFlashType %d is outside the domain the corpus states -- "
                "every one of 74,306 shipped tags carries one of %s. The "
                "field's meaning is unmeasured, so a value nothing has ever "
                "carried is refused rather than written."
                % (ft, ", ".join(str(v) for v in psw_mod.CORONA_FLASH_TYPES)),
                path="psw/coronas")
        seen = psw_mod.CORONA_FLASH_BY_TYPE.get(corona_type)
        if seen is not None and ft not in seen:
            notes.append(
                "mnFlashType %d is in the format's domain but no %s carries "
                "it in the corpus (it carries %s)"
                % (ft, psw_mod.CORONA_TYPES[corona_type]
                   if corona_type < len(psw_mod.CORONA_TYPES) else corona_type,
                   ", ".join(str(v) for v in seen)))

    payloads = []
    for field, value in edited.items():
        offset, fmt = psw_mod.CORONA_SCHEMA[field]
        # `3f` takes three values, `f` and `I` take one. The count comes from
        # the schema rather than from the caller's argument, so passing two
        # floats to a three-float field is a refusal and not a short write.
        want = int(fmt[:-1]) if fmt[:-1].isdigit() else 1
        cast = int if fmt.endswith("I") else float
        values = ([cast(value)] if want == 1
                  else [cast(v) for v in value])
        if len(values) != want:
            raise CollisionNotWritable(
                "corona field %r takes %d value(s), got %d"
                % (field, want, len(values)), path="psw/coronas")
        payloads.append((tag.offset + offset,
                         struct.pack(world.endian + fmt, *values)))

    blob = world.blob
    if not isinstance(blob, bytearray):
        world.blob = blob = bytearray(blob)
    for at, payload in payloads:
        _splice(blob, at, payload)
    return {"unit": unit_index, "type": corona_type, "index": index,
            "offset": tag.offset, "fields": sorted(edited),
            "bytes": sum(len(p) for _at, p in payloads),
            "notes": notes,
            "span": "psw/unit[%d]/coronas[%d]" % (unit_index, corona_type)}


#: The `InstancePlacement` fields this writer will place.
#:
#: **Safe for the same structural reason coronas are**: an instance matrix is a
#: fixed 64-byte record in a counted run at an offset the unit states, nothing
#: indexes into one, and nothing is derived from one. A field write can
#: invalidate nothing — no tree, no partition, no length.
#:
#: `transform` is one row rather than twelve because a placement is one
#: gesture, the same argument `logical.props[].transform` makes: licensing the
#: basis separately from the position invites a position written without the
#: rotation it was measured against.
INSTANCE_EDITABLE_FIELDS = {
    "transform": "the 4x3 row-major placement -- three basis vectors and a "
                 "position. Written together, through psw.INSTANCE_SCHEMA's "
                 "per-array float indices, so the Criterion record's slot-3 "
                 "axes and the stock RwMatrixTag's slot-2 axes cannot be "
                 "confused",
    "colour": "the per-instance RGBA the Criterion record carries, one byte "
              "in slot 2 of each quadword. **`instance` only** -- a lit "
              "placement is a stock RwMatrixTag and has no color field, so "
              "asking for one there is refused rather than written into a pad",
}

#: What the instance writer refuses.
INSTANCE_REFUSALS = {
    "kind": ("semantic",
             "which of mpInstanced/mpLitInstanced declared this placement. "
             "Moving a record between the two arrays changes both their "
             "lengths and their layouts -- a relayout, not a field "
             "write"),
    "slot": ("semantic",
             "which .pss instanced object this places. The slot is the "
             "record's position in a PSSInstanceInfo array whose run lengths "
             "are mnNumLTMs; re-pointing it means moving the matrix into a "
             "different run"),
    "index": ("semantic", "the matrix's position inside its own slot's run; "
                          "same argument as `slot`"),
    "pad": ("unread",
            "the fourth float of each quadword on a lit placement, and the "
            "three bytes beside the color on an instanced one. Carried "
            "verbatim: `LIT_MATRIX_FLAGS` reads 0x00020003 on every measured "
            "record and nothing has established what a different value would "
            "do"),
}


def apply_instance(world, kind, unit_index, slot, index, edited):
    """Place edited fields of one `InstancePlacement` into `world.blob`.

    Identity is `(kind, unit, slot, index)` — what the file states. A slot
    places its object `mnNumLTMs` times, so the triple without `index` names a
    *run* rather than a matrix, and on `APTL` 882 placements need all four to
    be distinct.

    Mutates the blob in place so `build()` picks the change up through the
    ledger, the same idiom `apply_sector` and `apply_corona` use, and every
    check runs before the first splice so a refused edit leaves the file
    byte-identical.

    **`counts` comes from the sibling `.pss` and this asks the world for it.**
    The array lengths are the one thing a `.psw` does not state about itself,
    so a caller that has not supplied `world.instance_counts` gets a refusal
    naming that rather than a walk that guesses.
    """
    from .psw import require_authorable
    require_authorable(world, 'apply_instance')
    from . import psw as psw_mod

    unknown = [k for k in edited if k not in INSTANCE_EDITABLE_FIELDS]
    if unknown:
        why = INSTANCE_REFUSALS.get(unknown[0])
        raise CollisionNotWritable(
            "cannot write instance field %r%s"
            % (unknown[0], (" (%s): %s" % why) if why else ""),
            path="psw/instances")

    if world.indexed_records:
        raise CollisionNotWritable(
            "an Xbox placement is a stock matrix with an oriented box beside "
            "it, and this writer knows neither; the Xbox world is read-only",
            path="psw/instances")
    counts = getattr(world, "instance_counts", None)
    if not counts:
        raise CollisionNotWritable(
            "this world has no instance counts, which live in the sibling "
            ".pss -- supply world.instance_counts before writing a placement",
            path="psw/instances")

    target = None
    for placement in world.instance_placements(counts):
        if (placement.kind == kind and placement.unit == unit_index
                and placement.slot == slot and placement.index == index):
            target = placement
            break
    if target is None:
        raise CollisionNotWritable(
            "no %s placement (unit %d, slot %d, index %d) in this world"
            % (kind, unit_index, slot, index), path="psw/instances")

    if world.endian == ">" and kind == "instance":
        raise CollisionNotWritable(
            "a GameCube instanced record keeps its axes and its color in "
            "other slots than PlayStation 2's, and this writer packs the "
            "PlayStation 2 record only", path="psw/instances")
    axes = psw_mod.INSTANCE_SCHEMA.get(kind)
    if axes is None:
        raise CollisionNotWritable(
            "no matrix layout is declared for placement kind %r" % (kind,),
            path="psw/instances")

    e = world.endian
    blob = world.blob
    if not isinstance(blob, bytearray):
        world.blob = blob = bytearray(blob)

    # **Read the whole matrix, replace only the declared lanes, write it
    # back.** The record's other floats — the lit array's pad word, the
    # instanced array's color bytes — are carried from what is there rather
    # than reconstructed, which is what keeps an edit to the transform from
    # re-quantizing a field nobody touched.
    raw = list(struct.unpack_from(e + "16f", blob, target.offset))
    written = []
    if "transform" in edited:
        values = [float(v) for v in edited["transform"]]
        lanes = [i for row in axes for i in row]
        if len(values) != len(lanes):
            raise CollisionNotWritable(
                "transform takes %d values, got %d" % (len(lanes),
                                                       len(values)),
                path="psw/instances")
        for lane, value in zip(lanes, values):
            raw[lane] = value
        written.append("transform")
    _splice(blob, target.offset, struct.pack(e + "16f", *raw))

    if "colour" in edited:
        if kind != "instance":
            raise CollisionNotWritable(
                "a %s placement is a stock RwMatrixTag and carries no color"
                % kind, path="psw/instances")
        rgba = [int(v) & 0xFF for v in edited["colour"]]
        if len(rgba) != len(psw_mod.INSTANCE_COLOUR_SLOTS):
            raise CollisionNotWritable(
                "color takes %d values, got %d"
                % (len(psw_mod.INSTANCE_COLOUR_SLOTS), len(rgba)),
                path="psw/instances")
        for lane, value in zip(psw_mod.INSTANCE_COLOUR_SLOTS, rgba):
            at = target.offset + 4 * lane
            word = struct.unpack_from(e + "I", blob, at)[0]
            _splice(blob, at,
                    struct.pack(e + "I", (word & 0xFFFFFF00) | value))
        written.append("colour")

    return {"kind": kind, "unit": unit_index, "slot": slot, "index": index,
            "offset": target.offset, "fields": sorted(written)}


def _splice(blob, at, payload):
    if at < 0 or at + len(payload) > len(blob):
        raise CollisionNotWritable(
            "a %d-byte collision array at %d does not fit a %d-byte file"
            % (len(payload), at, len(blob)), offset=at, path="psw/collision")
    blob[at:at + len(payload)] = payload


def relayout(world, static=None):
    """A `pswrelayout.Relayout` for this world — the *placing* writer.

    `static` is the parsed sibling `.pss`, and it is **required for any edit
    that changes a unit's extent**: that file holds the `PSSStreamLocation[]`
    index the streamer reads a unit's length from. Without it the relayout
    refuses rather than emitting a world whose companion describes the old
    layout. See `pswrelayout`'s header for the console evidence.

    **Two writers, one file, and the split is the deliverable.** `build()`
    below is *substituting*: the encoder is `PswCodec.spans()` run backward,
    `SpanLedger.reconstruct` refuses a gap or an overlap, and therefore every
    span keeps its original offset **and its original length**. That is exactly
    right for a collision edit, which changes values in place, and it is a
    refusal for a render chain that changed size.

    `codecs.pswrelayout` is the other half: it re-derives the pointers
    `FixUpStreamUnit` names, recomputes `munDataSize` and `mnNumMeshes`,
    extends the PVS's `macMeshIndex`, re-tiles the file and refuses past the
    stream slot. Ask it for a size change; ask `build()` for everything else.

    Kept as a function here rather than as an import at the call site so the
    two paths are named together in one module, which is where a reader looks
    for *"can this writer change a length?"*.
    """
    from .psw import require_authorable
    require_authorable(world, 'relayout')
    from . import pswrelayout
    return pswrelayout.Relayout(world, static=static)


def build(codec, world, ctx=None):
    """Model → bytes. Substituting, and byte-exact when nothing was edited.

    The whole encoder is `codec.spans()` run backward over `world.blob`, so
    there is no second layout pass that could disagree with the reader and no
    region can be silently dropped — `SpanLedger.reconstruct` calls `verify()`
    first and refuses a ledger with a gap or an overlap.

    **A collision span that is missing from the ledger is a refusal, not a
    silent no-op.** `psw.spans` swallows an overlapping claim by design (an
    overlap is a finding, not a reason to produce no ledger), which means a
    collision array could in principle have no span — and then an edit to it
    would be reconstructed from the source bytes and vanish. That is exactly
    the failure mode "a writer path never exercised by a mutation test can
    silently do nothing" describes, so it is checked here rather than hoped
    about. Measured: **0 of 88,678 sectors across every held Burnout 1 and
    Burnout 2 build are missing a span**
    (`IdentityTests.test_no_collision_array_is_missing_from_the_ledger`).

    **And then the output goes back through the reader (2026-09-03).** The
    paragraph above is the ledger checking the ledger; `round_trip()` below is
    `PswCodec.parse` checking the bytes, and the two are not the same question.
    Superseded wording: this docstring used to end at the sentence above and
    `build()` returned `reconstruct(...)` directly, so a world whose blob had
    been spliced into an unparseable state was handed back without complaint --
    measured on `APTS.PSW`, see `round_trip`.

    Cost, measured 2026-09-03 as an A/B against the pre-change `build()`
    (`spans()` then `reconstruct()`), over **all 15 forward Burnout 2 PS2
    streamed worlds** — 3.3-13.0 MB each, best of three runs, Python 3.14:

        before  2,479 ms total     40.7-282.2 ms per file
        after   3,742 ms total     70.6-413.6 ms per file      1.51x

    All of the increase is the re-parse; the unit-descriptor comparison and the
    collision span memcmp measure 0.00 ms between them. **This is reported
    rather than absorbed.** `.psw` builds are per-file — `trackimport` calls
    this once per consumer per edited subsystem, at most six times for a whole
    track import — so the worst case is about 2.5 s of re-parsing on a
    six-build import, against an import that already reads and rewrites tens of
    megabytes. The place the check would *not* belong is inside
    `apply_sector`, which a caller runs once per edited sector, hundreds of
    times per import; that is why the gate is on the writer's exit and not on
    its entrance.

    The one caller where this is worth watching is
    `IdentityTests.test_every_psw_that_parses_re_emits_byte_for_byte`, which
    calls `build()` over **1,054 parseable worlds** and therefore pays the
    re-parse 1,054 times. That is a test-suite cost, not a product cost, and it
    is the correct place to pay it: the corpus run is exactly the population
    that proves the gate refuses nothing it should not.
    """
    from .psw import require_authorable
    require_authorable(world, 'build')
    led = codec.spans(world, world.blob, ctx)
    owners = set(s.owner for s in led.spans())
    missing = []
    for unit in world.units:
        if not (unit.collision_tree and unit.collision):
            continue
        for part in ("vertices", "polygons", "tree"):
            owner = _span_owner(unit.index, part)
            if owner not in owners:
                missing.append(owner)
    if missing:
        raise CollisionNotWritable(
            "%d collision array(s) have no span in this file's ledger, so an "
            "edit to them could not be placed: %s"
            % (len(missing), ", ".join(missing[:4])), path="psw/collision")
    out = led.reconstruct(bytes(world.blob))
    report = round_trip(codec, world, out, ctx, led)
    if not report.ok:
        raise CollisionNotWritable(
            "the emitted .psw failed its own re-parse: %s"
            % "; ".join("%s -- %s" % (i.code, i.message)
                        for i in report.errors()),
            path="psw/build")
    return out


def round_trip(codec, world, out, ctx=None, ledger=None):
    """Re-parse `out` with `PswCodec` and compare it to the world it came from.

    **The rule this exists for: SRC must understand its own output**, and until
    2026-09-03 nothing did. `build()` was `spans()` then `reconstruct()`; the
    ledger's `verify()` refuses a gap or an overlap *in the ledger*, which is a
    statement about the reader's bookkeeping and not about the bytes.

    Measured 2026-09-03 on `APTS.PSW` (5,677,056 B): raising unit 0's
    `munDataSize` by one sector — the shape of a relayout that miscounted, and
    reachable because `apply_sector` documents mutating `world.blob` in place
    so *any* caller may splice — produced 5,677,056 bytes that `build()`
    returned without complaint and that `PswCodec.parse` then refused outright:
    *"no unit layout tiles a 5677056-byte file"*. One re-parse is the whole
    distance between those two sentences.

    **What is compared, and why it is the header fields rather than the decoded
    sectors.** `reconstruct` with no `parts` copies `world.blob` span by span,
    so `out` and `world.blob` hold the same bytes whenever the ledger tiles;
    decoding both sides' sectors would therefore be decoding one buffer twice.
    The information is entirely in whether the re-parse finds the *same units
    at the same offsets declaring the same collision extents* — if it does, the
    arrays it would decode are byte-identical by the span comparison below, and
    if it does not, that is the finding. Measured: decoding every sector costs
    64-65 ms per world on APTL/CTYL and the descriptor comparison 0.00 ms, for
    the same verdict.
    """
    from .psw import require_authorable
    require_authorable(world, 'round_trip')
    from . import base as codec_base
    from ..validate.framework import Checker
    c = Checker("pswwrite/round_trip")
    # **`CONTENT_ERRORS`, not `Exception`.** This sentence is about the BYTES
    # this writer emitted, so it may only be published for the errors that
    # mean the bytes are wrong. An `AttributeError` in the parser is the
    # SDK's fault, and reporting it here as "the emitted .psw does not parse"
    # is the false-subject defect `m2v.outline()` and `png.spans()` each
    # shipped for months. A defect error now propagates and fails the build,
    # which is what `NoCodecStageMayCrash` exists to require.
    try:
        back = codec.parse(out, ctx)
    except codec_base.CONTENT_ERRORS as exc:
        c.error(False, "ROUNDTRIP_UNREADABLE",
                "the emitted .psw does not parse: %s: %s"
                % (type(exc).__name__, exc))
        return c.done()

    c.error(len(out) == len(world.blob), "ROUNDTRIP_SIZE",
            "emitted %d bytes from a %d-byte world"
            % (len(out), len(world.blob)))
    c.error(len(back.units) == len(world.units), "ROUNDTRIP_UNIT_COUNT",
            "%d of %d units read back" % (len(back.units), len(world.units)))
    # **Conditioned on the source, not on the generation.** Generation 1 tiles
    # on `munDataSize` and Generation 0 threads a chain that need not, which is
    # `PswCodec.validate`'s own split — so the claim tested here is the one
    # both generations can make: *whatever the source consumed, the output must
    # consume too*. Asserting Burnout 2's tiling law on a Burnout 1 world would
    # be the oracle-fires-on-the-wrong-generation defect this codec has
    # already produced twice.
    c.error(back.consumed == world.consumed, "ROUNDTRIP_TILING",
            "the emitted units consume %d of %d bytes and the source's "
            "consumed %d" % (back.consumed, len(out), world.consumed))

    by_index = {u.index: u for u in back.units}
    lost, moved = [], []
    for unit in world.units:
        if not (unit.collision_tree and unit.collision):
            continue
        got = by_index.get(unit.index)
        if got is None or got.offset != unit.offset \
                or got.collision_tree != unit.collision_tree \
                or got.collision != unit.collision:
            lost.append(unit.index)
    c.error(not lost, "ROUNDTRIP_COLLISION_LOST",
            "%d unit(s) declared a collision sector that the emitted file no "
            "longer declares at the same place: %s" % (len(lost), lost[:8]))

    # The arrays themselves, by the ledger's own extents. `reconstruct` is a
    # copy, so this is a memcmp and not a decode — but a reconstruct that
    # shifted a span would show here and nowhere else.
    if ledger is not None:
        src = bytes(world.blob)
        for span in ledger.spans():
            if "/collision/" not in span.owner:
                continue
            if out[span.offset:span.end] != src[span.offset:span.end]:
                moved.append(span.owner)
    c.error(not moved, "ROUNDTRIP_COLLISION_MOVED",
            "%d collision array(s) are not at the offset the ledger placed "
            "them: %s" % (len(moved), moved[:4]))
    return c.done()


def editable_spans(codec, world, ctx=None):
    """`[(owner, offset, length)]` — every collision extent this writer owns.

    A caller asking *"what may I change in this file?"* gets the answer from
    the ledger rather than from a second table. `spans_mod.EDITABLE` is the
    ledger's own word and the vertices and polygons already carry it; the tree
    is `DERIVED`, which is now literally true — it follows the vertices.
    """
    from .psw import require_authorable
    require_authorable(world, 'editable_spans')
    out = []
    for span in codec.spans(world, world.blob, ctx).spans():
        if "/collision/" not in span.owner:
            continue
        if span.kind != spans_mod.INTERPRETED:
            continue
        out.append((span.owner, span.offset, span.length))
    return out
