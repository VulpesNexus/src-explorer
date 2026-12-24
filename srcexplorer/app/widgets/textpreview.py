"""EXPLORE surface. A decoded text track, colored and searchable."""
from __future__ import annotations
import re
from PySide6.QtGui import QColor, QFontDatabase, QSyntaxHighlighter, QTextCharFormat, QTextCursor, QTextDocument
from PySide6.QtWidgets import QHBoxLayout, QLineEdit, QPlainTextEdit, QVBoxLayout, QWidget
from .basic import button, secondary


class TextHighlighter(QSyntaxHighlighter):
    def __init__(self, document, tokens):
        super().__init__(document)
        self.set_tokens(tokens)

    def set_tokens(self, tokens):
        self.rules = []
        for pattern, color in ((r'"[^"\n]*"|\x27[^\x27\n]*\x27', tokens.text.link),
                               (r'\b[-+]?\d+(?:\.\d+)?\b', tokens.text.link),
                               (r'^\s*\[[^\]]+\]|^\s*[\w.]+(?=\s*=)', tokens.accent.base),
                               (r'(?:^\s*[;#]|//).*$', tokens.text.secondary)):
            fmt = QTextCharFormat(); fmt.setForeground(QColor(color))
            self.rules.append((re.compile(pattern), fmt))
        self.rehighlight()

    def highlightBlock(self, text):
        for regex, fmt in self.rules:
            for match in regex.finditer(text):
                self.setFormat(match.start(), match.end()-match.start(), fmt)


class TextPreview(QWidget):
    """The text, a *Find* bar, and one line saying what encoding it is in."""

    def __init__(self, ctx, document, locator, parent=None, *, track_index=0):
        super().__init__(parent)
        self.ctx, self.text_document, self.locator = ctx, document, locator
        layout = QVBoxLayout(self); layout.setContentsMargins(0,0,0,0)
        self.toolbar = QHBoxLayout()
        heading=secondary(self._heading())
        heading.setVisible(bool(getattr(ctx, "advanced", False)))
        heading.setWordWrap(False)
        self.toolbar.addWidget(heading)
        self.toolbar.addStretch(1)
        layout.addLayout(self.toolbar)
        findbar = QHBoxLayout()
        self.find_input = QLineEdit()
        self.find_input.setPlaceholderText('Find in text…')
        self.find_input.setAccessibleName('Find in document')
        self.find_input.setClearButtonEnabled(True)
        findbar.addWidget(self.find_input, 1)
        findbar.addWidget(button('Previous', lambda: self.find_text(backward=True), tokens=ctx.tokens))
        findbar.addWidget(button('Next', self.find_text, tokens=ctx.tokens))
        self.find_status = secondary('')
        findbar.addWidget(self.find_status)
        layout.addLayout(findbar)
        self.editor = QPlainTextEdit()
        self.editor.setAccessibleName('Text: %s · track %d' % (document.label, track_index + 1))
        self.editor.setFont(QFontDatabase.systemFont(QFontDatabase.SystemFont.FixedFont))
        self.editor.setLineWrapMode(QPlainTextEdit.LineWrapMode.NoWrap)
        self.editor.setPlainText(document.text)
        self.editor.setReadOnly(True)
        self.highlighter = TextHighlighter(self.editor.document(), ctx.tokens)
        layout.addWidget(self.editor, 1)
        self.find_input.returnPressed.connect(self.find_text)

    def _heading(self):
        return '%s · %s' % (self.text_document.encoding, self.text_document.dialect)

    def focus_find(self):
        """*Ctrl+F* while the text has the keyboard (``Shell.focus_filter``).
        A shortcut of its own clashed with the window's, and Qt ran
        neither."""
        self.find_input.setFocus()
        self.find_input.selectAll()

    def find_text(self, backward=False):
        text = self.find_input.text()
        if not text:
            self.find_status.setText('')
            return False
        saved = self.editor.textCursor()
        flags = QTextDocument.FindFlag.FindBackward if backward else QTextDocument.FindFlag(0)
        found = self.editor.find(text, flags)
        wrapped = False
        if not found:
            cursor = self.editor.textCursor()
            cursor.movePosition(QTextCursor.MoveOperation.End if backward else QTextCursor.MoveOperation.Start)
            self.editor.setTextCursor(cursor)
            found = self.editor.find(text, flags)
            wrapped = found
        if not found:
            self.editor.setTextCursor(saved)
        self.find_status.setText(('Wrapped' if wrapped else '') if found else 'No match')
        return found

    def set_tokens(self, tokens):
        self.highlighter.set_tokens(tokens)
