"""EXPLORE surface. Where Tab goes: every control of the window, in the order
it is read.

Qt's own order is construction order, and this window builds its header, its
panes, and each page at different moments. The shell used to state an order of
its own with ``setTabOrder``, which left a page's controls, the tree's filter,
and every setting out of the ring: measured 2026-12-23, Tab reached 15 widgets
and none of them was on a page. So the order is worked out when the key is
pressed, from what is on screen then, and nothing can go stale.
"""
from __future__ import annotations

from typing import Iterator

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QScrollArea, QTabBar, QWidget


def _in_rows(widgets: list[QWidget]) -> Iterator[QWidget]:
    """Left to right, then down. A widget is on the row of the one above it
    when it starts over that one's middle."""
    row: list[QWidget] = []
    for widget in sorted(widgets, key=lambda w: (w.y(), w.x())):
        if row and widget.y() >= row[0].y() + max(1, row[0].height() // 2):
            yield from sorted(row, key=lambda w: w.x())
            row = []
        row.append(widget)
    yield from sorted(row, key=lambda w: w.x())


def reading_order(root: QWidget) -> Iterator[QWidget]:
    """``root`` and everything visible in it, each before what it holds."""
    yield root
    for child in _in_rows([c for c in root.children()
                           if c.isWidgetType() and not c.isHidden()
                           and not c.isWindow()]):
        yield from reading_order(child)


def is_stop(widget: QWidget) -> bool:
    """Whether Tab stops here. A page that only scrolls is a stop while there
    is something to scroll to, so its text can be read without a mouse."""
    if not (widget.focusPolicy() & Qt.FocusPolicy.TabFocus) \
            or widget.focusProxy() is not None or not widget.isEnabled() \
            or isinstance(widget.parent(), QTabBar):
        return False
    if isinstance(widget, QScrollArea):
        return widget.verticalScrollBar().maximum() > 0 \
            or widget.horizontalScrollBar().maximum() > 0
    return True


def stops(root: QWidget) -> list[QWidget]:
    return [w for w in reading_order(root) if is_stop(w)]


def move(root: QWidget, current: QWidget | None, forward: bool) -> bool:
    """Give the focus to the next stop after ``current``, or the one before
    it, around the end. ``False`` when there is none."""
    order = list(reading_order(root))
    at = next((i for i, w in enumerate(order) if w is current), -1)
    if at < 0 and not forward:
        at = 0
    ring = order[at + 1:] + order[:at] if forward \
        else order[:at][::-1] + order[at + 1:][::-1]
    to = next((w for w in ring if is_stop(w)), None)
    if to is None:
        return False
    to.setFocus(Qt.FocusReason.TabFocusReason if forward
                else Qt.FocusReason.BacktabFocusReason)
    around = to.parentWidget()
    while around is not None and around is not root:
        if isinstance(around, QScrollArea):
            around.ensureWidgetVisible(to)
        around = around.parentWidget()
    return True
