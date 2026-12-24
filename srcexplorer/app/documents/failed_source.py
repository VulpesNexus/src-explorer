"""EXPLORE surface. A source that would not open — and what still works.

Concept B's graft, adopted in ARCHITECTURE 2.1 and 2.3: *a failed source stays
as a node marked failed with a "what still works" document*. That is the whole
point. The current Explorer's refusal is a dialog: it is acknowledged, and
then the thing the user pointed at is gone, so there is nothing to retry, no
record of what was tried, and no way to ask a smaller question about it.

The error is the adapter's ``AdapterError`` drawn inline (UXRN D9): a title of
at most four words, the backend's own cause sentence, a primary recovery
action, and *Details…*. Nothing here writes an error message and nothing
calls ``str(exc)``.
"""
from __future__ import annotations

import os

from PySide6.QtWidgets import QVBoxLayout, QWidget

from ..widgets import (body, error_banner, kv_table, secondary,
                       section_heading, verb_button)
from ..widgets.flow import flow_row
from .base import DocumentContext, Page

STILL_WORKS = (
    "This did not open as a game. These still work on the same path:")

#: Sentences the shell composes; candidates for the adapter (see game.py).
#: **Words about this window** (register RC-K3, resolved 2026-09-06).
#:
#: Judged one sentence at a time against one rule: a sentence that states a
#: fact about the BACKEND belongs to `adapter.vocab`, keyed on the backend
#: word it describes, or to the SDK where the SDK owns the fact; a sentence
#: about what THIS WINDOW is doing, or about a control only this window has,
#: stays. `test_adapter_core_vocab.NoBackendSentenceInApp` is that rule as a
#: test: no sentence under `app/` may name a state word the backend mints or
#: a format of the game.
#:
#: All five stay. They are about this window's navigation -- open the
#: folder beside it and the file appears in the tree -- and about
#: Diagnostics being a document of the window rather than of a file.
SHELL_SENTENCES = {
    "as_file": ("Opens it on its own, under Files. SRC says what it is and "
                "shows what it can read of it."),
    "as_folder": "Opens the folder this is in, as a game.",
    "diagnose": "Opens Diagnostics, which lists what the bundle holds before "
                "it is written.",
    "no_window": "Diagnostics is a document of the window.",
}


def build(ctx: DocumentContext) -> QWidget:
    node = ctx.node
    err = node.data
    page = Page(node.display, ctx.tokens, subtitle=node.path,
                state="failed")
    if err is not None and hasattr(err, "title"):
        page.add(error_banner(
            err, ctx.tokens,
            on_primary=ctx.open_game if ctx.open_game else None))
    else:
        page.add(body(node.sentence or "SRC could not open this."))
    page.add(section_heading("What still works"))
    page.add(_alternatives(ctx))
    if ctx.advanced:
        page.section("Technical", kv_table(
            [("Path", node.path),
             ("Refusal", getattr(err, "backend_title", "") or "unknown"),
             ("Severity", getattr(err, "severity", "") or "unknown")],
            ctx.tokens))
    return page.finish()


def _alternatives(ctx: DocumentContext) -> QWidget:
    node = ctx.node
    box = QWidget()
    lay = QVBoxLayout(box)
    lay.setContentsMargins(0, 0, 0, 0)
    lay.setSpacing(ctx.tokens.spacing.sm)
    lay.addWidget(secondary(STILL_WORKS))
    exists = os.path.exists(node.path)
    is_file = exists and os.path.isfile(node.path)
    around = os.path.dirname(os.path.abspath(node.path))
    shell = _shell_of(ctx)
    verbs = [
        # **Enabled since register row RC-C20.** It was a gray button carrying
        # an apology — *SRC reaches a file through the game it is inside* —
        # which is what ARCHITECTURE 3 says and is not a complete answer: a
        # person handed one `.bgv` has no game to open it through. The route
        # is ``Session.open_asset`` already; what it needed was a place in the
        # tree, and the *Files* group is it. Not on the page of a folder, or
        # of a path with nothing at it: there is no file to open.
        *([ctx.verb("Open it as a file",
                    lambda p=node.path: shell.open_file(p),
                    reason=SHELL_SENTENCES["as_file"], icon="file")]
          if is_file and shell is not None else []),
        # The folder itself, and no chooser that starts somewhere else
        # (2026-12-23). A person who chose one file of a game has its game;
        # one who chose something else is told what is wrong with the folder.
        *([ctx.verb("Open the folder it is in",
                    lambda: shell.open_game_soon(around),
                    reason=SHELL_SENTENCES["as_folder"], icon="open-game")]
          if os.path.isdir(around) and shell is not None else []),
        # Slice J built the bundle; this verb goes to it rather than keeping a
        # second way of writing one (UXRN D22: one action, one owner).
        ctx.verb("Diagnostics…",
                 (lambda: shell.show_settings("Diagnostics"))
                 if shell is not None else None,
                 enabled=shell is not None,
                 reason=SHELL_SENTENCES["diagnose"] if shell is not None
                 else SHELL_SENTENCES["no_window"], icon="diagnostics"),
    ]
    lay.addWidget(flow_row([
        verb_button(verb.label, verb.run,
                    enabled=verb.enabled and verb.run is not None,
                    reason=verb.reason, icon_role=verb.icon, tokens=ctx.tokens)
        for verb in verbs], ctx.tokens.spacing.sm))
    return box


def _shell_of(ctx: DocumentContext):
    """The window, for the two actions that are the window's own.

    *Diagnostics…* opens a document of the window, and *Open it as
    a file* puts a row in the window's tree (register RC-C20).

    The navigator is created with the shell as its ``QObject`` parent, so this
    asks Qt rather than threading another callable through every document —
    the same rule ``assetverbs`` follows for *Research*.
    """
    nav = ctx.navigator
    parent = nav.parent() if nav is not None else None
    return parent if hasattr(parent, "show_settings") else None
