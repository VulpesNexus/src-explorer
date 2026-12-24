"""EXPLORE surface. The bytes, beside the outline, synchronized both ways.

ARCHITECTURE 8 asks for "outline ↔ hex synchronized both ways" and BRIEF 86
for the raw span map under Advanced. This widget is the hex half:

* it draws **one window** of the file at a time (``HEX_WINDOW`` bytes) rather
  than the whole blob, because a 434 KB car is 27,136 lines and a
  ``QPlainTextEdit`` holding a 62 MB world is a hung window; its scroll bar
  covers the **whole file**, and the window follows it;
* it highlights the span the outline selected, so *Follow the outline* is a
  visible move rather than a claim;
* it reports the offset under the caret, so clicking in the bytes selects the
  outline node that owns them.

The bytes themselves always come through the adapter
(``tasks_preview.read_bytes``) — the widget never opens a file and never holds
a backend object. It is given a reader callable, which is what lets a test
drive it with a fixed buffer.
"""
from __future__ import annotations

from typing import Callable

from PySide6.QtCore import QEvent, Qt, Signal
from PySide6.QtGui import QColor, QFontDatabase, QTextCharFormat, QTextCursor
from PySide6.QtWidgets import (QCheckBox, QHBoxLayout, QLabel,
                               QPlainTextEdit, QScrollBar, QSpinBox,
                               QTextEdit, QVBoxLayout, QWidget)

from ...theme.tokens import Tokens
from .basic import button, caption, secondary
from .flow import FlowBox, FlowLayout

#: Bytes per drawn row. Sixteen is the convention every hex tool uses and the
#: one an offset arithmetic in the head does; at 1280 px it fits with the
#: ASCII column beside it.
PER_ROW = 16

#: How many bytes one window holds. 4 KiB is 256 rows — enough to scroll
#: inside without a fetch, small enough to rebuild in a frame.
WINDOW = 4096

#: Bytes drawn as a middle dot. A period would be indistinguishable from a
#: real '.' in the ASCII column.
DOT = "·"


def _ascii(chunk: bytes) -> str:
    return "".join(chr(b) if 32 <= b < 127 else DOT for b in chunk)


def dump(data: bytes, base: int = 0, per_row: int = PER_ROW) -> str:
    """``00000000  42 47 56 00 …   BGV·`` — the classic three columns."""
    lines = []
    for i in range(0, len(data), per_row):
        chunk = data[i:i + per_row]
        hexed = " ".join("%02X" % b for b in chunk)
        lines.append("%08X  %-*s  %s" % (base + i, per_row * 3 - 1, hexed,
                                         _ascii(chunk)))
    return "\n".join(lines)


class HexView(QWidget):
    """One window of bytes, with *Go to offset…* and a highlighted span."""

    #: The caret moved to a byte: (absolute offset).
    offsetPicked = Signal(int)

    def __init__(self, tokens: Tokens, reader: Callable[[int, int], bytes],
                 total: int = 0, parent=None, *, outline: bool = True) -> None:
        """``outline=False`` for a file with no outline beside it to follow."""
        super().__init__(parent)
        self.tokens = tokens
        self._reader = reader
        self._total = int(total)
        self._base = 0
        self._span: tuple[int, int] | None = None
        #: True while this widget is moving its own caret, so a programmatic
        #: move never reports itself back as a user's click.
        self._syncing = False
        #: True while the bar and the text are being set to agree.
        self._moving = False
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(tokens.spacing.xs)

        # A row that wraps: beside each other, the range the window shows was
        # one word wide in a small window (2026-12-23).
        bar = FlowBox()
        blay = FlowLayout(bar, tokens.spacing.sm)
        blay.addWidget(QLabel("Go to offset"))
        self.offset_box = QSpinBox()
        self.offset_box.setAccessibleName("Go to offset")
        self.offset_box.lineEdit().setAccessibleName("Go to offset")
        self.offset_box.setRange(0, self._last_offset())
        self.offset_box.setSingleStep(PER_ROW)
        self.offset_box.setDisplayIntegerBase(16)
        self.offset_box.setPrefix("0x")
        self.offset_box.setAccelerated(True)
        self.offset_box.setToolTip("A byte offset in hexadecimal. The window "
                                   "moves to the row that holds it.")
        blay.addWidget(self.offset_box)
        self.go_button = button("Go", self._go_pressed, tokens=tokens)
        blay.addWidget(self.go_button)
        # A checkable *quiet* button has no box and no border, so it read as
        # a label rather than as the two-state control it is (`13`;
        # PHASE3_CRITIQUE 4.2). A two-state control that looks like a label is
        # a control nobody finds: the shell already spells this shape as a
        # check box everywhere else (*Advanced*, *Inspector*, *Problems only*).
        self.follow_button = QCheckBox("Follow the outline")
        self.follow_button.setChecked(True)
        self.follow_button.setToolTip(
            "While this is on, selecting a part above moves the bytes to it, "
            "and clicking in the bytes selects the part that owns them.")
        self.follow_button.setVisible(outline)
        blay.addWidget(self.follow_button)
        self.where = secondary("")
        self.where.setWordWrap(False)
        blay.addWidget(self.where)
        lay.addWidget(bar)

        self.text = QPlainTextEdit()
        self.text.setAccessibleName("Bytes")
        self.text.setReadOnly(True)
        self.text.setLineWrapMode(QPlainTextEdit.LineWrapMode.NoWrap)
        self.text.setFont(QFontDatabase.systemFont(
            QFontDatabase.SystemFont.FixedFont))
        self.text.setMinimumHeight(120)
        self.text.setMaximumHeight(320)
        self.text.setTabChangesFocus(True)
        self.text.setVerticalScrollBarPolicy(
            Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.text.cursorPositionChanged.connect(self._caret_moved)
        self.text.verticalScrollBar().valueChanged.connect(self._inner_moved)
        self.text.installEventFilter(self)
        self.text.viewport().installEventFilter(self)
        #: Rows of the whole file; its value is the first row on screen.
        self.bar = QScrollBar(Qt.Orientation.Vertical)
        self.bar.setAccessibleName("Position in the file")
        self.bar.valueChanged.connect(self._bar_moved)
        #: What a page stretches: the bytes and their scroll bar.
        self.body = QWidget()
        body = QHBoxLayout(self.body)
        body.setContentsMargins(0, 0, 0, 0)
        body.setSpacing(0)
        body.addWidget(self.text, 1)
        body.addWidget(self.bar)
        lay.addWidget(self.body)
        self.note = caption("")
        self.note.setWordWrap(True)
        lay.addWidget(self.note)
        self.show_window(0)

    # -- content -------------------------------------------------------------
    def set_source(self, reader: Callable[[int, int], bytes], total: int
                   ) -> None:
        self._reader = reader
        self._total = int(total)
        self.offset_box.setRange(0, self._last_offset())
        self._span = None
        self.show_window(0)

    def show_window(self, base: int) -> None:
        """Draw the window that starts at ``base`` (rounded to a row)."""
        base = max(0, min(int(base), max(0, self._total - 1)))
        self._base = base - (base % PER_ROW)
        data = self._reader(self._base, WINDOW) if self._reader else b""
        self._moving = True
        try:
            self.text.setPlainText(dump(data, self._base))
        finally:
            self._moving = False
        self._sync_bar()
        end = self._base + len(data)
        self.where.setText("0x%X – 0x%X of %s bytes"
                           % (self._base, max(self._base, end - 1),
                              f"{self._total:,}"))
        if self._span is not None:
            self._paint_span()

    def show_span(self, offset: int | None, size: int | None,
                  label: str = "") -> None:
        """Move to a span and highlight it — the outline → hex direction."""
        if offset is None:
            self._span = None
            self.note.setText("")
            return
        self._span = (int(offset), int(size or 1))
        if not (self._base <= offset < self._base + WINDOW):
            self.show_window(offset)
        else:
            self._paint_span()
        self.note.setText(
            "%s· 0x%X, %s bytes" % (label + " " if label else "", offset,
                                    f"{size:,}" if size else "?"))

    def _paint_span(self) -> None:
        """Select the span's rows so the highlight is the platform's own.

        Painting rows rather than exact byte cells is deliberate: the hex and
        ASCII columns are two views of the same bytes, and a selection that
        covered only the hex digits would look like a rendering fault in the
        ASCII column beside it.
        """
        if self._span is None:
            return
        offset, size = self._span
        first_row = max(0, (offset - self._base) // PER_ROW)
        last_row = max(first_row,
                       (offset + max(1, size) - 1 - self._base) // PER_ROW)
        doc = self.text.document()
        cursor = QTextCursor(doc.findBlockByNumber(
            min(first_row, max(0, doc.blockCount() - 1))))
        cursor.movePosition(QTextCursor.MoveOperation.Down,
                            QTextCursor.MoveMode.KeepAnchor,
                            min(last_row - first_row,
                                max(0, doc.blockCount() - 1 - first_row)))
        cursor.movePosition(QTextCursor.MoveOperation.EndOfBlock,
                            QTextCursor.MoveMode.KeepAnchor)
        selection = QTextEdit.ExtraSelection()
        fmt = QTextCharFormat()
        fmt.setProperty(QTextCharFormat.Property.FullWidthSelection, True)
        fmt.setBackground(QColor(self.tokens.selection.inactive_bg))
        selection.format = fmt
        selection.cursor = cursor
        self.text.setExtraSelections([selection])
        # Moving the caret is what scrolls the window to the span, and it
        # would otherwise be read as the user clicking there and bounce back
        # into the outline — hence the guard.
        self._syncing = True
        try:
            self.text.setTextCursor(QTextCursor(doc.findBlockByNumber(
                min(first_row, max(0, doc.blockCount() - 1)))))
            self.text.ensureCursorVisible()
        finally:
            self._syncing = False

    # -- the whole file under one scroll bar ---------------------------------
    def _last_offset(self) -> int:
        return min(max(0, self._total - 1), 2 ** 31 - 1)

    def _rows_on_screen(self) -> int:
        line = max(1, self.text.fontMetrics().lineSpacing())
        return max(1, self.text.viewport().height() // line)

    def _sync_bar(self) -> None:
        """Range and position of the bar, from what is on screen now."""
        rows = -(-self._total // PER_ROW)
        page = self._rows_on_screen()
        self._moving = True
        try:
            self.bar.setRange(0, max(0, rows - page))
            self.bar.setPageStep(page)
            self.bar.setValue(self._base // PER_ROW
                              + self.text.verticalScrollBar().value())
        finally:
            self._moving = False

    def _inner_moved(self, _value: int) -> None:
        if not self._moving:
            self._sync_bar()

    def _bar_moved(self, row: int) -> None:
        """Put ``row`` at the top, fetching another window when it is not in
        this one with a screenful below it."""
        if self._moving:
            return
        first = self._base // PER_ROW
        held = WINDOW // PER_ROW
        if not (first <= row and row + self._rows_on_screen() <= first + held):
            self.show_window(max(0, row - held // 4) * PER_ROW)
            first = self._base // PER_ROW
        self._moving = True
        try:
            self.text.verticalScrollBar().setValue(row - first)
            self.bar.setValue(row)
        finally:
            self._moving = False

    def eventFilter(self, watched, event) -> bool:
        kind = event.type()
        if kind == QEvent.Type.Resize and watched is self.text.viewport():
            self._sync_bar()
        elif kind == QEvent.Type.Wheel and watched is self.text.viewport() \
                and not event.modifiers():
            self.bar.event(event)
            return True
        elif kind == QEvent.Type.KeyPress and watched is self.text:
            step = {Qt.Key.Key_PageDown: self.bar.pageStep(),
                    Qt.Key.Key_PageUp: -self.bar.pageStep()}.get(event.key())
            if step and not event.modifiers():
                self.bar.setValue(self.bar.value() + step)
                return True
            if event.modifiers() == Qt.KeyboardModifier.ControlModifier and \
                    event.key() in (Qt.Key.Key_Home, Qt.Key.Key_End):
                self.bar.setValue(0 if event.key() == Qt.Key.Key_Home
                                  else self.bar.maximum())
                return True
        return super().eventFilter(watched, event)

    # -- input ---------------------------------------------------------------
    def _go_pressed(self) -> None:
        self.show_window(self.offset_box.value())
        self.offsetPicked.emit(self.offset_box.value())

    @property
    def follows(self) -> bool:
        return self.follow_button.isChecked()

    def offset_at_caret(self) -> int:
        """The absolute offset of the byte the caret sits on."""
        cursor = self.text.textCursor()
        row = cursor.blockNumber()
        column = cursor.positionInBlock()
        # 10 characters of address, then three per byte.
        byte = max(0, min(PER_ROW - 1, (column - 10) // 3))
        return self._base + row * PER_ROW + byte

    def _caret_moved(self) -> None:
        if self.follows and not self._syncing:
            self.offsetPicked.emit(self.offset_at_caret())
