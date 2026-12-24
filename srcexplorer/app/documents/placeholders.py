"""EXPLORE surface. The node kinds that have no document of their own.

A placeholder draws the node's own facts — identity, kind, locator, whatever
the adapter already answered — and then one line saying what a document of
this kind would hold and that this build does not draw it: BRIEF 61 asks that
no missing feature be mistaken for a design recommendation.

A placeholder never mocks a fact. Where a value would be a guess it is absent,
and where the adapter can already answer (identity, address, kind) the answer
is real.
"""
from __future__ import annotations

from PySide6.QtWidgets import QWidget

from ..widgets import button, caption, kv_table, secondary
from ..nodes import KIND_LABEL
from .base import DocumentContext, Page

def placeholder(ctx: DocumentContext, promise: str) -> QWidget:
    """A page for ``ctx.node`` that says one would hold ``promise``."""
    node = ctx.node
    page = Page(node.display, ctx.tokens,
                subtitle=node.detail or node.address,
                state=node.state)
    rows = [("Kind", KIND_LABEL.get(node.kind, node.kind))]
    if node.secondary_text:
        rows.append(("File", node.secondary_text))
    if node.address:
        rows.append(("Address", node.address))
    if node.sentence:
        rows.append(("Note", node.sentence))
    page.add(kv_table(rows, ctx.tokens))
    page.gap()
    page.add(secondary("This build does not draw a page for this yet. One "
                       "would hold %s." % promise))
    verbs = []
    if node.address and ctx.show_in_source is not None:
        verbs.append(ctx.verb("Show in source",
                              lambda: ctx.show_in_source(node.address),
                              icon="browse"))
    if verbs:
        page.actions_row([button(v.label, v.run, icon_role=v.icon,
                                 enabled=v.run is not None,
                                 tokens=ctx.tokens) for v in verbs])
    return page.finish()


def recent(ctx: DocumentContext) -> QWidget:
    """A row of *Recent*, reached with the arrow keys: it stands for a file
    or a game that lives elsewhere. A click and *Enter* go there at once."""
    node = ctx.node
    when = getattr(node.data, "when", "")
    page = Page(node.display, ctx.tokens, subtitle=node.address,
                state=node.state)
    if node.sentence:
        page.add(secondary(node.sentence))
    elif when:
        from .home import when_text                            # noqa: PLC0415
        page.add(secondary("Last opened %s." % when_text(when)))
    if node.address and ctx.show_in_source is not None:
        verb = ctx.verb("Open", lambda: ctx.show_in_source(node.address),
                        primary=True, icon="browse",
                        enabled=not node.sentence, reason=node.sentence)
        page.actions_row([button(verb.label, verb.run, variant="primary",
                                 icon_role=verb.icon, enabled=verb.enabled,
                                 reason=verb.reason, tokens=ctx.tokens)])
    return page.finish()


def unknown_kind(ctx: DocumentContext) -> QWidget:
    """A kind nothing has registered. Says so rather than drawing nothing."""
    page = Page(ctx.node.display, ctx.tokens,
                subtitle="No document is registered for this kind yet.")
    page.add(kv_table([("Kind", ctx.node.kind),
                       ("Address", ctx.node.address)], ctx.tokens))
    return page.finish()
