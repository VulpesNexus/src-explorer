"""EXPLORE surface. A searchable read-only viewport for the codec's structured
field values."""
from PySide6.QtCore import Qt
from PySide6.QtWidgets import QVBoxLayout, QWidget, QSizePolicy

from ...kindnames import remark
from . import caption
from .datatable import simple_table


class RecordPreview(QWidget):
    def __init__(self, record_view, tokens, parent=None, *, advanced=True):
        super().__init__(parent)
        self.setObjectName("decodedRecordPreview")
        self.setAccessibleName("The values in this file")
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 8, 0, 0)
        layout.setAlignment(Qt.AlignmentFlag.AlignTop)
        note = record_view.reason or "The values SRC reads in this file. The filter looks at every column."
        self.note = caption(note)
        self.note.setSizePolicy(QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Maximum)
        layout.addWidget(self.note)
        headers = ("Record", "Field", "Value")
        said = str if advanced else remark
        rows = [(r.path.strip("/").replace("/", " › "), said(r.field),
                 said(r.value)) for r in record_view.rows]
        if advanced:
            headers += ("Offset", "Evidence")
            rows = [row + ("" if r.offset is None else "0x%X" % r.offset,
                           r.grade)
                    for row, r in zip(rows, record_view.rows)]
        self.table = simple_table(headers, rows, tokens, filterable=True,
                                  stretch_column=2, mono=(3,), max_height=600)
        self.table.set_expandable(True)
        layout.addWidget(self.table, 1)
