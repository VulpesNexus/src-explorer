"""EXPLORE surface. A row of controls that wraps instead of squeezing — the
shell's only one.

UXRN D19: *nothing is truncated below its words* — "a layout that cannot fit
its labels overflows into a menu". Two pages hit that limit independently. A
project's page carries five verbs ("Send to Blender…", "Import from Blender…",
"Validate", "Build the mod…", "Show in source") and at 1,280 px the document
column is about 690 px wide; an asset's page carries six outcome-named ones
("Create a car from Muscle Type 1…") and exceeds the width at 1,000 px. A
``QHBoxLayout`` answers both by shrinking each button below its own
``sizeHint`` and eliding the label, which is the failure the rule forbids
(observed: *Send to Blender..*, *Show in sourc*, and *Export mesh (one-way)…*
drawn 245 px wide for 286 px of words).

So the verbs go into this layout, which lays them out left to right and starts
a new line when the next one would not fit whole. It is the classic Qt
flow-layout shape, kept to the minimum this shell needs: no spacing modes, no
right-to-left variant, and every item keeps its ``sizeHint`` width.

Wrapping was chosen over an overflow menu for these particular rows because
they are the page's *primary* verbs: hiding the third one behind a chevron at
a common window size would make the page's own subject harder to find, while a
second line costs 28 px. The overflow menu still belongs in a toolbar, where
the controls are secondary — this class is not that.

Integration note (2026-09-04): two slices wrote this layout at the same time,
in ``widgets/flow.py`` and ``widgets/flowrow.py``, with ``flow_row``'s two
arguments in **opposite orders**. That is a trap for the next caller, so there
is now one module and one signature; ``flowrow`` is gone.
"""
from __future__ import annotations

from PySide6.QtCore import QMargins, QPoint, QRect, QSize, Qt
from PySide6.QtWidgets import QLayout, QSizePolicy, QWidget


class FlowLayout(QLayout):
    """Left to right, wrapping. Every item is drawn at its ``sizeHint``, in
    the middle of its line."""

    def __init__(self, parent: QWidget | None = None, spacing: int = 8,
                 margin: int = 0) -> None:
        super().__init__(parent)
        self._items: list = []
        self._spacing = spacing
        self.setContentsMargins(QMargins(margin, margin, margin, margin))

    # -- QLayout ------------------------------------------------------------
    def addItem(self, item) -> None:                            # noqa: N802
        self._items.append(item)

    def count(self) -> int:
        return len(self._items)

    def itemAt(self, index: int):                               # noqa: N802
        return self._items[index] if 0 <= index < len(self._items) else None

    def takeAt(self, index: int):                               # noqa: N802
        if 0 <= index < len(self._items):
            return self._items.pop(index)
        return None

    def expandingDirections(self) -> Qt.Orientation:            # noqa: N802
        return Qt.Orientation(0)

    def hasHeightForWidth(self) -> bool:                        # noqa: N802
        return True

    def heightForWidth(self, width: int) -> int:                # noqa: N802
        return self._do(QRect(0, 0, width, 0), test_only=True)

    def setGeometry(self, rect: QRect) -> None:                 # noqa: N802
        super().setGeometry(rect)
        self._do(rect, test_only=False)

    def sizeHint(self) -> QSize:                                # noqa: N802
        return self.minimumSize()

    def minimumSize(self) -> QSize:                             # noqa: N802
        size = QSize()
        for item in self._items:
            size = size.expandedTo(item.minimumSize())
        margins = self.contentsMargins()
        return size + QSize(margins.left() + margins.right(),
                            margins.top() + margins.bottom())

    # -- the arrangement -----------------------------------------------------
    def _do(self, rect: QRect, test_only: bool) -> int:
        """Place the items and return the height the layout needs."""
        margins = self.contentsMargins()
        area = rect.adjusted(margins.left(), margins.top(),
                             -margins.right(), -margins.bottom())
        x, y, line_height = area.x(), area.y(), 0
        line: list = []

        def place() -> None:
            for item, left, hint in () if test_only else line:
                item.setGeometry(QRect(QPoint(
                    left, y + (line_height - hint.height()) // 2), hint))
            line.clear()
        for item in self._items:
            hint = item.sizeHint()
            next_x = x + hint.width() + self._spacing
            if next_x - self._spacing > area.right() and line_height > 0:
                place()
                x = area.x()
                y = y + line_height + self._spacing
                next_x = x + hint.width() + self._spacing
                line_height = 0
            line.append((item, x, hint))
            x = next_x
            line_height = max(line_height, hint.height())
        place()
        return y + line_height - rect.y() + margins.bottom()


class FlowBox(QWidget):
    """What holds a flow layout. The least it takes is one line, and the page
    gives it the height its lines need at the width it gets.

    Qt's own answer is the height at the *narrowest* width, with every button
    on a line of its own, and a page keeps that much room: 67 cars asked for
    2,565 px and needed 924, and scrolling down ended in an empty screen
    (2026-12-23)."""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setSizePolicy(QSizePolicy.Policy.Preferred,
                           QSizePolicy.Policy.Preferred)

    def minimumSizeHint(self) -> QSize:                         # noqa: N802
        return self.layout().minimumSize() if self.layout() is not None \
            else super().minimumSizeHint()


def flow_row(widgets, spacing: int = 8) -> QWidget:
    """A wrapping row of ready-made widgets."""
    box = FlowBox()
    layout = FlowLayout(box, spacing)
    for widget in widgets:
        layout.addWidget(widget)
    return box
