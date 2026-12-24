"""EXPLORE surface. Apply display tokens without reopening an asset or
replacing its editor."""
from PySide6.QtWidgets import QWidget, QTableView, QTreeView, QLabel, QPushButton
from ..theme.tokens import Tokens
from ..theme.icons import load as icon


def update_document(document, tokens):
    from .widgets.datatable import DataTable
    from .widgets.basic import state_role
    for widget in [document, *document.findChildren(QWidget)]:
        apply_tokens = getattr(widget, "set_tokens", None)
        if callable(apply_tokens):
            apply_tokens(tokens)
        for attribute in ("tokens", "_tokens"):
            if isinstance(getattr(widget, attribute, None), Tokens):
                setattr(widget, attribute, tokens)
        context = getattr(widget, "ctx", None)
        if isinstance(getattr(context, "tokens", None), Tokens):
            context.tokens = tokens
        if isinstance(widget, QTableView):
            widget.verticalHeader().setDefaultSectionSize(tokens.row_height)
        if isinstance(widget, QTreeView):
            widget.doItemsLayout()
        if isinstance(widget, DataTable):
            widget.tokens = tokens
            widget._sync()
        if isinstance(widget, QPushButton) and widget.property("iconRole"):
            color = tokens.text.on_accent if widget.property("variant") == "primary" else tokens.text.primary
            widget.setIcon(icon(widget.property("iconRole"), 16, color, widget.devicePixelRatioF()))
        state = widget.property("state") if widget.property("role") == "chip" else None
        if state in tokens.readiness:
            glyph = next((label for label in widget.findChildren(QLabel) if label.pixmap() and not label.pixmap().isNull()), None)
            if glyph is not None:
                glyph.setPixmap(icon(state_role(state), 16, tokens.readiness[state].fg,
                                     widget.devicePixelRatioF()).pixmap(16, 16))
        widget.updateGeometry()
        widget.update()
