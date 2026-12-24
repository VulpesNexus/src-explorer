"""EXPLORE surface. A software rasterizer on ``QPainter`` — the path that
always works.

Why it exists when there is a GPU renderer beside it: a viewport that needs a
driver is a viewport that is sometimes not there, and "sometimes not there" is
how a tool loses a person's trust. This one needs nothing but Qt. It is the
last resort. A machine without a driver gets the GPU renderer's own picture
from Qt's software OpenGL (``app.graphics``, 2026-12-24): there a car took 10 ms
where this one took 170, and a track 0.3 s where this one took 6 to 12. What is
left for this one is a copy without ``opengl32sw.dll``, and the tests, which
have no OpenGL at all. It is an inspection approximation:
QPainter uses triangle-mean illumination rather than interpolated vertex RGB,
and textured multiplication cannot represent above-unity illumination. The GPU
path and the shared native arithmetic are the lighting references.

It is not the incumbent's renderer rewritten. The incumbent draws onto a Tk
canvas, where **every face is a retained canvas item costing ~34 us to create**
— measured, in its own comments: a 5,642-triangle car took 191 ms for a still
frame, which is 5 fps, and its 40,000-triangle budget would be 0.7 fps.
``QPainter`` is immediate mode: there is no retained item, so the same car
costs a fraction of that and the budget can be far higher for the same frame
time. The budget is still *measured rather than chosen*, for the reason the
incumbent gives — a chosen constant was wrong by an order of magnitude there,
and would be wrong here too on a machine this project has not seen.

What it draws that the incumbent's preview did not: real per-material colors,
real transparency, line lists, point clouds, recovered extents, a ground grid
and an axis triad.
"""
from __future__ import annotations

import math
import time
from typing import Any

from PySide6.QtCore import QLineF, QPointF, QRectF, Qt
from PySide6.QtGui import (QBrush, QColor, QImage, QPainter, QPainterPath,
                           QPen, QPixmap, QPolygonF, QTransform)
from PySide6.QtWidgets import QSizePolicy, QWidget

from . import overlays, palette
from .camera import Camera, project

#: The frame time a drag should hold. 50 ms is 20 fps, "the point where
#: dragging tracks the mouse" — the incumbent's own threshold, kept so the two
#: feel the same.
INTERACTIVE_TARGET_MS = 50.0

#: A first guess at what one triangle costs, replaced by measurement after the
#: first frame. Starting too low would blow the first drag; too high would make
#: the first frame of every scene needlessly coarse.
DEFAULT_TRI_COST_MS = 0.0025

#: Never sample below this many triangles, however slow the machine: a drag
#: that shows 40 faces of a car is not a drag, it is a fault.
MIN_INTERACTIVE = 1200

# **Sampling drops whole placements, never triangles inside one** (register
# row RC-V10). This module's first version kept every k-th triangle out of a
# counter running inside each batch, which is the rule the incumbent had
# already tried and already rejected, in its own words:
#
#     the first kept every Nth *triangle* out of one running counter, which
#     on a track drew 38,051 of 76,102 and looked like a decode defect rather
#     than a budget. Consecutive triangles in a strip share an edge, so
#     dropping alternate ones punches a hole through every surface in the
#     scene at once -- and holes are exactly what a geometry pipeline is
#     being examined for. Dropping whole objects is honest by comparison:
#     what is drawn is drawn completely, what is missing is missing
#     completely, and the status line names the count.
#     -- srcsdk/tools/viewport.py:68-78
#
#     The rule for any future budget here: a preview may show *less of the
#     scene*, and must never show a *different scene*.
#
# So the rule here is the incumbent's `_sampled_faces` (`tools/viewport.py:1426`):
# an even stride over *placements*, `ceil(faces / budget)` apart, a placement
# either wholly drawn or wholly absent, and never split. Even spacing rather
# than a prefix so what is missing is spread across the scene instead of being
# one corner of it.
#
# **Why the stride is over placements and not over batches within one**
# (measured on this tree, 2026-09-06): a placement is a single material run on
# every population there is. Retail CAR1.BGV, 45 placements / 45 triangle
# batches; CLASSIC.RCX, 34 / 34; APTS.PSW, 1,805 / 1,805. So "one batch per
# placement" is not a floor a sampler can spend -- keeping one whole batch of
# every placement is keeping everything, and a budget written that way could
# never bite on any file this project holds.


class SoftView(QWidget):
    """Painter's-algorithm renderer for a :class:`SceneData`."""

    def __init__(self, tokens: Any, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._tokens = tokens
        self._data = None
        self._camera = Camera()
        self._visible: set[int] = set()
        self._selected: set[int] = set()
        self._mode = "textured"
        self._show_grid = True
        self._show_axes = True
        self._show_volumes = True
        # **Off, and not because this widget prefers it.** The taxonomy's own
        # default for the role these arrive under is HIDDEN, and the role
        # model pushes that in through `set_overlays` the moment a scene lands
        # (register row RC-V17). Starting True here would draw them for the
        # one frame before that call and make the default look like a flicker.
        self._show_markers = False
        self._dimmed: set[int] = set()
        self._interactive = False
        self._tri_cost = DEFAULT_TRI_COST_MS
        self._last_ms = 0.0
        self._last_drawn = 0
        self._last_markers = 0
        self._last_objects = 0
        self._objects_total = 0
        self._colors: dict[str, tuple] = {}
        self._pixmaps: dict[str, QPixmap] = {}
        self._rasters: dict[str, tuple] = {}
        self._tinted: dict[tuple, QPixmap] = {}
        self._cutouts: set[str] = set()
        self.setSizePolicy(QSizePolicy.Policy.Expanding,
                           QSizePolicy.Policy.Expanding)
        self.setMinimumHeight(240)
        self.setAutoFillBackground(False)

    # -- content -----------------------------------------------------------
    def set_scene(self, data) -> None:
        if getattr(data, 'native_depth_order', None) is not None:
            raise ValueError('Explicit native depth sequences require the GPU renderer')
        self._data = data
        self._colors = palette.material_colors(data) if data else {}
        self._pixmaps = {}
        self._rasters = {}
        self._tinted = {}
        self._addressed = {}
        self._uv_extent = {}
        self._visible = palette.default_visible(data) if data else set()
        self._dimmed = set()
        self._selected = set()
        self.update()

    def set_rasters(self, rasters) -> None:
        """Keep decoded rasters as Qt texture brushes for the fallback path.

        The bytes are kept too: a triangle whose three UVs land on one texel
        has no texture transform to build (`_texture_brush` returns ``None``)
        and is drawn in **that texel's** colour, which is what the GPU's
        per-fragment lookup draws.
        """
        self._pixmaps = {}
        self._rasters = {}
        self._tinted = {}
        self._addressed = {}
        self._cutouts = set()
        for name, (width, height, rgba) in rasters.items():
            if width < 1 or height < 1 or len(rgba) != width * height * 4:
                continue
            image = QImage(rgba, width, height, width * 4,
                           QImage.Format.Format_RGBA8888).copy()
            self._pixmaps[name] = QPixmap.fromImage(image)
            self._rasters[name] = (width, height, bytes(rgba))
            if min(rgba[3::4]) < 255:
                self._cutouts.add(name)
        self.update()

    def _pixmap_for(self, material: str, tint, part=None, material_row=None) -> QPixmap | None:
        """The material's pixmap, multiplied by ``tint`` where there is one —
        the same modulate the GPU path's shader applies (`palette.part_tint`).
        Built once per (material, tint) and kept until the rasters change."""
        mode, cutoff = palette.draw_alpha(part, material_row)
        if mode is None and (tint is None or all(c >= 1.0 for c in tint)):
            return self._pixmaps.get(material)
        tint = tint or (1.0, 1.0, 1.0)
        key = (material, tint, mode, cutoff)
        got = self._tinted.get(key)
        if got is None:
            raw = self._rasters.get(material)
            if raw is None:
                return None
            width, height, rgba = raw
            buf = bytearray(rgba)
            for k in range(3):
                table = bytes(min(255, int(round(i * tint[k])))
                              for i in range(256))
                buf[k::4] = bytes(buf[k::4]).translate(table)
            if mode == "OPAQUE":
                buf[3::4] = b"\xff" * (len(buf) // 4)
            elif cutoff is not None:
                cut = max(0, math.ceil(cutoff * 255))
                buf[3::4] = bytes(buf[3::4]).translate(bytes(
                    (255 if mode == "MASK" else i) if i >= cut else 0 for i in range(256)))
            image = QImage(bytes(buf), width, height, width * 4,
                           QImage.Format.Format_RGBA8888).copy()
            got = self._tinted[key] = QPixmap.fromImage(image)
        return got

    def _lit_pixmap(self, material: str, tint, hue, part, material_row):
        """A cut-out's pixmap in the hue of a face's baked light.

        The light of an opaque face is multiplied over the finished triangle.
        Over a leaf or a fence that also tints what shows through the empty
        texels, and every tree stood in a colored box. So the light goes into
        the texture: its hue here, in :data:`HUE_STEPS` steps, and its
        brightness through :meth:`_mask_pixmap`. Taken together the two need
        1,764 pixmaps for one Burnout 2 track; the hue alone needs 444."""
        if len(self._tinted) > MAX_TINTED:
            self._tinted.clear()
            self._addressed.clear()
        own = tint or (1.0, 1.0, 1.0)
        return self._pixmap_for(material, tuple(
            own[i] * hue[i] / HUE_STEPS for i in range(3)), part, material_row)

    def _mask_pixmap(self, material: str, part, material_row):
        """The material's coverage in black, to darken a cut-out with."""
        return self._pixmap_for(material, (0.0, 0.0, 0.0), part, material_row)

    def _extent(self, material: str):
        """``(u_min, u_max, v_min, v_max)`` of every UV this material's
        triangles use, measured once per scene."""
        got = self._uv_extent.get(material)
        if got is None:
            data, uvs = self._data, self._data.uvs
            us, vs = [], []
            for b in data.batches:
                if b.material == material and b.kind == "tri" and b.has_uvs:
                    for k in range(b.start, b.start + b.count):
                        i = data.indices[k]
                        us.append(uvs[i * 2]); vs.append(uvs[i * 2 + 1])
            got = self._uv_extent[material] = ((min(us), max(us), min(vs), max(vs)) if us else (0.0, 1.0, 0.0, 1.0))
        return got

    def _addressed_pixmap(self, material: str, pixmap: QPixmap):
        """``(pixmap, (ox, oy))`` honoring the material's declared wrap.

        A brush can only repeat, so a mirror or clamp axis is laid out as
        the hardware would read it: two flipped periods for ``mirror`` (which
        then repeat exactly), and for ``clamp`` every page the material's UVs
        reach (at most :data:`MAX_CLAMP_PAGES`), edge texels stretched over
        the pages outside 0..1. ``(ox, oy)`` is where texel (0, 0) sits."""
        s_mode, t_mode = palette.texture_wrap(self._data, material)
        if (s_mode, t_mode) == ("repeat", "repeat"):
            return pixmap, (0.0, 0.0)
        key = (material, pixmap.cacheKey())
        got = self._addressed.get(key)
        if got is not None:
            return got
        width, height = pixmap.width(), pixmap.height()
        u0, u1, v0, v1 = self._extent(material)

        def tiles(mode, low, high):
            if mode == "repeat":
                return [0]
            if mode == "mirror":
                return [0, 1]
            first = math.floor(low)
            last = max(first + 1, math.ceil(high))
            return list(range(first, min(last, first + MAX_CLAMP_PAGES)))

        def part(mode, k, size):
            # (source offset, source length, flipped) for one page on one axis
            if mode == "mirror":
                return 0, size, bool(k % 2)
            if mode == "clamp" and k < 0:
                return 0, 1, False
            if mode == "clamp" and k > 0:
                return size - 1, 1, False
            return 0, size, False

        xs, ys = tiles(s_mode, u0, u1), tiles(t_mode, v0, v1)
        image = pixmap.toImage().convertToFormat(QImage.Format.Format_RGBA8888)
        def flipped(fx, fy):
            orientation = Qt.Orientation(0)
            if fx:
                orientation |= Qt.Orientation.Horizontal
            if fy:
                orientation |= Qt.Orientation.Vertical
            return image.flipped(orientation) if (fx or fy) else image

        flips = {(fx, fy): flipped(fx, fy) for fx in (False, True) for fy in (False, True)}
        out = QImage(len(xs) * width, len(ys) * height, QImage.Format.Format_RGBA8888)
        out.fill(0)
        painter = QPainter(out)
        for i, kx in enumerate(xs):
            sx, sw, fx = part(s_mode, kx, width)
            for j, ky in enumerate(ys):
                sy, sh, fy = part(t_mode, ky, height)
                painter.drawImage(QRectF(i * width, j * height, width, height), flips[(fx, fy)],
                                  QRectF(sx, sy, sw, sh))
        painter.end()
        got = self._addressed[key] = (QPixmap.fromImage(out), (xs[0] * width, ys[0] * height))
        return got

    def _laid_out(self, batch, part) -> dict:
        """The coordinates of a batch whose picture the eye lays out, held as
        ``data.uvs`` holds the others (``srcsdk.model.b2reflection``)."""
        from ..adapter.nativegraphics import picture_coordinate  # noqa: PLC0415
        data, eye, right = self._data, self._camera.eye, self._camera.basis()[0]
        at, normals, out = data.positions, data.normals, {}
        for i in set(data.indices[batch.start:batch.start + batch.count]):
            out[i * 2], out[i * 2 + 1] = picture_coordinate(
                at[i * 3:i * 3 + 3], normals[i * 3:i * 3 + 3], eye, right,
                console=part.draw_state.reflects)
        return out

    def _texel(self, material: str, u: float, v: float):
        """``(r, g, b, a)`` in 0..1 of the texel at ``(u, v)``, addressed as the
        material's wrap declares (repeat by default) — the lookup
        `_texture_brush`'s transform makes for every other face."""
        raw = self._rasters.get(material)
        if raw is None:
            return None
        width, height, rgba = raw
        s_mode, t_mode = palette.texture_wrap(self._data, material)
        x = palette.address_texel(int(math.floor(u * width)), width, s_mode)
        y = palette.address_texel(int(math.floor(v * height)), height, t_mode)
        o = (y * width + x) * 4
        return (rgba[o] / 255.0, rgba[o + 1] / 255.0, rgba[o + 2] / 255.0,
                rgba[o + 3] / 255.0)

    def set_camera(self, camera: Camera) -> None:
        self._camera = camera
        self.update()

    def set_visible(self, parts: set[int]) -> None:
        self._visible = set(parts)
        self.update()

    def set_dimmed(self, parts: set[int]) -> None:
        """Which placements draw dimmed. Decided by the role model, never
        here: one vocabulary (register row RC-V7)."""
        self._dimmed = set(parts)
        self.update()

    def set_selection(self, parts: set[int]) -> None:
        self._selected = set(parts)
        self.update()

    def set_mode(self, mode: str) -> None:
        self._mode = mode
        self.update()

    def set_light_lift(self, on: bool) -> None:
        """Brighten baked light for viewing (``palette.lifted``)."""
        self._lift_light = bool(on)
        self.update()

    def set_overlays(self, grid: bool | None = None, axes: bool | None = None,
                     volumes: bool | None = None,
                     markers: bool | None = None) -> None:
        """The four drawn decorations. **Dimming is not one of them** --
        it is a property of the role model and arrives through
        :meth:`set_dimmed` (register row RC-V7).

        ``markers`` is not a preference either: it is the taxonomy's
        `effects` row, switched by the same bar every other role is switched
        by, and `Viewport` pushes it from `LayerModel.markers_visible`
        (register row RC-V17). It is a separate parameter from ``volumes``
        because a point and an extent are separate preview kinds, and a person
        switching one must not move the other."""
        if grid is not None:
            self._show_grid = grid
        if axes is not None:
            self._show_axes = axes
        if volumes is not None:
            self._show_volumes = volumes
        if markers is not None:
            self._show_markers = markers
        self.update()

    def set_interactive(self, on: bool) -> None:
        """While a gesture is in flight the budget drops. Nothing about the
        scene changes — this is purely how much of it reaches the screen per
        frame, and it is restored the moment the mouse stops."""
        if self._interactive != on:
            self._interactive = on
            self.update()

    # -- measurements a status line can print ------------------------------
    @property
    def last_frame_ms(self) -> float:
        return self._last_ms

    @property
    def last_drawn(self) -> int:
        return self._last_drawn

    @property
    def last_markers(self) -> int:
        """How many marker glyphs the last frame actually put on screen.

        Counted, never assumed. The defect this suite exists for is a picture
        disagreeing with its own caption -- 4,641 triangles asserted over
        3,768 drawn -- and a marker layer that reported the file's tag count
        while drawing a subset of it would be the same defect one channel
        over. A point behind the eye does not project and is not counted."""
        return self._last_markers

    @property
    def last_objects(self) -> int:
        """How many placements the last frame drew. Equal to
        :attr:`objects_total` at rest; lower during a gesture, and the number
        a status line names when it says what a drag is showing."""
        return self._last_objects

    @property
    def objects_total(self) -> int:
        """How many placements the last frame *could* have drawn — the visible
        set, which the filter owns and the budget never touches."""
        return self._objects_total

    def budget(self) -> int:
        """How many triangles this frame may draw.

        Derived from the measured cost of the last frames, never chosen. A
        still frame has no budget at all: building is not where a budget
        belongs, and a scene that was never fully drawn cannot be inspected.
        """
        if not self._interactive:
            return 1 << 30
        return max(MIN_INTERACTIVE,
                   int(INTERACTIVE_TARGET_MS / max(1e-5, self._tri_cost)))

    def sampled_batches(self, budget: int | None = None):
        """``(batches to draw, placements drawn, placements visible)``.

        The whole of this frame's sampling decision, in one place a test can
        call without painting anything.

        **A placement is either wholly drawn or wholly absent.** Nothing here
        looks inside a batch, so no surface is ever holed and the picture
        during a drag is a subset of the scene rather than a damaged copy of
        it — the rule ``srcsdk/tools/viewport.py:78`` states and
        ``:1426 _sampled_faces`` implements, and the reason is in the comment
        beside :data:`MIN_INTERACTIVE`.

        **What it does not do is keep every placement.** The set of drawn
        placements shrinks during a gesture, and that is the whole mechanism:
        measured on this tree a placement carries exactly one triangle batch
        on every retail file (45/45, 34/34, 1,805/1,805), so a rule that kept
        one batch of each would keep all of them and the budget would be
        decorative. What is *not* touched is the scene: ``SceneData`` is
        frozen, the visible set the filter computed is untouched, and letting
        go of the mouse draws everything again.

        The scene data itself is never consulted for the budget — only
        :meth:`budget`, which is ``1 << 30`` unless a gesture is in flight.
        """
        data = self._data
        if data is None:
            return [], 0, 0
        flat = (set((getattr(data, "sky_parts", None) or ())
                    if self._camera.ortho else ())
                | palette.unseen_backdrops(data, self._visible, self._camera.eye))
        tri = [b for b in data.batches
               if b.kind == "tri" and b.part in self._visible
               and b.part not in flat]
        order: list[int] = []
        seen: set[int] = set()
        for b in tri:
            if b.part not in seen:
                seen.add(b.part)
                order.append(b.part)
        total = len(order)
        if budget is None:
            budget = self.budget()
        faces = sum(b.count // 3 for b in tri)
        if not tri or faces <= budget:
            return tri, total, total
        # Ceil division, as the incumbent computes it: the stride is how many
        # placements one drawn placement now stands for.
        stride = max(1, -(-faces // budget))
        chosen = set(order[::stride])
        return ([b for b in tri if b.part in chosen], len(chosen), total)

    # -- picking -----------------------------------------------------------
    def pick(self, x: float, y: float) -> int | None:
        """Which placement is under the cursor, or ``None``.

        A depth-tested search over the same projected triangles the frame drew,
        so what a click selects is what the eye sees — including through a
        transparent windscreen, where the nearest *opaque* surface wins.
        """
        data = self._data
        if data is None or not data.parts:
            return None
        pts = self._project_all()
        if pts is None:
            return None
        best = None
        best_depth = None
        parts = {p.index:p for p in data.parts}
        idx = data.indices
        ranks = getattr(data, "submission_order", None)
        if ranks is not None and len(ranks) != len(data.batches):
            ranks = None

        def drawn_order(item):
            # The paint order of equal-depth faces (see _draw_scene): phase,
            # then authored rank, then batch order. ``>=`` below lets the
            # face painted last win a tie, as it does on screen.
            position, batch = item
            part = parts.get(batch.part)
            phase = getattr(getattr(part, "draw_state", None), "render_pass", None) or 0
            rank = ranks[position] if ranks is not None else None
            return (phase, (0, rank) if rank is not None else (1, 0), position)

        unseen = palette.unseen_backdrops(data, self._visible, self._camera.eye)
        for _position, b in sorted(enumerate(data.batches), key=drawn_order):
            if (b.kind != "tri" or b.part not in self._visible or b.part in unseen
                    or b.part in (getattr(data, "sky_parts", None) or ())):
                continue
            for k in range(b.start, b.start + b.count, 3):
                a, bb, c = pts[idx[k]], pts[idx[k + 1]], pts[idx[k + 2]]
                if a is None or bb is None or c is None:
                    continue
                if _culled(parts.get(b.part), a, bb, c):
                    continue
                if not _inside(x, y, a, bb, c):
                    continue
                depth = _pushed((a[2] + bb[2] + c[2]) / 3.0, parts.get(b.part), data,
                                (idx[k], idx[k + 1], idx[k + 2]), self._camera.eye)
                if best_depth is None or depth >= best_depth:
                    best_depth, best = depth, b.part
        return best

    # -- painting ----------------------------------------------------------
    def _project_all(self):
        data = self._data
        if data is None or not data.positions:
            return None
        go = project(self._camera, max(1, self.width()), max(1, self.height()))
        pos = data.positions
        out = [go((pos[i], pos[i + 1], pos[i + 2]))
               for i in range(0, len(pos), 3)]
        # The sky stands around the eye, beyond everything the painter's
        # order puts in front of it (palette.sky_batches).
        eye, scale = self._camera.eye, palette.sky_scale(self._camera)
        for b in palette.sky_batches(data, self._visible, self._camera):
            for v in set(data.indices[b.start:b.start + b.count]):
                out[v] = go(tuple(eye[k] + scale * pos[v * 3 + k] for k in range(3)))
        return out

    def paintEvent(self, event) -> None:                     # noqa: N802
        t0 = time.perf_counter()
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing, not self._interactive)
        t = self._tokens
        rect = QRectF(self.rect())
        p.fillRect(rect, QColor(t.surface.sunken))

        data = self._data
        if data is None or data.empty:
            p.end()
            return

        pts = self._project_all()
        drawn = 0
        w, h = max(1, self.width()), max(1, self.height())
        if self._show_grid:
            overlays.paint_segments(p, t, overlays.grid_segments(data),
                                    self._camera, w, h)
        if pts is not None:
            drawn = self._draw_scene(p, pts)
        after = []
        if self._show_volumes:
            after += overlays.volume_segments(data)
        if self._show_axes:
            after += overlays.axis_segments(data)
        overlays.paint_segments(p, t, after, self._camera, w, h)
        if self._show_volumes:
            self._label_volumes(p)
        # Last, and painted rather than emitted as segments: a marker glyph is
        # a fixed number of *screen* pixels, because a tag point has no extent
        # and any world-space size would be a size the file does not state.
        # `paint_markers` draws its direction lines from the same list the GPU
        # path is handed, so the two renderers cannot disagree about them.
        self._last_markers = (
            overlays.paint_markers(p, t, data, self._camera, w, h)
            if self._show_markers else 0)
        p.end()

        elapsed = (time.perf_counter() - t0) * 1000.0
        self._last_ms = elapsed
        self._last_drawn = drawn
        if drawn > 200:
            # Exponential average, like the incumbent: one slow frame during a
            # theme change must not make every later drag coarse.
            measured = elapsed / drawn
            self._tri_cost = self._tri_cost * 0.7 + measured * 0.3

    def _label_volumes(self, p: QPainter) -> None:
        """Name the largest extents. An unlabelled box is a claim with no
        subject: a person looking at 78 wireframes needs to know which one is
        the stream unit."""
        go = project(self._camera, max(1, self.width()),
                     max(1, self.height()))
        p.setPen(QColor(self._tokens.chip("warning").fg))
        for point, text in overlays.volume_labels(self._data):
            at = go(point)
            if at is not None:
                p.drawText(QPointF(at[0], at[1]), text)

    # -- scene -------------------------------------------------------------
    def _draw_scene(self, p: QPainter, pts) -> int:
        data = self._data
        t = self._tokens
        ground = QColor(t.surface.sunken)
        ground_rgb = (ground.redF(), ground.greenF(), ground.blueF())
        idx = data.indices

        # (depth, polygon, rgba, selected, texture brush, shade, dimmed)
        faces = []
        batches, drawn_objects, total_objects = self.sampled_batches()
        self._last_objects = drawn_objects
        self._objects_total = total_objects

        parts = {q.index: q for q in data.parts}
        uvs = data.uvs
        materials = {m.name: m for m in data.materials}
        # The authored submission rank breaks depth ties the way the GPU
        # path orders coplanar layers (palette.draw_lists); unranked faces
        # keep batch order after the ranked ones.
        ranks = getattr(data, "submission_order", None)
        if ranks is not None and len(ranks) != len(data.batches):
            ranks = None
        position = {bb: i for i, bb in enumerate(data.batches)} if ranks is not None else {}
        eye = self._camera.eye
        normals = data.normals
        shine_faces = 0
        for b in batches:
            part = parts.get(b.part)
            rank = ranks[position[b]] if ranks is not None else None
            order = (0, rank) if rank is not None else (1, 0)
            shine = palette.reflection_pass(part, self._mode, ground_rgb)
            dimmed = (part is not None and
                      palette.is_dimmed(b.part, self._dimmed))
            # `palette.surface_rgb` is the GPU path's colour rule too: the
            # file's colour for a surface it says is untextured (Burnout 2
            # glass), else the material's, times the file's tint.
            rgb = palette.surface_rgb(
                part, False, self._colors.get(b.material, (0.72, 0.72, 0.74)),
                b.material)
            if dimmed:
                rgb = palette.blend(rgb, ground_rgb, palette.DIM_BLEND)
            alpha = palette.part_opacity(part) if part else 1.0
            selected = b.part in self._selected
            tint = palette.part_tint(part)
            glows = palette.equation(part) == "add"
            by_eye = palette.reflects(part) > 0.0 and len(normals) == len(data.positions)
            pixmap = (self._pixmap_for(b.material, tint, part, materials.get(b.material))
                      if (self._mode in ("textured", "shaded") and
                          (b.has_uvs and uvs or by_eye) and
                          b.material in self._pixmaps and
                          palette.samples_texture(part)) else None)
            if pixmap is not None:
                uvs = self._laid_out(b, part) if by_eye else data.uvs
            # The pixmaps of this batch by their step of baked light, where
            # the light has to stay off the empty texels (_lit_pixmap).
            mask = None
            lit = ({} if pixmap is not None and b.material in self._cutouts
                   and getattr(part, "prelit", False) and not glows
                   and palette.draw_alpha(part, materials.get(b.material))[0] != "OPAQUE" else None)
            # Every triangle of a batch that is drawn at all. The sampler
            # above decided which batches those are; there is no second
            # decision here, which is the property that keeps a drag showing
            # the same scene.
            for k in range(b.start, b.start + b.count, 3):
                vertex = (idx[k], idx[k + 1], idx[k + 2])
                a, bb, c = (pts[vertex[0]], pts[vertex[1]],
                            pts[vertex[2]])
                if a is None or bb is None or c is None:
                    continue
                if (_culled(part, a, bb, c) and b.part not in
                        (getattr(data, "sky_parts", None) or ())):
                    continue
                prelit = (getattr(part, "prelit", False)
                          and getattr(part, "role", "") != "collision"
                          and self._mode in ("textured", "shaded"))
                illumination = (1.0, 1.0, 1.0)
                if prelit:
                    # Written out: a frame does this for every face.
                    light = data.colors
                    r0, r1, r2 = vertex[0] * 3, vertex[1] * 3, vertex[2] * 3
                    illumination = palette.lifted(
                        ((light[r0] + light[r1] + light[r2]) / 3.0,
                         (light[r0 + 1] + light[r1 + 1] + light[r2 + 1]) / 3.0,
                         (light[r0 + 2] + light[r1 + 2] + light[r2 + 2]) / 3.0),
                        b.part not in (getattr(data, "sky_parts", None) or ())
                        and getattr(self, "_lift_light", False))
                shade = 1.0 if prelit else _shade(a, bb, c)
                over = illumination          # what the painter multiplies on top
                brush = shadow = None
                dark = 0.0
                face_rgb, face_alpha = rgb, alpha
                if pixmap is not None:
                    page = (pixmap.width(), pixmap.height())
                    drawn_with = pixmap
                    if lit is not None and prelit:
                        red, green, blue = illumination
                        bright = max(red, green, blue)
                        scale = HUE_STEPS / bright if bright > 0.0 else 0.0
                        hue = (int(red * scale + 0.5), int(green * scale + 0.5), int(blue * scale + 0.5))
                        drawn_with = lit.get(hue)
                        if drawn_with is None:
                            drawn_with = lit[hue] = self._lit_pixmap(
                                b.material, tint, hue, part, materials.get(b.material))
                        over = (1.0, 1.0, 1.0)
                        if bright < 0.99:
                            if mask is None:
                                mask = self._addressed_pixmap(b.material, self._mask_pixmap(
                                    b.material, part, materials.get(b.material)))[0]
                            dark = 1.0 - max(0.0, bright)
                    laid, origin = self._addressed_pixmap(b.material, drawn_with)
                    brush = _texture_brush(laid, uvs, vertex, (a, bb, c), page=page, origin=origin)
                    if brush is not None and dark:
                        cover = QBrush(mask)
                        cover.setTransform(brush.transform())
                        shadow = (cover, dark)
                    if brush is None:
                        # **A swatch face: all three UVs on one texel.** The
                        # GPU samples that texel; this path used to draw the
                        # material's *mean* colour instead — the mean of the
                        # base raster, so a Burnout 3 body panel mapped onto
                        # its paint swatch kept the base paint while every
                        # other panel took the colour being previewed
                        # (2026-10-24, reported as *"colors vary depending on
                        # which part they appear on"*).
                        texel = self._texel(
                            b.material,
                            sum(uvs[i * 2] for i in vertex) / 3.0,
                            sum(uvs[i * 2 + 1] for i in vertex) / 3.0)
                        if texel is not None:
                            t = tint or (1.0, 1.0, 1.0)
                            face_rgb = tuple(texel[i] * t[i] for i in range(3))
                            if dimmed:
                                face_rgb = palette.blend(face_rgb, ground_rgb,
                                                         palette.DIM_BLEND)
                            mode, cutoff = palette.draw_alpha(part, materials.get(b.material))
                            coverage = texel[3]
                            if cutoff is not None and coverage < cutoff:
                                coverage = 0.0
                            elif mode in ("OPAQUE", "MASK"):
                                coverage = 1.0
                            face_alpha = alpha * coverage
                col = QColor.fromRgbF(
                    min(1.0, face_rgb[0] * shade * illumination[0]),
                    min(1.0, face_rgb[1] * shade * illumination[1]),
                    min(1.0, face_rgb[2] * shade * illumination[2]), face_alpha)
                depth = _pushed((a[2] + bb[2] + c[2]) / 3.0, part, data, vertex, eye)
                phase = getattr(getattr(part,"draw_state",None),"render_pass",None) or 0
                poly = QPolygonF([QPointF(a[0], a[1]), QPointF(bb[0], bb[1]),
                                  QPointF(c[0], c[1])])
                faces.append((depth, poly, col, selected, brush, shade, dimmed,
                              over, phase, order, shadow, glows))
                if shine is not None:
                    # The vehicle reflection overlay (glview's second pass),
                    # at the mean of its three vertices' decoded coverage.
                    facing, grazing, shine_rgb = shine
                    cover = sum(palette.reflection_alpha(
                        (facing, grazing),
                        normals[i * 3:i * 3 + 3] if len(normals) >= i * 3 + 3 else (0.0, 0.0, 0.0),
                        palette.reflection_eye(part, eye))
                        for i in vertex) / 3.0
                    if dimmed:
                        shine_rgb = palette.blend(shine_rgb, ground_rgb, palette.DIM_BLEND)
                    faces.append((depth, poly, QColor.fromRgbF(*shine_rgb, cover),
                                  selected, None, 1.0, dimmed, (1.0, 1.0, 1.0),
                                  phase, order, None, False))
                    shine_faces += 1

        # Back to front. Depth here is the *view-space z* the projection kept,
        # which is negative in front of the eye, so larger is nearer and the
        # sort runs ascending. The first proof of concept sorted both of its
        # panels on the model's own y, which is the depth axis of neither.
        faces.sort(key=lambda f: (f[8], f[0], f[9]))
        p.setPen(Qt.PenStyle.NoPen)
        wire = self._mode == "wireframe"
        if wire:
            p.setBrush(Qt.BrushStyle.NoBrush)
        for (_d, poly, col, selected, brush, shade, dimmed, illumination, _phase, _order,
             shadow, glows) in faces:
            if self._mode == "points":
                p.setPen(QPen(QColor(self._tokens.accent.base) if selected else col, 3.0))
                for point in poly:
                    p.drawPoint(point)
                continue
            if wire:
                p.setPen(QPen(QColor(self._tokens.accent.base if selected else
                                    self._tokens.text.secondary), 1.0))
            elif glows:
                # A light glow adds to what is behind it. Its own light can
                # only dim it here: one opacity stands for the three channels.
                p.setCompositionMode(QPainter.CompositionMode.CompositionMode_Plus)
                p.setOpacity(col.alphaF() * min(1.0, max(illumination)) if brush is not None
                             else col.alphaF())
                p.setBrush(brush if brush is not None else col)
                p.setPen(Qt.PenStyle.NoPen)
                p.drawPolygon(poly)
                p.setOpacity(1.0)
                p.setCompositionMode(QPainter.CompositionMode.CompositionMode_SourceOver)
                continue
            elif brush is not None:
                path = QPainterPath()
                path.addPolygon(poly)
                path.closeSubpath()
                p.setOpacity(col.alphaF())
                p.fillPath(path, brush)
                if shadow is not None:
                    p.setOpacity(col.alphaF() * shadow[1])
                    p.fillPath(path, shadow[0])
                    p.setOpacity(col.alphaF())
                if illumination != (1.0, 1.0, 1.0):
                    p.save()
                    p.setCompositionMode(QPainter.CompositionMode.CompositionMode_Multiply)
                    p.fillPath(path, QColor.fromRgbF(*(min(1.0, c) for c in illumination)))
                    p.restore()
                if dimmed:
                    # The GPU path dims a textured surface toward the ground
                    # by DIM_BLEND in its shader; this path drew it undimmed,
                    # so the two renderers disagreed about which parts look
                    # alike. Same blend, as an overlay at the face's opacity.
                    p.fillPath(path, QColor.fromRgbF(
                        ground_rgb[0], ground_rgb[1], ground_rgb[2],
                        palette.DIM_BLEND))
                p.setOpacity(1.0)
                if shade < 1.0:
                    p.fillPath(path, QColor(0, 0, 0,
                                            int(255 * (1.0 - shade))))
                if selected:
                    p.setBrush(Qt.BrushStyle.NoBrush)
                    p.setPen(QPen(QColor(self._tokens.accent.base), 1.0))
                    p.drawPolygon(poly)
                continue
            else:
                p.setBrush(col)
                if selected:
                    p.setPen(QPen(QColor(self._tokens.accent.base), 1.0))
                else:
                    p.setPen(Qt.PenStyle.NoPen)
            p.drawPolygon(poly)

        # Triangles of the scene, not paint operations: a reflection overlay
        # repaints a face that is already counted.
        drawn = len(faces) - shine_faces
        drawn += self._draw_lines_and_points(p, pts)
        return drawn


    def _draw_lines_and_points(self, p: QPainter, pts) -> int:
        """Line lists and point clouds.

        **This is the case the first proof of concept drew as an empty box.**
        Every AI lane, node graph, start grid, checkpoint and trigger position
        in the corpus is a mesh with vertices and no triangles; the old widget
        found no faces, hid its own empty-state label because vertices existed,
        and painted a bordered rectangle with no explanation. They are drawn
        here in every mode, not only in a *points* mode a person has to find.
        """
        data = self._data
        t = self._tokens
        n = 0
        if data.line_indices:
            parts = {q.index: q for q in data.parts}
            p.setBrush(Qt.BrushStyle.NoBrush)
            p.setPen(QPen(QColor(t.accent.base), 1.2))
            li = data.line_indices
            for b in data.batches:
                if b.kind != "line" or b.part not in self._visible:
                    continue
                part = parts.get(b.part)
                if palette.is_inspection_overlay(part, b):
                    continue                            # a mark, drawn below
                if getattr(part, "prelit", False):
                    # The file's own wire: its light, or the dark it leaves.
                    at = li[b.start] * 3
                    r, g, bl = (min(1.0, c) for c in palette.lifted(
                        data.colors[at:at + 3], getattr(self, "_lift_light", False)))
                    p.setPen(QPen(QColor.fromRgbF(0.0, 0.0, 0.0, max(r, g, bl))
                                  if palette.equation(part) == "subtract"
                                  else QColor.fromRgbF(r, g, bl), 1.0))
                else:
                    p.setPen(QPen(QColor(t.accent.base), 1.2))
                for k in range(b.start, b.start + b.count, 2):
                    a, bb = pts[li[k]], pts[li[k + 1]]
                    if a is None or bb is None:
                        continue
                    p.drawLine(QPointF(a[0], a[1]), QPointF(bb[0], bb[1]))
                    n += 1
        loose = [(b, None) for b in data.batches if b.kind == "point"
                 and b.part in self._visible]
        marks = palette.overlay_batches(data, self._visible)
        known = {id(b) for b, _part in marks}
        li, pi = data.line_indices, data.point_indices
        for b, part in [row for row in loose if id(row[0]) not in known] + marks:
            at = range(b.start, b.start + b.count, 2 if b.kind == "line" else 1)
            spots = ([(pts[li[k]], pts[li[k + 1]]) for k in at] if b.kind == "line"
                     else [pts[pi[k]] for k in at])
            n += self._draw_marks(p, [
                s for s in spots if s is not None and None not in s], b, part)
        return n

    def _draw_marks(self, p: QPainter, spots, batch, part) -> int:
        """Points or lines as the marks the card draws (``GLView._draw_mark``):
        as large, in the same colors, with the same edge."""
        rgb = ((1.0, 1.0, 1.0) if batch.part in self._selected
               else palette.mark_rgb(part, batch))
        ink, edge = QColor.fromRgbF(*rgb), QColor.fromRgbF(*palette.MARK_EDGE)
        if palette.is_dimmed(batch.part, self._dimmed):
            ink.setAlphaF(0.4); edge.setAlphaF(0.4)
        rim = 2.0 * palette.MARK_RIM
        if batch.kind == "line":
            bands = []
            for (ax, ay, *_), (bx, by, *_) in spots:
                long = math.hypot(bx - ax, by - ay)
                more = max(0.0, palette.MARK_LEAST - long) / 2.0
                ux, uy = ((bx - ax) / long, (by - ay) / long) if long > 0.001 else (1.0, 0.0)
                bands.append(QLineF(ax - ux * more, ay - uy * more,
                                    bx + ux * more, by + uy * more))
            for color, wide in ((edge, 2.0 * palette.MARK_LINE + rim), (ink, 2.0 * palette.MARK_LINE)):
                p.setPen(QPen(color, wide, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
                p.drawLines(bands)
            return len(bands)
        least, most = palette.mark_size(batch)
        reach = palette.MARK_REACH * palette.world_pixels(self._camera, self.height())
        sizes: dict[int, list] = {}
        for x, y, away in spots:
            # One pen for each whole pixel of size: thousands of points are
            # then a handful of calls.
            across = reach if self._camera.ortho else reach / max(-away, 0.001)
            sizes.setdefault(round(max(least, min(most, across))), []).append(QPointF(x, y))
        for color, extra in ((edge, rim), (ink, 0.0)):
            for across, points in sorted(sizes.items()):
                p.setPen(QPen(color, across + extra, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
                p.drawPoints(QPolygonF(points))
        return len(spots)





# ------------------------------------------------------------------ helpers --
#: The most pages one clamped axis is laid out over in the software renderer.
#: Beyond it the brush repeats the laid-out span; the largest DS vehicle
#: extent measured is 2.4 pages (taxi and mercedes, u -1.044..0.987).
MAX_CLAMP_PAGES = 16

#: Steps of hue a cut-out's baked light is taken in, and how many lit pixmaps
#: are kept before they are built again (:meth:`SoftView._lit_pixmap`).
HUE_STEPS = 8
MAX_TINTED = 768


def _texture_brush(pixmap: QPixmap, uvs, vertex, projected, page=None, origin=(0.0, 0.0)):
    """Map UV0's raster pixels onto one projected triangle; the brush
    repeats ``pixmap``, which `_addressed_pixmap` lays out for mirror and
    clamp. ``page`` is the texture's own size in texels and ``origin``
    where texel (0, 0) sits in ``pixmap``."""
    width, height = page or (pixmap.width(), pixmap.height())
    source = [(uvs[i * 2] * width - origin[0],
               uvs[i * 2 + 1] * height - origin[1]) for i in vertex]
    (u0, v0), (u1, v1), (u2, v2) = source
    det = (u1 - u0) * (v2 - v0) - (u2 - u0) * (v1 - v0)
    if abs(det) < 1e-8:
        return None
    (x0, y0), (x1, y1), (x2, y2) = [p[:2] for p in projected]
    m11 = ((x1 - x0) * (v2 - v0) - (x2 - x0) * (v1 - v0)) / det
    m21 = ((u1 - u0) * (x2 - x0) - (u2 - u0) * (x1 - x0)) / det
    m12 = ((y1 - y0) * (v2 - v0) - (y2 - y0) * (v1 - v0)) / det
    m22 = ((u1 - u0) * (y2 - y0) - (u2 - u0) * (y1 - y0)) / det
    dx, dy = x0 - m11 * u0 - m21 * v0, y0 - m12 * u0 - m22 * v0
    brush = QBrush(pixmap)
    brush.setTransform(QTransform(m11, m12, 0.0, m21, m22, 0.0,
                                  dx, dy, 1.0))
    return brush


def _shade(a, b, c) -> float:
    """Flat lambert from the projected winding, 0.35..1.15.

    Screen-space rather than world-space on purpose: this is the fallback and
    it must produce a readable solid for a mesh with no normals at all, which
    ``model.mesh`` says is an ordinary case and not an error.
    """
    ux, uy = b[0] - a[0], b[1] - a[1]
    vx, vy = c[0] - a[0], c[1] - a[1]
    cross = ux * vy - uy * vx
    facing = 1.0 if cross >= 0 else -1.0
    span = abs(cross) ** 0.25
    return max(0.35, min(1.15, 0.62 + 0.22 * facing + span * 0.012))


def _inside(x, y, a, b, c) -> bool:
    d1 = (x - b[0]) * (a[1] - b[1]) - (a[0] - b[0]) * (y - b[1])
    d2 = (x - c[0]) * (b[1] - c[1]) - (b[0] - c[0]) * (y - c[1])
    d3 = (x - a[0]) * (c[1] - a[1]) - (c[0] - a[0]) * (y - a[1])
    neg = (d1 < 0) or (d2 < 0) or (d3 < 0)
    pos = (d1 > 0) or (d2 > 0) or (d3 > 0)
    return not (neg and pos)




def _pushed(depth, part, data=None, vertex=(), eye=(0.0, 0.0, 0.0)) -> float:
    """A view-space depth (negative ahead of the eye) after ``palette.depth_push``."""
    plane = 0.0
    if data is not None and getattr(part, "role", "") in palette.BACKDROP_ROLES:
        a, b, c = (data.positions[i * 3:i * 3 + 3] for i in vertex)
        u, v = [q - p for p, q in zip(a, b)], [q - p for p, q in zip(a, c)]
        n = (u[1] * v[2] - u[2] * v[1], u[2] * v[0] - u[0] * v[2], u[0] * v[1] - u[1] * v[0])
        plane = abs(sum(n[k] * (a[k] - eye[k]) for k in range(3))) / (math.hypot(*n) or 1.0)
    share, length = palette.depth_push(part, plane)
    return depth * (1.0 + share) - length


def _culled(part, a, b, c) -> bool:
    """Source BFC only; screen coordinates invert the OpenGL Y axis."""
    if getattr(getattr(part, "draw_state", None), "cull_backfaces", None) is not True:
        return False
    return (b[0]-a[0])*(c[1]-a[1])-(b[1]-a[1])*(c[0]-a[0]) >= 0
