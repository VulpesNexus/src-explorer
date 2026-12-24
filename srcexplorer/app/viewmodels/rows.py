"""EXPLORE surface. One table model for every table in the slice, and the copy
rule.

Why one model instead of six: the tables in slice D — evidence claims, the
formats registry, the codec registry, metadata fields, materials, waves, the
developer log — differ only in their headers and their alignment. A model per
table would be six places for the same sorting, copying, and empty-state bug
(BRIEF 52 asks for sorting, filter, selection, copy, resizable columns, and an
empty state on *tables*, not on each table's own reimplementation).

The rows arrive as tuples of strings the caller already composed from adapter
values. This module never formats a number into prose and never maps a word.
"""
from __future__ import annotations

from typing import Iterable, Sequence

from PySide6.QtCore import QAbstractTableModel, QModelIndex, Qt

#: Column alignments the tables share: a number reads right, prose reads left.
RIGHT = Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter
LEFT = Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter


class TableModel(QAbstractTableModel):
    """Rows of strings under fixed headers.

    ``mono`` names the columns drawn in the code step (offsets, ids, digests);
    ``numeric`` the ones aligned right. Both are the caller's declaration --
    a model cannot tell an offset from a label by looking at it, and guessing
    would put a car's name in a monospace column the first time one began with
    ``0x``.
    """

    def __init__(self, headers: Sequence[str],
                 rows: Iterable[Sequence[str]] = (),
                 mono: Sequence[int] = (), numeric: Sequence[int] = (),
                 parent=None) -> None:
        super().__init__(parent)
        self._headers = list(headers)
        self._rows = [tuple(str(c) for c in row) for row in rows]
        self._mono = set(mono)
        self._numeric = set(numeric)

    # -- Qt ------------------------------------------------------------------
    def rowCount(self, parent=QModelIndex()) -> int:            # noqa: N802
        return 0 if parent.isValid() else len(self._rows)

    def columnCount(self, parent=QModelIndex()) -> int:         # noqa: N802
        return 0 if parent.isValid() else len(self._headers)

    def data(self, index: QModelIndex, role=Qt.ItemDataRole.DisplayRole):
        if not index.isValid():
            return None
        row = self._rows[index.row()]
        column = index.column()
        value = row[column] if column < len(row) else ""
        if role in (Qt.ItemDataRole.DisplayRole, Qt.ItemDataRole.EditRole):
            return value
        if role == Qt.ItemDataRole.ToolTipRole and value:
            return value
        if role == Qt.ItemDataRole.TextAlignmentRole:
            return int(RIGHT if column in self._numeric else LEFT)
        if role == Qt.ItemDataRole.FontRole and column in self._mono:
            from PySide6.QtGui import (QFontDatabase,           # noqa: PLC0415
                                       QGuiApplication)
            font = QFontDatabase.systemFont(
                QFontDatabase.SystemFont.FixedFont)
            size = QGuiApplication.font().pixelSize()
            if size > 0:                # it follows the text size, too
                font.setPixelSize(size)
            return font
        return None

    def headerData(self, section: int, orientation,             # noqa: N802
                   role=Qt.ItemDataRole.DisplayRole):
        if role != Qt.ItemDataRole.DisplayRole:
            return None
        if orientation == Qt.Orientation.Horizontal:
            return self._headers[section] if section < len(self._headers) \
                else ""
        return section + 1

    # -- reading -------------------------------------------------------------
    @property
    def headers(self) -> list[str]:
        return list(self._headers)

    def row(self, index: int) -> tuple[str, ...]:
        return self._rows[index] if 0 <= index < len(self._rows) else ()

    def set_rows(self, rows: Iterable[Sequence[str]]) -> None:
        """Replace the contents. Used when enrichment lands and a table that
        said *not checked* can now say what it found (UXRN D10)."""
        self.beginResetModel()
        self._rows = [tuple(str(c) for c in row) for row in rows]
        self.endResetModel()


def column_text(model: TableModel, column: int) -> list[str]:
    """Every value in one column, in row order. For tests and filters."""
    return [model.row(i)[column] if column < len(model.row(i)) else ""
            for i in range(model.rowCount())]


def rows_as_text(model: TableModel, rows: Iterable[int] = ()) -> str:
    """The selected rows as tab-separated text, headers first — what *Copy*
    puts on the clipboard (BRIEF 52). Tab-separated because that is what a
    spreadsheet and a text editor both accept without a dialog."""
    wanted = list(rows) if rows else list(range(model.rowCount()))
    lines = ["\t".join(model.headers)]
    lines.extend("\t".join(model.row(i)) for i in wanted)
    return "\n".join(lines)
