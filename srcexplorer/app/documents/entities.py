"""EXPLORE surface. Cars, tracks, and the shelves that list them (redesign
2026-10-22).

A person looks for *Sport* or *Palm Bay Heights*, not for
``RACECARS/SPORT/SPORT.RCX``; the Explorer showed only the second
(redesign program, findings O-08, O-09, O-18). These pages show what the SDK
groups (``knowledge.entities`` through ``adapter.tasks_entities``): which
files make a car or a track and what each file is for. Every file is a button
that opens its own page, where the previews and the exports live. Where a name
came from, how the files were grouped, and which files only share the folder
are under *Advanced*.
"""
from __future__ import annotations

import os

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QGridLayout, QHBoxLayout, QWidget

from ...words import counted
from .. import addon
from ..widgets import (button, caption, kv_table, secondary,
                       section_heading)
from .assetverbs import ModelExports
from ..nodes import vehicles_said
from .base import DocumentContext, Page, size_text

SHARED = "in the folder, not named for it"
NAMED = "named for it"

#: On a button that is the name of a file, a car, or a track: it opens that
#: thing and is not a command of the product (``test_crossref``).
SUBJECT = "namesASubject"


#: The widest a list of files or subjects gets, at 100 % text size: the size
#: or the count at the end of a row stays beside the name it belongs to.
LIST_WIDTH = 760


def _beside(ctx: DocumentContext, box: QWidget) -> QWidget:
    box.setMaximumWidth(round(LIST_WIDTH * ctx.tokens.text_scale / 100))
    row = QWidget()
    lay = QHBoxLayout(row)
    lay.setContentsMargins(0, 0, 0, 0)
    lay.addWidget(box, 1)
    lay.addStretch(0)
    return row


def _members(ctx: DocumentContext, members, game_path: str) -> QWidget:
    """One row per file: a button that opens it, its role, and its size. A
    grid of real buttons rather than a table, so every row is reachable by
    keyboard and does something when pressed."""
    from ...adapter.tasks_entities import member_address, purpose  # noqa: PLC0415
    box = QWidget()
    grid = QGridLayout(box)
    grid.setContentsMargins(0, 0, 0, 0)
    grid.setHorizontalSpacing(ctx.tokens.spacing.lg)
    grid.setVerticalSpacing(ctx.tokens.spacing.xs)
    for row, member in enumerate(members):
        name = os.path.basename(member.path)
        address = member_address(game_path, member.path)
        opener = ((lambda a=address: ctx.show_in_source(a))
                  if ctx.show_in_source else None)
        opens = button(name, opener, enabled=opener is not None,
                       reason="" if opener else
                       "This window cannot show files from here.",
                       icon_role="file", tokens=ctx.tokens)
        opens.setProperty(SUBJECT, True)
        grid.addWidget(opens, row, 0)
        grid.addWidget(secondary(purpose(member.path, member.role)), row, 1)
        grid.addWidget(caption(size_text(member.size)), row, 2,
                       Qt.AlignmentFlag.AlignRight)
        if ctx.advanced:
            grid.addWidget(caption(NAMED if member.named else SHARED), row, 3)
    grid.setColumnStretch(1, 1)
    return _beside(ctx, box)


def _game_of(ctx: DocumentContext):
    game = ctx.node.game()
    return game, (game.path if game is not None else ctx.node.path)


def build_car(ctx: DocumentContext) -> QWidget:
    from ...adapter.tasks_entities import (                    # noqa: PLC0415
        member_address, model_member)
    view = ctx.node.data
    game, game_path = _game_of(ctx)
    title = view.name or view.code
    word = {"car": "Car", "rival": "Rival"}.get(view.kind, "Traffic")
    page = Page(title, ctx.tokens, subtitle=" · ".join(dict.fromkeys((
        word, view.code, counted(len(view.members), "file"),
        size_text(view.size)))))
    model = model_member(view)
    race = model if model is not None and \
        model.path.upper().endswith(".RCX") else None
    picture = None
    if model is not None:
        from .assetpreview import model_view                   # noqa: PLC0415
        picture = model_view(ctx, member_address(game_path, model.path))
        if picture is not None:
            page.section("Preview", picture)
    if ctx.node.sentence:
        page.add(caption(ctx.node.sentence))
    if model is not None and ctx.show_in_source:
        address = member_address(game_path, model.path)
        more, notes = addon.current().car_actions(ctx, view, address) \
            if race is not None else ((), ())
        verb = ctx.verb("Open the car model" if view.kind == "car" else
                        "Open the model",
                        lambda: ctx.show_in_source(address),
                        primary=not more and picture is None, icon="car")
        exports = ModelExports(ctx, [("", address)], track=False)
        page.actions_row([*more, button(
            verb.label, verb.run, variant="primary" if verb.primary else "",
            icon_role=verb.icon, tokens=ctx.tokens), *exports.buttons])
        page.add(exports)
        for note in notes:
            page.add(note)
    page.add(section_heading("Files"))
    page.add(_members(ctx, view.members, game_path))
    if ctx.advanced:
        page.section("Technical", kv_table(
            [("Identity", view.id), ("Folder", view.folder),
             ("Name", view.name_source or "not read yet"),
             ("Grouping", _coverage(game_path))], ctx.tokens))
    return page.finish()


def build_track(ctx: DocumentContext) -> QWidget:
    from ...adapter.tasks_entities import (                    # noqa: PLC0415
        member_address, way_word, world_member)
    view = ctx.node.data
    _game, game_path = _game_of(ctx)
    directions = view.directions
    total = sum(len(d.members) for d in directions)
    page = Page(view.name or view.code, ctx.tokens,
                subtitle=" · ".join(filter(None, (
                    "Track", view.code,
                    " and ".join(d.direction for d in directions
                                 if d.direction),
                    counted(total, "file")))))
    worlds = [(direction, member_address(game_path, world.path))
              for direction in directions
              for world in (world_member(direction, game_path),)
              if world is not None]
    picture = None
    if worlds:
        from .assetpreview import track_view                   # noqa: PLC0415
        picture = track_view(ctx, worlds[0][1])
        if picture is not None:
            page.section("Preview", picture)
    if ctx.node.sentence:
        page.add(caption(ctx.node.sentence))
    if worlds and ctx.show_in_source:
        buttons = []
        for direction, address in worlds:
            verb = ctx.verb(
                "Open the track" if len(worlds) == 1 else
                "Open the track, %s" % way_word(view, direction),
                lambda p=address: ctx.show_in_source(p),
                primary=not buttons and picture is None, icon="track")
            buttons.append(button(
                verb.label, verb.run, icon_role=verb.icon, tokens=ctx.tokens,
                variant="primary" if verb.primary else ""))
        exports = ModelExports(
            ctx, [("" if len(worlds) == 1 else ", " + way_word(view, direction),
                   address) for direction, address in worlds], track=True)
        page.actions_row([*buttons, *exports.buttons])
        page.add(exports)
        if worlds[0][1].upper().endswith(".PSW"):
            for note in addon.current().track_notes(ctx, directions[0]):
                page.add(note)
    for direction in directions:
        shared = sum(1 for m in direction.members if not m.named)
        title = "Files" if not direction.direction else "%s · %s" % (
            direction.direction.capitalize(),
            counted(len(direction.members), "file"))
        if direction.name and direction.name != view.name:
            # *Waterfront Westbound*, one of the two ways round *Waterfront*.
            title = "%s · %s" % (direction.name, title)
        if shared and ctx.advanced:
            title += " · %d shared" % shared
        page.add(section_heading(title))
        page.add(_members(ctx, direction.members, game_path))
    if ctx.advanced:
        page.section("Technical", kv_table(
            [("Identity", "\n".join(d.id for d in directions))]
            + [("Folder, %s" % d.direction if d.direction else "Folder",
                d.folder) for d in directions]
            + [("Name", next((d.name_source for d in directions
                              if d.name_source), "not read yet")),
               ("Grouping", _coverage(game_path))], ctx.tokens))
    return page.finish()


def build_shelf(ctx: DocumentContext) -> QWidget:
    kind, _entities = ctx.node.data
    kind = "track" if kind == "track" else "car"
    held = {id(node.data): node for node in ctx.node.walk()
            if node.kind == kind}
    views = [node.data for node in held.values()]
    page = Page(ctx.node.display, ctx.tokens, subtitle=(
        counted(len(views), "track") if kind == "track" else
        vehicles_said(views) if ctx.node.data[0] == kind else
        counted(len(views), "vehicle")))
    if ctx.node.sentence:
        page.add(caption(ctx.node.sentence))
    box = QWidget()
    grid = QGridLayout(box)
    grid.setContentsMargins(0, 0, 0, 0)
    grid.setHorizontalSpacing(ctx.tokens.spacing.lg)
    grid.setVerticalSpacing(ctx.tokens.spacing.xs)
    from ...adapter.tasks_entities import groups                # noqa: PLC0415
    listed = []
    for title, members in groups(kind, views):
        # The page of one group has the group's word for a title already.
        listed += [title] if title and title != ctx.node.display else []
        listed += [held[id(view)] for view in members]
    for row, child in enumerate(listed):
        if isinstance(child, str):
            grid.addWidget(section_heading(child), row, 0, 1, 3)
            continue
        view = child.data
        opener = ((lambda c=child: ctx.select(c)) if ctx.select else None)
        # The code has a column here, so only a screen reader hears it.
        opens = button(view.name or view.code, opener,
                       enabled=opener is not None,
                       icon_role="car" if kind == "car" else "track",
                       tokens=ctx.tokens, reason=child.sentence)
        opens.setAccessibleName(child.display)
        opens.setProperty(SUBJECT, True)
        grid.addWidget(opens, row, 0)
        grid.addWidget(secondary(view.code if child.display != view.code
                                 else ""), row, 1)
        grid.addWidget(caption(child.detail), row, 2,
                       Qt.AlignmentFlag.AlignRight)
    grid.setColumnStretch(1, 1)
    page.add(_beside(ctx, box))
    return page.finish()


def _coverage(game_path: str) -> str:
    from ...adapter.tasks_entities import game_entities        # noqa: PLC0415
    return game_entities(game_path).coverage
