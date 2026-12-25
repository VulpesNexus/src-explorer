"""srcsdk.knowledge.filepictures — pictures that make a plain ``.glb`` look like
the 3D view.

A glTF reader draws two things in a way of its own, and a file cannot tell it
otherwise. What it can do is hold a picture made for that way. (The Blender
bundle keeps the game's own pictures, for they go back into the game, and its
materials do the same two things with nodes: ``blender.scenebuild``.)

* **A cut-out near and far** (:func:`cut_shape`). The game tests the picture at
  full size, mostly against a low alpha, so a needle one texel wide comes out
  almost two wide. A reader has one cutoff for every distance, and at a low one
  a far fence is a wall. The alpha is changed instead, so that a test at a
  higher cutoff draws the same shape.
* **What shines through** (:func:`mixed`). The game mixes a see-through
  surface with what is behind it as both are shown. A reader mixes their
  linear light, where a white of 10% turns a dark wall twice as bright, and
  dark glass is nearly clear. The alpha is changed instead, to the one that
  comes nearest over what stands around the surface (:class:`Behind`).

:func:`cut_by_light` prepares a third: a face lit brighter than white wears a
brighter picture, and one that reaches from there into the shade is cut in two.
"""
from __future__ import annotations

import copy
import math

from ..model import gltf
from ..model import mesh as mesh_mod

#: The cutoffs a changed picture may be tested at (:func:`cut_shape`).
CUTOFFS = tuple(k / 100.0 for k in range(30, 71, 5))
#: How many times a picture is halved to see what it looks like far away, and
#: how many of its texels are looked at each time.
HALVINGS, LOOKED_AT = 3, 1024


def cut_shape(width: int, height: int, alpha: bytes, cutoff: float,
              far: float, repeats: tuple = (True, True)) -> tuple:
    """``(alpha, cutoff)`` for a cut-out whose alpha is on or off.

    Between two texels a filter draws a straight line, and an affine change of
    the alpha moves a cutoff along it: what ``1 - (1 - a)(1 - c) / (1 - t)``
    leaves at or above ``c`` is what ``a`` has at or above ``t``. Texels that
    touch no drawn one stay at nothing, which is what keeps the picture open
    when it is shrunk. ``c`` is the one of :data:`CUTOFFS` whose shape is
    nearest to the view's, which draws a shrunk texel by how much of it is
    solid. The picture as it is, tested at ``far``, is asked with them, and
    wins on some: a picture of the GameCube tested at 251 of 255 is one.
    """
    least = cutoff * 255.0 - 1e-6
    near = _touching(bytes(a >= least for a in range(256)), alpha,
                     width, height, repeats)
    off = _touching(bytes(a < least for a in range(256)), alpha,
                    width, height, repeats) if cutoff > CUTOFFS[0] else near
    levels = _shrunk(width, height, alpha, near, off)
    best = (_missed(width, height, alpha, cutoff, far)
            + sum(_apart(level, lambda a, n, _na, _oa: a, far)
                  for level in levels), 0.0, far, None)
    for c in CUTOFFS:
        if c > cutoff >= 0.5:
            continue                # A strict test is never made stricter.
        if c >= cutoff:
            k = (1.0 - c) / (1.0 - cutoff) if cutoff < 1.0 else 1.0
            left = sum(_apart(level, lambda a, n, na, oa: n - k * (n - na), c)
                       for level in levels)
        else:
            k = 1.0 - c / cutoff
            left = sum(_apart(level, lambda a, n, na, oa: a - k * oa, c)
                       for level in levels)
        best = min(best, (left, abs(c - 0.45), c, near), key=lambda row: row[:3])
    _left, _middle, c, changed = best
    if changed is None:
        return alpha, far
    if c >= cutoff:
        k = (1.0 - c) / (1.0 - cutoff) if cutoff < 1.0 else 1.0
        line = bytes(round(255.0 - (255 - a) * k) for a in range(256))
        return _where(near, alpha.translate(line), bytes(len(alpha))), c
    line = bytes(round(a * c / cutoff) for a in range(256))
    return _where(off, alpha.translate(line), alpha), c


#: The steps a value is told in, each so many times the last: light and ground
#: are asked for a surface, and near ones share a picture.
STEP = 1.5
#: How bright what stands behind a surface is where nothing solid is near.
ANYTHING = 0.3
#: A share of itself this small is not drawn, as in the view.
UNSEEN = 0.0039
#: How the values around one ground lie, and how often each is met.
SPREAD = ((0.7, 1.0), (1.0, 2.0), (1.4, 1.0))


def stepped(value: float) -> float:
    """``value``, 0 to 1, as the nearest of the steps."""
    return STEP ** min(0, max(-12, round(math.log(max(value, 1e-6), STEP))))


class Behind:
    """How bright the solid surfaces of a scene are, by place.

    ``add`` takes faces and ``at`` answers for a place: the mean of what is in
    a cell and in those around it, each face by its size.
    """

    CELL = 12.0

    def __init__(self) -> None:
        self.cells: dict = {}

    def add(self, points, value: float, faces: int = 1) -> None:
        """One face: its three corners and how bright it is shown. It may
        stand for as many ``faces`` like it."""
        (ax, ay, az), (bx, by, bz), (cx, cy, cz) = points
        ux, uy, uz, vx, vy, vz = (bx - ax, by - ay, bz - az,
                                  cx - ax, cy - ay, cz - az)
        size = math.hypot(uy * vz - uz * vy, uz * vx - ux * vz,
                          ux * vy - uy * vx)
        if not math.isfinite(size + value):
            return                      # A damaged corner, or damaged light.
        cell = self.cells.setdefault(
            (int((ax + bx + cx) / 3.0 // self.CELL),
             int((ay + by + cy) / 3.0 // self.CELL),
             int((az + bz + cz) / 3.0 // self.CELL)), [0.0, 0.0])
        # A face larger than a cell is not everywhere in it.
        size = min(size, self.CELL ** 2) * faces
        cell[0] += size * value
        cell[1] += size

    def at(self, places) -> float | None:
        """The mean around some places, or None where nothing solid is."""
        total = size = 0.0
        for x, y, z in {tuple(int(v // self.CELL) for v in place)
                        for place in places if math.isfinite(sum(place))}:
            for i in (x - 1, x, x + 1):
                for j in (y - 1, y, y + 1):
                    for k in (z - 1, z, z + 1):
                        cell = self.cells.get((i, j, k))
                        if cell:
                            total += cell[0]
                            size += cell[1]
        return total / size if size else None


def state_ground(scene, images, brighten: bool = False) -> dict:
    """``{material: how bright what stands around it is shown}`` for every
    see-through material of a bundle's scene (:class:`Behind`)."""
    declared = getattr(scene, "material_alpha", None) or {}
    behind, places, means = Behind(), {}, {}

    def mean(name: str) -> float:
        if name not in means:
            track = images.get(name)
            rgba = track.rgba if track is not None and track.rgba else b""
            seen = [c for i in range(0, len(rgba),
                                     4 * (len(rgba) // 4 // 256 | 1))
                    if rgba[i + 3] >= 8 for c in rgba[i:i + 3]]
            means[name] = sum(seen) / 255.0 / len(seen) if seen else 1.0
        return means[name]

    for at, placement in enumerate(scene.placements()):
        mesh = scene.meshes[placement[0]]
        role = str((scene.mesh_extras_for(at) or {}).get("srcsdk.object_role")
                   or "")
        if not mesh.triangles or role in ("sky", "collision", "logical"):
            continue
        painted = (scene.extras_for(at) or {}).get("instance_colour")
        clear = getattr(mesh.draw_state, "equation", "") not in ("", "replace")
        points = scene.world_vertices(placement)
        step = len(mesh.triangles) // 64 | 1
        for k, t in enumerate(mesh.triangles):
            slot = t.material
            name = (mesh.materials[slot] if isinstance(slot, int)
                    and 0 <= slot < len(mesh.materials) else "")
            corners = [points[i] for i in t[:3]]
            if clear or declared.get(name, ("",))[0] == "BLEND":
                if k % step == 0:
                    places.setdefault(name, []).append(tuple(
                        sum(axis) / 3.0 for axis in zip(*corners)))
                continue
            light = 1.0
            if painted and not mesh.colors:
                light = sum(painted[:3]) / 3.0
            elif mesh.colors:
                light = (sum(c for i in t[:3] for c in mesh.colors[i][:3])
                         / 9.0 / (mesh.color_unity or gltf.PS2_COLOUR_UNITY))
            light = min(1.0, light)
            behind.add(corners, gltf.to_display(light * gltf.to_linear(
                mean(name))) if brighten else light * mean(name))
    out = {}
    for name, held in places.items():
        value = behind.at(held)
        out[name] = round(ANYTHING if value is None else max(value, 0.02), 4)
    return out


def mixed(rgba: bytes, equation: str, shares, light, ground: float = ANYTHING,
          brighten: bool = False, gain: float = 1.0) -> bytes:
    """A see-through picture for a reader that mixes linear light.

    ``shares`` is how much of itself the game mixes in for each alpha byte, 0
    to 1, and ``equation`` how (``gsstate.blend_rule``): ``"over"``, ``"add"``,
    or ``"subtract"``. ``light`` is the baked light on the surface, which the
    reader multiplies the picture by, ``brighten`` the view's switch, and
    ``gain`` how much brighter the picture is made for it; both may be three
    values, one a channel. ``ground`` is about how bright what lies behind is
    shown, 0 to 1.

    The color stays, and the alpha is the one that leaves the least mean
    square difference as a display shows it. A changed color comes nearer
    still, texel by texel, but where a picture fades out it changes with the
    alpha, and the filter between two texels then drew a bright rim around
    each patch of sun (Burnout 1 ``USA3``). What adds light has no color of
    its own that covers: it gets its hue at full brightness, and what takes
    light away gets black.
    """
    grounds = [(g, gltf.to_linear(g), w) for g, w in (
        (min(1.0, ground * k), w) for k, w in SPREAD)]

    lights, gains = gltf._three(light), gltf._three(gain)

    def seen(value: float, light: float) -> float:
        """A picture's value, 0 to 1, as the reader shows it in this light."""
        return (gltf.to_display(min(1.0, light * gltf.to_linear(value)))
                if brighten else min(1.0, light * value))

    shown = [[seen(c / 255.0, lit) for c in range(256)] for lit in lights]
    lifted = [[min(255, round(255.0 * (gltf.to_display(
        gain * gltf.to_linear(c / 255.0)) if brighten else gain * c / 255.0)))
        for c in range(256)] for gain in gains]
    fits: dict = {}

    def fit(k: int, value: int, own: int, share: float) -> tuple:
        """One channel: what an alpha of 1 would change, times what is wanted
        to change, and times itself, both summed over the grounds."""
        key = lights[k], value, own, share
        if key not in fits:
            light_, cross, square = shown[k][value], 0.0, 0.0
            cover = gltf.to_linear(shown[k][own])
            for before, linear, weight in grounds:
                want = (share * light_ + (1.0 - share) * before
                        if equation == "over" else
                        min(1.0, before + share * light_) if equation == "add"
                        else max(0.0, before - share * light_))
                weight /= _steepness(want) ** 2
                cross += weight * (gltf.to_linear(want) - linear) \
                    * (cover - linear)
                square += weight * (cover - linear) ** 2
            fits[key] = cross, square
        return fits[key]

    texels, out = {}, bytearray(len(rgba))
    for i in range(0, len(rgba), 4):
        texel = rgba[i:i + 4]
        made = texels.get(texel)
        if made is None:
            share, rgb = shares[texel[3]], texel[:3]
            if equation == "add":
                most = max(rgb) or 1
                own = bytes(c * 255 // most for c in rgb)
            else:
                own = rgb if equation == "over" else b"\0\0\0"
            if share <= UNSEEN or share >= 1.0 and equation == "over":
                alpha = 255 if share > UNSEEN else 0
            else:
                rows = [fit(k, c, o, share) for k, (c, o)
                        in enumerate(zip(rgb, own))]
                square = sum(row[1] for row in rows)
                alpha = (sum(row[0] for row in rows) / square if square > 1e-9
                         else share)
                alpha = round(255.0 * min(1.0, max(0.0, alpha)))
            made = texels[texel] = bytes(
                table[c] for table, c in zip(lifted, own)) + bytes((alpha,))
        out[i:i + 4] = made
    return bytes(out)


def cut_by_light(mesh, faces, levels):
    """``mesh`` with the faces at the places ``faces`` cut where their light
    passes one of ``levels``, 1.0 being white, in rising order.

    A face lit past white wears a picture made as much brighter, and one
    picture cannot serve a face that is lit at 1.9 at one corner and at 0.6 at
    another: the white line across it came out gray in the shade. The cut runs
    along a line of equal light. Two faces that share an edge are cut at the
    same places on it, for each place is worked out from the darker end.
    """
    unity = float(mesh.color_unity or gltf.PS2_COLOUR_UNITY)
    out = copy.copy(mesh)
    out.vertices, out.colors = list(mesh.vertices), list(mesh.colors)
    out.normals = list(mesh.normals)
    out.uvs = [list(row) for row in mesh.uvs]
    out.triangles, out.draw_batches = [], ()
    light = [max(c[:3]) / unity for c in mesh.colors]
    made = {}

    def place(i, j, level):
        """The corner on the edge from i to j where the light is ``level``."""
        if (light[j], out.vertices[j]) < (light[i], out.vertices[i]):
            i, j = j, i
        if (i, j, level) not in made:
            share = (level - light[i]) / (light[j] - light[i])
            for row in (out.vertices, out.colors, out.normals, *out.uvs):
                if row:
                    row.append(tuple(a + (b - a) * share
                                     for a, b in zip(row[i], row[j])))
            light.append(level)
            made[i, j, level] = len(light) - 1
        return made[i, j, level]

    for k, t in enumerate(mesh.triangles):
        if k not in faces:
            out.triangles.append(t)
            continue
        whole = tuple(t[:3])
        for level in levels:
            if not min(light[i] for i in whole) < level \
                    < max(light[i] for i in whole):
                continue
            low, high = [], []
            for i, j in zip(whole, whole[1:] + whole[:1]):
                if light[i] <= level:
                    low.append(i)
                if light[i] >= level:
                    high.append(i)
                if (light[i] - level) * (light[j] - level) < 0.0:
                    at = place(i, j, level)
                    low.append(at)
                    high.append(at)
            out.triangles += [mesh_mod.Triangle(low[0], low[n], low[n + 1], t.material)
                              for n in range(1, len(low) - 1)]
            whole = tuple(high)
        out.triangles += [mesh_mod.Triangle(whole[0], whole[n], whole[n + 1], t.material)
                          for n in range(1, len(whole) - 1)]
    return out


def _steepness(value: float) -> float:
    """How much linear light one step of a display value is."""
    return (1.0 / 12.92 if value <= 0.04045
            else 2.4 / 1.055 * ((value + 0.055) / 1.055) ** 1.4)


def _touching(table: bytes, alpha: bytes, width: int, height: int,
              repeats: tuple) -> bytes:
    """255 where a texel or one of the eight around it is 1 in ``table``."""
    marks, whole = alpha.translate(table), (1 << 8 * width) - 1
    rows = []
    for y in range(height):
        row = int.from_bytes(marks[y * width:(y + 1) * width], "little")
        wide = row | row << 8 | row >> 8
        if repeats[0]:
            wide |= row >> 8 * (width - 1) | row << 8 * (width - 1)
        rows.append(wide & whole)
    out = []
    for y in range(height):
        above = rows[y - 1] if y or repeats[1] else 0
        below = (rows[(y + 1) % height] if y + 1 < height or repeats[1] else 0)
        out.append((rows[y] | above | below).to_bytes(width, "little"))
    return b"".join(out).translate(b"\0" + b"\xff" * 255)


def _where(mask: bytes, yes: bytes, no: bytes) -> bytes:
    """``yes`` where ``mask`` is 255 and ``no`` where it is 0."""
    bits, all_ = int.from_bytes(mask, "little"), (1 << 8 * len(mask)) - 1
    return (int.from_bytes(yes, "little") & bits
            | int.from_bytes(no, "little") & (all_ ^ bits)
            ).to_bytes(len(mask), "little")


def _shrunk(width, height, alpha, near, off) -> list:
    """The picture halved again and again: for some texels of each size, four
    places in and beside them, each with the mean alpha, how much of it touches
    a drawn texel, and the alpha of the texels that touch a drawn and an
    undrawn one."""
    planes = [[a / 255.0 for a in plane] for plane in (
        alpha, near, _where(near, alpha, bytes(len(alpha))),
        _where(off, alpha, bytes(len(alpha))))]
    out = []
    for _ in range(HALVINGS):
        if width < 2 or height < 2 or width % 2 or height % 2:
            break
        planes = [[(p[i] + p[i + 1] + p[i + width] + p[i + width + 1]) / 4.0
                   for y in range(0, height, 2)
                   for i in range(y * width, (y + 1) * width, 2)]
                  for p in planes]
        width, height = width // 2, height // 2
        out.append([[places for places in zip(*(
            _places(p, at, width, height) for p in planes))]
            for at in _some(width * height)])
    return out


def _some(count: int) -> range:
    """Places spread over a picture, by an odd step, which meets each column."""
    return range(0, count, count // LOOKED_AT | 1)


def _places(plane, at: int, width: int, height: int) -> tuple:
    """A texel, and half a step to the right of it, below it, and both."""
    x, y = at % width, at // width
    right = y * width + (x + 1) % width
    down = (y + 1) % height * width
    a, b, c, d = plane[at], plane[right], plane[down + x], \
        plane[down + (x + 1) % width]
    return a, (a + b) / 2.0, (a + c) / 2.0, (a + b + c + d) / 4.0


def _apart(level: list, value, cutoff: float) -> float:
    """How far a test at ``cutoff`` is from the view, over one shrunk picture:
    the view draws half a texel and more as solid, and less by its share."""
    total = 0.0
    for places in level:
        view = test = 0.0
        for place in places:
            view += 1.0 if place[0] >= 0.5 else place[0]
            test += value(*place) >= cutoff
        total += abs(view - test)
    return total / (4.0 * max(1, len(level)))


def _missed(width, height, alpha, cutoff, far) -> float:
    """How much of the picture at full size a test at ``far`` draws and one at
    ``cutoff`` does not, or the other way around: the share of the way from a
    texel to the next at which the filter is between the two."""
    low, high = sorted((cutoff * 255.0, far * 255.0))
    total, places = 0.0, _some(width * height)
    for at in places:
        x, y = at % width, at // width
        here = alpha[at]
        for there in (alpha[y * width + (x + 1) % width],
                      alpha[(y + 1) % height * width + x]):
            if here != there:
                least, most = min(here, there), max(here, there)
                total += (max(0.0, min(most, high) - max(least, low))
                          / (most - least))
    return total / (2.0 * max(1, len(places)))
