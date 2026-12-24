"""EXPLORE surface. The developer log as a table, with a category filter.

``core.devlog`` is the record every diagnosis, refusal, and identification
already writes to — the Explorer has had it all along, behind a menu item that
opens a separate window. BRIEF 55 puts it back where a person looks when
something went wrong: inside Diagnostics, filterable, beside the bundle that
would carry it to a bug report.

Two facts shape this module:

* **A subscriber is called on the logging thread** (ADAPTER_NOTES 1), so live
  records arrive through ``tasks_inspect.log_subscribe(worker.post)`` → the
  worker's queue → ``Bridge.logged`` on the UI thread. Nothing here touches a
  Qt object from a background thread, and nothing here subscribes directly.
* **A record is the backend's sentence.** ``log_format`` is what the current
  Explorer's own log window writes; it is used verbatim for copy and save so
  two places cannot disagree about what a record says (UXRN D22).
"""
from __future__ import annotations

import time
from typing import Any, Sequence

from PySide6.QtCore import QAbstractTableModel, QModelIndex, Qt

#: Columns, in the order the current log window prints them.
HEADERS: tuple[str, ...] = ("When", "Category", "Message")

#: Shown in the category filter for "no filter at all".
ALL_CATEGORIES = "All categories"


class LogTableModel(QAbstractTableModel):
    """Every ``LogRecord`` the adapter has, filtered by category and text.

    The model keeps the whole list and publishes a filtered view, rather than
    holding a proxy: the log is a few hundred rows at most (0 at start, one per
    identification afterwards, observed), and one object that owns both lists
    is easier to reason about than a chain of proxies for a table this small.
    """

    def __init__(self, records: Sequence[Any] = (), parent=None) -> None:
        super().__init__(parent)
        self._all: list[Any] = list(records)
        self._rows: list[Any] = list(records)
        self._category = ""
        self._query = ""

    # -- Qt ------------------------------------------------------------------
    def rowCount(self, parent=QModelIndex()) -> int:            # noqa: N802
        return 0 if parent.isValid() else len(self._rows)

    def columnCount(self, parent=QModelIndex()) -> int:         # noqa: N802
        return 0 if parent.isValid() else len(HEADERS)

    def data(self, index: QModelIndex, role=Qt.ItemDataRole.DisplayRole):
        if not index.isValid():
            return None
        record = self._rows[index.row()]
        if role == Qt.ItemDataRole.DisplayRole:
            column = index.column()
            if column == 0:
                return time.strftime("%H:%M:%S", time.localtime(record.when))
            if column == 1:
                return record.category
            return record.message
        if role == Qt.ItemDataRole.ToolTipRole:
            return record.detail or record.message
        return None

    def headerData(self, section, orientation,                  # noqa: N802
                   role=Qt.ItemDataRole.DisplayRole):
        if role != Qt.ItemDataRole.DisplayRole or \
                orientation != Qt.Orientation.Horizontal:
            return None
        return HEADERS[section]

    # -- content -------------------------------------------------------------
    def append(self, record: Any) -> None:
        """One live record, already marshaled to the UI thread by the bridge."""
        self._all.append(record)
        if not self._keeps(record):
            return
        row = len(self._rows)
        self.beginInsertRows(QModelIndex(), row, row)
        self._rows.append(record)
        self.endInsertRows()

    def set_records(self, records: Sequence[Any]) -> None:
        self.beginResetModel()
        self._all = list(records)
        self._refilter()
        self.endResetModel()

    def set_filter(self, category: str = "", query: str = "") -> None:
        self.beginResetModel()
        self._category = "" if category in ("", ALL_CATEGORIES) else category
        self._query = (query or "").strip().lower()
        self._refilter()
        self.endResetModel()

    def _refilter(self) -> None:
        self._rows = [r for r in self._all if self._keeps(r)]

    def _keeps(self, record: Any) -> bool:
        if self._category and record.category != self._category:
            return False
        if self._query and self._query not in \
                ("%s %s %s" % (record.category, record.message,
                               record.detail)).lower():
            return False
        return True

    # -- reading -------------------------------------------------------------
    @property
    def total(self) -> int:
        return len(self._all)

    @property
    def shown(self) -> int:
        return len(self._rows)

    def record_at(self, row: int) -> Any:
        return self._rows[row]

    def categories_present(self) -> tuple[str, ...]:
        """Only the categories this log actually has rows for — a filter that
        offers thirteen choices and matches two is a filter that wastes a
        click (UXRN D19)."""
        seen: list[str] = []
        for record in self._all:
            if record.category not in seen:
                seen.append(record.category)
        return tuple(seen)
