"""EXPLORE surface. Compact native progress: one car drives into another.

An approach, an impact, and a reset, over and over. Native QProgressBar
retains range, value, and accessibility state; only its painting changes.

The two cars are drawn here (:func:`drawn_car`), in the theme's colors. A
local build may hold the game's own sprites under ``theme/icons/loading``;
they may not be redistributed, so a release never has them and shows these.
"""
from __future__ import annotations

from pathlib import Path
import time

from PySide6.QtCore import QEvent, QPointF, QRectF, QSize, QTimer, Qt
from PySide6.QtGui import QColor, QImage, QPainter, QPainterPath, QPen
from PySide6.QtWidgets import QProgressBar


def _sprite(name):
    image = QImage(str(Path(__file__).resolve().parents[2] / "theme" / "icons" / "loading" / name))
    if image.isNull():
        return image
    visible = [(x, y) for y in range(image.height()) for x in range(image.width())
               if image.pixelColor(x, y).alpha()]
    if visible:
        xs, ys = zip(*visible)
        image = image.copy(min(xs), min(ys), max(xs) - min(xs) + 1, max(ys) - min(ys) + 1)
    return image.convertToFormat(QImage.Format.Format_ARGB32_Premultiplied)


#: The outline of a low coupe facing right, in a 104 x 40 box: start point,
#: then lines (two numbers) and curves (four: control point, end point).
_WHOLE = ((4, 30), (4, 21, 12, 19), (28, 17), (40, 5, 54, 5), (66, 5, 78, 17),
          (96, 20, 100, 24), (101, 30), (4, 30))
#: The same car with its nose driven in: bonnet folded up, front shortened.
_CRUMPLED = ((4, 28), (5, 19, 13, 17), (29, 16), (41, 5, 54, 6), (64, 7, 72, 17),
             (76, 9), (83, 17), (86, 12), (90, 24), (88, 31), (4, 30))
_CAR_BOX = (104, 40)
_CAR_SCALE = 1


def _outline(points) -> QPainterPath:
    path = QPainterPath(QPointF(*points[0]))
    for step in points[1:]:
        if len(step) == 2:
            path.lineTo(*step)
        else:
            path.quadTo(*step)
    path.closeSubpath()
    return path


def drawn_car(tokens, crumpled=False) -> QImage:
    """An original car, whole or crumpled, in the theme's own colors."""
    image = QImage(_CAR_BOX[0] * _CAR_SCALE, _CAR_BOX[1] * _CAR_SCALE,
                   QImage.Format.Format_ARGB32_Premultiplied)
    image.fill(Qt.GlobalColor.transparent)
    body = QColor(tokens.accent.base)
    dark = QColor(tokens.text.primary)
    window = QColor(tokens.surface.window)
    painter = QPainter(image)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)
    painter.scale(_CAR_SCALE, _CAR_SCALE)
    painter.setPen(Qt.PenStyle.NoPen)
    painter.setBrush(body)
    painter.drawPath(_outline(_CRUMPLED if crumpled else _WHOLE))
    painter.setBrush(window)
    painter.drawPath(_outline(((34, 17), (43, 9, 52, 9), (52, 17), (34, 17))))
    if crumpled:
        # The windscreen is gone and its pillar leans; the nose throws sparks.
        painter.drawPath(_outline(((56, 9), (62, 11), (66, 17), (56, 17), (56, 9))))
        painter.setPen(QPen(body, 2.6, Qt.PenStyle.SolidLine,
                            Qt.PenCapStyle.RoundCap))
        for a, b in (((93, 14), (98, 8)), ((95, 21), (103, 19)), ((93, 29), (100, 33))):
            painter.drawLine(QPointF(*a), QPointF(*b))
        painter.setPen(Qt.PenStyle.NoPen)
    else:
        painter.drawPath(_outline(((56, 9), (64, 9, 72, 17), (56, 17), (56, 9))))
    for x, y in ((24, 31), (78 if crumpled else 82, 32 if crumpled else 31)):
        painter.setBrush(window)
        painter.drawEllipse(QPointF(x, y), 9, 9)
        painter.setBrush(dark)
        painter.drawEllipse(QPointF(x, y), 7, 7)
        painter.setBrush(window)
        painter.drawEllipse(QPointF(x, y), 2.6, 2.6)
    painter.end()
    return image


class BurnoutProgressBar(QProgressBar):
    """A small loading scene; missing fractions remain indeterminate."""

    SPEED = 90.0
    CAR_WIDTH = 26.0
    IMPACT_SECONDS = 0.46
    RESET_SECONDS = 0.22

    def __init__(self, tokens, parent=None):
        super().__init__(parent)
        self.tokens = tokens
        self._load_cars()
        self._stage, self._travel, self._stage_time = "drive", 0.0, 0.0
        self._last_tick = time.monotonic()
        self._timer = QTimer(self)
        self._timer.setInterval(33)
        self._timer.timeout.connect(self._advance)
        self.valueChanged.connect(self._sync_motion)
        self.setAccessibleName("Operation progress")
        self.setObjectName("burnoutProgress")
        self.setTextVisible(False)
        self.setFixedHeight(26)
        # The bar pauses while its window is minimized, so it watches that one
        # window, and only while it is shown. Until 2026-12-14 every bar put a
        # filter on the application and never took it off, so each Qt event
        # called into Python once per bar ever made: 1.8 million calls during
        # one validation of the example vehicle project (measured).
        self._watched = None

    def sizeHint(self):
        return QSize(420, 26)

    def set_display_text(self, text, elapsed=""):
        self._display_text, self._display_elapsed = text, elapsed
        self.update()

    def _load_cars(self):
        car, crash = _sprite("loadCAR2.png"), _sprite("loadCAR1.png")
        held = not car.isNull() and not crash.isNull()
        self._car = car if held else drawn_car(self.tokens)
        self._crash = crash if held else drawn_car(self.tokens, crumpled=True)

    def set_tokens(self, tokens):
        self.tokens = tokens
        self._load_cars()
        self._sync_motion()
        self.update()

    def setRange(self, minimum, maximum):
        super().setRange(minimum, maximum)
        if hasattr(self, "_timer"):
            self._sync_motion()

    def _sync_motion(self, *_args):
        active = (self.isVisible() and not self.window().isMinimized()
                  and self.minimum() == self.maximum() == 0
                  and self.tokens.motion.base > 0)
        if active and not self._timer.isActive():
            self._last_tick = time.monotonic()
            self._stage, self._travel, self._stage_time = "drive", 0.0, 0.0
            self._timer.start()
        elif not active:
            self._timer.stop()

    def _advance(self):
        now = time.monotonic()
        elapsed, self._last_tick = now - self._last_tick, now
        self._sync_motion()
        if self._timer.isActive():
            self._advance_motion(min(0.1, elapsed))
        self.update()

    def _advance_motion(self, elapsed):
        remaining = max(0.0, elapsed)
        while remaining > 0:
            if self._stage == "drive":
                distance = max(0.0, self.width() / 2 + 16 - 10 - self._travel)
                step = min(remaining, distance / self.SPEED)
                self._travel += step * self.SPEED
                remaining -= step
                if distance <= step * self.SPEED + 1e-7:
                    self._stage, self._stage_time = "impact", 0.0
            else:
                duration = self.IMPACT_SECONDS if self._stage == "impact" else self.RESET_SECONDS
                step = min(remaining, duration - self._stage_time)
                self._stage_time += step
                remaining -= step
                if self._stage_time >= duration - 1e-7:
                    if self._stage == "impact":
                        self._stage, self._stage_time = "reset", 0.0
                    else:
                        self._stage, self._travel, self._stage_time = "drive", 0.0, 0.0

    def _watch(self, window):
        if window is self._watched:
            return
        if self._watched is not None:
            try:
                self._watched.removeEventFilter(self)
            except RuntimeError:        # the old window is already deleted
                pass
        self._watched = window
        if window is not None:
            window.installEventFilter(self)

    def showEvent(self, event):
        super().showEvent(event)
        self._watch(self.window())
        self._sync_motion()

    def hideEvent(self, event):
        # Qt still delivers events while the widget is torn down, after the
        # Python attributes are gone; those need no answer.
        if hasattr(self, "_timer"):
            self._timer.stop()
            self._watch(None)
        super().hideEvent(event)

    def eventFilter(self, obj, event):
        if obj is getattr(self, "_watched", None) and event.type() == QEvent.Type.WindowStateChange:
            QTimer.singleShot(0, self._sync_motion)
        return False

    def _draw_car(self, painter, image, x, y, mirrored=False):
        if image.isNull():
            return
        painter.save()
        painter.translate(x, y)
        if mirrored:
            painter.scale(-1, 1)
        height = self.CAR_WIDTH * image.height() / max(1, image.width())
        painter.drawImage(QRectF(-self.CAR_WIDTH / 2, -height / 2,
                                self.CAR_WIDTH, height), image)
        painter.restore()

    def paintEvent(self, event):
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
        dpr = self.devicePixelRatioF()
        top, bottom = (round(3 * dpr) + 0.5) / dpr, (round((self.height() - 4) * dpr) + 0.5) / dpr
        left, right = 1.0, self.width() - 1.0
        painter.setPen(QPen(QColor(self.tokens.text.disabled), 1 / dpr))
        for y in (top, bottom):
            painter.drawLine(QRectF(left, y, right - left, 0).topLeft(),
                             QRectF(left, y, right - left, 0).topRight())
        busy = self.minimum() == self.maximum() == 0
        fraction = max(0.0, min(1.0, (self.value() - self.minimum()) /
                                max(1, self.maximum() - self.minimum())))
        if not busy:
            painter.setPen(QPen(QColor(self.tokens.accent.base), 2 / dpr))
            for y in (top, bottom):
                painter.drawLine(QRectF(left, y, (right - left) * fraction, 0).topLeft(),
                                 QRectF(left, y, (right - left) * fraction, 0).topRight())
        middle = self.width() / 2
        opacity, crash = 1.0, 0.0
        if busy and self._timer.isActive():
            x = -16 + self._travel if self._stage == "drive" else middle - 10
            if self._stage == "impact":
                crash = max(0.0, min(1.0, (self._stage_time - 0.04) / 0.1))
                opacity = max(0.0, min(1.0, (self.IMPACT_SECONDS - self._stage_time) / 0.2))
            elif self._stage == "reset":
                opacity = 0.0
        else:
            x = self.width() * 0.25 if busy else 16 + fraction * (middle - 26)
        painter.setClipRect(QRectF(left, top, right - left, bottom - top))
        y = (top + bottom) / 2
        painter.setOpacity(opacity * (1 - crash))
        self._draw_car(painter, self._car, x, y)
        if crash:
            painter.setOpacity(opacity * crash)
            self._draw_car(painter, self._crash, x, y)
        painter.setOpacity(opacity)
        self._draw_car(painter, self._car, self.width() - x, y, mirrored=True)
        painter.setOpacity(1)
        label = getattr(self, "_display_text", "")
        if label:
            painter.setClipping(False)
            font = painter.font()
            font.setPixelSize(self.tokens.type.caption.size)
            painter.setFont(font)
            metrics = painter.fontMetrics()
            elapsed = getattr(self, "_display_elapsed", "")
            label = metrics.elidedText(label, Qt.TextElideMode.ElideRight, max(40, self.width() - 150))
            width = metrics.horizontalAdvance(label) + 16
            rect = QRectF((self.width() - width) / 2, top + 1, width, bottom - top - 2)
            painter.fillRect(rect, QColor(self.tokens.surface.window))
            painter.setPen(QColor(self.tokens.text.primary))
            painter.drawText(rect, Qt.AlignmentFlag.AlignCenter, label)
            if elapsed:
                painter.fillRect(QRectF(self.width()-60, top+1, 58, bottom-top-2), QColor(self.tokens.surface.window))
                painter.drawText(QRectF(self.width()-60, top, 54, bottom-top), Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter, elapsed)
        painter.end()
