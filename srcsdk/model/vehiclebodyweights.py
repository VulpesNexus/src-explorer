r"""
srcsdk.model.vehiclebodyweights — how the body crumples, stated by a modeler.

    body vertex  ->  its weights on the eight deformation zones  ->  two lanes

**Why this exists (RC24, audit F7).** Every body vertex of an authored
Burnout 3 car carries two influence lanes naming two of the eight deformation
zones (`vehicledeform.ZONE_NAMES`) and how much of the vertex follows each.
Until RC24 those lanes came from one place only, `carbuild.body_influence`: a
position rule that reproduces retail's blend decision on 97.55% of 405,997
retail body vertices and that no modeler could change. The part crumple
weights (RC22, `vehiclepartweights`) already had the shape that was asked
for -- *"Default filled in for the user, then custom weights if the user
desires to push it one step further"* -- and this module gives the body the
same shape.

What a modeler states
---------------------
**One vertex group per zone**, named in `GROUPS` (`Burnout Body Rear Left`
and seven others). A vertex's weight in a group is how much of it follows
that zone's bone when the game crumples the car. It is the ordinary Blender
idea of skin weights, and it is the only one that can express everything a
retail body vertex holds: *which* two zones, and the split between them.

What the file can hold, and so what a statement becomes (decoded, the
encoding facts in `carbuild` above `BLEND_LATERAL_HALF_WIDTH`, measured over
the 405,997 body vertices of the 67 retail SLUS-21050 cars):

* **two lanes, no more.** A vertex in three or more groups keeps its two
  heaviest; the build report counts every vertex that lost a lane
  (`dropped`), so a painting the format cannot hold is said, never smoothed;
* **the split is the modeler's**: lane A carries
  `w_A / (w_A + w_B)` of the vertex, lane B the rest, larger lane first
  (retail: lane A is the larger on 136,616 of 136,616 blends);
* **the total is the game's, not the modeler's.** Retail's lane pair sums to
  a per-vertex uniform draw on [0.8, 1.0) (fact 2), and that draw is kept,
  from the same position hash the default uses. Only the proportion between
  the two zones is read from the groups, so a modeler who normalizes and one
  who does not get the same car. *What the engine does with the total is
  unmeasured*, which is why it is not offered as a control;
* **a single zone** is written as retail writes its 269,381 single-lane body
  vertices: lane A live, lane B the inert word 0 (zone 0, weight 0);
* a vertex in no group, or whose groups are all zero, takes the default.

Ties between the two heaviest zones go to the zone the default rule names
first, then to the lower zone number, so a body filled in with the default
(`blender.bodyweights.default_weights`) and exported unchanged writes the
default's own lanes.

**No order is imposed on the pair.** Retail pairs a zone with one fixed
partner (roof over the cell beneath it, an end cell with the opposite side);
a modeler may pair any two zones. The engine's skinning reads two indices
and two weights and nothing in the decoded consumer restricts the pair, but
**no retail car authors a non-adjacent pair** (face-adjacent on 135,788 of
136,616 blends, 99.39%), so what such a crumple looks like in game is
unmeasured; the report says how many vertices state a pair retail never
writes (`unusual_pairs`).

Stdlib-only.
"""

import collections

#: The eight groups, in zone order: `GROUPS[z]` states zone `z`.
#: `blender.bodyweights.GROUPS` restates them and a test asserts they agree.
ZONE_LABELS = ("Rear Section", "Rear Left", "Rear Right", "Front Section",
               "Front Left", "Front Right", "Roof Rear", "Roof Front")
GROUP_PREFIX = "Burnout Body "
GROUPS = tuple(GROUP_PREFIX + label for label in ZONE_LABELS)
NUM_ZONES = len(GROUPS)

#: The ordered zone pairs retail blends, from the deformation census
#: (`carbuild`, fact 1): the roof cells over the cell beneath them, an end
#: cell with the opposite side. Used only to *report* a pair retail never
#: writes, never to refuse one.
RETAIL_PAIRS = frozenset([
    (6, 0), (6, 1), (6, 2), (7, 3), (7, 4), (7, 5),
    (1, 2), (2, 1), (4, 5), (5, 4)])

#: One body vertex's statement, resolved: the two zones in lane order, lane
#: A's share of the pair, and how many stated zones did not fit.
Stated = collections.namedtuple("Stated", "zone_a zone_b share_a dropped")


def zone_of_group(name):
    """The zone a group name states, or None for any other group."""
    try:
        return GROUPS.index(name)
    except ValueError:
        return None


def resolve(weights, prefer=None):
    """`Stated` for one vertex's `[(zone, weight), ...]`, or None.

    `weights` holds the vertex's weight in each zone group it belongs to.
    Zero and negative weights state nothing; a vertex with nothing left is
    `None`, "take the default". `prefer` is the zone the default would name
    first and wins a tie between the two heaviest. A zone outside 0..7 is
    refused: it is not a bone this rig has.
    """
    clean = {}
    for zone, weight in weights or ():
        zone = int(zone)
        if not 0 <= zone < NUM_ZONES:
            raise ValueError(
                "zone %d is not one of Burnout 3's %d deformation zones"
                % (zone, NUM_ZONES))
        weight = float(weight)
        if weight != weight or weight in (float("inf"), float("-inf")):
            raise ValueError("a body crumple weight of %r is not a number"
                             % (weight,))
        if weight > 0.0:
            clean[zone] = clean.get(zone, 0.0) + weight
    if not clean:
        return None
    order = sorted(clean, key=lambda z: (-clean[z], z != prefer, z))
    a = order[0]
    if len(order) == 1:
        return Stated(a, None, 1.0, 0)
    b = order[1]
    share = clean[a] / (clean[a] + clean[b])
    return Stated(a, b, share, len(order) - 2)


def from_projection(row):
    """`[(zone, weight), ...]` from one projection entry, or None.

    The add-on writes each vertex as `[[zone, weight], ...]` or `null`.
    """
    if row is None:
        return None
    out = []
    for item in row:
        if len(item) != 2:
            raise ValueError("a body weight entry is [zone, weight] and this "
                             "one is %r" % (item,))
        out.append((int(item[0]), float(item[1])))
    return out


def retail_rows(model, lods=None):
    """A car's own body lanes, as the zone weights a modeler would paint.

        [{"lod", "mesh_index", "which", "weights", "corner_weights"}]

    `weights` holds one `[[zone, weight], ...]` per vertex of the block (the
    pair's weight bytes over 252, so a share survives exactly), aligned with
    the vertex list `codecs.bgvmodel.model_scene` builds, and
    `corner_weights` the same per face corner, the way
    `vehiclepartweights.retail_shares` states a part's. `tools.assetexport`
    writes them into the bundle's rig document (`body_vertex_weights`) and
    `blender.scenebuild._import_vehicle_rig` into the eight groups
    (`blender.bodyweights.write_source`), so a clone shows its own crumple.
    At build, `tools.carauthor._carry_clone_body` carries the source's words
    by position, and `carbuild.body_influences` keeps them for a vertex whose
    painted zones and split still equal them -- so an import exported
    unchanged writes the file's own words, total included.
    """
    import struct
    from ..codecs import bgvmodel
    from . import ps2mesh, vehicledeform

    out = []
    for lod, obj, mesh, which, block in bgvmodel.render_blocks(model, lods):
        if obj.role != "body":
            continue
        payload, endian = model.payload, model.endian
        verts, values = [], []
        for index, group in enumerate(vehicledeform._batches(block)):
            position = group[0]
            pts = [struct.unpack_from(endian + "3f", payload,
                                      position.payload_offset + 16 * j)
                   for j in range(position.num)]
            skip = (ps2mesh.STRIP_OVERLAP
                    if index and len(verts) >= ps2mesh.STRIP_OVERLAP
                    and verts[-ps2mesh.STRIP_OVERLAP:]
                    == pts[:ps2mesh.STRIP_OVERLAP] else 0)
            influence = vehicledeform._influence_array(group)
            for j in range(skip, position.num):
                row = None
                if influence is not None:
                    quad, lane = divmod(j, vehicledeform.GROUP)
                    qa = vehicledeform.GROUP * quad + vehicledeform.PHASE_A
                    qb = vehicledeform.GROUP * quad + vehicledeform.PHASE_B
                    if qb < influence.num:
                        row = lanes_to_weights(*(
                            struct.unpack_from(
                                endian + "H", payload,
                                influence.payload_offset + 8 * q + 2 * lane)[0]
                            for q in (qa, qb)))
                values.append(row)
            verts.extend(pts[skip:])
        try:
            geo = ps2mesh.build_mesh(payload, block, endian, name="body")
        except Exception:                                     # noqa: BLE001
            continue
        if [tuple(v) for v in geo.vertices] != [tuple(v) for v in verts]:
            continue
        out.append({"lod": int(lod.level), "mesh_index": int(mesh.index),
                    "which": which, "weights": values,
                    "corner_weights": [values[i] for t in geo.triangles
                                       for i in (t.a, t.b, t.c)]})
    return out


def lanes_to_weights(word_a, word_b):
    """`[[zone, weight], ...]` for two stored lanes, or None when both are 0.

    The weight is the lane's byte over `vehicledeform.WEIGHT_PAIR_NORMAL`, so
    the share between the two lanes is the file's exactly.
    """
    from . import vehicledeform
    out = {}
    for word in (word_a, word_b):
        w = vehicledeform.weight_of(word)
        if w:
            z = vehicledeform.zone_of(word)
            out[z] = out.get(z, 0) + w
    if not out:
        return None
    return [[z, round(w / float(vehicledeform.WEIGHT_PAIR_NORMAL), 6)]
            for z, w in sorted(out.items(), key=lambda kv: (-kv[1], kv[0]))]


def contract():
    """What the Blender contract carries: the group names, in zone order."""
    return {"groups": list(GROUPS),
            "zones": [{"zone": z, "group": g, "label": ZONE_LABELS[z]}
                      for z, g in enumerate(GROUPS)]}
