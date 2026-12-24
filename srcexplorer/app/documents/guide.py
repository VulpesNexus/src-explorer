"""EXPLORE surface. Read shipped guidance without leaving the current suite."""
from __future__ import annotations

import os

from PySide6.QtCore import Qt
from PySide6.QtGui import QTextCharFormat, QTextCursor
from PySide6.QtWidgets import QTextBrowser, QVBoxLayout, QWidget

from ...adapter import tasks_learning
from ..widgets import button, secondary, text


class Reader(QTextBrowser):
    """A guide's text. Its links carry the color of the theme it was drawn
    in, so it is drawn again in the next one (2026-12-23: dark blue on
    black)."""

    def __init__(self, draw):
        super().__init__()
        self._draw = draw

    def set_tokens(self, _tokens):
        at = self.verticalScrollBar().value()
        self._draw()
        self.verticalScrollBar().setValue(at)


def build(ctx):
    box = QWidget()
    lay = QVBoxLayout(box)
    lay.setContentsMargins(16, 14, 16, 16)
    if not ctx.node.path.lower().endswith(".md"):       # a guide says its own
        lay.addWidget(text(ctx.node.display, type_="subtitle"))
    reader = Reader(lambda: _fill(reader, ctx.node.path))
    reader.setAccessibleName("Guide content")
    # A link is followed here and not by the browser widget, which would draw
    # the other guide under this one's title.
    reader.setOpenLinks(False)
    reader.anchorClicked.connect(lambda url: follow(ctx, reader, url))
    reader.setSearchPaths([os.path.dirname(ctx.node.path)])
    _fill(reader, ctx.node.path)
    lay.addWidget(reader, 1)
    from .. import menus
    lay.addWidget(button("Open in your reader", lambda: menus._open_document(ctx.node.path),
                         tokens=ctx.tokens), 0, Qt.AlignmentFlag.AlignLeft)
    return box


def _fill(reader, path) -> None:
    try:
        content = tasks_learning.read(path)
        kind = os.path.splitext(path)[1].lower()
        if kind in (".html", ".htm"):
            reader.setHtml(content)
        elif kind != ".md":                       # a license is plain text
            reader.setPlainText(content)
        else:
            reader.setMarkdown(content)
        _set_out(reader.document())
    except (OSError, ValueError) as error:
        reader.setPlainText("The guide could not be opened.\n\n" + str(error))


def _set_out(document) -> None:
    """Links are underlined: their color alone is close to the text's in the
    dark theme. And a heading stands with the text under it."""
    line = QTextCharFormat()
    line.setFontUnderline(True)
    block = document.begin()
    while block.isValid():
        shape = block.blockFormat()
        if not block.textList():
            level = shape.headingLevel()
            shape.setTopMargin(16 if level > 1 else 0)
            shape.setBottomMargin(4 if level else 8)
            QTextCursor(block).setBlockFormat(shape)
        at = block.begin()
        while not at.atEnd():
            part = at.fragment()
            if part.charFormat().isAnchor():
                cursor = QTextCursor(document)
                cursor.setPosition(part.position())
                cursor.setPosition(part.position() + part.length(),
                                   QTextCursor.MoveMode.KeepAnchor)
                cursor.mergeCharFormat(line)
            at += 1
        block = block.next()


def follow(ctx, reader, url) -> None:
    """Open what a link in a guide names: another guide in a tab of its own, a
    place on this page, or a web address in the person's browser."""
    if url.scheme() in ("http", "https"):
        from PySide6.QtGui import QDesktopServices             # noqa: PLC0415
        QDesktopServices.openUrl(url)
        return
    if not url.path() and url.hasFragment():
        reader.scrollToAnchor(url.fragment())
        return
    doc = tasks_learning.linked(ctx.node.path, url.path())
    if doc is not None and ctx.open_guide is not None:
        ctx.open_guide(doc)
    elif ctx.notify is not None:
        ctx.notify("%s did not come with this copy of SRC." % url.fileName())
