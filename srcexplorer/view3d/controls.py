"""EXPLORE surface. The 3D view's own controls.

Review of 2026-12-12: the bar over the view had grown to fourteen worded
buttons, boxes and menus in one row, with more wanted. The direction chosen
that day is one icon per control, grouped by what the controls do, each
saying its name and its key when pointed at. This module is the pieces: the
icon button, the gap between groups, the two buttons that sit over the
picture, the divider that folds the object list, and the arithmetic of a
box drawn across the view.

Nothing here knows what a control does; ``viewport.py`` connects them.
"""
from __future__ import annotations

from PySide6.QtCore import QPointF, QRectF, QSize, Qt, Signal
from PySide6.QtGui import QColor, QIcon, QPainter, QPen
from PySide6.QtWidgets import (QFrame, QGraphicsOpacityEffect, QLabel,
                               QPushButton, QSplitter, QSplitterHandle,
                               QToolButton, QVBoxLayout, QWidget)

from ..theme.icons import disabled as load_disabled
from ..theme.icons import load as load_icon

ICON = 16
#: The side of every button of the bar, and of the two over the picture.
SIDE = 30
#: How strongly a button over the picture is drawn until it is pointed at.
RESTING = 0.5
#: How strongly the drawing of a button that cannot be used is drawn.
#: Review of 2026-12-13: at the style's own fade an unavailable control read
#: as an available one.
UNAVAILABLE = 0.28
#: Which buttons of the bar carry a word beside the drawing.
CAPTIONS_OFF, CAPTIONS_TOGGLES, CAPTIONS_ALL = "off", "toggles", "all"
CAPTION_PAD = 8
CAPTIONS_MENU = "Captions"
CAPTION_CHOICES = ((CAPTIONS_OFF, "Icons only"),
                   (CAPTIONS_TOGGLES, "Switches"),
                   (CAPTIONS_ALL, "Every button"))


class Tool(QToolButton):
    """An icon that keeps its words: the name is the button's text (unseen,
    read by a screen reader and by anything that lists controls), and the
    tooltip is the name, the key in parentheses, then why it is as it is."""

    def __init__(self, tokens, role: str, label: str, key: str = "",
                 checkable: bool = False, caption: str = "") -> None:
        super().__init__()
        self.setObjectName("viewTool")
        self._role, self._label, self._key, self._why = role, label, key, ""
        #: The short word drawn beside the icon when captions are on. The
        #: button's text stays the full name; this is only what is drawn.
        self._caption, self._captioned = caption, False
        self.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonIconOnly)
        self.setAutoRaise(True)
        self.setCheckable(checkable)
        self.setIconSize(QSize(ICON, ICON))
        QToolButton.setText(self, label)
        self.setAccessibleName(label)
        self.set_tokens(tokens)
        self._retip()

    def sizeHint(self) -> QSize:                             # noqa: N802
        """A square of one size, whatever the style would add for words it
        does not draw; wider by its caption when that is shown."""
        if not self._captioned:
            return QSize(self._side, self._side)
        words = self.fontMetrics().horizontalAdvance(" " + self._caption)
        return QSize(self._side + words + CAPTION_PAD, self._side)

    def minimumSizeHint(self) -> QSize:                      # noqa: N802
        return self.sizeHint()

    def caption(self) -> str:
        """The word drawn beside the icon now, or nothing."""
        return self._caption if self._captioned else ""

    def set_captions(self, mode: str) -> None:
        """Draw the short word beside the icon, or only the icon."""
        on = bool(self._caption) and (
            mode == CAPTIONS_ALL
            or (mode == CAPTIONS_TOGGLES and self.isCheckable()))
        if on == self._captioned:
            return
        self._captioned = on
        self.setFixedSize(self.sizeHint())
        self.updateGeometry()
        self.update()

    def initStyleOption(self, option) -> None:               # noqa: N802
        super().initStyleOption(option)
        if self._captioned:
            # A space of the font's own width between drawing and word.
            option.text = " " + self._caption
            option.toolButtonStyle = \
                Qt.ToolButtonStyle.ToolButtonTextBesideIcon

    def set_tokens(self, tokens) -> None:
        # As tall as the lists beside it once the words are larger: the
        # stylesheet's own least height stood 8 px out of the bar at 150 %.
        self._side = max(SIDE, round(
            SIDE * (1 + (getattr(tokens, "text_scale", 100) - 100) / 180)))
        self.setFixedSize(self.sizeHint())
        dpr = self.devicePixelRatioF()
        size = QSize(ICON, ICON)
        icon = QIcon()
        icon.addPixmap(load_icon(self._role, ICON, tokens.text.primary,
                                 dpr).pixmap(size, dpr))
        # Said to the style rather than left to it: its own fade of an icon
        # on a dark bar is close to the icon.
        # Pressed, the button is filled with the selection's color.
        icon.addPixmap(load_icon(self._role, ICON, tokens.selection.fg,
                                 dpr).pixmap(size, dpr),
                       QIcon.Mode.Normal, QIcon.State.On)
        icon.addPixmap(load_disabled(self._role, ICON, tokens.text.primary,
                                     dpr, UNAVAILABLE).pixmap(size, dpr),
                       QIcon.Mode.Disabled)
        self.setIcon(icon)

    def setText(self, text: str) -> None:                    # noqa: N802
        self._label = text
        QToolButton.setText(self, text)
        self.setAccessibleName(text)
        self._retip()

    def setToolTip(self, text: str) -> None:                 # noqa: N802
        self._why = (text or "").strip()
        self._retip()

    def head(self) -> str:
        return self._label + (" (%s)" % self._key if self._key else "")

    def _retip(self) -> None:
        head = self.head()
        QToolButton.setToolTip(
            self, head if not self._why or self._why == head
            else head + "\n" + self._why)


def gap() -> QFrame:
    """The line between two groups of controls."""
    line = QFrame()
    line.setObjectName("viewToolGap")
    line.setFrameShape(QFrame.Shape.NoFrame)
    # Drawn by the stylesheet's background, which a plain frame only
    # honors when told to.
    line.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
    line.setFixedSize(1, 20)
    return line


class Overlay(Tool):
    """A button drawn over the picture: faint until it is pointed at."""

    def __init__(self, tokens, role: str, label: str, key: str,
                 parent) -> None:
        super().__init__(tokens, role, label, key)
        self.setParent(parent)
        self.setObjectName("viewOverlay")
        self.setAutoRaise(False)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self._fade = QGraphicsOpacityEffect(self)
        self._fade.setOpacity(RESTING)
        self.setGraphicsEffect(self._fade)

    def strength(self) -> float:
        return self._fade.opacity()

    def enterEvent(self, event):                             # noqa: N802
        self._fade.setOpacity(1.0)
        super().enterEvent(event)

    def leaveEvent(self, event):                             # noqa: N802
        self._fade.setOpacity(RESTING)
        super().leaveEvent(event)

    def set_role(self, tokens, role: str, label: str) -> None:
        self._role = role
        self.set_tokens(tokens)
        self.setText(label)


class Gizmo(QWidget):
    """The three axes as the camera sees them, in a corner of the view.

    Drawn from the camera's own view matrix, so it turns with the picture.
    It takes no clicks: it is a reading, and what is under it stays
    reachable.
    """

    SIDE = 64
    REACH = 22.0
    COLORS = ("#e06c75", "#7fbf6a", "#5b9bd5")
    NAMES = ("X", "Y", "Z")

    def __init__(self, parent) -> None:
        super().__init__(parent)
        self.setObjectName("viewGizmo")
        self.setFixedSize(self.SIDE, self.SIDE)
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        self.setAccessibleName("View axes")
        self._axes = ((1.0, 0.0, 0.0), (0.0, 1.0, 0.0), (0.0, 0.0, 1.0))

    def axes(self):
        """Each world axis in eye space: right, up, toward the eye."""
        return self._axes

    def set_camera(self, camera) -> None:
        v = camera.view_matrix()
        axes = tuple((v[4 * i], v[4 * i + 1], v[4 * i + 2])
                     for i in range(3))
        if axes != self._axes:
            self._axes = axes
            self.update()

    def paintEvent(self, event) -> None:                     # noqa: N802
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        middle = QPointF(self.SIDE / 2.0, self.SIDE / 2.0)
        font = painter.font()
        font.setPixelSize(10)
        font.setBold(True)
        painter.setFont(font)
        # Farthest first, so the axis pointing at the eye is drawn on top.
        for index in sorted(range(3), key=lambda i: self._axes[i][2]):
            ex, ey, ez = self._axes[index]
            color = QColor(self.COLORS[index])
            color.setAlphaF(0.55 if ez < 0 else 1.0)
            tip = QPointF(middle.x() + ex * self.REACH,
                          middle.y() - ey * self.REACH)
            painter.setPen(QPen(color, 2.0, Qt.PenStyle.SolidLine,
                                Qt.PenCapStyle.RoundCap))
            painter.drawLine(middle, tip)
            where = QPointF(middle.x() + ex * (self.REACH + 7.0),
                            middle.y() - ey * (self.REACH + 7.0))
            painter.drawText(QRectF(where.x() - 6, where.y() - 6, 12, 12),
                             int(Qt.AlignmentFlag.AlignCenter),
                             self.NAMES[index])
        painter.end()


class NameTags(QWidget):
    """The name of each vehicle of a file of many, over the vehicle.

    Laid over the whole view and out of the way of the mouse, like the axes.
    The nearest is written first. One that would cover another goes up a line
    or two, with a thread down to what it names, and where the picture is too
    full for that it waits until there is room.
    """

    LINES = 7

    def __init__(self, parent, tokens) -> None:
        super().__init__(parent)
        self.setObjectName("viewNames")
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        self.setAccessibleName("Names of the vehicles")
        self._camera, self._rows = None, ()
        self.set_tokens(tokens)

    def set_tokens(self, tokens) -> None:
        self._ink = QColor(tokens.text.primary)
        self._paper = QColor(tokens.surface.window)
        self._paper.setAlphaF(0.72)
        font = self.font()
        font.setPixelSize(tokens.type.caption.size)
        self.setFont(font)
        self.update()

    def set_camera(self, camera) -> None:
        self._camera = camera
        self.update()

    def set_rows(self, rows) -> None:
        """``(name, lo, hi)`` of what is drawn; none hides the names."""
        self._rows = tuple(rows)
        self.setVisible(bool(self._rows))
        self.update()

    def placed(self) -> list:
        """``(name, its rectangle, the point it names)`` as they are drawn."""
        if self._camera is None:
            return []
        eye, words = self._camera.eye, self.fontMetrics()
        high, whole, out = words.height() + 2, QRectF(self.rect()), []
        rows = sorted(self._rows, key=lambda row: sum(
            ((row[1][k] + row[2][k]) / 2.0 - eye[k]) ** 2 for k in range(3)))
        for name, lo, hi in rows:
            top = tuple((lo[k] + hi[k]) / 2.0 if k != 1 else hi[1]
                        for k in range(3))
            spot = screen_rect(self._camera, top, top, self.width(),
                               self.height())
            if spot is None:
                continue
            wide = words.horizontalAdvance(name) + 10
            for line in range(self.LINES):
                tag = QRectF(spot.x() - wide / 2.0,
                             spot.y() - (line + 1) * (high + 2), wide, high)
                if not line and tag.top() < 0.0 <= spot.y():
                    tag.moveTop(0.0)        # its top is at the rim: inside
                if whole.contains(tag) and not any(
                        tag.intersects(other) for _n, other, _p in out):
                    out.append((name, tag, QPointF(spot.x(), spot.y())))
                    break
        return out

    def paintEvent(self, event) -> None:                     # noqa: N802
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        placed = self.placed()
        thread = QColor(self._ink)
        thread.setAlphaF(0.45)
        painter.setPen(QPen(thread, 1.0))
        for _name, tag, spot in placed:
            painter.drawLine(QPointF(spot.x(), tag.bottom()), spot)
        for name, tag, _spot in placed:
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(self._paper)
            painter.drawRoundedRect(tag, 3, 3)
            painter.setPen(self._ink)
            painter.drawText(tag, int(Qt.AlignmentFlag.AlignCenter), name)
        painter.end()


class Notice(QWidget):
    """What is said over a view that has nothing to draw, and the one
    thing to do about it."""

    def __init__(self, parent) -> None:
        super().__init__(parent)
        self.setObjectName("viewNotice")
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(16, 14, 16, 14)
        lay.setSpacing(10)
        self.words = QLabel()
        self.words.setObjectName("viewNoticeWords")
        self.words.setWordWrap(True)
        self.words.setAlignment(Qt.AlignmentFlag.AlignCenter)
        lay.addWidget(self.words)
        self.action = QPushButton()
        self.action.setObjectName("viewNoticeAction")
        lay.addWidget(self.action, 0, Qt.AlignmentFlag.AlignHCenter)
        self.hide()

    def say(self, text: str, action: str = "") -> None:
        self.words.setText(text)
        self.action.setText(action)
        self.action.setVisible(bool(action))
        self.setVisible(bool(text))
        if text:
            self.setFixedWidth(420)
            self.adjustSize()


class _Handle(QSplitterHandle):
    def mouseDoubleClickEvent(self, event):                  # noqa: N802
        splitter = self.splitter()
        if event.button() == Qt.MouseButton.LeftButton \
                and isinstance(splitter, ListSplitter):
            splitter.handleDoubleClicked.emit()
            event.accept()
            return
        super().mouseDoubleClickEvent(event)


class ListSplitter(QSplitter):
    """The view and its object list; a double click on the divider between
    them puts the list away."""

    handleDoubleClicked = Signal()

    def createHandle(self):                                  # noqa: N802
        handle = _Handle(self.orientation(), self)
        handle.setToolTip("Drag to resize. Double-click to hide the object "
                          "list.")
        return handle


def screen_rect(camera, lo, hi, width: int, height: int):
    """Where a box in the world falls on a ``width`` by ``height`` view, as
    a ``QRectF``; ``None`` when no corner of it is in front of the eye."""
    if width <= 0 or height <= 0:
        return None
    v = camera.view_matrix()
    p = camera.projection_matrix(width / float(height))
    xs, ys = [], []
    for x in (lo[0], hi[0]):
        for y in (lo[1], hi[1]):
            for z in (lo[2], hi[2]):
                ex = v[0] * x + v[4] * y + v[8] * z + v[12]
                ey = v[1] * x + v[5] * y + v[9] * z + v[13]
                ez = v[2] * x + v[6] * y + v[10] * z + v[14]
                w = 1.0 if camera.ortho else -ez
                if w <= camera.near * 0.5:
                    continue                    # behind the eye
                xs.append((p[0] * ex / w * 0.5 + 0.5) * width)
                ys.append((0.5 - p[5] * ey / w * 0.5) * height)
    if not xs:
        return None
    return QRectF(min(xs), min(ys), max(xs) - min(xs), max(ys) - min(ys))
