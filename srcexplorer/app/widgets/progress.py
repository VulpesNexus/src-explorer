"""EXPLORE surface. Compact native progress: one car drives into another.

An approach, an impact, and a reset, over and over. Native QProgressBar
retains range, value, and accessibility state; only its painting changes.

The two cars are drawn here (:func:`drawn_car`), in the steel blue of the
loading bar of Burnout 3, on the dark and the light theme alike. They are the
same for everyone: until 2026-12-25 a local build showed the game's own
pictures, which may not be redistributed, and a release showed other cars.
"""
from __future__ import annotations

import time

from PySide6.QtCore import QEvent, QPointF, QRectF, QSize, QTimer, Qt
from PySide6.QtGui import QColor, QImage, QPainter, QPainterPath, QPen
from PySide6.QtWidgets import QProgressBar

_BODY, _LIGHT, _SHADE = "#3a8bb0", "#9ad3e8", "#1c5470"
_GLASS, _TIRE, _LAMP = "#0b222e", "#0a1a22", "#e6f8ff"
#: A low race car with a rear wing, facing right, in a 128 x 44 box: the color
#: and the outline of each piece, from the back to the front. An outline is a
#: start point, then lines (two numbers) and curves (four: control, end).
_CAR = (
    (_SHADE, ((8, 9), (13, 9), (17, 17), (11, 17))),
    (_LIGHT, ((0, 6), (22, 4), (24, 8), (1, 11))),
    (_BODY, ((2, 30), (1, 19, 7, 17), (26, 16), (36, 15), (48, 6, 62, 5),
             (80, 5, 96, 16), (118, 18, 125, 26), (127, 31), (125, 35), (3, 35))),
    (_SHADE, ((2, 29), (127, 29), (125, 35), (3, 35))),
    (_LIGHT, ((8, 18), (28, 17), (96, 17), (112, 19), (119, 23), (94, 21),
              (30, 21), (8, 21))),
    (_GLASS, ((41, 15), (50, 8, 60, 8), (60, 15))),
    (_GLASS, ((64, 8), (78, 8, 90, 15), (64, 15))),
    (_GLASS, ((38, 20), (50, 20), (46, 28), (36, 28))),
    (_GLASS, ((92, 20), (106, 21), (104, 24), (90, 23))),
    (_LAMP, ((113, 20), (120, 23), (123, 27), (115, 25))))
_WHEELS = ((24, 33), (102, 33))
_DOOR_LINE = (_LIGHT, ((53, 22), (84, 22), (83, 24), (52, 24)))
#: The wreck: the tail and the nose, each cut out of the car along the break,
#: then moved and turned; the door, swung up; and three pieces that fly.
_TAIL = (((-4, -2), (60, -2), (52, 8), (63, 15), (50, 24), (58, 44), (-4, 44)),
         (22, 2), 38)
_NOSE = (((58, -2), (132, -2), (132, 46), (54, 46), (63, 34), (53, 25),
          (66, 16), (56, 7)), (1, 32), 3)
_DOOR = ((56, 36), -66, (
    (_LIGHT, ((0, 0), (30, -3), (33, 5), (3, 10))),
    (_GLASS, ((14, 0), (27, -1), (29, 4), (16, 5)))))
_PIECES = ((_LIGHT, ((82, 26), (87, 17), (90, 27))),
           (_BODY, ((94, 30), (101, 22), (101, 31))),
           (_BODY, ((57, 71), (65, 65), (68, 73))))


def _outline(points) -> QPainterPath:
    path = QPainterPath(QPointF(*points[0]))
    for step in points[1:]:
        if len(step) == 2:
            path.lineTo(*step)
        else:
            path.quadTo(*step)
    path.closeSubpath()
    return path


def _fill(painter, shapes) -> None:
    for color, points in shapes:
        painter.setBrush(QColor(color))
        painter.drawPath(_outline(points))


def _paint_car(painter) -> None:
    _fill(painter, _CAR)
    for x, y in _WHEELS:
        for color, radius in ((_TIRE, 9.5), (_BODY, 5.2), (_LIGHT, 2.3)):
            painter.setBrush(QColor(color))
            painter.drawEllipse(QPointF(x, y), radius, radius)


def drawn_car(crumpled=False) -> QImage:
    """An original car, whole or broken in two."""
    image = QImage(*((134, 81) if crumpled else (128, 44)),
                   QImage.Format.Format_ARGB32_Premultiplied)
    image.fill(Qt.GlobalColor.transparent)
    painter = QPainter(image)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)
    painter.setPen(Qt.PenStyle.NoPen)
    if not crumpled:
        _paint_car(painter)
        _fill(painter, (_DOOR_LINE,))
    else:
        at, turn, shapes = _DOOR
        painter.save()
        painter.translate(*at)
        painter.rotate(turn)
        _fill(painter, shapes)
        painter.restore()
        for cut, at, turn in (_TAIL, _NOSE):
            painter.save()
            painter.translate(*at)
            painter.rotate(turn)
            painter.setClipPath(_outline(cut))
            _paint_car(painter)
            painter.restore()
        _fill(painter, _PIECES)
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
        self._car, self._crash = drawn_car(), drawn_car(crumpled=True)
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

    def set_tokens(self, tokens):
        self.tokens = tokens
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
