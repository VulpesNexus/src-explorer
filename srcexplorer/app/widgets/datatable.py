"""EXPLORE surface. One table, everywhere a table is needed: sortable,
filterable, copyable.

BRIEF 52 asks tables to have sorting, a filter, selection, copy, resizable
columns, and an empty state, and it asks that no decorative card replace one.
Slice D draws seven tables (issues, evidence, spans, metadata, materials,
waves, formats, log) and each one gets those properties from here rather than
from its own copy.

The filter is a plain substring over every column, because the alternative --
a column chooser plus operators — is a query builder, and a person scanning a
221-row member list wants to type "glass" and see three rows.
"""
from __future__ import annotations

from typing import Callable, Sequence

from PySide6.QtCore import QSortFilterProxyModel, Qt, QTimer, QEvent
from PySide6.QtGui import QGuiApplication, QKeySequence
from PySide6.QtWidgets import (QAbstractItemView, QHBoxLayout, QHeaderView,
                               QLabel, QLineEdit, QTableView, QVBoxLayout,
                               QWidget, QSizePolicy)

from ...theme.tokens import Tokens
from ...words import counted
from ..viewmodels.rows import TableModel, rows_as_text
from .basic import caption, secondary, text
from .room import fit_to_room

#: A table taller than this scrolls instead of pushing the page's own
#: sections below the fold at 720 px (UXRN D19).
MAX_HEIGHT = 320

#: How a table and its filter are announced.
#:
#: Neither carries text of its own -- measured: ``QTableView()`` and a
#: ``QLineEdit`` with a placeholder both report ``accessibleName() == ""``,
#: and a placeholder is not a name -- so without these a person using a
#: screen reader meets seven tables on one page and is told "table" seven
#: times. The columns are what tells them apart, they are the model's own
#: words, and they are already on screen, so nothing here is invented.
TABLE_NAME = "Table: %s"
FILTER_NAME = "Filter this table (%s)"

#: When the model names none of its columns.
UNNAMED_TABLE = "Table"
UNNAMED_FILTER = "Filter this table"


def column_names(model) -> str:
    """The model's own column headings, as one phrase."""
    heads = []
    for column in range(model.columnCount()):
        head = model.headerData(column, Qt.Orientation.Horizontal,
                                Qt.ItemDataRole.DisplayRole)
        if head:
            heads.append(str(head))
    return ", ".join(heads)


#: The label the copy binding is filed under in ``menus.BINDINGS``.
COPY = "Copy"


def copy_key() -> QKeySequence:
    """The key the binding table says this table copies on.

    ``app.menus`` is imported inside the function because it imports
    ``app.documents``, which imports this package: at module scope the three
    would close an import cycle. ``menus.key_for`` raises on a label the
    table does not carry, which is the behaviour wanted -- a copy key that
    stopped being declared should be loud.
    """
    from ..menus import key_for                                 # noqa: PLC0415
    return QKeySequence(key_for(COPY))


class DataTable(QWidget):
    """A table with an optional filter box, an empty state, and Copy.

    ``empty`` is the sentence shown when the model has no rows — the surface's
    own words, one sentence, no banner (UXRN D8). It is drawn *instead of* the
    table so an empty grid with headers never reads as "something failed".
    """

    def __init__(self, model: TableModel, tokens: Tokens, *,
                 empty: str = "Nothing here.", filterable: bool = False,
                 filter_hint: str = "Filter…", max_height: int = MAX_HEIGHT,
                 stretch_column: int = 1, lead_width: int = 0,
                 parent=None) -> None:
        super().__init__(parent)
        self.tokens = tokens
        self.model = model
        self._expanded = False
        self._room = None
        self._rows_need = 0
        self._fitting = False
        self._manual_widths = {}
        self._stretch_column = stretch_column
        #: What the stretch column gets before the others share what is left:
        #: a list whose names matter most scrolls sideways sooner than cut them.
        self._lead_width = lead_width
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Maximum)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(tokens.spacing.xs)
        lay.setAlignment(Qt.AlignmentFlag.AlignTop)
        self.filter_edit: QLineEdit | None = None
        self.count_label: QLabel | None = None
        columns = column_names(model)
        if filterable:
            row = QWidget()
            row.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
            rlay = QHBoxLayout(row)
            rlay.setContentsMargins(0, 0, 0, 0)
            rlay.setSpacing(tokens.spacing.sm)
            self.filter_edit = QLineEdit()
            self.filter_edit.setProperty("draftExclude", True)
            self.filter_edit.setAccessibleName(
                FILTER_NAME % columns if columns else UNNAMED_FILTER)
            self.filter_edit.setPlaceholderText(filter_hint)
            self.filter_edit.setClearButtonEnabled(True)
            self.filter_edit.setMaximumWidth(280)
            rlay.addWidget(self.filter_edit)
            self.count_label = secondary("")
            rlay.addWidget(self.count_label, 1)
            lay.addWidget(row)
        self.proxy = QSortFilterProxyModel(self)
        self.proxy.setSourceModel(model)
        self.proxy.setFilterKeyColumn(-1)
        self.proxy.setFilterCaseSensitivity(Qt.CaseSensitivity.CaseInsensitive)
        self.view = QTableView()
        # Tab leaves the table. It went through every cell of it, and the
        # arrow keys do that.
        self.view.setTabKeyNavigation(False)
        self.view.setAccessibleName(
            TABLE_NAME % columns if columns else UNNAMED_TABLE)
        self.view.setModel(self.proxy)
        self.view.setSortingEnabled(True)
        # Sortable, but **not sorted**: the rows arrive in an order the
        # backend chose (issues worst first, spans in file order, the formats
        # registry in its own order) and a view that re-sorts on load
        # overrules a rule it does not own. Clicking a header is the user's
        # decision and still works.
        self.view.horizontalHeader().setSortIndicator(
            -1, Qt.SortOrder.AscendingOrder)
        self.proxy.sort(-1)
        self.view.setAlternatingRowColors(True)
        self.view.setSelectionBehavior(
            QAbstractItemView.SelectionBehavior.SelectRows)
        self.view.setEditTriggers(
            QAbstractItemView.EditTrigger.NoEditTriggers)
        self.view.setWordWrap(False)
        self.view.setSelectionMode(QAbstractItemView.SelectionMode.ExtendedSelection)
        self.view.verticalHeader().setVisible(False)
        self.view.verticalHeader().setDefaultSectionSize(tokens.row_height)
        header = self.view.horizontalHeader()
        header.setSectionResizeMode(QHeaderView.ResizeMode.Interactive)
        header.setStretchLastSection(False)
        header.setHighlightSections(False)
        header.sectionResized.connect(self._column_resized)
        self.view.viewport().installEventFilter(self)
        self._max_height = max_height
        self.view.setMaximumHeight(max_height)
        lay.addWidget(self.view, 1)
        self._empty = empty
        self.empty_label = caption(empty)
        self.empty_label.setWordWrap(True)
        self.empty_label.setSizePolicy(QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Maximum)
        lay.addWidget(self.empty_label)
        self.row_detail = text("", wrap=True)
        self.row_detail.setSizePolicy(QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Maximum)
        self.row_detail.setWordWrap(True)
        self.row_detail.setTextFormat(Qt.TextFormat.PlainText)
        self.row_detail.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        self.row_detail.setAccessibleName("Selected row details")
        self.row_detail.setContentsMargins(8, 8, 8, 8)
        self.row_detail.hide()
        lay.addWidget(self.row_detail)
        self.view.selectionModel().currentRowChanged.connect(self._show_row_detail)
        if self.filter_edit is not None:
            self.filter_edit.textChanged.connect(self._filter_changed)
        self._sync()

    def set_expandable(self, enabled=True):
        """Let a primary table use available task height, without padding short lists."""
        self._expanded = enabled
        self._sync()

    def _column_resized(self, index, old, new):
        if not self._fitting and self.isVisible():
            self._manual_widths[index] = new

    def eventFilter(self, obj, event):
        if obj is self.view.viewport() and event.type() in (QEvent.Type.Resize, QEvent.Type.Show):
            QTimer.singleShot(0, self.fit_columns)
        return super().eventFilter(obj, event)

    def fit_columns(self):
        """Satisfy readable short columns, then share room between long columns."""
        from shiboken6 import isValid
        if not isValid(self) or not isValid(self.view):
            return
        if self._fitting:
            return
        count = self.model.columnCount()
        if not count:
            return
        metrics = self.view.fontMetrics()
        natural = []
        floors = []
        for column in range(count):
            head = str(self.model.headerData(column, Qt.Orientation.Horizontal) or "")
            floor = min(220, max(48, metrics.horizontalAdvance(head) + 28))
            values = [str(self.proxy.index(row, column).data() or "").split("\n")[0][:500]
                      for row in range(min(600, self.proxy.rowCount()))]
            width = max([floor] + [metrics.horizontalAdvance(value) + 20 for value in values])
            natural.append(min(2400, width))
            floors.append(floor)
        available = max(1, self.view.viewport().width())
        widths = [self._manual_widths.get(i, min(natural[i], max(floors[i], 130)))
                  for i in range(count)]
        # Short, finite metadata should not be truncated to fund an already
        # readable narrative column. Manual choices remain authoritative.
        for i in range(count):
            if i not in self._manual_widths and natural[i] <= 280:
                widths[i] = natural[i]
            elif i == self._stretch_column and i not in self._manual_widths:
                widths[i] = max(widths[i], min(natural[i], self._lead_width))
        remaining = available - sum(widths)
        hungry = [i for i in range(count) if i not in self._manual_widths and widths[i] < natural[i]]
        if remaining > 0 and hungry:
            need = sum(natural[i] - widths[i] for i in hungry)
            grant = min(remaining, need)
            for i in hungry:
                widths[i] += int(grant * (natural[i] - widths[i]) / need)
            remaining = available - sum(widths)
        if remaining > 0:
            target = self._stretch_column if 0 <= self._stretch_column < count else count - 1
            if target not in self._manual_widths:
                widths[target] += remaining
        self._fitting = True
        try:
            for i, width in enumerate(widths):
                self.view.horizontalHeader().resizeSection(i, width)
        finally:
            self._fitting = False

    # -- behavior ------------------------------------------------------------
    def _show_row_detail(self, current, previous=None):
        values = [str(current.siblingAtColumn(i).data() or "")
                  for i in range(self.model.columnCount())] if current.isValid() else []
        long_values = [(str(self.model.headerData(i, Qt.Orientation.Horizontal) or ""), value)
                       for i, value in enumerate(values) if len(value) > 120 or "\n" in value]
        self.row_detail.setText("\n\n".join(label + ": " + value for label, value in long_values))
        self.row_detail.setVisible(bool(long_values))

    def _filter_changed(self, text: str) -> None:
        self.proxy.setFilterFixedString(text)
        self._sync()

    def _sync(self) -> None:
        rows = self.model.rowCount()
        shown = self.proxy.rowCount()
        self.view.setVisible(bool(rows))
        self.empty_label.setVisible(not rows)
        # The sentence exists only while it is true: a page's text read in
        # full (a journey driver, a screen reader) said "No materials were
        # resolved." beside the rows it had resolved (2026-12-11).
        self.empty_label.setText(self._empty if not rows else "")
        if self.count_label is not None:
            self.count_label.setText(
                "%d of %d shown" % (shown, rows) if shown != rows
                else counted(rows, "row"))
        if rows:
            header = self.view.horizontalHeader()
            # A two-row table in a 320-px box is 280 px of nothing, and empty
            # space reads as "still loading" (UXRN D8). So the view is as tall
            # as its rows until it reaches the cap, and only then scrolls.
            needed = (header.height()
                      + shown * self.view.verticalHeader().defaultSectionSize()
                      + 2 * self.view.frameWidth() + 2)
            if self._expanded and needed > self._max_height:
                # The page gives an expanded table its height (``Page.finish``);
                # the room helper stands down so the two do not both set it.
                if self._room is not None:
                    self._room.set_active(False)
                self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)
                self.view.setMinimumHeight(min(180, self._max_height))
                self.view.setMaximumHeight(16777215)
                self.setMaximumHeight(needed + (50 if self.filter_edit else 0))
            else:
                self._rows_need = needed
                self.view.setFixedHeight(min(self._max_height, max(needed, 60)))
                self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Maximum)
                # The cap is where the table stops when its page is full. On
                # a page with room left, it takes the room before it scrolls.
                if needed > self._max_height:
                    if self._room is None:
                        self._room = fit_to_room(
                            self.view, lambda: self._rows_need,
                            self._max_height)
                    self._room.set_active(True)
                    self._room.refresh()
                elif self._room is not None:
                    self._room.set_active(False)
            self.fit_columns()

    def refresh(self) -> None:
        """Redraw after the model's rows were replaced (enrichment landing)."""
        self._sync()

    def selected_rows(self) -> list[int]:
        return sorted({self.proxy.mapToSource(i).row()
                       for i in self.view.selectionModel().selectedRows()})

    def copy_selection(self) -> str:
        """Selected rows (or all of them) as tab-separated text, on the
        clipboard. Returns what was copied, for a test to assert."""
        text = rows_as_text(self.model, self.selected_rows())
        QGuiApplication.clipboard().setText(text)
        return text

    def keyPressEvent(self, event) -> None:                     # noqa: N802
        """*Copy*, from Qt's own binding **and** from the declared one.

        Both, and not one, because the two answer different questions and the
        product needs both to be true. ``StandardKey.Copy`` is what a person
        on this platform expects and what every other text control here
        obeys; ``menus.BINDINGS`` is the one place a key this product binds is
        written down, and a table that copied on a key nobody had written
        down is how a third of this product's keys came to be undocumented
        (register row **C-4**). They agree today -- measured:
        ``QKeySequence(StandardKey.Copy).toString()`` is ``Ctrl+C`` on this
        platform, which is the row's value -- and
        ``test_window_state`` asserts that agreement rather than assuming it.

        One key, one command: both routes call :meth:`copy_selection`, which
        is the single owner. This is not a second wiring.
        """
        pressed = QKeySequence(event.keyCombination())
        if (event.matches(QKeySequence.StandardKey.Copy)
                or pressed == copy_key()):
            self.copy_selection()
            return
        super().keyPressEvent(event)

    def on_row_activated(self, callback: Callable[[int], None]) -> None:
        """Call ``callback(source_row)`` when a row is chosen. Used by the
        wave list (play) and the spans table (go to the offset)."""
        self.view.selectionModel().selectionChanged.connect(
            lambda *_: self._emit_current(callback))
        self.view.doubleClicked.connect(
            lambda index: callback(self.proxy.mapToSource(index).row()))

    def _emit_current(self, callback: Callable[[int], None]) -> None:
        rows = self.selected_rows()
        if rows:
            callback(rows[0])

    def select_source_row(self, row: int) -> None:
        """Select one row by its model row — how a sync moves this table."""
        if not 0 <= row < self.model.rowCount():
            return
        index = self.proxy.mapFromSource(self.model.index(row, 0))
        if index.isValid():
            self.view.selectRow(index.row())
            self.view.scrollTo(index,
                               QAbstractItemView.ScrollHint.PositionAtCenter)


def simple_table(headers: Sequence[str], rows: Sequence[Sequence[str]],
                 tokens: Tokens, *, empty: str = "Nothing here.",
                 mono: Sequence[int] = (), numeric: Sequence[int] = (),
                 filterable: bool = False, stretch_column: int = 1,
                 max_height: int = MAX_HEIGHT) -> DataTable:
    """A table from plain rows, for the surfaces that have no view model of
    their own (metadata, materials, provenance)."""
    model = TableModel(headers, rows, mono=mono, numeric=numeric)
    return DataTable(model, tokens, empty=empty, filterable=filterable,
                     stretch_column=stretch_column, max_height=max_height)
