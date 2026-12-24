r"""
srcsdk.model.worldedit — the join between an edited world mesh and the encoder.

**This is the one connection the world-geometry authoring path was missing**,
and it is a map, not an encoder. `model.dmaencode` has been able to rewrite
every vertex in a `.psw` since it was written — Tier 0, byte-exact on 85,907
of 85,907 blocks — and nothing could tell it *which* UNPACK slot a mesh vertex
came from. `model.ps2mesh` decodes a block into a `Mesh`; this inverts that
decode.

The seam
--------
A mesh's DMA block holds several position UNPACKs, and consecutive ones
**overlap by two vertices**: a triangle strip continues across the batch
boundary, so the first two vertices of batch *n* repeat the last two of batch
*n-1*. `ps2mesh` de-duplicates them, which is why a decoded `Mesh` has fewer
vertices than the block uploads:

    Mesh.vertices == batch0 + batch1[2:] + batch2[2:] + ...

Measured on 625 meshes across both generations: the model reproduces the
decoded vertex array **625 of 625** times, and **896 of 896** joins are exact
duplicates. The shortfall is always `2 * (batches - 1)` — 2 batches lose 2, 5
lose 8 — which is what made the pattern visible in the first place.

**So a seam vertex has two homes and an edit must reach both.** Writing only
one leaves the strip torn: the same corner would upload two different positions
and the triangles that bridge the join would be built from a stale copy. That
is the single fact this module exists to hold, and `slots_for` returns a list
rather than a slot for exactly that reason.

What this module refuses to do
------------------------------
It does not change topology. Vertex count, polygon count, ordering, mesh
identity and unit membership are all fixed, because `dmaencode` is Tier 0 and a
replacement payload must be the same size as the one it replaces. Anything else
is a **refusal**, not a re-layout: rebuilding a chain from a triangle list needs
Criterion's stripification heuristic, which nobody has recovered.

**PVS is unaffected by construction.** A `.psw`'s `PSWStreamPVS` addresses
meshes by *index* (`PSWStreamPVSMesh{mnUnitOffset, macMeshIndex[]}`), and Tier 0
preserves the mesh set exactly — same count, same order, same sizes — so no
reference can dangle. A vertex may move far enough to make the stored set
conservative-wrong, which is fidelity; it cannot make it invalid.

Stdlib-only apart from the SDK.
"""
import collections

from . import dmaencode, ps2mesh

#: How many vertices two consecutive position batches share **when they share
#: any**. `model.ps2mesh` owns the number and owns the test; this names it so
#: the two cannot drift, and never restates it.
#:
#: **A seam is measured per join, not assumed.** Whether a continuation batch
#: repeats its predecessor's last two vertices is a property of the exporter --
#: `_PW2InstanceCode` advances `indexOffset` by 78 while uploading 80 — and
#: **164 of the corpus's 49,285 `.psw` seams do not repeat**. Assuming the
#: repeat made this module refuse 114 meshes of one demo world it can edit
#: perfectly well, which is the over-broad half of the same mistake
#: `ps2mesh`'s own comment was written about.
SEAM = ps2mesh.STRIP_OVERLAP


class WorldEditError(ValueError):
    """An edit the Tier 0 contract cannot express. Nothing has been written."""


def batches_of(blob, block):
    """The block's position batches, empty ones dropped. `[]` if it has none."""
    return [b for b in dmaencode.positions(blob, block) if b]


def _overlap(seen, batch):
    """How many of `batch`'s leading vertices repeat the tail of `seen`.

    **`ps2mesh.build_mesh`'s own test, applied to the same values.** It steps
    back over a repeated pair only when the pair is actually there; a batch
    that does not repeat simply begins a new strip, and the engine draws it
    either way. Restating the *test* rather than the *result* is what keeps
    this an inverse of that decode instead of a second reading of the format.
    """
    if len(seen) < SEAM or len(batch) < SEAM:
        return 0
    return SEAM if seen[-SEAM:] == list(batch[:SEAM]) else 0


def slots_for(blob, block):
    """`[[(batch, index), ...]]` — where each decoded vertex lives.

    One entry per vertex of the mesh `ps2mesh` would build, in that order. A
    vertex on a seam that repeats carries **two** slots and both must be
    written; every other vertex carries one.
    """
    batches = batches_of(blob, block)
    if not batches:
        return []
    out = [[(0, i)] for i in range(len(batches[0]))]
    seen = list(batches[0])
    for b in range(1, len(batches)):
        skip = _overlap(seen, batches[b])
        for k in range(skip):
            out[len(out) - skip + k].append((b, k))
        for i in range(skip, len(batches[b])):
            out.append([(b, i)])
        seen.extend(batches[b][skip:])
    return out


def decoded_vertex_count(blob, block):
    """How many vertices the decoded mesh has, without decoding it."""
    return len(slots_for(blob, block))


def verify_map(blob, block, mesh):
    """Raise unless `slots_for` reproduces `mesh`'s vertex array exactly.

    **The map is checked against the decode it inverts, per mesh, at edit
    time** — not trusted from a corpus figure taken once. A block whose batch
    structure this model does not describe must refuse rather than write a
    plausible-looking payload into the wrong slots.
    """
    slots = slots_for(blob, block)
    if len(slots) != len(mesh.vertices):
        raise WorldEditError(
            "this mesh decodes to %d vertices and its DMA block's batches "
            "account for %d, so the seam model does not describe it and an "
            "edit cannot be placed safely"
            % (len(mesh.vertices), len(slots)))
    batches = batches_of(blob, block)
    for i, homes in enumerate(slots):
        b, k = homes[0]
        a = batches[b][k]
        v = mesh.vertices[i]
        for c in range(3):
            if round(float(a[c]), 3) != round(float(v[c]), 3):
                raise WorldEditError(
                    "vertex %d of this mesh is %r and its DMA slot holds %r, "
                    "so the map is wrong for this block"
                    % (i, tuple(round(float(x), 3) for x in v[:3]),
                       tuple(round(float(x), 3) for x in a[:3])))
    return slots


def decode(blob, world, block, name="mesh"):
    """The mesh `ps2mesh` built when the scene was projected, or None.

    **Asks the world how its kick suppression is carried** rather than
    defaulting, because the triangle list is what a Blender edit is joined
    through and a wrong flag changes how many triangles there are.
    """
    from srcsdk.codecs.psw import require_authorable
    require_authorable(world, 'decode')
    return ps2mesh.build_mesh(blob, block, world.endian, name=name,
                              colour_carries_adc=colour_adc(world))


def emitted_triangles(mesh):
    """`mesh`'s triangles in the order the bundle's glTF wrote them.

    **Derived from the mesh, never stored** — the same rule, and the same
    owner, the collision reader uses. `model.gltf._by_material` groups a
    mesh's triangles by material slot before emitting them, because glTF binds
    a material to a *primitive*; a world mesh takes a single material name so
    the grouping is the identity, and asking anyway is what keeps this correct
    if one ever takes two.
    """
    from . import gltf as gltf_mod
    return [t for _slot, group in gltf_mod._by_material(mesh) for t in group]


def vertices_from_corners(mesh, corners):
    """`(full vertex array, moved)` from Blender's face corners.

    **Vertex identity comes through the faces, and it has to.** Blender's glTF
    importer drops every vertex no triangle references — 23,591 of `APTL`'s
    279,067 and 57,133 of `EU2`'s 216,978, 8.5% and 26.3% — and renumbers the
    rest, so a Blender vertex index is not a decoded one. Faces it keeps
    exactly: face *i* corner *k* is triangle *i* corner *k*, measured on
    **3,217 of 3,217** world meshes across both generations.

    `corners` is three positions per face, in face order, which is what the
    add-on can state without knowing anything about the format. A vertex no
    face reaches keeps the position it already has — it is not editable and
    it is not lost.
    """
    triangles = emitted_triangles(mesh)
    if len(corners) != 3 * len(triangles):
        raise WorldEditError(
            "this mesh has %d triangle(s) and %d face corner(s) were supplied "
            "(%d faces). Tier 0 keeps the topology fixed: adding or removing a "
            "face would need the chain rebuilt from a triangle list, which "
            "needs Criterion's stripification heuristic and is not recovered."
            % (len(triangles), len(corners), len(corners) // 3))
    out = [tuple(float(c) for c in v[:3]) for v in mesh.vertices]
    claimed = {}
    for i, triangle in enumerate(triangles):
        for k, index in enumerate((triangle.a, triangle.b, triangle.c)):
            position = tuple(float(c) for c in corners[3 * i + k][:3])
            if index < 0 or index >= len(out):
                raise WorldEditError(
                    "triangle %d corner %d addresses vertex %d and this mesh "
                    "has %d" % (i, k, index, len(out)))
            first = claimed.get(index)
            if first is None:
                claimed[index] = position
            elif _apart(first, position):
                # The mirror of the collision reader's split-vertex refusal.
                # One decoded vertex, several face corners: they are one
                # vertex in Blender too, so if they disagree the user has
                # ripped it apart and the format has one slot for it.
                raise WorldEditError(
                    "vertex %d of this mesh is claimed by several faces with "
                    "different positions, %r and %r. The DMA chain has one "
                    "slot for it -- move every copy together, or move none."
                    % (index, tuple(round(c, 4) for c in first),
                       tuple(round(c, 4) for c in position)))
    moved = 0
    for index, position in claimed.items():
        if _apart(out[index], position):
            out[index] = position
            moved += 1
    return out, moved


#: Below this a difference is float32 re-representation rather than an edit.
#: The same bound `blender.sceneread._moved` derives from the format, restated
#: because that module lives across a process boundary and cannot be imported.
TOLERANCE = 1e-4


def _apart(a, b):
    return any(abs(float(x) - float(y)) > TOLERANCE for x, y in zip(a, b))


def ring_copies(world, unit):
    """Every unit that streams `unit`'s place, `unit` included.

    **A Generation 0 world writes each place three or four times** so the DVD
    head never seeks backward, and a copy is a relocated image of the same
    geometry at its own file offset. `EU2` place 3 is units 3, 50, 97 and 144,
    each with its own DMA block and identical vertices. Writing one of them
    leaves the other three holding the old road, and which one the player
    drives on depends on where they are in the lap.

    Generation 1 holds each unit once, so this returns `[unit]` and costs
    nothing.
    """
    from srcsdk.codecs.psw import require_authorable
    require_authorable(world, 'ring_copies')
    place = unit.index if unit.repeat_of is None else unit.repeat_of
    copies = [u for u in world.units
              if u.index == place or u.repeat_of == place]
    return copies or [unit]


def plan_mesh(plan, blob, world, unit, mesh, block, positions, ring=True):
    """Place one mesh's edited vertices into `plan`. Returns how many moved.

    `positions` is the full vertex array in decoded order — the same length
    and order `ps2mesh` produced — because a partial array cannot say whether
    a missing vertex was unmoved or deleted.

    `ring` fans the same edit out to every unit repeating this place. It is on
    by default because the alternative silently edits one of four copies of a
    Generation 0 road, and a test that re-reads the unit it wrote cannot see
    that.

    **The caller owes `repair_prisms` after `plan.apply()`.** A mesh's bounding
    prism is derived from its vertices, so it can only be repaired once they
    are written; leaving it is the *"cache describing the geometry that used to
    be there"* failure this project has already shipped once.
    `tools.trackimport` does it, and is the only production caller.
    """
    from srcsdk.codecs.psw import require_authorable
    require_authorable(world, 'plan_mesh')
    decoded = decode(blob, world, block)
    if decoded is None:
        raise WorldEditError("this mesh does not decode, so nothing can be "
                             "mapped back into it")
    if len(positions) != len(decoded.vertices):
        raise WorldEditError(
            "this mesh has %d vertices and %d were supplied. Tier 0 keeps the "
            "vertex count fixed: adding or removing one would need the chain "
            "rebuilt from a triangle list, which needs Criterion's "
            "stripification heuristic and is not recovered."
            % (len(decoded.vertices), len(positions)))
    slots = verify_map(blob, block, decoded)
    batches = [list(b) for b in batches_of(blob, block)]
    moved = 0
    for i, homes in enumerate(slots):
        want = tuple(float(c) for c in positions[i][:3])
        here = tuple(float(c) for c in decoded.vertices[i][:3])
        if want == here:
            continue
        moved += 1
        # **Both homes, always.** A seam vertex that moved in one batch and not
        # the other would upload two different positions for one corner and
        # tear the strip at the join.
        for b, k in homes:
            batches[b][k] = want + tuple(batches[b][k][3:])
    if not moved:
        return 0
    values = [[v[:3] for v in batch] for batch in batches]
    targets = ring_copies(world, unit) if ring else [unit]
    for target in targets:
        check_hull(target, [tuple(positions[i][:3]) for i in range(len(slots))])
    for target in targets:
        twin = _same_mesh(target, mesh)
        if twin is None:
            raise WorldEditError(
                "unit %d repeats unit %d's place and has no mesh %d, so this "
                "edit cannot reach every copy of it"
                % (target.index, unit.index, mesh.index))
        if twin is not mesh:
            # **Validated against the copy's own bytes, not assumed.** A ring
            # copy is a relocated image of the same geometry; if it is not,
            # writing this payload into it would be an invention.
            _check_twin(blob, world, twin, decoded)
        for b, batch in enumerate(values):
            plan.set_positions(target, twin, b, batch)
    return moved


# ---------------------------------------------------------------------------
# The companion arrays — UV, prelit color, normal
# ---------------------------------------------------------------------------
#: What a value of each kind has to differ by before it counts as an edit.
#: **Each one is derived from the representation, never chosen to pass a
#: test.** A texture coordinate and a normal are both stored as float32 in
#: Blender and travel through a `1 - v` flip and a `/128` scale, so the bound
#: is a few ulps above their round-trip noise; a color is an integer byte in
#: both places and is compared exactly.
ATTRIBUTE_TOLERANCE = {"uv": 1e-6, "normal": 1e-3, "colour": 0.0}

#: How many components of each kind a decoded value carries, and therefore how
#: many the join compares. **Color is three, not four**, and that is a
#: property of the carrier rather than of this module: `model.gltf._colour`
#: deliberately drops the fourth byte from `COLOR_0`, because glTF defines that
#: slot as a multiplier on the material's alpha and this engine's fourth byte
#: is a per-mesh flag. So a color arriving from Blender states RGB, alpha is
#: carried from the file by `dmaencode._pack_colour`, and neither end pretends
#: otherwise.
ATTRIBUTE_WIDTH = {"uv": 2, "colour": 3, "normal": 3}


def decoded_attribute(mesh, kind):
    """`mesh`'s decoded UV / color / normal array, or None.

    None means *this mesh does not carry that array in a form an edit can be
    placed through* — either no batch uploaded one, or only some did.
    `ps2mesh.build_mesh` already applies the all-or-nothing rule to normals for
    the same reason (*"half a normal set is worse than none"*); this applies it
    to all three, because a partial array cannot be indexed by decoded vertex.
    """
    if kind == "uv":
        values = mesh.uvs[0] if mesh.uvs else []
    elif kind == "colour":
        values = mesh.colors or []
    elif kind == "normal":
        values = mesh.normals or []
    else:
        raise WorldEditError("%r is not an attribute this path writes" % kind)
    return list(values) if len(values) == len(mesh.vertices) else None


#: **The highest prelit component a Blender color attribute can state.**
#: `model.gltf._colour` writes `COLOR_0` as float with 128 as unity precisely
#: because the range is wider than 0..1 — Generation 0 stores up to 252 --
#: and **Blender's importer stores it as `BYTE_COLOR` anyway**, measured in a
#: running Blender 5.2, which clamps at 1.0. So 128 is the ceiling of the
#: carrier, not of the format.
#:
#: This is not a corner case: **19,366 of `APTL`'s 279,067 world vertices
#: (6.94%) and 122,487 of `EU2`'s 721,834 (16.97%) are over-bright**, spread
#: across 798 of 2,244 and 2,341 of 3,205 meshes. A color edit that wrote back
#: what Blender can state would flatten every one of them in the edited mesh.
CARRIER_COLOUR_CEILING = 128


def reported_blue_bit(blob, world, block):
    """Per decoded vertex: True where today's decode reports blue's low bit.

    That is every vertex whose color array is **not** the ADC carrier
    (`ps2mesh.colour_array_carries_adc`, asked through
    `dmaencode.colour_carries_adc`). A vertex is decoded from its first home,
    so its first home's batch answers. Returns None when the decoder's batch
    list and the position batches disagree, the case `plan_attributes`
    refuses.

    **Why it exists (2026-12-12).** Until the 2026-12-08 decoder change, blue's
    low bit was masked on every color array, so a bundle exported before it
    states the masked (even) blue on exactly these vertices while today's
    decode reports the true (possibly odd) one. `attribute_from_corners` uses
    this to read such a bundle's untouched blue as unchanged.
    """
    batches = ps2mesh.batches(block)
    position_batches = batches_of(blob, block)
    if len(batches) != len(position_batches) \
            or any(b.position.num != len(p)
                   for b, p in zip(batches, position_batches)):
        return None
    reported = [not dmaencode.colour_carries_adc(world, b) for b in batches]
    return [reported[homes[0][0]] for homes in slots_for(blob, block)]


def attribute_from_corners(mesh, kind, corners, legacy_blue=None):
    """`(full attribute array, moved, protected)` from Blender's face corners.

    **The same join a position takes, and it has to be.** Vertex identity is
    face *i* corner *k* and nothing else survives Blender's importer, so an
    edited UV arrives corner by corner exactly as an edited position does.

    `protected` counts values the **carrier** could not state and this join
    therefore left alone — see `CARRIER_COLOUR_CEILING`. It is a report, not a
    refusal: the rest of the user's edit is written.

    The refusal that is specific to this direction: **Blender stores a UV and a
    color per *loop*, and the DMA chain has one slot per vertex.** Two faces
    meeting at a corner may legitimately carry two different UVs in Blender --
    that is what a seam in an unwrap *is* — and the format cannot express it.
    A split is therefore named where the user made it rather than averaged, for
    the same reason `vertices_from_corners` refuses a vertex two faces pulled
    apart: an average is a value nobody authored.

    `legacy_blue` is for a color bundle exported **before** the 2026-12-08
    decoder change, which masked blue's low bit on every array: one flag per
    decoded vertex, True where today's decode reports that bit
    (`reported_blue_bit`). On such a vertex a supplied blue equal to the
    decoded blue with its low bit cleared is the old export's value, not an
    edit, so the decoded blue is kept and nothing is written for it. The
    caller passes it only for a bundle without the colour-decode stamp
    (`model.bundle.COLOUR_DECODE`). The cost, stated: on an unstamped bundle a
    deliberate one-level lowering of an odd blue on such a vertex cannot be
    told from the old export and is not written.
    """
    width = ATTRIBUTE_WIDTH[kind]
    current = decoded_attribute(mesh, kind)
    if current is None:
        raise WorldEditError(
            "this mesh carries no %s array that covers every vertex, so an "
            "edited one cannot be placed. Tier 0 substitutes a payload the "
            "pipeline already uploads; it does not add an array." % kind)
    if legacy_blue is not None and kind == "colour" \
            and len(legacy_blue) != len(current):
        raise WorldEditError(
            "this mesh has %d vertices and the legacy blue map covers %d, so "
            "an older bundle's colors cannot be joined safely"
            % (len(current), len(legacy_blue)))
    triangles = emitted_triangles(mesh)
    if len(corners) != 3 * len(triangles):
        raise WorldEditError(
            "this mesh has %d triangle(s) and %d %s corner(s) were supplied "
            "(%d faces). Tier 0 keeps the topology fixed."
            % (len(triangles), len(corners), kind, len(corners) // 3))
    out = [tuple(float(c) for c in v[:width]) for v in current]
    claimed = {}
    for i, triangle in enumerate(triangles):
        for k, index in enumerate((triangle.a, triangle.b, triangle.c)):
            value = tuple(float(c) for c in corners[3 * i + k][:width])
            if index < 0 or index >= len(out):
                raise WorldEditError(
                    "triangle %d corner %d addresses vertex %d and this mesh "
                    "has %d" % (i, k, index, len(out)))
            first = claimed.get(index)
            if first is None:
                claimed[index] = value
            elif _attr_apart(first, value, kind):
                raise WorldEditError(
                    "vertex %d of this mesh is given two different %s values "
                    "by two faces, %r and %r. A PS2 world vertex has one %s "
                    "slot -- Blender stores one per face corner -- so a split "
                    "here cannot be written. Merge them, or leave the "
                    "attribute alone."
                    % (index, kind, tuple(round(c, 5) for c in first),
                       tuple(round(c, 5) for c in value), kind))
    moved = protected = 0
    for index, value in claimed.items():
        if kind == "colour" and legacy_blue is not None \
                and legacy_blue[index]:
            value = _legacy_blue(out[index], value)
        if kind == "colour" and _clamped(out[index], value):
            # **The carrier's ceiling is not the user's intent.** Blender
            # cannot state a component above `CARRIER_COLOUR_CEILING`, so a
            # supplied value sitting exactly on it where the file holds an
            # over-bright one is the clamp, not an edit. Keeping the file's
            # value is the only reading that cannot destroy authored data, and
            # the count is returned so the caller can say so rather than
            # silently flattening 7–17% of a world's vertices.
            protected += 1
            continue
        if _attr_apart(out[index], value, kind):
            out[index] = value
            moved += 1
    return out, moved, protected


def _legacy_blue(current, supplied):
    """`supplied` with an older export's masked blue read as the decoded one.

    Only blue, and only when the supplied blue is exactly the decoded blue
    with its low bit cleared: red, green and any other blue are the user's.
    """
    decoded = int(round(float(current[2])))
    if decoded & 1 and abs(float(supplied[2]) - (decoded & ~1)) < 0.5:
        return tuple(supplied[:2]) + (float(current[2]),) + tuple(supplied[3:])
    return supplied


def _clamped(current, supplied):
    """Is `supplied` the carrier's ceiling where `current` is above it?

    Per component, and **only** where the file is genuinely over-bright: a
    surface the file stores at or below the ceiling is fully expressible in
    Blender and is written normally.

    The cost is stated rather than hidden: an over-bright component cannot be
    *lowered to exactly 128* from Blender, because that is indistinguishable
    from the clamp. Everything below the ceiling, and every other component of
    the same vertex, is authored as usual.
    """
    for a, b in zip(current, supplied):
        if float(a) > CARRIER_COLOUR_CEILING \
                and abs(float(b) - CARRIER_COLOUR_CEILING) < 0.5:
            return True
    return False


def _attr_apart(a, b, kind):
    bound = ATTRIBUTE_TOLERANCE[kind]
    return any(abs(float(x) - float(y)) > bound for x, y in zip(a, b))


def plan_attributes(plan, blob, world, unit, mesh, block, kind, values,
                    ring=True):
    """Place one mesh's edited UV / color / normal array into `plan`.

    The mirror of `plan_mesh`, sharing its slot map, its seam rule, its ring
    fan-out and its twin check — because these arrays live in the same batches
    the positions do and a seam vertex has the same two homes.

    **What it deliberately does not share is the cache work.** A moved vertex
    invalidates the mesh's bounding prism and can leave the unit's hull; an
    attribute edit does neither, and `dmaencode.attribute_caches()` states that
    with its reasoning rather than leaving an empty branch to be read as an
    oversight. So there is no `repair_prisms` owed after this and no
    `check_hull` before it, and the byte-locality test is *stricter* than the
    position path's: nothing outside the DMA block may move at all.
    """
    from srcsdk.codecs.psw import require_authorable
    require_authorable(world, 'plan_attributes')
    if kind not in dmaencode.ATTRIBUTES:
        raise WorldEditError("%r is not an attribute this path writes" % kind)
    decoded = decode(blob, world, block)
    if decoded is None:
        raise WorldEditError("this mesh does not decode, so nothing can be "
                             "mapped back into it")
    current = decoded_attribute(decoded, kind)
    if current is None:
        raise WorldEditError(
            "this mesh carries no %s array that covers every vertex, so an "
            "edited one cannot be placed" % kind)
    if len(values) != len(current):
        raise WorldEditError(
            "this mesh has %d vertices and %d %s value(s) were supplied. "
            "Tier 0 keeps the vertex count fixed."
            % (len(current), len(values), kind))
    slots = verify_map(blob, block, decoded)
    batches = ps2mesh.batches(block)
    # **The two batch lists must agree before an attribute is indexed by
    # batch.** `slots_for` walks `dmaencode.positions`, which is every position
    # UNPACK in the block; `ps2mesh.batches` is the decode, and it drops a
    # trailing position upload that never became a packet (26 of 19,784 batches
    # on `EUM.PSW`). Where they disagree, batch *n* is not the same batch on
    # both sides and an attribute would be written into the wrong array.
    position_batches = batches_of(blob, block)
    if len(batches) != len(position_batches) \
            or any(b.position.num != len(p)
                   for b, p in zip(batches, position_batches)):
        raise WorldEditError(
            "this mesh's DMA block holds %d position upload(s) and the decoder "
            "reads %d batch(es) from it, so a batch index does not mean the "
            "same thing on both sides and an attribute edit cannot be placed "
            "safely" % (len(position_batches), len(batches)))
    per_batch = [[None] * b.position.num for b in batches]
    moved = 0
    for i, homes in enumerate(slots):
        want = tuple(float(c) for c in values[i][:ATTRIBUTE_WIDTH[kind]])
        here = tuple(float(c) for c in current[i][:ATTRIBUTE_WIDTH[kind]])
        if _attr_apart(here, want, kind):
            moved += 1
        else:
            want = here
        # **Both homes, always** — a seam vertex whose UV moved in one batch
        # and not the other uploads two different coordinates for one corner,
        # which tears the texture across the join exactly as the position
        # version tears the strip.
        for b, k in homes:
            per_batch[b][k] = want
    if not moved:
        return 0
    for b, batch in enumerate(per_batch):
        if any(v is None for v in batch):
            raise WorldEditError(
                "batch %d of this mesh has %d vertex slot(s) the decoded "
                "vertex map does not reach, so an attribute edit cannot be "
                "placed safely" % (b, sum(1 for v in batch if v is None)))
    targets = ring_copies(world, unit) if ring else [unit]
    for target in targets:
        twin = _same_mesh(target, mesh)
        if twin is None:
            raise WorldEditError(
                "unit %d repeats unit %d's place and has no mesh %d, so this "
                "edit cannot reach every copy of it"
                % (target.index, unit.index, mesh.index))
        if twin is not mesh:
            _check_twin(blob, world, twin, decoded)
        for b, batch in enumerate(per_batch):
            plan.set_attribute(target, twin, b, kind, batch)
    return moved


#: How far outside its unit's hull a vertex may land before the edit is
#: refused. Not a fudge factor: the shipped data satisfies the invariant with
#: room to spare, and this is float32 re-representation of coordinates in the
#: thousands.
HULL_TOLERANCE = 0.05


def check_hull(unit, points):
    """Refuse an edit outside the unit's four-corner prism.

    The retail runtime uses four stored planes after these corners. This
    corner check is necessary but not sufficient: the track return planner
    also checks changed positions against those runtime planes. Measured,
    every shipped vertex satisfies the corner invariant on **60 of 60**
    Burnout 2 units and **47 of 47** Burnout 1 places.

    A mesh's *own* prism is repaired rather than refused (`dmaencode.
    repair_prism`), because widening it only ever draws more. A **unit** hull
    is different in kind: widening it changes which unit claims a position.
    `tools.trackhull` prepares an explicit paired corner and plane expansion;
    an ordinary mesh edit cannot silently change that volume.

    Reshaping a road inside its own unit — which is what a curb, a camber or a
    widened corner is — is unaffected.

    **How much of a volume the hull is varies by build, and the file says.**
    `mBBox`'s height is 64–100 world units on 40 of 40 Burnout 2 retail units
    and **zero** on 40 of 40 Burnout 1 units and 40 of 40 Burnout 2 *demo*
    units, where it is a plan-view quad with no vertical extent. So a vertical
    move cannot leave a Generation 0 unit, and refusing one would be inventing
    a constraint the file does not state. `bounds.Prism.margin` already
    declines to test a height of zero; this asks it and does not second-guess.
    """
    hull = unit.hull()
    if hull is None or not hull.is_convex():
        return
    worst, where = 0.0, None
    for point in points:
        margin = hull.margin(point)
        if margin < -HULL_TOLERANCE and margin < worst:
            worst, where = margin, point
    if where is None:
        return
    raise WorldEditError(
        "this edit puts a vertex %.2f world units outside stream unit %d's "
        "own bounding hull, at %r. Retail CStreamedWorld::TestPosition also "
        "uses stored planes that must be widened with these corners. Move "
        "the vertex back inside, or prepare both bounds with trackhull and "
        "re-export from the prepared world."
        % (-worst, unit.index, tuple(round(c, 2) for c in where)))


def _same_mesh(unit, mesh):
    return mesh_by_index(unit, mesh.index)


def mesh_by_index(unit, index):
    for candidate in unit.meshes:
        if candidate.index == index and candidate.block is not None:
            return candidate
    return None


def repair_prisms(blob, world, edited, ring=True):
    """Make every edited mesh's bounding prism describe its new vertices.

    **A cache that describes where the geometry used to be is a cache that
    lies**, and this project has already shipped that mistake once: a Tier 0
    edit produced a file with a clean DMA chain, a correct unit box and 2,244
    of 2,244 meshes below their own prism's base plane. `model.dmaencode` has
    named this in `stale_caches()` since it was written, and the authoring path
    did not consume it — the same shape as an encoder nobody routed.

    Run **after** the payload is written, because the repair is derived from
    the vertices as they now are. Every ring copy is repaired, for the reason
    every ring copy is written.

    `edited` is `[(unit index, mesh index)]`. Returns the new blob.
    """
    from srcsdk.codecs.psw import require_authorable
    require_authorable(world, 'repair_prisms')
    from . import dmaencode as dma
    for unit_index, mesh_index in edited:
        unit = None
        for candidate in world.units:
            if candidate.index == unit_index:
                unit = candidate
                break
        if unit is None:
            continue
        for copy in (ring_copies(world, unit) if ring else [unit]):
            mesh = mesh_by_index(copy, mesh_index)
            if mesh is not None:
                blob = dma.repair_prism(blob, world, mesh)
    return blob


def _check_twin(blob, world, twin, decoded):
    """Refuse to write into a ring copy that is not the same geometry."""
    from srcsdk.codecs.psw import require_authorable
    require_authorable(world, '_check_twin')
    other = decode(blob, world, twin.block)
    if other is None or len(other.vertices) != len(decoded.vertices):
        raise WorldEditError(
            "a ring copy of this mesh decodes to a different vertex count, so "
            "it is not the same geometry and this edit must not be written "
            "into it")
    for a, b in zip(other.vertices, decoded.vertices):
        if _apart(a[:3], b[:3]):
            raise WorldEditError(
                "a ring copy of this mesh holds different vertices, so it is "
                "not a copy and this edit must not be written into it")


def colour_adc(world):
    """Whether this world packs the ADC bit in the color array.

    **Asked of the world, never of the title, and never re-derived here.**
    `codecs.psw.StreamedWorld.colour_carries_adc` owns it, because that is
    where the declared generation is read; this asks. The default is the
    conservative one for a world model that does not answer — and it was
    *wrong* while it was the only answer, which is the reason the owner
    exists: `ps2mesh.build_mesh` defaults to True, so reading False for
    Burnout 2 gave this module a triangle list two triangles longer than the
    one the bundle was built from.
    """
    from srcsdk.codecs.psw import require_authorable
    require_authorable(world, 'colour_adc')
    return bool(getattr(world, "colour_carries_adc", False))


def summarise(report, moved_by_mesh):
    """A report a person can read, from `Plan.apply`'s and this module's."""
    return {
        "meshes_edited": len(moved_by_mesh),
        "vertices_moved": sum(moved_by_mesh.values()),
        "blocks_rewritten": report.get("blocks", 0),
        "unpacks_rewritten": report.get("unpacks", 0),
        "problems": list(report.get("problems") or ()),
    }
