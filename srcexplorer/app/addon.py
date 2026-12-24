"""EXPLORE surface. The places where another surface may add to the window.

The window opens, shows, and exports. Whatever else it can do is contributed
through one object, and this class is the whole list of what may be
contributed: every method answers "nothing", which is what the exploring build
runs with. The author surface subclasses it
(``srcexplorer.authoring.window.Authoring``), and :func:`current` finds that
subclass through :mod:`srcexplorer.surface` without this side naming it.

Two rules keep the list honest:

* **nothing is drawn for an answer of nothing.** A caller that gets an empty
  answer draws no button, no row, no tab, and no sentence; it never draws a
  disabled one;
* **a point exists because the window has that place**, not because the other
  side has a feature. Tables of plain data (keys, workspaces, node kinds,
  control rows) are merged where they are declared, through
  ``surface.table``, and are not repeated here.

No Qt: a test reads the list without a window.
"""
from __future__ import annotations

from typing import Any, Callable, Sequence

from .. import surface


class Editing:
    """The unsaved work of the window's documents. This window edits nothing,
    so there is none to keep, to undo, or to warn about."""

    def for_document(self, key) -> Any:
        """What a document registers its fields with, or ``None``."""
        return None

    def bind(self, key, widget) -> None:
        """``widget`` now draws the document ``key``."""

    def drop(self, key) -> None:
        """The document ``key`` was closed."""

    def may_discard(self, widget) -> bool:
        """Whether closing ``widget`` loses nothing, asking when it would."""
        return True

    def unfinished(self, key) -> bool:
        """Whether the document ``key`` holds something not saved yet."""
        return False

    def refresh(self) -> None:
        """Another document is on screen."""


class Addon:
    """What the window asks for, and the exploring build's answers."""

    #: Node kinds whose page is built again at every visit.
    fresh_kinds: tuple[str, ...] = ()
    #: Whether *Vehicles* and *Tracks* go back to the car or the track a person
    #: was at. Without editors they are what they say, the lists: the page of
    #: a car keeps its tab, and nothing on it is unfinished.
    returns_to_subject = False
    #: How much of a page's height its preview opens with. Looking is what
    #: the exploring build is for; the tabs under it hold the exports.
    preview_share = 0.72
    #: The most that what is under the picture takes until somebody moves the
    #: divider, in pixels at a text size of 100 %: a taller window is for the
    #: picture. It stayed a strip of 387 pixels in one of 1,440 (2026-12-24).
    tasks_most = 340
    #: Whether what can be done with a file has a tab of its own. Without
    #: anything but exports to offer, they stand on the first tab.
    tools_tab = False

    # -- the window ----------------------------------------------------------
    def attach(self, shell) -> None:
        """Called once, before any part of the window is built. An add-on
        gives the window its own commands here."""

    def attached(self, shell) -> None:
        """Called once, when the adapter and the navigator are there."""

    def editing(self, shell) -> Editing:
        return Editing()

    def header(self, tokens) -> Any:
        """A header band that says more than what is open, or ``None``."""
        return None

    def navigator(self, *arguments) -> Any:
        """A navigator with more groups than the window's own, or ``None``."""
        return None

    def bar(self, bar) -> tuple[Sequence[Any], Sequence[Any]]:
        """Widgets after *Back* and *Forward*, and at the end of the bar."""
        return (), ()

    def bar_state(self, bar) -> None:
        """Another document is on screen; the bar's controls follow."""

    def bar_tokens(self, bar, tokens) -> None:
        """The theme changed."""

    def side_tabs(self, shell) -> Sequence[tuple[str, Any]]:
        """``(title, widget)`` beside the inspector."""
        return ()

    def evidence_actions(self, shell) -> Sequence[Any]:
        """Buttons for the *Evidence* tab beside the inspector."""
        return ()

    def is_research(self, node) -> bool:
        """Whether ``node`` is a page about SRC's own findings, which has no
        place in a game."""
        return False

    def menu(self, shell, place: str, menu) -> Sequence[Any]:
        """Entries for one place in the menu bar: ``"open"``, after the
        entries that open something, and ``"research"``, after *Research* in
        *View*. Returns the submenus it added."""
        return ()

    def commands(self, shell) -> Sequence[tuple[str, Callable[[], None]]]:
        """More rows for *Search and commands*."""
        return ()

    # -- documents -----------------------------------------------------------
    def documents(self) -> dict[str, Callable]:
        """``{node kind: document factory}``."""
        return {}

    def context(self, shell, ctx, node) -> None:
        """Fill the parts of a document's context only the add-on reads."""

    def shown(self, shell, node) -> None:
        """``node``'s document is about to be drawn."""

    def closed(self, shell, node) -> None:
        """``node``'s document, or its game, was closed."""

    def page_state(self, shell) -> Any:
        """What the page just built told the window, kept with the page."""
        return None

    def restore_page_state(self, shell, node, state) -> None:
        """A kept page is on screen again."""

    def reopen(self, shell, record: dict) -> bool:
        """Open a remembered tab of a kind the window does not know."""
        return False

    def document_label(self, node) -> str:
        """What the strip says about this document, or ``""``."""
        return ""

    def header_state(self, shell, game) -> None:
        """Fill the header's slots beyond the source."""

    def status(self, shell) -> str:
        """A few words for the status line, or ``""``."""
        return ""

    # -- workspaces ----------------------------------------------------------
    def library(self, shell, ctx) -> tuple[Sequence[Any], Callable | None]:
        """``(verbs, fill)`` for the Library: verbs beside *Open game…*, and
        ``fill(page)`` for sections under *Recent*."""
        return (), None

    def workspace_actions(self, shell, name: str, ctx) -> Sequence[Any]:
        """The first row of a workspace's landing page, in place of *Open
        game…*."""
        return ()

    def workspace(self, shell, name: str, ctx, page) -> None:
        """Controls for a workspace's landing page, under its first row."""

    def workspace_subject(self, shell, name: str, node) -> bool:
        """Open ``node`` from the workspace ``name`` in a way of its own."""
        return False

    def guide_actions(self, shell, ctx) -> Sequence[Any]:
        """Buttons beside the ones under *Start here* in Learn."""
        return ()

    # -- pages ---------------------------------------------------------------
    def game_verbs(self, ctx, source) -> Sequence[Any]:
        """More verbs for a game's page."""
        return ()

    def game_notes(self, ctx, source) -> Sequence[Any]:
        """Widgets under a game's verbs."""
        return ()

    def game_rows(self, source) -> Sequence[tuple[str, str]]:
        """More rows for a game's *Technical* table."""
        return ()

    def car_actions(self, ctx, view, race: str
                    ) -> tuple[Sequence[Any], Sequence[Any]]:
        """``(buttons, notes)`` for a car whose race model is ``race``."""
        return (), ()

    def track_notes(self, ctx, direction) -> Sequence[Any]:
        """Widgets under a track's *Open* button."""
        return ()

    def asset_actions(self, section) -> Any:
        """The asset page's further verbs, or ``None``: an object with
        ``first``, ``fonts``, ``last``, and ``notes`` (lists of widgets) and
        ``start()``, called when they are all in the page."""
        return None

    def text_view(self, ctx, document, locator: str, index: int) -> Any:
        """A text track drawn by something other than the reader."""
        return None

    def raster_editor(self, ctx, asset) -> Any:
        """A panel under a file's pictures, or ``None``."""
        return None

    def raster_editor_wired(self, ctx, viewport, rasters, editor,
                            layout) -> None:
        """The panel, the pictures, and the model are all on the page."""

    def preview_tabs(self, ctx, view, asset) -> Sequence[tuple[str, Any]]:
        """More tabs beside a file's previews."""
        return ()

    def preview_rows(self, previews) -> Sequence[tuple[str, str]]:
        """More rows for the inspector's *Preview* section."""
        return ()

    def format_rows(self, ctx, view, codec) -> Sequence[tuple[str, str]]:
        """More rows about a file's format, for *Advanced*."""
        return ()

    def format_notes(self, ctx, view) -> str:
        """The sentence under those rows, or ``""``."""
        return ""

    def file_tables(self, ctx, view) -> Sequence[Any]:
        """Tables under the measured capabilities, for *Advanced*."""
        return ()

    def codec_columns(self) -> tuple[Sequence[str], Callable, str]:
        """``(headers, cells(row), note)`` for Research's codec catalog."""
        return (), (lambda row: ()), ""

    def reference_sections(self, ctx) -> Sequence[tuple[str, Any]]:
        """More sections for Research's reference half."""
        return ()

    # -- settings ------------------------------------------------------------
    def setting_rows(self, prefs, stored: dict) -> Sequence[Any]:
        """More rows for the Settings page (``settings_catalog.Setting``)."""
        return ()

    def setting_stored(self, prefs, key: str) -> None:
        """A setting was stored or reset; apply it where it lives."""

    def startup(self, prefs) -> None:
        """Apply the stored settings the window cannot read for itself."""

    def setting_panel(self, ctx, setting, request: str) -> Any:
        """A panel under one setting's row, or ``None``."""
        return None

    def setting_verbs(self, ctx) -> None:
        """Declare the Settings page's further verbs on ``ctx``."""

    # -- the harness ---------------------------------------------------------
    def refusals(self) -> Any:
        """More failures for the error walkthrough
        (``viewmodels.error_walk.MORE``)."""
        return None

    def script(self, window, verb: str, rest: str) -> bool:
        """Run one scripted command the window has no word for."""
        return False

    def settled(self, window) -> bool:
        """Whether nothing the add-on started is still pending."""
        return True


_CURRENT: Addon | None = None


def current() -> Addon:
    """The add-on this process runs with. One object for the process."""
    global _CURRENT
    if _CURRENT is None:
        door = surface.contributed("window")
        _CURRENT = door.ADDON if door is not None else Addon()
    return _CURRENT
