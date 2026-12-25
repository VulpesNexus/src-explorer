"""EXPLORE surface. The ground grid, the origin triad and the recovered extents
— as geometry.

These are produced as **world-space line segments**, not as painting. The
first attempt drew them with ``QPainter`` in both renderers, which is the
obvious design and does not survive contact with ``QOpenGLWidget``: a painter
over a GL surface is not captured by ``QWidget.grab()``, so every overlay
vanished from the evidence screenshots while still appearing (sometimes) on
screen. A viewport whose picture and whose screenshot differ is worse than one
with no overlay at all.

Producing segments instead has a better property than merely working: the two
renderers draw *provably the same lines*, because they are handed the same
list. A grid computed twice is a grid that can be in two places.

The axis triad is at the model's **origin**, not in a screen corner. That is
the more useful of the two here: every placement offset the SDK reports —
"this door is placed 1.211 m from its own origin" — is measured from that
point, so a person can see what the number is talking about.
"""
from __future__ import annotations

import math
from typing import Any

from PySide6.QtCore import QPointF, Qt
from PySide6.QtGui import QColor, QPainter, QPen, QPolygonF

from . import palette
from .camera import Camera, project

#: Segment kinds, so a renderer can style without re-deriving meaning.
GRID = "grid"
GRID_AXIS = "grid_axis"
AXIS_X = "axis_x"
AXIS_Y = "axis_y"
AXIS_Z = "axis_z"
VOLUME = "volume"
MARKER_NORMAL = "marker_normal"

#: Half-width of a marker glyph, in **screen pixels**.
#:
#: Screen space on purpose, and it is the whole reason a marker is painted
#: rather than emitted as segments like everything else here. A tag point has
#: no extent — `core.preview.MarkersTrack` says so by having nowhere to put
#: one — so any world-space size a viewer chose would be a size the file does
#: not state, drawn at a scale a person would read as measured. A fixed
#: pixel glyph says *here, and no claim about how big* at every zoom.
MARKER_PIXELS = palette.MARK_FEW_SIZE[0] / 2.0

#: How long a marker's direction is drawn, as a fraction of the scene radius.
#: The direction **is** stated by the file (`mNormalAndConeAngle`) and its
#: magnitude is not a length — 515 of 12,152 vehicle tags are not unit and
#: `codecs.bgvmodel` carries them unnormalized on purpose — so the line shows
#: the direction at a legible length and never the magnitude.
MARKER_NORMAL_SPAN = 0.06


def grid_step(radius: float) -> float:
    """A spacing that stays legible across five orders of magnitude — a wheel
    nut and a race track are both subjects here — and at most a dozen lines a
    side for anything larger. With 2,000 units as the widest, one damaged
    vertex at 10^33 asked for 10^30 lines, and the program took all the memory
    there was (2026-12-24)."""
    for step in (0.1, 0.25, 0.5, 1.0, 2.0, 5.0, 10.0, 25.0, 50.0, 100.0,
                 250.0, 500.0, 1000.0):
        if radius / step <= 12.0:
            return step
    return max(2000.0, radius / 12.0)


def grid_segments(data: Any) -> list[tuple]:
    """The model's own ``y = 0`` plane, spaced in whole metres.

    **Not a measured ground** (register row RC-V8). It is drawn at zero in
    the coordinates the file states, and where a model's wheels touch is the
    decoder's business rather than this module's: on retail ``CAR1.BGV`` the
    lowest drawn vertex is y = -0.349 while both axle centres are y = 0.000,
    so this plane cuts that car at about hub height. For a track it may be
    nowhere near the road -- ``core/preview.py`` records a track that "sits
    1,500 units away" from the origin. How far it sits from a road is NOT
    MEASURED here. Why y is the plane's normal at all is the camera's
    convention and its evidence is in ``camera.py``'s module docstring.

    A model floating in void has no scale. With a 1 m grid under it a car is
    visibly four metres long and a track visibly a kilometre across, and
    neither needed a measurement tool to say so. The two lines through the
    origin are drawn stronger, because *where zero is* is the one fact on this
    plane that carries information.

    A whole track is another matter: the eye stands in it, and a plane at zero
    can hang over the road (Burnout 1 ``EU4``, whose streets lie below zero).
    Under a track the grid lies at its lowest point instead.
    """
    if data is None or not math.isfinite(data.radius):
        return []
    radius = max(4.0, data.radius * 2.0)
    step = grid_step(radius)
    lines = int(radius / step + 2)
    extent = step * lines
    cx, _cy, cz = data.center
    cx = round(cx / step) * step
    cz = round(cz / step) * step
    y = min(0.0, data.lo[1]) if getattr(data, "closest", 0.0) else 0.0
    out: list[tuple] = []
    for line in range(-lines, lines + 1):
        k = step * line
        out.append(((cx + k, y, cz - extent), (cx + k, y, cz + extent),
                    GRID_AXIS if abs(cx + k) < 1e-6 else GRID))
        out.append(((cx - extent, y, cz + k), (cx + extent, y, cz + k),
                    GRID_AXIS if abs(cz + k) < 1e-6 else GRID))
    return out


def axis_segments(data: Any) -> list[tuple]:
    """A triad at the model's origin, one segment per axis in file order.

    ``AXIS_X``, ``AXIS_Y`` and ``AXIS_Z`` run along the first, second and
    third components exactly as the file states them -- the SDK flips nothing
    (``model/mesh.py``) -- so these are the model's own axes and this
    function asserts nothing about which of them is up. Which one is drawn
    upward is the camera's convention, with its evidence in ``camera.py``'s
    module docstring (register row RC-V8).
    """
    if data is None:
        return []
    # Ten units at most: at a third of a track the upright one crossed the sky
    # of every street.
    length = min(10.0, max(0.35, data.radius * 0.30))
    return [((0.0, 0.0, 0.0), (length, 0.0, 0.0), AXIS_X),
            ((0.0, 0.0, 0.0), (0.0, length, 0.0), AXIS_Y),
            ((0.0, 0.0, 0.0), (0.0, 0.0, length), AXIS_Z)]


def volume_segments(data: Any) -> list[tuple]:
    """Recovered extents, edge by edge, in the topology the decoder stated.

    Never mixed into the geometry, for the reason ``core.preview`` gives at
    length: a bounding box added as a mesh would be counted as geometry by the
    exporter, the fidelity audit and every vertex-count oracle, and on screen a
    person could mistake a box for a model. A separate colour and a dashed
    style is what keeps two different claims apart.

    An eight-corner list is an AABB to one format and a quad prism to another,
    so the edges come from ``VolumeTrack`` rather than being assumed here.
    """
    if data is None or not data.volumes:
        return []
    out: list[tuple] = []
    for vol in data.volumes:
        corners = vol.corners
        for (i, j) in vol.edges:
            if i < len(corners) and j < len(corners):
                out.append((corners[i], corners[j], VOLUME))
    return out


def marker_normal_segments(data: Any) -> list[tuple]:
    """A short line along each marker's stated direction, where it states one.

    Only where it states one: `core.preview.Marker` keeps a zero normal as
    *this point states no direction*, and drawing a default axis for it would
    invent a fact the file withheld. On retail ``CAR1.BGV`` all 24 tags carry
    a direction; a marker that did not would get its glyph and no line.
    """
    if data is None or not getattr(data, "markers", None):
        return []
    span = max(0.05, data.radius * MARKER_NORMAL_SPAN)
    out: list[tuple] = []
    for m in data.markers.rows:
        if not m.oriented:
            continue
        n = m.normal
        length = (n[0] * n[0] + n[1] * n[1] + n[2] * n[2]) ** 0.5
        if length <= 1e-9:
            continue
        p = m.position
        out.append((p, tuple(p[i] + n[i] / length * span for i in range(3)),
                    MARKER_NORMAL))
    return out


def colors(tokens: Any) -> dict[str, tuple[str, float, bool]]:
    """``{kind: (css color, width, dashed)}`` — one styling table, both paths."""
    return {
        GRID:          (tokens.divider, 1.0, False),
        GRID_AXIS:     (tokens.text.disabled, 1.4, False),
        AXIS_X:        (tokens.chip("failed").fg, 2.0, False),
        AXIS_Y:        (tokens.chip("ready").fg, 2.0, False),
        AXIS_Z:        (tokens.accent.base, 2.0, False),
        VOLUME:        (tokens.chip("warning").fg, 1.1, True),
        # The strongest neutral ink rather than a readiness hue: an anchor is
        # neither good nor bad, and the four severity colors here are already
        # spent on three axes and the extents.
        MARKER_NORMAL: (tokens.text.primary, 1.2, False),
    }


def paint_markers(p: QPainter, tokens: Any, data: Any, camera: Camera,
                  width: int, height: int) -> int:
    """Draw the markers and their directions, and answer **how many**.

    The count is returned rather than assumed because it is the only honest
    answer to *"is the marker layer showing this file's markers?"* — the
    question the first proof of concept got wrong for triangles, printing
    4,641 over a picture holding 3,768. A point behind the eye does not
    project and is not drawn, and this says so by counting.

    A diamond rather than a dot: at four pixels a filled dot is
    indistinguishable from a stray vertex of the wireframe, and the file's own
    word for these is *anchor*.

    **Each stroke is drawn twice, wide in the panel colour and then narrow in
    the ink**, and that is a correction taken from a picture. The first pass
    drew the ink alone, which is `tokens.text.primary` — and a marker sits on
    the surface it anchors to, so on retail ``CAR1.BGV``, whose paint is
    almost black, sixteen of the twenty-four glyphs were the value of the
    metal under them. An overlay that vanishes over dark geometry is an
    overlay that works on the ground plane and nowhere useful. The halo costs
    one extra pass and reads on both.

    The direction lines come from :func:`marker_normal_segments`, the same
    list the GPU path is handed, so the two renderers draw the same lines by
    construction rather than by agreement.
    """
    if data is None or not getattr(data, "markers", None):
        return 0
    go = project(camera, width, height)
    core = QColor.fromRgbF(*palette.EFFECT_POINTS)
    halo = QColor.fromRgbF(*palette.MARK_EDGE)
    p.setBrush(Qt.BrushStyle.NoBrush)

    lines = []
    for a, b, _kind in marker_normal_segments(data):
        pa, pb = go(a), go(b)
        if pa is not None and pb is not None:
            lines.append((QPointF(pa[0], pa[1]), QPointF(pb[0], pb[1])))
    r = MARKER_PIXELS
    glyphs = []
    for m in data.markers.rows:
        at = go(m.position)
        if at is None:
            continue
        x, y = at[0], at[1]
        glyphs.append(QPolygonF([QPointF(x, y - r), QPointF(x + r, y),
                                 QPointF(x, y + r), QPointF(x - r, y)]))
    for colour, wide in ((halo, 6.0), (core, 3.0)):
        p.setPen(QPen(colour, wide, Qt.PenStyle.SolidLine))
        for pa, pb in lines:
            p.drawLine(pa, pb)
        for poly in glyphs:
            p.drawPolygon(poly)
    return len(glyphs)


def paint_segments(p: QPainter, tokens: Any, segments: list[tuple],
                   camera: Camera, width: int, height: int) -> None:
    """Draw world-space segments with ``QPainter`` — the software path."""
    if not segments:
        return
    go = project(camera, width, height)
    table = colors(tokens)
    p.setBrush(Qt.BrushStyle.NoBrush)
    current = None
    for a, b, kind in segments:
        if kind != current:
            css, wide, dashed = table.get(kind, (tokens.divider, 1.0, False))
            col = QColor(css)
            if kind == GRID:
                col.setAlphaF(0.55)
            p.setPen(QPen(col, wide,
                          Qt.PenStyle.DashLine if dashed
                          else Qt.PenStyle.SolidLine))
            current = kind
        pa, pb = go(a), go(b)
        if pa is None or pb is None:
            continue
        p.drawLine(QPointF(pa[0], pa[1]), QPointF(pb[0], pb[1]))


def volume_labels(data: Any, limit: int = 10) -> list[tuple]:
    """``[(world point, text)]`` for the largest few extents.

    Labelled because an unlabelled box is a claim with no subject: a person
    looking at 78 wireframes needs to know that the big one is a stream unit
    and the small ones are its meshes.
    """
    if data is None or not data.volumes:
        return []
    biggest = sorted(data.volumes, key=lambda v: -_size(v))[:max(0, limit)]
    out = []
    for vol in biggest:
        if not vol.corners:
            continue
        n = len(vol.corners)
        center = tuple(sum(c[i] for c in vol.corners) / n for i in range(3))
        out.append((center, vol.label or vol.role or "volume"))
    return out


def _size(vol) -> float:
    lo, hi = vol.bounds()
    return max(0.0, (hi[0] - lo[0])) * max(0.0, (hi[1] - lo[1])) \
        * max(0.0, (hi[2] - lo[2]))
