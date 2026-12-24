"""EXPLORE surface. What the Library remembers: the Recent table, and which
guides have been read.

The second launch differs from the first only by what is in Recent (UXRN D18);
nothing here is dismissed or shown once. The page these are drawn on is
``workspaces.py``'s Library; a *Home* document of its own preceded it and went
on 2026-12-23, with nothing left that opened it.
"""
from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (QHeaderView, QTableWidget, QTableWidgetItem,
                               QVBoxLayout, QWidget)

from ...adapter import prefs as prefs_mod
from ..widgets import secondary
from .base import DocumentContext

#: Where a guide's completion is remembered. A plain settings key; the
#: backend's closed vocabularies (``core.recent.WORKFLOWS``) are untouched.
#: **Spelled in the adapter** (register RC-C10): the settings namespace is one
#: table with one owner, and the proof of concept's spelling is read for one
#: release and written by nothing, so the first tick after an upgrade retires
#: it. `reconciliation/SETTINGS_MIGRATION.md` is that table in prose.
LEARN_KEY = prefs_mod.LEARN_KEY
LEGACY_LEARN_KEY = prefs_mod.LEGACY_KEYS[LEARN_KEY]

#: ``Session.identity_of``'s kinds, for a player.
KIND_WORDS = {"image": "disc image", "folder": "game folder",
              "executable": "program", "asset": "file"}
RECENT_HEADERS = ("Name", "Kind", "Game", "When")

#: What the *When* cell says for a row whose time was never recorded — a row
#: this product remembered before ``core.settings`` grew the column (RC-C19).
#: **Not a guess and not a blank**: the list is still ordered newest first, so
#: the row's place carries the only thing that is known about it.
WHEN_UNKNOWN = "—"


# --- Recent -----------------------------------------------------------------

def _recent_table(ctx: DocumentContext) -> QWidget:
    """Name · kind · game · when; a missing entry says so and stays.

    The kind and the game come from ``Session.identity_of``, which decides
    what a path is without ever hashing a disc image (0.001–0.008 s measured).
    They are filled in from a worker so Home paints immediately.
    """
    items = list(ctx.prefs.recent_files()) if ctx.prefs is not None else []
    box = QWidget()
    lay = QVBoxLayout(box)
    lay.setContentsMargins(0, 0, 0, 0)
    lay.setSpacing(ctx.tokens.spacing.sm)
    lay.setAlignment(Qt.AlignmentFlag.AlignTop)
    if not items:
        lay.addWidget(secondary(
            "Nothing yet. What you open appears here, newest first."))
        return box
    table = QTableWidget(len(items), len(RECENT_HEADERS))
    table.setAccessibleName("What you opened last. Enter opens it.")
    table.setTabKeyNavigation(False)
    table.setHorizontalHeaderLabels(list(RECENT_HEADERS))
    table.verticalHeader().setVisible(False)
    table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
    table.setSelectionBehavior(QTableWidget.SelectionBehavior.SelectRows)
    table.setAlternatingRowColors(True)
    for row, item in enumerate(items):
        name = QTableWidgetItem(item.label)
        name.setToolTip(item.locator)
        table.setItem(row, 0, name)
        table.setItem(row, 1, QTableWidgetItem(
            "missing" if not item.exists else "…"))
        table.setItem(row, 2, QTableWidgetItem("…"))
        table.setItem(row, 3, QTableWidgetItem(when_text(item.when)))
        if not item.exists:
            # A missing row is kept and says what repairs it: opening the
            # thing where it is now puts it back at the top of this list
            # (UXRN D16, BRIEF 84). Words and not a button: there was only
            # ever a disabled one here.
            for column in (1, 2):
                table.item(row, column).setToolTip(
                    "SRC could not find this under %s. Open it from where it "
                    "is now, and this row follows it."
                    % (item.reachable_root or "its folder"))
            table.item(row, 2).setText("Not where it was")
    header = table.horizontalHeader()
    header.setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
    for column in range(1, len(RECENT_HEADERS)):
        header.setSectionResizeMode(column,
                                    QHeaderView.ResizeMode.ResizeToContents)
    table.setFixedHeight(header.height()
                         + sum(table.rowHeight(r) for r in range(len(items)))
                         + 4)
    lay.addWidget(table)
    _fill_identities(ctx, table, items)
    if ctx.select is not None and ctx.navigator is not None:
        table.activated.connect(        # a double click, and Enter
            lambda index: _open_recent(ctx, items[index.row()]))
    return box


def when_text(opened: str) -> str:
    """``RecentItem.when`` as the *When* cell draws it (RC-C19).

    Presentation, and only presentation: the stored spelling is
    ``core.settings``' own ``"YYYY-MM-DDTHH:MM:SS"``, the same one
    ``model/vehicleproject`` writes, and this drops the separator and the
    seconds. Nothing is inferred — an empty stamp draws
    :data:`WHEN_UNKNOWN`, because *never recorded* is not *a long time ago*
    and a column that filled it in would be inventing a measurement.
    """
    stamp = (opened or "").strip()
    if not stamp:
        return WHEN_UNKNOWN
    date, sep, clock = stamp.partition("T")
    if not sep:
        return stamp
    return "%s %s" % (date, clock[:5] or clock)


def _fill_identities(ctx: DocumentContext, table: QTableWidget, items) -> None:
    """Ask the adapter what each recent path is, on a worker."""
    if ctx.bridge is None or ctx.session is None:
        return
    session = ctx.session
    paths = [i.locator for i in items]

    def run(surface):
        surface.report("identifying what you opened last")
        return [session.identity_of(p) for p in paths]

    def done(identities) -> None:
        # The worker can answer after Home has been replaced (Settings, a
        # game, anything): the C++ table is then already deleted and every
        # call below raises. Slice I found it as a red line in the status bar
        # — "libshiboken: Internal C++ object (QTableWidget) already deleted"
        # — during the settings walk. A finished measurement about a page
        # nobody is looking at is not an error; it is simply nothing to draw.
        from shiboken6 import isValid                          # noqa: PLC0415
        if not isValid(table):
            return
        for row, identity in enumerate(identities):
            if row >= table.rowCount():
                return
            kind = table.item(row, 1)
            game = table.item(row, 2)
            if kind is not None:
                kind.setText(KIND_WORDS.get(identity.kind, identity.kind))
            if game is not None and table.cellWidget(row, 2) is None:
                game.setText(identity.line)
                game.setToolTip(identity.build_root or identity.line)

    ctx.bridge.run(run, name="identify recent", key="recent", on_done=done)


def _open_recent(ctx: DocumentContext, item) -> None:
    """A recent row is an address; reveal it where it lives."""
    if ctx.show_in_source is not None:
        ctx.show_in_source(item.locator)


# --- Learn ------------------------------------------------------------------

def _completed(prefs) -> list:
    """Which guides are ticked, under either spelling of the key."""
    return list(prefs_mod.remembered(prefs, LEARN_KEY, None) or [])


def _remember(ctx: DocumentContext, filename: str, done: bool) -> None:
    if ctx.prefs is None:
        return
    current = _completed(ctx.prefs)
    if done and filename not in current:
        current.append(filename)
    elif not done and filename in current:
        current.remove(filename)
    ctx.prefs.update({LEARN_KEY: current})
