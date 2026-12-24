"""EXPLORE surface. Folding the two side panes away, and bringing them back.

Review of 2026-12-12: the source pane and the inspector could be dragged
narrower and no further, so a person who wanted the whole window for the
document had no way to have it. Each side pane now folds three ways that
all do the same thing: the double-arrow button in the pane, a double click
on the divider beside it, and *View > Source pane* / *View > Inspector*. A
folded pane leaves a slim rail at the window's edge whose button unfolds it,
so the way back is where the pane was.

Nothing here decides widths. ``layout.reflow`` owns those; this module is
the controls and one signal.
"""
from __future__ import annotations

from typing import Callable

from PySide6.QtCore import QSize, Qt, Signal
from PySide6.QtWidgets import (QSplitter, QSplitterHandle, QToolButton,
                               QVBoxLayout, QWidget)

from ..theme.icons import load as load_icon

#: What the buttons are announced as and show on hover. The glyph is the
#: label; the name is for a screen reader and for the census.
FOLD_SOURCE = "Fold the source pane"
UNFOLD_SOURCE = "Show the source pane"
FOLD_INSPECTOR = "Fold the inspector"
UNFOLD_INSPECTOR = "Show the inspector"
HANDLE_TIP = "Drag to resize. Double-click to fold the pane beside it."

TOWARD_LEFT, TOWARD_RIGHT = "«", "»"
#: The drawing each direction is shown as. The glyph stays the button's
#: text for anything that lists controls; it is not what is drawn.
ICON_ROLE = {TOWARD_LEFT: "fold-left", TOWARD_RIGHT: "fold-right"}
ICON = 16
SIDE = 24
RAIL_WIDTH = 30


class FoldHandle(QSplitterHandle):
    """A divider that reports a double click; dragging is unchanged."""

    def mouseDoubleClickEvent(self, event):                  # noqa: N802
        splitter = self.splitter()
        if event.button() == Qt.MouseButton.LeftButton \
                and isinstance(splitter, FoldSplitter):
            for index in range(splitter.count()):
                if splitter.handle(index) is self:
                    splitter.handleDoubleClicked.emit(index)
                    event.accept()
                    return
        super().mouseDoubleClickEvent(event)


class FoldSplitter(QSplitter):
    #: Emitted with the index of the widget to the handle's right.
    handleDoubleClicked = Signal(int)
    #: The body got another size, also when the window kept its own: the
    #: player's bar came or went under it.
    resized = Signal()

    def resizeEvent(self, event):                            # noqa: N802
        super().resizeEvent(event)
        self.resized.emit()

    def createHandle(self):                                  # noqa: N802
        handle = FoldHandle(self.orientation(), self)
        handle.setToolTip(HANDLE_TIP)
        return handle


class FoldButton(QToolButton):
    """A double arrow, drawn as an icon at a size that reads as one.

    Review of 2026-12-13: the arrows were the text glyphs in a 22-pixel
    rail and were too cramped to make out.
    """

    def __init__(self, glyph: str, name: str, tokens=None) -> None:
        super().__init__()
        self.setObjectName("paneFold")
        self._glyph = glyph
        self.setText(glyph)
        self.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonIconOnly)
        self.setIconSize(QSize(ICON, ICON))
        self.setFixedSize(SIDE, SIDE)
        self.setAccessibleName(name)
        self.setToolTip(name)
        self.setAutoRaise(True)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        if tokens is not None:
            self.set_tokens(tokens)

    def sizeHint(self) -> QSize:                             # noqa: N802
        return QSize(SIDE, SIDE)

    def minimumSizeHint(self) -> QSize:                      # noqa: N802
        return QSize(SIDE, SIDE)

    def set_tokens(self, tokens) -> None:
        self.setIcon(load_icon(ICON_ROLE[self._glyph], ICON,
                               tokens.text.primary,
                               self.devicePixelRatioF()))


def fold_button(glyph: str, name: str, slot: Callable[[], None],
                tokens=None) -> QToolButton:
    button = FoldButton(glyph, name, tokens)
    button.clicked.connect(lambda _=False: slot())
    return button


class Rail(QWidget):
    """What a folded pane leaves at the window's edge: its way back."""

    def __init__(self, glyph: str, name: str,
                 slot: Callable[[], None], tokens=None) -> None:
        super().__init__()
        self.setObjectName("paneRail")
        # The rail takes the header band's surface, which it meets at the
        # top; a plain widget only draws a stylesheet background when told.
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        self.setFixedWidth(RAIL_WIDTH)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 6, 0, 0)
        lay.setSpacing(0)
        self.button = fold_button(glyph, name, slot, tokens)
        lay.addWidget(self.button, 0, Qt.AlignmentFlag.AlignHCenter)
        lay.addStretch(1)
        self.hide()

    def set_tokens(self, tokens) -> None:
        self.button.set_tokens(tokens)
