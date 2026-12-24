"""EXPLORE surface. The game overview: what this is, whether it is the retail
one, and what is inside, with a button to its vehicles and one to its tracks.

ARCHITECTURE 1: a game's document says *what it is, health in one calm line,
what you can do here*. Health is quiet when clean (UXRN D12, BRIEF 85): a
retail disc says one line and moves on; a modified one says what differs, in
the backend's own sentence.

Every verb this page offers is a verb the adapter can answer for. A verb that
can never apply to this game is drawn as an *unsupported* row with its
sentence, not as a gray button (Concept C's graft, ARCHITECTURE 2.3).
"""
from __future__ import annotations

import os

from PySide6.QtWidgets import QFileDialog, QLabel, QVBoxLayout, QWidget

from .. import addon, nodes
from ...kindnames import plain
from ..widgets import (button, caption, chip_row, flow_row, kv_table, secondary,
                       section_heading, verb_button)
from .assetverbs import _shell_of
from .base import DocumentContext, Page
from .entities import SUBJECT

#: Sentences the **shell** composes because no adapter owner exists for them
#: yet. Every one is a candidate for ``adapter.vocab`` (UXRN D22 asks that one
#: sentence have one owner); they are collected here so a later slice can move
#: them out in one edit. Recorded in docs/APP_NOTES.md.
#: **Words about this window** (register RC-K3, resolved 2026-09-06). The
#: third sentence this table held was a claim about the vehicle writer, and
#: `documents/assetverbs.py` had its own spelling of the same fact; it is
#: `adapter.vocab`'s `("offer", "NO_VEHICLE_ROUTE")` now, once. The two that
#: stay are about what this document is doing and what its tree does.
SHELL_SENTENCES = {
    "checking": "SRC is checking this game against the fingerprints it holds.",
    "inside": "Choose a file on the left to look at it.",
}


def build(ctx: DocumentContext) -> QWidget:
    """The document for a node of kind ``game``."""
    source = ctx.node.data
    page = Page(ctx.node.display, ctx.tokens,
                subtitle=getattr(source, "identity_line", ""))
    page.add(_health(ctx, source))
    page.add(_inside(ctx))
    tools = _verbs(ctx, source)
    if tools is not None:
        page.section("What you can do here", tools)
    if ctx.advanced:
        page.section("Technical", kv_table(_advanced_rows(source),
                                          ctx.tokens), advanced=True)
    return page.finish()


def _health(ctx: DocumentContext, source) -> QWidget:
    """One calm line. The word and the sentence are both the adapter's."""
    health = getattr(source, "health", None)
    if health is not None:
        return chip_row(health.user_word or "not checked", health.sentence,
                        ctx.tokens)
    return chip_row("not checked", SHELL_SENTENCES["checking"], ctx.tokens)


def _verbs(ctx: DocumentContext, source) -> QWidget | None:
    """What can be done with the whole game, or ``None`` when that is only to
    look inside, which the page itself does."""
    verbs = list(addon.current().game_verbs(ctx, source))
    notes = list(addon.current().game_notes(ctx, source))
    health = getattr(source, "health", None)
    unknown = health is not None and health.classification == "UNKNOWN_INTACT"
    if not verbs and not notes and not unknown:
        return None
    box = QWidget()
    lay = QVBoxLayout(box)
    lay.setContentsMargins(0, 0, 0, 0)
    lay.setSpacing(ctx.tokens.spacing.sm)
    status = QLabel("")
    if unknown:
        verbs.append(ctx.verb(
            "Export submission report…",
            lambda: _export_report(ctx, source, status), icon="metadata"))
    # A wrapping row: three outcome-named verbs do not fit the document column
    # at 1,280 px. A QHBoxLayout would shrink each below its own words, which is
    # the failure UXRN D19 forbids (widgets/flow.py says why).
    lay.addWidget(flow_row([verb_button(verb.label, verb.run,
                                   variant="primary" if verb.primary else "",
                                   enabled=verb.enabled and
                                   verb.run is not None,
                                   reason=verb.reason, icon_role=verb.icon,
                                   tokens=ctx.tokens) for verb in verbs],
                           ctx.tokens.spacing.sm))
    if unknown:
        status.setAccessibleName("Submission report result")
        lay.addWidget(status)
    for note in notes:
        lay.addWidget(note)
    return box


def _export_report(ctx: DocumentContext, source, status: QLabel,
                   target: str = "") -> None:
    """The page verb's effect. A test can supply ``target`` without a dialog."""
    if not target:
        target, _filter = QFileDialog.getSaveFileName(
            status, "Export submission report", "SRC-build-submission.json",
            "JSON (*.json)")
        if not target:
            return

    def done(paths) -> None:
        status.setText("Submission report written: %s and %s" % (
            os.path.basename(paths[0]), os.path.basename(paths[1])))

    def failed(exc) -> None:
        status.setText("Submission report was not written: %s" % exc)

    try:
        ctx.session.export_submission(source, target, on_done=done,
                                      on_error=failed)
    except Exception as exc:                                      # noqa: BLE001
        failed(exc)


def _inside(ctx: DocumentContext) -> QWidget:
    """The way to its vehicles and tracks, then the top level counted by
    kind. One listing, 1–3 ms measured; the tree has usually made it already."""
    box = QWidget()
    lay = QVBoxLayout(box)
    lay.setContentsMargins(0, 0, 0, 0)
    lay.setSpacing(ctx.tokens.spacing.sm)
    lay.addWidget(section_heading("What is inside"))
    shelves = _shelves(ctx)
    if shelves:
        lay.addWidget(flow_row(
            [verb_button(verb.label, verb.run, icon_role=verb.icon,
                         tokens=ctx.tokens) for verb in shelves],
            ctx.tokens.spacing.sm))
    versions = getattr(ctx.node.data, "versions", ())
    if versions:
        # Each has its own cars and tracks, so each opens as a game.
        shell = _shell_of(ctx)
        lay.addWidget(secondary(
            "This folder holds %d versions of the game. Open one to see its "
            "cars and tracks by name." % len(versions)))
        opens = [button(name, (lambda p=os.path.join(ctx.node.data.path, name):
                               shell.open_game(p)) if shell else None,
                        enabled=shell is not None, icon_role="open-game",
                        tokens=ctx.tokens) for name in versions]
        for one in opens:
            one.setProperty(SUBJECT, True)
        lay.addWidget(flow_row(opens, ctx.tokens.spacing.sm))
    rows = []
    if ctx.session is not None:
        try:
            rows = list(ctx.session.list_children(ctx.node.data, "/"))
        except Exception:                                    # noqa: BLE001
            rows = []
    folders = [r for r in rows if r.kind == "dir"]
    files = [r for r in rows if r.kind != "dir"]
    kinds: dict[str, int] = {}
    for row in files:
        kind = plain(row.detail) or "Other files"
        kinds[kind] = kinds.get(kind, 0) + 1
    pairs = [("Folders", str(len(folders)))] if folders else []
    pairs += [(kind, str(count)) for kind, count in
              sorted(kinds.items(), key=lambda kv: (-kv[1], kv[0]))[:8]]
    if pairs:
        lay.addWidget(kv_table(pairs, ctx.tokens))
    lay.addWidget(secondary(SHELL_SENTENCES["inside"]))
    if folders:
        lay.addWidget(caption("Counted at the top of the game. Its folders "
                              "hold the rest."))
    return box


def _shelves(ctx: DocumentContext) -> list:
    """*67 vehicles* and *19 tracks*: the counts the tree gives them, each a
    verb that goes there. Empty for a build the SDK does not group."""
    if ctx.navigator is None or ctx.select is None:
        return []
    try:
        held = [n for n in ctx.navigator.children_of(ctx.node)
                if n.kind == nodes.SHELF and n.children]
    except Exception:                                        # noqa: BLE001
        return []
    return [ctx.verb(shelf.caption, lambda s=shelf: ctx.select(s),
                     icon=nodes.KIND_ICON[shelf.data[0]])
            for shelf in held]


def _advanced_rows(source) -> list[tuple[str, str]]:
    build_ref = getattr(source, "build", None)
    rows = [("Path", getattr(source, "path", "")),
            ("Opened as", "disc image"
             if getattr(source, "kind", "") == "disc" else "game folder")]
    if getattr(source, "container", ""):
        rows.append(("Container", source.container))
    if getattr(source, "filesystems", ()):
        rows.append(("Filesystems", ", ".join(source.filesystems)))
    if getattr(source, "serial", ""):
        rows.append(("Serial", source.serial))
    if build_ref is not None and build_ref.sha256:
        rows.append(("Boot executable", build_ref.sha256[:16]))
    if getattr(source, "authored", False):
        rows.append(("Origin", "written by SRC; not a dump"))
    rows.extend(addon.current().game_rows(source))
    return rows
