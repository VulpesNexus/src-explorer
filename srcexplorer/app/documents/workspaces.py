"""EXPLORE surface. Real entry points for workspaces without a selected
subject."""
from __future__ import annotations

from PySide6.QtWidgets import QWidget

from ... import surface
from .. import crossref, nodes
from ...words import counted
from ..widgets import (button, caption, secondary, section_heading,
                       verb_button)
from .base import Page

LEARN_CAPTION = ("A guide opens here, in a tab of its own. Mark it Read when "
                 "you have finished.")

#: What each landing page is for, under its title. A surface that adds to a
#: workspace replaces the sentence with one that covers both.
DESCRIPTIONS = {
    "Library": "Your games, and the files you opened on their own.",
    "Vehicle": "Choose a vehicle to see its model, paint colors, textures, "
               "and sounds, and to export them.",
    "Track & World": "Choose a track to walk through its world and see the "
                     "files it is made of.",
    "Assets & Media": "Look at models, textures, audio, video, text, and "
                      "fonts, and export them.",
    "Research": "How a file is laid out, byte by byte, and what that reading "
                "rests on. Choose a file first.",
    "Learn": "Short guides to the window, the exports, and what to send when "
             "something looks wrong.",
    **dict(surface.table("WORKSPACE_DESCRIPTIONS")),
}
LIBRARY_DESCRIPTION = DESCRIPTIONS["Library"]
#: What the program does to a game, on the page where one is opened.
SOURCE_POLICY = surface.table(
    "SOURCE_POLICY", "SRC only reads your games. Nothing is ever written "
    "into a disc image or a game folder.")

#: The node kinds each landing page lists.
SUBJECT_KINDS = {
    "Library": {"game", "failed_source"}, "Research": {"game"},
    "Vehicle": {"car"}, "Track & World": {"track"},
    "Assets & Media": {"asset", "container"},
}
for _name, _kinds in surface.table("SUBJECT_KINDS"):
    SUBJECT_KINDS.setdefault(_name, set()).update(_kinds)

#: The workspaces a game already open is offered in, and what for.
BROWSED = {"Vehicle": "vehicles", "Track & World": "tracks",
           "Assets & Media": "assets"}


#: The search, by what is looked for on each of those pages.
FIND = {"Vehicle": "Find a vehicle…", "Track & World": "Find a track…",
        "Assets & Media": "Find a file…"}


def build(shell, name, ctx) -> QWidget:
    from ..workbench import workspace_label
    page = Page(workspace_label(name), ctx.tokens, subtitle=DESCRIPTIONS[name])
    if name == "Library":
        _library(page, shell, ctx)
    elif name == "Research":
        more = shell.addon.workspace_actions(shell, name, ctx)
        page.actions_row([*more, button(
            "Inspect bytes & evidence", shell.show_research,
            variant="" if more else "primary", tokens=ctx.tokens)])
        shell.addon.workspace(shell, name, ctx, page)
        _subjects(page, shell, name)
    elif name == "Learn":
        from .learning import populate
        populate(page, shell, ctx)
    else:
        _landing(page, shell, name, ctx)
    return page.finish()


def _library(page, shell, ctx) -> None:
    from . import home
    added, fill = shell.addon.library(shell, ctx)
    verbs = [ctx.verb("Open game…", shell.choose_game,
                      primary=shell.nav is None or not shell.nav.game_nodes(),
                      icon="open-game"), *added]
    page.actions_row([
        *[verb_button(v.label, v.run, variant="primary" if v.primary else "",
                      icon_role=v.icon, tokens=ctx.tokens) for v in verbs],
        button("Open file…", shell.choose_file, tokens=ctx.tokens),
        button("Settings", shell.show_settings, tokens=ctx.tokens),
    ])
    page.add(secondary(SOURCE_POLICY))
    _subjects(page, shell, "Library", subject_list=crossref.LIBRARY_SUBJECTS)
    page.section("Recent", home._recent_table(ctx))
    if fill is not None:
        fill(page)


def _landing(page, shell, name, ctx) -> None:
    """A workspace whose subjects live inside a game."""
    games = [n for n in shell.nav.game_nodes() if n.kind == nodes.GAME] \
        if name in BROWSED and shell.nav is not None else []
    find = button(FIND.get(name, "Find…"), shell.show_commands,
                  tokens=ctx.tokens)
    # With a game open, what a person came for is on the page, and the way to
    # another game is no longer the loudest thing on it.
    own = shell.addon.workspace_actions(shell, name, ctx) or [
        button("Open game…", shell.choose_game,
               variant="" if games else "primary", tokens=ctx.tokens)]
    page.actions_row([find, *own] if games else [*own, find])
    shell.addon.workspace(shell, name, ctx, page)
    if games:
        _by_game(page, shell, name, games)
    else:
        _subjects(page, shell, name)


def _browse(shell, name, game) -> QWidget:
    return button("Browse " + game.display,
                  lambda: shell.browse_workspace_game(game, name),
                  tokens=shell.tokens, reason=game.address or game.detail)


def _by_game(page, shell, name, games) -> None:
    """The subjects of the open games, each under its game's name, the game
    selected in the tree first (2026-12-23: *Golden City* and *TUSCAN
    HILLS* stood side by side with nothing to say whose they were)."""
    chosen = shell.nav.selected
    chosen = chosen.game() if chosen is not None else None
    drawn = 0
    for game in sorted(games, key=lambda g: g is not chosen):
        shell.nav.children_of(game)             # its shelves, already read
        rows = [n for n in game.walk() if n.kind in SUBJECT_KINDS[name]]
        heading = [section_heading(game.display)]
        if BROWSED[name] != "assets":
            count = caption(nodes.vehicles_said([n.data for n in rows])
                            if name == "Vehicle" else
                            counted(len(rows), "track"))
            count.setWordWrap(False)        # beside its heading, in one line
            heading.append(count)
        page.gap()
        page.actions_row([*heading, _browse(shell, name, game)])
        if rows and drawn < SUBJECTS_MAX:
            _grouped(page, shell, name, rows[:SUBJECT_ROWS])
            drawn += len(rows)
    for root in shell.nav.roots:
        rows = [n for n in root.walk() if n.kind in SUBJECT_KINDS[name]] \
            if root is not shell.nav.games else []
        if rows:                                # *Files*, *My work*
            page.gap()
            page.add(section_heading(root.display))
            page.actions_row([_subject(shell, name, n)
                              for n in rows[:SUBJECT_ROWS]])


#: How many buttons one list has, and how many a page draws before the games
#: left are a heading and their *Browse*.
SUBJECT_ROWS, SUBJECTS_MAX = 160, 480


def _grouped(page, shell, name, rows, subject_list="") -> None:
    """A button for each of ``rows``, the cars of a game under their class and
    its tracks under their region (2026-12-23: 67 names stood in one block)."""
    held = {id(node.data): node for node in rows}
    groups = [("", rows)]
    if name in ("Vehicle", "Track & World"):
        from ...adapter import tasks_entities                   # noqa: PLC0415
        kind = nodes.CAR if name == "Vehicle" else nodes.TRACK
        if all(node.kind == kind for node in rows):
            groups = [(title, [held[id(view)] for view in views])
                      for title, views in tasks_entities.groups(
                          kind, [node.data for node in rows])]
    for title, members in groups:
        if title:
            page.add(secondary(title))
        controls = [_subject(shell, name, node) for node in members]
        for control in controls if subject_list else ():
            control.setProperty(crossref.SUBJECT_LIST_PROPERTY, subject_list)
        page.actions_row(controls)


def _subject(shell, workspace, node) -> QWidget:
    """A button that opens ``node`` and says its name."""
    def run():
        if not shell.addon.workspace_subject(shell, workspace, node):
            shell.select(node)
    said = "\n".join(filter(None, (node.sentence if node.kind in (
        nodes.CAR, nodes.TRACK) else "", node.address or node.detail)))
    return button("%s (did not open)" % node.display
                  if node.kind == nodes.FAILED_SOURCE else node.display,
                  run, tokens=shell.tokens, reason=said)


def _subjects(page, shell, workspace, subject_list=""):
    """Buttons labeled with each open subject's own name.

    ``subject_list`` names the list in the control cross-reference
    (``crossref.SUBJECT_LIST_PROPERTY``) when that list has a row there; a
    bare subject name is matched by where it is built, never by its text."""
    kinds = SUBJECT_KINDS[workspace]
    seen = set()
    subjects = []
    if shell.nav is not None:
        for root in shell.nav.roots:
            for node in root.walk():
                if node.kind in kinds and node.key not in seen:
                    seen.add(node.key)
                    subjects.append(node)
    if not subjects:
        page.add(secondary("Nothing is open yet. Open a game, or choose something in the Explorer."))
    if subjects:                        # a game's cars fill the width, not one column
        _grouped(page, shell, workspace, subjects[:SUBJECT_ROWS], subject_list)
    if len(subjects) > SUBJECT_ROWS:
        page.add(secondary("More subjects are available in the Explorer and search."))
