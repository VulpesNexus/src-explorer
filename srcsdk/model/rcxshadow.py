"""srcsdk.model.rcxshadow — a Burnout 2 car's body shadow follows its body.

**What the shadow is** (measured RC23 over the 22 SLUS-20497 cars,
*rc23/evidence/corpus_b2.json*). `mpMainShadowObject` (+128) is one render
object of `V4_32` positions only, drawn in car space and projected by
`CProjectedShadow::RenderProjectedShadow`: 494-890 triangles, a low-poly copy
of the body whose vertices sit a median 0-10 cm from the nearest body vertex
(95th percentile at most 21 cm) and whose box matches the body's within a few
centimetres on most cars. `mpWheelShadowObject` (+132) is the wheel's, drawn
`mnNumShadowWheels` times through the wheel matrices. **Both chains are byte
for byte the same in a car's `.rcx` and `.rcf`** (22 of 22 cars, both
objects), and so are the 64 tag slots: the shadow and the tags are the car's,
not one model's.

**Follow** (`follow`). Each body-shadow vertex moves by the move of the body
surface it sits over (`model.rcxbody.BodyEdit.surface_displacement`: the
closest point of the source body's triangles, RC24), with the direction away
from the shadow's centre as the outward sense for coincident shells. Until
RC24 it read the inverse-distance field of the nearest body vertices, and on
the A4 journey's 0.35 m roof raise the shadow's roof rose a graded 0 to 0.35 m
(V-B2-RESHAPE-FOLLOW-A4). The chain is regenerated through
`tools.vehiclegen` with the per-object transform table, so its length and
place do not change and nothing but positions moves. A shadow the author
reshaped in Blender is theirs and is not followed (`explicit`).

**Derive** (`derive`). A replacement body has no correspondence with the
donor's shadow, so a shadow is built from the new body: its main and flying
triangles (placed) are clustered on a grid (`cluster`), the cell growing until
the result fits the retail budget (`TRIANGLE_BUDGET`, the largest retail
shadow), then stripped and encoded as a `shadow` object. What it keeps is the
body's outline at the grid's resolution, which is what a projected shadow
shows.

**Shared** (`sync`). The front-end model gets the race model's shadow chains
and tag slots, which restores the retail invariant above after either model
was written.
"""
import collections
import math
import struct

from ..codecs import base as codec_base
from ..codecs import rcx as rcx_mod
from . import rcxbody

#: The largest retail body shadow (SPORTCS, 890 triangles). A derived shadow
#: is clustered until it fits; the clustering is coarsened, never truncated.
TRIANGLE_BUDGET = 890
#: The first clustering cell a derived shadow tries, metres, and the factor
#: it grows by while the shadow is over budget.
CLUSTER_START = 0.04
CLUSTER_GROW = 1.25

BODY_SHADOW = ("shadow", 0)
WHEEL_SHADOW = ("shadow", rcx_mod.WHEEL_SHADOW_INDEX)


def _parse(blob, path):
    return codec_base.get_codec("rcx").parse(blob,
                                             codec_base.Context(source=path))


def _object(car, kind, index):
    for o in car.objects:
        if o.kind == kind and o.index == index:
            return o
    return None


def shadow_positions(car, key=BODY_SHADOW):
    obj = _object(car, *key)
    if obj is None or obj.block is None:
        return []
    mesh = rcx_mod._build_mesh(car, obj)
    return [tuple(v[:3]) for v in mesh.vertices] if mesh else []


def _centre(points):
    lo = [min(p[i] for p in points) for i in range(3)]
    hi = [max(p[i] for p in points) for i in range(3)]
    return tuple((lo[i] + hi[i]) / 2.0 for i in range(3))


def follow_table(car, edit):
    """`{source position: moved position}` for every body-shadow vertex of
    the **source** car `car`."""
    pts = shadow_positions(car)
    if not pts:
        return {}
    middle = _centre(pts)
    table = {}
    for p in pts:
        key = tuple(float(c) for c in p)
        if key in table:
            continue
        out = rcxbody._sub(p, middle)
        n = rcxbody._norm(out) or 1.0
        dv = edit.surface_displacement(p, (out[0] / n, out[1] / n,
                                           out[2] / n))
        table[key] = (p[0] + dv[0], p[1] + dv[1], p[2] + dv[2])
    return table


def _quantised(p):
    """A position as the file stores it (float32), for comparison."""
    return tuple(struct.unpack("<3f", struct.pack("<3f", *p[:3])))


def follow(source_blob, out_blob, path, edit=None, explicit=False):
    """`out_blob` with its body shadow moved with the body edit.

    Returns `(blob, report)`. **Idempotent**: the target of every shadow
    vertex is computed from the *source* car's shadow, so a shadow that
    already followed is left as it is (which is what lets `tools.rcxreturn`
    check a written car by running this again). Unchanged when the body did
    not move, when the car has no body shadow, when the output's shadow is
    no longer the source's (the author reshaped or replaced it), or when
    `explicit`.
    """
    report = {"shadow_vertices": 0, "explicit": bool(explicit),
              "followed": False}
    if explicit:
        return out_blob, report
    src, out = _parse(source_blob, path), _parse(out_blob, path)
    if edit is None:
        edit = rcxbody.BodyEdit.between_cars(src, source_blob, out, out_blob)
    if not edit.moved:
        return out_blob, report
    src_pts, out_pts = shadow_positions(src), shadow_positions(out)
    if not src_pts or len(src_pts) != len(out_pts):
        return out_blob, report
    table = follow_table(src, edit)
    targets = [_quantised(table[tuple(float(c) for c in p)]) for p in src_pts]
    if [_quantised(p) for p in out_pts] == targets:
        report["followed"] = True
        return out_blob, report
    if [_quantised(p) for p in out_pts] != [_quantised(p) for p in src_pts]:
        report["explicit"] = True
        return out_blob, report
    moved = dict((k, v) for k, v in table.items()
                 if max(abs(k[i] - v[i]) for i in range(3)) > rcxbody.MOVED)
    if not moved:
        return out_blob, report
    from ..tools import vehiclegen

    def apply(p):
        return moved.get(tuple(float(c) for c in p[:3]), tuple(p))
    blob = vehiclegen.generate(out_blob, path,
                               transforms={BODY_SHADOW: apply})
    report["shadow_vertices"] = len(moved)
    report["followed"] = True
    return blob, report


# ------------------------------------------------------------ derivation

def cluster(triangles, cell):
    """Vertex clustering: every corner snaps to the mean of its grid cell;
    triangles that collapse, and duplicates, are dropped. Returns
    `(positions, [(a, b, c)])` with winding kept."""
    def key(p):
        return (int(math.floor(p[0] / cell)), int(math.floor(p[1] / cell)),
                int(math.floor(p[2] / cell)))
    sums = collections.OrderedDict()
    for tri in triangles:
        for p in tri:
            k = key(p)
            s = sums.setdefault(k, [0.0, 0.0, 0.0, 0])
            s[0] += p[0]
            s[1] += p[1]
            s[2] += p[2]
            s[3] += 1
    index = {}
    positions = []
    for k, s in sums.items():
        index[k] = len(positions)
        positions.append((s[0] / s[3], s[1] / s[3], s[2] / s[3]))
    out, seen = [], set()
    for tri in triangles:
        a, b, c = (index[key(p)] for p in tri)
        if a == b or b == c or a == c:
            continue
        canon = min((a, b, c), (b, c, a), (c, a, b))
        if canon in seen:
            continue
        seen.add(canon)
        out.append((a, b, c))
    return positions, out


def body_triangles(car, blob=None):
    """Placed main and flying triangles, as position triples. Glass included:
    the shadow covers the cabin."""
    out = []
    for obj in car.geometry_objects():
        if obj.kind not in ("main", "flying"):
            continue
        mesh = rcx_mod._build_mesh(car, obj)
        if mesh is None:
            continue
        for t in car.placements_for(obj):
            pts = [tuple(rcx_mod.mesh_mod.transform_point(t, v)[:3])
                   for v in mesh.vertices]
            for tri in mesh.triangles:
                out.append((pts[tri.a], pts[tri.b], pts[tri.c]))
    return out


def derive(triangles, budget=TRIANGLE_BUDGET):
    """`(positions, faces, cell)` of a shadow built from body triangles."""
    cell = CLUSTER_START
    while True:
        positions, faces = cluster(triangles, cell)
        if len(faces) <= budget:
            return positions, faces, cell
        cell *= CLUSTER_GROW


def encode(positions, faces):
    """A body-shadow chain from a triangle list (positions only)."""
    from . import carencode, vifencode
    from . import vertexpack as vp
    indices, adc = carencode.strip_and_check(faces)
    stream = [positions[i] for i in indices]
    batches = []
    for s, e in vifencode.split_batches(len(stream), "shadow"):
        seg = stream[s:e]
        flags = adc[s:e]
        pos = bytearray(vp.pack_positions(seg, 4))
        for i, f in enumerate(flags):
            struct.pack_into("<I", pos, i * 16 + 12,
                             rcx_mod.ps2mesh.ADC_BIT if f else 0)
        batches.append({"position": bytes(pos)})
    return vifencode.encode_object(batches, ".rcx", "shadow")


# ------------------------------------------------------------ shared data

#: The tag slots and their class table, `maTags` through the fifteen
#: `RaceCarPointOffset` records: shared by a car's two models.
TAG_SPAN = (rcx_mod.OFF_TAGS,
            rcx_mod.OFF_TAGS_CLASSES + rcx_mod.TAG_CLASS_BYTES)


def shared_of(blob, path):
    """`(body shadow chain, wheel shadow chain, tag bytes, skin)` of a
    model; the skin is its pixel and palette bytes (identical in a car's two
    models on 22 of 22 retail cars, *rc23/research/laneB*), None where the
    skin is not the one writable shape."""
    from . import vehicleskinb2
    car = _parse(blob, path)
    out = []
    for key in (BODY_SHADOW, WHEEL_SHADOW):
        obj = _object(car, *key)
        out.append(None if obj is None or obj.block is None else
                   blob[obj.block.offset:obj.block.offset + obj.block.size])
    out.append(blob[TAG_SPAN[0]:TAG_SPAN[1]])
    try:
        site = vehicleskinb2.skin_site(blob, path)
        out.append(blob[site.pixels:site.pixels + site.pixel_bytes]
                   + blob[site.palette:site.palette
                          + vehicleskinb2.CLUT_BYTES])
    except vehicleskinb2.SkinRefused:
        out.append(None)
    return tuple(out)


def sync(race_blob, race_path, frontend_blob, frontend_path):
    """The front-end model with the race model's shadows and tags.

    Returns `(blob, changed)`; `changed` names what differed. An unedited
    retail pair already agrees (22 of 22), so it comes back unchanged.
    """
    want = shared_of(race_blob, race_path)
    have = shared_of(frontend_blob, frontend_path)
    changed = []
    blob = frontend_blob
    chains = {}
    for key, w, h in ((BODY_SHADOW, want[0], have[0]),
                      (WHEEL_SHADOW, want[1], have[1])):
        if w is not None and w != h:
            chains[key] = w
            changed.append("%s[%d]" % key)
    if chains:
        from . import rcxauthor
        blob = rcxauthor.replace_chains(blob, frontend_path, chains)
    if want[2] != have[2]:
        buf = bytearray(blob)
        buf[TAG_SPAN[0]:TAG_SPAN[1]] = want[2]
        blob = bytes(buf)
        changed.append("tags")
    if want[3] is not None and have[3] is not None and want[3] != have[3]:
        from . import vehicleskinb2
        site = vehicleskinb2.skin_site(race_blob, race_path)
        raster = vehicleskinb2.read(race_blob, site)
        blob = vehicleskinb2.write(blob, frontend_path, raster)[0]
        changed.append("skin")
    return blob, changed
