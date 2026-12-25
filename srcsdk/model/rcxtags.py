"""srcsdk.model.rcxtags — a Burnout 2 car's tag points: follow the body, or be authored.

**What a tag is** (`codecs.rcx.Tag`): 48 bytes in `maTags` (+144, 64 slots), a
car-space position the engine transforms as a point, a direction it
transforms as a vector, the class number at +12, 1.0 at +28 and 16 zero
bytes; the fifteen `RaceCarPointOffset` records (+3216) say which run of
slots each class owns. The consumers are the lamps and indicators
(`CCoronas::AddRaceCarCoronas`), exhaust pops (`CParticles::DoEnginePop`),
glass shards (`CParticles::DoGlass`) and the siren (`mKojackPoints`).

**Measured RC23** over the 22 SLUS-20497 cars (*rc23/evidence/corpus_b2.json*):

* the class word and the +28 word are **one constant per class across the
  whole corpus** (`CLASS_WORD`, 503 of 503 used slots) and the reserved bytes
  are zero on all of them, so a class can be authored on a car whose donor
  never had it; `mRunningLights` is used by no retail car, so its class word
  is unmeasured and it is refused;
* a car's tags are **identical in its `.rcx` and `.rcf`** (22 of 22), so they
  are the car's and `model.rcxshadow.sync` keeps the two models equal;
* tags sit off the body by class (`ENVELOPE`, the retail maximum distance to
  the nearest body vertex, with a margin): lamps 8-11 cm, exhaust up to 30
  cm, glass shards up to 36 cm (they are inside the cabin).

**Follow** (`follow`): each used slot's position moves by the move of the
body surface it sits on (`model.rcxbody.BodyEdit.surface_displacement`, RC24;
the closest point of the source body's triangles), its direction as the
outward sense; the direction, the class table and every other byte are kept.
On the A4 journey's 0.35 m roof raise the RC23 inverse-distance field raised
the roof light 0.26 m and four glass points on the window's unmoved lower edge
0.05-0.07 m; the surface rule raises the light with the roof and leaves the
glass points where their glass is.

**Author** (`author`): `{class: [(position, direction)]}` replaces those
classes; a class it does not name keeps the car's own slots. The slots are
re-packed in Criterion's exporter order (`codecs.rcx.TAG_LAYOUT_ORDER`) and the
class table re-derived (`codecs.rcx.derive_tag_classes`).

**Check** (`check`): every used tag must lie within its class's envelope of
the car's own body; a tag outside it is named with its distance and the
remedy (place it in Blender). This is what stops a donor's tag being carried
onto a body it no longer touches.
"""
import collections
import math
import struct

from ..codecs import base as codec_base
from ..codecs import rcx as rcx_mod
from . import rcxbody

#: Class number at +12 of every used slot, by class, and the +28 word
#: (`0x3F800000`, 1.0). Constant per class over 503 of 503 retail slots.
CLASS_WORD = collections.OrderedDict([
    ("mGlassPoints", 0), ("mSteamPoints", 1), ("mFirePoints", 2),
    ("mExhaustPoints", 3), ("mFrontLights", 4), ("mRearLights", 5),
    ("mBrakeLights", 7), ("mReverseLights", 8), ("mLeftIndicators", 9),
    ("mRightIndicators", 10), ("mBluesAndTwosRed", 11), ("mStrobes", 12),
    ("mKojackPoints", 13), ("mBluesAndTwosBlue", 14),
])
WORD_28 = 1.0

#: How far a tag may sit from the nearest body vertex, meters: the retail
#: maximum for the class (*rc23/evidence/corpus_b2.json*, race models) plus
#: 25%, never less than 0.15. A placement beyond it no longer touches the body.
_RETAIL_MAX = {
    "mFrontLights": 0.113, "mRearLights": 0.095, "mBrakeLights": 0.090,
    "mReverseLights": 0.078, "mLeftIndicators": 0.095,
    "mRightIndicators": 0.095, "mExhaustPoints": 0.298,
    "mGlassPoints": 0.360, "mSteamPoints": 0.272, "mFirePoints": 0.262,
    "mKojackPoints": 0.187, "mBluesAndTwosBlue": 0.143,
    "mBluesAndTwosRed": 0.142, "mStrobes": 0.003,
}
ENVELOPE = dict((k, max(0.15, v * 1.25)) for k, v in _RETAIL_MAX.items())

#: What each class is, for a sentence a person reads.
LABEL = {
    "mFrontLights": "headlights", "mRearLights": "tail lights",
    "mBrakeLights": "brake lights", "mReverseLights": "reversing lights",
    "mLeftIndicators": "left indicators",
    "mRightIndicators": "right indicators",
    "mExhaustPoints": "exhaust", "mGlassPoints": "glass shards",
    "mSteamPoints": "steam", "mFirePoints": "fire",
    "mKojackPoints": "siren", "mBluesAndTwosBlue": "blue lights",
    "mBluesAndTwosRed": "red lights", "mStrobes": "strobes",
}


class TagRefused(ValueError):
    """An authored tag set this module will not write, with the reason."""


def _parse(blob, path):
    return codec_base.get_codec("rcx").parse(blob,
                                             codec_base.Context(source=path))


def used(car):
    """`[(slot, class name, position, direction)]` in slot order."""
    out = []
    for cls in car.tag_classes:
        for s in cls.slots():
            t = car.tags[s]
            out.append((s, cls.name, tuple(t.position), tuple(t.direction)))
    return sorted(out)


def by_class(car):
    """`{class: [(position, direction)]}` of the car's used slots."""
    out = collections.OrderedDict()
    for _s, name, pos, d in used(car):
        out.setdefault(name, []).append((pos, d))
    return out


def targets(src, source_blob, edit):
    """`{slot: moved position}` for every used slot of the **source** car."""
    body = [p for ps in rcxbody.placed_body(src, source_blob).values()
            for p in ps]
    middle = tuple((min(p[i] for p in body) + max(p[i] for p in body)) / 2.0
                   for i in range(3)) if body else (0.0, 0.0, 0.0)
    out = {}
    for slot, _name, pos, direction in used(src):
        outward = direction
        if rcxbody._norm(outward) < 1e-6:
            outward = rcxbody._sub(pos, middle)
        n = rcxbody._norm(outward) or 1.0
        dv = edit.surface_displacement(pos, tuple(c / n for c in outward))
        out[slot] = (pos[0] + dv[0], pos[1] + dv[1], pos[2] + dv[2])
    return out


def follow(source_blob, out_blob, path, edit=None):
    """`out_blob` with every used tag moved by the body edit.

    **Idempotent**: each target is the *source* slot's position plus the
    body's displacement there, so running it on a car whose tags already
    followed changes nothing. Applies only while the output's class table is
    the source's (an authored tag set is the author's). Returns
    `(blob, report)`; `report["moved"]` counts the slots written.
    """
    report = {"moved": 0, "authored": False}
    src, out = _parse(source_blob, path), _parse(out_blob, path)
    if [(c.name, c.count, c.offset) for c in src.tag_classes] != \
            [(c.name, c.count, c.offset) for c in out.tag_classes]:
        report["authored"] = True
        return out_blob, report
    if edit is None:
        edit = rcxbody.BodyEdit.between_cars(src, source_blob, out, out_blob)
    if not edit.moved:
        return out_blob, report
    e = out.endian
    buf = bytearray(out_blob)
    source_pos = dict((slot, pos) for slot, _n, pos, _d in used(src))
    for slot, pos in sorted(targets(src, source_blob, edit).items()):
        # Only where the body moved: writing `p + 0.0` turns a stored -0.0
        # into +0.0, a changed byte with no edit behind it.
        if max(abs(pos[i] - source_pos[slot][i]) for i in range(3)) <=                 rcxbody.MOVED:
            continue
        at = rcx_mod.OFF_TAGS + 48 * slot
        before = buf[at:at + 12]
        struct.pack_into(e + "3f", buf, at, *pos)
        if buf[at:at + 12] != before:
            report["moved"] += 1
    return bytes(buf), report


def author(blob, path, tags):
    """`blob` with the named classes replaced by `tags`.

    `tags` is `{class: [(position, direction)]}`; an empty list removes the
    class. Raises `TagRefused` for an unmeasured class or more slots than the
    64 the struct holds.
    """
    car = _parse(blob, path)
    current = by_class(car)
    for name in tags:
        if name not in CLASS_WORD:
            raise TagRefused(
                "%s cannot be authored: no retail car uses it, so its class "
                "number is unmeasured" % name)
    merged = collections.OrderedDict()
    for name in rcx_mod.TAG_LAYOUT_ORDER:
        rows = tags.get(name, current.get(name, []))
        if rows:
            merged[name] = rows
    total = sum(len(v) for v in merged.values())
    if total > rcx_mod.TAG_CAPACITY:
        raise TagRefused("%d tag points; the car holds %d"
                         % (total, rcx_mod.TAG_CAPACITY))
    for name, rows in merged.items():
        if len(rows) > 127:
            raise TagRefused("%d %s; a class holds at most 127"
                             % (len(rows), LABEL.get(name, name)))
    e = car.endian
    region = bytearray(rcx_mod.TAG_CAPACITY * 48)
    counts, cursor = {}, 0
    for name, rows in merged.items():
        for pos, d in rows:
            r = bytearray(48)
            struct.pack_into(e + "3f", r, 0, *[float(c) for c in pos])
            struct.pack_into(e + "I", r, 12, CLASS_WORD[name])
            struct.pack_into(e + "3f", r, 16, *[float(c) for c in d])
            struct.pack_into(e + "f", r, 28, WORD_28)
            region[48 * cursor:48 * cursor + 48] = r
            cursor += 1
        counts[name] = len(rows)
    buf = bytearray(blob)
    buf[rcx_mod.OFF_TAGS:rcx_mod.OFF_TAGS + len(region)] = region
    classes = [rcx_mod.TagClass(name, counts.get(name, 0), -1)
               for name in rcx_mod.TAG_CLASSES]
    for i, (_n, count, offset) in enumerate(
            rcx_mod.derive_tag_classes([], classes)):
        struct.pack_into("<2b", buf, rcx_mod.OFF_TAGS_CLASSES + 2 * i,
                         count, offset)
    return bytes(buf)


def _point_triangle(p, a, b, c):
    """Distance from `p` to the triangle `abc` (Ericson, *Real-Time
    Collision Detection* 5.1.5, closest point by Voronoi region)."""
    sub, dot = rcxbody._sub, rcxbody._dot
    ab, ac, ap = sub(b, a), sub(c, a), sub(p, a)
    d1, d2 = dot(ab, ap), dot(ac, ap)
    if d1 <= 0 and d2 <= 0:
        return rcxbody._norm(ap)
    bp = sub(p, b)
    d3, d4 = dot(ab, bp), dot(ac, bp)
    if d3 >= 0 and d4 <= d3:
        return rcxbody._norm(bp)
    vc = d1 * d4 - d3 * d2
    if vc <= 0 and d1 >= 0 and d3 <= 0:
        v = d1 / (d1 - d3)
        q = tuple(a[i] + v * ab[i] for i in range(3))
        return rcxbody._norm(sub(p, q))
    cp = sub(p, c)
    d5, d6 = dot(ab, cp), dot(ac, cp)
    if d6 >= 0 and d5 <= d6:
        return rcxbody._norm(cp)
    vb = d5 * d2 - d1 * d6
    if vb <= 0 and d2 >= 0 and d6 <= 0:
        w = d2 / (d2 - d6)
        q = tuple(a[i] + w * ac[i] for i in range(3))
        return rcxbody._norm(sub(p, q))
    va = d3 * d6 - d5 * d4
    if va <= 0 and (d4 - d3) >= 0 and (d5 - d6) >= 0:
        w = (d4 - d3) / ((d4 - d3) + (d5 - d6))
        q = tuple(b[i] + w * (c[i] - b[i]) for i in range(3))
        return rcxbody._norm(sub(p, q))
    denom = 1.0 / (va + vb + vc)
    v, w = vb * denom, vc * denom
    q = tuple(a[i] + ab[i] * v + ac[i] * w for i in range(3))
    return rcxbody._norm(sub(p, q))


class _Surface(object):
    """The placed body's triangles, for the distance from a point to the
    body's surface: the triangles touching the nearest vertices are asked.
    A modeller's body may be coarse; its surface, not its vertices, is what a
    tag sits on (RC23; the retail envelope was measured to the nearest
    vertex on dense retail bodies, which is never nearer than the surface,
    so the envelope stays conservative)."""

    NEAR = 24

    def __init__(self, car, blob):
        self.points, self.tris = [], []
        at = collections.defaultdict(list)
        for obj in car.geometry_objects():
            if obj.kind not in ("main", "flying"):
                continue
            mesh = rcx_mod._build_mesh(car, obj)
            if mesh is None:
                continue
            for t in car.placements_for(obj):
                base = len(self.points)
                self.points += [tuple(rcx_mod.mesh_mod.transform_point(t, v)[:3])
                                for v in mesh.vertices]
                for tri in mesh.triangles:
                    k = len(self.tris)
                    self.tris.append((base + tri.a, base + tri.b,
                                      base + tri.c))
                    for i in self.tris[-1]:
                        at[i].append(k)
        self.at = at
        self.grid = rcxbody._Grid(self.points, cell=0.1) if self.points \
            else None

    def distance(self, p):
        best = float("inf")
        seen = set()
        for i in self.grid.nearest(p, self.NEAR):
            best = min(best, rcxbody._norm(rcxbody._sub(p, self.points[i])))
            for k in self.at.get(i, ()):
                if k in seen:
                    continue
                seen.add(k)
                a, b, c = (self.points[j] for j in self.tris[k])
                best = min(best, _point_triangle(p, a, b, c))
        return best


def check(blob, path, body_blob=None, body_path=None):
    """Sentences naming every used tag outside its class's envelope of the
    body surface (the race model's body when `body_blob` is given). `[]` is
    a pass."""
    car = _parse(blob, path)
    ref = _parse(body_blob, body_path or path) if body_blob else car
    surface = _Surface(ref, body_blob if body_blob else blob)
    if not surface.points:
        return ["the car has no body to place its tags against"]
    out = []
    for slot, name, pos, _d in used(car):
        limit = ENVELOPE.get(name)
        if limit is None:
            continue
        dist = surface.distance(pos)
        if dist > limit:
            out.append(
                "%s point %d is %.2f m from the body (%s are at most %.2f m "
                "off it on retail cars): place it on the body in Blender (the "
                "Burnout 2 Tags collection) or remove it"
                % (LABEL.get(name, name), slot, dist,
                   LABEL.get(name, name), limit))
    return out


def distances(blob, path):
    """`[(slot, class, distance to the nearest body vertex)]`."""
    car = _parse(blob, path)
    body = [p for ps in rcxbody.placed_body(car, blob).values() for p in ps]
    grid = rcxbody._Grid(body, cell=0.1)
    out = []
    for slot, name, pos, _d in used(car):
        near = body[grid.nearest(pos, 1)[0]]
        out.append((slot, name, math.sqrt(sum((pos[i] - near[i]) ** 2
                                              for i in range(3)))))
    return out
