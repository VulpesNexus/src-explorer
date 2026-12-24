"""EXPLORE surface. A table is as tall as its rows while the page has room for
them.

Review of 2026-12-12: the developer log showed eight of fourteen records in
a fixed box and scrolled, above half a page of empty window. The same has
been said of other tables before, so the rule lives here once instead of as
a cap chosen per table: a view takes the height its rows need, up to what
the page can show without scrolling itself, and never less than its own
floor. Only past that does it scroll inside.

``fit_to_room(view, needed, floor)`` is all a caller writes. ``needed`` says
how tall the rows are now; ``floor`` is the cap the table had before, which
it keeps when the page is already full or when it is not on a scrolling
page at all.
"""
from __future__ import annotations

from typing import Callable

from PySide6.QtCore import QEvent, QObject, QTimer
from PySide6.QtWidgets import QScrollArea, QWidget
from shiboken6 import isValid

#: No view is drawn shorter than this.
LEAST = 60


class Room(QObject):
    """Keeps one view's height between what it needs and what the page has."""

    def __init__(self, view: QWidget, needed: Callable[[], int],
                 floor: int) -> None:
        super().__init__(view)
        self._view = view
        self._needed = needed
        self._floor = floor
        self._area: QScrollArea | None = None
        self._queued = False
        self._active = True
        view.installEventFilter(self)
        self.refresh()

    # -- when to look again ---------------------------------------------------
    def eventFilter(self, obj, event):                       # noqa: N802
        kind = event.type()
        if obj is self._view and kind in (QEvent.Type.Show,
                                          QEvent.Type.ParentChange):
            self.refresh()
        elif kind == QEvent.Type.Resize and self._area is not None \
                and obj is self._area.viewport():
            if event.size().height() != event.oldSize().height():
                self.refresh()
        return False

    def refresh(self) -> None:
        """Measure on the next turn of the event loop, once."""
        if self._queued:
            return
        self._queued = True
        QTimer.singleShot(0, self._measure)

    # -- the measurement -------------------------------------------------------
    def _page(self) -> QScrollArea | None:
        """The scrolling page this view is on, found when it is first shown."""
        if self._area is not None and isValid(self._area):
            return self._area
        widget = self._view.parentWidget()
        while widget is not None:
            if isinstance(widget, QScrollArea) and widget.widget() is not None \
                    and widget.widget().isAncestorOf(self._view):
                self._area = widget
                widget.viewport().installEventFilter(self)
                return widget
            widget = widget.parentWidget()
        return None

    def room(self) -> int:
        """The height this view may have before its page has to scroll, or 0
        when it is on no scrolling page."""
        area = self._page()
        if area is None:
            return 0
        rest = area.widget().sizeHint().height() - self._view.height()
        return max(0, area.viewport().height() - rest)

    def set_active(self, on: bool) -> None:
        """Stand down while something else sizes the view, or take over."""
        self._active = bool(on)

    def _measure(self) -> None:
        self._queued = False
        if not isValid(self._view) or not self._active:
            return
        needed = max(LEAST, int(self._needed()))
        cap = max(self._floor, self.room())
        height = min(needed, cap)
        if self._view.minimumHeight() != height \
                or self._view.maximumHeight() != height:
            self._view.setFixedHeight(height)


def fit_to_room(view: QWidget, needed: Callable[[], int],
                floor: int) -> Room:
    return Room(view, needed, floor)


def rows_height(view) -> int:
    """What a table view's header and rows take, with its frame."""
    header = view.horizontalHeader()
    top = header.height() if not header.isHidden() else 0
    return top + view.verticalHeader().length() + 2 * view.frameWidth() + 2
