"""EXPLORE surface. A shaded top-and-side projection of a scene, labeled
*preview*.

Why a QPainter projection and not a renderer: ARCHITECTURE 12 slice D says the
scene view is "a QPainter projection, not the retail renderer", and it must
say so on screen — a picture that looks like the game but is not would be a
claim nobody measured. The label is part of the widget, not a caption a
document may forget.

What it draws: the untextured ``Scene`` phase 1 already produced (33 meshes,
4,641 triangles measured on CAR1.BGV). Triangles are painted back to front
with a flat lambert shade from a fixed light, in two orthographic views — top
(x, z) and side (z, y) — because two axis views read a car's proportions
better than one rotated perspective and need no camera controls. The axes are
the model's own: x across, y up, z along (observed on CAR1.BGV, whose top view
draws a recognizable car).

The scene object is duck-typed on purpose: this module must not import
``srcsdk`` (BRIEF 63). It needs ``scene.meshes``, each with ``vertices`` as
(x, y, z) triples and ``triangles`` whose members carry ``a``, ``b``, ``c``.
Anything else is drawn as an empty state.

Slice D swaps in a richer view through :func:`install_renderer`; the shell
asks :func:`scene_widget` for whatever is installed, so no document has to
know which one it got.
"""
from __future__ import annotations

import math
from typing import Any, Callable

from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import QColor, QPainter, QPolygonF
from PySide6.QtWidgets import QSizePolicy, QVBoxLayout, QWidget

from ...theme.tokens import Tokens
from .basic import caption, secondary

#: Where the light comes from, in scene units. Fixed: this is a diagram.
_LIGHT = (0.4, 0.8, 0.45)


class SceneView(QWidget):
    """Top and side orthographic projections of a scene, side by side."""

    def __init__(self, tokens: Tokens, height: int = 220) -> None:
        super().__init__()
        self._tokens = tokens
        self._scene: Any = None
        self._faces: list[tuple[float, QPolygonF, QPolygonF, float]] = []
        self._bounds = ((0.0, 0.0, 0.0), (0.0, 0.0, 0.0))
        self._note = ""
        self.setMinimumHeight(height)
        self.setSizePolicy(QSizePolicy.Policy.Expanding,
                           QSizePolicy.Policy.Fixed)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(tokens.spacing.sm, tokens.spacing.sm,
                               tokens.spacing.sm, tokens.spacing.sm)
        lay.addStretch(1)
        self._label = caption("preview — a flat projection drawn by SRC, not "
                              "the game's renderer")
        lay.addWidget(self._label)
        self._empty = secondary("")
        self._empty.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self._empty.hide()
        lay.insertWidget(0, self._empty)

    # -- content -----------------------------------------------------------
    def set_scene(self, scene: Any, note: str = "") -> None:
        """Take a scene (or ``None``) and rebuild the projected triangles."""
        self._scene = scene
        self._note = note
        self._faces = []
        meshes = list(getattr(scene, "meshes", ()) or ())
        lo = [float("inf")] * 3
        hi = [float("-inf")] * 3
        for mesh in meshes:
            verts = getattr(mesh, "vertices", ()) or ()
            for v in verts:
                for i in range(3):
                    lo[i] = min(lo[i], float(v[i]))
                    hi[i] = max(hi[i], float(v[i]))
        if not meshes or lo[0] == float("inf"):
            self._bounds = ((0.0, 0.0, 0.0), (0.0, 0.0, 0.0))
            self._empty.setText(note or "No geometry to draw.")
            self._empty.show()
            self.update()
            return
        self._empty.hide()
        self._bounds = (tuple(lo), tuple(hi))
        for mesh in meshes:
            verts = getattr(mesh, "vertices", ()) or ()
            for tri in getattr(mesh, "triangles", ()) or ():
                try:
                    a, b, c = verts[tri.a], verts[tri.b], verts[tri.c]
                except (AttributeError, IndexError, TypeError):
                    continue
                shade = _lambert(a, b, c)
                self._faces.append((
                    (a[1] + b[1] + c[1]) / 3.0,            # depth for top view
                    QPolygonF([QPointF(a[0], a[2]), QPointF(b[0], b[2]),
                               QPointF(c[0], c[2])]),
                    QPolygonF([QPointF(a[2], a[1]), QPointF(b[2], b[1]),
                               QPointF(c[2], c[1])]),
                    shade))
        self._faces.sort(key=lambda f: f[0])
        self.update()

    def clear(self) -> None:
        self.set_scene(None)

    # -- painting ----------------------------------------------------------
    def paintEvent(self, event) -> None:                     # noqa: N802
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        t = self._tokens
        area = QRectF(self.rect()).adjusted(0, 0, -1, -1)
        p.fillRect(area, QColor(t.surface.sunken))
        p.setPen(QColor(t.divider))
        p.drawRect(area)
        if not self._faces:
            p.end()
            return
        pad = t.spacing.md
        label_room = self._label.height() + t.spacing.sm
        cells = (QRectF(area.left() + pad, area.top() + pad,
                        area.width() / 2 - pad * 1.5,
                        area.height() - pad * 2 - label_room),
                 QRectF(area.center().x() + pad / 2, area.top() + pad,
                        area.width() / 2 - pad * 1.5,
                        area.height() - pad * 2 - label_room))
        (lo, hi) = self._bounds
        spans = ((hi[0] - lo[0], hi[2] - lo[2]), (hi[2] - lo[2], hi[1] - lo[1]))
        mids = (((lo[0] + hi[0]) / 2, (lo[2] + hi[2]) / 2),
                ((lo[2] + hi[2]) / 2, (lo[1] + hi[1]) / 2))
        # A model is not a chart. The accent means *the tool is acting here,
        # or this asks for your attention* (design system 12), and a car
        # painted in it read as saturated blue in the light theme where it is
        # a neutral gray in dark — the same shape, two different claims
        # (INDEX note 2, `03` light). The shading is what shows the form, so
        # the hue is dropped and the surface ramp lights it in both themes.
        base = QColor(t.text.secondary)
        base.setHsvF(base.hueF(), base.saturationF() * 0.4, base.valueF())
        p.setPen(Qt.PenStyle.NoPen)
        for index, cell in enumerate(cells):
            span_x, span_y = spans[index]
            if span_x <= 0 or span_y <= 0:
                continue
            scale = min(cell.width() / span_x, cell.height() / span_y) * 0.92
            cx, cy = mids[index]
            p.save()
            p.setClipRect(cell)
            p.translate(cell.center())
            p.scale(scale, -scale if index == 1 else scale)
            p.translate(-cx, -cy)
            for _depth, top, side, shade in self._faces:
                # A band that reads on both grounds: the sunken surface is
                # near-white in light and near-black in dark, so a ramp that
                # runs to either end loses half the car in one theme.
                color = QColor(base)
                color.setHsvF(color.hueF(), color.saturationF(),
                              min(1.0, 0.40 + 0.45 * shade))
                p.setBrush(color)
                p.drawPolygon(top if index == 0 else side)
            p.restore()
        p.setPen(QColor(t.text.disabled))
        p.drawText(cells[0].adjusted(2, 2, 0, 0), int(Qt.AlignmentFlag.AlignTop
                                                      | Qt.AlignmentFlag.AlignLeft), "top")
        p.drawText(cells[1].adjusted(2, 2, 0, 0), int(Qt.AlignmentFlag.AlignTop
                                                      | Qt.AlignmentFlag.AlignLeft), "side")
        p.end()


def _lambert(a, b, c) -> float:
    """A flat shade in 0..1 from the triangle's own normal."""
    ux, uy, uz = (b[0] - a[0], b[1] - a[1], b[2] - a[2])
    vx, vy, vz = (c[0] - a[0], c[1] - a[1], c[2] - a[2])
    nx, ny, nz = (uy * vz - uz * vy, uz * vx - ux * vz, ux * vy - uy * vx)
    length = math.sqrt(nx * nx + ny * ny + nz * nz)
    if length == 0:
        return 0.5
    dot = (nx * _LIGHT[0] + ny * _LIGHT[1] + nz * _LIGHT[2]) / length
    return min(1.0, max(0.15, abs(dot)))


#: Slice D installs a richer view here; ``scene_widget`` returns whatever is
#: installed. The signature is ``(tokens, height) -> QWidget`` and the widget
#: must accept ``set_scene(scene, note="")``.
_RENDERER: Callable[[Tokens, int], QWidget] | None = None


def install_renderer(factory: Callable[[Tokens, int], QWidget]) -> None:
    """Replace the projection with a richer view (slice D's hook)."""
    global _RENDERER
    _RENDERER = factory


def scene_widget(tokens: Tokens, height: int = 220) -> QWidget:
    """The scene view this build has: the installed renderer, or the
    projection above."""
    if _RENDERER is not None:
        return _RENDERER(tokens, height)
    return SceneView(tokens, height)
