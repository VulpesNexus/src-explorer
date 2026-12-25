"""EXPLORE surface. A row of controls that wraps instead of squeezing.

Lives beside the viewport rather than in it because two rows needed it on
2026-09-12: the viewport toolbar (eight controls, 1,057 px of minimum
width in a 992 px column) and the texture panel's three verbs (745 px in
the 715 px column a 1,000 px window leaves). ``view3d`` must stay usable
without the shell, so this module imports Qt and nothing of ``app``;
``app`` imports it the way it imports the viewport.
"""
from PySide6.QtCore import QPoint, QRect, QSize, Qt
from PySide6.QtWidgets import QLayout

__all__ = ["FlowLayout"]


def _is_gap(item) -> bool:
    """The line between two groups (``controls.gap``)."""
    widget = item.widget()
    return widget is not None and widget.objectName() == "viewToolGap"


class FlowLayout(QLayout):
    """A row of controls that **wraps** instead of squeezing.

    MEASURED (2026-09-12, offscreen, the car document): the eight controls of
    ``Viewport._toolbar`` asked for 1,057 px of minimum width. The
    document slot is a ``QScrollArea`` whose body is capped at
    ``app/documents/base.READING_WIDTH`` = 1,040 px and whose margins take 48
    of that, so the widest column this product allows is 992 px -- 65 px
    short at *every* window width, 1,440 px included. A ``QHBoxLayout`` under
    its minimum squeezes items toward an equal share, and the result was four
    controls drawn 90 px wide over 104-182 px of text: *Frame all*, *Frame
    selected*, *Show all* and *Mark detachable*, truncated on every car
    anybody has ever opened.

    So the bar wraps onto a second row when the words do not fit on one.
    Nothing is renamed, nothing is demoted to an icon with its word in a
    tooltip, and every control keeps the type and the text the rest of the
    suite finds it by -- which is the whole reason this is a layout fix and
    not a relabelling one.

    :meth:`minimumSize` is the **widest single item**, not the sum: that is
    what stops the bar from demanding more than the column it lives in, and
    it is the property the old ``QHBoxLayout`` did not have.
    """

    def __init__(self, parent=None, spacing: int = 6) -> None:
        super().__init__(parent)
        self._items: list = []
        self.setSpacing(spacing)
        self.setContentsMargins(0, 0, 0, 0)

    # -- the QLayout contract ----------------------------------------------
    def addItem(self, item) -> None:                            # noqa: N802
        self._items.append(item)

    def count(self) -> int:
        return len(self._items)

    def itemAt(self, index: int):                               # noqa: N802
        if 0 <= index < len(self._items):
            return self._items[index]
        return None

    def takeAt(self, index: int):                               # noqa: N802
        if 0 <= index < len(self._items):
            return self._items.pop(index)
        return None

    def expandingDirections(self):                              # noqa: N802
        return Qt.Orientation(0)

    def hasHeightForWidth(self) -> bool:                        # noqa: N802
        return True

    def heightForWidth(self, width: int) -> int:                # noqa: N802
        return self._place(QRect(0, 0, width, 0), measure=True)

    def unfolded_height(self, width: int) -> int:
        """The height with every control that can be folded away (its property
        ``folded`` says yes or no) on the bar."""
        return self._place(QRect(0, 0, width, 0), measure=True, folded=True)

    def setGeometry(self, rect) -> None:                        # noqa: N802
        super().setGeometry(rect)
        self._place(rect, measure=False)

    def sizeHint(self) -> QSize:                                # noqa: N802
        return self.minimumSize()

    def minimumSize(self) -> QSize:                             # noqa: N802
        size = QSize(0, 0)
        for item in self._items:
            if _hidden(item):
                continue
            size = size.expandedTo(item.minimumSize())
        margins = self.contentsMargins()
        return size + QSize(margins.left() + margins.right(),
                            margins.top() + margins.bottom())

    # -- the flow ----------------------------------------------------------
    def _place(self, rect, measure: bool, folded: bool = False) -> int:
        """Lay the items out left to right, wrapping; return the height.

        ``measure`` is :meth:`heightForWidth` asking what the height *would*
        be, so nothing is moved -- Qt calls it before it has decided the
        geometry, and a version that moved widgets there would fight itself.
        """
        margins = self.contentsMargins()
        area = rect.adjusted(margins.left(), margins.top(),
                             -margins.right(), -margins.bottom())
        x, y, tallest = area.x(), area.y(), 0
        gap = self.spacing()
        row = []
        def place_row():
            if not measure:
                while row and _is_gap(row[-1][0]):     # nothing to part here
                    row.pop()[0].setGeometry(QRect())
                for item, left, hint in row:
                    item.setGeometry(QRect(QPoint(left, y + (tallest - hint.height()) // 2), hint))
        for item in self._items:
            hint = item.sizeHint()
            if _hidden(item):
                if not folded or item.widget().property("folded") is None:
                    continue
                hint = item.widget().sizeHint()     # the item's own is empty
            if tallest and x + hint.width() > area.right() + 1:
                place_row()
                row = []
                x = area.x()
                y += tallest + gap
                tallest = 0
            row.append((item, x, hint))
            x += hint.width() + gap
            tallest = max(tallest, hint.height())
        place_row()
        return y + tallest - rect.y() + margins.bottom()


def _hidden(item) -> bool:
    """A control the scene does not have is not given a place in the row.

    ``Show all`` is hidden until a file carries roles, and a flow layout that
    counted it would leave a hole where it will be.
    """
    widget = item.widget()
    return widget is not None and widget.isHidden()
