"""EXPLORE surface. A container: a folder on a disc, a directory in a game, an
indexed member list.

ARCHITECTURE 1 gives a container one job — say what is in it and get out of
the way: *counts by kind, "open a file to inspect it"*. It is the level the
current Explorer never had, and the reason a person can go back to where they
were without re-opening the game (BRIEF 19).

The three container behaviors are the backend's, not a guess from the name: a
walkable container draws a subtree, an indexed one draws a member list, and a
member that is listed but has no bytes is shown and says so (P4).
"""
from __future__ import annotations

from PySide6.QtWidgets import QVBoxLayout, QWidget

from ...words import counted
from ..nodes import ASSET
from ..widgets import caption, kv_table, secondary
from .base import DocumentContext, Page, size_text

OPEN_A_ROW = "Double-click a row to open it, or press Enter on it."
NOT_OPENABLE = ("Some members are listed and cannot be opened on their own; "
                "the list says which.")


def build(ctx: DocumentContext) -> QWidget:
    node = ctx.node
    game = node.game()
    page = Page(node.display, ctx.tokens,
                subtitle=game.display if game is not None else node.path)
    children = ctx.navigator.children_of(node) \
        if ctx.navigator is not None else []
    page.add(_counts(ctx, [child.data for child in children]))
    if children and ctx.select is not None:
        page.add(_listing(ctx, children))
    ctx.verb("Show in source", (lambda: ctx.show_in_source(node.address))
             if ctx.show_in_source else None, icon="browse")
    if ctx.advanced:
        page.section("Technical", kv_table(
            [("Address", node.address),
             ("Path inside", getattr(node.data, "internal_path", "") or "/"),
             ("Children policy", node.policy)], ctx.tokens))
    return page.finish()


def _listing(ctx: DocumentContext, children) -> QWidget:
    """What is in the folder, as the list on the left has it. The page used to
    count it and tell a person to look on the left (2026-12-23)."""
    from ...adapter.tasks_entities import belongings, purpose   # noqa: PLC0415
    from ..widgets.datatable import simple_table                # noqa: PLC0415
    rows, game = [], ctx.node.game()
    # Whose each file is, where the folder holds the files of several.
    whose = belongings(game.path, [
        child.data for child in children if child.kind == ASSET]) \
        if game is not None else {}
    several = len(set(whose.values())) > 1
    for child in children:
        row, name = child.data, child.name or child.display
        folder = getattr(row, "kind", "") == "dir"
        size = getattr(row, "size", None)
        rows.append((
            name if several or child.display == name else
            "%s · %s" % (child.display, name),
            "Folder" if folder else purpose(
                getattr(row, "internal_path", "") or name,
                getattr(row, "detail", "")) or "Other file",
            *([whose.get(child.locator, "")] if several else ()),
            "" if folder or size is None else size_text(size)))
    table = simple_table(
        ("Name", "What it is", *(["Belongs to"] if several else ()), "Size"),
        rows, ctx.tokens, filterable=len(rows) > 12, stretch_column=1,
        max_height=600)
    table.view.setAccessibleName("What is in this folder. Enter opens it.")
    table.view.setToolTip(OPEN_A_ROW)
    table.view.activated.connect(                # a double click, and Enter
        lambda index: ctx.select(children[table.proxy.mapToSource(index).row()]))
    return table


def _counts(ctx: DocumentContext, rows) -> QWidget:
    box = QWidget()
    lay = QVBoxLayout(box)
    lay.setContentsMargins(0, 0, 0, 0)
    lay.setSpacing(ctx.tokens.spacing.xs)
    folders = [r for r in rows if getattr(r, "kind", "") == "dir"]
    files = [r for r in rows if getattr(r, "kind", "") != "dir"]
    closed = [r for r in files if not getattr(r, "opens", True)]
    said = " · ".join(counted(len(some), word) for some, word in (
        (folders, "folder"), (files, "file")) if some)
    if said:
        lay.addWidget(secondary("%s. %s" % (said, OPEN_A_ROW)))
    else:
        lay.addWidget(secondary("Nothing is listed at this level."))
    if closed:
        lay.addWidget(caption(NOT_OPENABLE))
    return box
