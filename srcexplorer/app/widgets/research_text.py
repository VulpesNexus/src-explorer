"""EXPLORE surface. Inline technical prose for Research, preserving raw model
and copy values."""
from __future__ import annotations

import html
import re

from PySide6.QtCore import Qt
from PySide6.QtGui import QAbstractTextDocumentLayout, QPalette, QTextDocument
from PySide6.QtWidgets import QApplication, QStyle, QStyledItemDelegate, QStyleOptionViewItem, QToolTip

from ...theme import qss


def inline_html(value, mono_font):
    """Render inline code and emphasis without accepting source HTML."""
    code = []
    def keep_code(match):
        code.append('<span style="font-family: %s">%s</span>' %
                    (html.escape(mono_font, quote=True), html.escape(match.group(1))))
        return "\x00%d\x00" % (len(code) - 1)
    value = re.sub(r"`([^`\n]+)`", keep_code, value.replace(" -- ", " — "))
    value = html.escape(value)
    value = re.sub(r"\*\*(?=\S)(.+?)(?<=\S)\*\*", r"<strong>\1</strong>", value)
    value = re.sub(r"(?<!\*)\*(?=\S)(.+?)(?<=\S)\*(?!\*)", r"<em>\1</em>", value)
    for index, fragment in enumerate(code):
        value = value.replace("\x00%d\x00" % index, fragment)
    return value.replace("\n", "<br>")


class ResearchProseDelegate(QStyledItemDelegate):
    """Keep native cells and selection, formatting only prose with Markdown."""

    def __init__(self, tokens, parent=None):
        super().__init__(parent)
        self.mono_font = qss.mono_family(tokens)

    def paint(self, painter, option, index):
        value = str(index.data() or "")
        if "`" not in value and "*" not in value:
            return super().paint(painter, option, index)
        opt = QStyleOptionViewItem(option)
        self.initStyleOption(opt, index)
        opt.text = ""
        style = opt.widget.style() if opt.widget is not None else QApplication.style()
        style.drawControl(QStyle.ControlElement.CE_ItemViewItem, opt, painter, opt.widget)
        rect = style.subElementRect(QStyle.SubElement.SE_ItemViewItemText, opt, opt.widget).adjusted(5, 0, -5, 0)
        document = QTextDocument()
        document.setDefaultFont(opt.font)
        document.setDocumentMargin(0)
        # Catalog rows stay single-line; the selected-row detail and tooltip
        # retain the complete paragraphs without squeezing several baselines
        # into one native row.
        document.setHtml(inline_html(" ".join(value.splitlines()), self.mono_font))
        context = QAbstractTextDocumentLayout.PaintContext()
        context.palette = opt.palette
        role = (QPalette.ColorRole.HighlightedText if opt.state & QStyle.StateFlag.State_Selected
                else QPalette.ColorRole.Text)
        context.palette.setColor(QPalette.ColorRole.Text, opt.palette.color(role))
        painter.save()
        painter.setClipRect(rect)
        painter.translate(rect.left(), rect.top() + max(0, (rect.height() - document.size().height()) / 2))
        document.documentLayout().draw(painter, context)
        painter.restore()

    def helpEvent(self, event, view, option, index):
        value = str(index.data() or "")
        if "`" in value or "*" in value:
            QToolTip.showText(event.globalPos(), inline_html(value, self.mono_font), view)
            return True
        return super().helpEvent(event, view, option, index)


def dress_table(table, tokens):
    table.view.setItemDelegate(ResearchProseDelegate(tokens, table.view))
    def format_detail(*_):
        if not table.row_detail.isHidden():
            table.row_detail.setTextFormat(Qt.TextFormat.RichText)
            table.row_detail.setText(inline_html(table.row_detail.text(), qss.mono_family(tokens)))
    table.view.selectionModel().currentRowChanged.connect(format_detail)
