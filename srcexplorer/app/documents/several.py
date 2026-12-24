"""EXPLORE surface. The page of several rows selected at once.

Selecting a second row stopped the reading of the first, and its page said
*SRC is opening this file* for as long as the selection stood (2026-12-24).
This one says what is selected and has a button for each export that any of it can
go through, with how many where it is not all: the files of a car are its model
between two of sounds. The menu of the selection lists the same ones
(:func:`exports`). It is no document: it has no tab, and it goes when one
row is selected or another page is shown.
"""
from __future__ import annotations

from ...words import counted, listed
from .. import nodes
from ..widgets import secondary, verb_button
from .assetverbs import Exports
from .base import DocumentContext, Page

#: How many rows the list shows; the title has the number of them all.
LISTED = 500

NOT_FILES = ("There is nothing here to export: these are folders or games. "
             "Select files, cars, or tracks.")
ONE_BY_ONE = "Select one of them alone to see what is in it."


def files_of(node) -> list[tuple[str, str, str]]:
    """``(address, name, family)`` of what an export of this row reads: a
    file, the model of a car, or the world of a track for each way round."""
    from ...adapter.tasks_entities import (                    # noqa: PLC0415
        member_address, model_member, world_member)
    if node.kind == nodes.ASSET and node.address:
        return [(node.address, node.name or node.display, node.family)]
    game = node.game()
    if game is None or node.kind not in (nodes.CAR, nodes.TRACK):
        return []
    held = [model_member(node.data)] if node.kind == nodes.CAR else [
        world_member(way, game.path) for way in node.data.directions]
    return [(member_address(game.path, member.path), node.display,
             "car" if node.kind == nodes.CAR else "world")
            for member in held if member is not None]


def exports(picked) -> tuple[tuple[str, str, tuple], ...]:
    """``(mode, label, the rows it takes)`` of every export some of these rows
    can go through."""
    from ...adapter.tasks_bulk import OFFERS, takes            # noqa: PLC0415
    files = {id(node): files_of(node) for node in picked}
    out = []
    for mode, label in (*((mode, label) for mode, label, _f in OFFERS),
                        ("raw", "Save copies as they are")):
        fit = tuple(node for node in picked if (
            node.kind == nodes.ASSET and node.address if mode == "raw" else
            any(takes(mode, address, family)
                for address, _name, family in files[id(node)])))
        if fit:
            out.append((mode, "%s…" % label if len(fit) == len(picked) else
                        "%s, %d of %d…" % (label, len(fit), len(picked)), fit))
    return tuple(out)


class _Buttons(Exports):
    def __init__(self, ctx: DocumentContext, picked, export) -> None:
        from PySide6.QtWidgets import QVBoxLayout              # noqa: PLC0415
        super().__init__(ctx)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        self._outcome(lay)
        self.buttons = [verb_button(
            label, lambda m=mode, rows=rows: export(rows, m, self._told),
            tokens=ctx.tokens) for mode, label, rows in exports(picked)]

    def _told(self, said: str, folder: str) -> None:
        try:
            self.say(said, folder)
        except RuntimeError:                    # another page is shown by now
            pass


def build(ctx: DocumentContext, picked, export) -> Page:
    """``export(picked, mode, told)`` writes them and calls ``told(sentence,
    folder)`` (``Shell.export_selection``)."""
    from ...adapter.tasks_entities import purpose              # noqa: PLC0415
    from ..widgets.datatable import simple_table               # noqa: PLC0415
    kinds = {node.kind for node in picked}
    word = {nodes.ASSET: "file", nodes.CAR: "car", nodes.TRACK: "track"}.get(
        next(iter(kinds)), "row") if len(kinds) == 1 else "row"
    games = list(dict.fromkeys(game.display for node in picked
                               if (game := node.game()) is not None))
    page = Page("%s selected" % counted(len(picked), word), ctx.tokens,
                subtitle=listed(games) if len(games) < 4 else
                counted(len(games), "game"))
    verbs = _Buttons(ctx, picked, export)
    if verbs.buttons:
        page.actions_row(verbs.buttons)
        page.add(verbs)
    page.add(secondary(ONE_BY_ONE if verbs.buttons else NOT_FILES))
    rows = []
    for node in picked[:LISTED]:
        path = getattr(node.data, "internal_path", "") or node.name
        rows.append((
            node.display if node.name in ("", node.display) else
            "%s · %s" % (node.display, node.name),
            (purpose(path, node.detail) or "Other file")
            if node.kind == nodes.ASSET else
            nodes.KIND_LABEL.get(node.kind, node.kind)))
    if len(picked) > LISTED:
        rows.append(("and %s more" % format(len(picked) - LISTED, ","), ""))
    table = simple_table(("Name", "What it is"), rows, ctx.tokens,
                         stretch_column=1, max_height=600)
    table.view.setAccessibleName("What is selected")
    page.add(table)
    return page.finish()
